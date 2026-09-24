import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Mount

from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

from mcpo.utils.auth import APIKeyMiddleware, get_verify_api_key, require_tool_scope
from mcpo.utils.main import (
    get_model_fields,
    get_tool_handler,
    normalize_server_type,
)
from mcpo.utils.config_watcher import ConfigWatcher
from mcpo.utils.headers import validate_client_header_forwarding_config
from mcpo.utils.oauth import create_oauth_provider
from mcpo.observability.health import create_health_router
from mcpo.observability.logging import configure_logging
from mcpo.observability.metrics import (
    record_openapi_failure,
    record_reconnect,
    record_session_active,
    register_server,
    register_tool,
    setup_metrics,
)
from mcpo.reload_state import RouteState, attach_route_entry, get_or_create_route_entry
from mcpo.plugins.loader import get_plugins


logger = logging.getLogger(__name__)

CONNECTION_TIMEOUT = os.getenv("CONNECTION_TIMEOUT", None)


class GracefulShutdown:
    def __init__(self):
        self.shutdown_event = asyncio.Event()
        self.tasks = set()

    def handle_signal(self, sig, frame=None):
        """Handle shutdown signals gracefully"""
        logger.info(
            f"\nReceived {signal.Signals(sig).name}, initiating graceful shutdown..."
        )
        self.shutdown_event.set()

    def track_task(self, task):
        """Track tasks for cleanup"""
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


class MCPConnectionManager:
    """
    Manages lifecycle of the MCP ClientSession and underlying transport so that
    we can reconnect transparently when the remote server drops the connection.
    """

    def __init__(
        self,
        *,
        server_type: str,
        command: Optional[str],
        args: List[str],
        env: Dict[str, str],
        headers: Optional[Dict[str, str]],
        connection_timeout: Optional[int],
        auth_provider: Optional[Any] = None,
        server_name: Optional[str] = None,
    ):
        self.server_type = normalize_server_type(server_type)
        self.command = command
        self.args = args
        self.env = env
        self.headers = headers
        self.connection_timeout = connection_timeout
        self.auth_provider = auth_provider
        self.server_name = server_name

        self._session: Optional[ClientSession] = None
        self._client_context = None
        self._lock = asyncio.Lock()
        self._initialize_lock = asyncio.Lock()
        self._initialize_result = None
        self._initialized = False

    @property
    def current_session(self) -> Optional[ClientSession]:
        return self._session

    async def get_session(self) -> ClientSession:
        async with self._lock:
            if self._session is None:
                await self._open_session_locked()
            return self._session

    async def ensure_initialized(self):
        session = await self.get_session()
        if self._initialized and self._initialize_result is not None:
            return session, self._initialize_result

        async with self._initialize_lock:
            if not self._initialized or self._initialize_result is None:
                initialize_result = await session.initialize()
                self._initialize_result = initialize_result
                self._initialized = True
            else:
                initialize_result = self._initialize_result

        return session, initialize_result

    async def reconnect(self):
        async with self._lock:
            await self._close_session_locked()
            await self._open_session_locked()
        if self.server_name:
            record_reconnect(self.server_name)
        # Run initialize outside of the lock to avoid deadlocks on nested calls
        return await self.ensure_initialized()

    async def close(self):
        async with self._lock:
            await self._close_session_locked()

    async def _open_session_locked(self):
        client_context = self._create_client_context()
        try:
            connection = await client_context.__aenter__()
        except Exception:
            # Ensure the context is closed if entering fails
            with contextlib.suppress(Exception):
                await client_context.__aexit__(None, None, None)
            raise

        reader, writer, *_ = connection
        session = ClientSession(reader, writer)
        try:
            await session.__aenter__()
        except Exception:
            with contextlib.suppress(Exception):
                await session.__aexit__(None, None, None)
            with contextlib.suppress(Exception):
                await client_context.__aexit__(None, None, None)
            raise

        self._client_context = client_context
        self._session = session
        self._initialized = False
        self._initialize_result = None

    async def _close_session_locked(self):
        session, client_context = self._session, self._client_context
        self._session = None
        self._client_context = None
        self._initialized = False
        self._initialize_result = None

        if session is not None:
            with contextlib.suppress(Exception):
                await session.__aexit__(None, None, None)

        if client_context is not None:
            with contextlib.suppress(Exception):
                await client_context.__aexit__(None, None, None)

    def _create_client_context(self):
        if self.server_type == "stdio":
            server_params = StdioServerParameters(
                command=self.command,
                args=self.args,
                env={**os.environ, **self.env},
            )
            return stdio_client(server_params)
        if self.server_type == "sse":
            timeout = self.connection_timeout or 900
            return sse_client(
                url=self.args[0],
                sse_read_timeout=timeout,
                headers=self.headers,
            )
        if self.server_type == "streamable-http":
            return streamablehttp_client(
                url=self.args[0],
                headers=self.headers,
                auth=self.auth_provider,
            )
        raise ValueError(f"Unsupported server type: {self.server_type}")


