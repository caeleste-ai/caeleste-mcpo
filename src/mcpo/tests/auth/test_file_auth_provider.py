import json
import hashlib
import logging
import os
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


def record(key: str, key_id: str = "key-1", scopes=None, expires_at=None):
    return {
        "id": key_id,
        "key_hash": hashlib.sha256(key.encode()).hexdigest(),
        "scopes": scopes or ["mcpo.read"],
        "expires_at": expires_at,
    }


@pytest.mark.asyncio
async def test_scoped_hashes_expiry_and_attribution(tmp_path: Path, caplog):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps({"keys": [
        record("valid"),
        record("expired", "key-2", expires_at="2020-01-01T00:00:00Z"),
    ]}))
    provider = FileAuthProvider(str(auth_file))

    with caplog.at_level(logging.INFO):
        result = await provider.authenticate("valid", ClientInfo(method="POST", path="/tool"))
    assert result.authenticated and result.principal == "key-1"
    assert result.scopes == frozenset({"mcpo.read"})
    assert "key_id=key-1" in caplog.text
    assert "valid" not in caplog.text
    assert not (await provider.authenticate("expired", ClientInfo())).authenticated
    assert not (await provider.authenticate("wrong", ClientInfo())).authenticated


@pytest.mark.asyncio
async def test_atomic_replace_revokes_without_watcher_or_restart(tmp_path: Path):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps([record("old")]))
    provider = FileAuthProvider(str(auth_file))
    replacement = tmp_path / "replacement.json"
    replacement.write_text(json.dumps([record("new", scopes=["mcpo.write"])]))
    os.replace(replacement, auth_file)

    assert not (await provider.authenticate("old", ClientInfo())).authenticated
    assert (await provider.authenticate("new", ClientInfo())).scopes == frozenset({"mcpo.write"})


@pytest.mark.parametrize("data", [
    {"keys": [{"id": "bad", "key_hash": "not a hash", "scopes": ["mcpo.read"]}]},
    [record("one"), record("one", "other")],
    [record("one", scopes=["unknown"])],
    [record("one", scopes=[{}])],
    [record("one", expires_at="2026-01-01")],
    [record("one"), "legacy"],
    {"keys": "not a list"},
])
def test_invalid_key_files_fail_closed(tmp_path: Path, data):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        FileAuthProvider(str(auth_file))


@pytest.mark.asyncio
async def test_invalid_replacement_never_uses_stale_credentials(tmp_path: Path):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps([record("old")]))
    provider = FileAuthProvider(str(auth_file))
    auth_file.write_text("{invalid")
    with pytest.raises(json.JSONDecodeError):
        await provider.authenticate("old", ClientInfo())
