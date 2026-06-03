# How to enable environment-variable expansion in config

Expand `${VAR}` and `${VAR:-default}` placeholders inside `config.json` values at load time. **Default: off.**

---

## When to use this

Use env expansion when you store secrets (API keys, tokens, URLs) in container environment variables and reference them from your `config.json` rather than hard-coding them. Without this flag, `${OPENAI_API_KEY}` is treated as a literal string, not a reference.

---

## Steps

### 1. Set the env flag

| Flag | Value | Effect |
|------|-------|--------|
| `MCPO_CONFIG_ENV_EXPANSION` | `true` | Enables `${VAR}` and `${VAR:-default}` expansion in config values. |

### 2. Write your config file with placeholders

```json
{
  "mcpServers": {
    "openai-tools": {
      "command": "uvx",
      "args": ["mcp-openai"],
      "env": {
        "OPENAI_API_KEY": "${OPENAI_API_KEY}",
        "OPENAI_MODEL": "${OPENAI_MODEL:-gpt-4o}"
      }
    }
  }
}
```

Syntax rules:

| Syntax | Behaviour |
|--------|-----------|
| `${VAR}` | Substituted with the value of `VAR`. Raises `KeyError` at startup if `VAR` is not set. |
| `${VAR:-default}` | Uses `default` if `VAR` is unset or empty. |

### 3. Export the secrets and start mcpo

```bash
export OPENAI_API_KEY="sk-..."
export MCPO_CONFIG_ENV_EXPANSION=true

mcpo --config /path/to/config.json
```

Or with Docker:

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_CONFIG_ENV_EXPANSION=true \
  -e OPENAI_API_KEY="sk-..." \
  -v /path/to/config.json:/config.json \
  caeleste-mcpo:wave6 \
  --config /config.json
```

### 4. Verify

On startup mcpo logs the names of expanded variables (never their values). If `OPENAI_API_KEY` is unset and has no default, startup fails with a `KeyError` containing only the variable name.

---

## Notes

- Expansion applies only inside `load_config()`. CLI flags (e.g. `--api-key`) are not expanded.
- Keys in the JSON object are never expanded; only string values are processed.
- The expanded config is a deep copy; the on-disk file is never modified.
- Expanded secret values are never written to logs, metrics, exceptions, or the readiness response.
- If expansion fails (missing variable, invalid syntax), the new config is rejected and the previous live config remains in place.

---

## See also

- [Reference: environment variables](../reference/env-variables.md)
- [Reference: config schema](../reference/config-schema.md)
- [Explanation: fork rationale](../explanation/fork-rationale.md)
