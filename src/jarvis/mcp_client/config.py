"""MCP server config schema, atomic JSON persistence, and secret-safe env/header expansion."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse, urlunparse

from dotenv import dotenv_values
from pydantic import BaseModel, Field, field_validator, model_validator

from jarvis.config.logging_setup import get_logger, redact_text
from jarvis.security.tiers import RiskTier
from jarvis.tools.builtin.shell_runner import build_sanitized_env

logger = get_logger("jarvis.mcp_client.config")

SERVER_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
TOOL_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_ENV_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class MCPServerConfig(BaseModel):
    """Configuration for a single external stdio or streamable-http MCP server."""

    id: str
    name: str = ""
    transport: Literal["stdio", "streamable-http"] = "stdio"
    enabled: bool = False
    risk_tier: RiskTier | None = None
    tool_prefix: str | None = None
    timeout_seconds: float = Field(default=30.0, ge=2.0, le=120.0)

    # stdio settings
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None

    # streamable-http settings
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        clean = value.strip()
        if not SERVER_ID_RE.match(clean):
            raise ValueError(f"Invalid MCP server id '{value}': expected {SERVER_ID_RE.pattern}.")
        return clean

    @field_validator("tool_prefix")
    @classmethod
    def _validate_prefix(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip().lower()
        if not clean:
            return None
        if not TOOL_PREFIX_RE.match(clean):
            raise ValueError(f"Invalid tool_prefix '{value}': expected {TOOL_PREFIX_RE.pattern}.")
        return clean

    @model_validator(mode="after")
    def _validate_transport_fields(self) -> MCPServerConfig:
        if not self.name.strip():
            self.name = self.id
        else:
            self.name = self.name.strip()

        if self.transport == "stdio":
            cmd = (self.command or "").strip()
            if not cmd:
                raise ValueError("MCP stdio server requires a non-empty 'command'.")
            self.command = cmd
            self.args = [str(item) for item in self.args]
            if self.cwd is not None:
                self.cwd = self.cwd.strip() or None
        else:
            raw_url = (self.url or "").strip()
            parsed = urlparse(raw_url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                raise ValueError(
                    f"MCP streamable-http server requires a valid http/https URL, got '{raw_url}'."
                )
            self.url = raw_url
        return self

    @property
    def effective_prefix(self) -> str:
        """Return configured tool_prefix or normalized mcp_<server_id>."""
        if self.tool_prefix:
            return self.tool_prefix
        return f"mcp_{self.id.replace('-', '_')}"


class MCPServersFile(BaseModel):
    """Root JSON structure persisted in data/mcp_servers.json."""

    version: int = 1
    servers: dict[str, MCPServerConfig] = Field(default_factory=dict)


class MCPConfigStore:
    """Atomic reader/writer for gitignored data/mcp_servers.json."""

    def __init__(self, config_path: Path) -> None:
        self._path = config_path

    @property
    def path(self) -> Path:
        """Path to persisted MCP servers JSON."""
        return self._path

    def load(self) -> dict[str, MCPServerConfig]:
        """Read MCP server configurations safely, tolerating missing or corrupt JSON."""
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("mcp_config_load_failed", path=str(self._path), error=str(exc))
            return {}

        if not isinstance(raw, dict):
            logger.warning("mcp_config_invalid_root", path=str(self._path))
            return {}

        raw_servers = raw.get("servers")
        if not isinstance(raw_servers, dict):
            return {}

        loaded: dict[str, MCPServerConfig] = {}
        for key, item in raw_servers.items():
            if not isinstance(item, dict):
                continue
            merged = dict(item)
            merged.setdefault("id", str(key))
            try:
                cfg = MCPServerConfig.model_validate(merged)
                loaded[cfg.id] = cfg
            except Exception as exc:
                logger.warning(
                    "mcp_server_config_invalid",
                    server_id=str(key),
                    error=str(exc),
                )
        return loaded

    def save(self, servers: Mapping[str, MCPServerConfig]) -> None:
        """Atomically persist server configs while keeping ${ENV_VAR} placeholders intact."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "servers": {
                sid: servers[sid].model_dump(mode="json", exclude={"id"}, exclude_none=True)
                for sid in sorted(servers)
            },
        }
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self._path)


def load_env_lookup(
    env_file: Path | None = None,
    *,
    dpapi_path: Path | None = None,
) -> dict[str, str]:
    """Build secret lookup table: .env > DPAPI store > OS env variables."""
    lookup: dict[str, str] = dict(os.environ)
    if dpapi_path is not None and dpapi_path.exists():
        from jarvis.security.dpapi_secrets import DPAPISecretStore

        dpapi_store = DPAPISecretStore(dpapi_path)
        for key in dpapi_store.list_keys():
            secret_val = dpapi_store.get_secret(key)
            if secret_val:
                lookup[key] = secret_val
    if env_file is not None and env_file.exists():
        for key, val in dotenv_values(env_file).items():
            if val is not None:
                lookup[str(key)] = str(val)
    return lookup


def expand_env_placeholders(raw: str, env_lookup: Mapping[str, str]) -> str:
    """Resolve ${VAR_NAME} placeholders without persisting secrets back to disk."""

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        val = env_lookup.get(var_name)
        if val is None or not val.strip():
            raise ValueError(f"Missing secret/env variable '{var_name}' referenced in config.")
        return val

    return _ENV_PLACEHOLDER_RE.sub(_replace, raw)


def build_safe_stdio_env(
    extra_env: Mapping[str, str],
    *,
    env_file: Path | None = None,
    dpapi_path: Path | None = None,
) -> dict[str, str]:
    """Build sanitized stdio subprocess env (strips JARVIS secrets; expands ${VAR})."""
    child_env = build_sanitized_env()
    if not extra_env:
        return child_env
    lookup = load_env_lookup(env_file, dpapi_path=dpapi_path)
    for key, raw_val in extra_env.items():
        clean_key = str(key).strip()
        if not clean_key:
            continue
        child_env[clean_key] = expand_env_placeholders(str(raw_val), lookup)
    return child_env


def expand_http_headers(
    headers: Mapping[str, str],
    *,
    env_file: Path | None = None,
    dpapi_path: Path | None = None,
) -> dict[str, str]:
    """Resolve ${VAR} placeholders inside HTTP request headers."""
    if not headers:
        return {}
    lookup = load_env_lookup(env_file, dpapi_path=dpapi_path)
    resolved: dict[str, str] = {}
    for key, raw_val in headers.items():
        clean_key = str(key).strip()
        if not clean_key:
            continue
        resolved[clean_key] = expand_env_placeholders(str(raw_val), lookup)
    return resolved


def redact_endpoint_summary(cfg: MCPServerConfig) -> str:
    """Format a human-readable server endpoint string with credentials redacted."""
    if cfg.transport == "stdio":
        joined = " ".join([cfg.command or "", *cfg.args]).strip()
        return redact_text(f"stdio: {joined}")
    parsed = urlparse(cfg.url or "")
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    clean_url = urlunparse((parsed.scheme, host, parsed.path or "", "", "", ""))
    return redact_text(f"http: {clean_url}")
