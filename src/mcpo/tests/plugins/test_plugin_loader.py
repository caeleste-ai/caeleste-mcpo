"""Tests for the plugin loader."""

import os
from unittest.mock import MagicMock, patch

import pytest

import mcpo.plugins.loader as loader_module
from mcpo.plugins.base import McpoPlugin
from mcpo.plugins.loader import get_plugins, reset_plugin_cache


class FakePlugin(McpoPlugin):
    """A plugin used as a fake entry point target."""


class NotAPlugin:
    """A class that does NOT subclass McpoPlugin — should be skipped."""


def _make_ep(name: str, plugin_cls):
    """Build a mock entry_point that loads *plugin_cls*."""
    ep = MagicMock()
    ep.name = name
    ep.value = f"fake.module:{plugin_cls.__name__}"
    ep.load.return_value = plugin_cls
    return ep


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_cache():
    """Always reset the loader cache before/after each test."""
    reset_plugin_cache()
    yield
    reset_plugin_cache()


# ---------------------------------------------------------------------------
# Disabled (default) behaviour
# ---------------------------------------------------------------------------

def test_get_plugins_returns_empty_when_disabled(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "false")
    result = get_plugins()
    assert result == []


def test_get_plugins_returns_empty_when_env_unset(monkeypatch):
    monkeypatch.delenv("MCPO_PLUGINS_ENABLED", raising=False)
    result = get_plugins()
    assert result == []


# ---------------------------------------------------------------------------
# Enabled behaviour
# ---------------------------------------------------------------------------

def test_get_plugins_returns_instances_when_enabled(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    ep = _make_ep("fake-plugin", FakePlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]):
        result = get_plugins()

    assert len(result) == 1
    assert isinstance(result[0], FakePlugin)


def test_get_plugins_cached_on_second_call(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    ep = _make_ep("fake-plugin", FakePlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]) as mock_eps:
        first = get_plugins()
        second = get_plugins()

    # entry_points should only be called once
    mock_eps.assert_called_once()
    assert first is second


def test_get_plugins_skips_non_mcpoplugin_class(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    ep = _make_ep("not-a-plugin", NotAPlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]):
        result = get_plugins()

    assert result == []


def test_get_plugins_survives_load_error(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    bad_ep = MagicMock()
    bad_ep.name = "broken-plugin"
    bad_ep.value = "no.such.module:Foo"
    bad_ep.load.side_effect = ImportError("no such module")

    with patch("mcpo.plugins.loader.entry_points", return_value=[bad_ep]):
        result = get_plugins()

    # Server must not crash — just returns empty list
    assert result == []


def test_get_plugins_survives_instantiation_error(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")

    class BrokenPlugin(McpoPlugin):
        def __init__(self):
            raise RuntimeError("boom")

    ep = _make_ep("broken-init", BrokenPlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]):
        result = get_plugins()

    assert result == []


def test_reset_plugin_cache_clears_state(monkeypatch):
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    ep = _make_ep("fake-plugin", FakePlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]):
        first = get_plugins()

    reset_plugin_cache()

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]) as mock_eps2:
        second = get_plugins()

    # After reset, entry_points should be called again
    mock_eps2.assert_called_once()
    assert first is not second


# ---------------------------------------------------------------------------
# on_request passthrough integration (no server needed)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_on_request_default_passthrough(monkeypatch):
    """Default on_request returns args unchanged."""
    monkeypatch.setenv("MCPO_PLUGINS_ENABLED", "true")
    ep = _make_ep("pass-plugin", FakePlugin)

    with patch("mcpo.plugins.loader.entry_points", return_value=[ep]):
        plugins = get_plugins()

    args = {"key": "value"}
    result = await plugins[0].on_request("srv", "tool", args)
    assert result == {"key": "value"}
