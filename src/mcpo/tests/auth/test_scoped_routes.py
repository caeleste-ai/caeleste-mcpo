import hashlib
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.types import Tool, ToolAnnotations

from mcpo.main import create_dynamic_endpoints
from mcpo.utils.auth import get_verify_api_key


def test_tool_annotations_gate_scoped_keys(tmp_path, monkeypatch):
    auth_file = tmp_path / "keys.json"
    auth_file.write_text(json.dumps({"keys": [
        {
            "id": "reader",
            "key_hash": hashlib.sha256(b"read-key").hexdigest(),
            "scopes": ["mcpo.read"],
        },
        {
            "id": "writer",
            "key_hash": hashlib.sha256(b"write-key").hexdigest(),
            "scopes": ["mcpo.write"],
        },
    ]}))
    monkeypatch.setenv("MCPO_AUTH_PROVIDER", "file")
    monkeypatch.setenv("MCPO_AUTH_FILE", str(auth_file))

    async def handler():
        return {"ok": True}

    monkeypatch.setattr("mcpo.main.get_tool_handler", lambda *args: handler)

    class Session:
        async def initialize(self):
            return SimpleNamespace(serverInfo=None, instructions=None)

        async def list_tools(self):
            return SimpleNamespace(tools=[
                Tool(name="read", inputSchema={"type": "object"}, annotations=ToolAnnotations(readOnlyHint=True)),
                Tool(name="write", inputSchema={"type": "object"}),
            ])

    app = FastAPI()
    app.state.session = Session()
    import asyncio
    asyncio.run(create_dynamic_endpoints(app, get_verify_api_key("")))
    client = TestClient(app)
    for key, path, expected in [
        ("read-key", "/read", 200),
        ("read-key", "/write", 403),
        ("write-key", "/read", 200),
        ("write-key", "/write", 200),
        ("wrong", "/read", 401),
    ]:
        assert client.post(path, headers={"Authorization": f"Bearer {key}"}).status_code == expected