def validate_server_config(server_name: str, server_cfg: Dict[str, Any]) -> None:
    """Validate individual server configuration."""
    server_type = server_cfg.get("type")

    if normalize_server_type(server_type) in ("sse", "streamable-http"):
        if not server_cfg.get("url"):
            raise ValueError(
                f"Server '{server_name}' of type '{server_type}' requires a 'url' field"
            )
    elif server_cfg.get("command"):
        # stdio server
        if not isinstance(server_cfg["command"], str):
            raise ValueError(f"Server '{server_name}' 'command' must be a string")
        if server_cfg.get("args") and not isinstance(server_cfg["args"], list):
            raise ValueError(f"Server '{server_name}' 'args' must be a list")
    elif server_cfg.get("url") and not server_type:
        # Fallback for old SSE config without explicit type
        pass
    else:
        raise ValueError(f"Server '{server_name}' must have either 'command' for stdio or 'type' and 'url' for remote servers")
    
    # Validate disabledTools (supports camelCase & snake_case for backwards compatibility)
    disabled_tools = server_cfg.get("disabledTools")
    if disabled_tools is None:
        disabled_tools = server_cfg.get("disabled_tools")
    if disabled_tools is not None:
        if not isinstance(disabled_tools, list):
            raise ValueError(f"Server '{server_name}' 'disabledTools' must be a list")
        for tool_name in disabled_tools:
            if not isinstance(tool_name, str):
                raise ValueError(f"Server '{server_name}' 'disabledTools' must contain only strings")


def load_config(config_path: str) -> Dict[str, Any]:
    """Load and validate config from file."""
    try:
        with open(config_path, "r") as f:
            config_data = json.load(f)

        if os.getenv("MCPO_CONFIG_ENV_EXPANSION", "false").lower() == "true":
            from mcpo.config.expander import expand_config_env

            config_data = expand_config_env(config_data)

        mcp_servers = config_data.get("mcpServers", {})
        if not mcp_servers:
            logger.error(f"No 'mcpServers' found in config file: {config_path}")
            raise ValueError("No 'mcpServers' found in config file.")

        # Validate each server configuration
        for server_name, server_cfg in mcp_servers.items():
            validate_server_config(server_name, server_cfg)

            # Validate client header forwarding configuration if present
            header_config = server_cfg.get("client_header_forwarding", {})
            if header_config:
                validate_client_header_forwarding_config(server_name, header_config)

        return config_data
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in config file {config_path}: {e}")
        raise
    except FileNotFoundError:
        logger.error(f"Config file not found: {config_path}")
        raise
    except ValueError as e:
        logger.error(f"Invalid configuration: {e}")
        raise


