import time
from dataclasses import asdict

import httpx

from mcpo.auth.providers.base import AuthProvider, AuthResult, ClientInfo


class HttpCallbackAuthProvider(AuthProvider):
    def __init__(
        self,
        callback_url: str,
        timeout_ms: int = 500,
        retries: int = 1,
        ttl_seconds: int = 60,
    ):
        self.callback_url = callback_url
        self.timeout_ms = timeout_ms
        self.retries = retries
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[AuthResult, float]] = {}

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        token_hash = self.hash_token(token)
        cached = self._cache.get(token_hash)
        now = time.monotonic()
        if cached and cached[1] > now:
            return cached[0]

        result = await self._authenticate_uncached(token, client_info)
        ttl = self._cache_ttl(result)
        self._cache[token_hash] = (result, time.monotonic() + ttl)
        return result

    async def _authenticate_uncached(
        self, token: str, client_info: ClientInfo
    ) -> AuthResult:
        timeout = httpx.Timeout(self.timeout_ms / 1000)
        payload = {"token": token, "client_info": asdict(client_info)}
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(self.retries + 1):
                try:
                    response = await client.post(self.callback_url, json=payload)
                    if response.status_code in {502, 503, 504}:
                        if attempt < self.retries:
                            continue
                        return AuthResult(authenticated=False)
                    if response.status_code >= 500:
                        return AuthResult(authenticated=False)
                    return self._parse_response(response)
                except (httpx.TransportError, httpx.TimeoutException):
                    if attempt < self.retries:
                        continue
                    return AuthResult(authenticated=False)
                except Exception:
                    return AuthResult(authenticated=False)
        return AuthResult(authenticated=False)

    @staticmethod
    def _parse_response(response: httpx.Response) -> AuthResult:
        try:
            data = response.json()
        except Exception:
            return AuthResult(authenticated=False)
        authenticated = data.get("authenticated") if isinstance(data, dict) else None
        if not isinstance(authenticated, bool):
            return AuthResult(authenticated=False)
        principal = data.get("principal")
        ttl_seconds = data.get("ttl_seconds")
        return AuthResult(
            authenticated=authenticated,
            principal=principal if isinstance(principal, str) else None,
            ttl_seconds=ttl_seconds if isinstance(ttl_seconds, int) else None,
        )

    def _cache_ttl(self, result: AuthResult) -> int:
        if result.authenticated:
            return result.ttl_seconds or self.ttl_seconds
        return min(result.ttl_seconds or 10, 10)
