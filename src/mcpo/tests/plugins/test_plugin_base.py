"""Tests for McpoPlugin base class."""

import pytest
from mcpo.plugins.base import McpoPlugin


class MinimalPlugin(McpoPlugin):
    """Concrete plugin that overrides nothing — tests all defaults."""


class TrackingPlugin(McpoPlugin):
    """Concrete plugin that records which hooks were called."""

    def __init__(self):
        self.calls: list[str] = []

    async def on_startup(self) -> None:
        self.calls.append("on_startup")

    async def on_shutdown(self) -> None:
        self.calls.append("on_shutdown")

    async def on_request(self, server_name: str, tool_name: str, args: dict) -> dict:
        self.calls.append(f"on_request:{server_name}:{tool_name}")
        return {**args, "_tracked": True}

    async def on_config_reload(self) -> None:
        self.calls.append("on_config_reload")


@pytest.mark.asyncio
async def test_minimal_plugin_default_hooks_are_no_ops():
    plugin = MinimalPlugin()
    # Should not raise and should return args unchanged
    await plugin.on_startup()
    await plugin.on_shutdown()
    result = await plugin.on_request("srv", "tool", {"x": 1})
    assert result == {"x": 1}
    await plugin.on_config_reload()


@pytest.mark.asyncio
async def test_tracking_plugin_on_startup():
    plugin = TrackingPlugin()
    await plugin.on_startup()
    assert "on_startup" in plugin.calls


@pytest.mark.asyncio
async def test_tracking_plugin_on_shutdown():
    plugin = TrackingPlugin()
    await plugin.on_shutdown()
    assert "on_shutdown" in plugin.calls


@pytest.mark.asyncio
async def test_tracking_plugin_on_request_modifies_args():
    plugin = TrackingPlugin()
    result = await plugin.on_request("my-server", "my-tool", {"a": 1})
    assert result == {"a": 1, "_tracked": True}
    assert "on_request:my-server:my-tool" in plugin.calls


@pytest.mark.asyncio
async def test_tracking_plugin_on_config_reload():
    plugin = TrackingPlugin()
    await plugin.on_config_reload()
    assert "on_config_reload" in plugin.calls


def test_mcpo_plugin_is_abc():
    """McpoPlugin itself cannot be instantiated (it's an ABC)."""
    # Even though no methods are abstract, we can still subclass — but the ABC
    # marker is present.
    import abc
    assert issubclass(McpoPlugin, abc.ABC)


def test_concrete_plugin_is_instance_of_base():
    plugin = MinimalPlugin()
    assert isinstance(plugin, McpoPlugin)