def create_sub_app(
    server_name: str,
    server_cfg: Dict[str, Any],
    cors_allow_origins,
    api_key: Optional[str],
    strict_auth: bool,
    api_dependency,
    connection_timeout,
    lifespan,
) -> FastAPI:
    """Create a sub-application for an MCP server."""
    sub_app = FastAPI(
        title=f"{server_name}",
        description=f"{server_name} MCP Server\n\n- [back to tool list](/docs)",
        version="1.0",
        lifespan=lifespan,
    )

    sub_app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_allow_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Configure server type and connection parameters
    if server_cfg.get("command"):
        # stdio
        sub_app.state.server_type = "stdio"
        sub_app.state.command = server_cfg["command"]
        sub_app.state.args = server_cfg.get("args", [])
        sub_app.state.env = {**os.environ, **server_cfg.get("env", {})}

    server_config_type = server_cfg.get("type")
    if server_config_type == "sse" and server_cfg.get("url"):
        sub_app.state.server_type = "sse"
        sub_app.state.args = [server_cfg["url"]]
        sub_app.state.headers = server_cfg.get("headers")
    elif normalize_server_type(
        server_config_type
    ) == "streamable-http" and server_cfg.get("url"):
        url = server_cfg["url"]
        sub_app.state.server_type = "streamablehttp"
        sub_app.state.args = [url]
        sub_app.state.headers = server_cfg.get("headers")
    elif not server_config_type and server_cfg.get(
        "url"
    ):  # Fallback for old SSE config
        sub_app.state.server_type = "sse"
        sub_app.state.args = [server_cfg["url"]]
        sub_app.state.headers = server_cfg.get("headers")

    if api_key and strict_auth:
        sub_app.add_middleware(APIKeyMiddleware, api_key=api_key)

    sub_app.state.api_dependency = api_dependency
    sub_app.state.connection_timeout = connection_timeout
    sub_app.state.config_server_name = server_name

    # Store list of tools to be disabled, if present (accept both key styles)
    disabled_tools = server_cfg.get("disabledTools")
    if disabled_tools is None:
        disabled_tools = server_cfg.get("disabled_tools", [])
    sub_app.state.disabled_tools = disabled_tools

    
    # Store client header forwarding configuration
    sub_app.state.client_header_forwarding = server_cfg.get(
        "client_header_forwarding", {"enabled": False}
    )

    # Store OAuth configuration if present
    sub_app.state.oauth_config = server_cfg.get("oauth")


    return sub_app


def mount_config_servers(
    main_app: FastAPI,
    config_data: Dict[str, Any],
    cors_allow_origins,
    api_key: Optional[str],
    strict_auth: bool,
    api_dependency,
    connection_timeout,
    lifespan,
    path_prefix: str,
):
    """Mount MCP servers from config data."""
    mcp_servers = config_data.get("mcpServers", {})

    logger.info("Configuring MCP Servers:")
    for server_name, server_cfg in mcp_servers.items():
        register_server(server_name, normalize_server_type(server_cfg.get("type", "stdio")))
        sub_app = create_sub_app(
            server_name,
            server_cfg,
            cors_allow_origins,
            api_key,
            strict_auth,
            api_dependency,
            connection_timeout,
            lifespan,
        )
        attach_route_entry(sub_app, get_or_create_route_entry(main_app, server_name))
        main_app.mount(f"{path_prefix}{server_name}", sub_app)


def unmount_servers(main_app: FastAPI, path_prefix: str, server_names: list):
    """Unmount specific MCP servers."""
    mount_paths = {f"{path_prefix}{server_name}" for server_name in server_names}
    main_app.router.routes = [
        route
        for route in main_app.router.routes
        if not (hasattr(route, "path") and route.path in mount_paths)
    ]
    main_app.openapi_schema = None

    route_registry = getattr(main_app.state, "route_registry", {})
    for server_name in server_names:
        if server_name in route_registry:
            route_registry[server_name].state = RouteState.CLOSED

    active_lifespans = getattr(main_app.state, "active_lifespans", {})

    for server_name in server_names:
        # Clean up lifespan context if it exists
        if server_name in active_lifespans:
            lifespan_context = active_lifespans.pop(server_name)
            try:
                # Schedule cleanup of the lifespan context
                asyncio.create_task(lifespan_context.__aexit__(None, None, None))
            except Exception as e:
                logger.warning(f"Error cleaning up lifespan for {server_name}: {e}")


async def reload_config_handler(main_app: FastAPI, new_config_data: Dict[str, Any]):
    """Handle config reload by comparing and updating mounted servers."""
    from mcpo.config.reload import graceful_reload

    drain_timeout = float(os.getenv("MCPO_DRAIN_TIMEOUT", "30"))
    await graceful_reload(
        main_app,
        new_config_data,
        drain_timeout,
        getattr(main_app.state, "cors_allow_origins", ["*"]),
        getattr(main_app.state, "api_key", None),
        getattr(main_app.state, "strict_auth", False),
        getattr(main_app.state, "api_dependency", None),
        getattr(main_app.state, "connection_timeout", None),
        getattr(main_app.state, "lifespan", None),
        getattr(main_app.state, "path_prefix", "/"),
        create_sub_app,
        unmount_servers,
    )


