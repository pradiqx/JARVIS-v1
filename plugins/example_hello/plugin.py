"""Reference template local Python plugin for JARVIS (Inch 13)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from jarvis.plugins import PluginContext, jarvis_tool
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult


def _counter_path(data_dir: Path) -> Path:
    return data_dir / "hello_stats.json"


def _bump_counter(data_dir: Path) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = _counter_path(data_dir)
    count = 0
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            count = int(payload.get("greetings_count", 0))
        except Exception:
            count = 0
    count += 1
    path.write_text(json.dumps({"greetings_count": count}, indent=2), encoding="utf-8")
    return count


class ExamplePluginInfoArgs(BaseModel):
    """Arguments for inspecting example_hello plugin runtime state."""

    include_path: bool = Field(
        default=False,
        description="Whether to include the plugin data directory path.",
    )


class ExamplePluginInfoTool(BaseTool):
    """Demonstrates a full BaseTool subclass inside a local JARVIS plugin."""

    name = "example_plugin_info"
    description = "Inspect example_hello plugin metadata and invocation counter."
    risk_tier = RiskTier.SAFE
    args_schema = ExamplePluginInfoArgs

    def __init__(self, ctx: PluginContext) -> None:
        self._ctx = ctx

    async def execute(self, args: ExamplePluginInfoArgs) -> ToolResult:
        count = 0
        cpath = _counter_path(self._ctx.data_dir)
        if cpath.exists():
            try:
                count = int(json.loads(cpath.read_text(encoding="utf-8")).get("greetings_count", 0))
            except Exception:
                count = 0
        data: dict[str, object] = {
            "plugin_id": self._ctx.plugin_id,
            "greetings_count": count,
            "status": "ready",
        }
        if args.include_path:
            data["data_dir"] = str(self._ctx.data_dir)
        return ToolResult(success=True, data=data)


def register_tools(ctx: PluginContext) -> list[BaseTool]:
    """Entrypoint invoked by PluginLoader when example_hello is enabled or reloaded."""

    @jarvis_tool(
        name="hello_plugin_greet",
        description="Greet the user warmly in English, Tamil, or Tanglish via example_hello.",
        risk_tier=RiskTier.SAFE,
    )
    def hello_plugin_greet(
        name: str = "Sir",
        style: Literal["english", "tamil", "tanglish"] = "tanglish",
    ) -> dict[str, object]:
        clean_name = name.strip() or "Sir"
        count = _bump_counter(ctx.data_dir)
        templates = {
            "english": f"Hello {clean_name}! Example Hello Plugin is active and ready.",
            "tamil": f"வணக்கம் {clean_name}! Example Hello Plugin தயாராக உள்ளது.",
            "tanglish": f"Vanakkam {clean_name}! Example Hello Plugin super-a ready-a irukku!",
        }
        greeting = templates.get(style, templates["tanglish"])
        return {
            "greeting": greeting,
            "style": style,
            "greetings_count": count,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
        }

    # Keep EmptyArgs imported/referenced cleanly if extended later
    _ = EmptyArgs
    return [hello_plugin_greet, ExamplePluginInfoTool(ctx)]
