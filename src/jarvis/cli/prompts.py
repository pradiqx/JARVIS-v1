"""Plain-text CLI prompting helpers for confirmations, tool schemas, and DPAPI secrets."""

from __future__ import annotations

import getpass
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from jarvis.cli.formatters import single_line_cell


def parse_schema_field_value(raw: Any, prop_schema: dict[str, Any]) -> Any:
    """Convert raw user/CLI string into JSON-schema-matching typed Python value."""
    ptype = str(prop_schema.get("type") or "string").lower()
    if ptype == "boolean":
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return None
        low = str(raw).strip().lower()
        if not low:
            return None
        if low in {"true", "1", "yes", "y", "on"}:
            return True
        if low in {"false", "0", "no", "n", "off"}:
            return False
        raise ValueError(f"Expected boolean (true/false), got '{raw}'.")

    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if ptype == "integer":
        return int(text)
    if ptype == "number":
        return float(text)
    if ptype == "array":
        if text.startswith("["):
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return parsed
            raise ValueError("Expected JSON array.")
        return [part.strip() for part in text.split(",") if part.strip()]
    if ptype == "object":
        parsed_obj = json.loads(text)
        if not isinstance(parsed_obj, dict):
            raise ValueError("Expected JSON object.")
        return parsed_obj
    return text