async def create_dynamic_endpoints(app: FastAPI, api_dependency=None):
    session_manager: Optional[MCPConnectionManager] = getattr(
        app.state, "session_manager", None
    )

    if session_manager:
        session, result = await session_manager.ensure_initialized()
        app.state.session = session
    else:
        session: Optional[ClientSession] = getattr(app.state, "session", None)
        if not session:
            raise ValueError("Session is not initialized in the app state.")
        result = await session.initialize()
    server_info = getattr(result, "serverInfo", None)
    if server_info:
        app.title = server_info.name or app.title
        app.description = (
            f"{server_info.name} MCP Server" if server_info.name else app.description
        )
        app.version = server_info.version or app.version

    instructions = getattr(result, "instructions", None)
    if instructions:
        app.description = instructions

    tools_result = await session.list_tools()
    tools = tools_result.tools
    
    # Filter out disabled tools
    disabled_tools = getattr(app.state, "disabled_tools", [])
    if disabled_tools:
        original_count = len(tools)
        tools = [tool for tool in tools if tool.name not in disabled_tools]
        filtered_count = original_count - len(tools)
        if filtered_count > 0:
            logger.info(f"Filtered out {filtered_count} tool(s) for server '{app.title}': {disabled_tools}")

    for tool in tools:
        endpoint_name = tool.name
        endpoint_description = tool.description

        inputSchema = tool.inputSchema
        outputSchema = getattr(tool, "outputSchema", None)

        form_model_fields = get_model_fields(
            f"{endpoint_name}_form_model",
            inputSchema.get("properties", {}),
            inputSchema.get("required", []),
            inputSchema.get("$defs", {}),
        )

        response_model_fields = None
        if outputSchema:
            response_model_fields = get_model_fields(
                f"{endpoint_name}_response_model",
                outputSchema.get("properties", {}),
                outputSchema.get("required", []),
                outputSchema.get("$defs", {}),
            )

        # Get client header forwarding configuration from app state
        client_header_forwarding_config = getattr(
            app.state, "client_header_forwarding", {"enabled": False}
        )

        tool_handler = get_tool_handler(
            endpoint_name,
            form_model_fields,
            response_model_fields,
            client_header_forwarding_config,
        )

        server_name = getattr(app.state, "config_server_name", app.title)
        transport = normalize_server_type(getattr(app.state, "server_type", "stdio"))
        register_tool(endpoint_name, server_name, transport)
        try:
            annotations = getattr(tool, "annotations", None)
            read_only = annotations is not None and annotations.readOnlyHint is True
            app.post(
                f"/{endpoint_name}",
                summary=endpoint_name.replace("_", " ").title(),
                description=endpoint_description,
                response_model_exclude_none=True,
                dependencies=[Depends(require_tool_scope(api_dependency, read_only))] if api_dependency else [],
            )(tool_handler)
        except Exception:
            record_openapi_failure(server_name)
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    server_type = normalize_server_type(getattr(app.state, "server_type", "stdio"))
    command = getattr(app.state, "command", None)
    args = getattr(app.state, "args", [])
    args = args if isinstance(args, list) else [args]
    env = getattr(app.state, "env", {})
    connection_timeout = getattr(app.state, "connection_timeout", CONNECTION_TIMEOUT)
    api_dependency = getattr(app.state, "api_dependency", None)
    path_prefix = getattr(app.state, "path_prefix", "/")

    # Get shutdown handler from app state
    shutdown_handler = getattr(app.state, "shutdown_handler", None)

    is_main_app = not command and not (
        server_type in ["sse", "streamable-http"] and args
    )

    if is_main_app:
        async with AsyncExitStack() as stack:
            successful_servers = []
            failed_servers = []

            sub_lifespans = [
                (route.app, route.app.router.lifespan_context(route.app))
                for route in app.routes
                if isinstance(route, Mount) and isinstance(route.app, FastAPI)
            ]

            for sub_app, lifespan_context in sub_lifespans:
                server_name = sub_app.title
                logger.info(f"Initiating connection for server: '{server_name}'...")
                try:
                    await stack.enter_async_context(lifespan_context)
                    is_connected = getattr(sub_app.state, "is_connected", False)
                    if is_connected:
                        logger.info(f"Successfully connected to '{server_name}'.")
                        successful_servers.append(server_name)
                    else:
                        logger.warning(
                            f"Connection attempt for '{server_name}' finished, but status is not 'connected'."
                        )
                        failed_servers.append(server_name)
                except asyncio.CancelledError as e:
                    if shutdown_handler and shutdown_handler.shutdown_event.is_set():
                        raise
                    logger.error(
                        f"Failed to establish connection for server: '{server_name}' - CancelledError: {e}",
                        exc_info=True,
                    )
                    failed_servers.append(server_name)
                except Exception as e:
                    error_class_name = type(e).__name__
                    if error_class_name == "ExceptionGroup" or (
                        hasattr(e, "exceptions") and hasattr(e, "message")
                    ):
                        logger.error(
                            f"Failed to establish connection for server: '{server_name}' - Multiple errors occurred:"
                        )
                        # Log each individual exception from the group
                        exceptions = getattr(e, "exceptions", [])
                        for idx, exc in enumerate(exceptions):
                            logger.error(
                                f"  Error {idx + 1}: {type(exc).__name__}: {exc}"
                            )
                            # Also log traceback for each exception
                            if hasattr(exc, "__traceback__"):
                                import traceback

                                tb_lines = traceback.format_exception(
                                    type(exc), exc, exc.__traceback__
                                )
                                for line in tb_lines:
                                    logger.debug(f"    {line.rstrip()}")
                    else:
                        logger.error(
                            f"Failed to establish connection for server: '{server_name}' - {type(e).__name__}: {e}",
                            exc_info=True,
                        )
                    failed_servers.append(server_name)

            logger.info("\n--- Server Startup Summary ---")
            if successful_servers:
                logger.info("Successfully connected to:")
                for name in successful_servers:
                    logger.info(f"  - {name}")
                app.description += "\n\n- **available tools**："
                for name in successful_servers:
                    docs_path = urljoin(path_prefix, f"{name}/docs")
                    app.description += f"\n    - [{name}]({docs_path})"
            if failed_servers:
                logger.warning("Failed to connect to:")
                for name in failed_servers:
                    logger.warning(f"  - {name}")
            logger.info("--------------------------\n")

            if not successful_servers:
                logger.error("No MCP servers could be reached.")

            for _plugin in get_plugins():
                try:
                    await _plugin.on_startup()
                except Exception:
                    logger.exception("Plugin on_startup failed: %s", type(_plugin).__name__)

            try:
                yield
            finally:
                for _plugin in get_plugins():
                    try:
                        await _plugin.on_shutdown()
                    except Exception:
                        logger.exception(
                            "Plugin on_shutdown failed: %s", type(_plugin).__name__
                        )
            # The AsyncExitStack will handle the graceful shutdown of all servers
            # when the 'with' block is exited.
    else:
        # This is a sub-app's lifespan
        app.state.is_connected = False
        try:
            # Check for OAuth configuration
            oauth_config = getattr(app.state, "oauth_config", None)
            auth_provider = None

            if oauth_config:
                server_name = app.title
                logger.info(f"OAuth configuration detected for server: {server_name}")
                try:
                    auth_provider = await create_oauth_provider(
                        server_name=server_name,
                        oauth_config=oauth_config,
                        storage_type=oauth_config.get("storage_type", "file"),
                    )
                    logger.info(f"OAuth provider created for server: {server_name}")
                except Exception as e:
                    logger.error(
                        f"Failed to create OAuth provider for {server_name}: {e}"
                    )
                    raise

            if oauth_config and server_type == "stdio":
                logger.warning("OAuth not supported for stdio server type")
            if oauth_config and server_type == "sse":
                logger.warning("OAuth not supported for SSE server type")

            headers = getattr(app.state, "headers", None)
            session_manager = MCPConnectionManager(
                server_type=server_type,
                command=command,
                args=args,
                env=env,
                headers=headers,
                connection_timeout=connection_timeout,
                auth_provider=auth_provider,
                server_name=getattr(app.state, "config_server_name", app.title),
            )
            app.state.session_manager = session_manager

            session = await session_manager.get_session()
            app.state.session = session
            await create_dynamic_endpoints(app, api_dependency=api_dependency)
            app.state.is_connected = True
            record_session_active(getattr(app.state, "config_server_name", app.title), 1)
            try:
                yield
            finally:
                record_session_active(getattr(app.state, "config_server_name", app.title), -1)
        except Exception as e:
            # Log the full exception with traceback for debugging
            logger.error(
                f"Failed to connect to MCP server '{app.title}': {type(e).__name__}: {e}",
                exc_info=True,
            )
            app.state.is_connected = False
            # Re-raise the exception so it propagates to the main app's lifespan
            raise
        finally:
            session_manager = getattr(app.state, "session_manager", None)
            if session_manager:
                await session_manager.close()
                app.state.session_manager = None
            app.state.session = None


