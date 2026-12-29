"""Adapts external MCP tools, JSON schemas, and CallToolResults into JARVIS BaseTool."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, create_model

from jarvis.security.audit_logger import sanitize_arguments
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult, sanitize_untrusted_text

_SAFE_IDENT_RE = re.compile(r"[^a-z0-9_]+")
MCPInvokeFn = Callable[[str, str, dict[str, Any]], Awaitable[Any]]

_JSON_TYPE_MAP: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list[Any],
    "object": dict[str, Any],
}


@dataclass(frozen=True)
class MCPToolDescriptor:
    """Normalized metadata for a single tool exposed by a remote MCP server."""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


def _sanitize_ident(raw: str) -> str:
    lowered = raw.strip().lower().replace("-", "_")
    cleaned = _SAFE_IDENT_RE.sub("_", lowered)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        return "tool"
    if not cleaned[0].isalpha():
        return f"t_{cleaned}"
    return cleaned


def make_mcp_tool_name(
    prefix: str,
    remote_name: str,
    existing_names: set[str] | None = None,
) -> str:
    """Build deterministic snake_case tool name <= 64 chars without colliding."""
    safe_prefix = _sanitize_ident(prefix)
    safe_tool = _sanitize_ident(remote_name)
    base = f"{safe_prefix}_{safe_tool}" if safe_prefix else safe_tool
    if not base[0].isalpha():
        base = f"mcp_{base}"

    used = existing_names or set()
    if len(base) <= 64 and base not in used:
        return base

    digest = hashlib.sha256(f"{prefix}:{remote_name}".encode()).hexdigest()[:6]
    head = base[: 64 - 7].rstrip("_") or "mcp_tool"
    candidate = f"{head}_{digest}"
    counter = 1
    while candidate in used:
        suffix = f"_{digest}_{counter}"
        candidate = f"{base[: 64 - len(suffix)].rstrip('_')}{suffix}"
        counter += 1
    return candidate


_UNSUPPORTED_GEMINI_SCHEMA_KEYS = frozenset(
    {"$schema", "$id", "$defs", "definitions", "additionalProperties", "$comment"}
)


def _resolve_local_ref(ref: str, defs: Mapping[str, Any]) -> dict[str, Any] | None:
    for prefix in ("#/$defs/", "#/definitions/"):
        if ref.startswith(prefix):
            target = defs.get(ref[len(prefix) :])
            if isinstance(target, Mapping):
                return dict(target)
    return None


def _sanitize_schema_node(
    node: Any,
    defs: Mapping[str, Any],
    seen_refs: frozenset[str],
) -> Any:
    if isinstance(node, list):
        return [_sanitize_schema_node(item, defs, seen_refs) for item in node]
    if not isinstance(node, Mapping):
        return node

    raw_ref = node.get("$ref")
    if isinstance(raw_ref, str) and raw_ref not in seen_refs:
        target = _resolve_local_ref(raw_ref, defs)
        if target is not None:
            merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
            return _sanitize_schema_node(merged, defs, seen_refs | {raw_ref})

    cleaned: dict[str, Any] = {}
    for key, val in node.items():
        if key in _UNSUPPORTED_GEMINI_SCHEMA_KEYS:
            continue
        cleaned[str(key)] = _sanitize_schema_node(val, defs, seen_refs)

    # Collapse JSON Schema null-unions (`anyOf` / `type: [T, "null"]`) for Gemini declarations
    raw_type = cleaned.get("type")
    if isinstance(raw_type, list):
        non_null = [t for t in raw_type if t != "null"]
        cleaned["type"] = non_null[0] if non_null else "string"

    any_of = cleaned.get("anyOf")
    if isinstance(any_of, list):
        non_null_variants = [
            v for v in any_of if not (isinstance(v, Mapping) and v.get("type") == "null")
        ]
        if len(non_null_variants) == 1 and isinstance(non_null_variants[0], Mapping):
            variant = dict(non_null_variants[0])
            cleaned.pop("anyOf", None)
            cleaned = {**variant, **cleaned}

    if cleaned.get("type") == "object" and "properties" not in cleaned:
        cleaned["properties"] = {}
    if cleaned.get("type") == "array" and "items" not in cleaned:
        cleaned["items"] = {"type": "string"}
    return cleaned


def _sanitize_gemini_schema(raw_schema: Mapping[str, Any] | None) -> dict[str, Any]:
    if not raw_schema:
        return {"type": "object", "properties": {}}
    defs: dict[str, Any] = {}
    for def_key in ("$defs", "definitions"):
        raw_defs = raw_schema.get(def_key)
        if isinstance(raw_defs, Mapping):
            defs.update({str(k): v for k, v in raw_defs.items()})
    sanitized = _sanitize_schema_node(raw_schema, defs, frozenset())
    if not isinstance(sanitized, dict):
        return {"type": "object", "properties": {}}
    sanitized.setdefault("type", "object")
    if sanitized.get("type") == "object" and "properties" not in sanitized:
        sanitized["properties"] = {}
    return sanitized


def _build_args_model_from_schema(
    tool_name: str,
    input_schema: Mapping[str, Any] | None,
) -> type[BaseModel]:
    schema = input_schema or {}
    props = schema.get("properties")
    required_set = set(schema.get("required") or [])
    fields: dict[str, Any] = {}

    if isinstance(props, Mapping):
        for prop_name, prop_def in props.items():
            key = str(prop_name)
            prop_map = prop_def if isinstance(prop_def, Mapping) else {}
            raw_type = prop_map.get("type")
            if isinstance(raw_type, list):
                non_null = [t for t in raw_type if t != "null"]
                raw_type = non_null[0] if len(non_null) == 1 else None
            py_type: Any = _JSON_TYPE_MAP.get(str(raw_type), Any) if raw_type else Any
            desc = str(prop_map.get("description") or "").strip()
            has_default = "default" in prop_map
            if key in required_set and not has_default:
                field_info = Field(..., description=desc) if desc else ...
            else:
                default_val = prop_map.get("default", None)
                if key not in required_set and py_type is not Any:
                    py_type = py_type | None
                field_info = Field(default=default_val, description=desc) if desc else default_val
            fields[key] = (py_type, field_info)

    model_name = f"{''.join(part.capitalize() for part in tool_name.split('_'))}MCPArgs"
    return create_model(
        model_name,
        __config__=ConfigDict(extra="allow"),
        **fields,
    )


def _extract_content_block(block: Any) -> Any:
    if isinstance(block, dict):
        if "text" in block:
            return str(block["text"])
        return block
    if hasattr(block, "text"):
        return str(block.text)
    if hasattr(block, "data") and hasattr(block, "mime_type"):
        raw_data = getattr(block, "data", "")
        return {
            "type": getattr(block, "type", "binary"),
            "mime_type": str(block.mime_type),
            "bytes_encoded": len(raw_data) if raw_data else 0,
        }
    if hasattr(block, "resource"):
        res = block.resource
        if hasattr(res, "text"):
            return str(res.text)
        return {"uri": str(getattr(res, "uri", ""))}
    if hasattr(block, "uri"):
        return {"uri": str(block.uri), "name": str(getattr(block, "name", ""))}
    return str(block)


def normalize_mcp_call_result(raw: Any) -> ToolResult:
    """Convert an MCP CallToolResult (or dict/str) into a JARVIS ToolResult."""
    if isinstance(raw, ToolResult):
        return raw

    is_error = bool(
        raw.get("is_error", raw.get("isError", False))
        if isinstance(raw, Mapping)
        else getattr(raw, "is_error", getattr(raw, "isError", False))
    )
    structured = (
        raw.get("structured_content", raw.get("structuredContent"))
        if isinstance(raw, Mapping)
        else getattr(raw, "structured_content", getattr(raw, "structuredContent", None))
    )
    raw_content = raw.get("content") if isinstance(raw, Mapping) else getattr(raw, "content", None)

    data: dict[str, Any] = {}
    text_parts: list[str] = []
    extra_blocks: list[Any] = []

    if isinstance(raw_content, (list, tuple)):
        for item in raw_content:
            extracted = _extract_content_block(item)
            if isinstance(extracted, str):
                text_parts.append(extracted)
            else:
                extra_blocks.append(extracted)
    elif raw is not None and not isinstance(raw, Mapping) and not hasattr(raw, "content"):
        text_parts.append(str(raw))

    if isinstance(structured, Mapping):
        for key, val in structured.items():
            data[str(key)] = val
    elif structured is not None:
        data["structured"] = structured
    if len(text_parts) == 1:
        single = text_parts[0].strip()
        parsed_json: Any = None
        if single.startswith("{") or single.startswith("["):
            try:
                parsed_json = json.loads(single)
            except Exception:
                parsed_json = None
        if isinstance(parsed_json, dict) and structured is None and not extra_blocks:
            data.update(parsed_json)
        elif parsed_json is not None and structured is None:
            data["result"] = parsed_json
        elif structured is None or parsed_json != structured:
            data["text"] = text_parts[0]
    elif text_parts:
        data["text"] = "\n".join(text_parts)

    if extra_blocks:
        data["blocks"] = extra_blocks

    if is_error:
        err_msg = (
            data.get("error")
            or data.get("text")
            or (json.dumps(data, ensure_ascii=False) if data else "MCP tool returned an error.")
        )
        return ToolResult(success=False, data=data, error=str(err_msg))
    return ToolResult(success=True, data=data)


class MCPToolAdapter(BaseTool):
    """JARVIS BaseTool wrapping a single tool from a connected external MCP server."""

    def __init__(
        self,
        *,
        server_id: str,
        tool_name: str,
        descriptor: MCPToolDescriptor,
        invoker: MCPInvokeFn,
        risk_tier: RiskTier = RiskTier.CONFIRM,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._server_id = server_id
        self._remote_name = descriptor.name
        self._descriptor = descriptor
        self._invoker = invoker

        self.name = tool_name
        self.description = (
            descriptor.description.strip()
            or f"External MCP tool '{descriptor.name}' from '{server_id}'."
        )
        self.risk_tier = risk_tier
        self.timeout_seconds = float(timeout_seconds)
        self.untrusted_external_output = True
        self._gemini_schema = _sanitize_gemini_schema(descriptor.input_schema)
        self.args_schema = _build_args_model_from_schema(tool_name, descriptor.input_schema)

    @property
    def server_id(self) -> str:
        """Owning MCP server identifier."""
        return self._server_id

    @property
    def remote_name(self) -> str:
        """Original tool name exposed by the MCP server."""
        return self._remote_name

    def to_gemini_declaration(self) -> types.FunctionDeclaration:
        """Expose sanitized raw MCP JSON Schema directly to Gemini Live."""
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            behavior=types.Behavior.NON_BLOCKING,
            parameters_json_schema=self._gemini_schema,
        )

    def summarize_call(self, args: BaseModel) -> str:
        """Summarize MCP invocation with secret keys redacted."""
        dumped = sanitize_arguments(args.model_dump(exclude_none=True))
        if not dumped:
            return f"[mcp:{self._server_id}] Run {self._remote_name}()"
        formatted = ", ".join(f"{k}={v!r}" for k, v in dumped.items())
        return f"[mcp:{self._server_id}] Run {self._remote_name}({formatted})"

    async def execute(self, args: BaseModel) -> ToolResult:
        """Forward validated arguments to the connected MCP session and normalize result."""
        payload = args.model_dump(exclude_none=True)
        raw = await self._invoker(self._server_id, self._remote_name, payload)
        res = normalize_mcp_call_result(raw)
        if not isinstance(res.data, dict):
            return res
        sanitized_data = {
            k: sanitize_untrusted_text(v) if isinstance(v, str) else v for k, v in res.data.items()
        }
        return ToolResult(success=res.success, data=sanitized_data, error=res.error)
