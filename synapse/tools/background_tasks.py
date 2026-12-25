import asyncio
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional


@dataclass
class BackgroundTaskRecord:
    task_id: str
    name: str
    command: str
    cwd: str
    status: str = "running"  # "running" | "completed" | "failed" | "killed"
    exit_code: Optional[int] = None
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    logs: Deque[str] = field(default_factory=lambda: deque(maxlen=500))
    process: Optional[asyncio.subprocess.Process] = None
    runner_task: Optional[asyncio.Task] = None

    def to_dict(self, tail: int = 20) -> Dict[str, Any]:
        recent = list(self.logs)[-tail:] if tail > 0 else []
        return {
            "task_id": self.task_id,
            "name": self.name,
            "command": self.command,
            "cwd": self.cwd,
            "status": self.status,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "recent_logs": recent,
        }


class BackgroundTaskManager:
    """
    Non-blocking background shell task runner for an AgentSession.
    Enforces PermissionPolicy on command start, captures live stdout/stderr logs,
    supports `send_input` and `kill`, and notifies the parent AgentBroker inbox on completion.
    """

    def __init__(self, session: Any) -> None:
        self.session = session
        self.tasks: Dict[str, BackgroundTaskRecord] = {}

    async def start_command(
        self,
        command: str,
        *,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        name: Optional[str] = None,
    ) -> str:
        # Enforce PermissionPolicy just like run_command
        allowed, reason = await self.session._guard_tool_call(
            "run_command", {"command": command}
        )
        if not allowed:
            raise PermissionError(reason)

        task_id = f"bg-{uuid.uuid4().hex[:8]}"
        effective_cwd = os.path.abspath(cwd or self.session.cwd)
        effective_env = dict(os.environ)
        if env:
            effective_env.update(env)

        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=effective_cwd,
            env=effective_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        record = BackgroundTaskRecord(
            task_id=task_id,
            name=name or command[:40],
            command=command,
            cwd=effective_cwd,
            process=proc,
        )
        self.tasks[task_id] = record

        await self.session.event_bus.emit(
            "on_background_task_started",
            {"session_id": self.session.session_id, **record.to_dict(tail=0)},
        )

        record.runner_task = asyncio.create_task(
            self._monitor(record), name=f"synapse-bgtask-{task_id}"
        )
        return task_id

    async def _pump_stream(
        self, record: BackgroundTaskRecord, stream: Optional[asyncio.StreamReader], label: str
    ) -> None:
        if stream is None:
            return
        while True:
            line = await stream.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip("\r\n")
            record.logs.append(f"[{label}] {text}")
            await self.session.event_bus.emit(
                "on_background_task_output",
                {
                    "session_id": self.session.session_id,
                    "task_id": record.task_id,
                    "stream": label,
                    "data": text,
                },
            )

    async def _monitor(self, record: BackgroundTaskRecord) -> None:
        assert record.process is not None
        try:
            await asyncio.gather(
                self._pump_stream(record, record.process.stdout, "stdout"),
                self._pump_stream(record, record.process.stderr, "stderr"),
            )
            exit_code = await record.process.wait()
            record.exit_code = exit_code
            record.finished_at = time.time()
            if record.status != "killed":
                record.status = "completed" if exit_code == 0 else "failed"

            summary = (
                f"Background task '{record.name}' ({record.task_id}) finished with "
                f"status={record.status} exit_code={exit_code}."
            )
            if self.session.session_id in self.session.broker.list_agents():
                await self.session.broker.send(
                    sender_id=record.task_id,
                    recipient_id=self.session.session_id,
                    content=summary,
                    kind="task_completed",
                    metadata=record.to_dict(tail=10),
                )
            await self.session.event_bus.emit(
                "on_background_task_completed",
                {"session_id": self.session.session_id, **record.to_dict(tail=10)},
            )
        except asyncio.CancelledError:
            record.status = "killed"
            record.finished_at = time.time()
            raise

    async def send_input(self, task_id: str, data: str) -> None:
        rec = self.tasks.get(task_id)
        if rec is None or rec.process is None or rec.process.stdin is None:
            raise ValueError(f"Background task '{task_id}' is not accepting input.")
        rec.process.stdin.write(data.encode("utf-8"))
        await rec.process.stdin.drain()

    async def wait(self, task_id: str, timeout: Optional[float] = None) -> Dict[str, Any]:
        rec = self.tasks.get(task_id)
        if rec is None:
            raise ValueError(f"Unknown background task '{task_id}'.")
        if rec.runner_task is not None:
            await asyncio.wait_for(asyncio.shield(rec.runner_task), timeout=timeout)
        return rec.to_dict()

    def get_status(self, task_id: str, tail: int = 20) -> Dict[str, Any]:
        rec = self.tasks.get(task_id)
        if rec is None:
            raise ValueError(f"Unknown background task '{task_id}'.")
        return rec.to_dict(tail=tail)

    def read_logs(self, task_id: str, tail: int = 50) -> List[str]:
        rec = self.tasks.get(task_id)
        if rec is None:
            raise ValueError(f"Unknown background task '{task_id}'.")
        return list(rec.logs)[-tail:]

    def list_tasks(self) -> List[Dict[str, Any]]:
        return [rec.to_dict(tail=5) for rec in self.tasks.values()]

    async def kill(self, task_id: str) -> bool:
        rec = self.tasks.get(task_id)
        if rec is None:
            return False
        rec.status = "killed"
        if rec.process is not None and rec.process.returncode is None:
            rec.process.terminate()
            try:
                await asyncio.wait_for(rec.process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                rec.process.kill()
        if rec.runner_task is not None and not rec.runner_task.done():
            rec.runner_task.cancel()
            try:
                await rec.runner_task
            except asyncio.CancelledError:
                pass
        return True

    async def close_all(self) -> None:
        for tid in list(self.tasks.keys()):
            await self.kill(tid)
