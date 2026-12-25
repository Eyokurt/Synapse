import asyncio
import inspect
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional


class SubagentStatus(str, Enum):
    RUNNING = "running"
    IDLE = "idle"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class AgentMessage:
    """Message routed between parent, peer subagents, and background tasks via AgentBroker."""

    message_id: str
    sender_id: str
    recipient_id: str
    content: str
    kind: str = "message"  # "message" | "completion" | "task_completed" | "system"
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_id": self.message_id,
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "content": self.content,
            "kind": self.kind,
            "timestamp": self.timestamp,
            "metadata": dict(self.metadata),
        }


class AgentBroker:
    """
    In-process async message broker connecting a parent AgentSession and all
    of its spawned subagents (parent <-> child and peer <-> peer).
    """

    def __init__(self) -> None:
        self._inboxes: Dict[str, "asyncio.Queue[AgentMessage]"] = {}
        self._history: Dict[str, List[AgentMessage]] = {}
        self._listeners: Dict[str, List[Callable[[AgentMessage], Any]]] = {}

    def register(
        self,
        agent_id: str,
        on_message: Optional[Callable[[AgentMessage], Any]] = None,
    ) -> None:
        self._inboxes.setdefault(agent_id, asyncio.Queue())
        self._history.setdefault(agent_id, [])
        self._listeners.setdefault(agent_id, [])
        if on_message is not None and on_message not in self._listeners[agent_id]:
            self._listeners[agent_id].append(on_message)

    def unregister(self, agent_id: str) -> None:
        self._inboxes.pop(agent_id, None)
        self._listeners.pop(agent_id, None)

    def list_agents(self) -> List[str]:
        return sorted(self._inboxes.keys())

    async def send(
        self,
        sender_id: str,
        recipient_id: str,
        content: str,
        *,
        kind: str = "message",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentMessage:
        if recipient_id not in self._inboxes:
            raise ValueError(
                f"Recipient agent '{recipient_id}' is not registered in AgentBroker. "
                f"Active agents: {self.list_agents()}"
            )
        msg = AgentMessage(
            message_id=f"msg-{uuid.uuid4().hex[:8]}",
            sender_id=sender_id,
            recipient_id=recipient_id,
            content=content,
            kind=kind,
            metadata=dict(metadata or {}),
        )
        await self._inboxes[recipient_id].put(msg)
        self._history[recipient_id].append(msg)

        for listener in list(self._listeners.get(recipient_id, [])):
            res = listener(msg)
            if inspect.isawaitable(res):
                await res
        return msg

    def drain_inbox(self, agent_id: str) -> List[AgentMessage]:
        """Non-blocking drain of all unread messages for `agent_id`."""
        q = self._inboxes.get(agent_id)
        if q is None:
            return []
        drained: List[AgentMessage] = []
        while True:
            try:
                drained.append(q.get_nowait())
            except asyncio.QueueEmpty:
                break
        return drained

    def get_inbox_history(self, agent_id: str) -> List[Dict[str, Any]]:
        return [m.to_dict() for m in self._history.get(agent_id, [])]


@dataclass
class SubagentRecord:
    """Tracks the live state, session handle, asyncio task, and output of a subagent."""

    subagent_id: str
    parent_session_id: str
    role: str
    model_alias: Optional[str]
    permission_level: str
    cwd: str
    session: Any
    status: SubagentStatus = SubagentStatus.RUNNING
    task: Optional[asyncio.Task] = None
    result: Optional[str] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "subagent_id": self.subagent_id,
            "parent_session_id": self.parent_session_id,
            "role": self.role,
            "model_alias": self.model_alias,
            "permission_level": self.permission_level,
            "cwd": self.cwd,
            "status": self.status.value,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class SubagentManager:
    """
    Manages parallel background subagents for a parent AgentSession:
    - Non-blocking `spawn_background()` returning `subagent_id` immediately
    - Live status & conversation history inspection (`list_subagents`, `get_status`, `get_messages`)
    - Continuing an idle/completed subagent with follow-up messages (`send_message`)
    - Automatic completion notification into parent's AgentBroker inbox & EventBus
    """

    def __init__(self, parent_session: Any) -> None:
        self.parent = parent_session
        self.records: Dict[str, SubagentRecord] = {}

    async def spawn_background(
        self,
        task: str,
        *,
        role: str = "worker",
        model: Optional[str] = None,
        permission_level: Any = None,
        cwd: Optional[str] = None,
        agent_name: Optional[str] = None,
        system_prompt: Optional[str] = None,
        llm: Optional[Any] = None,
        builtins: Optional[List[str]] = None,
        enable_terminal_tool: bool = False,
        max_iterations: Optional[int] = None,
        agentic_mode: bool = True,
    ) -> str:
        import os
        from synapse.core.security import PermissionLevel
        from synapse.core.session import AgentSession

        perm = permission_level if permission_level is not None else PermissionLevel.READ_ONLY
        perm_str = perm.value if isinstance(perm, PermissionLevel) else str(perm)
        sub_id = f"{self.parent.session_id}__sub_{uuid.uuid4().hex[:6]}"
        sub_cwd = os.path.abspath(cwd or self.parent.cwd)

        if llm is not None:
            sub_llm = llm
        elif model is not None:
            sub_llm = self.parent.model_catalog.resolve(model, for_subagent=True)
        else:
            sub_llm = self.parent.engine.llm

        sub_session = AgentSession(
            llm=sub_llm,
            session_id=sub_id,
            agent_name=agent_name or self.parent.agent_name,
            system_prompt=system_prompt,
            cwd=sub_cwd,
            data_dir=self.parent.store.data_dir if self.parent.store else None,
            builtins=builtins if builtins is not None else ["file_system", "system"],
            enable_terminal_tool=enable_terminal_tool,
            permission_level=perm,
            approval_callback=self.parent.policy.approval_callback,
            approval_handler=self.parent.policy.approval_handler,
            max_iterations=max_iterations or self.parent.config.max_agentic_iterations,
            config=self.parent.config,
            broker=self.parent.broker,
            model_catalog=self.parent.model_catalog,
        )
        # Share blackboard if parent has one
        if hasattr(self.parent, "blackboard") and self.parent.blackboard is not None:
            sub_session.blackboard = self.parent.blackboard
        sub_session.enable_messaging_tool()

        record = SubagentRecord(
            subagent_id=sub_id,
            parent_session_id=self.parent.session_id,
            role=role,
            model_alias=model,
            permission_level=perm_str,
            cwd=sub_cwd,
            session=sub_session,
            status=SubagentStatus.RUNNING,
        )
        self.records[sub_id] = record

        await self.parent.event_bus.emit(
            "on_subagent_start",
            {
                "parent_session_id": self.parent.session_id,
                "subagent_session_id": sub_id,
                "role": role,
                "model_alias": model,
                "permission_level": perm_str,
                "cwd": sub_cwd,
                "task": task,
                "background": True,
            },
        )

        record.task = asyncio.create_task(
            self._run_turn(record, task, agentic_mode=agentic_mode),
            name=f"synapse-subagent-{sub_id}",
        )
        return sub_id

    async def _run_turn(
        self, record: SubagentRecord, prompt: str, *, agentic_mode: bool = True
    ) -> None:
        record.status = SubagentStatus.RUNNING
        record.updated_at = time.time()
        try:
            result = await record.session.chat(prompt, agentic_mode=agentic_mode)
            record.result = result
            record.error = None
            record.status = SubagentStatus.COMPLETED
            record.updated_at = time.time()

            await self.parent.broker.send(
                sender_id=record.subagent_id,
                recipient_id=self.parent.session_id,
                content=result,
                kind="completion",
                metadata={"role": record.role, "status": record.status.value},
            )
            await self.parent.event_bus.emit(
                "on_subagent_completed",
                record.to_dict(),
            )
            await self.parent.event_bus.emit(
                "on_subagent_end",
                {
                    "parent_session_id": self.parent.session_id,
                    "subagent_session_id": record.subagent_id,
                    "status": record.status.value,
                    "result": result,
                },
            )
        except asyncio.CancelledError:
            record.status = SubagentStatus.CANCELLED
            record.updated_at = time.time()
            await self.parent.event_bus.emit("on_subagent_cancelled", record.to_dict())
            raise
        except Exception as exc:
            record.error = str(exc)
            record.status = SubagentStatus.FAILED
            record.updated_at = time.time()
            await self.parent.broker.send(
                sender_id=record.subagent_id,
                recipient_id=self.parent.session_id,
                content=f"Subagent failed: {exc}",
                kind="completion",
                metadata={"role": record.role, "status": record.status.value, "error": str(exc)},
            )
            await self.parent.event_bus.emit("on_subagent_failed", record.to_dict())

    async def continue_subagent(
        self, subagent_id: str, message: str, *, agentic_mode: bool = True
    ) -> None:
        """Send a follow-up prompt to an existing subagent (resumes it in background if idle/completed)."""
        if subagent_id not in self.records:
            raise ValueError(f"Unknown subagent '{subagent_id}'.")
        record = self.records[subagent_id]
        if record.task and not record.task.done():
            # Subagent is currently busy; deliver into its inbox
            await self.parent.broker.send(
                sender_id=self.parent.session_id,
                recipient_id=subagent_id,
                content=message,
                kind="message",
            )
            return
        record.task = asyncio.create_task(
            self._run_turn(record, message, agentic_mode=agentic_mode),
            name=f"synapse-subagent-{subagent_id}",
        )

    async def wait(self, subagent_id: str, timeout: Optional[float] = None) -> Dict[str, Any]:
        if subagent_id not in self.records:
            raise ValueError(f"Unknown subagent '{subagent_id}'.")
        record = self.records[subagent_id]
        if record.task is not None:
            await asyncio.wait_for(asyncio.shield(record.task), timeout=timeout)
        return record.to_dict()

    def list_subagents(self) -> List[Dict[str, Any]]:
        return [rec.to_dict() for rec in self.records.values()]

    def get_status(self, subagent_id: str) -> Dict[str, Any]:
        if subagent_id not in self.records:
            raise ValueError(f"Unknown subagent '{subagent_id}'.")
        return self.records[subagent_id].to_dict()

    def get_messages(self, subagent_id: str) -> List[Dict[str, Any]]:
        if subagent_id not in self.records:
            raise ValueError(f"Unknown subagent '{subagent_id}'.")
        return list(self.records[subagent_id].session.memory.get_messages())

    async def cancel(self, subagent_id: str) -> bool:
        rec = self.records.get(subagent_id)
        if rec is None:
            return False
        if rec.task and not rec.task.done():
            rec.task.cancel()
            try:
                await rec.task
            except asyncio.CancelledError:
                pass
        if rec.status != SubagentStatus.CANCELLED:
            rec.status = SubagentStatus.CANCELLED
            rec.updated_at = time.time()
            await self.parent.event_bus.emit("on_subagent_cancelled", rec.to_dict())
        return True

    async def kill(self, subagent_id: str) -> bool:
        rec = self.records.pop(subagent_id, None)
        if rec is None:
            return False
        if rec.task and not rec.task.done():
            rec.task.cancel()
            try:
                await rec.task
            except asyncio.CancelledError:
                pass
        await rec.session.close()
        return True

    async def close_all(self) -> None:
        for sid in list(self.records.keys()):
            await self.kill(sid)