async def run(
    host: str = "127.0.0.1",
    port: int = 8000,
    api_key: Optional[str] = "",
    cors_allow_origins=["*"],
    **kwargs,
):
    hot_reload = kwargs.get("hot_reload", False)
    # Server API Key
    api_keys_file = kwargs.get("api_keys_file")
    if api_keys_file and api_key:
        raise ValueError("--api-key and --api-keys-file cannot be combined")
    if api_keys_file:
        os.environ["MCPO_AUTH_PROVIDER"] = "file"
        os.environ["MCPO_AUTH_FILE"] = api_keys_file
        os.environ["MCPO_AUTH_FILE_FORMAT"] = "json"
    auth_enabled = bool(api_key or api_keys_file)
    api_dependency = get_verify_api_key(api_key or "") if auth_enabled else None
    connection_timeout = kwargs.get("connection_timeout", None)
    strict_auth = kwargs.get("strict_auth", False)

    # MCP Server
    server_type = normalize_server_type(kwargs.get("server_type"))
    server_command = kwargs.get("server_command")

    # MCP Config
    config_path = kwargs.get("config_path")

    # mcpo server
    name = kwargs.get("name") or "MCP OpenAPI Proxy"
    description = (
        kwargs.get("description") or "Automatically generated API from MCP Tool Schemas"
    )
    version = kwargs.get("version") or "1.0"

    ssl_certfile = kwargs.get("ssl_certfile")
    ssl_keyfile = kwargs.get("ssl_keyfile")
    path_prefix = kwargs.get("path_prefix") or "/"
    root_path = kwargs.get("root_path") or ""

    # Configure logging based on LOG_LEVEL environment variable
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    try:
        numeric_level = getattr(logging, log_level, None)
        if not isinstance(numeric_level, int):
            raise ValueError(f"Invalid log level: {log_level}")
    except (ValueError, AttributeError):
        logger.warning(f"Invalid LOG_LEVEL '{log_level}', defaulting to INFO")
        numeric_level = logging.INFO

    configure_logging(numeric_level)

    # Suppress HTTP request logs
    class HTTPRequestFilter(logging.Filter):
        def filter(self, record):
            return not (
                record.levelname == "INFO" and "HTTP Request:" in record.getMessage()
            )

    # Apply filter to suppress HTTP request logs
    logging.getLogger("uvicorn.access").addFilter(HTTPRequestFilter())
    logging.getLogger("httpx.access").addFilter(HTTPRequestFilter())
    logger.info("Starting MCPO Server...")
    logger.info(f"  Name: {name}")
    logger.info(f"  Version: {version}")
    logger.info(f"  Description: {description}")
    logger.info(f"  Hostname: {socket.gethostname()}")
    logger.info(f"  Port: {port}")
    logger.info(f"  API Key: {'Provided' if auth_enabled else 'Not Provided'}")
    logger.info(f"  CORS Allowed Origins: {cors_allow_origins}")
    if ssl_certfile:
        logger.info(f"  SSL Certificate File: {ssl_certfile}")
    if ssl_keyfile:
        logger.info(f"  SSL Key File: {ssl_keyfile}")
    logger.info(f"  Path Prefix: {path_prefix}")
    logger.info(f"  Root Path: {root_path}")

    # Create shutdown handler
    shutdown_handler = GracefulShutdown()

    main_app = FastAPI(
        title=name,
        description=description,
        version=version,
        root_path=root_path,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        lifespan=lifespan,
    )

    # Pass shutdown handler to app state
    main_app.state.shutdown_handler = shutdown_handler
    main_app.state.path_prefix = path_prefix
    main_app.state.config_server_name = "default"

    setup_metrics(main_app)

    main_app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_allow_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Add middleware to protect also documentation and spec
    if auth_enabled and strict_auth:
        main_app.add_middleware(APIKeyMiddleware, api_key=api_key)

    if os.getenv("MCPO_SPLIT_HEALTH_ENABLED", "false").lower() == "true":
        main_app.include_router(create_health_router(main_app.state))

    headers = kwargs.get("headers")
    if headers and isinstance(headers, str):
        try:
            headers = json.loads(headers)
        except json.JSONDecodeError:
            logger.warning("Invalid JSON format for headers. Headers will be ignored.")
            headers = None

    if server_type == "sse":
        logger.info(
            f"Configuring for a single SSE MCP Server with URL {server_command[0]}"
        )
        main_app.state.server_type = "sse"
        main_app.state.args = server_command[0]  # Expects URL as the first element
        main_app.state.api_dependency = api_dependency
        main_app.state.headers = headers
    elif server_type == "streamable-http":
        logger.info(
            f"Configuring for a single StreamableHTTP MCP Server with URL {server_command[0]}"
        )
        main_app.state.server_type = "streamable-http"
        main_app.state.args = server_command[0]  # Expects URL as the first element
        main_app.state.api_dependency = api_dependency
        main_app.state.headers = headers
    elif server_command:  # This handles stdio
        logger.info(
            f"Configuring for a single Stdio MCP Server with command: {' '.join(server_command)}"
        )
        main_app.state.server_type = "stdio"  # Explicitly set type
        main_app.state.command = server_command[0]
        main_app.state.args = server_command[1:]
        main_app.state.env = os.environ.copy()
        main_app.state.api_dependency = api_dependency
    elif config_path:
        logger.info(f"Loading MCP server configurations from: {config_path}")
        config_data = load_config(config_path)
        mount_config_servers(
            main_app,
            config_data,
            cors_allow_origins,
            api_key,
            strict_auth,
            api_dependency,
            connection_timeout,
            lifespan,
            path_prefix,
        )

        # Store config info and app state for hot reload
        main_app.state.config_path = config_path
        main_app.state.config_data = config_data
        main_app.state.cors_allow_origins = cors_allow_origins
        main_app.state.api_key = api_key
        main_app.state.strict_auth = strict_auth
        main_app.state.api_dependency = api_dependency
        main_app.state.connection_timeout = connection_timeout
        main_app.state.lifespan = lifespan
        main_app.state.path_prefix = path_prefix
    else:
        logger.error("MCPO server_command or config_path must be provided.")
        raise ValueError("You must provide either server_command or config.")

    # Setup hot reload if enabled and config_path is provided
    config_watcher = None
    if hot_reload and config_path:
        logger.info(f"Enabling hot reload for config file: {config_path}")

        async def reload_callback(new_config):
            await reload_config_handler(main_app, new_config)

        config_watcher = ConfigWatcher(config_path, reload_callback)
        config_watcher.start()

    logger.info("Uvicorn server starting...")
    uvicorn_log_level = log_level.lower()

    config = uvicorn.Config(
        app=main_app,
        host=host,
        port=port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        log_level=uvicorn_log_level,
    )
    server = uvicorn.Server(config)

    # Setup signal handlers
    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(
                sig, lambda s=sig: shutdown_handler.handle_signal(s)
            )
    except NotImplementedError:
        logger.warning(
            "loop.add_signal_handler is not available on this platform. Using signal.signal()."
        )
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda s, f: shutdown_handler.handle_signal(s))

    # Modified server startup
    try:
        # Create server task
        server_task = asyncio.create_task(server.serve())
        shutdown_handler.track_task(server_task)

        # Wait for either the server to fail or a shutdown signal
        shutdown_wait_task = asyncio.create_task(shutdown_handler.shutdown_event.wait())
        done, pending = await asyncio.wait(
            [server_task, shutdown_wait_task],
            return_when=asyncio.FIRST_COMPLETED,
        )

        if server_task in done:
            # Check if the server task raised an exception
            try:
                server_task.result()  # This will raise the exception if there was one
                logger.warning("Server task exited unexpectedly. Initiating shutdown.")
            except SystemExit as e:
                logger.error(f"Server failed to start: {e}")
                raise  # Re-raise SystemExit to maintain proper exit behavior
            except Exception as e:
                logger.error(f"Server task failed with exception: {e}")
                raise
            shutdown_handler.shutdown_event.set()

        # Cancel the other task
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        # Graceful shutdown if server didn't fail with SystemExit
        logger.info("Initiating server shutdown...")
        server.should_exit = True

        # Cancel all tracked tasks
        for task in list(shutdown_handler.tasks):
            if not task.done():
                task.cancel()

        # Wait for all tasks to complete
        if shutdown_handler.tasks:
            await asyncio.gather(*shutdown_handler.tasks, return_exceptions=True)

    except SystemExit:
        # Re-raise SystemExit to allow proper program termination
        logger.info("Server startup failed, exiting...")
        raise
    except Exception as e:
        logger.error(f"Error during server execution: {e}")
        raise
    finally:
        # Stop config watcher if it was started
        if config_watcher:
            config_watcher.stop()
        logger.info("Server shutdown complete")
