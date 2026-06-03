import time

from mcpo.auth.providers.base import AuthProvider, AuthResult, ClientInfo


class EnvAuthProvider(AuthProvider):
    def __init__(self, api_key: str, ttl_seconds: int = 60):
        self._api_key = api_key
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[AuthResult, float]] = {}

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        token_hash = self.hash_token(token)
        cached = self._cache.get(token_hash)
        now = time.monotonic()
        if cached and cached[1] > now:
            return cached[0]

        result = AuthResult(authenticated=token == self._api_key)
        self._cache[token_hash] = (result, now + self.ttl_seconds)
        return result
