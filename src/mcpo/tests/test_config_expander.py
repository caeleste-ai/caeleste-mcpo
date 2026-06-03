import json
import logging

import pytest

from mcpo.config.expander import expand_config_env
from mcpo.main import load_config


def write_config(tmp_path, config):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    return config_path


def test_expansion_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("MCPO_CONFIG_ENV_EXPANSION", raising=False)
    monkeypatch.setenv("SOME_VAR", "expanded")
    config_path = write_config(
        tmp_path,
        {
            "mcpServers": {
                "server": {
                    "command": "${SOME_VAR}",
                    "args": ["--flag"],
                }
            }
        },
    )

    config = load_config(str(config_path))

    assert config["mcpServers"]["server"]["command"] == "${SOME_VAR}"


def test_simple_var_expansion():
    assert expand_config_env({"key": "${MY_VAR}"}, {"MY_VAR": "hello"}) == {
        "key": "hello"
    }


def test_default_used_when_var_missing():
    assert expand_config_env({"key": "${MISSING:-fallback}"}, {}) == {
        "key": "fallback"
    }


def test_missing_var_without_default_raises():
    with pytest.raises(KeyError, match="Config env var not set: UNSET_VAR"):
        expand_config_env({"key": "${UNSET_VAR}"}, {})


def test_nested_expansion():
    config = {
        "top": "${TOP}",
        "nested": {
            "list": ["prefix-${ITEM}", {"value": "${EMPTY:-fallback}"}],
            "unchanged": 3,
        },
        "${KEY_NOT_EXPANDED}": "literal-key",
    }

    expanded = expand_config_env(config, {"TOP": "root", "ITEM": "value", "EMPTY": ""})

    assert expanded == {
        "top": "root",
        "nested": {
            "list": ["prefix-value", {"value": "fallback"}],
            "unchanged": 3,
        },
        "${KEY_NOT_EXPANDED}": "literal-key",
    }
    assert config["top"] == "${TOP}"


def test_secret_not_logged(caplog):
    secret = "super-secret-token"

    with caplog.at_level(logging.DEBUG):
        expanded = expand_config_env({"token": "${SECRET_TOKEN}"}, {"SECRET_TOKEN": secret})

    assert expanded == {"token": secret}
    assert secret not in caplog.text


def test_idempotent():
    config = {"key": "${MY_VAR}", "default": "${MISSING:-fallback}"}
    environ = {"MY_VAR": "hello"}

    assert expand_config_env(config, environ) == expand_config_env(config, environ)
