"""Declarative configuration and atomic JSON stores for App Connectors & Custom REST APIs."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator

from jarvis.config.logging_setup import get_logger
from jarvis.security.tiers import RiskTier

logger = get_logger("jarvis.connectors.config")

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_PARAM_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,39}$")
_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def slugify_connector_id(raw: str) -> str:
    """Normalize a connector or action name into a safe lowercase identifier."""
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned:
        raise ValueError(f"Identifier '{raw}' must contain at least one letter or digit.")
    if not cleaned[0].isalnum():
        cleaned = f"c_{cleaned}"
    return cleaned[:40]


def extract_secret_placeholders(value: Any) -> list[str]:
    """Recursively collect unique `${VAR}` placeholder names from config values."""
    found: set[str] = set()

    def _walk(item: Any) -> None:
        if isinstance(item, str):
            found.update(_PLACEHOLDER_RE.findall(item))
        elif isinstance(item, dict):
            for k, v in item.items():
                _walk(k)
                _walk(v)
        elif isinstance(item, (list, tuple)):
            for elem in item:
                _walk(elem)

    _walk(value)
    return sorted(found)


class RestParamSpec(BaseModel):
    """Typed parameter definition for a Custom REST / Webhook action."""

    name: str
    location: Literal["query", "path", "body", "header"] = "body"
    param_type: Literal["string", "integer", "number", "boolean"] = "string"
    required: bool = True
    default: str | int | float | bool | None = None
    description: str = ""

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not _PARAM_NAME_RE.match(clean):
            raise ValueError(
                f"Parameter name '{v}' must be a valid identifier (letters, digits, underscore)."
            )
        return clean


class RestActionSpec(BaseModel):
    """Single HTTP endpoint/webhook action exposed as a dynamic JARVIS BaseTool."""

    id: str
    name: str = ""
    description: str = ""
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    path: str = "/"
    headers: dict[str, str] = Field(default_factory=dict)
    query_params: dict[str, str] = Field(default_factory=dict)
    body_template: dict[str, Any] | str | None = None
    params: list[RestParamSpec] = Field(default_factory=list)
    risk_tier: RiskTier | None = None
    timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        return slugify_connector_id(v)

    @field_validator("method", mode="before")
    @classmethod
    def _normalize_method(cls, v: Any) -> str:
        return str(v).strip().upper()

    @model_validator(mode="after")
    def _finalize(self) -> RestActionSpec:
        if not self.name.strip():
            self.name = self.id
        seen_params: set[str] = set()
        for param in self.params:
            if param.name in seen_params:
                raise ValueError(f"Duplicate parameter '{param.name}' in action '{self.id}'.")
            seen_params.add(param.name)
        return self

    @property
    def effective_risk_tier(self) -> RiskTier:
        if self.risk_tier is not None:
            return self.risk_tier
        return RiskTier.SAFE if self.method == "GET" else RiskTier.CONFIRM


class CustomConnectorConfig(BaseModel):
    """Declarative REST API / Webhook connector definition stored in data/connectors.json."""

    id: str
    name: str
    description: str = ""
    base_url: str
    enabled: bool = True
    allow_local: bool = False
    risk_tier: RiskTier | None = None
    default_headers: dict[str, str] = Field(default_factory=dict)
    secret_keys: list[str] = Field(default_factory=list)
    actions: list[RestActionSpec] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        clean = v.strip().lower()
        if not _ID_RE.match(clean):
            raise ValueError(f"Connector id '{v}' must match ^[a-z0-9][a-z0-9_-]{{0,39}}$.")
        return clean

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Connector name must not be empty.")
        return clean

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, v: str) -> str:
        clean = v.strip().rstrip("/")
        parsed = urlparse(clean)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Connector base_url '{v}' must be a valid http:// or https:// URL.")
        return clean

    @model_validator(mode="after")
    def _validate_actions_and_secrets(self) -> CustomConnectorConfig:
        action_ids: set[str] = set()
        discovered_secrets: set[str] = {
            k.strip() for k in self.secret_keys if isinstance(k, str) and k.strip()
        }
        discovered_secrets.update(extract_secret_placeholders(self.base_url))
        discovered_secrets.update(extract_secret_placeholders(self.default_headers))

        for action in self.actions:
            if action.id in action_ids:
                raise ValueError(f"Duplicate action id '{action.id}' in connector '{self.id}'.")
            action_ids.add(action.id)
            discovered_secrets.update(extract_secret_placeholders(action.path))
            discovered_secrets.update(extract_secret_placeholders(action.headers))
            discovered_secrets.update(extract_secret_placeholders(action.query_params))
            discovered_secrets.update(extract_secret_placeholders(action.body_template))

        self.secret_keys = sorted(discovered_secrets)
        return self


class ConnectorConfigStore:
    """Atomic JSON store for user-defined REST connectors (`data/connectors.json`)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> dict[str, CustomConnectorConfig]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("connectors_config_load_failed", path=str(self._path), error=str(exc))
            return {}

        items = raw.get("connectors") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return {}

        configs: dict[str, CustomConnectorConfig] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                cfg = CustomConnectorConfig.model_validate(item)
                configs[cfg.id] = cfg
            except Exception as exc:
                logger.warning("connector_entry_invalid", item=item.get("id"), error=str(exc))
        return configs

    def save(self, configs: dict[str, CustomConnectorConfig]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "connectors": [configs[cid].model_dump(mode="json") for cid in sorted(configs)],
        }
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self._path)


class ConnectorStateFile(BaseModel):
    """Persisted enablement & non-secret options for curated Gallery presets."""

    version: int = 1
    enabled_gallery_ids: list[str] = Field(default_factory=list)
    gallery_settings: dict[str, dict[str, str]] = Field(default_factory=dict)


class ConnectorStateStore:
    """Atomic JSON store for Gallery enablement (`data/connectors_state.json`)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> ConnectorStateFile:
        if not self._path.exists():
            return ConnectorStateFile()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return ConnectorStateFile.model_validate(raw)
        except Exception as exc:
            logger.warning("connectors_state_load_failed", path=str(self._path), error=str(exc))
            return ConnectorStateFile()

    def save(self, state: ConnectorStateFile) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        normalized = state.model_copy(
            update={"enabled_gallery_ids": sorted(set(state.enabled_gallery_ids))}
        )
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(
            json.dumps(normalized.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(self._path)


__all__ = [
    "ConnectorConfigStore",
    "ConnectorStateFile",
    "ConnectorStateStore",
    "CustomConnectorConfig",
    "RestActionSpec",
    "RestParamSpec",
    "extract_secret_placeholders",
    "slugify_connector_id",
]
