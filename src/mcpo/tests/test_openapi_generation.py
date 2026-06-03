import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI

from mcpo.utils.main import get_model_fields, get_tool_handler


def build_dynamic_tool_app() -> FastAPI:
    app = FastAPI(title="OpenAPI regression app")

    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query"},
            "limit": {"type": "integer", "description": "Maximum results"},
        },
        "required": ["query"],
    }
    output_schema = {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "description": "Tool answer"},
            "scores": {
                "type": "array",
                "items": {"type": "number"},
                "description": "Result scores",
            },
        },
        "required": ["answer"],
    }

    form_model_fields = get_model_fields(
        "search_form_model",
        input_schema["properties"],
        input_schema["required"],
        input_schema.get("$defs", {}),
    )
    response_model_fields = get_model_fields(
        "search_response_model",
        output_schema["properties"],
        output_schema["required"],
        output_schema.get("$defs", {}),
    )

    app.post(
        "/search",
        summary="Search",
        description="Dynamic MCP tool endpoint",
        response_model_exclude_none=True,
    )(
        get_tool_handler(
            "search",
            form_model_fields,
            response_model_fields,
            {"enabled": False},
        )
    )

    return app


def assert_uses_concrete_response_schema(schema: dict) -> None:
    response_schema = schema["paths"]["/search"]["post"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]

    assert response_schema == {"$ref": "#/components/schemas/search_response_model"}
    assert "search_response_model" in schema["components"]["schemas"]


@pytest.mark.asyncio
async def test_concurrent_openapi_generation_is_stable_json_response():
    app = build_dynamic_tool_app()

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=True)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        responses = await asyncio.gather(
            *(client.get("/openapi.json") for _ in range(8))
        )

    assert all(response.status_code == 200 for response in responses)
    schemas = [response.json() for response in responses]
    assert all(schema["openapi"] for schema in schemas)
    assert all(schema == schemas[0] for schema in schemas)
    assert_uses_concrete_response_schema(schemas[0])


def test_openapi_generation_is_identical_across_sequential_calls():
    app = build_dynamic_tool_app()

    first_schema = app.openapi()
    second_schema = app.openapi()

    assert second_schema == first_schema
    assert_uses_concrete_response_schema(first_schema)


def test_openapi_schema_is_json_serializable():
    app = build_dynamic_tool_app()

    schema = app.openapi()

    json.dumps(schema)
