"""Dynamic registry managing JARVIS tools and Gemini Live tool bundles."""

from __future__ import annotations

from google.genai import types

from jarvis.tools.base import BaseTool


class ToolRegistry:
    """In-memory catalog of active BaseTool instances."""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool, *, replace: bool = False) -> None:
        """Register a BaseTool by unique name."""
        if not replace and tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> bool:
        """Remove a tool by name; returns True if removed."""
        return self._tools.pop(name, None) is not None

    def get(self, name: str) -> BaseTool | None:
        """Lookup a registered tool by name."""
        return self._tools.get(name)

    def list_tools(self) -> list[BaseTool]:
        """Return all registered tools sorted alphabetically by name."""
        return [self._tools[name] for name in sorted(self._tools)]

    def tool_names(self) -> list[str]:
        """Return sorted list of registered tool names."""
        return sorted(self._tools)

    def build_gemini_tools(
        self,
        *,
        include_google_search: bool = True,
        disabled_tools: set[str] | None = None,
    ) -> list[types.Tool]:
        """Build the list of Gemini Live Tool definitions for session setup/update."""
        disabled = disabled_tools or set()
        result: list[types.Tool] = []
        declarations = [
            tool.to_gemini_declaration() for tool in self.list_tools() if tool.name not in disabled
        ]
        if declarations:
            result.append(types.Tool(function_declarations=declarations))
        if include_google_search:
            result.append(types.Tool(google_search=types.GoogleSearch()))
        return result

    def build_ollama_tools(
        self,
        *,
        allowed_names: set[str] | None = None,
        disabled_tools: set[str] | None = None,
    ) -> list[dict[str, object]]:
        """Build Ollama /api/chat tool definitions, optionally filtered by allowed/disabled sets."""
        disabled = disabled_tools or set()
        tools = [tool for tool in self.list_tools() if tool.name not in disabled]
        if allowed_names is not None:
            tools = [tool for tool in tools if tool.name in allowed_names]
        return [tool.to_ollama_declaration() for tool in tools]
