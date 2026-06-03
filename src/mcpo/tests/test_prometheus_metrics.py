import importlib
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.types import CallToolResult, TextContent

import mcpo.observability.metrics as metrics
from mcpo.observability.metrics import record_request, register_server, register_tool
from mcpo.utils.auth import APIKeyMiddleware
from mcpo.utils.main import get_tool_handler


class FakeSession:
    async def call_tool(self, endpoint_name, arguments):
        return CallToolResult(
            content=[TextContent(type="text", text='{"ok": true}')],
            isError=False,
        )


def reset_metrics(monkeypatch, enabled: bool):
    monkeypatch.setenv("MCPO_METRICS_ENABLED", "true" if enabled else "false")
    monkeypatch.setenv("MCPO_AUTH_PROVIDER", "legacy")
    return importlib.reload(metrics)


def build_metrics_app(monkeypatch, enabled: bool) -> FastAPI:
    metrics_module = reset_metrics(monkeypatch, enabled)
    app = FastAPI()
    metrics_module.setup_metrics(app)
    return app


def test_metrics_route_absent_when_disabled(monkeypatch):
    app = build_metrics_app(monkeypatch, False)

    response = TestClient(app).get("/metrics")

    assert response.status_code == 404


def test_metrics_route_present_when_enabled(monkeypatch):
    app = build_metrics_app(monkeypatch, True)

    response = TestClient(app).get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "mcpo_request_total" in response.text


def test_request_counter_increments(monkeypatch):
    metrics_module = reset_metrics(monkeypatch, True)
    app = FastAPI(title="test-server")
    app.state.config_server_name = "test-server"
    app.state.server_type = "stdio"
    app.state.session = FakeSession()
    metrics_module.setup_metrics(app)
    metrics_module.register_tool("ping", "test-server", "stdio")

    app.post("/ping")(get_tool_handler("ping", {}, None, {"enabled": False}))

    client = TestClient(app)
    assert client.post("/ping").status_code == 200
    metrics_response = client.get("/metrics")

    assert 'mcpo_request_total{server="test-server",status="success",tool="ping",transport="stdio"} 1.0' in metrics_response.text


def test_auth_failure_counter_increments(monkeypatch):
    metrics_module = reset_metrics(monkeypatch, True)
    app = FastAPI()
    metrics_module.setup_metrics(app)
    app.add_middleware(APIKeyMiddleware, api_key="secret")

    @app.get("/protected")
    async def protected():
        return {"ok": True}

    response = TestClient(app).get(
        "/protected", headers={"Authorization": "Bearer wrong"}
    )

    assert response.status_code == 403
    assert (
        metrics_module.get_metrics()["auth_failures_total"]
        .labels(provider="legacy", reason="invalid_token")
        ._value.get()
        == 1
    )


def test_cardinality_bounded(monkeypatch):
    metrics_module = reset_metrics(monkeypatch, True)
    app = FastAPI()
    metrics_module.setup_metrics(app)
    register_server("configured-server", "stdio")
    register_tool("configured-tool", "configured-server", "stdio")

    record_request("configured-tool", "configured-server", "success", "stdio", 0.01)
    record_request("attacker-tool", "configured-server", "success", "stdio", 0.01)
    record_request("configured-tool", "attacker-server", "success", "stdio", 0.01)

    text = TestClient(app).get("/metrics").text

    assert 'tool="configured-tool"' in text
    assert 'server="configured-server"' in text
    assert 'tool="attacker-tool"' not in text
    assert 'server="attacker-server"' not in text
