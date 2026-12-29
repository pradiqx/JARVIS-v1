"""Security guardrails, audit logs, secrets/onboarding, and memory CLI handlers."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from jarvis.cli.formatters import render_kv, render_table, strip_ansi
from jarvis.cli.handlers._base import DispatcherMixinBase
from jarvis.cli.prompts import prompt_secret


class SecurityMemoryHandlersMixin(DispatcherMixinBase):
    """Handles `security`, `audit`, `secrets`, and `memory` command groups."""

    async def _cmd_security(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "guardrails":
            res = await self._client.get_guardrails()
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("Allowed Roots", d.get("allowed_roots")),
                        ("Blocked Paths", d.get("blocked_paths")),
                        ("Blocked Shell Regex", d.get("blocked_shell_patterns")),
                        ("Tier Overrides", d.get("tool_tier_overrides")),
                        ("Offline Allowlist", d.get("offline_allowlist")),
                    ],
                    title="SECURITY GUARDRAILS",
                ),
            )
            return
        if act in {"allow-root", "block-path", "block-shell"}:
            field_map = {
                "allow-root": ("allowed_roots", "path"),
                "block-path": ("blocked_paths", "path"),
                "block-shell": ("blocked_shell_patterns", "pattern"),
            }
            list_key, attr = field_map[act]
            cur = await self._client.get_guardrails()
            items = list(cur.get(list_key) or [])
            target_val = str(getattr(ns, attr))
            if ns.op == "add":
                if target_val not in items:
                    items.append(target_val)
            else:
                items = [x for x in items if x != target_val]
            res = await self._client.save_guardrails({list_key: items, "persist": True})
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [(list_key, d.get(list_key)), ("Saved", d.get("saved"))],
                    title="GUARDRAILS UPDATED",
                ),
            )
            return
        if act == "tiers":
            q = " ".join(ns.query).strip()
            res = await self._client.get_tools(q=q)
            tools = list(res.get("tools") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Tool", "Default", "Override", "Effective"],
                    [
                        [
                            t.get("name"),
                            t.get("default_tier"),
                            t.get("override_tier"),
                            t.get("effective_tier"),
                        ]
                        for t in tools
                    ],
                    title="TOOL RISK TIERS",
                ),
            )
            return
        if act == "tier":
            res = await self._client.set_tool_tier(ns.tool_name, ns.tier)
            self._emit(ns, res, lambda d: f"Tool '{d.get('tool_name')}' -> {d.get('applied')}")
            return
        if act == "reset-tiers":
            res = await self._client.set_tool_tier(reset_all=True)
            self._emit(ns, res, lambda _d: "All custom tool risk tier overrides reset to defaults.")
            return
        if act == "preset":
            res = await self._client.patch_settings(
                {"web": {"safety_preset": ns.preset}, "save_defaults": True}
            )
            self._emit(
                ns, res, lambda d: f"Safety preset '{ns.preset}' applied (saved={d.get('saved')})."
            )

    async def _cmd_audit(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_audit(
                q=ns.q,
                tier="" if ns.tier == "all" else ns.tier,
                decision="" if ns.decision == "all" else ns.decision,
                limit=ns.limit,
            )
            rows = list(res.get("entries") or res.get("items") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Tier", "Tool", "Decision", "Channel", "Duration", "Outcome"],
                    [
                        [
                            r.get("id"),
                            r.get("risk_tier"),
                            r.get("tool_name"),
                            r.get("decision"),
                            r.get("channel"),
                            f"{r.get('duration_ms', 0)}ms",
                            r.get("outcome"),
                        ]
                        for r in rows
                    ],
                    title=f"AUDIT LOG ({len(rows)})",
                ),
            )
            return
        if act == "stats":
            res = await self._client.get_audit_stats()
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="AUDIT STATS"))
            return
        if act == "export":
            raw = await self._client.export_audit_bytes(ns.fmt)
            if ns.out_path:
                out = Path(ns.out_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(out.write_bytes, raw)
                self._emit(
                    ns,
                    {"exported": str(out), "bytes": len(raw), "format": ns.fmt},
                    lambda d: (
                        f"Audit log exported to {d['exported']} "
                        f"({d['bytes']} bytes, {d['format']})."
                    ),
                )
            else:
                text = raw.decode("utf-8", errors="replace")
                self._printer(strip_ansi(text))

    async def _cmd_secrets(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            settings_data, ws, ob = await asyncio.gather(
                self._client.get_settings(),
                self._client.get_workspace_status(),
                self._client.get_onboarding(),
            )
            combined = {"settings_keys": settings_data, "workspace": ws, "onboarding": ob}
            self._emit(
                ns,
                combined,
                lambda _d: render_kv(
                    [
                        ("Gemini Key Set", settings_data.get("has_gemini_api_key")),
                        ("Gemini Source", settings_data.get("gemini_key_source")),
                        ("Workspace Enabled", ws.get("enabled")),
                        ("Workspace Configured", ws.get("configured")),
                        ("Auth Method", ws.get("auth_method")),
                        ("Account Email", ws.get("email") or ws.get("gmail_address")),
                        ("Onboarding Done", ob.get("completed")),
                    ],
                    title="SECRETS & ONBOARDING STATUS",
                ),
            )
            return
        if act == "set-gemini":
            key_val = prompt_secret(
                "Enter GEMINI_API_KEY",
                from_stdin=ns.from_stdin,
                input_fn=self._input_fn if ns.from_stdin else None,
            )
            if not key_val:
                raise ValueError("Empty API key aborted.")
            res = await self._client.set_gemini_key(key_val)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GEMINI API KEY SAVED"))
            return
        if act == "delete-gemini":
            res = await self._client.delete_gemini_key()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GEMINI API KEY DELETED")
            )
            return
        if act == "set-gmail":
            email = ns.email.strip()
            if not email:
                email = self._input_fn("Gmail address: ").strip()
            app_pw = prompt_secret(
                "Gmail 16-char App Password",
                from_stdin=ns.from_stdin,
                input_fn=self._input_fn if ns.from_stdin else None,
            )
            if not email or not app_pw:
                raise ValueError("Both Gmail address and App Password are required.")
            res = await self._client.gallery_action(
                "google_workspace",
                "secrets",
                values={"GMAIL_ADDRESS": email, "GMAIL_APP_PASSWORD": app_pw},
                enable=True,
            )
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GMAIL APP PASSWORD SAVED")
            )
            return
        if act == "oauth-google":
            secret_vals: dict[str, str] = {}
            if ns.client_id:
                secret_vals["GOOGLE_OAUTH_CLIENT_ID"] = ns.client_id
            if ns.client_secret_stdin:
                csec = prompt_secret("Google OAuth Client Secret", from_stdin=True)
                if csec:
                    secret_vals["GOOGLE_OAUTH_CLIENT_SECRET"] = csec
            if secret_vals:
                await self._client.gallery_action(
                    "google_workspace", "secrets", values=secret_vals, enable=False
                )
            res = await self._client.gallery_action(
                "google_workspace",
                "google_oauth",
                client_id=ns.client_id or None,
                open_browser=not ns.no_browser,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE OAUTH2"))
            return
        if act == "disconnect-google":
            res = await self._client.gallery_action("google_workspace", "google_disconnect")
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE WORKSPACE DISCONNECTED")
            )
            return
        if act == "onboarding-status":
            res = await self._client.get_onboarding()
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING STATUS"))
            return
        if act == "onboarding-shortcuts":
            res = await self._client.onboarding_action(
                "shortcuts",
                desktop=not ns.no_desktop,
                start_menu=not ns.no_start_menu,
                start_sleeping=ns.start_sleeping,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING SHORTCUTS"))
            return
        if act == "onboarding-autostart":
            res = await self._client.onboarding_action("autostart", enabled=ns.state == "on")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING AUTOSTART"))
            return
        if act == "onboarding-complete":
            res = await self._client.onboarding_action("complete")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING COMPLETED"))

    async def _cmd_memory(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "search", "history"}:
            q = " ".join(ns.query) if act == "search" else ""
            res = await self._client.get_memory(q=q)
            if act == "history":
                hist = list(res.get("history") or [])
                self._emit(
                    ns,
                    {"history": hist},
                    lambda _d: render_table(
                        ["Hist ID", "Key", "Old Value", "New Value", "Changed At"],
                        [
                            [
                                h.get("id"),
                                h.get("key"),
                                h.get("previous_value"),
                                h.get("new_value"),
                                h.get("changed_at_utc"),
                            ]
                            for h in hist
                        ],
                        title="FACT VERSION HISTORY",
                    ),
                )
            else:
                items = list(res.get("items") or [])
                self._emit(
                    ns,
                    res,
                    lambda _d: render_table(
                        ["ID", "Kind", "Category", "Title", "Content"],
                        [
                            [
                                i.get("id"),
                                i.get("kind"),
                                i.get("category"),
                                i.get("title"),
                                i.get("content"),
                            ]
                            for i in items
                        ],
                        title=f"MEMORY (incognito={res.get('incognito')})",
                    ),
                )
            return
        if act == "remember":
            res = await self._client.upsert_memory_fact(
                ns.key, " ".join(ns.value), category=ns.category
            )
            self._emit(
                ns, res, lambda d: render_kv(list((d.get("fact") or d).items()), title="FACT SAVED")
            )
            return
        if act == "forget":
            target = " ".join(ns.target).strip()
            if target.isdigit():
                res = await self._client.delete_memory_item(int(target), kind=ns.kind)
            else:
                res = await self._client.execute_tool("forget_memory", {"query": target})
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="MEMORY FORGET"))
            return
        if act == "incognito":
            mode = ns.mode
            if mode == "toggle":
                res = await self._client.session_action("incognito")
            else:
                res = await self._client.session_action("incognito", enabled=mode == "on")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="INCOGNITO MODE"))
            return
        if act == "consolidate":
            res = await self._client.memory_action("consolidate")
        elif act == "revert":
            res = await self._client.memory_action("revert", history_id=ns.history_id)
        elif act == "export":
            res = await self._client.memory_action(
                "export", **({"path": ns.path} if ns.path else {})
            )
        else:
            res = await self._client.memory_action("import", path=ns.path)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"MEMORY {act.upper()}"))
