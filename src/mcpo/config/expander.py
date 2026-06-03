import os
import re
from collections.abc import Mapping
from typing import Any


_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.*?))?\}")


def expand_config_env(
    config: Mapping[str, Any],
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Recursively expand ${VAR} and ${VAR:-default} in all string values.

    - Uses `environ` if provided, otherwise os.environ.
    - ${VAR} with no default raises KeyError if VAR is not set.
    - ${VAR:-default} uses 'default' if VAR is not set or empty.
    - Never logs expanded values — only variable names in error messages.
    - Keys are NOT expanded, only values.
    - Returns a deep copy; does not mutate input.
    """
    env = os.environ if environ is None else environ

    def expand_value(value: Any) -> Any:
        if isinstance(value, str):
            return _expand_string(value, env)
        if isinstance(value, Mapping):
            return {key: expand_value(nested_value) for key, nested_value in value.items()}
        if isinstance(value, list):
            return [expand_value(item) for item in value]
        return value

    return {key: expand_value(value) for key, value in config.items()}


def _expand_string(value: str, environ: Mapping[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        varname = match.group(1)
        default = match.group(2)
        env_value = environ.get(varname)

        if default is not None and (env_value is None or env_value == ""):
            return default
        if env_value is None:
            raise KeyError(f"Config env var not set: {varname}")
        return env_value

    return _PATTERN.sub(replace, value)
