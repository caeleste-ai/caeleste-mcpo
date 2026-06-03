import asyncio
from dataclasses import dataclass, field
from enum import Enum

from fastapi import FastAPI, Request, Response


class RouteState(Enum):
    ACTIVE = "active"
    DRAINING = "draining"
    CLOSED = "closed"


@dataclass
class RouteEntry:
    server_name: str
    state: RouteState = RouteState.ACTIVE
    in_flight: int = 0
    _event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def increment(self) -> None:
        if self.in_flight == 0:
            self._event.clear()
        self.in_flight += 1

    def decrement(self) -> None:
        if self.in_flight > 0:
            self.in_flight -= 1
        if self.in_flight == 0:
            self._event.set()

    async def wait_drained(self, timeout: float) -> bool:
        if self.in_flight == 0:
            return True
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            return False
        return True


def ensure_route_registry(app: FastAPI) -> dict[str, RouteEntry]:
    registry = getattr(app.state, "route_registry", None)
    if registry is None:
        registry = {}
        app.state.route_registry = registry
    return registry


def get_or_create_route_entry(app: FastAPI, server_name: str) -> RouteEntry:
    registry = ensure_route_registry(app)
    entry = registry.get(server_name)
    if entry is None:
        entry = RouteEntry(server_name=server_name)
        registry[server_name] = entry
    return entry


def attach_route_entry(sub_app: FastAPI, entry: RouteEntry) -> None:
    if getattr(sub_app.state, "route_entry_attached", False):
        return

    sub_app.state.route_entry = entry
    sub_app.state.route_entry_attached = True

    @sub_app.middleware("http")
    async def track_route_in_flight(request: Request, call_next) -> Response:
        entry.increment()
        try:
            return await call_next(request)
        finally:
            entry.decrement()
