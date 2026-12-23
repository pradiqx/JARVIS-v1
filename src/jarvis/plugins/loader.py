"""Discovery, manifest validation, and isolated importlib loading for local plugins."""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import inspect
import json
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from jarvis.plugins.manifest import (
    TOOL_NAME_RE,
    PluginContext,
    PluginManifest,
)
from jarvis.tools.base import BaseTool

_PLUGIN_PKG_PREFIX = "_jarvis_plugin_"


@dataclass(frozen=True)
class DiscoveredPlugin:
    """Scanned plugin directory metadata (safe: zero Python code executed during scan)."""

    plugin_id: str
    plugin_dir: Path
    manifest_path: Path
    manifest: PluginManifest | None = None
    manifest_error: str | None = None


def _package_name_for(plugin_id: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in plugin_id)
    return f"{_PLUGIN_PKG_PREFIX}{safe}"


class PluginLoader:
    """Scans plugins/ and dynamically loads or hot-reloads validated entrypoints."""

    def __init__(self, plugins_dir: Path) -> None:
        self._plugins_dir = plugins_dir

    @property
    def plugins_dir(self) -> Path:
        """Root folder scanned for local plugin packages."""
        return self._plugins_dir

    def discover(self) -> list[DiscoveredPlugin]:
        """Scan plugins_dir for plugin.json manifests without importing plugin code."""
        if not self._plugins_dir.exists() or not self._plugins_dir.is_dir():
            return []

        discovered: list[DiscoveredPlugin] = []
        for entry in sorted(self._plugins_dir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir():
                continue
            if entry.name.startswith(".") or entry.name == "__pycache__":
                continue
            manifest_path = entry / "plugin.json"
            if not manifest_path.exists():
                continue

            try:
                raw_data = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest = PluginManifest.model_validate(raw_data)
                if manifest.id != entry.name:
                    discovered.append(
                        DiscoveredPlugin(
                            plugin_id=entry.name,
                            plugin_dir=entry,
                            manifest_path=manifest_path,
                            manifest=None,
                            manifest_error=(
                                f"Manifest id '{manifest.id}' must match folder '{entry.name}'."
                            ),
                        )
                    )
                    continue
                discovered.append(
                    DiscoveredPlugin(
                        plugin_id=manifest.id,
                        plugin_dir=entry,
                        manifest_path=manifest_path,
                        manifest=manifest,
                        manifest_error=None,
                    )
                )
            except (OSError, json.JSONDecodeError, ValidationError, ValueError) as exc:
                discovered.append(
                    DiscoveredPlugin(
                        plugin_id=entry.name,
                        plugin_dir=entry,
                        manifest_path=manifest_path,
                        manifest=None,
                        manifest_error=f"Invalid plugin.json: {exc}",
                    )
                )
        return discovered

    def unload_plugin_modules(self, plugin_id: str, plugin_dir: Path | None = None) -> None:
        """Evict cached modules and stale .pyc bytecode for plugin_id."""
        pkg_name = _package_name_for(plugin_id)
        stale_keys = [
            key for key in sys.modules if key == pkg_name or key.startswith(f"{pkg_name}.")
        ]
        for key in stale_keys:
            sys.modules.pop(key, None)
        if plugin_dir is not None and plugin_dir.exists():
            for pyc in plugin_dir.rglob("*.pyc"):
                with contextlib.suppress(OSError):
                    pyc.unlink()

    def _resolve_entrypoint_path(self, plugin_dir: Path, entrypoint: str) -> tuple[Path, str]:
        rel_path_str, func_name = entrypoint.split(":", 1)
        resolved_dir = plugin_dir.resolve()
        candidate = (resolved_dir / rel_path_str).resolve()
        if not candidate.is_relative_to(resolved_dir):
            raise ValueError(
                f"Entrypoint '{rel_path_str}' escapes plugin directory '{resolved_dir}'."
            )
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError(f"Plugin entrypoint file not found: {candidate}")
        return candidate, func_name

    async def load_tools(
        self,
        discovered: DiscoveredPlugin,
        context: PluginContext,
    ) -> list[BaseTool]:
        """Import/reload the plugin entrypoint cleanly and return validated BaseTool instances."""
        if discovered.manifest is None:
            raise ValueError(discovered.manifest_error or "Missing plugin manifest.")

        entry_path, func_name = self._resolve_entrypoint_path(
            discovered.plugin_dir,
            discovered.manifest.entrypoint,
        )
        plugin_id = discovered.manifest.id
        pkg_name = _package_name_for(plugin_id)

        # Evict prior modules and stale .pyc bytecode so disk edits always reload fresh.
        self.unload_plugin_modules(plugin_id, plugin_dir=discovered.plugin_dir)
        importlib.invalidate_caches()

        pkg_module = types.ModuleType(pkg_name)
        pkg_module.__file__ = str((discovered.plugin_dir / "__init__.py").resolve())
        pkg_module.__path__ = [str(discovered.plugin_dir.resolve())]
        pkg_module.__package__ = pkg_name
        sys.modules[pkg_name] = pkg_module

        rel_parts = (
            entry_path.resolve().relative_to(discovered.plugin_dir.resolve()).with_suffix("").parts
        )
        module_name = f"{pkg_name}.{'.'.join(rel_parts)}"
        spec = importlib.util.spec_from_file_location(module_name, str(entry_path))
        if spec is None or spec.loader is None:
            self.unload_plugin_modules(plugin_id)
            raise ImportError(f"Unable to build module spec for '{entry_path}'.")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            self.unload_plugin_modules(plugin_id)
            raise

        factory = getattr(module, func_name, None)
        if not callable(factory):
            self.unload_plugin_modules(plugin_id)
            raise AttributeError(
                f"Entrypoint '{func_name}' not found or not callable in '{entry_path.name}'."
            )

        sig = inspect.signature(factory)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind
            in {
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            }
        ]
        raw_tools: Any = factory(context) if positional else factory()
        if inspect.isawaitable(raw_tools):
            raw_tools = await raw_tools

        if not isinstance(raw_tools, (list, tuple)):
            self.unload_plugin_modules(plugin_id)
            raise TypeError(
                f"Plugin '{plugin_id}' entrypoint '{func_name}' must return "
                "a list/tuple of BaseTool."
            )

        validated: list[BaseTool] = []
        seen_names: set[str] = set()
        for item in raw_tools:
            if not isinstance(item, BaseTool):
                self.unload_plugin_modules(plugin_id)
                raise TypeError(
                    f"Plugin '{plugin_id}' returned invalid tool object {item!r} "
                    "(expected BaseTool)."
                )
            if not TOOL_NAME_RE.match(item.name):
                self.unload_plugin_modules(plugin_id)
                raise ValueError(
                    f"Plugin '{plugin_id}' tool name '{item.name}' must be snake_case."
                )
            if item.name in seen_names:
                self.unload_plugin_modules(plugin_id)
                raise ValueError(f"Plugin '{plugin_id}' declared duplicate tool '{item.name}'.")
            seen_names.add(item.name)
            validated.append(item)

        return validated
