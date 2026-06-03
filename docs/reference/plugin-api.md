# Reference: plugin API

Exact class signatures from `src/mcpo/plugins/` for authors writing external plugins.

---

## Module layout

```
src/mcpo/plugins/
  __init__.py       # "opt-in via MCPO_PLUGINS_ENABLED=true"
  base.py           # McpoPlugin ABC
  loader.py         # get_plugins(), reset_plugin_cache()
```

---

## `mcpo.plugins.base.McpoPlugin`

```python
class McpoPlugin(abc.ABC):
    """Base class for mcpo plugins.

    All hooks have default no-op bodies so concrete plugins can override only
    what they need.  No hook is declared @abstractmethod; the ABC is used
    purely as a structural marker.
    """

    async def on_startup(self) -> None:
        """Called once after the server is ready to accept requests."""

    async def on_shutdown(self) -> None:
        """Called once before the server begins shutting down."""

    async def on_request(
        self, server_name: str, tool_name: str, args: dict
    ) -> dict:
        """Called in the tool-dispatch path before the MCP session is invoked.

        Returns the (potentially modified) args dict.
        """
        return args

    async def on_config_reload(self) -> None:
        """Called after each successful hot-reload of the config file."""
```

### Hook contracts

| Hook | When called | Must return | Failure behaviour |
|------|-------------|-------------|-------------------|
| `on_startup` | Once, after the server is ready. | `None` | Exception logged; server continues. |
| `on_shutdown` | Once, before shutdown begins. | `None` | Exception logged; shutdown continues. |
| `on_request` | On every tool dispatch, before the MCP call. | `dict` (the args, possibly modified) | Exception logged; original args used. |
| `on_config_reload` | After each successful graceful reload. | `None` | Exception logged; reload is not rolled back. |

No hook is `@abstractmethod`. A concrete subclass that does not override a hook gets the no-op base implementation.

---

## `mcpo.plugins.loader`

### `get_plugins() -> List[McpoPlugin]`

```python
def get_plugins() -> List[McpoPlugin]:
    """Return the cached list of loaded plugins.

    Returns an empty list when MCPO_PLUGINS_ENABLED is not 'true'.
    Plugins are loaded on the first call and cached for all subsequent calls.
    """
```

- Returns `[]` when `MCPO_PLUGINS_ENABLED != "true"`.
- On first call with plugins enabled, discovers entry points from group `mcpo.plugins`, instantiates each class, and caches the result.
- Plugins that fail to load (import error, instantiation error, wrong base class) are logged and skipped; they do not appear in the returned list.

### `reset_plugin_cache() -> None`

```python
def reset_plugin_cache() -> None:
    """Reset the plugin cache — intended for use in tests only."""
```

Sets the internal `_plugin_cache` back to `None` so the next call to `get_plugins()` re-discovers entry points. Do not call this in production code.

---

## Entry point registration

The entry point group is exactly `mcpo.plugins`. Register plugins in your package's `pyproject.toml`:

```toml
[project.entry-points."mcpo.plugins"]
<entry-point-name> = "<module.path>:<ClassName>"
```

Example:

```toml
[project.entry-points."mcpo.plugins"]
audit = "my_mcpo_plugin.plugin:AuditPlugin"
```

The entry point name (`audit`) appears in startup log messages and is used as the plugin identifier in logs.

---

## Minimal external plugin

```python
from mcpo.plugins.base import McpoPlugin


class AuditPlugin(McpoPlugin):
    name = "audit"

    async def on_startup(self) -> None:
        return None

    async def on_shutdown(self) -> None:
        return None

    async def on_request(
        self, server_name: str, tool_name: str, args: dict
    ) -> dict:
        print(server_name, tool_name)
        return args

    async def on_config_reload(self) -> None:
        return None
```

---

## See also

- [How-to: write a plugin](../how-to/write-a-plugin.md)
- [Reference: environment variables](env-variables.md)
- [Explanation: plugin system design](../explanation/plugin-system-design.md)
