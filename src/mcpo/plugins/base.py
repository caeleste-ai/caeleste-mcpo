"""McpoPlugin abstract base class — all hooks have default no-op implementations."""

import abc


class McpoPlugin(abc.ABC):
    """Base class for mcpo plugins.

    All hooks have default no-op bodies so concrete plugins can override only
    what they need.  No hook is declared ``@abstractmethod``; the ABC is used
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
