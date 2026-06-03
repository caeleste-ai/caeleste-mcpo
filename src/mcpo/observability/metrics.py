import os
from typing import Optional


_registry = None
_metrics: Optional[dict] = None
_registered_servers: set[str] = set()
_registered_tools_by_server: dict[str, set[str]] = {}
_provider_labels = {"legacy", "env", "file", "http_callback"}
_auth_reason_labels = {"missing_token", "invalid_token", "callback_error"}


def is_enabled() -> bool:
    return os.getenv("MCPO_METRICS_ENABLED", "false").lower() == "true"


def get_metrics() -> Optional[dict]:
    """Returns metrics dict if enabled, None otherwise."""
    return _metrics


def setup_metrics(app) -> None:
    """Call once at app startup when MCPO_METRICS_ENABLED=true.

    Mounts /metrics route and registers all metric series.
    """
    if not is_enabled():
        return

    global _registry, _metrics
    if _metrics is None:
        from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

        _registry = CollectorRegistry()
        _metrics = {
            "request_total": Counter(
                "mcpo_request_total",
                "Total MCP tool invocations by configured tool and server.",
                ["tool", "server", "status", "transport"],
                registry=_registry,
            ),
            "request_duration_seconds": Histogram(
                "mcpo_request_duration_seconds",
                "MCP tool invocation duration in seconds.",
                ["tool", "server", "transport"],
                registry=_registry,
            ),
            "openapi_generation_failures_total": Counter(
                "mcpo_openapi_generation_failures_total",
                "Total OpenAPI endpoint generation failures by configured server.",
                ["server"],
                registry=_registry,
            ),
            "mcp_reconnects_total": Counter(
                "mcpo_mcp_reconnects_total",
                "Total MCP reconnect events by configured server.",
                ["server"],
                registry=_registry,
            ),
            "auth_failures_total": Counter(
                "mcpo_auth_failures_total",
                "Total authentication failures by provider and bounded reason.",
                ["provider", "reason"],
                registry=_registry,
            ),
            "active_sessions": Gauge(
                "mcpo_active_sessions",
                "Active MCP sessions by configured server.",
                ["server"],
                registry=_registry,
            ),
        }
        _initialize_auth_labels()

    from prometheus_client import make_asgi_app

    metrics_path = os.getenv("MCPO_METRICS_PATH", "/metrics")
    if not metrics_path.startswith("/"):
        metrics_path = f"/{metrics_path}"
    if not any(getattr(route, "path", None) == metrics_path for route in app.routes):
        app.mount(metrics_path, make_asgi_app(registry=_registry))


def register_server(server: str, transport: str = "unknown") -> None:
    if not is_enabled() or _metrics is None:
        return
    if server in _registered_servers:
        return
    _registered_servers.add(server)
    _registered_tools_by_server.setdefault(server, set())
    _metrics["openapi_generation_failures_total"].labels(server=server)
    _metrics["mcp_reconnects_total"].labels(server=server)
    _metrics["active_sessions"].labels(server=server).set(0)


def register_tool(tool: str, server: str, transport: str = "unknown") -> None:
    if not is_enabled() or _metrics is None:
        return
    register_server(server, transport)
    _registered_tools_by_server.setdefault(server, set()).add(tool)
    for status in ("success", "error"):
        _metrics["request_total"].labels(
            tool=tool,
            server=server,
            status=status,
            transport=transport,
        )
    _metrics["request_duration_seconds"].labels(
        tool=tool,
        server=server,
        transport=transport,
    )


def record_request(
    tool: str,
    server: str,
    status: str,
    transport: str,
    duration: float,
) -> None:
    if not is_enabled() or _metrics is None:
        return
    if status not in {"success", "error"} or not _is_registered_tool(server, tool):
        return
    _metrics["request_total"].labels(
        tool=tool,
        server=server,
        status=status,
        transport=transport,
    ).inc()
    _metrics["request_duration_seconds"].labels(
        tool=tool,
        server=server,
        transport=transport,
    ).observe(duration)


def record_openapi_failure(server: str) -> None:
    if not is_enabled() or _metrics is None or server not in _registered_servers:
        return
    _metrics["openapi_generation_failures_total"].labels(server=server).inc()


def record_reconnect(server: str) -> None:
    if not is_enabled() or _metrics is None or server not in _registered_servers:
        return
    _metrics["mcp_reconnects_total"].labels(server=server).inc()


def record_auth_failure(provider: str, reason: str) -> None:
    if not is_enabled() or _metrics is None:
        return
    if provider not in _provider_labels or reason not in _auth_reason_labels:
        return
    _metrics["auth_failures_total"].labels(provider=provider, reason=reason).inc()


def record_session_active(server: str, delta: int) -> None:
    if not is_enabled() or _metrics is None or server not in _registered_servers:
        return
    gauge = _metrics["active_sessions"].labels(server=server)
    if delta >= 0:
        gauge.inc(delta)
    else:
        gauge.dec(abs(delta))


def _initialize_auth_labels() -> None:
    if _metrics is None:
        return
    for provider in _provider_labels:
        for reason in _auth_reason_labels:
            _metrics["auth_failures_total"].labels(provider=provider, reason=reason)


def _is_registered_tool(server: str, tool: str) -> bool:
    return tool in _registered_tools_by_server.get(server, set())
