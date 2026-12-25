import copy
import inspect
import time
from typing import Any, Callable, Dict, List, Optional

from synapse.core.event_bus import EventBus


class SessionBlackboard:
    """
    Shared structured key-value state accessible across a parent AgentSession
    and all of its parallel subagents.
    """

    def __init__(self, event_bus: Optional[EventBus] = None) -> None:
        self._data: Dict[str, Any] = {}
        self._meta: Dict[str, Dict[str, Any]] = {}
        self._watchers: Dict[str, List[Callable[[str, Any, Optional[str]], Any]]] = {}
        self.event_bus = event_bus

    async def set_state(self, key: str, value: Any, *, author: Optional[str] = None) -> None:
        self._data[key] = value
        self._meta[key] = {"author": author, "updated_at": time.time()}

        for cb in list(self._watchers.get(key, [])) + list(self._watchers.get("*", [])):
            res = cb(key, value, author)
            if inspect.isawaitable(res):
                await res

        if self.event_bus is not None:
            await self.event_bus.emit(
                "on_blackboard_updated",
                {"key": key, "value": value, "author": author},
            )

    def get_state(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def delete_state(self, key: str) -> bool:
        existed = key in self._data
        self._data.pop(key, None)
        self._meta.pop(key, None)
        return existed

    def keys(self) -> List[str]:
        return sorted(self._data.keys())

    def watch(self, key: str, callback: Callable[[str, Any, Optional[str]], Any]) -> None:
        """Watch a specific key (or '*' for all keys) for updates."""
        self._watchers.setdefault(key, []).append(callback)

    def snapshot(self) -> Dict[str, Any]:
        return copy.deepcopy(self._data)

    def restore(self, snapshot: Dict[str, Any]) -> None:
        self._data = copy.deepcopy(snapshot)
        self._meta = {k: {"author": "checkpoint", "updated_at": time.time()} for k in self._data}
