import asyncio
import os
from dataclasses import dataclass
from typing import AsyncIterator, Dict, List, Optional

from synapse.core.event_bus import EventBus


@dataclass
class TerminalChunk:
    """Single streamed line emitted by a SessionTerminal."""

    session_id: str
    stream: str  # "stdout" | "stderr"
    line: str


@dataclass
class CommandResult:
    """Final result of a completed command in SessionTerminal."""

    command: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False

    def format_for_llm(self, max_chars: int = 8000) -> str:
        parts = [f"exit_code: {self.exit_code}"]
        if self.timed_out:
            parts.append("status: TIMED_OUT")
        if self.stdout:
            parts.append(f"stdout:\n{self.stdout}")
        if self.stderr:
            parts.append(f"stderr:\n{self.stderr}")
        text = "\n".join(parts)
        if len(text) > max_chars:
            return text[:max_chars] + "\n... [output truncated]"
        return text


class SessionTerminal:
    """
    Isolated per-session terminal with live stdout/stderr streaming.

    Supports:
    - Isolated working directory (cwd) and environment variables (env) per session
    - Live streaming via `async for chunk in terminal.stream(cmd)`
    - EventBus broadcasting (`on_terminal_output`) for UI / IDE / WebSocket subscribers
    - Clean process cancellation and teardown via `close()`
    """

    def __init__(
        self,
        session_id: str,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        event_bus: Optional[EventBus] = None,
        default_timeout: float = 30.0,
        max_output_chars: int = 8000,
    ) -> None:
        self.session_id = session_id
        self.cwd = os.path.abspath(cwd or os.getcwd())
        self.env = {**os.environ, **(env or {})}
        self.event_bus = event_bus
        self.default_timeout = default_timeout
        self.max_output_chars = max_output_chars
        self._active_processes: List[asyncio.subprocess.Process] = []
        self._closed = False

    async def stream(
        self,
        command: str,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[TerminalChunk]:
        """Execute a shell command and yield stdout/stderr lines as they arrive."""
        if self._closed:
            raise RuntimeError(f"Terminal for session '{self.session_id}' is closed.")

        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=self.cwd,
            env=self.env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._active_processes.append(proc)

        queue: asyncio.Queue[Optional[TerminalChunk]] = asyncio.Queue()

        async def _pump(reader: Optional[asyncio.StreamReader], stream_name: str) -> None:
            if reader is None:
                return
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                chunk = TerminalChunk(
                    session_id=self.session_id,
                    stream=stream_name,
                    line=line,
                )
                await queue.put(chunk)
                if self.event_bus is not None:
                    await self.event_bus.emit("on_terminal_output", chunk)

        pumps = asyncio.gather(
            _pump(proc.stdout, "stdout"),
            _pump(proc.stderr, "stderr"),
        )

        async def _wait_and_finish() -> None:
            try:
                await asyncio.wait_for(pumps, timeout=timeout or self.default_timeout)
                await proc.wait()
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                await queue.put(
                    TerminalChunk(
                        session_id=self.session_id,
                        stream="stderr",
                        line=f"[timeout after {timeout or self.default_timeout}s]",
                    )
                )
            finally:
                if proc in self._active_processes:
                    self._active_processes.remove(proc)
                await queue.put(None)

        waiter = asyncio.create_task(_wait_and_finish())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if not waiter.done():
                proc.kill()
                waiter.cancel()

    async def run(
        self,
        command: str,
        timeout: Optional[float] = None,
    ) -> CommandResult:
        """Execute a shell command, streaming output to EventBus, and return the full CommandResult."""
        if self._closed:
            raise RuntimeError(f"Terminal for session '{self.session_id}' is closed.")

        stdout_lines: List[str] = []
        stderr_lines: List[str] = []
        timed_out = False

        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=self.cwd,
            env=self.env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._active_processes.append(proc)

        async def _read(reader: Optional[asyncio.StreamReader], stream_name: str, sink: List[str]) -> None:
            if reader is None:
                return
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                sink.append(line)
                if self.event_bus is not None:
                    chunk = TerminalChunk(
                        session_id=self.session_id,
                        stream=stream_name,
                        line=line,
                    )
                    await self.event_bus.emit("on_terminal_output", chunk)

        try:
            await asyncio.wait_for(
                asyncio.gather(
                    _read(proc.stdout, "stdout", stdout_lines),
                    _read(proc.stderr, "stderr", stderr_lines),
                ),
                timeout=timeout or self.default_timeout,
            )
            exit_code = await proc.wait()
        except asyncio.TimeoutError:
            timed_out = True
            proc.kill()
            exit_code = await proc.wait()
        finally:
            if proc in self._active_processes:
                self._active_processes.remove(proc)

        return CommandResult(
            command=command,
            exit_code=exit_code,
            stdout="\n".join(stdout_lines),
            stderr="\n".join(stderr_lines),
            timed_out=timed_out,
        )

    async def close(self) -> None:
        """Terminate any active subprocesses owned by this session."""
        self._closed = True
        for proc in list(self._active_processes):
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
        self._active_processes.clear()
