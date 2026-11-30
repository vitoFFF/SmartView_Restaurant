from __future__ import annotations

import asyncio
import inspect
import threading
from collections import defaultdict
from dataclasses import dataclass, field
import time
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar


@dataclass(frozen=True, slots=True)
class DomainEvent:
    table_id: str
    table_name: str
    timestamp: float = field(default_factory=time.time)


@dataclass(frozen=True, slots=True)
class TableSeated(DomainEvent):
    people_count: int = 0


@dataclass(frozen=True, slots=True)
class GuestSummonedWaiter(DomainEvent):
    people_count: int = 0
    elapsed_seconds: int = 0
    reason: str = ""


@dataclass(frozen=True, slots=True)
class WaiterArrived(DomainEvent):
    dwell_sec: float = 0.0
    delay_sec: Optional[int] = None
    mode: str = "ai_model"


@dataclass(frozen=True, slots=True)
class TableOverdue(DomainEvent):
    elapsed_seconds: int = 0
    people_count: int = 0


@dataclass(frozen=True, slots=True)
class TableNeedsCleaning(DomainEvent):
    dwell_seconds: int = 0


@dataclass(frozen=True, slots=True)
class TableCleaned(DomainEvent):
    reset_delay_sec: Optional[int] = None


E = TypeVar("E", bound=DomainEvent)
EventHandler = Callable[[Any], Any]


class EventBus:
    """Thread-safe synchronous/asynchronous Pub-Sub bus for domain events."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[Type[DomainEvent], List[EventHandler]] = defaultdict(list)
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: Optional[asyncio.AbstractEventLoop]) -> None:
        with self._lock:
            self._loop = loop

    def subscribe(self, event_type: Type[E], handler: Callable[[E], Any]) -> None:
        with self._lock:
            if handler not in self._subscribers[event_type]:
                self._subscribers[event_type].append(handler)

    def unsubscribe(self, event_type: Type[E], handler: Callable[[E], Any]) -> None:
        with self._lock:
            handlers = self._subscribers.get(event_type)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def publish(self, event: DomainEvent) -> None:
        with self._lock:
            handlers = list(self._subscribers.get(type(event), ()))
            loop = self._loop

        for handler in handlers:
            try:
                if inspect.iscoroutinefunction(handler):
                    if loop is not None and loop.is_running():
                        asyncio.run_coroutine_threadsafe(handler(event), loop)
                else:
                    res = handler(event)
                    if inspect.isawaitable(res) and loop is not None and loop.is_running():
                        asyncio.run_coroutine_threadsafe(res, loop)
            except Exception as exc:
                print(f"⚠️ [EventBus] Subscriber {handler!r} failed for {type(event).__name__}: {exc}")
