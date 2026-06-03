# Explanation: plugin system design

Why the plugin system uses Python entry points, how isolation works, and the tradeoffs made.

---

## The problem with in-fork integrations

An earlier design (P5 wishlist) proposed an `src/mcpo/integrations/caeleste.py` module that would wire Caeleste-specific behaviour directly into the fork source. This was rejected for two reasons:

1. **Coupling**: a Caeleste-specific module inside mcpo would make the fork harder to use in other contexts and would require mcpo changes every time Caeleste's integration contract evolved.
2. **Proliferation**: other consumers of the fork would want their own integration modules, leading to an unbounded `integrations/` package.

The alternative is to provide a stable hook surface — `McpoPlugin` — and let all integration code live in external packages that the fork never imports directly.

---

## Entry points as the discovery mechanism

Python's `importlib.metadata.entry_points()` is the standard mechanism for discovering plugins registered by installed packages. The entry point group `mcpo.plugins` is the stable contract: any package that registers a class under this group and is installed in the same Python environment will be discovered at startup.

This has several advantages:

- **No mcpo source changes**: adding a new plugin requires only installing a new package, not modifying the fork.
- **Standard tooling**: `pip install`, `uv pip install`, and `pip uninstall` manage plugin lifecycle naturally.
- **Isolation by default**: plugins are separate packages with their own dependencies, version pins, and release cycles.

---

## Startup-only discovery

Plugins are discovered **once** at startup (first call to `get_plugins()`) and cached for the lifetime of the process. There is no runtime plugin hot-reload. This is intentional:

- Runtime re-discovery would require quiescing all in-flight plugin hooks, which adds significant complexity for a feature with no current use case.
- If a plugin changes, restarting the mcpo process (which is cheap under graceful reload) is the correct mechanism.

---

## Failure isolation

Plugin failures are isolated at every hook call site:

- A plugin that fails to **load** (import error, instantiation error, wrong base class) is logged with `logger.exception` and skipped. The remaining plugins load normally.
- A plugin whose **hook raises** during a request, reload, startup, or shutdown is logged and swallowed. The hook call site catches `Exception` broadly. This means a buggy plugin cannot crash mcpo or prevent config reloads.

The tradeoff: a plugin that silently swallows its own exception (bad plugin code) will appear healthy to mcpo. Plugin authors must not suppress exceptions inside hooks.

---

## Hook design

All four hooks have **no-op default implementations** in the base class. No hook is `@abstractmethod`. This means:

- A plugin that only cares about `on_request` need not implement `on_startup`, `on_shutdown`, or `on_config_reload`.
- Adding a new hook in a future fork version does not break existing plugins — they inherit the no-op base implementation.

The `on_request` hook is the only hook with a non-`None` return value: it receives `args: dict` and must return a `dict`. This allows plugins to transform tool arguments before they are sent to the MCP session. Returning the original `args` unchanged is always correct.

---

## `MCPO_PLUGINS_ENABLED` gate

When `MCPO_PLUGINS_ENABLED=false` (the default), `get_plugins()` returns an empty list immediately without calling `entry_points()`. This means:

- No entry point scanning overhead at startup for deployments that do not use plugins.
- No plugin code is imported even if plugin packages are installed.
- Hook call sites in the core code (request dispatch, config reload, startup, shutdown) iterate over an empty list and do nothing.

---

## No `required` flag in the current implementation

The fork plan's `McpoPlugin` ABC sketch included a `required: bool = False` class attribute that would cause mcpo to refuse startup if a `required=True` plugin failed to load. The current implementation does not enforce this: all plugin load failures are non-fatal.

This is a deliberate conservative choice for the initial implementation. The `required` behaviour can be added in a future wave without changing the public hook signatures.

---

## Tradeoffs

| Decision | Tradeoff |
|----------|---------|
| Entry points, not config-file plugin list | Standard Python mechanism; no mcpo-specific plugin registry format to maintain. |
| Startup-only discovery with module-level cache | Simple and deterministic. No runtime plugin swap possible. |
| Broad `except Exception` at every hook site | Prevents plugin crashes from affecting mcpo. Risks masking bugs in plugin code. |
| No `required` enforcement | Simpler initial implementation. Means a "required" plugin that fails to load will silently not run. |
| `on_request` modifies args in place (return new dict) | Allows argument transformation. Plugins must return the full args dict, not a partial update. |

---

## See also

- [How-to: write a plugin](../how-to/write-a-plugin.md)
- [Reference: plugin API](../reference/plugin-api.md)
- [Reference: environment variables](../reference/env-variables.md)
- [Explanation: fork rationale](fork-rationale.md)
