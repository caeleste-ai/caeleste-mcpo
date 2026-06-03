"""Plugin loader — discovers plugins via importlib.metadata entry_points.

Gated by MCPO_PLUGINS_ENABLED env var (default: false).
Plugins are loaded once at startup and cached for the lifetime of the process.
Any plugin that fails to load is logged and skipped — the server never crashes.
"""

import logging
import os
from importlib.metadata import entry_points
from typing import List

from mcpo.plugins.base import McpoPlugin

logger = logging.getLogger(__name__)

_PLUGINS_ENABLED_ENV = "MCPO_PLUGINS_ENABLED"
_ENTRY_POINT_GROUP = "mcpo.plugins"

# Module-level cache: None means "not yet loaded"; list means already loaded.
_plugin_cache: List[McpoPlugin] | None = None


def _is_plugins_enabled() -> bool:
    return os.getenv(_PLUGINS_ENABLED_ENV, "false").lower() == "true"


def _load_plugins_from_entry_points() -> List[McpoPlugin]:
    """Discover and instantiate all registered mcpo plugins."""
    discovered: List[McpoPlugin] = []
    eps = entry_points(group=_ENTRY_POINT_GROUP)
    for ep in eps:
        try:
            plugin_cls = ep.load()
            plugin_instance = plugin_cls()
            if not isinstance(plugin_instance, McpoPlugin):
                logger.warning(
                    "Plugin '%s' (%s) does not subclass McpoPlugin — skipping",
                    ep.name,
                    ep.value,
                )
                continue
            discovered.append(plugin_instance)
            logger.info("Loaded plugin: '%s' (%s)", ep.name, ep.value)
        except Exception:
            logger.exception(
                "Failed to load plugin '%s' (%s) — skipping", ep.name, ep.value
            )
    return discovered


def get_plugins() -> List[McpoPlugin]:
    """Return the cached list of loaded plugins.

    Returns an empty list when MCPO_PLUGINS_ENABLED is not 'true'.
    Plugins are loaded on the first call and cached for all subsequent calls.
    """
    global _plugin_cache  # noqa: PLW0603

    if not _is_plugins_enabled():
        return []

    if _plugin_cache is None:
        _plugin_cache = _load_plugins_from_entry_points()

    return _plugin_cache


def reset_plugin_cache() -> None:
    """Reset the plugin cache — intended for use in tests only."""
    global _plugin_cache  # noqa: PLW0603
    _plugin_cache = None
