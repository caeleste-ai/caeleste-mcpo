import os

from mcpo.auth.providers.base import AuthProvider


def create_auth_provider(api_key: str) -> AuthProvider:
    provider_name = os.getenv("MCPO_AUTH_PROVIDER", "legacy").lower()
    ttl = int(os.getenv("MCPO_AUTH_TTL_SECONDS", "60"))

    if provider_name == "env" or provider_name == "legacy":
        from mcpo.auth.providers.env import EnvAuthProvider

        return EnvAuthProvider(api_key=api_key, ttl_seconds=ttl)
    if provider_name == "file":
        path = os.environ["MCPO_AUTH_FILE"]
        fmt = os.getenv("MCPO_AUTH_FILE_FORMAT", "json")
        from mcpo.auth.providers.file import FileAuthProvider

        return FileAuthProvider(path=path, fmt=fmt, ttl_seconds=ttl)
    if provider_name == "http_callback":
        url = os.environ["MCPO_AUTH_CALLBACK_URL"]
        timeout_ms = int(os.getenv("MCPO_AUTH_CALLBACK_TIMEOUT_MS", "500"))
        retries = int(os.getenv("MCPO_AUTH_CALLBACK_RETRIES", "1"))
        from mcpo.auth.providers.http_callback import HttpCallbackAuthProvider

        return HttpCallbackAuthProvider(
            url, timeout_ms=timeout_ms, retries=retries, ttl_seconds=ttl
        )
    raise ValueError(f"Unknown MCPO_AUTH_PROVIDER: {provider_name!r}")
