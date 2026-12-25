import asyncio
import json
import os
import re
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional, Type, TypeVar
from pydantic import BaseModel, ValidationError

from synapse.config import SynapseConfig
from synapse.core.blackboard import SessionBlackboard
from synapse.core.engine import AgentEngine
from synapse.core.event_bus import EventBus, SynapseEvent
from synapse.core.global_memory import (
    GlobalMemoryStore,
    MemoryCompactor,
    SessionSummarizer,
)
from synapse.core.governance import BudgetGuard, CheckpointManager, MiddlewarePipeline
from synapse.core.memory import Memory
from synapse.core.multi_agent import AgentBroker, AgentMessage, SubagentManager
from synapse.core.persistent_memory import SQLiteMemory
from synapse.core.security import (
    ApprovalCallback,
    ApprovalDecision,
    ApprovalHandler,
    ApprovalRequest,
    PermissionLevel,
    PermissionPolicy,
    SecurityConfig,
)
from synapse.core.store import SynapseStore
from synapse.llm.base import BaseLLMAdapter
from synapse.llm.model_registry import ModelCatalog
from synapse.tools.background_tasks import BackgroundTaskManager
from synapse.tools.dynamic import ToolContext
from synapse.tools.mcp_client import MCPManager, MCPServerConfig
from synapse.tools.registry import ToolRegistry
from synapse.tools.terminal import SessionTerminal


