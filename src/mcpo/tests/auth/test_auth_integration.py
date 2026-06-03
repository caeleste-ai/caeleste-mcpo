import base64

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from mcpo.utils.auth import APIKeyMiddleware, get_verify_api_key


@pytest.fixture(autouse=True)
def legacy_provider(monkeypatch):
    monkeypatch.setenv("MCPO_AUTH_PROVIDER", "legacy")


def test_dependency_and_middleware_accept_same_valid_token():
    dependency_app = FastAPI()
    middleware_app = FastAPI()

    @dependency_app.get("/protected", dependencies=[Depends(get_verify_api_key("secret"))])
    async def protected_dependency():
        return {"ok": True}

    middleware_app.add_middleware(APIKeyMiddleware, api_key="secret")

    @middleware_app.get("/protected")
    async def protected_middleware():
        return {"ok": True}

    dependency_response = TestClient(dependency_app).get(
        "/protected", headers={"Authorization": "Bearer secret"}
    )
    middleware_response = TestClient(middleware_app).get(
        "/protected", headers={"Authorization": "Bearer secret"}
    )

    assert dependency_response.status_code == 200
    assert middleware_response.status_code == 200


def test_dependency_and_middleware_reject_same_wrong_token():
    dependency_app = FastAPI()
    middleware_app = FastAPI()

    @dependency_app.get("/protected", dependencies=[Depends(get_verify_api_key("secret"))])
    async def protected_dependency():
        return {"ok": True}

    middleware_app.add_middleware(APIKeyMiddleware, api_key="secret")

    @middleware_app.get("/protected")
    async def protected_middleware():
        return {"ok": True}

    dependency_response = TestClient(dependency_app).get(
        "/protected", headers={"Authorization": "Bearer wrong"}
    )
    middleware_response = TestClient(middleware_app).get(
        "/protected", headers={"Authorization": "Bearer wrong"}
    )

    assert dependency_response.status_code in {401, 403}
    assert middleware_response.status_code in {401, 403}


def test_middleware_accepts_basic_password_through_provider():
    app = FastAPI()
    app.add_middleware(APIKeyMiddleware, api_key="secret")

    @app.get("/protected")
    async def protected():
        return {"ok": True}

    encoded = base64.b64encode(b"user:secret").decode()
    response = TestClient(app).get(
        "/protected", headers={"Authorization": f"Basic {encoded}"}
    )

    assert response.status_code == 200
