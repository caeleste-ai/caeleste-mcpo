# Reference: environment variables

All `MCPO_*` environment variables recognised by the Caeleste fork. Every variable defaults to **off** or a safe value; no fork feature is active unless explicitly set.

---

## Variable table

| Name | Default | Type | Effect | Introduced |
|------|---------|------|--------|------------|
| `MCPO_STRUCTLOG_ENABLED` | `false` | `true\|false` | When `true`, replaces `logging.basicConfig` with a structlog pipeline. All log lines are emitted via structlog processors. | Wave B |
| `MCPO_LOG_FORMAT` | `json` | `json\|console` | Selects the structlog renderer. `json` uses `JSONRenderer`; `console` uses `ConsoleRenderer`. Only read when `MCPO_STRUCTLOG_ENABLED=true`. | Wave B |
| `MCPO_SPLIT_HEALTH_ENABLED` | `false` | `true\|false` | When `true`, mounts `GET /healthz` (liveness) and `GET /readyz` (readiness) on the main FastAPI app. Both routes are excluded from the OpenAPI schema. | Wave B |
| `MCPO_CONFIG_ENV_EXPANSION` | `false` | `true\|false` | When `true`, calls `expand_config_env()` on the loaded config dict before validation. Expands `${VAR}` and `${VAR:-default}` in all string values. Never expands keys. | Wave C |
| `MCPO_LIVE_RELOAD` | `false` | `true\|false` | When `true`, the file watcher triggers `graceful_reload()` instead of the legacy restart-required path. Requires `--config` / `--hot-reload` to be active. | Wave D |
| `MCPO_DRAIN_TIMEOUT` | `30` | integer seconds `0..300` | Maximum seconds to wait for in-flight requests on draining routes before force-closing them during a graceful reload. | Wave D |
| `MCPO_AUTH_PROVIDER` | `legacy` | `legacy\|env\|file\|http_callback` | Selects the auth provider used for both dependency-injection and middleware auth paths. `legacy` and `env` both use `EnvAuthProvider`. | Wave E |
| `MCPO_AUTH_TTL_SECONDS` | `60` | integer seconds `1..3600` | TTL for the in-memory token-hash → `AuthResult` cache shared by all providers. | Wave E |
| `MCPO_AUTH_FILE` | _(unset)_ | readable file path | Absolute path to the key file used by `FileAuthProvider`. Required when `MCPO_AUTH_PROVIDER=file`. | Wave E |
| `MCPO_AUTH_FILE_FORMAT` | `json` | `json\|env` | Format of the key file read by `FileAuthProvider`. JSON accepts legacy strings or scoped SHA-256 key records (see [file provider guide](../how-to/configure-auth-providers.md)); env expects `API_KEY=<value>` lines. | Wave E |
| `MCPO_AUTH_CALLBACK_URL` | _(unset)_ | HTTP(S) URL | Full URL that `HttpCallbackAuthProvider` POSTs token validation requests to. Required when `MCPO_AUTH_PROVIDER=http_callback`. | Wave E |
| `MCPO_AUTH_CALLBACK_TIMEOUT_MS` | `500` | integer ms `50..5000` | Per-request HTTP timeout in milliseconds for the callback provider. | Wave E |
| `MCPO_AUTH_CALLBACK_RETRIES` | `1` | integer `0..3` | Number of retry attempts for transport errors and HTTP 502/503/504. Does not retry 4xx responses. | Wave E |
| `MCPO_METRICS_ENABLED` | `false` | `true\|false` | When `true`, registers all Prometheus metric series and mounts the scrape endpoint. | Wave F |
| `MCPO_METRICS_PATH` | `/metrics` | absolute route path | Route path for the Prometheus scrape endpoint. Must start with `/`. | Wave F |
| `MCPO_PLUGINS_ENABLED` | `false` | `true\|false` | When `true`, discovers and loads plugins from the `mcpo.plugins` entry point group at startup. | Wave G |

---

## Notes

- All boolean flags accept exactly `true` (case-insensitive); any other value is treated as `false`.
- `MCPO_AUTH_FILE` uses `os.environ["MCPO_AUTH_FILE"]` (not `os.getenv`), so startup will fail with `KeyError` if the variable is unset when `MCPO_AUTH_PROVIDER=file`.
- `MCPO_AUTH_CALLBACK_URL` uses `os.environ["MCPO_AUTH_CALLBACK_URL"]` similarly; startup fails if unset when `MCPO_AUTH_PROVIDER=http_callback`.
- `MCPO_DRAIN_TIMEOUT` is parsed as `float`, so fractional seconds (e.g. `0.5`) are accepted.
- `MCPO_LOG_FORMAT` default is `json` when structlog is active (see `observability/logging.py:_select_renderer`).
