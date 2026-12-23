"""Plugin manifest schema, authoring decorator, and security tier adapters."""

from __future__ import annotations

import asyncio
import inspect
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_type_hints

from pydantic import BaseModel, Field, create_model, field_validator

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings

PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")

_TIER_RANK: dict[RiskTier, int] = {
    RiskTier.SAFE: 0,
    RiskTier.CONFIRM: 1,
    RiskTier.RESTRICTED: 2,
}


def max_risk_tier(first: RiskTier, second: RiskTier) -> RiskTier:
    """Return the stricter of two RiskTier values."""
    return first if _TIER_RANK[first] >= _TIER_RANK[second] else second


def resolve_effective_tier(
    declared_tier: RiskTier,
    *,
    tier_override: RiskTier | None,
    default_floor: RiskTier = RiskTier.CONFIRM,
) -> RiskTier:
    """Resolve effective RiskTier honoring default Confirm ceiling unless trusted."""
    if tier_override == RiskTier.SAFE:
        return declared_tier
    floor = tier_override if tier_override is not None else default_floor
    return max_risk_tier(declared_tier, floor)


class PluginToolSummary(BaseModel):
    """Optional tool declaration inside plugin.json for pre-load HUD inspection."""

    name: str
    description: str = ""
    requested_tier: RiskTier | None = None

    @field_validator("name")
    @classmethod
    def _validate_tool_name(cls, value: str) -> str:
        clean = value.strip()
        if not TOOL_NAME_RE.match(clean):
            raise ValueError(
                f"Invalid tool name '{value}': expected snake_case matching {TOOL_NAME_RE.pattern}."
            )
        return clean


class PluginManifest(BaseModel):
    """Validated plugin.json metadata for a drop-in local Python plugin."""

    id: str
    name: str
    version: str = "0.1.0"
    description: str = ""
    author: str = ""
    entrypoint: str = "plugin.py:register_tools"
    requested_tier: RiskTier = RiskTier.CONFIRM
    permissions: list[str] = Field(default_factory=list)
    tools: list[PluginToolSummary] = Field(default_factory=list)
    min_jarvis_version: str = "0.1.0"

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        clean = value.strip()
        if not PLUGIN_ID_RE.match(clean):
            raise ValueError(f"Invalid plugin id '{value}': expected ^[a-z][a-z0-9_-]{{1,47}}$.")
        return clean

    @field_validator("name", "version")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise ValueError("Field must not be empty.")
        return clean

    @field_validator("entrypoint")
    @classmethod
    def _validate_entrypoint(cls, value: str) -> str:
        clean = value.strip()
        if ":" not in clean:
            raise ValueError("Entrypoint must follow '<relative_module.py>:<callable>' format.")
        rel_path_str, func_name = clean.split(":", 1)
        rel_path_str = rel_path_str.strip()
        func_name = func_name.strip()
        if not rel_path_str or not func_name or not func_name.isidentifier():
            raise ValueError(f"Invalid entrypoint callable '{clean}'.")
        rel_path = Path(rel_path_str)
        if rel_path.is_absolute() or ".." in rel_path.parts or rel_path.suffix != ".py":
            raise ValueError(
                f"Entrypoint module '{rel_path_str}' must be a relative .py path inside plugin dir."
            )
        return f"{rel_path.as_posix()}:{func_name}"

    @field_validator("permissions")
    @classmethod
    def _normalize_permissions(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if item and item.strip()]


