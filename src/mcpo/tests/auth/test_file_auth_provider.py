import json
from pathlib import Path

import pytest
from watchdog.events import FileModifiedEvent

from mcpo.auth.providers.base import ClientInfo
from mcpo.auth.providers.file import AuthFileChangeHandler, FileAuthProvider


def test_loads_keys_from_json_file_on_startup(tmp_path: Path):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps({"keys": ["one", "two"]}))

    provider = FileAuthProvider(str(auth_file))

    assert provider._keys == frozenset({"one", "two"})


@pytest.mark.asyncio
async def test_authenticates_valid_key_and_rejects_invalid(tmp_path: Path):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps({"api_keys": ["secret"]}))
    provider = FileAuthProvider(str(auth_file))

    valid = await provider.authenticate("secret", ClientInfo())
    invalid = await provider.authenticate("wrong", ClientInfo())

    assert valid.authenticated is True
    assert invalid.authenticated is False


@pytest.mark.asyncio
async def test_file_update_reloads_keys_via_handler(tmp_path: Path):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps(["old-key"]))
    provider = FileAuthProvider(str(auth_file))
    handler = AuthFileChangeHandler(provider)

    assert (await provider.authenticate("old-key", ClientInfo())).authenticated is True
    auth_file.write_text(json.dumps(["new-key"]))
    handler.on_modified(FileModifiedEvent(str(auth_file)))

    assert (await provider.authenticate("old-key", ClientInfo())).authenticated is False
    assert (await provider.authenticate("new-key", ClientInfo())).authenticated is True


def test_loads_env_format_keys(tmp_path: Path):
    auth_file = tmp_path / "keys.env"
    auth_file.write_text("# ignored\n\nAPI_KEY=one\nOTHER=ignored\nAPI_KEY=two\n")

    provider = FileAuthProvider(str(auth_file), fmt="env")

    assert provider._keys == frozenset({"one", "two"})
