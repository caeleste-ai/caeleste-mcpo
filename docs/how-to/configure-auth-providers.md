# How to configure auth providers

Replace the static API key comparison with a TTL-cached pluggable auth provider. **Default: off (uses legacy static comparison).**

---

## When to use this

Use auth providers when you need to:

- Rotate API keys without restarting mcpo (`file` provider with watchdog).
- Validate tokens against an external service (`http_callback` provider).
- Use the existing `API_KEY` env variable with caching (`env` provider).

The `legacy` default performs a plain string comparison on every request and has no cache.

---

## Choosing a provider

| Provider | `MCPO_AUTH_PROVIDER` value | Use case |
|----------|---------------------------|---------|
| Legacy (default) | `legacy` | Static API key, no caching, backward compatible. |
| Env | `env` | API key from env with TTL cache; same key, fewer comparisons. |
| File | `file` | Key(s) in a JSON or env file; hot-reloads on file change via watchdog. |
| HTTP callback | `http_callback` | Token validated by an external HTTP service; result cached by TTL. |

---

## Steps — env provider

```bash
export MCPO_AUTH_PROVIDER=env
export MCPO_AUTH_TTL_SECONDS=120   # cache valid tokens for 2 minutes
mcpo --port 8000 --api-key "my-key" -- uvx mcp-server-time
```

Tokens are validated against `api_key` and cached by SHA-256 hash for `MCPO_AUTH_TTL_SECONDS` seconds.

---

## Steps — file provider

For scoped keys, pass `--api-keys-file /run/secrets/mcpo-keys.json` instead of
`--api-key` (the two flags are mutually exclusive). The JSON file contains
`{"keys": [{"id": "consumer-1", "key_hash": "<64 lowercase hex SHA-256 of a high-entropy plaintext key>", "scopes": ["mcpo.read"], "expires_at": "2026-12-31T00:00:00Z"}]}`.
`expires_at` may be `null`, but a timestamp must include a timezone. Do not
mix record and legacy plaintext string entries. A missing or malformed file
fails closed. Keep the file private (for example mode `0600`) and replace it
atomically on rotation; each request checks for changes, so revocation and
expiry take effect without restarting or waiting for a cache TTL.

`mcpo.read` allows only MCP tools explicitly annotated
`readOnlyHint: true`. Unannotated tools require `mcpo.write` or `mcpo.admin`;
both also allow read-only tools. `--strict-auth` additionally protects docs
and other endpoints. Successful use logs `auth_key_used key_id=<id> method=<method>
path=<path>` for downstream attribution, never the plaintext token. Consumers
must ingest these logs to populate their own last-used timestamps. Legacy
`--api-key` and plaintext file formats retain their existing unrestricted
tool access; no auth input still leaves the gateway open.

### 1. Create the key file

JSON format (recommended):

```json
{"keys": ["key-one", "key-two"]}
```

Or env format:

```
API_KEY=key-one
API_KEY=key-two
```

### 2. Start mcpo

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_AUTH_PROVIDER=file \
  -e MCPO_AUTH_FILE=/run/secrets/mcpo-keys.json \
  -e MCPO_AUTH_FILE_FORMAT=json \
  -e MCPO_AUTH_TTL_SECONDS=60 \
  -v /host/path/mcpo-keys.json:/run/secrets/mcpo-keys.json \
  caeleste-mcpo:wave6 \
  --port 8000 --api-key "ignored-when-file-provider" -- uvx mcp-server-time
```

### 3. Rotate a key without restart

Edit the key file on the host. The watchdog detects the change and reloads the key set automatically. The token cache is cleared on reload, so new tokens take effect within one TTL cycle.

---

## Steps — http_callback provider

### 1. Run your auth service

Your service must accept:

```
POST <MCPO_AUTH_CALLBACK_URL>
Content-Type: application/json

{
  "token": "<raw bearer or basic password>",
  "client_info": {
    "ip": "1.2.3.4",
    "user_agent": "mcpo/0.0.20",
    "method": "POST",
    "path": "/time/get_current_time"
  }
}
```

And respond with:

```json
{"authenticated": true, "principal": "alice", "ttl_seconds": 60}
```

or:

```json
{"authenticated": false, "ttl_seconds": 10}
```

### 2. Start mcpo

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_AUTH_PROVIDER=http_callback \
  -e MCPO_AUTH_CALLBACK_URL=http://auth-service:3000/validate \
  -e MCPO_AUTH_CALLBACK_TIMEOUT_MS=500 \
  -e MCPO_AUTH_CALLBACK_RETRIES=1 \
  -e MCPO_AUTH_TTL_SECONDS=60 \
  caeleste-mcpo:wave6 \
  --port 8000 -- uvx mcp-server-time
```

### 3. Verify

```bash
curl -s http://localhost:8000/time/get_current_time \
  -H "Authorization: Bearer alice-token" \
  -H "Content-Type: application/json" \
  -d '{}'
```

A valid token returns tool output. An invalid token returns HTTP 401.

---

## Notes

- The `http_callback` provider fails **closed**: any network error, timeout, 5xx after retries, invalid JSON, or missing `authenticated` field returns unauthenticated.
- Retries are attempted only for transport errors and HTTP 502/503/504; 4xx responses are not retried.
- When `MCPO_METRICS_ENABLED=true`, auth failures increment `mcpo_auth_failures_total{provider, reason}`.

---

## See also

- [Reference: auth provider API](../reference/auth-provider-api.md)
- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: auth provider design](../explanation/auth-provider-design.md)