@dataclass(frozen=True)
class PluginContext:
    """Execution context injected into plugin register_tools(ctx) factories."""

    plugin_id: str
    plugin_dir: Path
    data_dir: Path
    settings: JarvisSettings
    logger: Any

    def ensure_data_dir(self) -> Path:
        """Create and return the plugin's dedicated data directory under data/plugin_data/."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir


def _build_args_model_from_callable(tool_name: str, fn: Callable[..., Any]) -> type[BaseModel]:
    sig = inspect.signature(fn)
    try:
        resolved_hints = get_type_hints(fn, include_extras=True)
    except Exception:
        resolved_hints = {}

    fields: dict[str, Any] = {}
    for param_name, param in sig.parameters.items():
        if param.kind in {
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        }:
            raise TypeError(
                f"@jarvis_tool '{tool_name}' cannot use *args or **kwargs parameter '{param_name}'."
            )
        annotation = resolved_hints.get(param_name, param.annotation)
        if annotation is inspect.Parameter.empty:
            annotation = str
        default = ... if param.default is inspect.Parameter.empty else param.default
        fields[param_name] = (annotation, default)

    model_name = f"{''.join(part.capitalize() for part in tool_name.split('_'))}Args"
    return create_model(model_name, **fields)


def _normalize_tool_output(raw: Any) -> ToolResult:
    if isinstance(raw, ToolResult):
        return raw
    if isinstance(raw, dict):
        success = bool(raw.get("success", True))
        error_val = raw.get("error")
        data = {k: v for k, v in raw.items() if k not in {"success", "error"}}
        return ToolResult(
            success=success,
            data=data,
            error=str(error_val) if error_val is not None else None,
        )
    if raw is None:
        return ToolResult(success=True, data={})
    return ToolResult(success=True, data={"result": raw})


class FunctionTool(BaseTool):
    """BaseTool adapter wrapping a Python function decorated with @jarvis_tool."""

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
        risk_tier: RiskTier = RiskTier.CONFIRM,
        path_arg_names: tuple[str, ...] = (),
        shell_arg_names: tuple[str, ...] = (),
        requires_opt_in_key: str | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        resolved_name = (name or func.__name__).strip()
        if not TOOL_NAME_RE.match(resolved_name):
            raise ValueError(
                f"Invalid tool name '{resolved_name}': "
                f"expected snake_case matching {TOOL_NAME_RE.pattern}."
            )
        doc = (
            description or inspect.getdoc(func) or f"Execute plugin tool '{resolved_name}'."
        ).strip()
        self.name = resolved_name
        self.description = doc.splitlines()[0].strip()
        self.risk_tier = risk_tier
        self.args_schema = _build_args_model_from_callable(resolved_name, func)
        self.path_arg_names = tuple(path_arg_names)
        self.shell_arg_names = tuple(shell_arg_names)
        self.requires_opt_in_key = requires_opt_in_key
        self.timeout_seconds = float(timeout_seconds)
        self._func = func
        self._is_async = inspect.iscoroutinefunction(func)

    async def execute(self, args: Any) -> ToolResult:
        """Invoke wrapped sync or async callable with validated Pydantic kwargs."""
        kwargs = {field: getattr(args, field) for field in self.args_schema.model_fields}
        if self._is_async:
            raw = await self._func(**kwargs)
        else:
            raw = await asyncio.to_thread(self._func, **kwargs)
            if inspect.isawaitable(raw):
                raw = await raw
        return _normalize_tool_output(raw)


def jarvis_tool(
    *,
    name: str | None = None,
    description: str | None = None,
    risk_tier: RiskTier | str = RiskTier.CONFIRM,
    path_arg_names: Sequence[str] = (),
    shell_arg_names: Sequence[str] = (),
    requires_opt_in_key: str | None = None,
    timeout_seconds: float = 20.0,
) -> Callable[[Callable[..., Any]], FunctionTool]:
    """Decorator converting a typed Python function into a JARVIS BaseTool."""
    parsed_tier = risk_tier if isinstance(risk_tier, RiskTier) else RiskTier(risk_tier.lower())

    def _decorator(func: Callable[..., Any]) -> FunctionTool:
        return FunctionTool(
            func,
            name=name,
            description=description,
            risk_tier=parsed_tier,
            path_arg_names=tuple(path_arg_names),
            shell_arg_names=tuple(shell_arg_names),
            requires_opt_in_key=requires_opt_in_key,
            timeout_seconds=timeout_seconds,
        )

    return _decorator


class PluginBoundTool(BaseTool):
    """BaseTool proxy enforcing plugin trust ceiling and attributing calls cleanly."""

    def __init__(
        self,
        wrapped: BaseTool,
        *,
        plugin_id: str,
        tier_override: RiskTier | None,
        default_floor: RiskTier = RiskTier.CONFIRM,
    ) -> None:
        self._wrapped = wrapped
        self._plugin_id = plugin_id
        self._tier_override = tier_override
        self._default_floor = default_floor

        self.name = wrapped.name
        self.description = wrapped.description
        self.args_schema = wrapped.args_schema
        self.path_arg_names = wrapped.path_arg_names
        self.shell_arg_names = wrapped.shell_arg_names
        self.requires_opt_in_key = wrapped.requires_opt_in_key
        self.timeout_seconds = wrapped.timeout_seconds
        self.risk_tier = resolve_effective_tier(
            wrapped.risk_tier,
            tier_override=tier_override,
            default_floor=default_floor,
        )

    @property
    def plugin_id(self) -> str:
        """Owning plugin identifier."""
        return self._plugin_id

    @property
    def declared_tier(self) -> RiskTier:
        """Underlying tool's originally declared RiskTier."""
        return self._wrapped.risk_tier

    def summarize_call(self, args: BaseModel) -> str:
        return f"[{self._plugin_id}] {self._wrapped.summarize_call(args)}"

    def effective_risk_tier(self, args: Any) -> RiskTier:
        dynamic_tier = self._wrapped.effective_risk_tier(args)
        return resolve_effective_tier(
            dynamic_tier,
            tier_override=self._tier_override,
            default_floor=self._default_floor,
        )

    def extra_path_values(self, args: Any) -> Sequence[str]:
        return self._wrapped.extra_path_values(args)

    def validate_safety(self, args: Any) -> str | None:
        return self._wrapped.validate_safety(args)

    async def execute(self, args: Any) -> ToolResult:
        return await self._wrapped.execute(args)
