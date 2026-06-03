import asyncio
import logging
from typing import Any, Callable, Dict, Iterable, Optional

from fastapi import FastAPI

from mcpo.reload_state import (
    RouteEntry,
    RouteState,
    attach_route_entry,
    ensure_route_registry,
    get_or_create_route_entry,
)


logger = logging.getLogger(__name__)


CreateSubApp = Callable[
    [str, Dict[str, Any], Any, Optional[str], bool, Any, Any, Any], FastAPI
]
UnmountServers = Callable[[FastAPI, str, list[str]], None]


def diff_servers(
    old_config_data: Dict[str, Any], new_config_data: Dict[str, Any]
) -> tuple[set[str], set[str], set[str]]:
    old_servers = old_config_data.get("mcpServers", {})
    new_servers = new_config_data.get("mcpServers", {})

    old_names = set(old_servers.keys())
    new_names = set(new_servers.keys())
    to_add = new_names - old_names
    to_remove = old_names - new_names
    to_update = {
        server_name
        for server_name in old_names & new_names
        if old_servers[server_name] != new_servers[server_name]
    }
    return to_add, to_remove, to_update


def validate_reload_config(new_config_data: Dict[str, Any]) -> None:
    if not isinstance(new_config_data, dict):
        raise ValueError("Config reload requires a JSON object")
    if "mcpServers" not in new_config_data:
        raise ValueError("No 'mcpServers' found in config")
    if not isinstance(new_config_data["mcpServers"], dict):
        raise ValueError("'mcpServers' must be an object")


async def wait_for_drain(
    entries: Iterable[RouteEntry], drain_timeout: float
) -> list[RouteEntry]:
    entries = list(entries)
    if not entries:
        return []
    results = await asyncio.gather(
        *(entry.wait_drained(drain_timeout) for entry in entries)
    )
    return [entry for entry, drained in zip(entries, results) if not drained]


async def start_lifespan(main_app: FastAPI, server_name: str, sub_app: FastAPI) -> None:
    lifespan_context = None
    lifespan_factory = getattr(sub_app.router, "lifespan_context", None)
    if lifespan_factory:
        lifespan_context = lifespan_factory(sub_app)
    if lifespan_context and hasattr(lifespan_context, "__aenter__"):
        await lifespan_context.__aenter__()
        if not hasattr(main_app.state, "active_lifespans"):
            main_app.state.active_lifespans = {}
        main_app.state.active_lifespans[server_name] = lifespan_context
    else:
        logger.debug(
            "Skipping lifespan startup for server '%s' (no async context manager)",
            server_name,
        )


async def graceful_reload(
    main_app: FastAPI,
    new_config_data: Dict[str, Any],
    drain_timeout: float,
    cors_allow_origins,
    api_key,
    strict_auth,
    api_dependency,
    connection_timeout,
    lifespan_factory,
    path_prefix,
    create_sub_app: CreateSubApp,
    unmount_servers: UnmountServers,
) -> None:
    validate_reload_config(new_config_data)

    old_config_data = getattr(main_app.state, "config_data", {})
    backup_routes = list(main_app.router.routes)
    backup_openapi_schema = getattr(main_app, "openapi_schema", None)
    backup_lifespans = dict(getattr(main_app.state, "active_lifespans", {}))

    to_add, to_remove, to_update = diff_servers(old_config_data, new_config_data)
    draining_names = to_remove | to_update

    registry = ensure_route_registry(main_app)
    draining_entries = []
    for server_name in draining_names:
        entry = get_or_create_route_entry(main_app, server_name)
        entry.state = RouteState.DRAINING
        draining_entries.append(entry)

    timed_out = await wait_for_drain(draining_entries, drain_timeout)
    if timed_out:
        logger.warning(
            "reload_drain_timeout",
            extra={
                "event": "reload_drain_timeout",
                "servers": [entry.server_name for entry in timed_out],
                "in_flight": {
                    entry.server_name: entry.in_flight for entry in timed_out
                },
            },
        )

    try:
        if to_remove:
            logger.info("Removing servers: %s", sorted(to_remove))
        if to_update:
            logger.info("Updating servers: %s", sorted(to_update))
        if draining_names:
            unmount_servers(main_app, path_prefix, sorted(draining_names))
            for server_name in draining_names:
                entry = registry.get(server_name)
                if entry:
                    entry.state = RouteState.CLOSED

        servers_to_mount = sorted(to_add | to_update)
        if servers_to_mount:
            logger.info("Adding servers: %s", servers_to_mount)

        for server_name in servers_to_mount:
            server_cfg = new_config_data["mcpServers"][server_name]
            sub_app = create_sub_app(
                server_name,
                server_cfg,
                cors_allow_origins,
                api_key,
                strict_auth,
                api_dependency,
                connection_timeout,
                lifespan_factory,
            )
            if isinstance(sub_app, FastAPI):
                entry = RouteEntry(server_name=server_name)
                registry[server_name] = entry
                attach_route_entry(sub_app, entry)
            main_app.mount(f"{path_prefix}{server_name}", sub_app)
            if isinstance(sub_app, FastAPI):
                await start_lifespan(main_app, server_name, sub_app)

            if getattr(sub_app.state, "is_connected", False):
                logger.info("Successfully connected to new server: '%s'", server_name)
            else:
                logger.warning("Failed to connect to new server: '%s'", server_name)

        main_app.openapi_schema = None
        main_app.state.config_data = new_config_data
        logger.info("Config reload completed successfully")

        from mcpo.plugins.loader import get_plugins

        for _plugin in get_plugins():
            try:
                await _plugin.on_config_reload()
            except Exception:
                logger.exception(
                    "Plugin on_config_reload failed: %s", type(_plugin).__name__
                )
    except asyncio.CancelledError:
        main_app.router.routes = backup_routes
        main_app.openapi_schema = backup_openapi_schema
        main_app.state.active_lifespans = backup_lifespans
        raise
    except Exception:
        logger.exception("Error during config reload, keeping previous configuration")
        main_app.router.routes = backup_routes
        main_app.openapi_schema = backup_openapi_schema
        main_app.state.active_lifespans = backup_lifespans
        raise
