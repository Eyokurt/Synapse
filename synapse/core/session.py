import os
import uuid
from typing import Any, Dict, List, Optional

from synapse.config import SynapseConfig
from synapse.core.engine import AgentEngine
from synapse.core.event_bus import EventBus
from synapse.core.memory import Memory
from synapse.core.persistent_memory import SQLiteMemory
from synapse.core.security import (
    ApprovalCallback,
    PermissionLevel,
    PermissionPolicy,
    SecurityConfig,
)
from synapse.core.store import SynapseStore
from synapse.llm.base import BaseLLMAdapter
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

        self.policy = PermissionPolicy(config=resolved_sec, approval_callback=approval_callback)

        # Memory
        effective_db = db_path or (self.store.memory_db_path if self.store else None)
        if effective_db:
            self.memory = SQLiteMemory(db_path=effective_db, session_id=self.session_id)
        else:
            self.memory = Memory()

        # Build system prompt from agent_name + global/session skills (or explicit override)
        self._explicit_system_prompt = system_prompt
        self.skills: Dict[str, str] = {}
        composed_prompt = self._compose_system_prompt()
        if composed_prompt and not self.memory.get_messages():
            self.memory.add_message("system", composed_prompt)

        # Tools & security guard
        if builtins:
            self.registry.register_builtins(builtins)

        self.terminal = SessionTerminal(
            session_id=self.session_id,
            cwd=self.cwd,
            env=env,
            event_bus=self.event_bus,
            default_timeout=self.config.terminal_default_timeout_sec,
            max_output_chars=self.config.terminal_max_output_chars,
        )

        if enable_terminal_tool:
            self._register_terminal_tool()

        self.registry.before_execute = self._guard_tool_call

        self.engine = AgentEngine(
            llm=llm,
            memory=self.memory,
            event_bus=self.event_bus,
            tool_registry=self.registry,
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

        return "\n\n".join(p for p in parts if p)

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

    async def _guard_tool_call(self, tool_name: str, args: Dict[str, Any]):
        allowed, reason = await self.policy.authorize(tool_name, args, self.cwd)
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

    async def chat(self, user_input: str, agentic_mode: bool = True) -> str:
        """Send a message to this session's agent."""
        return await self.engine.process(user_input, agentic_mode=agentic_mode)

    async def close(self) -> None:
        """Cleanly close the session's terminal and persistent resources."""
        await self.terminal.close()
        if isinstance(self.memory, SQLiteMemory):
            self.memory.conn.close()

    async def __aenter__(self) -> "AgentSession":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
