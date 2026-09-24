import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class ClientInfo:
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    method: Optional[str] = None
    path: Optional[str] = None


@dataclass
class AuthResult:
    authenticated: bool
    principal: Optional[str] = None
    ttl_seconds: Optional[int] = None
    scopes: Optional[frozenset[str]] = None


class AuthProvider(ABC):
    @abstractmethod
    async def authenticate(self, token: str, client_info: ClientInfo) -> AuthResult:
        ...

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()
