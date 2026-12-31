"""Security, Memory, Secrets, Onboarding, Schedules, RAG, Telemetry, and Logs slots."""

from __future__ import annotations

import asyncio
import csv
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore, QtWidgets

from jarvis.config.settings import save_user_settings
from jarvis.native_app._collectors import (
    build_action_tier_groups,
    classify_tool_category,
    collect_telemetry_sync,
    format_audit_rows,
    format_memory_fact_rows,
    format_memory_history_rows,
    format_onboarding_rows,
    format_rag_doc_rows,
    format_rag_match_rows,
    format_workflow_rows,
    format_workflow_run_rows,
    format_workflow_template_rows,
    read_tail_logs_sync,
)
from jarvis.onboarding.desktop import DesktopOnboardingService
from jarvis.security.dpapi_secrets import DPAPISecretStore
from jarvis.security.presets import apply_safety_preset_for_manager
from jarvis.workflows.config import (
    WorkflowDefinition,
    WorkflowStepSpec,
    WorkflowTriggerSpec,
    slugify_workflow_id,
)

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager


class _BridgeSecuritySchedulesMixin:
    """Tab 5 (Security & Memory) and Tab 6 (Schedules & Health) QML slots."""

    # ------------------------------------------------------------------
    # Tab 5: Security, Guardrails, Memory, Secrets & Onboarding Slots
    # ------------------------------------------------------------------

    @QtCore.Slot()
    def refreshSecurityAndMemory(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        guardrails = mgr.policy_engine.get_guardrails()
        self._allowed_roots_model.set_items(
            [{"path": p, "itemIdx": i} for i, p in enumerate(guardrails.get("allowed_roots", []))]
        )
        self._blocked_paths_model.set_items(
            [{"path": p, "itemIdx": i} for i, p in enumerate(guardrails.get("blocked_paths", []))]
        )
        self._blocked_shell_model.set_items(
            [
                {"pattern": p, "itemIdx": i}
                for i, p in enumerate(guardrails.get("blocked_shell_patterns", []))
            ]
        )

        store = DPAPISecretStore(mgr.settings.secrets_dpapi_path)
        self._secrets_model.set_items(
            [
                {"key": k, "sourceLabel": "Encrypted locally with Windows DPAPI"}
                for k in store.list_keys()
            ]
        )

        svc = DesktopOnboardingService(mgr.settings)
        self._autostart_enabled = svc.is_autostart_enabled()
        self._safety_preset = str(mgr.settings.web.safety_preset)
        self._refresh_action_tiers_only()
        self.refreshOnboardingChecks()
        self._refresh_memory_only()
        self._refresh_audit_only()
        self.securityMemoryChanged.emit()

    def _refresh_action_tiers_only(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        groups, custom_count, summary = build_action_tier_groups(
            mgr.tool_registry.list_tools(),
            mgr.policy_engine,
            query=self._action_tier_query,
            tier_filter=self._action_tier_filter,
        )
        self._action_tier_groups = groups
        self._custom_tier_override_count = custom_count
        self._action_tier_summary = summary
        self.securityMemoryChanged.emit()

    def _refresh_memory_only(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        facts, episodes = mgr.memory_manager.list_overview(max_facts=80, max_episodes=30)
        history = mgr.memory_manager.list_fact_history(limit=40)
        self._memory_facts_model.set_items(format_memory_fact_rows(facts))
        self._memory_history_model.set_items(format_memory_history_rows(history))
        self._memory_count_summary = f"{len(facts)} saved facts · {len(episodes)} session summaries"
        self.securityMemoryChanged.emit()

    def _refresh_audit_only(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        entries = mgr.audit_logger.search(limit=80)
        counts = mgr.audit_logger.summary_counts()
        series = mgr.audit_logger.telemetry_series(days=1)
        hourly_raw = series.get("hourly_24h") or []
        self._hourly_audit_counts = [
            int(row.get("allowed", 0)) + int(row.get("denied", 0)) for row in hourly_raw[:24]
        ]
        while len(self._hourly_audit_counts) < 24:
            self._hourly_audit_counts.append(0)
        self._audit_model.set_items(format_audit_rows(entries))
        total = counts.get("total", len(entries))
        denied = counts.get("denied", 0)
        self._audit_summary_text = f"{total} total events · {denied} blocked/denied"
        self.securityMemoryChanged.emit()

    @QtCore.Slot(str)
    def applySafetyPreset(self: Any, preset: str) -> None:
        if preset not in {"strict", "balanced", "autonomous"}:
            return

        async def _op(mgr: SessionManager) -> None:
            await apply_safety_preset_for_manager(mgr, preset)
            save_user_settings(mgr.settings)

        def _ok(_res: Any) -> None:
            self._safety_preset = preset
            self._vision_enabled = bool(
                self._manager.vision_controller.enabled if self._manager else False
            )
            self.visionChanged.emit()
            self.refreshSecurityAndMemory()
            self.refreshExtensions()
            label = {"strict": "Cautious", "balanced": "Balanced", "autonomous": "Autonomous"}[
                preset
            ]
            suffix = (
                f" ({self._custom_tier_override_count} custom kept)"
                if self._custom_tier_override_count > 0
                else ""
            )
            self._set_banner(f"Applied '{label}' safety preset{suffix}.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Safety preset update failed")

    @QtCore.Slot(str, int, bool)
    def saveSecurityGuardrails(
        self: Any, default_mcp_tier: str, timeout_s: int, require_vision_opt_in: bool
    ) -> None:
        mgr = self._manager
        if mgr is None:
            return
        tier = (
            default_mcp_tier if default_mcp_tier in {"safe", "confirm", "restricted"} else "confirm"
        )
        clamped_timeout = max(10, min(120, int(timeout_s)))
        mgr.settings.security.default_external_mcp_tier = tier  # type: ignore[assignment]
        mgr.settings.security.confirmation_timeout_seconds = clamped_timeout
        mgr.settings.security.screen_vision_opt_in_required = bool(require_vision_opt_in)
        mgr.confirmation_broker._timeout_seconds = clamped_timeout
        save_user_settings(mgr.settings)
        self.securityMemoryChanged.emit()
        self._set_banner("Saved security guardrails.", "success")

    @QtCore.Slot()
    def addAllowedRootNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen = QtWidgets.QFileDialog.getExistingDirectory(None, "Add Allowed Workspace Folder")
        if chosen:
            self.addAllowedRoot(chosen)

    @QtCore.Slot()
    def allowUserHomeRoot(self: Any) -> None:
        self.addAllowedRoot(str(Path.home()))

    @QtCore.Slot(str)
    def addAllowedRoot(self: Any, path_str: str) -> None:
        mgr = self._manager
        clean = path_str.strip()
        if mgr is None or not clean:
            return
        roots = list(mgr.policy_engine.get_guardrails().get("allowed_roots", []))
        if clean not in roots:
            roots.append(clean)
            mgr.update_security_guardrails(allowed_roots=roots)
            save_user_settings(mgr.settings)
            self.refreshSecurityAndMemory()
            self._set_banner(f"Allowed folder: {clean}", "success")

    @QtCore.Slot(str)
    def removeAllowedRoot(self: Any, path_str: str) -> None:
        mgr = self._manager
        if mgr is None:
            return
        roots = [
            p for p in mgr.policy_engine.get_guardrails().get("allowed_roots", []) if p != path_str
        ]
        mgr.update_security_guardrails(allowed_roots=roots)
        save_user_settings(mgr.settings)
        self.refreshSecurityAndMemory()

    @QtCore.Slot(str)
    def addBlockedPath(self: Any, path_str: str) -> None:
        mgr = self._manager
        clean = path_str.strip()
        if mgr is None or not clean:
            return
        items = list(mgr.policy_engine.get_guardrails().get("blocked_paths", []))
        if clean not in items:
            items.append(clean)
            mgr.update_security_guardrails(blocked_paths=items)
            save_user_settings(mgr.settings)
            self.refreshSecurityAndMemory()

    @QtCore.Slot(str)
    def removeBlockedPath(self: Any, path_str: str) -> None:
        mgr = self._manager
        if mgr is None:
            return
        items = [
            p for p in mgr.policy_engine.get_guardrails().get("blocked_paths", []) if p != path_str
        ]
        mgr.update_security_guardrails(blocked_paths=items)
        save_user_settings(mgr.settings)
        self.refreshSecurityAndMemory()

    @QtCore.Slot(str)
    def addBlockedShellPattern(self: Any, pattern: str) -> None:
        mgr = self._manager
        clean = pattern.strip()
        if mgr is None or not clean:
            return
        items = list(mgr.policy_engine.get_guardrails().get("blocked_shell_patterns", []))
        if clean not in items:
            items.append(clean)
            mgr.update_security_guardrails(blocked_shell_patterns=items)
            save_user_settings(mgr.settings)
            self.refreshSecurityAndMemory()

    @QtCore.Slot(str)
    def removeBlockedShellPattern(self: Any, pattern: str) -> None:
        mgr = self._manager
        if mgr is None:
            return
        items = [
            p
            for p in mgr.policy_engine.get_guardrails().get("blocked_shell_patterns", [])
            if p != pattern
        ]
        mgr.update_security_guardrails(blocked_shell_patterns=items)
        save_user_settings(mgr.settings)
        self.refreshSecurityAndMemory()

    @QtCore.Slot(str, str)
    def setActionTierFilter(self: Any, query: str, tier_filter: str) -> None:
        self._action_tier_query = str(query or "")
        cleaned = str(tier_filter or "all").strip().lower()
        self._action_tier_filter = (
            cleaned
            if cleaned in {"all", "safe", "confirm", "restricted", "disabled", "custom"}
            else "all"
        )
        self._refresh_action_tiers_only()

    @QtCore.Slot(str, str)
    def setToolTierOverride(self: Any, tool_name: str, tier: str) -> None:
        clean_name = tool_name.strip()
        raw_tier = tier.strip().lower()

        async def _op(mgr: SessionManager) -> str | None:
            val = raw_tier or None
            applied = await mgr.set_tool_risk_tier(clean_name, val)
            save_user_settings(mgr.settings)
            return applied

        def _ok(applied: str | None) -> None:
            self.refreshExtensions()
            label_map = {
                "safe": "Tier 1",
                "confirm": "Tier 2",
                "restricted": "Tier 3",
                "disabled": "Off",
            }
            lbl = label_map.get(applied, "preset default") if applied else "preset default"
            self._set_banner(f"{clean_name} -> {lbl}", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Tool tier update failed")

    @QtCore.Slot(str, str)
    def setCategoryToolTier(self: Any, category: str, tier: str) -> None:
        target_cat = category.strip()
        raw_tier = tier.strip().lower()

        async def _op(mgr: SessionManager) -> int:
            names = [
                t.name
                for t in mgr.tool_registry.list_tools()
                if classify_tool_category(t) == target_cat
            ]
            if not names:
                return 0
            val = None if raw_tier in {"", "default"} else raw_tier
            changed = await mgr.set_tool_risk_tiers_bulk(names, val)
            save_user_settings(mgr.settings)
            return changed

        def _ok(changed: int) -> None:
            self.refreshExtensions()
            label_map = {
                "safe": "Tier 1",
                "confirm": "Tier 2",
                "restricted": "Tier 3",
                "disabled": "Off",
            }
            lbl = label_map.get(raw_tier, "preset default")
            self._set_banner(f"{target_cat} -> {lbl} ({changed} updated)", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Category tier update failed")

    @QtCore.Slot()
    def resetAllToolTiers(self: Any) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.reset_tool_risk_tiers()
            save_user_settings(mgr.settings)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()
            self._set_banner("Reset custom overrides back to active preset baselines.", "info")

        self._run_bg(_op, on_success=_ok, error_prefix="Reset failed")

    @QtCore.Slot()
    def runPanicPrivacyLockdown(self: Any) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await mgr.panic_privacy_lockdown()

        def _ok(res: dict[str, Any]) -> None:
            self._vision_enabled = False
            self._muted = True
            self.visionChanged.emit()
            self.mutedChanged.emit()
            self.refreshSecurityAndMemory()
            self._set_banner(
                f"Privacy Stop active ({res.get('status', 'locked')}). Mic muted & vision off.",
                "warn",
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Privacy lockdown failed")

    @QtCore.Slot(str)
    def searchMemory(self: Any, query: str) -> None:
        q = query.strip()
        if not q:
            self._memory_search_model.set_items([])
            return

        async def _op(mgr: SessionManager) -> list[dict[str, Any]]:
            matches = await mgr.memory_manager.recall(q, limit=25, include_turns=True)
            return [
                {
                    "recordId": int(m.record_id),
                    "sourceType": str(m.source_type),
                    "text": str(m.text),
                    "score": f"{m.score:.3f}",
                    "timestamp": str(m.timestamp_utc[:19].replace("T", " ")),
                }
                for m in matches
            ]

        self._run_bg(
            _op,
            on_success=lambda rows: self._memory_search_model.set_items(rows),
            error_prefix="Memory search failed",
        )

    @QtCore.Slot(str, str, str)
    def rememberFact(self: Any, category: str, key: str, value: str) -> None:
        k = key.strip()
        v = value.strip()
        if not k or not v:
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.memory_manager.remember_fact(
                key=k, value=v, category=category.strip() or "preference", source="native_app"
            )

        def _ok(_res: Any) -> None:
            self.formCleared.emit("fact_form")
            self._refresh_memory_only()
            self._set_banner(f"Saved memory fact '{k}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Save memory fact failed")

    @QtCore.Slot(int)
    def forgetFact(self: Any, fact_id: int) -> None:
        target_id = int(fact_id)
        snap_cat = "preference"
        snap_key = ""
        snap_val = ""
        if self._manager is not None:
            for row in self._memory_facts_model.items():
                if int(row.get("itemId", -1)) == target_id:
                    snap_cat = str(row.get("category") or "preference")
                    snap_key = str(row.get("key") or "")
                    snap_val = str(row.get("value") or "")
                    break

        async def _op(mgr: SessionManager) -> None:
            await mgr.memory_manager.forget(memory_id=target_id, kind="profile")

        def _ok(_res: Any) -> None:
            self._refresh_memory_only()
            if snap_key and snap_val:
                def _undo() -> None:
                    self.rememberFact(snap_cat, snap_key, snap_val)

                self._register_undo_toast(f"Removed '{snap_key}'.", _undo)
            else:
                self._set_banner("Removed memory fact.", "info")

        self._run_bg(_op, on_success=_ok, error_prefix="Delete fact failed")

    @QtCore.Slot(int)
    def revertFactHistory(self: Any, history_id: int) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.memory_manager.revert_fact_history(int(history_id))

        def _ok(_res: Any) -> None:
            self._refresh_memory_only()
            self._set_banner("Restored previous memory value.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Revert memory failed")

    @QtCore.Slot()
    def consolidateMemory(self: Any) -> None:
        async def _op(mgr: SessionManager) -> Any:
            return await mgr.memory_manager.consolidate_session()

        def _ok(_res: Any) -> None:
            self._refresh_memory_only()
            self._set_banner("Memory consolidation completed.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Memory consolidation failed")

    @QtCore.Slot()
    def exportMemoryBackupNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
            None,
            "Export JARVIS Memory Backup",
            str(Path.home() / "Documents" / "jarvis_memory_backup.json"),
            "JSON (*.json)",
        )
        if not chosen:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await mgr.memory_manager.export_backup(Path(chosen))

        def _ok(res: dict[str, Any]) -> None:
            self._set_banner(f"Exported {res.get('facts', 0)} fact(s) to backup JSON.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Memory export failed")

    @QtCore.Slot()
    def importMemoryBackupNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            None,
            "Import JARVIS Memory Backup",
            str(Path.home() / "Documents"),
            "JSON (*.json)",
        )
        if not chosen:
            return

        async def _op(mgr: SessionManager) -> dict[str, int]:
            return await mgr.memory_manager.import_backup(Path(chosen))

        def _ok(res: dict[str, int]) -> None:
            self._refresh_memory_only()
            self._set_banner(f"Imported {res.get('facts_imported', 0)} fact(s) safely.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Memory import failed")

    @QtCore.Slot(str, str, str)
    def searchAudit(self: Any, query: str, tier_filter: str, decision_filter: str) -> None:
        mgr = self._manager
        if mgr is None:
            return
        rows = mgr.audit_logger.search(
            query=query.strip() or None,
            risk_tier=tier_filter.strip() or None,
            decision=decision_filter.strip() or None,
            limit=120,
        )
        self._audit_model.set_items(format_audit_rows(rows))

    @QtCore.Slot()
    def exportAuditCsvNative(self: Any) -> None:
        if self._manager is None or QtWidgets.QApplication.instance() is None:
            return
        chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
            None,
            "Export Security Audit CSV",
            str(Path.home() / "Documents" / "jarvis_audit_log.csv"),
            "CSV (*.csv)",
        )
        if not chosen:
            return

        async def _op(mgr: SessionManager) -> int:
            rows = await asyncio.to_thread(mgr.audit_logger.search, limit=1000)

            def _write() -> int:
                with Path(chosen).open("w", newline="", encoding="utf-8") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(
                        [
                            "id",
                            "timestamp",
                            "tool_name",
                            "risk_tier",
                            "decision",
                            "channel",
                            "outcome",
                            "duration_ms",
                            "args_json",
                        ]
                    )
                    for r in rows:
                        writer.writerow(
                            [
                                r.id,
                                r.timestamp,
                                r.tool_name,
                                r.risk_tier,
                                r.decision,
                                r.channel,
                                r.outcome,
                                r.duration_ms,
                                r.args_json,
                            ]
                        )
                return len(rows)

            return await asyncio.to_thread(_write)

        self._run_bg(
            _op,
            on_success=lambda cnt: self._set_banner(
                f"Exported {cnt} audit row(s) to CSV.", "success"
            ),
            error_prefix="Audit CSV export failed",
        )

    @QtCore.Slot(str, str)
    def saveDpapiSecret(self: Any, key: str, value: str) -> None:
        k = key.strip()
        v = value.strip()
        if not k or not v:
            self._set_banner("Enter both a secret key name and value.", "warn")
            return

        async def _op(mgr: SessionManager) -> None:
            store = DPAPISecretStore(mgr.settings.secrets_dpapi_path)
            await asyncio.to_thread(store.set_secret, k, v)

        def _ok(_res: Any) -> None:
            self.formCleared.emit("dpapi_secret")
            self.refreshSecurityAndMemory()
            self.refreshExtensions()
            self._set_banner(f"Encrypted and stored '{k}' with Windows DPAPI.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="DPAPI save failed")

    @QtCore.Slot(str)
    def deleteDpapiSecret(self: Any, key: str) -> None:
        k = key.strip()
        if not k:
            return

        async def _op(mgr: SessionManager) -> None:
            store = DPAPISecretStore(mgr.settings.secrets_dpapi_path)
            await asyncio.to_thread(store.delete_secret, k)

        def _ok(_res: Any) -> None:
            self.refreshSecurityAndMemory()
            self.refreshExtensions()
            self._set_banner(f"Removed DPAPI secret '{k}'.", "info")

        self._run_bg(_op, on_success=_ok, error_prefix="DPAPI delete failed")

    @QtCore.Slot()
    def refreshOnboardingChecks(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return

        async def _op(m: SessionManager) -> list[dict[str, str]]:
            svc = DesktopOnboardingService(m.settings)
            items = await asyncio.to_thread(svc.collect_preflight_checks)
            return format_onboarding_rows(items)

        self._run_bg(
            _op,
            on_success=lambda rows: self._onboarding_checks_model.set_items(rows),
            error_prefix="Onboarding preflight check failed",
            track_busy=False,
        )

    @QtCore.Slot()
    def installWindowsShortcuts(self: Any) -> None:
        async def _op(mgr: SessionManager) -> str:
            svc = DesktopOnboardingService(mgr.settings)
            res = await asyncio.to_thread(svc.install_shortcuts)
            return res.message

        def _ok(msg: str) -> None:
            self.refreshOnboardingChecks()
            self._set_banner(msg, "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Shortcut creation failed")

    @QtCore.Slot(bool)
    def toggleWindowsAutostart(self: Any, enabled: bool) -> None:
        mgr = self._manager
        if mgr is None:
            return
        svc = DesktopOnboardingService(mgr.settings)
        self._autostart_enabled = svc.set_autostart(bool(enabled))
        self.securityMemoryChanged.emit()
        self.refreshOnboardingChecks()
        self._set_banner(
            "Enabled sign-in autostart." if self._autostart_enabled else "Autostart turned off.",
            "success",
        )

    @QtCore.Slot(bool)
    def markOnboardingComplete(self: Any, done: bool = True) -> None:
        mgr = self._manager
        if mgr is None:
            return
        DesktopOnboardingService(mgr.settings).mark_completed(bool(done))
        self.securityMemoryChanged.emit()
        self._set_banner("Setup status updated.", "info")

    # ------------------------------------------------------------------
    # Tab 6: Schedules, RAG Knowledge Base, Telemetry & Logs Slots
    # ------------------------------------------------------------------

    @QtCore.Slot()
    def refreshSchedulesAndHealth(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        we = mgr.workflow_engine
        self._workflows_model.set_items(format_workflow_rows(we.list_workflows()))
        self._workflow_templates_model.set_items(format_workflow_template_rows(we.list_templates()))
        self._workflow_runs_model.set_items(format_workflow_run_rows(we.recent_runs(limit=40)))
        self._refresh_rag_only()
        self.refreshTelemetryOnly()
        self.refreshLogs("")

    def _refresh_rag_only(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        docs = mgr.rag_manager.list_documents(limit=200)
        stats = mgr.rag_manager.stats()
        self._rag_docs_model.set_items(format_rag_doc_rows(docs))
        self._rag_stats_text = (
            f"{stats.get('documents', 0)} documents · {stats.get('chunks', 0)} chunks"
        )
        self.schedulesHealthChanged.emit()

    @QtCore.Slot()
    def refreshTelemetryOnly(self: Any) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            data = await asyncio.to_thread(collect_telemetry_sync, mgr.settings)
            data["lastTurnTokens"] = int(getattr(mgr, "last_turn_tokens", 0))
            data["sessionTokens"] = int(getattr(mgr, "session_tokens", 0))
            return data

        def _ok(d: dict[str, Any]) -> None:
            self._cpu_percent = float(d["cpuPercent"])
            self._ram_percent = float(d["ramPercent"])
            self._cpu_history = [*self._cpu_history[-23:], round(self._cpu_percent)]
            self._ram_history = [*self._ram_history[-23:], round(self._ram_percent)]
            self._ram_used_gb = float(d["ramUsedGb"])
            self._ram_total_gb = float(d["ramTotalGb"])
            self._battery_percent = int(d["batteryPercent"])
            self._battery_plugged = bool(d["batteryPlugged"])
            self._uptime_text = str(d["uptimeText"])
            self._os_summary = str(d["osSummary"])
            self._ollama_reachable = bool(d["ollamaReachable"])
            self._ollama_model = str(d["ollamaModel"])
            self._gemini_key_status = str(d["geminiKeyStatus"])
            self._last_turn_tokens = int(d.get("lastTurnTokens", self._last_turn_tokens))
            self._session_tokens = int(d.get("sessionTokens", self._session_tokens))
            disks = d["disks"]
            disks_key = tuple(
                (
                    str(item["mount"]),
                    str(item["usedGb"]),
                    str(item["totalGb"]),
                    int(item["percent"]),
                )
                for item in disks
            )
            if disks_key != self._last_disks_key:
                self._last_disks_key = disks_key
                self._telemetry_disks_model.set_items(disks)
            self.schedulesHealthChanged.emit()

        if self._manager is not None and self._loop is not None:
            self._run_bg(
                _op, on_success=_ok, error_prefix="Telemetry update failed", track_busy=False
            )
        else:
            _ok(collect_telemetry_sync(self._settings))

    @QtCore.Slot(str)
    def installWorkflowTemplate(self: Any, template_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.workflow_engine.install_template(template_id, enabled=True)

        def _ok(_res: Any) -> None:
            self.refreshSchedulesAndHealth()
            self._set_banner("Installed starter routine.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Template install failed")

    @QtCore.Slot(str, bool)
    def toggleWorkflow(self: Any, wf_id: str, enabled: bool) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.workflow_engine.toggle_workflow(wf_id, bool(enabled))

        def _ok(_res: Any) -> None:
            self.refreshSchedulesAndHealth()

        self._run_bg(_op, on_success=_ok, error_prefix="Routine toggle failed")

    @QtCore.Slot(str)
    def runWorkflowNow(self: Any, wf_id: str) -> None:
        async def _op(mgr: SessionManager) -> Any:
            return await mgr.workflow_engine.run_now(wf_id)

        def _ok(_res: Any) -> None:
            self.refreshSchedulesAndHealth()
            self._set_banner("Routine finished running.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Routine execution failed")

    @QtCore.Slot(str)
    def removeWorkflow(self: Any, wf_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.workflow_engine.remove_workflow(wf_id)

        def _ok(_res: Any) -> None:
            self.refreshSchedulesAndHealth()

        self._run_bg(_op, on_success=_ok, error_prefix="Routine deletion failed")

    @QtCore.Slot(str, str, str, str, str, str, str)
    def createSimpleWorkflow(
        self: Any,
        name: str,
        trigger_type: str,
        schedule_value: str,
        tool_name: str,
        args_json: str,
        summary_prompt: str,
        notify_message: str,
    ) -> None:
        try:
            wf_id = slugify_workflow_id(name)
            tt = trigger_type.strip().lower() or "interval"
            if tt == "cron":
                trig = WorkflowTriggerSpec(type="cron", cron_expr=schedule_value.strip())
            elif tt == "one_shot":
                trig = WorkflowTriggerSpec(type="one_shot", run_at_iso=schedule_value.strip())
            elif tt == "voice_phrase":
                phrases = [p.strip() for p in schedule_value.split(",") if p.strip()]
                trig = WorkflowTriggerSpec(type="voice_phrase", voice_phrases=phrases)
            else:
                mins = max(1, int(float(schedule_value.strip() or "60")))
                trig = WorkflowTriggerSpec(type="interval", interval_seconds=mins * 60)

            steps: list[WorkflowStepSpec] = []
            if tool_name.strip():
                parsed_args = json.loads(args_json or "{}")
                steps.append(
                    WorkflowStepSpec(
                        kind="tool",
                        tool_name=tool_name.strip(),
                        args=parsed_args if isinstance(parsed_args, dict) else {},
                        save_as="step1",
                    )
                )
            if summary_prompt.strip():
                steps.append(
                    WorkflowStepSpec(
                        kind="ai_summarize", prompt=summary_prompt.strip(), save_as="summary"
                    )
                )
            if notify_message.strip() or not steps:
                steps.append(
                    WorkflowStepSpec(
                        kind="notify",
                        message=notify_message.strip() or f"Routine '{name}' finished.",
                        title=name.strip(),
                    )
                )

            wf = WorkflowDefinition(
                id=wf_id,
                name=name.strip(),
                enabled=True,
                trigger=trig,
                steps=steps,
            )
        except Exception as exc:
            self._set_banner(f"Invalid routine fields: {exc}", "error")
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.workflow_engine.add_or_update_workflow(wf)

        def _ok(_res: Any) -> None:
            self.refreshSchedulesAndHealth()
            self._set_banner(f"Created routine '{wf.name}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Routine creation failed")

    @QtCore.Slot()
    def indexRagFolderNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen = QtWidgets.QFileDialog.getExistingDirectory(None, "Select Folder to Index")
        if chosen:
            self.indexRagPath(chosen)

    @QtCore.Slot()
    def indexRagFileNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen, _ = QtWidgets.QFileDialog.getOpenFileName(
            None,
            "Select Document to Index",
            str(Path.home() / "Documents"),
            "Documents (*.pdf *.docx *.xlsx *.csv *.tsv *.md *.txt)",
        )
        if chosen:
            self.indexRagPath(chosen)

    @QtCore.Slot(str)
    def indexRagPath(self: Any, path_str: str) -> None:
        clean = path_str.strip()
        if not clean:
            return

        async def _op(mgr: SessionManager) -> Any:
            return await mgr.rag_manager.index_path(clean)

        def _ok(res: Any) -> None:
            self._refresh_rag_only()
            self._set_banner(
                f"Indexed {res.indexed_count} file(s) ({res.total_chunks} chunks).",
                "success",
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Knowledge indexing failed")

    @QtCore.Slot(bool)
    def reindexAllRag(self: Any, force: bool) -> None:
        async def _op(mgr: SessionManager) -> Any:
            return await mgr.rag_manager.reindex_all(force=bool(force))

        def _ok(res: Any) -> None:
            self._refresh_rag_only()
            self._set_banner(
                f"Reindexed {res.indexed_count} file(s) ({res.total_chunks} chunks).",
                "success",
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Reindex failed")

    @QtCore.Slot(int)
    def removeRagDoc(self: Any, doc_id: int) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.rag_manager.remove_document(int(doc_id))

        def _ok(_res: Any) -> None:
            self._refresh_rag_only()

        self._run_bg(_op, on_success=_ok, error_prefix="Remove document failed")

    @QtCore.Slot(str)
    def searchRag(self: Any, query: str) -> None:
        q = query.strip()
        if not q:
            self._rag_matches_model.set_items([])
            return

        async def _op(mgr: SessionManager) -> list[dict[str, Any]]:
            matches = await mgr.rag_manager.search(q, limit=12)
            return format_rag_match_rows(matches)

        self._run_bg(
            _op,
            on_success=lambda rows: self._rag_matches_model.set_items(rows),
            error_prefix="Knowledge search failed",
        )

    @QtCore.Slot(bool)
    def setRagAutoInject(self: Any, enabled: bool) -> None:
        mgr = self._manager
        if mgr is None:
            return
        mgr.settings.rag.auto_inject_context = bool(enabled)
        save_user_settings(mgr.settings)
        self.schedulesHealthChanged.emit()

    @QtCore.Slot(str)
    def refreshLogs(self: Any, query: str) -> None:
        async def _op(mgr: SessionManager) -> list[dict[str, str]]:
            return await asyncio.to_thread(read_tail_logs_sync, mgr.settings, query=query)

        if self._manager is not None and self._loop is not None:
            self._run_bg(
                _op,
                on_success=lambda rows: self._logs_model.set_items(rows),
                error_prefix="Log refresh failed",
                track_busy=False,
            )
        else:
            self._logs_model.set_items(read_tail_logs_sync(self._settings, query=query))

    @QtCore.Slot()
    def runEnvDiagnostics(self: Any) -> None:
        async def _op(mgr: SessionManager) -> str:
            svc = DesktopOnboardingService(mgr.settings)
            items = await asyncio.to_thread(svc.collect_preflight_checks)
            return " | ".join(f"{c.title}: {c.status.upper()} ({c.detail})" for c in items)

        def _ok(summary: str) -> None:
            self._env_check_summary = summary
            self.schedulesHealthChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Diagnostics check failed")
