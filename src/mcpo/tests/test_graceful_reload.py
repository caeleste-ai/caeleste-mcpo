import asyncio
import logging

import httpx
import pytest
from fastapi import FastAPI

from mcpo.main import reload_config_handler
from mcpo.reload_state import RouteState, attach_route_entry, get_or_create_route_entry


def make_sub_app(name: str, response: str, delay: float = 0) -> FastAPI:
    app = FastAPI(title=name)

    @app.get("/value")
    async def value():
        if delay:
            await asyncio.sleep(delay)
        return {"value": response}

    app.state.is_connected = True
    return app


def mount_mock_server(app: FastAPI, name: str, response: str, delay: float = 0) -> None:
    sub_app = make_sub_app(name, response, delay)
    attach_route_entry(sub_app, get_or_create_route_entry(app, name))
    app.mount(f"/{name}", sub_app)


def configure_app(app: FastAPI, config: dict) -> None:
    app.state.config_data = config
    app.state.cors_allow_origins = ["*"]
    app.state.api_key = None
    app.state.strict_auth = False
    app.state.api_dependency = None
    app.state.connection_timeout = None
    app.state.lifespan = None
    app.state.path_prefix = "/"


@pytest.mark.asyncio
async def test_graceful_reload_waits_for_in_flight_request(monkeypatch):
    app = FastAPI()
    configure_app(app, {"mcpServers": {"svc": {"command": "old"}}})
    mount_mock_server(app, "svc", "old", delay=0.05)

    def create_mock_sub_app(*args):
        return make_sub_app(args[0], "new")

    monkeypatch.setattr("mcpo.main.create_sub_app", create_mock_sub_app)
    monkeypatch.setenv("MCPO_DRAIN_TIMEOUT", "1")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        old_request = asyncio.create_task(client.get("/svc/value"))
        await asyncio.sleep(0.01)
        await reload_config_handler(
            app, {"mcpServers": {"svc": {"command": "new"}}}
        )
        old_response = await old_request
        new_response = await client.get("/svc/value")

    assert old_response.json() == {"value": "old"}
    assert new_response.json() == {"value": "new"}


@pytest.mark.asyncio
async def test_malformed_config_keeps_old_routes():
    app = FastAPI()
    old_config = {"mcpServers": {"svc": {"command": "old"}}}
    configure_app(app, old_config)
    mount_mock_server(app, "svc", "old")

    with pytest.raises(ValueError):
        await reload_config_handler(app, {"notServers": {}})

    assert app.state.config_data == old_config
    assert any(route.path == "/svc" for route in app.router.routes)


@pytest.mark.asyncio
async def test_drain_timeout_forces_close_and_logs(monkeypatch, caplog):
    app = FastAPI()
    configure_app(app, {"mcpServers": {"svc": {"command": "old"}}})
    mount_mock_server(app, "svc", "old")
    entry = get_or_create_route_entry(app, "svc")
    entry.increment()

    def create_mock_sub_app(*args):
        return make_sub_app(args[0], "new")

    monkeypatch.setattr("mcpo.main.create_sub_app", create_mock_sub_app)
    monkeypatch.setenv("MCPO_DRAIN_TIMEOUT", "0")
    caplog.set_level(logging.WARNING)

    await reload_config_handler(app, {"mcpServers": {}})

    assert not any(route.path == "/svc" for route in app.router.routes)
    assert entry.state is RouteState.CLOSED
    assert "reload_drain_timeout" in caplog.text
