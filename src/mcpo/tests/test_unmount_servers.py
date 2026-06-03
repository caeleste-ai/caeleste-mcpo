import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI

from mcpo.main import unmount_servers


def mount_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.router.routes if hasattr(route, "path")]


def test_unmount_servers_removes_mount_route():
    app = FastAPI()
    app.mount("/old", FastAPI())

    unmount_servers(app, "/", ["old"])

    assert "/old" not in mount_paths(app)


def test_unmount_servers_invalidates_openapi_schema():
    app = FastAPI()
    app.mount("/old", FastAPI())
    app.openapi_schema = {"openapi": "3.1.0"}

    unmount_servers(app, "/", ["old"])

    assert app.openapi_schema is None


def test_unmount_servers_route_count_decreases_by_unmounted_servers():
    app = FastAPI()
    app.mount("/one", FastAPI())
    app.mount("/two", FastAPI())
    app.mount("/kept", FastAPI())
    route_count = len(app.router.routes)

    unmount_servers(app, "/", ["one", "two"])

    assert len(app.router.routes) == route_count - 2
    assert "/kept" in mount_paths(app)


@pytest.mark.asyncio
async def test_unmount_servers_closes_stored_lifespan_context():
    closed = False

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal closed
        yield
        closed = True

    app = FastAPI()
    sub_app = FastAPI(lifespan=lifespan)
    app.mount("/old", sub_app)
    ctx = lifespan(sub_app)
    await ctx.__aenter__()
    app.state.active_lifespans = {"old": ctx}

    unmount_servers(app, "/", ["old"])

    assert "old" not in app.state.active_lifespans
    await asyncio.sleep(0)
    assert closed
