import pytest

from mcpo.auth.providers.base import ClientInfo
from mcpo.auth.providers.env import EnvAuthProvider


@pytest.mark.asyncio
async def test_valid_token_authenticates_and_uses_cache():
    provider = EnvAuthProvider(api_key="secret", ttl_seconds=60)

    first = await provider.authenticate("secret", ClientInfo())
    provider._api_key = "rotated"
    second = await provider.authenticate("secret", ClientInfo())

    assert first.authenticated is True
    assert second.authenticated is True


@pytest.mark.asyncio
async def test_invalid_token_returns_false():
    provider = EnvAuthProvider(api_key="secret")

    result = await provider.authenticate("wrong", ClientInfo())
    assert result.authenticated is False


@pytest.mark.asyncio
async def test_expired_cache_entry_revalidates():
    provider = EnvAuthProvider(api_key="secret", ttl_seconds=60)
    token_hash = provider.hash_token("secret")

    assert (await provider.authenticate("secret", ClientInfo())).authenticated is True
    provider._api_key = "rotated"
    cached_result, _ = provider._cache[token_hash]
    provider._cache[token_hash] = (cached_result, 0)

    result = await provider.authenticate("secret", ClientInfo())
    assert result.authenticated is False
