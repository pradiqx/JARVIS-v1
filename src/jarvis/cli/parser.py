"""Shared plain-text CLI command parser for both `jarvis.main` and the `--cli` shell."""

from __future__ import annotations

import argparse
import io
from collections.abc import Sequence
from typing import Any, NoReturn


class CliParserExit(Exception):
    """Raised in interactive REPL mode instead of terminating the Python process."""

    def __init__(self, status: int, output: str = "") -> None:
        super().__init__(output or f"exit:{status}")
        self.status = status
        self.output = output


class BufferedArgumentParser(argparse.ArgumentParser):
    """ArgumentParser variant that captures help/error output instead of calling sys.exit."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("exit_on_error", False)
        super().__init__(*args, **kwargs)
        self._buf = io.StringIO()

    def _print_message(self, message: str, file: Any = None) -> None:
        if message:
            self._buf.write(message)

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            self._buf.write(message)
        out = self._buf.getvalue()
        self._buf = io.StringIO()
        raise CliParserExit(status, out)

    def error(self, message: str) -> NoReturn:
        self.print_usage(self._buf)
        self.exit(2, f"{self.prog}: error: {message}\n")


CONTROL_GROUPS: tuple[str, ...] = (
    "status",
    "session",
    "pc",
    "files",
    "browser",
    "gmail",
    "calendar",
    "drive",
    "tasks",
    "tool",
    "security",
    "audit",
    "settings",
    "secrets",
    "plugins",
    "mcp",
    "gallery",
    "rest",
    "workflows",
    "alerts",
    "notes",
    "memory",
    "rag",
    "vision",
    "logs",
    "telegram",
    "audio",
)


def build_control_global_parent() -> argparse.ArgumentParser:
    """Create shared SUPPRESS-default flags usable before or after any subcommand."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    parent.add_argument("--attach", action="store_true", default=argparse.SUPPRESS)
    parent.add_argument("--attach-url", type=str, default=argparse.SUPPRESS)
    parent.add_argument("--token", type=str, default=argparse.SUPPRESS)
    parent.add_argument("--serve-web", action="store_true", default=argparse.SUPPRESS)
    parent.add_argument("--offline", action="store_true", default=argparse.SUPPRESS)
    parent.add_argument("--start-sleeping", action="store_true", default=argparse.SUPPRESS)
    parent.add_argument("--incognito", action="store_true", default=argparse.SUPPRESS)
    return parent


