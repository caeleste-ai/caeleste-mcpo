from unittest.mock import AsyncMock, patch

import httpx
import pytest

from mcpo.auth.providers.base import ClientInfo
from mcpo.auth.providers.http_callback import HttpCallbackAuthProvider


@pytest.mark.asyncio
async def test_successful_post_authenticates_and_caches():
    provider = HttpCallbackAuthProvider("https://auth.example/callback")

    with patch(
        "httpx.AsyncClient.post",
        new=AsyncMock(return_value=httpx.Response(200, json={"authenticated": True})),
    ) as post:
        first = await provider.authenticate("secret", ClientInfo(ip="127.0.0.1"))
        second = await provider.authenticate("secret", ClientInfo(ip="127.0.0.1"))

    assert first.authenticated is True
    assert second.authenticated is True
    assert post.await_count == 1


@pytest.mark.asyncio
async def test_network_error_fails_closed():
    provider = HttpCallbackAuthProvider("https://auth.example/callback", retries=0)

    with patch(
        "httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ConnectError("boom"))
    ):
        result = await provider.authenticate("secret", ClientInfo())

    assert result.authenticated is False


@pytest.mark.asyncio
async def test_http_503_retried_then_fails_closed():
    provider = HttpCallbackAuthProvider("https://auth.example/callback", retries=2)

    with patch(
        "httpx.AsyncClient.post",
        new=AsyncMock(return_value=httpx.Response(503, json={"error": "unavailable"})),
    ) as post:
        result = await provider.authenticate("secret", ClientInfo())

    assert result.authenticated is False
    assert post.await_count == 3


@pytest.mark.asyncio
async def test_http_403_not_retried():
    provider = HttpCallbackAuthProvider("https://auth.example/callback", retries=2)

    with patch(
        "httpx.AsyncClient.post",
        new=AsyncMock(return_value=httpx.Response(403, json={"authenticated": False})),
    ) as post:
        result = await provider.authenticate("secret", ClientInfo())

    assert result.authenticated is False
    assert post.await_count == 1


@pytest.mark.asyncio
async def test_invalid_json_fails_closed():
    provider = HttpCallbackAuthProvider("https://auth.example/callback")

    with patch(
        "httpx.AsyncClient.post",
        new=AsyncMock(return_value=httpx.Response(200, content=b"not-json")),
    ):
        result = await provider.authenticate("secret", ClientInfo())

    assert result.authenticated is False


@pytest.mark.asyncio
async def test_response_ttl_overrides_default_cache_ttl():
    provider = HttpCallbackAuthProvider("https://auth.example/callback", ttl_seconds=60)


    with patch(
        "httpx.AsyncClient.post",
        new=AsyncMock(
            return_value=httpx.Response(
                200, json={"authenticated": True, "ttl_seconds": 1}
            )
        ),
    ):
        await provider.authenticate("secret", ClientInfo())

    _, expiry = provider._cache[provider.hash_token("secret")]
    assert 0 < expiry - __import__("time").monotonic() <= 1
