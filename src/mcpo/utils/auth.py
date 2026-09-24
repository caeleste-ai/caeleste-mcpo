from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
import base64
import logging

from mcpo.auth.factory import create_auth_provider
from mcpo.auth.providers.base import AuthResult, ClientInfo
from mcpo.observability.metrics import record_auth_failure

from passlib.context import CryptContext
from datetime import UTC, datetime, timedelta

import jwt
from typing import Optional, Union, List, Dict


ALGORITHM = "HS256"

bearer_security = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)


def _provider_type() -> str:
    import os

    return os.getenv("MCPO_AUTH_PROVIDER", "legacy").lower()


def get_verify_api_key(api_key: str):
    provider = create_auth_provider(api_key)

    async def verify_api_key(
        authorization: HTTPAuthorizationCredentials = Depends(bearer_security),
    ):
        if not authorization or not authorization.credentials:
            record_auth_failure(_provider_type(), "missing_token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or invalid Authorization header",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token = authorization.credentials
        try:
            result = await provider.authenticate(token, ClientInfo())
        except Exception:
            record_auth_failure(_provider_type(), "callback_error")
            raise
        if not result.authenticated:
            record_auth_failure(_provider_type(), "invalid_token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED if _provider_type() == "file" else status.HTTP_403_FORBIDDEN,
                detail="Invalid API key",
            )
        return result

    return verify_api_key


def require_tool_scope(api_dependency, read_only: bool):
    async def verify_tool_scope(result: AuthResult = Depends(api_dependency)):
        scopes = result.scopes
        if scopes is None:
            return
        allowed = {"mcpo.admin", "mcpo.write"}
        if read_only:
            allowed.add("mcpo.read")
        if scopes.isdisjoint(allowed):
            raise HTTPException(status_code=403, detail="Insufficient API key scope")

    return verify_tool_scope


class APIKeyMiddleware(BaseHTTPMiddleware):
    """
    Middleware that enforces Basic or Bearer token authentication for all requests.
    """

    def __init__(self, app, api_key: str):
        super().__init__(app)
        self.api_key = api_key
        self._provider = create_auth_provider(api_key)

    async def dispatch(self, request: Request, call_next):
        # Skip authentication for OPTIONS requests
        if request.method == "OPTIONS":
            return await call_next(request)

        # Get authorization header
        authorization = request.headers.get("Authorization")

        # Verify API key
        try:
            # Use the same function that the dependency uses
            if not authorization:
                record_auth_failure(_provider_type(), "missing_token")
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Missing or invalid Authorization header"},
                    headers={"WWW-Authenticate": "Bearer, Basic"},
                )

            # Handle Bearer token auth
            if authorization.startswith("Bearer "):
                token = authorization[7:]  # Remove "Bearer " prefix
                try:
                    result = await self._provider.authenticate(
                        token, self._client_info(request)
                    )
                except Exception:
                    record_auth_failure(_provider_type(), "callback_error")
                    raise
                if not result.authenticated:
                    record_auth_failure(_provider_type(), "invalid_token")
                    return JSONResponse(
                        status_code=401 if _provider_type() == "file" else 403,
                        content={"detail": "Invalid API key"},
                    )
            # Handle Basic auth
            elif authorization.startswith("Basic "):
                # Decode the base64 credentials
                credentials = authorization[6:]  # Remove "Basic " prefix
                try:
                    decoded = base64.b64decode(credentials).decode("utf-8")
                    # Basic auth format is username:password
                    username, password = decoded.split(":", 1)
                    # Any username is allowed, but password must match api_key
                    try:
                        result = await self._provider.authenticate(
                            password, self._client_info(request)
                        )
                    except Exception:
                        record_auth_failure(_provider_type(), "callback_error")
                        raise
                    if not result.authenticated:
                        record_auth_failure(_provider_type(), "invalid_token")
                        return JSONResponse(
                            status_code=401 if _provider_type() == "file" else 403,
                            content={"detail": "Invalid credentials"},
                        )
                except (ValueError, UnicodeDecodeError, base64.binascii.Error):
                    record_auth_failure(_provider_type(), "missing_token")
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "Invalid Basic Authentication format"},
                        headers={"WWW-Authenticate": "Bearer, Basic"},
                    )
            else:
                record_auth_failure(_provider_type(), "missing_token")
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unsupported authorization method"},
                    headers={"WWW-Authenticate": "Bearer, Basic"},
                )

            return await call_next(request)
        except Exception:
            logger.exception("API key authentication failed")
            raise

    @staticmethod
    def _client_info(request: Request) -> ClientInfo:
        return ClientInfo(
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            method=request.method,
            path=request.url.path,
        )


# def create_token(data: dict, expires_delta: Union[timedelta, None] = None) -> str:
#     payload = data.copy()

#     if expires_delta:
#         expire = datetime.now(UTC) + expires_delta
#         payload.update({"exp": expire})

#     encoded_jwt = jwt.encode(payload, SESSION_SECRET, algorithm=ALGORITHM)
#     return encoded_jwt


# def decode_token(token: str) -> Optional[dict]:
#     try:
#         decoded = jwt.decode(token, SESSION_SECRET, algorithms=[ALGORITHM])
#         return decoded
#     except Exception:
#         return None
