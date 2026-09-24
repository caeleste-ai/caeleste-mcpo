import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from mcpo.auth.providers.base import AuthProvider, AuthResult, ClientInfo


logger = logging.getLogger(__name__)


class AuthFileChangeHandler(FileSystemEventHandler):
    def __init__(self, provider: "FileAuthProvider"):
        self._provider = provider

    def on_modified(self, event):
        self._reload_if_target(event)

    def on_created(self, event):
        self._reload_if_target(event)

    def on_moved(self, event):
        if event.is_directory:
            return
        self._provider.reload_if_path(Path(str(event.dest_path)))

    def _reload_if_target(self, event):
        if event.is_directory:
            return
        self._provider.reload_if_path(Path(event.src_path))


class FileAuthProvider(AuthProvider):
    def __init__(self, path: str, fmt: str = "json", ttl_seconds: int = 60):
        self.path = Path(path)
        self.fmt = fmt
        self.ttl_seconds = ttl_seconds
        self._keys: frozenset[str] = frozenset()
        self._key_hashes: frozenset[str] = frozenset()
        self._records: dict[str, tuple[str, frozenset[str], datetime | None]] = {}
        self._file_version: tuple[int, int, int] | None = None
        self._cache: dict[str, tuple[AuthResult, float]] = {}
        self._observer = None
        self._handler: AuthFileChangeHandler | None = None
        self.reload()

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        self._reload_if_changed()
        token_hash = self.hash_token(token)
        record = self._records.get(token_hash)
        if record is not None:
            key_id, scopes, expires_at = record
            if expires_at is not None and datetime.now(timezone.utc) >= expires_at:
                return AuthResult(authenticated=False)
            logger.info(
                "auth_key_used key_id=%s method=%s path=%s",
                key_id, client_info.method, client_info.path,
            )
            return AuthResult(authenticated=True, principal=key_id, scopes=scopes)
        cached = self._cache.get(token_hash)
        now = time.monotonic()
        if cached and cached[1] > now:
            return cached[0]

        result = AuthResult(authenticated=token_hash in self._key_hashes)
        self._cache[token_hash] = (result, now + self.ttl_seconds)
        return result

    def reload_if_path(self, changed_path: Path) -> None:
        watched_path = self.path.resolve()
        event_path = changed_path.resolve()
        if event_path == watched_path or (
            event_path.name == watched_path.name and event_path.parent == watched_path.parent
        ):
            self.reload()

    def reload(self) -> None:
        keys, records = self._load_keys()
        self._keys = keys
        self._key_hashes = frozenset(self.hash_token(key) for key in keys)
        self._records = records
        self._cache.clear()
        stat = self.path.stat()
        self._file_version = (stat.st_dev, stat.st_ino, stat.st_mtime_ns)

    def _reload_if_changed(self) -> None:
        stat = self.path.stat()
        if self._file_version != (stat.st_dev, stat.st_ino, stat.st_mtime_ns):
            self.reload()

    def start_watching(self) -> None:
        if self._observer:
            return
        if not self.path.exists():
            logger.error("Auth file does not exist: %s", self.path)
            return
        self._handler = AuthFileChangeHandler(self)
        observer = Observer()
        observer.schedule(self._handler, str(self.path.parent), recursive=False)
        observer.start()
        self._observer = observer

    def stop_watching(self) -> None:
        if not self._observer:
            return
        self._observer.stop()
        self._observer.join()
        self._observer = None
        self._handler = None

    def _load_keys(self) -> tuple[frozenset[str], dict[str, tuple[str, frozenset[str], datetime | None]]]:
        if self.fmt == "json":
            return self._load_json_keys()
        if self.fmt == "env":
            return frozenset(self._load_env_keys()), {}
        raise ValueError(f"Unsupported auth file format: {self.fmt!r}")

    def _load_json_keys(self) -> tuple[frozenset[str], dict[str, tuple[str, frozenset[str], datetime | None]]]:
        data = json.loads(self.path.read_text())
        if isinstance(data, dict):
            data = data.get("keys", data.get("api_keys"))
        if isinstance(data, list):
            keys: set[str] = set()
            records: dict[str, tuple[str, frozenset[str], datetime | None]] = {}
            ids: set[str] = set()
            for item in data:
                if isinstance(item, str) and item:
                    keys.add(item)
                    continue
                if not isinstance(item, dict):
                    raise ValueError("Auth keys must be nonempty strings or key records")
                key_id = item.get("id")
                key_hash = item.get("key_hash")
                scopes = item.get("scopes")
                if not isinstance(key_id, str) or not key_id or not isinstance(key_hash, str) or len(key_hash) != 64:
                    raise ValueError("Key record requires an id and SHA-256 key_hash")
                try:
                    bytes.fromhex(key_hash)
                except ValueError as exc:
                    raise ValueError("Invalid SHA-256 key_hash") from exc
                if (
                    not isinstance(scopes, list)
                    or not scopes
                    or any(
                        not isinstance(scope, str)
                        or scope not in {"mcpo.read", "mcpo.write", "mcpo.admin"}
                        for scope in scopes
                    )
                ):
                    raise ValueError("Key record requires valid mcpo scopes")
                expires_at = item.get("expires_at")
                expiry = None
                if expires_at is not None:
                    if not isinstance(expires_at, str):
                        raise ValueError("expires_at must be an ISO 8601 timestamp")
                    try:
                        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                    except ValueError as exc:
                        raise ValueError("Invalid expires_at timestamp") from exc
                    if expiry.tzinfo is None:
                        raise ValueError("expires_at must include a timezone")
                normalized_hash = key_hash.lower()
                if key_id in ids or normalized_hash in records:
                    raise ValueError("Duplicate key id or hash")
                ids.add(key_id)
                records[normalized_hash] = (key_id, frozenset(scopes), expiry)
            if any(self.hash_token(key) in records for key in keys):
                raise ValueError("Duplicate key hash")
            if keys and records:
                raise ValueError("Do not mix legacy plaintext keys and scoped key records")
            return frozenset(keys), records
        raise ValueError("Auth file must contain a list of keys")

    def _load_env_keys(self) -> list[str]:
        keys: list[str] = []
        for line in self.path.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            if name.strip() == "API_KEY":
                keys.append(value.strip())
        return keys

    def __enter__(self):
        self.start_watching()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop_watching()