def register_control_subparsers(
    subparsers: argparse._SubParsersAction[Any],
    *,
    parser_cls: type[argparse.ArgumentParser] = argparse.ArgumentParser,
    parents: Sequence[argparse.ArgumentParser] = (),
) -> dict[str, argparse.ArgumentParser]:
    """Register all 25 end-to-end JARVIS CLI control groups and actions."""
    shared = list(parents)
    registered: dict[str, argparse.ArgumentParser] = {}

    def _add_group(name: str, help_text: str) -> argparse.ArgumentParser:
        p = subparsers.add_parser(name, help=help_text, parents=shared, conflict_handler="resolve")
        registered[name] = p
        return p

    def _add_action(
        act_sub: argparse._SubParsersAction[Any],
        name: str,
        help_text: str,
        *,
        aliases: Sequence[str] = (),
    ) -> argparse.ArgumentParser:
        return act_sub.add_parser(
            name,
            help=help_text,
            aliases=list(aliases),
            parents=shared,
            conflict_handler="resolve",
        )

    # 1. status
    _add_group("status", "Show JARVIS session state, host vitals, and subsystem summary.")

    # 2. session
    p_ses = _add_group("session", "Control live session lifecycle, chat, and approvals.")
    s_ses = p_ses.add_subparsers(dest="cli_action", required=True)
    for act, h in (
        ("status", "Show current session snapshot."),
        ("wake", "Wake JARVIS into LISTENING mode."),
        ("sleep", "Put JARVIS into local SLEEPING mode."),
        ("mute", "Mute microphone capture."),
        ("unmute", "Unmute microphone capture."),
        ("offline", "Switch JARVIS into local OFFLINE_MODE."),
        ("online", "Switch JARVIS back to Gemini Live online mode."),
        ("panic", "Enable emergency privacy (incognito ON, vision OFF, mic muted)."),
        ("reconnect", "Reconnect the active Gemini Live brain session."),
        ("stop", "Stop active voice playback immediately (barge-in)."),
        ("flush", "Signal end of current microphone audio turn."),
        ("confirmations", "List pending Tier-2/Tier-3 confirmations."),
    ):
        _add_action(s_ses, act, h)
    p_mm = _add_action(s_ses, "mic-mode", "Set EchoGuard audio duplex mode.")
    p_mm.add_argument("mode", choices=["full_duplex", "adaptive_vad", "half_duplex"])
    p_send = _add_action(s_ses, "send", "Send typed chat text to JARVIS.", aliases=("chat",))
    p_send.add_argument("text", nargs="+")
    p_app = _add_action(s_ses, "approve", "Approve a pending confirmation request.")
    p_app.add_argument("--id", dest="request_id", default="")
    p_app.add_argument("--confirm", action="store_true", help="Explicitly confirm Tier-3 Step 2.")
    p_den = _add_action(s_ses, "deny", "Deny a pending confirmation request.")
    p_den.add_argument("--id", dest="request_id", default="")

    # 3. pc
    p_pc = _add_group("pc", "Control volume, brightness, media, windows, apps, and power.")
    s_pc = p_pc.add_subparsers(dest="cli_action", required=True)
    _add_action(s_pc, "status", "Show volume, brightness, media, active windows, and browser CDP.")
    p_vol = _add_action(s_pc, "volume", "Get or set system speaker volume and mute state.")
    p_vol.add_argument("level", nargs="?", type=int, default=None)
    p_vol.add_argument("--mute", action="store_true", default=False)
    p_vol.add_argument("--unmute", action="store_true", default=False)
    p_bri = _add_action(s_pc, "brightness", "Set primary display brightness (0..100).")
    p_bri.add_argument("level", type=int)
    p_med = _add_action(s_pc, "media", "Send media transport key command.")
    p_med.add_argument(
        "action", choices=["play", "pause", "play_pause", "next", "previous", "stop"]
    )
    _add_action(s_pc, "windows", "List visible top-level desktop windows.")
    p_foc = _add_action(s_pc, "focus", "Focus a desktop window by HWND.")
    p_foc.add_argument("hwnd", type=int)
    p_cls = _add_action(s_pc, "close", "Close a desktop window/process (Tier-2 confirm).")
    p_cls.add_argument("target", nargs="+")
    p_apps = _add_action(s_pc, "apps", "List discovered Start Menu desktop apps.")
    p_apps.add_argument("query", nargs="*")
    p_lnc = _add_action(s_pc, "launch", "Launch a desktop application by name.")
    p_lnc.add_argument("app_name", nargs="+")
    p_pwr = _add_action(s_pc, "power", "Lock, sleep, restart, or shut down Windows (Tier-3).")
    p_pwr.add_argument("action", choices=["lock", "sleep", "restart", "shutdown"])
    p_pwr.add_argument("--delay", type=int, default=0)

    # 4. files
    p_fil = _add_group("files", "PathGuard-protected filesystem browser and clipboard control.")
    s_fil = p_fil.add_subparsers(dest="cli_action", required=True)
    p_fls = _add_action(s_fil, "list", "List allowed roots or directory contents.")
    p_fls.add_argument("path", nargs="?", default="")
    p_frd = _add_action(s_fil, "read", "Read a text file inside allowed roots.")
    p_frd.add_argument("path")
    p_fdel = _add_action(s_fil, "delete", "Move a file to the Windows Recycle Bin (Tier-3).")
    p_fdel.add_argument("path")
    p_cb = _add_action(
        s_fil,
        "clipboard",
        "Read Windows clipboard text (or `files clipboard set <text>`).",
    )
    p_cb.add_argument("args", nargs="*")
    p_cbw = _add_action(s_fil, "clipboard-set", "Write text to the Windows clipboard (Tier-2).")
    p_cbw.add_argument("text", nargs="+")

    # 5. browser
    p_brw = _add_group("browser", "Control isolated Chrome/Edge CDP browser tabs & navigation.")
    s_brw = p_brw.add_subparsers(dest="cli_action", required=True)
    _add_action(s_brw, "status", "Show managed CDP browser status.")
    _add_action(s_brw, "tabs", "List open CDP tabs.")
    p_bnt = _add_action(s_brw, "new-tab", "Open a new CDP browser tab.")
    p_bnt.add_argument("url", nargs="?", default="about:blank")
    p_bnv = _add_action(s_brw, "navigate", "Navigate an active tab to a URL.")
    p_bnv.add_argument("url")
    p_bnv.add_argument("--tab", dest="target_id", default="")
    p_bsw = _add_action(s_brw, "switch-tab", "Switch focus to a CDP tab by target ID.")
    p_bsw.add_argument("target_id")
    p_bcl = _add_action(s_brw, "close-tab", "Close a CDP tab by target ID.")
    p_bcl.add_argument("target_id")

    # 6. gmail
    p_gm = _add_group("gmail", "Read, search, draft, send, and manage Gmail messages.")
    s_gm = p_gm.add_subparsers(dest="cli_action", required=True)
    _add_action(s_gm, "status", "Show Google Workspace authentication and Gmail status.")
    p_gml = _add_action(s_gm, "list", "List or search Gmail messages.")
    p_gml.add_argument("--q", default="")
    p_gml.add_argument("--label", default="INBOX")
    p_gml.add_argument("--limit", type=int, default=15)
    p_gmr = _add_action(s_gm, "read", "Read a Gmail message and optional full thread.")
    p_gmr.add_argument("message_id")
    p_gmr.add_argument("--thread", action="store_true", default=False)
    p_gmd = _add_action(s_gm, "drafts", "List saved Gmail drafts.")
    p_gmd.add_argument("--limit", type=int, default=10)
    p_gmdc = _add_action(s_gm, "draft-create", "Create a Gmail draft (Tier-2 confirm).")
    p_gmdc.add_argument("--to", required=True)
    p_gmdc.add_argument("--subject", default="")
    p_gmdc.add_argument("--body", default="")
    p_gmdc.add_argument("--body-file", default="")
    p_gmdc.add_argument("--cc", default="")
    p_gmdc.add_argument("--bcc", default="")
    p_gmds = _add_action(s_gm, "draft-send", "Send an existing Gmail draft by ID.")
    p_gmds.add_argument("draft_id")
    p_gmdd = _add_action(s_gm, "draft-delete", "Delete a Gmail draft by ID.")
    p_gmdd.add_argument("draft_id")
    p_gms = _add_action(s_gm, "send", "Send an email via Gmail (Tier-2 confirm).")
    p_gms.add_argument("--to", required=True)
    p_gms.add_argument("--subject", default="")
    p_gms.add_argument("--body", default="")
    p_gms.add_argument("--body-file", default="")
    p_gms.add_argument("--cc", default="")
    p_gms.add_argument("--bcc", default="")
    p_gma = _add_action(s_gm, "attachment", "Download a Gmail attachment (optional --rag index).")
    p_gma.add_argument("message_id")
    p_gma.add_argument("attachment_name")
    p_gma.add_argument("--out", dest="save_path", default="")
    p_gma.add_argument("--rag", action="store_true", default=False)
    p_gmm = _add_action(s_gm, "modify", "Modify Gmail message labels/archive/trash/star.")
    p_gmm.add_argument("message_id")
    p_gmm.add_argument(
        "action",
        choices=[
            "archive",
            "mark_read",
            "mark_unread",
            "star",
            "unstar",
            "trash",
            "add_label",
            "remove_label",
        ],
    )
    p_gmm.add_argument("--label", dest="label_name", default="")

    # 7. calendar
    p_cal = _add_group("calendar", "Manage Google Calendar events.")
    s_cal = p_cal.add_subparsers(dest="cli_action", required=True)
    p_cl = _add_action(s_cal, "list", "List upcoming Google Calendar events.")
    p_cl.add_argument("--q", default="")
    p_cl.add_argument("--limit", type=int, default=15)
    p_cc = _add_action(s_cal, "create", "Create a Google Calendar event.")
    p_cc.add_argument("--summary", required=True)
    p_cc.add_argument("--start", dest="start_iso", required=True)
    p_cc.add_argument("--end", dest="end_iso", required=True)
    p_cc.add_argument("--description", default="")
    p_cc.add_argument("--location", default="")
    p_cd = _add_action(s_cal, "delete", "Delete a Google Calendar event by ID.")
    p_cd.add_argument("event_id")
    p_cr = _add_action(s_cal, "rsvp", "Respond to a Google Calendar invitation.")
    p_cr.add_argument("event_id")
    p_cr.add_argument("response", choices=["accepted", "declined", "tentative"])

    # 8. drive
    p_drv = _add_group("drive", "List, search, and read Google Drive files.")
    s_drv = p_drv.add_subparsers(dest="cli_action", required=True)
    p_dl = _add_action(s_drv, "list", "List Google Drive files.")
    p_dl.add_argument("--q", default="")
    p_dl.add_argument("--limit", type=int, default=20)
    p_dr = _add_action(s_drv, "read", "Download/read a Google Drive file.")
    p_dr.add_argument("file_id")
    p_dr.add_argument("--save", dest="save_path", default="")
    p_dr.add_argument("--rag", action="store_true", default=False)
    p_ds = _add_action(s_drv, "search", "Search Google Drive by query.")
    p_ds.add_argument("query", nargs="+")

    # 9. tasks
    p_tsk = _add_group("tasks", "Manage Google Tasks and search Google Contacts.")
    s_tsk = p_tsk.add_subparsers(dest="cli_action", required=True)
    p_tl = _add_action(s_tsk, "list", "List Google Tasks.")
    p_tl.add_argument("--q", default="")
    p_tc = _add_action(s_tsk, "create", "Create a new Google Task.")
    p_tc.add_argument("title", nargs="+")
    p_tc.add_argument("--notes", default="")
    p_tc.add_argument("--due", dest="due_iso", default="")
    p_td = _add_action(s_tsk, "complete", "Complete a Google Task by ID.")
    p_td.add_argument("task_id")
    p_trm = _add_action(s_tsk, "delete", "Delete a Google Task by ID.")
    p_trm.add_argument("task_id")
    p_tco = _add_action(s_tsk, "contacts", "List or search Google Contacts.")
    p_tco.add_argument("--q", default="")

    # 10. tool
    p_tol = _add_group("tool", "Inspect schemas and execute any registered JARVIS tool.")
    s_tol = p_tol.add_subparsers(dest="cli_action", required=True)
    p_tol_l = _add_action(s_tol, "list", "List registered tools and active risk tiers.")
    p_tol_l.add_argument("--q", default="")
    p_tol_i = _add_action(s_tol, "info", "Inspect parameter JSON Schema for a tool.")
    p_tol_i.add_argument("tool_name")
    p_tol_r = _add_action(s_tol, "run", "Execute a tool directly through PolicyEngine.")
    p_tol_r.add_argument("tool_name")
    p_tol_r.add_argument("kv_args", nargs="*", help="key=value pairs matching tool parameters.")
    p_tol_r.add_argument("--args-json", default="")

    # 11. security
    p_sec = _add_group("security", "Inspect and edit PathGuard roots, denylists, and risk tiers.")
    s_sec = p_sec.add_subparsers(dest="cli_action", required=True)
    _add_action(s_sec, "guardrails", "Show PathGuard roots, blocked paths, and shell patterns.")
    p_sar = _add_action(s_sec, "allow-root", "Add or remove a PathGuard allowed root.")
    p_sar.add_argument("op", choices=["add", "remove"])
    p_sar.add_argument("path")
    p_sbp = _add_action(s_sec, "block-path", "Add or remove a PathGuard blocked path.")
    p_sbp.add_argument("op", choices=["add", "remove"])
    p_sbp.add_argument("path")
    p_sbs = _add_action(s_sec, "block-shell", "Add or remove a blocked shell regex pattern.")
    p_sbs.add_argument("op", choices=["add", "remove"])
    p_sbs.add_argument("pattern")
    p_stl = _add_action(s_sec, "tiers", "List tool risk tiers and custom overrides.")
    p_stl.add_argument("query", nargs="*")
    p_st = _add_action(s_sec, "tier", "Override risk tier for a tool.")
    p_st.add_argument("tool_name")
    p_st.add_argument("tier", choices=["default", "safe", "confirm", "restricted"])
    _add_action(s_sec, "reset-tiers", "Reset all custom per-tool tier overrides to defaults.")
    p_spr = _add_action(s_sec, "preset", "Apply safety preset across tools.")
    p_spr.add_argument("preset", choices=["strict", "balanced", "autonomous"])

    # 12. audit
    p_aud = _add_group("audit", "Search, summarize, and export SQLite WAL security audit logs.")
    s_aud = p_aud.add_subparsers(dest="cli_action", required=True)
    p_al = _add_action(s_aud, "list", "Search audit log entries.")
    p_al.add_argument("--q", default="")
    p_al.add_argument("--tier", default="all", choices=["all", "safe", "confirm", "restricted"])
    p_al.add_argument("--decision", default="all")
    p_al.add_argument("--limit", type=int, default=40)
    _add_action(s_aud, "stats", "Show aggregated decision counts by risk tier.")
    p_ax = _add_action(s_aud, "export", "Export audit log as JSON or CSV.")
    p_ax.add_argument("--format", dest="fmt", choices=["json", "csv"], default="json")
    p_ax.add_argument("--out", dest="out_path", default="")

    # 13. settings
    p_set = _add_group("settings", "View/update 15-section config, audio devices, and voices.")
    s_set = p_set.add_subparsers(dest="cli_action", required=True)
    p_ss = _add_action(s_set, "show", "Display live settings JSON/KV sections.")
    p_ss.add_argument("section", nargs="?", default="")
    p_sst = _add_action(s_set, "set", "Set dotted keys (e.g. brain.voice_name=ta-in-techagent-2).")
    p_sst.add_argument("assignments", nargs="+")
    p_sst.add_argument("--no-save", action="store_true", default=False)
    _add_action(s_set, "audio-devices", "List available audio input and output endpoints.")
    p_sv = _add_action(s_set, "voices", "Search Gemini Live preset voices.")
    p_sv.add_argument("--lang", default="")
    p_sv.add_argument("--q", default="")

    # 14. secrets
    p_scr = _add_group("secrets", "Manage DPAPI keys, Gmail/OAuth2 auth, and desktop onboarding.")
    s_scr = p_scr.add_subparsers(dest="cli_action", required=True)
    _add_action(s_scr, "status", "Show secret presence, Workspace OAuth status, and onboarding.")
    p_sgk = _add_action(s_scr, "set-gemini", "Store GEMINI_API_KEY in Windows DPAPI store.")
    p_sgk.add_argument("--stdin", dest="from_stdin", action="store_true", default=False)
    _add_action(s_scr, "delete-gemini", "Remove GEMINI_API_KEY from Windows DPAPI store.")
    p_sgm = _add_action(s_scr, "set-gmail", "Store Gmail address + 16-char App Password in DPAPI.")
    p_sgm.add_argument("--email", default="")
    p_sgm.add_argument("--stdin", dest="from_stdin", action="store_true", default=False)
    p_sgo = _add_action(s_scr, "oauth-google", "Start Google Workspace OAuth2 browser sign-in.")
    p_sgo.add_argument("--client-id", default="")
    p_sgo.add_argument("--client-secret-stdin", action="store_true", default=False)
    p_sgo.add_argument("--no-browser", action="store_true", default=False)
    _add_action(s_scr, "disconnect-google", "Disconnect and clear Google Workspace credentials.")
    _add_action(s_scr, "onboarding-status", "Show shortcut and HKCU autostart onboarding state.")
    p_obs = _add_action(
        s_scr, "onboarding-shortcuts", "Create Desktop/Start Menu JARVIS shortcuts."
    )
    p_obs.add_argument("--no-desktop", action="store_true", default=False)
    p_obs.add_argument("--no-start-menu", action="store_true", default=False)
    p_obs.add_argument("--start-sleeping", action="store_true", default=False)
    p_oba = _add_action(s_scr, "onboarding-autostart", "Enable or disable HKCU startup.")
    p_oba.add_argument("state", choices=["on", "off"])
    _add_action(s_scr, "onboarding-complete", "Mark desktop onboarding checklist complete.")

    # 15. plugins
    p_plg = _add_group("plugins", "Manage local Python plugins under plugins/.")
    s_plg = p_plg.add_subparsers(dest="cli_action", required=True)
    _add_action(s_plg, "list", "List discovered plugins and status.")
    p_pe = _add_action(s_plg, "enable", "Enable a plugin by ID.")
    p_pe.add_argument("plugin_id")
    p_pd = _add_action(s_plg, "disable", "Disable a plugin by ID.")
    p_pd.add_argument("plugin_id")
    p_pr = _add_action(s_plg, "reload", "Reload one or all plugins.")
    p_pr.add_argument("plugin_id", nargs="?", default="")
    p_pt = _add_action(s_plg, "tier", "Set risk tier override for a plugin.")
    p_pt.add_argument("plugin_id")
    p_pt.add_argument("tier", choices=["default", "safe", "confirm", "restricted"])

    # 16. mcp
    p_mcp = _add_group("mcp", "Manage dynamic MCP stdio and streamable-http servers.")
    s_mcp = p_mcp.add_subparsers(dest="cli_action", required=True)
    _add_action(s_mcp, "list", "List configured MCP servers and health.")
    p_ma = _add_action(s_mcp, "add", "Add stdio/http MCP server (`mcp add <id> stdio|http ...`).")
    p_ma.add_argument("server_id")
    p_ma.add_argument("transport", choices=["stdio", "http", "streamable-http"])
    p_ma.add_argument("target")
    p_ma.add_argument("extra_args", nargs="*")
    p_mas = _add_action(s_mcp, "add-stdio", "Add a stdio MCP server.")
    p_mas.add_argument("server_id")
    p_mas.add_argument("command")
    p_mas.add_argument("extra_args", nargs="*")
    p_mah = _add_action(s_mcp, "add-http", "Add a streamable-http MCP server.")
    p_mah.add_argument("server_id")
    p_mah.add_argument("url")
    for act, h in (
        ("enable", "Enable an MCP server."),
        ("disable", "Disable an MCP server."),
        ("reconnect", "Reconnect an MCP server."),
        ("remove", "Remove an MCP server."),
    ):
        p_m = _add_action(s_mcp, act, h)
        p_m.add_argument("server_id")
    _add_action(s_mcp, "reload", "Reload all configured MCP servers.")
    p_mt = _add_action(s_mcp, "tier", "Set risk tier for an MCP server.")
    p_mt.add_argument("server_id")
    p_mt.add_argument("tier", choices=["safe", "confirm", "restricted"])

    # 17. gallery
    p_gal = _add_group("gallery", "Browse and enable curated App Connector Gallery presets.")
    s_gal = p_gal.add_subparsers(dest="cli_action", required=True)
    _add_action(s_gal, "list", "List Gallery presets and secret readiness.")
    for act, h in (
        ("enable", "Enable a native Gallery preset."),
        ("disable", "Disable a native Gallery preset."),
        ("install", "Install a curated MCP preset from Gallery."),
    ):
        p_g = _add_action(s_gal, act, h)
        p_g.add_argument("preset_id")

    # 18. rest
    p_rst = _add_group("rest", "Manage declarative custom REST connectors.")
    s_rst = p_rst.add_subparsers(dest="cli_action", required=True)
    _add_action(s_rst, "list", "List configured custom REST connectors.")
    p_ra = _add_action(s_rst, "add", "Add a REST connector from a JSON spec file or flags.")
    p_ra.add_argument("--json-file", default="")
    p_ra.add_argument("--id", dest="connector_id", default="")
    p_ra.add_argument("--name", default="")
    p_ra.add_argument("--base-url", default="")
    p_ra.add_argument("--action-name", default="fetch")
    p_ra.add_argument("--method", default="GET", choices=["GET", "POST", "PUT", "DELETE", "PATCH"])
    p_ra.add_argument("--endpoint", default="/")
    p_rt = _add_action(s_rst, "toggle", "Enable or disable a REST connector.")
    p_rt.add_argument("connector_id")
    p_rt.add_argument("state", choices=["on", "off", "enable", "disable", "true", "false"])
    p_rrm = _add_action(s_rst, "remove", "Delete a REST connector.")
    p_rrm.add_argument("connector_id")

    # 19. workflows
    p_wf = _add_group("workflows", "Manage scheduled routines, starter templates, and runs.")
    s_wf = p_wf.add_subparsers(dest="cli_action", required=True)
    _add_action(s_wf, "list", "List configured workflows and next run times.")
    _add_action(s_wf, "templates", "List starter workflow templates.")
    p_wi = _add_action(s_wf, "install", "Install and enable a starter workflow template.")
    p_wi.add_argument("template_id")
    for act, h in (
        ("enable", "Enable a workflow."),
        ("disable", "Disable a workflow."),
        ("run", "Execute a workflow immediately."),
        ("remove", "Remove a workflow."),
    ):
        p_w = _add_action(s_wf, act, h)
        p_w.add_argument("workflow_id")
    p_wu = _add_action(s_wf, "unattended", "Toggle unattended Tier-2 approval for a workflow.")
    p_wu.add_argument("workflow_id")
    p_wu.add_argument("state", choices=["on", "off", "true", "false"])
    p_wh = _add_action(s_wf, "history", "Show recent workflow execution runs.")
    p_wh.add_argument("workflow_id", nargs="?", default="")

    # 20. alerts
    p_alt = _add_group("alerts", "Manage SQLite timers, alarms, and reminders.")
    s_alt = p_alt.add_subparsers(dest="cli_action", required=True)
    _add_action(s_alt, "list", "List pending and fired timers/alarms/reminders.")
    p_at = _add_action(s_alt, "timer", "Create a countdown timer in seconds.")
    p_at.add_argument("seconds", type=int)
    p_at.add_argument("title", nargs="*")
    p_aa = _add_action(s_alt, "alarm", "Schedule an alarm (e.g. 07:30 or 18:00).")
    p_aa.add_argument("time_str")
    p_aa.add_argument("title", nargs="*")
    p_ar = _add_action(s_alt, "reminder", "Schedule a reminder (e.g. 'in 15m' or '09:00').")
    p_ar.add_argument("time_str")
    p_ar.add_argument("title", nargs="*")
    p_ad = _add_action(s_alt, "dismiss", "Dismiss one fired alert by ID or all fired alerts.")
    p_ad.add_argument("alert_id", nargs="?", type=int, default=None)
    p_ac = _add_action(s_alt, "cancel", "Cancel a pending alert by ID.")
    p_ac.add_argument("alert_id", type=int)

    # 21. notes
    p_not = _add_group("notes", "Manage persistent local notes and tasks.")
    s_not = p_not.add_subparsers(dest="cli_action", required=True)
    _add_action(s_not, "list", "List saved notes and tasks.")
    p_na = _add_action(s_not, "add", "Create a note or task.")
    p_na.add_argument("kind", choices=["note", "task"])
    p_na.add_argument("content", nargs="+")
    p_nd = _add_action(s_not, "done", "Mark a task completed.")
    p_nd.add_argument("item_id", type=int)
    p_nrm = _add_action(s_not, "delete", "Delete a note or task.")
    p_nrm.add_argument("item_id", type=int)

    # 22. memory
    p_mem = _add_group("memory", "Inspect, search, edit, revert, and back up 3-layer memory.")
    s_mem = p_mem.add_subparsers(dest="cli_action", required=True)
    _add_action(s_mem, "list", "Show profile facts, episodes, and incognito status.")
    p_ms = _add_action(s_mem, "search", "Hybrid FTS5 + semantic vector memory recall.")
    p_ms.add_argument("query", nargs="+")
    p_mr = _add_action(s_mem, "remember", "Upsert a profile memory fact.")
    p_mr.add_argument("key")
    p_mr.add_argument("value", nargs="+")
    p_mr.add_argument("--category", default="general")
    p_mf = _add_action(s_mem, "forget", "Forget memory items by numeric ID or query.")
    p_mf.add_argument("target", nargs="+")
    p_mf.add_argument("--kind", default="profile", choices=["profile", "episode", "turn"])
    p_mi = _add_action(s_mem, "incognito", "Get or set read-only Incognito memory mode.")
    p_mi.add_argument("mode", nargs="?", default="toggle", choices=["on", "off", "toggle"])
    _add_action(s_mem, "consolidate", "Run session episodic/fact consolidation now.")
    _add_action(s_mem, "history", "Show profile fact version history.")
    p_mrv = _add_action(s_mem, "revert", "Revert a profile fact to an earlier history ID.")
    p_mrv.add_argument("history_id", type=int)
    p_mex = _add_action(s_mem, "export", "Export encrypted/local memory backup JSON.")
    p_mex.add_argument("path", nargs="?", default="")
    p_mim = _add_action(s_mem, "import", "Import a memory backup JSON file.")
    p_mim.add_argument("path")

    # 23. rag
    p_rag = _add_group("rag", "Index, search, and manage local RAG document workspace.")
    s_rag = p_rag.add_subparsers(dest="cli_action", required=True)
    _add_action(s_rag, "list", "List indexed RAG documents.")
    p_ri = _add_action(s_rag, "index", "Index a file or folder into the RAG workspace.")
    p_ri.add_argument("path")
    p_ri.add_argument("--no-recursive", action="store_true", default=False)
    _add_action(s_rag, "reindex", "Re-index all stale RAG sources.")
    p_rs = _add_action(s_rag, "search", "Search indexed RAG chunks.", aliases=("query",))
    p_rs.add_argument("query", nargs="+")
    p_rai = _add_action(s_rag, "auto-inject", "Toggle automatic RAG prompt context injection.")
    p_rai.add_argument("state", choices=["on", "off"])
    p_rdel = _add_action(s_rag, "delete", "Remove a document from the RAG index.")
    p_rdel.add_argument("doc_id")

    # 24. vision
    p_vis = _add_group("vision", "Control Tier-3 opt-in Screen Vision and capture snapshots.")
    s_vis = p_vis.add_subparsers(dest="cli_action", required=True)
    _add_action(s_vis, "status", "Show Screen Vision streaming status and capture counters.")
    p_von = _add_action(s_vis, "on", "Enable Tier-3 opt-in Screen Vision.")
    p_von.add_argument("target", nargs="?", default="")
    _add_action(s_vis, "off", "Disable Screen Vision cleanly.")
    p_vt = _add_action(s_vis, "target", "Set Screen Vision target (primary/active_window/...).")
    p_vt.add_argument("target")
    p_vs = _add_action(s_vis, "snap", "Capture and optionally save a JPEG screen snapshot.")
    p_vs.add_argument("target", nargs="?", default="")
    p_vs.add_argument("--save", dest="save_path", default="")
    p_vc = _add_action(s_vis, "config", "Update Screen Vision resolution or FPS cap.")
    p_vc.add_argument("--resolution", choices=["low", "medium", "high"], default="")
    p_vc.add_argument("--fps", type=float, default=None)

    # 25. logs
    p_log = _add_group("logs", "Tail redacted logs and run live environment diagnostics.")
    s_log = p_log.add_subparsers(dest="cli_action", required=True)
    p_lt = _add_action(s_log, "tail", "Print recent lines from jarvis.log.")
    p_lt.add_argument("--limit", type=int, default=40)
    p_lt.add_argument(
        "--level", default="all", choices=["all", "info", "warning", "error", "debug"]
    )
    p_lt.add_argument("--q", default="")
    _add_action(s_log, "env", "Show live environment diagnostic checks.")

    # 26. telegram
    p_tg = _add_group(
        "telegram",
        "Manage always-on Telegram Bot gateway, token storage & phone pairing.",
    )
    s_tg = p_tg.add_subparsers(dest="cli_action", required=True)
    _add_action(s_tg, "status", "Show Telegram gateway running state & paired phones.")
    _add_action(s_tg, "pair", "Generate a 6-digit one-time pairing code for Telegram.")
    _add_action(s_tg, "enable", "Enable and start the Telegram Bot polling gateway.")
    _add_action(s_tg, "disable", "Disable the Telegram Bot polling gateway.")
    _add_action(s_tg, "unpair", "Revoke all paired Telegram user/chat IDs.")
    p_tgt = _add_action(s_tg, "set-token", "Store encrypted TELEGRAM_BOT_TOKEN.")
    p_tgt.add_argument("token")

    # 27. audio
    p_aud = _add_group(
        "audio",
        "Manage System Audio vs. Bluetooth Earbuds mode (OnePlus Nord Buds 4 Pro) and tests.",
    )
    s_aud = p_aud.add_subparsers(dest="cli_action", required=True)
    _add_action(s_aud, "status", "Show active audio mode, route, and earbuds connection status.")
    _add_action(s_aud, "earbuds", "Detect paired/connected Bluetooth earbuds and endpoints.")
    p_am = _add_action(s_aud, "mode", "Switch between 'system' and 'earbuds' mode.")
    p_am.add_argument("mode", choices=["system", "earbuds"])
    p_am.add_argument("--device", default="", help="Optional target Bluetooth earbuds name.")
    p_tm = _add_action(s_aud, "test-mic", "Record a 1s sample and report mic RMS/peak.")
    p_tm.add_argument("--device", default="", help="Optional mic index or name.")
    p_ts = _add_action(s_aud, "test-speaker", "Play a gentle test chime on the chosen speaker.")
    p_ts.add_argument("--device", default="", help="Optional speaker index or name.")
    _add_action(
        s_aud,
        "connect-mic",
        "Activate Windows Hands-Free earbuds mic (HFP) and rescan audio devices.",
    )
    p_emm = _add_action(
        s_aud,
        "mic-mode",
        "Switch earbuds listening mode ('always_on' or 'push_to_talk').",
    )
    p_emm.add_argument("mic_mode", choices=["always_on", "push_to_talk"])
    _add_action(s_aud, "ptt", "Trigger one earbuds tap-to-talk listening turn.")

    return registered


def build_repl_parser() -> BufferedArgumentParser:
    """Construct standalone interactive parser accepting `<group> ...` commands."""
    parser = BufferedArgumentParser(prog="jarvis>", add_help=True)
    parent = build_control_global_parent()
    subs = parser.add_subparsers(dest="command", required=True)
    register_control_subparsers(subs, parser_cls=BufferedArgumentParser, parents=[parent])
    return parser
