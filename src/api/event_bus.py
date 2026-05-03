"""In-process event bus for pushing pipeline events to WebSocket clients."""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Any


class EventBus:
    """Simple async pub-sub bus. WebSocket connections subscribe; pipeline publishes."""

    def __init__(self, history_size: int = 100):
        self._subscribers: list[asyncio.Queue] = []
        self._history: deque = deque(maxlen=history_size)
        self._lock = asyncio.Lock()

    async def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        async with self._lock:
            self._subscribers.append(q)
            for evt in list(self._history):
                try:
                    q.put_nowait(evt)
                except asyncio.QueueFull:
                    break
        return q

    async def unsubscribe(self, q: asyncio.Queue):
        async with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    async def publish(self, event: dict[str, Any]):
        async with self._lock:
            self._history.append(event)
            for q in list(self._subscribers):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    pass


event_bus = EventBus()