class AgentSession:
    """
    Isolated session container for IDE / multi-agent environments.

    Each AgentSession owns its own:
    - session_id & workspace cwd
    - Memory (in-memory or SQLiteMemory via SynapseStore)
    - EventBus (tool calls, terminal stream, security audit events)
    - ToolRegistry guarded by a runtime-mutable PermissionPolicy
    - SessionTerminal (isolated cwd/env + live stdout/stderr streaming)
    - Global + session-specific skills & agent prompt from SynapseStore
    """

    def __init__(
        self,
        llm: BaseLLMAdapter,
        session_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        system_prompt: Optional[str] = None,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        data_dir: Optional[str] = None,
        db_path: Optional[str] = None,
        builtins: Optional[List[str]] = None,
        enable_terminal_tool: bool = True,
        permission_level: Optional[PermissionLevel | str] = None,
        security_config: Optional[SecurityConfig] = None,
        approval_callback: Optional[ApprovalCallback] = None,
        approval_handler: Optional[ApprovalHandler] = None,
        summarizer_llm: Optional[BaseLLMAdapter] = None,
        stt_adapter: Optional[Any] = None,
        tts_adapter: Optional[Any] = None,
        mcp_servers: Optional[List[MCPServerConfig]] = None,
        broker: Optional[AgentBroker] = None,
        model_catalog: Optional[ModelCatalog] = None,
        blackboard: Optional[SessionBlackboard] = None,
        middleware: Optional[MiddlewarePipeline] = None,
        budget_guard: Optional[BudgetGuard] = None,
        max_iterations: Optional[int] = None,
        config: Optional[SynapseConfig] = None,
    ) -> None:
        self.session_id = session_id or f"session-{uuid.uuid4().hex[:8]}"
        self.cwd = os.path.abspath(cwd or os.getcwd())
        self.event_bus = EventBus()
        self.registry = ToolRegistry()

        self.store: Optional[SynapseStore] = SynapseStore(data_dir) if data_dir else None

        # Resolve SynapseConfig: explicit > saved session meta > global config.json > default
        saved_meta = self.store.load_session_meta(self.session_id) if self.store else None
        if config is not None:
            self.config = config
        elif saved_meta and "config" in saved_meta:
            self.config = SynapseConfig.from_dict(saved_meta["config"])
        elif self.store is not None:
            self.config = self.store.load_synapse_config()
        else:
            self.config = SynapseConfig()

        self.agent_name = agent_name or self.config.default_agent
        self.model_catalog: ModelCatalog = model_catalog or ModelCatalog(self.config)
        self.broker: AgentBroker = broker or AgentBroker()
        self.blackboard: SessionBlackboard = blackboard or SessionBlackboard(event_bus=self.event_bus)
        self.middleware: MiddlewarePipeline = middleware or MiddlewarePipeline()
        self.budget: BudgetGuard = budget_guard or BudgetGuard.from_config(self.config)
        self.checkpoints: CheckpointManager = CheckpointManager()
        self.subagents: SubagentManager = SubagentManager(self)
        self.background_tasks: BackgroundTaskManager = BackgroundTaskManager(self)
        self._auto_wake_tasks: List[asyncio.Task] = []

        async def _on_broker_message(msg: AgentMessage) -> None:
            await self.event_bus.emit("on_agent_message", msg.to_dict())
            if self.config.subagent_auto_wake and msg.kind in ("completion", "task_completed"):
                t = asyncio.create_task(self._handle_auto_wake(msg))
                self._auto_wake_tasks.append(t)

        self.broker.register(self.session_id, on_message=_on_broker_message)

        # Resolve security config: explicit > saved session meta > global store config > default
        resolved_sec = security_config
        if resolved_sec is None and self.store is not None:
            if saved_meta and "security" in saved_meta:
                resolved_sec = SecurityConfig.from_dict(saved_meta["security"])
            else:
                global_cfg = self.store.load_global_config()
                if "security" in global_cfg:
                    resolved_sec = SecurityConfig.from_dict(global_cfg["security"])
        if resolved_sec is None:
            resolved_sec = SecurityConfig()
        if permission_level is not None:
            resolved_sec.level = permission_level

        self.policy = PermissionPolicy(
            config=resolved_sec,
            approval_callback=approval_callback,
            approval_handler=approval_handler,
        )

        # Memory
        effective_db = db_path or (self.store.memory_db_path if self.store else None)
        if effective_db:
            self.memory = SQLiteMemory(db_path=effective_db, session_id=self.session_id)
        else:
            self.memory = Memory()

        # Optional Global Long-Term Memory & Compactor
        self.summarizer_llm = summarizer_llm or llm
        self.global_memory: Optional[GlobalMemoryStore] = None
        if self.store is not None and self.config.global_memory_enabled:
            self.global_memory = GlobalMemoryStore(self.store.global_memory_db_path)

        self.compactor: Optional[MemoryCompactor] = None
        if self.config.memory_compaction_enabled:
            compactor_prompt = None
            if self.store is not None:
                try:
                    compactor_prompt = self.store.load_agent_prompt(self.config.compactor_agent_name)
                except FileNotFoundError:
                    compactor_prompt = None
            self.compactor = MemoryCompactor(
                llm=self.summarizer_llm,
                threshold_messages=self.config.memory_compaction_threshold_messages,
                keep_recent=self.config.memory_compaction_keep_recent,
                system_prompt=compactor_prompt,
            )

        # Build system prompt from agent_name + global/session skills (or explicit override)
        self._explicit_system_prompt = system_prompt
        self._dynamic_prompt_sections: Dict[str, str] = {}
        self.skills: Dict[str, str] = {}
        composed_prompt = self._compose_system_prompt()
        if composed_prompt and not self.memory.get_messages():
            self.memory.add_message("system", composed_prompt)

        # Tools & security guard
        effective_builtins = builtins
        effective_terminal = enable_terminal_tool
        resolved_mcp_servers: List[MCPServerConfig] = list(mcp_servers) if mcp_servers else []
        if self.store is not None:
            tools_cfg = self.store.load_global_config().get("tools", {})
            if effective_builtins is None:
                effective_builtins = tools_cfg.get("builtins", [])
                if "enable_terminal" in tools_cfg:
                    effective_terminal = bool(tools_cfg["enable_terminal"])
            if not resolved_mcp_servers and "mcp_servers" in tools_cfg:
                resolved_mcp_servers = [
                    MCPServerConfig.from_dict(item) for item in tools_cfg.get("mcp_servers", [])
                ]
        self.mcp_manager = MCPManager(resolved_mcp_servers)

        if effective_builtins:
            self.registry.register_builtins(effective_builtins)

        self.terminal = SessionTerminal(
            session_id=self.session_id,
            cwd=self.cwd,
            env=env,
            event_bus=self.event_bus,
            default_timeout=self.config.terminal_default_timeout_sec,
            max_output_chars=self.config.terminal_max_output_chars,
        )

        self.registry.context = ToolContext(
            session_id=self.session_id,
            cwd=self.cwd,
            terminal=self.terminal,
            event_bus=self.event_bus,
        )

        if effective_terminal:
            self._register_terminal_tool()

        self.tool_load_errors: List[tuple] = []
        self.reload_tools()

        self.registry.before_execute = self._guard_tool_call

        self.stt_adapter = stt_adapter
        self.tts_adapter = tts_adapter

        self.engine = AgentEngine(
            llm=llm,
            memory=self.memory,
            event_bus=self.event_bus,
            tool_registry=self.registry,
            stt_adapter=stt_adapter,
            tts_adapter=tts_adapter,
            middleware=self.middleware,
            budget_guard=self.budget,
            max_iterations=max_iterations or self.config.max_agentic_iterations,
            config=self.config,
        )

        self._persist_meta()

    def _compose_system_prompt(self) -> str:
        parts: List[str] = []
        if self._explicit_system_prompt:
            parts.append(self._explicit_system_prompt.strip())
        elif self.store is not None:
            parts.append(self.store.load_agent_prompt(self.agent_name))

        if self.store is not None:
            self.skills = self.store.load_skills(self.session_id)
            if self.skills:
                skill_blocks = [f"## Skill: {name}\n{body}" for name, body in self.skills.items()]
                parts.append("# Active Skills\n\n" + "\n\n".join(skill_blocks))

        if self.global_memory is not None:
            facts = self.global_memory.list_facts(limit=self.config.global_memory_max_entries_in_prompt)
            if facts:
                fact_lines = "\n".join(f"- {f['fact']}" for f in facts)
                parts.append(f"# Global Long-Term Memory\n\n{fact_lines}")

        if self._dynamic_prompt_sections:
            dyn_blocks = [
                f"## {key}\n{body}" for key, body in self._dynamic_prompt_sections.items()
            ]
            parts.append("# Dynamic Runtime Context\n\n" + "\n\n".join(dyn_blocks))

        return "\n\n".join(p for p in parts if p)

    def add_system_prompt(self, content: str, key: Optional[str] = None) -> str:
        """
        Dynamically add or update a named section in this session's live system prompt
        without clearing conversation history.
        """
        section_key = key or f"section_{len(self._dynamic_prompt_sections) + 1}"
        self._dynamic_prompt_sections[section_key] = content.strip()
        self.memory.set_system_message(self._compose_system_prompt())
        return section_key

    def remove_system_prompt(self, key: str) -> bool:
        """Remove a previously added dynamic system prompt section and re-sync."""
        if key not in self._dynamic_prompt_sections:
            return False
        del self._dynamic_prompt_sections[key]
        self.memory.set_system_message(self._compose_system_prompt())
        return True

    def reload_skills(self) -> Dict[str, str]:
        """Reload global and session-specific skills from SynapseStore."""
        if self.store is None:
            return {}
        self.skills = self.store.load_skills(self.session_id)
        return self.skills

    def set_permission(self, level: PermissionLevel | str) -> None:
        """Dynamically change this session's permission profile at runtime and persist it."""
        self.policy.set_level(level)
        self._persist_meta()

    def _persist_meta(self) -> None:
        if self.store is None:
            return
        self.store.save_session_meta(
            self.session_id,
            {
                "session_id": self.session_id,
                "agent_name": self.agent_name,
                "cwd": self.cwd,
                "config": self.config.to_dict(),
                "security": self.policy.config.to_dict(),
            },
        )

    def add_tool(self, func, category: Optional[str] = None, description: Optional[str] = None) -> None:
        """Register a custom Python function (sync or async) on this session at runtime."""
        self.registry.register(func, description=description, category=category)

    def reload_tools(self) -> List[str]:
        """Discover and (re)load dynamic tools from <data_dir>/tools/ and sessions/<id>/tools/."""
        if self.store is None:
            return []
        loaded, errors = self.store.load_tools(self.session_id)
        self.tool_load_errors = errors
        for func in loaded.values():
            self.registry.register(func)
        return list(loaded.keys())

    def disable_tool(self, tool_name: str) -> None:
        if tool_name not in self.policy.config.disabled_tools:
            self.policy.config.disabled_tools.append(tool_name)
            self._persist_meta()

    def enable_tool(self, tool_name: str) -> None:
        if tool_name in self.policy.config.disabled_tools:
            self.policy.config.disabled_tools.remove(tool_name)
            self._persist_meta()

    async def _guard_tool_call(self, tool_name: str, args: Dict[str, Any]):
        category = self.registry.tool_categories.get(tool_name)

        async def _emit_requested(req: ApprovalRequest) -> None:
            await self.event_bus.emit("on_approval_requested", req.to_dict())

        async def _emit_resolved(req: ApprovalRequest, decision: ApprovalDecision) -> None:
            await self.event_bus.emit(
                "on_approval_resolved",
                {
                    "request_id": req.request_id,
                    "session_id": req.session_id,
                    "tool_name": req.tool_name,
                    "action": decision.action.value,
                    "reason": decision.reason,
                },
            )

        allowed, reason = await self.policy.authorize(
            tool_name,
            args,
            self.cwd,
            category_override=category,
            session_id=self.session_id,
            on_approval_requested=_emit_requested,
            on_approval_resolved=_emit_resolved,
        )
        if reason == "allowed_always":
            self._persist_meta()

        await self.event_bus.emit(
            "on_security_event",
            {
                "session_id": self.session_id,
                "tool": tool_name,
                "allowed": allowed,
                "reason": reason,
                "level": self.policy.config.profile_name,
            },
        )
        return allowed, reason

    def _register_terminal_tool(self) -> None:
        terminal = self.terminal

        async def run_command(command: str, timeout: Optional[int] = None) -> str:
            """
            Execute a shell command in this session's isolated terminal and stream output.

            Args:
                command: The shell command to run.
                timeout: Optional maximum execution time in seconds.

            Returns:
                Formatted exit code, stdout, and stderr.
            """
            effective_timeout = float(timeout) if timeout is not None else terminal.default_timeout
            result = await terminal.run(command, timeout=effective_timeout)
            return result.format_for_llm(max_chars=terminal.max_output_chars)

        self.registry.register(run_command)

    async def compact(self) -> bool:
        """Compact session conversation history if it exceeds the configured threshold."""
        if self.compactor is None:
            return False
        compacted = await self.compactor.compact_if_needed(self.memory)
        if compacted:
            await self.event_bus.emit("on_memory_compacted", {"session_id": self.session_id})
        return compacted

    def drain_inbox(self) -> List[Dict[str, Any]]:
        """Drain unread messages sent by subagents, peers, or background tasks."""
        return [m.to_dict() for m in self.broker.drain_inbox(self.session_id)]

    def _inject_inbox_into_prompt(self, user_input: str) -> str:
        incoming = self.broker.drain_inbox(self.session_id)
        if not incoming:
            return user_input
        lines = [
            f"- [{m.kind}] from `{m.sender_id}`: {m.content}" for m in incoming
        ]
        inbox_block = "[Incoming Agent/Task Notifications]\n" + "\n".join(lines)
        return f"{inbox_block}\n\n{user_input}"

    async def _handle_auto_wake(self, msg: AgentMessage) -> None:
        prompt = f"[Auto-Wake Notification from `{msg.sender_id}` ({msg.kind})]: {msg.content}"
        reply = await self.chat(prompt, agentic_mode=True)
        await self.event_bus.emit(
            "on_auto_wake_response",
            {"session_id": self.session_id, "trigger": msg.to_dict(), "response": reply},
        )

    async def chat(self, user_input: str, agentic_mode: bool = True) -> str:
        """Send a message to this session's agent."""
        await self.compact()
        effective_input = self._inject_inbox_into_prompt(user_input)
        return await self.engine.process(effective_input, agentic_mode=agentic_mode)

    async def chat_stream(self, user_input: str) -> AsyncIterator[str]:
        """Stream response tokens from this session's agent."""
        await self.compact()
        effective_input = self._inject_inbox_into_prompt(user_input)
        async for token in self.engine.process_stream(effective_input):
            yield token

    async def chat_stream_sentences(self, user_input: str) -> AsyncIterator[str]:
        """Stream complete sentences ready for low-latency TTS synthesis."""
        from synapse.audio.utils import SentenceStreamSplitter

        splitter = SentenceStreamSplitter(
            delimiters=self.config.voice_sentence_delimiters,
            min_chars=self.config.voice_min_sentence_chars,
        )
        async for token in self.chat_stream(user_input):
            for sentence in splitter.push(token):
                yield sentence
        tail = splitter.flush()
        if tail:
            yield tail

    @staticmethod
    def _extract_json_block(text: str) -> str:
        cleaned = text.strip()
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
        if fenced:
            return fenced.group(1).strip()
        return cleaned

    async def chat_structured(
        self,
        user_input: str,
        schema: Type[BaseModel],
        *,
        max_retries: Optional[int] = None,
    ) -> Any:
        """
        Generate and validate a Pydantic-schema-constrained structured output,
        with automatic repair retries on JSON/validation errors.
        """
        retries = (
            max_retries
            if max_retries is not None
            else self.config.structured_output_max_retries
        )
        json_schema = json.dumps(schema.model_json_schema(), indent=2)
        prompt = (
            f"{user_input}\n\n"
            f"Respond ONLY with valid JSON conforming to this JSON Schema:\n{json_schema}"
        )
        last_error: Optional[Exception] = None
        for attempt in range(retries + 1):
            raw = await self.chat(prompt, agentic_mode=False)
            candidate = self._extract_json_block(raw)
            try:
                data = json.loads(candidate)
                return schema.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                if attempt < retries:
                    prompt = (
                        f"Your previous JSON output failed validation with error:\n{exc}\n\n"
                        f"Please return ONLY corrected valid JSON matching the schema:\n{json_schema}"
                    )
        assert last_error is not None
        raise ValueError(f"Structured output validation failed after {retries + 1} attempts: {last_error}") from last_error

    def checkpoint(self, label: str = "") -> str:
        """Capture a snapshot of conversation history and shared blackboard state."""
        return self.checkpoints.create(
            label=label or f"checkpoint-{len(self.checkpoints.list_checkpoints()) + 1}",
            messages=self.memory.get_messages(),
            blackboard=self.blackboard.snapshot(),
        )

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        return self.checkpoints.list_checkpoints()

    async def rewind(self, checkpoint_id: str) -> Dict[str, Any]:
        """Time-travel rollback of conversation memory and blackboard to a saved checkpoint."""
        snap = self.checkpoints.get(checkpoint_id)
        self.memory.clear()
        for msg in snap.messages:
            self.memory.add_message(
                msg["role"],
                msg.get("content", ""),
                tool_calls=msg.get("tool_calls"),
                tool_call_id=msg.get("tool_call_id"),
            )
        self.blackboard.restore(snap.blackboard)
        meta = snap.metadata()
        await self.event_bus.emit(
            "on_session_rewound", {"session_id": self.session_id, **meta}
        )
        return meta

    async def process_audio(
        self,
        audio_data: Any,
        sample_rate: Optional[int] = None,
        agentic_mode: bool = True,
    ):
        """Run STT -> AgentEngine -> optional TTS directly on this session."""
        await self.compact()
        sr = sample_rate or self.config.audio_sample_rate
        return await self.engine.process_audio(audio_data, sr, agentic_mode=agentic_mode)

    async def connect_mcp_servers(self) -> List[str]:
        """Connect configured MCP servers and register their tools under PermissionPolicy."""
        return await self.mcp_manager.connect_and_register(self.registry)

    async def spawn_subagent(
        self,
        task: str,
        *,
        model: Optional[str] = None,
        permission_level: PermissionLevel | str = PermissionLevel.READ_ONLY,
        cwd: Optional[str] = None,
        agent_name: Optional[str] = None,
        system_prompt: Optional[str] = None,
        llm: Optional[BaseLLMAdapter] = None,
        builtins: Optional[List[str]] = None,
        enable_terminal_tool: bool = False,
        max_iterations: Optional[int] = None,
        agentic_mode: bool = True,
    ) -> str:
        """
        Spawn an isolated child AgentSession with its own session_id, cwd, optional
        config-driven model alias, and restricted permission profile (defaults to `read_only`).
        """
        sub_id = f"{self.session_id}__sub_{uuid.uuid4().hex[:6]}"
        sub_cwd = os.path.abspath(cwd or self.cwd)
        if llm is not None:
            sub_llm = llm
        elif model is not None:
            sub_llm = self.model_catalog.resolve(model, for_subagent=True)
        else:
            sub_llm = self.engine.llm

        await self.event_bus.emit(
            "on_subagent_start",
            {
                "parent_session_id": self.session_id,
                "subagent_session_id": sub_id,
                "model_alias": model,
                "permission_level": (
                    permission_level.value
                    if isinstance(permission_level, PermissionLevel)
                    else str(permission_level)
                ),
                "cwd": sub_cwd,
                "task": task,
            },
        )

        async with AgentSession(
            llm=sub_llm,
            session_id=sub_id,
            agent_name=agent_name or self.agent_name,
            system_prompt=system_prompt,
            cwd=sub_cwd,
            data_dir=self.store.data_dir if self.store else None,
            builtins=builtins if builtins is not None else ["file_system", "system"],
            enable_terminal_tool=enable_terminal_tool,
            permission_level=permission_level,
            approval_callback=self.policy.approval_callback,
            approval_handler=self.policy.approval_handler,
            max_iterations=max_iterations or self.config.max_agentic_iterations,
            config=self.config,
            broker=self.broker,
            model_catalog=self.model_catalog,
        ) as sub_session:
            result = await sub_session.chat(task, agentic_mode=agentic_mode)

        await self.event_bus.emit(
            "on_subagent_end",
            {
                "parent_session_id": self.session_id,
                "subagent_session_id": sub_id,
                "result": result,
            },
        )
        return result

    async def spawn_background_subagent(
        self,
        task: str,
        *,
        role: str = "worker",
        model: Optional[str] = None,
        permission_level: PermissionLevel | str = PermissionLevel.READ_ONLY,
        cwd: Optional[str] = None,
        agent_name: Optional[str] = None,
        system_prompt: Optional[str] = None,
        llm: Optional[BaseLLMAdapter] = None,
        builtins: Optional[List[str]] = None,
        enable_terminal_tool: bool = False,
        max_iterations: Optional[int] = None,
        agentic_mode: bool = True,
    ) -> str:
        """Launch a non-blocking background subagent and immediately return its subagent_id."""
        return await self.subagents.spawn_background(
            task,
            role=role,
            model=model,
            permission_level=permission_level,
            cwd=cwd,
            agent_name=agent_name,
            system_prompt=system_prompt,
            llm=llm,
            builtins=builtins,
            enable_terminal_tool=enable_terminal_tool,
            max_iterations=max_iterations,
            agentic_mode=agentic_mode,
        )

    async def send_agent_message(self, recipient_id: str, content: str) -> Dict[str, Any]:
        """Send a message to a peer agent, parent agent, or continue an existing subagent."""
        if recipient_id in self.subagents.records:
            await self.subagents.continue_subagent(recipient_id, content)
            return {"status": "dispatched", "recipient_id": recipient_id}
        msg = await self.broker.send(self.session_id, recipient_id, content, kind="message")
        return msg.to_dict()

    def list_subagents(self) -> List[Dict[str, Any]]:
        return self.subagents.list_subagents()

    def get_subagent_status(self, subagent_id: str) -> Dict[str, Any]:
        return self.subagents.get_status(subagent_id)

    def get_subagent_messages(self, subagent_id: str) -> List[Dict[str, Any]]:
        return self.subagents.get_messages(subagent_id)

    async def cancel_subagent(self, subagent_id: str) -> bool:
        return await self.subagents.cancel(subagent_id)

    async def kill_subagent(self, subagent_id: str) -> bool:
        return await self.subagents.kill(subagent_id)

    def enable_messaging_tool(self) -> None:
        """Register `send_message` so this agent can message its parent or peer agents."""
        session = self

        async def send_message(recipient_id: str, content: str) -> str:
            """Send a message to another agent (parent or peer) by its session/subagent ID."""
            res = await session.send_agent_message(recipient_id, content)
            return json.dumps(res)

        self.registry.register(send_message, category="custom")

    def enable_delegation_tool(
        self, default_permission: PermissionLevel | str = PermissionLevel.READ_ONLY
    ) -> None:
        """Optionally register a `delegate_task` tool so the LLM can spawn isolated subagents."""
        session = self
        default_perm = (
            default_permission.value
            if isinstance(default_permission, PermissionLevel)
            else str(default_permission)
        )

        async def delegate_task(
            task: str,
            permission_level: str = default_perm,
            model: Optional[str] = None,
        ) -> str:
            """Delegate a focused subtask to an isolated subagent with optional config-allowed model."""
            return await session.spawn_subagent(
                task, permission_level=permission_level, model=model
            )

        self.registry.register(delegate_task, category="custom")

    def enable_multi_agent_tools(
        self, default_permission: PermissionLevel | str = PermissionLevel.READ_ONLY
    ) -> None:
        """Register full async multi-agent toolset (spawn_background, send_message, list/status/messages/cancel)."""
        session = self
        default_perm = (
            default_permission.value
            if isinstance(default_permission, PermissionLevel)
            else str(default_permission)
        )
        self.enable_messaging_tool()

        async def spawn_subagent_bg(
            task: str,
            role: str = "worker",
            model: Optional[str] = None,
            permission_level: str = default_perm,
        ) -> str:
            """Launch a non-blocking background subagent and return its subagent_id immediately."""
            sid = await session.spawn_background_subagent(
                task, role=role, model=model, permission_level=permission_level
            )
            return json.dumps({"subagent_id": sid, "status": "running"})

        def list_subagents_tool() -> str:
            """List all spawned subagents and their live status."""
            return json.dumps(session.list_subagents())

        def inspect_subagent_messages(subagent_id: str) -> str:
            """Inspect the full conversation history of a spawned subagent."""
            return json.dumps(session.get_subagent_messages(subagent_id))

        async def cancel_subagent_tool(subagent_id: str) -> str:
            """Cancel a running background subagent."""
            ok = await session.cancel_subagent(subagent_id)
            return json.dumps({"subagent_id": subagent_id, "cancelled": ok})

        self.registry.register(spawn_subagent_bg, category="custom")
        self.registry.register(list_subagents_tool, category="read")
        self.registry.register(inspect_subagent_messages, category="read")
        self.registry.register(cancel_subagent_tool, category="custom")

    async def stream_events(
        self,
        *,
        event_types: Optional[List[str]] = None,
        output_format: str = "raw",
        stop_event: Optional[asyncio.Event] = None,
    ) -> AsyncIterator[Any]:
        """
        Unified event stream for IDE, WebSocket, or SSE integrations.
        `output_format`: "raw" (SynapseEvent), "dict", "jsonl", or "sse".
        """
        async for ev in self.event_bus.stream(
            event_types=event_types,
            output_format=output_format,
            stop_event=stop_event,
            session_id=self.session_id,
        ):
            yield ev

    async def start_background_command(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        name: Optional[str] = None,
    ) -> str:
        """Start a non-blocking background shell task under PermissionPolicy."""
        return await self.background_tasks.start_command(command, cwd=cwd, env=env, name=name)

    def list_background_tasks(self) -> List[Dict[str, Any]]:
        return self.background_tasks.list_tasks()

    def get_background_task_status(self, task_id: str, tail: int = 20) -> Dict[str, Any]:
        return self.background_tasks.get_status(task_id, tail=tail)

    async def send_background_input(self, task_id: str, data: str) -> None:
        await self.background_tasks.send_input(task_id, data)

    async def kill_background_task(self, task_id: str) -> bool:
        return await self.background_tasks.kill(task_id)

    async def close(self) -> None:
        """Summarize into global memory (if enabled) and cleanly close tasks, subagents, MCP, terminal & DB resources."""
        await self.background_tasks.close_all()
        for t in list(self._auto_wake_tasks):
            if not t.done():
                t.cancel()
        self._auto_wake_tasks.clear()
        await self.subagents.close_all()
        self.broker.unregister(self.session_id)
        await self.mcp_manager.close()
        if self.global_memory is not None:
            summarizer_prompt = None
            if self.store is not None:
                try:
                    summarizer_prompt = self.store.load_agent_prompt(self.config.summarizer_agent_name)
                except FileNotFoundError:
                    summarizer_prompt = None
            summarizer = SessionSummarizer(
                llm=self.summarizer_llm,
                global_memory=self.global_memory,
                system_prompt=summarizer_prompt,
            )
            saved_facts = await summarizer.summarize_and_store(
                session_id=self.session_id,
                messages=self.memory.get_messages(),
            )
            if saved_facts:
                await self.event_bus.emit(
                    "on_global_memory_updated",
                    {"session_id": self.session_id, "facts": saved_facts},
                )
            self.global_memory.close()

        await self.terminal.close()
        if isinstance(self.memory, SQLiteMemory):
            self.memory.close()

    async def __aenter__(self) -> "AgentSession":
        if self.mcp_manager.server_configs:
            await self.connect_mcp_servers()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
