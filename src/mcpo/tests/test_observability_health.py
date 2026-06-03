from fastapi import FastAPI
from starlette.testclient import TestClient

from mcpo.observability.health import create_health_router


def create_test_client():
    app = FastAPI()
    app.include_router(create_health_router(app.state))
    return app, TestClient(app)


def test_healthz_returns_ok_without_dependencies():
    _, client = create_test_client()

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_returns_not_ready_without_config_data():
    _, client = create_test_client()

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_readyz_returns_ready_with_config_data():
    app, client = create_test_client()
    app.state.config_data = {"mcpServers": {}}

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
