# Reference: config schema

The `config.json` format accepted by mcpo, including fork-specific fields and env-expansion syntax.

---

## Top-level structure

```json
{
  "mcpServers": {
    "<server-name>": { ... }
  }
}
```

`mcpServers` is required and must be a JSON object. Each key is an arbitrary server name that becomes the URL path prefix (e.g. `"time"` → `http://localhost:8000/time`).

---

## Server entry fields

### stdio server

```json
{
  "command": "uvx",
  "args": ["mcp-server-time", "--local-timezone=UTC"],
  "env": {
    "SOME_KEY": "some-value"
  },
  "disabledTools": ["convert_time"]
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `command` | yes | Executable to spawn. |
| `args` | no | List of string arguments. |
| `env` | no | Extra environment variables merged into the subprocess env. Values support `${VAR}` expansion when `MCPO_CONFIG_ENV_EXPANSION=true`. |
| `disabledTools` | no | Tool names to exclude from the OpenAPI schema. |

### SSE server

```json
{
  "type": "sse",
  "url": "http://127.0.0.1:8001/sse",
  "headers": {
    "Authorization": "Bearer ${REMOTE_TOKEN}"
  }
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `type` | yes | Must be `"sse"`. |
| `url` | yes | SSE endpoint URL. Supports `${VAR}` expansion. |
| `headers` | no | HTTP headers forwarded to the SSE connection. Values support `${VAR}` expansion. |

### Streamable HTTP server

```json
{
  "type": "streamable-http",
  "url": "http://127.0.0.1:8002/mcp"
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `type` | yes | Must be `"streamable-http"`. |
| `url` | yes | MCP endpoint URL. Supports `${VAR}` expansion. |

---

## Environment-variable expansion

When `MCPO_CONFIG_ENV_EXPANSION=true`, all **string values** (not keys) in the config are scanned for placeholders before validation.

| Syntax | Behaviour |
|--------|-----------|
| `${VAR}` | Replaced with the value of `VAR` from the process environment. Raises `KeyError` at load time if `VAR` is unset. |
| `${VAR:-default}` | Uses `default` when `VAR` is unset or empty. |

Expansion is recursive: nested dicts and lists are fully expanded. Only `str` values are processed; numbers, booleans, and `null` pass through unchanged.

Example with expansion:

```json
{
  "mcpServers": {
    "openai": {
      "command": "uvx",
      "args": ["mcp-openai"],
      "env": {
        "OPENAI_API_KEY": "${OPENAI_API_KEY}",
        "OPENAI_BASE_URL": "${OPENAI_BASE_URL:-https://api.openai.com/v1}"
      }
    }
  }
}
```

---

## Reload validation

During a graceful reload (`MCPO_LIVE_RELOAD=true`), the new config must pass these checks before any route is touched:

1. Top-level value must be a JSON object (`dict`).
2. `mcpServers` key must be present.
3. `mcpServers` value must be an object (`dict`).

If validation fails, the reload is aborted and the live config remains unchanged.

---

## See also

- [How-to: enable env expansion](../how-to/enable-env-expansion.md)
- [How-to: enable graceful reload](../how-to/enable-graceful-reload.md)
- [Reference: environment variables](env-variables.md)
