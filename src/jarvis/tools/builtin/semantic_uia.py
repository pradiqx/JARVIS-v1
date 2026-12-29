"""Semantic Windows UI Automation tools powered by native comtypes IUIAutomation."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from jarvis.config.settings import VisionConfig
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult, sanitize_untrusted_text
from jarvis.tools.builtin.apps_launcher import RunningWindow, WindowsAppLauncherBackend
from jarvis.tools.builtin.screen_vision import is_sensitive_window
from jarvis.tools.builtin.ui_automation import UIAutomationBackend, WindowsUIAutomationBackend

_CONTROL_TYPE_NAMES: dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
    50039: "SemanticZoom",
    50040: "AppBar",
}

_INTERACTIVE_CONTROL_TYPES: frozenset[str] = frozenset(
    {
        "Button",
        "CheckBox",
        "ComboBox",
        "DataItem",
        "Document",
        "Edit",
        "Hyperlink",
        "ListItem",
        "MenuItem",
        "RadioButton",
        "Slider",
        "Spinner",
        "SplitButton",
        "TabItem",
        "TreeItem",
    }
)

_SENSITIVE_FIELD_MARKERS = ("password", "passcode", "pin", "secret", "token", "api_key")


@dataclass(frozen=True)
class UIControlNode:
    """Normalized Windows UI Automation control descriptor."""

    name: str
    automation_id: str
    control_type: str
    class_name: str = ""
    value: str = ""
    is_enabled: bool = True
    is_offscreen: bool = False
    is_password: bool = False
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
    patterns: tuple[str, ...] = ()
    depth: int = 0

    @property
    def center(self) -> tuple[int, int] | None:
        """Return clickable midpoint (x, y) when bounding box has positive area."""
        left, top, right, bottom = self.bounds
        if right <= left or bottom <= top:
            return None
        return (left + right) // 2, (top + bottom) // 2

    def to_dict(self) -> dict[str, Any]:
        """Serialize control metadata safely with password redaction & delimiter hygiene."""
        left, top, right, bottom = self.bounds
        payload: dict[str, Any] = {
            "name": sanitize_untrusted_text(self.name),
            "automation_id": sanitize_untrusted_text(self.automation_id),
            "control_type": self.control_type,
            "enabled": self.is_enabled,
            "offscreen": self.is_offscreen,
            "bounds": {"left": left, "top": top, "right": right, "bottom": bottom},
            "patterns": list(self.patterns),
            "depth": self.depth,
        }
        if self.is_password:
            payload["is_password"] = True
            payload["value"] = "***"
        elif self.value:
            payload["value"] = sanitize_untrusted_text(self.value)
        if self.class_name:
            payload["class_name"] = sanitize_untrusted_text(self.class_name)
        return payload


@dataclass(frozen=True)
class UIInspectionResult:
    """Result returned by semantic UI control tree discovery."""

    window_title: str
    process_name: str
    hwnd: int
    total_visited: int
    truncated: bool
    controls: list[UIControlNode]


@dataclass(frozen=True)
class UIActionOutcome:
    """Result of performing a semantic action on a resolved Windows control."""

    window_title: str
    control_name: str
    automation_id: str
    control_type: str
    action: str
    method: str
    value: str | None = None


class SemanticUIABackend(Protocol):
    """Injectable semantic Windows UI Automation backend."""

    def inspect_controls(
        self,
        *,
        window_query: str | None = None,
        query: str | None = None,
        control_type: str | None = None,
        interactive_only: bool = True,
        max_depth: int = 4,
        max_nodes: int = 50,
    ) -> UIInspectionResult:
        """Inspect UI controls in foreground or matched desktop window."""

    def perform_action(
        self,
        *,
        action: Literal[
            "click",
            "invoke",
            "double_click",
            "set_text",
            "toggle",
            "select",
            "expand",
            "collapse",
            "focus",
            "read_value",
        ],
        name: str | None = None,
        automation_id: str | None = None,
        control_type: str | None = None,
        window_query: str | None = None,
        text: str | None = None,
        press_enter: bool = False,
        match_index: int = 0,
    ) -> UIActionOutcome:
        """Find a semantic control and run the requested UIA pattern or fallback input."""


def _is_desktop_locked() -> bool:
    user32 = ctypes.windll.user32
    hdesk = user32.OpenInputDesktop(0, False, 0x0100)
    if not hdesk:
        return True
    user32.CloseDesktop(hdesk)
    return False


def _matches_control_filters(
    node: UIControlNode,
    *,
    query: str | None,
    control_type: str | None,
    interactive_only: bool,
) -> bool:
    if control_type and node.control_type.lower() != control_type.strip().lower():
        return False
    if (
        interactive_only
        and node.control_type not in _INTERACTIVE_CONTROL_TYPES
        and not node.patterns
    ):
        return False
    if query:
        needle = query.strip().lower()
        haystack = f"{node.name} {node.automation_id} {node.class_name} {node.value}".lower()
        if needle not in haystack:
            return False
    elif not node.name and not node.automation_id and not node.patterns:
        return False
    return True


def _score_control_match(
    node: UIControlNode,
    *,
    name: str | None,
    automation_id: str | None,
    control_type: str | None,
) -> int | None:
    if control_type and node.control_type.lower() != control_type.strip().lower():
        return None
    score = 0
    if automation_id:
        want_id = automation_id.strip().lower()
        have_id = node.automation_id.strip().lower()
        if have_id == want_id:
            score += 4
        elif want_id in have_id:
            score += 2
        else:
            return None
    if name:
        want_name = name.strip().lower()
        have_name = node.name.strip().lower()
        if have_name == want_name:
            score += 3
        elif want_name in have_name:
            score += 1
        else:
            return None
    if not node.is_offscreen:
        score += 1
    if node.is_enabled:
        score += 1
    return score


class WindowsSemanticUIABackend:
    """Native COM UIAutomationCore backend with automatic SendInput coordinate fallback."""

    def __init__(
        self,
        *,
        blocked_patterns: Sequence[str] | None = None,
        app_backend: WindowsAppLauncherBackend | None = None,
        input_backend: UIAutomationBackend | None = None,
    ) -> None:
        self._blocked_patterns = list(
            blocked_patterns
            if blocked_patterns is not None
            else VisionConfig().blocked_window_patterns
        )
        self._app_backend = app_backend or WindowsAppLauncherBackend()
        self._input_backend = input_backend or WindowsUIAutomationBackend()

    def _resolve_target_window(self, window_query: str | None) -> RunningWindow:
        if _is_desktop_locked():
            raise PermissionError("Workstation appears locked; UI automation is blocked.")

        windows = self._app_backend.list_running_windows()
        target: RunningWindow | None = None
        if window_query and window_query.strip():
            q = window_query.strip().lower()
            exact = [w for w in windows if q == w.title.lower() or q == w.process_name.lower()]
            partial = [w for w in windows if q in w.title.lower() or q in w.process_name.lower()]
            candidates = exact or partial
            if not candidates:
                raise LookupError(f"No open visible window matched '{window_query}'.")
            target = candidates[0]
        else:
            fg = int(ctypes.windll.user32.GetForegroundWindow())
            target = next((w for w in windows if w.hwnd == fg), None)
            if target is None:
                if not windows:
                    raise LookupError("No foreground or visible desktop window found.")
                target = RunningWindow(pid=0, process_name="desktop", title="Desktop", hwnd=fg)

        sensitive = is_sensitive_window(target.title, target.process_name, self._blocked_patterns)
        if sensitive:
            raise PermissionError(
                f"Window '{target.title}' blocked by sensitive-window policy ('{sensitive}')."
            )
        return target

    @staticmethod
    def _create_uia() -> tuple[Any, Any]:
        import comtypes
        import comtypes.client

        uia = comtypes.client.GetModule("UIAutomationCore.dll")
        client = comtypes.CoCreateInstance(
            uia.CUIAutomation._reg_clsid_,
            interface=uia.IUIAutomation,
        )
        return client, uia

    @staticmethod
    def _try_pattern(elem: Any, pattern_id: int, iface: Any) -> Any | None:
        with contextlib.suppress(Exception):
            raw = elem.GetCurrentPattern(pattern_id)
            if raw is not None:
                return raw.QueryInterface(iface)
        return None

    def _read_element_node(self, elem: Any, depth: int, uia: Any) -> UIControlNode:
        name = ""
        auto_id = ""
        cls_name = ""
        ctype_name = "Custom"
        is_enabled = True
        is_offscreen = False
        is_password = False
        bounds = (0, 0, 0, 0)

        with contextlib.suppress(Exception):
            name = str(elem.CurrentName or "").strip()
        with contextlib.suppress(Exception):
            auto_id = str(elem.CurrentAutomationId or "").strip()
        with contextlib.suppress(Exception):
            cls_name = str(elem.CurrentClassName or "").strip()
        with contextlib.suppress(Exception):
            ctype_name = _CONTROL_TYPE_NAMES.get(int(elem.CurrentControlType), "Custom")
        with contextlib.suppress(Exception):
            is_enabled = bool(elem.CurrentIsEnabled)
        with contextlib.suppress(Exception):
            is_offscreen = bool(elem.CurrentIsOffscreen)
        with contextlib.suppress(Exception):
            is_password = bool(elem.CurrentIsPassword)
        with contextlib.suppress(Exception):
            rect = elem.CurrentBoundingRectangle
            bounds = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

        patterns: list[str] = []
        value_txt = ""
        if self._try_pattern(elem, uia.UIA_InvokePatternId, uia.IUIAutomationInvokePattern):
            patterns.append("Invoke")
        val_pat = self._try_pattern(elem, uia.UIA_ValuePatternId, uia.IUIAutomationValuePattern)
        if val_pat is not None:
            patterns.append("Value")
            if not is_password:
                with contextlib.suppress(Exception):
                    value_txt = str(val_pat.CurrentValue or "")
        tog_pat = self._try_pattern(elem, uia.UIA_TogglePatternId, uia.IUIAutomationTogglePattern)
        if tog_pat is not None:
            patterns.append("Toggle")
            if not value_txt:
                with contextlib.suppress(Exception):
                    state_map = {0: "off", 1: "on", 2: "indeterminate"}
                    value_txt = state_map.get(int(tog_pat.CurrentToggleState), "")
        sel_pat = self._try_pattern(
            elem, uia.UIA_SelectionItemPatternId, uia.IUIAutomationSelectionItemPattern
        )
        if sel_pat is not None:
            patterns.append("SelectionItem")
            if not value_txt:
                with contextlib.suppress(Exception):
                    value_txt = "selected" if bool(sel_pat.CurrentIsSelected) else "unselected"
        exp_pat = self._try_pattern(
            elem, uia.UIA_ExpandCollapsePatternId, uia.IUIAutomationExpandCollapsePattern
        )
        if exp_pat is not None:
            patterns.append("ExpandCollapse")

        if is_password:
            value_txt = "***"

        return UIControlNode(
            name=name,
            automation_id=auto_id,
            control_type=ctype_name,
            class_name=cls_name,
            value=value_txt[:300],
            is_enabled=is_enabled,
            is_offscreen=is_offscreen,
            is_password=is_password,
            bounds=bounds,
            patterns=tuple(patterns),
            depth=depth,
        )

    def _walk_controls(
        self,
        client: Any,
        uia: Any,
        root_elem: Any,
        *,
        max_depth: int,
        max_visit: int,
    ) -> tuple[list[tuple[Any, UIControlNode]], int, bool]:
        walker = client.ControlViewWalker
        visited = 0
        truncated = False
        collected: list[tuple[Any, UIControlNode]] = []
        queue: list[tuple[Any, int]] = [(root_elem, 0)]

        while queue:
            if visited >= max_visit:
                truncated = True
                break
            elem, depth = queue.pop(0)
            visited += 1
            node = self._read_element_node(elem, depth, uia)
            collected.append((elem, node))
            if depth >= max_depth:
                continue
            child = None
            with contextlib.suppress(Exception):
                child = walker.GetFirstChildElement(elem)
            while child is not None:
                queue.append((child, depth + 1))
                nxt = None
                with contextlib.suppress(Exception):
                    nxt = walker.GetNextSiblingElement(child)
                child = nxt

        return collected, visited, truncated

    def inspect_controls(
        self,
        *,
        window_query: str | None = None,
        query: str | None = None,
        control_type: str | None = None,
        interactive_only: bool = True,
        max_depth: int = 4,
        max_nodes: int = 50,
    ) -> UIInspectionResult:
        """Inspect UI controls in foreground or matched desktop window via COM UIA."""
        import comtypes

        target = self._resolve_target_window(window_query)
        comtypes.CoInitialize()
        try:
            client, uia = self._create_uia()
            root = client.ElementFromHandle(target.hwnd) if target.hwnd else client.GetRootElement()
            max_visit = max(max_nodes * 6, 300)
            raw_pairs, visited, walk_truncated = self._walk_controls(
                client,
                uia,
                root,
                max_depth=max_depth,
                max_visit=max_visit,
            )
            matched: list[UIControlNode] = []
            for _elem, node in raw_pairs:
                if _matches_control_filters(
                    node,
                    query=query,
                    control_type=control_type,
                    interactive_only=interactive_only,
                ):
                    matched.append(node)
                    if len(matched) >= max_nodes:
                        break
            return UIInspectionResult(
                window_title=sanitize_untrusted_text(target.title),
                process_name=target.process_name,
                hwnd=target.hwnd,
                total_visited=visited,
                truncated=walk_truncated or len(matched) >= max_nodes,
                controls=matched,
            )
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def _fallback_click(self, node: UIControlNode, hwnd: int, *, clicks: int = 1) -> str:
        center = node.center
        if center is None:
            raise RuntimeError(
                f"Control '{node.name or node.automation_id}' has no clickable bounds."
            )
        if hwnd:
            with contextlib.suppress(Exception):
                self._app_backend.focus_window(hwnd)
        self._input_backend.mouse_click(x=center[0], y=center[1], button="left", clicks=clicks)
        return "coordinate_double_click" if clicks > 1 else "coordinate_click_fallback"

    def perform_action(
        self,
        *,
        action: Literal[
            "click",
            "invoke",
            "double_click",
            "set_text",
            "toggle",
            "select",
            "expand",
            "collapse",
            "focus",
            "read_value",
        ],
        name: str | None = None,
        automation_id: str | None = None,
        control_type: str | None = None,
        window_query: str | None = None,
        text: str | None = None,
        press_enter: bool = False,
        match_index: int = 0,
    ) -> UIActionOutcome:
        """Resolve matching control element via UIA and run native pattern or fallback."""
        import comtypes

        target = self._resolve_target_window(window_query)
        comtypes.CoInitialize()
        try:
            client, uia = self._create_uia()
            root = client.ElementFromHandle(target.hwnd) if target.hwnd else client.GetRootElement()
            raw_pairs, _, _ = self._walk_controls(
                client,
                uia,
                root,
                max_depth=7,
                max_visit=500,
            )
            scored: list[tuple[int, Any, UIControlNode]] = []
            for elem, node in raw_pairs:
                sc = _score_control_match(
                    node,
                    name=name,
                    automation_id=automation_id,
                    control_type=control_type,
                )
                if sc is not None:
                    scored.append((sc, elem, node))
            scored.sort(key=lambda item: -item[0])
            if not scored or match_index >= len(scored):
                raise LookupError(
                    f"No control matched selector in '{target.title}' "
                    f"(index={match_index}, found={len(scored)})."
                )
            _, elem, node = scored[match_index]
            if node.is_password and action == "set_text":
                raise PermissionError("Refusing automated text entry into a password field.")

            method, value_out = self._dispatch_element_action(
                action=action,
                elem=elem,
                node=node,
                hwnd=target.hwnd,
                uia=uia,
                text=text,
                press_enter=press_enter,
            )
            return UIActionOutcome(
                window_title=sanitize_untrusted_text(target.title),
                control_name=sanitize_untrusted_text(node.name),
                automation_id=sanitize_untrusted_text(node.automation_id),
                control_type=node.control_type,
                action=action,
                method=method,
                value=value_out,
            )
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def _dispatch_element_action(
        self,
        *,
        action: str,
        elem: Any,
        node: UIControlNode,
        hwnd: int,
        uia: Any,
        text: str | None,
        press_enter: bool,
    ) -> tuple[str, str | None]:
        if action == "read_value":
            return "uia_read", "***" if node.is_password else node.value

        if action == "focus":
            if hwnd:
                with contextlib.suppress(Exception):
                    self._app_backend.focus_window(hwnd)
            with contextlib.suppress(Exception):
                elem.SetFocus()
                return "uia_set_focus", None
            return self._fallback_click(node, hwnd, clicks=1), None

        if action == "double_click":
            return self._fallback_click(node, hwnd, clicks=2), None

        if action in {"click", "invoke"}:
            inv = self._try_pattern(elem, uia.UIA_InvokePatternId, uia.IUIAutomationInvokePattern)
            if inv is not None:
                inv.Invoke()
                return "uia_invoke", None
            sel = self._try_pattern(
                elem, uia.UIA_SelectionItemPatternId, uia.IUIAutomationSelectionItemPattern
            )
            if sel is not None:
                sel.Select()
                return "uia_select", None
            tog = self._try_pattern(elem, uia.UIA_TogglePatternId, uia.IUIAutomationTogglePattern)
            if tog is not None:
                tog.Toggle()
                return "uia_toggle", None
            return self._fallback_click(node, hwnd, clicks=1), None

        if action == "toggle":
            tog = self._try_pattern(elem, uia.UIA_TogglePatternId, uia.IUIAutomationTogglePattern)
            if tog is not None:
                tog.Toggle()
                return "uia_toggle", None
            return self._fallback_click(node, hwnd, clicks=1), None

        if action == "select":
            sel = self._try_pattern(
                elem, uia.UIA_SelectionItemPatternId, uia.IUIAutomationSelectionItemPattern
            )
            if sel is not None:
                sel.Select()
                return "uia_select", None
            return self._fallback_click(node, hwnd, clicks=1), None

        if action in {"expand", "collapse"}:
            exp = self._try_pattern(
                elem, uia.UIA_ExpandCollapsePatternId, uia.IUIAutomationExpandCollapsePattern
            )
            if exp is not None:
                if action == "expand":
                    exp.Expand()
                    return "uia_expand", None
                exp.Collapse()
                return "uia_collapse", None
            return self._fallback_click(node, hwnd, clicks=1), None

        # Fallback value/keyboard entry for set_text action
        payload = text or ""
        if not press_enter:
            val_pat = self._try_pattern(elem, uia.UIA_ValuePatternId, uia.IUIAutomationValuePattern)
            if val_pat is not None:
                with contextlib.suppress(Exception):
                    if not bool(val_pat.CurrentIsReadOnly):
                        val_pat.SetValue(payload)
                        return "uia_set_value", payload
        if hwnd:
            with contextlib.suppress(Exception):
                self._app_backend.focus_window(hwnd)
        focused = False
        with contextlib.suppress(Exception):
            elem.SetFocus()
            focused = True
        if not focused and node.center is not None:
            self._fallback_click(node, hwnd, clicks=1)
        self._input_backend.type_text(payload, press_enter=press_enter)
        return "uia_focus+send_input", payload


class InspectUIControlsArgs(BaseModel):
    """Arguments accepted by inspect_ui_controls."""

    window_query: str | None = Field(
        default=None,
        description="Optional window title/process filter; omits to inspect foreground window.",
    )
    query: str | None = Field(
        default=None,
        description="Filter controls containing text in name, automation_id, class, or value.",
    )
    control_type: str | None = Field(
        default=None,
        description="Optional UIA control type filter (Button, Edit, TabItem, MenuItem, etc.).",
    )
    interactive_only: bool = Field(
        default=True,
        description="Prioritize interactive/pattern-supporting UI controls.",
    )
    max_depth: int = Field(default=4, ge=1, le=8, description="Max UIA tree traversal depth (1-8).")
    max_nodes: int = Field(default=50, ge=5, le=150, description="Max controls returned (5-150).")


class InspectUIControlsTool(BaseTool):
    """Inspects semantic Windows UI Automation controls in the active or target app."""

    name = "inspect_ui_controls"
    description = (
        "Discover semantic UI controls (buttons, text boxes, tabs, menu items, checkboxes) "
        "by name and AutomationId in any visible desktop window before acting."
    )
    risk_tier = RiskTier.SAFE
    args_schema = InspectUIControlsArgs
    untrusted_external_output = True

    def __init__(self, backend: SemanticUIABackend | None = None) -> None:
        self._backend = backend or WindowsSemanticUIABackend()

    async def execute(self, args: InspectUIControlsArgs) -> ToolResult:
        try:
            res = await asyncio.to_thread(
                self._backend.inspect_controls,
                window_query=args.window_query,
                query=args.query,
                control_type=args.control_type,
                interactive_only=args.interactive_only,
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"UI inspection failed: {exc}")

        return ToolResult(
            success=True,
            data={
                "window_title": res.window_title,
                "process_name": res.process_name,
                "hwnd": res.hwnd,
                "count": len(res.controls),
                "total_visited": res.total_visited,
                "truncated": res.truncated,
                "controls": [c.to_dict() for c in res.controls],
            },
        )


class ControlUIElementArgs(BaseModel):
    """Arguments accepted by control_ui_element."""

    action: Literal[
        "click",
        "invoke",
        "double_click",
        "set_text",
        "toggle",
        "select",
        "expand",
        "collapse",
        "focus",
        "read_value",
    ] = Field(description="Semantic action to perform on the matched Windows UI control.")
    name: str | None = Field(default=None, description="Control name (exact or substring match).")
    automation_id: str | None = Field(
        default=None, description="UIA AutomationId (exact or substring match)."
    )
    control_type: str | None = Field(
        default=None, description="Optional UIA ControlType filter (Button, Edit, TabItem, etc.)."
    )
    window_query: str | None = Field(
        default=None, description="Optional target window title/process filter."
    )
    text: str | None = Field(
        default=None, max_length=1000, description="Text to write when action='set_text'."
    )
    press_enter: bool = Field(
        default=False, description="Press Enter after entering text (for set_text fallback)."
    )
    match_index: int = Field(
        default=0, ge=0, le=50, description="0-based index when multiple controls match."
    )


class ControlUIElementTool(BaseTool):
    """Interacts with a Windows UI element by semantic name/AutomationId (Tier-2 default)."""

    name = "control_ui_element"
    description = (
        "Click, invoke, toggle, select, focus, read, or enter text into a named Windows UI "
        "control (e.g. Button, Edit, TabItem, MenuItem) without guessing coordinates."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = ControlUIElementArgs
    untrusted_external_output = True

    def __init__(self, backend: SemanticUIABackend | None = None) -> None:
        self._backend = backend or WindowsSemanticUIABackend()

    def effective_risk_tier(self, args: ControlUIElementArgs) -> RiskTier:
        return RiskTier.SAFE if args.action == "read_value" else RiskTier.CONFIRM

    def validate_safety(self, args: ControlUIElementArgs) -> str | None:
        if not any(
            isinstance(v, str) and v.strip()
            for v in (args.name, args.automation_id, args.control_type)
        ):
            return "Provide at least one selector ('name', 'automation_id', or 'control_type')."
        if args.action == "set_text" and not (args.text and args.text.strip()):
            return "Provide non-empty 'text' when action='set_text'."
        return None

    def summarize_call(self, args: ControlUIElementArgs) -> str:
        selector = args.automation_id or args.name or args.control_type or "control"
        win_tag = f" in '{args.window_query}'" if args.window_query else ""
        if args.action == "set_text":
            low = selector.lower()
            is_sensitive = any(tok in low for tok in _SENSITIVE_FIELD_MARKERS)
            preview = "[REDACTED]" if is_sensitive else repr((args.text or "")[:40])
            return f"Set text {preview} on '{selector}'{win_tag}"
        return f"UI {args.action} on '{selector}'{win_tag}"

    async def execute(self, args: ControlUIElementArgs) -> ToolResult:
        try:
            outcome = await asyncio.to_thread(
                self._backend.perform_action,
                action=args.action,
                name=args.name,
                automation_id=args.automation_id,
                control_type=args.control_type,
                window_query=args.window_query,
                text=args.text,
                press_enter=args.press_enter,
                match_index=args.match_index,
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"UI control action failed: {exc}")

        data: dict[str, Any] = {
            "window_title": outcome.window_title,
            "control_name": outcome.control_name,
            "automation_id": outcome.automation_id,
            "control_type": outcome.control_type,
            "action": outcome.action,
            "method": outcome.method,
        }
        if outcome.value is not None:
            data["value"] = outcome.value
        return ToolResult(success=True, data=data)
