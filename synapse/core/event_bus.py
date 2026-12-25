import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Dict, Iterable, List, Optional, Set


@dataclass
class SynapseEvent:
    """Normalized event envelope for raw, JSONL, or SSE streaming to host IDEs/assistants."""

    event_id: str
    type: str
    payload: Any
    timestamp: float = field(default_factory=time.time)
    session_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "type": self.type,
            "session_id": self.session_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }

    def to_jsonl(self) -> str:
        return json.dumps(self.to_dict(), default=str, ensure_ascii=False) + "\n"

    def to_sse(self) -> str:
        data = json.dumps(self.to_dict(), default=str, ensure_ascii=False)
        return f"id: {self.event_id}\nevent: {self.type}\ndata: {data}\n\n"


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[str, List[Callable[..., Any]]] = {}
        self._wildcard_subscribers: List[Callable[[SynapseEvent], Any]] = []

    def subscribe(self, event: str, handler: Callable[..., Any]) -> None:
        if event not in self._subscribers:
            self._subscribers[event] = []
        self._subscribers[event].append(handler)

    def unsubscribe(self, event: str, handler: Callable[..., Any]) -> None:
        if event in self._subscribers and handler in self._subscribers[event]:
            self._subscribers[event].remove(handler)

    def subscribe_all(self, handler: Callable[[SynapseEvent], Any]) -> None:
        """Subscribe to every event emitted on this EventBus as a normalized `SynapseEvent`."""
        if handler not in self._wildcard_subscribers:
            self._wildcard_subscribers.append(handler)

    def unsubscribe_all(self, handler: Callable[[SynapseEvent], Any]) -> None:
        if handler in self._wildcard_subscribers:
            self._wildcard_subscribers.remove(handler)

    @staticmethod
    def _normalize_payload(args: tuple, kwargs: dict) -> Any:
        if kwargs and not args:
            return dict(kwargs)
        if len(args) == 1 and not kwargs:
            return args[0]
        if args and not kwargs:
            return list(args)
        if args and kwargs:
            return {"args": list(args), "kwargs": dict(kwargs)}
        return None

    async def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        handlers = list(self._subscribers.get(event, []))
        tasks = []
        for handler in handlers:
            if asyncio.iscoroutinefunction(handler):
                tasks.append(asyncio.create_task(handler(*args, **kwargs)))
            else:
                handler(*args, **kwargs)

        if self._wildcard_subscribers:
            payload = self._normalize_payload(args, kwargs)
            session_id = ""
            if isinstance(payload, dict) and "session_id" in payload:
                session_id = str(payload["session_id"])
            envelope = SynapseEvent(
                event_id=f"ev-{uuid.uuid4().hex[:10]}",
                type=event,
                payload=payload,
                session_id=session_id,
            )
            for wh in list(self._wildcard_subscribers):
                if asyncio.iscoroutinefunction(wh):
                    tasks.append(asyncio.create_task(wh(envelope)))
                else:
                    wh(envelope)

        if tasks:
            await asyncio.gather(*tasks)

    async def stream(
        self,
        *,
        event_types: Optional[Iterable[str]] = None,
        output_format: str = "raw",  # "raw" (SynapseEvent) | "dict" | "jsonl" | "sse"
        stop_event: Optional[asyncio.Event] = None,
        session_id: str = "",
        poll_timeout_sec: float = 0.2,
    ) -> AsyncIterator[Any]:
        """
        Async generator streaming all matching events for IDE/WebSocket/SSE integrations.
        """
        allowed: Optional[Set[str]] = set(event_types) if event_types is not None else None
        q: "asyncio.Queue[SynapseEvent]" = asyncio.Queue()

        def _sink(ev: SynapseEvent) -> None:
            if allowed is not None and ev.type not in allowed:
                return
            if session_id and not ev.session_id:
                ev.session_id = session_id
            q.put_nowait(ev)

        self.subscribe_all(_sink)
        try:
            while stop_event is None or not stop_event.is_set():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=poll_timeout_sec)
                except asyncio.TimeoutError:
                    continue

                if output_format == "raw":
                    yield ev
                elif output_format == "dict":
                    yield ev.to_dict()
                elif output_format == "jsonl":
                    yield ev.to_jsonl()
                elif output_format == "sse":
                    yield ev.to_sse()
                else:
                    raise ValueError(
                        f"Unknown output_format '{output_format}'. Expected raw, dict, jsonl, or sse."
                    )
        finally:
            self.unsubscribe_all(_sink)
