"""mcpo plugin system — opt-in via MCPO_PLUGINS_ENABLED=true."""

from mcpo.plugins.base import McpoPlugin
from mcpo.plugins.loader import get_plugins

__all__ = ["McpoPlugin", "get_plugins"]
