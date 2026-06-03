import json
import logging
import time
from pathlib import Path
from typing import Any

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
        self._cache: dict[str, tuple[AuthResult, float]] = {}
        self._observer = None
        self._handler: AuthFileChangeHandler | None = None
        self.reload()

    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        token_hash = self.hash_token(token)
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
        keys = frozenset(self._load_keys())
        self._keys = keys
        self._key_hashes = frozenset(self.hash_token(key) for key in keys)
        self._cache.clear()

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

    def _load_keys(self) -> list[str]:
        if self.fmt == "json":
            return self._load_json_keys()
        if self.fmt == "env":
            return self._load_env_keys()
        raise ValueError(f"Unsupported auth file format: {self.fmt!r}")

    def _load_json_keys(self) -> list[str]:
        data = json.loads(self.path.read_text())
        if isinstance(data, list):
            return self._string_items(data)
        if isinstance(data, dict):
            keys = data.get("keys", data.get("api_keys", []))
            if isinstance(keys, list):
                return self._string_items(keys)
        return []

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

    @staticmethod
    def _string_items(items: list[Any]) -> list[str]:
        return [item for item in items if isinstance(item, str)]

    def __enter__(self):
        self.start_watching()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop_watching()