def parse_key_value_pairs(
    pairs: Sequence[str],
    properties: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse `key=value` tokens into typed arguments using optional JSON Schema properties."""
    props = properties or {}
    parsed: dict[str, Any] = {}
    for token in pairs:
        if "=" not in token:
            raise ValueError(f"Expected key=value argument, got '{token}'.")
        key, raw_val = token.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            raise ValueError(f"Empty argument key in '{token}'.")
        if clean_key in props and isinstance(props[clean_key], dict):
            val = parse_schema_field_value(raw_val, props[clean_key])
            if val is not None:
                parsed[clean_key] = val
        else:
            parsed[clean_key] = _infer_scalar_value(raw_val)
    return parsed


def _infer_scalar_value(raw: str) -> Any:
    txt = raw.strip()
    low = txt.lower()
    if low in {"true", "false"}:
        return low == "true"
    if txt.startswith(("{", "[")):
        try:
            return json.loads(txt)
        except json.JSONDecodeError:
            return txt
    try:
        return int(txt)
    except ValueError:
        pass
    try:
        return float(txt)
    except ValueError:
        return raw


def prompt_tool_args(
    tool_spec: dict[str, Any],
    *,
    input_fn: Callable[[str], str] = input,
    printer: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Interactively collect arguments from a tool's parameter JSON Schema."""
    params_schema = dict(tool_spec.get("schema") or tool_spec.get("parameters") or {})
    props = dict(params_schema.get("properties") or {})
    required = {str(r) for r in (params_schema.get("required") or [])}
    if not props:
        return {}

    name = str(tool_spec.get("name") or "tool")
    printer(f"Enter arguments for '{name}' (blank keeps default / skips optional):")
    collected: dict[str, Any] = {}
    for key, raw_schema in props.items():
        if not isinstance(raw_schema, dict):
            continue
        ptype = str(raw_schema.get("type") or "string")
        req_tag = "required" if key in required else "optional"
        enum_vals = raw_schema.get("enum")
        enum_hint = (
            f" choices={list(enum_vals)}" if isinstance(enum_vals, list) and enum_vals else ""
        )
        default_val = raw_schema.get("default")
        def_hint = f" [default={default_val}]" if default_val is not None else ""
        desc = single_line_cell(raw_schema.get("description") or "", max_width=70)
        if desc:
            printer(f"  {key} ({ptype}, {req_tag}{enum_hint}): {desc}")
        while True:
            try:
                raw_entry = input_fn(f"  > {key} ({req_tag}){def_hint}: ")
            except (EOFError, KeyboardInterrupt) as exc:
                raise ValueError("Tool input aborted by user.") from exc
            trimmed = raw_entry.strip()
            if not trimmed:
                if key in required and default_val is None:
                    printer(f"    '{key}' is required.")
                    continue
                if default_val is not None:
                    collected[key] = default_val
                break
            try:
                val = parse_schema_field_value(trimmed, raw_schema)
            except Exception as exc:
                printer(f"    Invalid value for '{key}': {exc}")
                continue
            if enum_vals and val not in enum_vals:
                printer(f"    Value must be one of: {list(enum_vals)}")
                continue
            if val is not None:
                collected[key] = val
            break
    return collected


def format_confirmation_banner(req: dict[str, Any]) -> list[str]:
    """Build strictly plain-ASCII lines describing a pending confirmation gate."""
    tier = str(req.get("risk_tier") or "confirm").lower()
    step = int(req.get("step") or 1)
    total = int(req.get("total_steps") or 1)
    is_tier3 = tier == "restricted" or total > 1
    tier_label = "TIER 3 RESTRICTED" if is_tier3 else "TIER 2 CONFIRM"
    step_suffix = f"  STEP {step}/{total}" if total > 1 else ""

    lines = [
        "-" * 64,
        f"[SECURITY GATE] {tier_label}{step_suffix}",
        f"Request ID : {req.get('request_id') or ''}",
        f"Tool       : {req.get('tool_name') or ''}",
        f"Summary    : {req.get('summary') or 'Confirm action'}",
    ]
    warning = str(req.get("warning_message") or "").strip()
    if warning:
        lines.append(f"WARNING    : {warning}")
    args = dict(req.get("arguments") or {})
    if args:
        arg_parts = [f"{k}={single_line_cell(v, max_width=80)}" for k, v in args.items()]
        lines.append(f"Arguments  : {'; '.join(arg_parts)}")
    else:
        lines.append("Arguments  : (none)")
    lines.append(f"Timeout    : {int(req.get('timeout_seconds') or 30)}s")
    lines.append("-" * 64)
    return lines


def parse_confirmation_answer(answer: str, req: dict[str, Any]) -> bool:
    """Validate typed approval: Tier-3 Step 2 requires 'CONFIRM'; others allow 'y'/'yes'."""
    cleaned = answer.strip()
    tier = str(req.get("risk_tier") or "confirm").lower()
    step = int(req.get("step") or 1)
    total = int(req.get("total_steps") or 1)
    if (tier == "restricted" or total > 1) and step >= 2:
        return cleaned.upper() == "CONFIRM"
    return cleaned.lower() in {"y", "yes", "approve"}


def prompt_confirmation(
    req: dict[str, Any],
    *,
    input_fn: Callable[[str], str] | None = None,
    printer: Callable[[str], None] = print,
) -> bool:
    """Prompt synchronously on terminal for Tier-2 or Tier-3 approval (defaults safely to Deny)."""
    for line in format_confirmation_banner(req):
        printer(line)
    tier = str(req.get("risk_tier") or "confirm").lower()
    step = int(req.get("step") or 1)
    total = int(req.get("total_steps") or 1)
    is_step2 = (tier == "restricted" or total > 1) and step >= 2
    prompt_text = (
        f"Type CONFIRM to approve Step {step}/{total} (default Deny) [N]: "
        if is_step2
        else "Approve? [y/N]: "
    )
    reader = input_fn or input
    try:
        ans = reader(prompt_text)
    except (EOFError, KeyboardInterrupt):
        printer("Approval denied (EOF/interrupted).")
        return False
    verdict = parse_confirmation_answer(ans, req)
    if not verdict and is_step2 and ans.strip():
        printer("Step 2 denied: exact 'CONFIRM' string required.")
    return verdict


def prompt_secret(
    label: str,
    *,
    from_stdin: bool = False,
    input_fn: Callable[[str], str] | None = None,
) -> str:
    """Read sensitive secret without echoing characters on interactive TTYs."""
    if input_fn is not None:
        return input_fn(f"{label}: ").strip()
    if from_stdin or not sys.stdin.isatty():
        return sys.stdin.readline().strip()
    return getpass.getpass(f"{label}: ").strip()
