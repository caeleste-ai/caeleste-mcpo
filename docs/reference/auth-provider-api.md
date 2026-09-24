# Reference: auth provider API

Exact class signatures, dataclasses, and factory function from `src/mcpo/auth/`.

---

## Module layout

```
src/mcpo/auth/
  __init__.py
  factory.py
  providers/
    __init__.py
    base.py          # AuthProvider ABC, AuthResult, ClientInfo
    env.py           # EnvAuthProvider
    file.py          # FileAuthProvider
    http_callback.py # HttpCallbackAuthProvider
```

---

## `mcpo.auth.providers.base`

### `ClientInfo`

```python
@dataclass
class ClientInfo:
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    method: Optional[str] = None
    path: Optional[str] = None
```

Carries per-request client metadata passed to every `authenticate()` call.

### `AuthResult`

```python
@dataclass
class AuthResult:
    authenticated: bool
    principal: Optional[str] = None
    ttl_seconds: Optional[int] = None
    scopes: Optional[frozenset[str]] = None
```

Returned by every `authenticate()` call.

- `authenticated`: whether the token is valid.
- `principal`: optional identity string (e.g. username). May be `None` for providers that do not return one.
- `ttl_seconds`: optional TTL hint from the provider. When present, overrides the default `MCPO_AUTH_TTL_SECONDS` for caching this result.
- `scopes`: optional gateway scope set for a matched key record. `None` preserves legacy unrestricted access.

### `AuthProvider`

```python
class AuthProvider(ABC):
    @abstractmethod
    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        ...

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()
```

All concrete providers must implement `authenticate`. The `hash_token` static method is available to all providers for consistent SHA-256 key derivation.

---

## `mcpo.auth.providers.env.EnvAuthProvider`

```python
class EnvAuthProvider(AuthProvider):
    def __init__(self, api_key: str, ttl_seconds: int = 60):
        ...

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        ...
```

Validates `token == api_key` and caches the result by `hash_token(token)` for `ttl_seconds` seconds using `time.monotonic()`.

---

## `mcpo.auth.providers.file.FileAuthProvider`

```python
class FileAuthProvider(AuthProvider):
    def __init__(self, path: str, fmt: str = "json", ttl_seconds: int = 60):
        ...

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        ...

    def reload_if_path(self, changed_path: Path) -> None:
        ...

    def reload(self) -> None:
        ...

    def start_watching(self) -> None:
        ...

    def stop_watching(self) -> None:
        ...
```

- `fmt` must be `"json"` or `"env"`.
- `reload()` reads the key file, rebuilds `_key_hashes`, and clears the cache. File changes are detected on every authentication request (including atomic replacements).
- `start_watching()` / `stop_watching()` manage the `watchdog.observers.Observer`. The provider also implements `__enter__` / `__exit__` for use as a context manager.
- JSON format expects: a list of strings, or `{"keys": [...]}`, or `{"api_keys": [...]}`.
- Env format: lines of `API_KEY=<value>`; other lines and comments are ignored.

---

## `mcpo.auth.providers.http_callback.HttpCallbackAuthProvider`

```python
class HttpCallbackAuthProvider(AuthProvider):
    def __init__(
        self,
        callback_url: str,
        timeout_ms: int = 500,
        retries: int = 1,
        ttl_seconds: int = 60,
    ):
        ...

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        ...
```

Request body sent to `callback_url`:

```json
{
  "token": "<raw token>",
  "client_info": {
    "ip": "...",
    "user_agent": "...",
    "method": "...",
    "path": "..."
  }
}
```

Expected response body:

```json
{"authenticated": true, "principal": "alice", "ttl_seconds": 60}
```

or:

```json
{"authenticated": false, "ttl_seconds": 10}
```

Failure modes that return `AuthResult(authenticated=False)`:

- `httpx.TransportError` or `httpx.TimeoutException` after all retries exhausted.
- HTTP 5xx after all retries exhausted.
- Response body is not valid JSON.
- `authenticated` field is absent or not a `bool`.

Negative results are cached for `min(response.ttl_seconds or 10, 10)` seconds. Positive results use `response.ttl_seconds` if present, otherwise `self.ttl_seconds`.

---

## `mcpo.auth.factory.create_auth_provider`

```python
def create_auth_provider(api_key: str) -> AuthProvider:
    ...
```

Reads `MCPO_AUTH_PROVIDER` and `MCPO_AUTH_TTL_SECONDS` from the environment and returns a fully configured provider instance. Raises `ValueError` for unknown provider names. Raises `KeyError` if required env vars (`MCPO_AUTH_FILE`, `MCPO_AUTH_CALLBACK_URL`) are missing.

---

## See also

- [How-to: configure auth providers](../how-to/configure-auth-providers.md)
- [Reference: environment variables](env-variables.md)
- [Explanation: auth provider design](../explanation/auth-provider-design.md)
