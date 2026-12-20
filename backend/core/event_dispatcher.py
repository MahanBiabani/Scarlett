
from collections import defaultdict
from typing import Any, Callable


class EventDispatcher:
    def __init__(self):
        self._handlers = defaultdict(list)

    def register(self, event_name: str, handler: Callable):
        if handler not in self._handlers[event_name]:
            self._handlers[event_name].append(handler)

    def unregister(self, event_name: str, handler: Callable):
        handlers = self._handlers.get(event_name, [])

        if handler in handlers:
            handlers.remove(handler)

    async def dispatch(self, event_name: str, event: Any):
        handlers = self._handlers.get(event_name, [])

        if not handlers:
            print(f"[EVENT] No handlers registered for '{event_name}'")
            return

        for handler in handlers.copy():
            try:
                await handler(event)
            except Exception as exc:
                print(f"[EVENT] Error handling '{event_name}': {exc}")

