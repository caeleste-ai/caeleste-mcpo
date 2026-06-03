# Explanation: auth provider design

Why auth providers are designed as a pluggable ABC, and the tradeoffs in each concrete implementation.

---

## The problem with static comparison

The original auth code in `utils/auth.py` performed plain string comparisons in two separate places:

- A FastAPI dependency (`get_verify_api_key`) used for route-level injection.
- An `APIKeyMiddleware` class used for whole-app protection.

Both paths compared the incoming token directly against `api_key` on every request. This created two problems:

1. **No cache**: every request incurred a string comparison. For high-throughput deployments this is negligible, but for file and HTTP callback providers it would mean a file read or an HTTP round-trip on every request.
2. **Divergence**: the two code paths could drift independently; a bug fix in one might not be applied to the other.

The provider model unifies both paths behind a single `AuthProvider.authenticate()` call whose result is cached by token hash.

---

## Token caching

All three concrete providers cache `AuthResult` by `hashlib.sha256(token.encode()).hexdigest()` plus a monotonic expiry. The hash prevents the raw token from being stored in memory. Cache entries expire after `MCPO_AUTH_TTL_SECONDS` seconds (default 60).

The cache is a plain `dict[str, tuple[AuthResult, float]]` keyed by hash. This is correct for single-process Uvicorn. It would not be shared across multiple workers.

---

## `EnvAuthProvider`

The simplest provider. Compares the token against a single `api_key` value passed at construction time. The TTL cache means that a valid token is only compared once per TTL period. There is no re-read of `os.environ` on authentication; the key is captured at startup. This matches the upstream behaviour: a key rotation still requires a restart when using `EnvAuthProvider`.

---

## `FileAuthProvider`

Designed for key rotation without restart. The provider reads a key file at construction time and rebuilds its key-hash set on every watchdog-detected change. The internal state is two `frozenset` values — one of raw keys (for reload logic) and one of SHA-256 hashes (for authentication). The cache is cleared on every reload so that a removed key is rejected within one TTL cycle.

The watchdog observer watches the **parent directory** of the key file (`recursive=False`) and reacts to `modified`, `created`, and `moved` events. Watching the directory rather than the file directly handles atomic-rename writes (e.g. `mv config.tmp config.json`).

The provider supports both JSON and env file formats:

- **JSON**: a list of strings, or `{"keys": [...]}`, or `{"api_keys": [...]}`. Only `str` items are accepted; non-string items are silently dropped.
- **env**: lines of `API_KEY=<value>`. Only `API_KEY` lines are read; other variable names and comments are ignored.

---

## `HttpCallbackAuthProvider`

Delegates authentication to an external HTTP service. This enables centralised key management, audit logging, and dynamic revocation without any mcpo restart.

Design decisions:

- **Fail closed**: any failure mode — network error, timeout, invalid JSON, 5xx after retries — returns `AuthResult(authenticated=False)`. There is no fail-open path.
- **Bounded retries**: only transport errors and HTTP 502/503/504 are retried (up to `MCPO_AUTH_CALLBACK_RETRIES`). 4xx responses indicate a definitive rejection and are not retried.
- **Short timeout**: the default `MCPO_AUTH_CALLBACK_TIMEOUT_MS=500` ms prevents auth latency from dominating tool call latency.
- **Negative caching**: denied tokens are cached for `min(response.ttl_seconds or 10, 10)` seconds. This prevents hammering the callback service with repeated invalid tokens.

The request body includes `client_info` (IP, user-agent, method, path) so the callback service can implement IP-based policies or per-path restrictions without additional headers.

---

## Factory pattern

`create_auth_provider(api_key)` reads `MCPO_AUTH_PROVIDER` at call time and returns the appropriate instance. Concrete provider modules are imported lazily inside each branch to avoid importing `httpx` or `watchdog` when they are not needed.

---

## `legacy` vs `env`

Both `legacy` and `env` map to `EnvAuthProvider`. The `legacy` name exists for backward compatibility: existing deployments that set `MCPO_AUTH_PROVIDER=legacy` explicitly, or that leave the variable unset, get the same provider as before. The distinction matters only for documentation and future migration paths.

---

## Tradeoffs

| Decision | Tradeoff |
|----------|---------|
| SHA-256 token hash as cache key | Prevents raw token storage in memory. Adds one hash per cache miss; negligible. |
| Single in-process dict cache | Simple; correct for single-worker Uvicorn. Does not survive worker restarts or scale to multi-process. |
| `FileAuthProvider` clears cache on every reload | Safe: revoked keys stop working within one TTL. Slightly more cache misses immediately after reload. |
| `HttpCallbackAuthProvider` re-uses one `AsyncClient` per authenticate call | Clean resource management. A persistent client would perform better but requires lifecycle management. |
| No `VaultKeyProvider` | Vault adds `hvac` dependency and token-renewal complexity. Out of scope for this fork. |

---

## See also

- [How-to: configure auth providers](../how-to/configure-auth-providers.md)
- [Reference: auth provider API](../reference/auth-provider-api.md)
- [Reference: environment variables](../reference/env-variables.md)
