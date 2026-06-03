# How to write a plugin

Create an external Python package that hooks into mcpo's startup, shutdown, request, and config-reload lifecycle. **Default: off.**

---

## When to use this

Use the plugin system when you need to add behaviour to mcpo — audit logging, custom metrics, request transformation — without modifying the fork source. Plugins live in their own packages and are discovered at startup via Python `importlib.metadata` entry points.

---

## Steps

### 1. Create a Python package

```
my-mcpo-plugin/
  pyproject.toml
  src/
    my_mcpo_plugin/
      __init__.py
      plugin.py
```

### 2. Implement `McpoPlugin`

```python
# src/my_mcpo_plugin/plugin.py
import logging
from mcpo.plugins.base import McpoPlugin

logger = logging.getLogger(__name__)


class AuditPlugin(McpoPlugin):
    """Logs every tool invocation to the standard logger."""

    async def on_startup(self) -> None:
        logger.info("AuditPlugin started")

    async def on_shutdown(self) -> None:
        logger.info("AuditPlugin stopped")

    async def on_request(
        self, server_name: str, tool_name: str, args: dict
    ) -> dict:
        logger.info(
            "tool call",
            extra={"server": server_name, "tool": tool_name},
        )
        # Return args unchanged (or modify them)
        return args

    async def on_config_reload(self) -> None:
        logger.info("AuditPlugin notified of config reload")
```

You only need to override the hooks you care about. The base class provides no-op defaults for all four methods.

### 3. Register the entry point

In your `pyproject.toml`:

```toml
[project]
name = "my-mcpo-plugin"
version = "0.1.0"
dependencies = ["mcpo>=0.0.20"]

[project.entry-points."mcpo.plugins"]
audit = "my_mcpo_plugin.plugin:AuditPlugin"
```

The group **must** be exactly `mcpo.plugins`. The key (`audit`) is the entry point name used for logging.

### 4. Install the plugin package alongside mcpo

```bash
pip install -e my-mcpo-plugin/
# or: uv pip install ./my-mcpo-plugin
```

The plugin must be installed in the same Python environment as mcpo.

### 5. Enable the plugin system and start mcpo

```bash
MCPO_PLUGINS_ENABLED=true \
  mcpo --port 8000 --api-key "secret" -- uvx mcp-server-time
```

Or with Docker — install the plugin into the image first:

```dockerfile
FROM caeleste-mcpo:wave6
COPY my-mcpo-plugin/ /tmp/my-mcpo-plugin/
RUN uv pip install /tmp/my-mcpo-plugin/
```

Then run:

```bash
docker run --rm -p 8000:8000 \
  -e MCPO_PLUGINS_ENABLED=true \
  my-custom-image \
  --port 8000 --api-key "secret" -- uvx mcp-server-time
```

### 6. Verify the plugin loaded

Check the startup logs for:

```
Loaded plugin: 'audit' (my_mcpo_plugin.plugin:AuditPlugin)
```

Then call a tool and confirm your audit log line appears.

---

## Notes

- A plugin that fails to load at startup is **skipped** with an error log; mcpo continues running. The server never crashes because of a plugin load failure.
- A plugin whose hook raises an exception during a request or reload event is **isolated**; the exception is logged and mcpo continues normally.
- `on_request` receives the `args` dict and must return a dict (potentially modified). Return the original `args` unchanged if you do not need to transform arguments.
- Plugins are loaded **once** at startup and cached for the lifetime of the process. There is no runtime plugin hot-reload.
- `MCPO_PLUGINS_ENABLED=false` (default) means no entry points are loaded and no plugin code runs.

---

## See also

- [Reference: plugin API](../reference/plugin-api.md)
- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: plugin system design](../explanation/plugin-system-design.md)
