import React, { useCallback, useEffect, useState } from "react";
import { Check, Download, Plus, RotateCcw, Search, Shield, X } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow, SafetyPreset, ToolCatalogEntry } from "../types";
import { HourlyChart24h, spawnBurst } from "../components/HudWidgets";
import { hudSfx } from "../utils/hudSfx";

interface ApprovalsViewProps {
  mobile?: boolean;
}

const STRICT_BLOCK_AUTO = new Set([
  "power_control",
  "set_screen_vision",
  "run_powershell",
  "delete_file",
]);

const RELEVANT_EVENTS = new Set(["confirm_req", "confirm_resp", "tool_res", "snapshot"]);

export const ApprovalsView: React.FC<ApprovalsViewProps> = () => {
  const {
    snapshot,
    auditStats,
    resolveConfirmation,
    setSafetyPreset,
    refreshAuditStats,
    pushToast,
    lastEventCounter,
    lastEventType,
  } = useJarvis();

  const [mode, setMode] = useState<"queue" | "permissions">("queue");
  const [selectedReqId, setSelectedReqId] = useState<string>("");
  const [exitingRows, setExitingRows] = useState<Record<string, "approve" | "deny">>({});
  const [tools, setTools] = useState<ToolCatalogEntry[]>([]);
  const [tierQuery, setTierQuery] = useState("");
  const [auditEntries, setAuditEntries] = useState<AuditRow[]>([]);
  const [auditQuery, setAuditQuery] = useState("");
  const [auditTier, setAuditTier] = useState("all");
  const [allowedRoots, setAllowedRoots] = useState<string[]>([]);
  const [newRootDraft, setNewRootDraft] = useState("");

  const pending = snapshot.pending_confirmations ?? [];
  const selected = pending.find((p) => p.request_id === selectedReqId) ?? pending[0] ?? null;

  const loadSecurityData = useCallback(async () => {
    try {
      const [toolsRes, guardRes, audRes] = await Promise.all([
        api<{ tools: ToolCatalogEntry[] }>("/api/tools"),
        api<{ allowed_roots: string[]; blocked_paths: string[] }>("/api/security/guardrails"),
        api<{ entries: AuditRow[] }>(
          `/api/audit?q=${encodeURIComponent(auditQuery)}&tier=${encodeURIComponent(auditTier)}&limit=100`
        ),
      ]);
      setTools(toolsRes.tools ?? []);
      setAllowedRoots(guardRes.allowed_roots ?? []);
      setAuditEntries(audRes.entries ?? []);
    } catch {
      /* ignore transient fetch failure */
    }
  }, [auditQuery, auditTier]);

  useEffect(() => {
    void loadSecurityData();
    void refreshAuditStats();
  }, [loadSecurityData, refreshAuditStats]);

  useEffect(() => {
    if (lastEventCounter > 0 && RELEVANT_EVENTS.has(lastEventType)) {
      void loadSecurityData();
      void refreshAuditStats();
    }
  }, [lastEventCounter, lastEventType, loadSecurityData, refreshAuditStats]);

  const setToolTier = async (toolName: string, tier: string) => {
    try {
      await api("/api/security/tool-tier", {
        method: "POST",
        body: { tool_name: toolName, tier },
      });
      await loadSecurityData();
      pushToast(`Updated ${toolName} to ${tier}`, "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed updating permission", "error");
    }
  };

  const decideWithFx = (
    reqId: string,
    approved: boolean,
    x: number,
    y: number
  ) => {
    if (exitingRows[reqId]) return;
    setExitingRows((prev) => ({ ...prev, [reqId]: approved ? "approve" : "deny" }));
    spawnBurst(x, y, approved ? "var(--signal-hi)" : "var(--alert)");
    if (approved) hudSfx.approveChord();
    else hudSfx.denyPulse();
    window.setTimeout(
      () => {
        void resolveConfirmation(reqId, approved).then((ok) => {
          if (!ok) {
            setExitingRows((prev) => {
              const next = { ...prev };
              delete next[reqId];
              return next;
            });
          }
        });
      },
      approved ? 220 : 340
    );
  };

  const hasAuditFilter = Boolean(auditQuery.trim()) || auditTier !== "all";
  const showAuditChart = auditStats.counts.total > 0;
  const showAuditLog = auditEntries.length > 0 || hasAuditFilter;

  return (
    <div className="space-y-4">
      <div className="tab-bar inline-flex gap-1">
        <button
          type="button"
          className={`tab-item inline-flex items-center gap-1.5 ${mode === "queue" ? "active" : ""}`}
          onClick={() => setMode("queue")}
        >
          Queue
          {pending.length > 0 && <span className="badge warn tabular">{pending.length}</span>}
        </button>
        <button
          type="button"
          className={`tab-item ${mode === "permissions" ? "active" : ""}`}
          onClick={() => setMode("permissions")}
        >
          Permissions
        </button>
      </div>

      {mode === "queue" ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <section className="card space-y-3 p-4 lg:col-span-7">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[var(--text)]">Queue</h2>
              {pending.length > 0 && (
                <span className="badge warn tabular">{pending.length} pending</span>
              )}
            </div>

            {pending.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[var(--line)] px-4 py-8 text-center text-xs text-[var(--muted)]">
                No pending approvals.
              </div>
            ) : (
              <div className="space-y-2">
                {pending.map((req) => {
                  const isSel = selected?.request_id === req.request_id;
                  const isHigh = req.risk_tier === "restricted";
                  const exitState = exitingRows[req.request_id];
                  return (
                    <div
                      key={req.request_id}
                      onClick={() => setSelectedReqId(req.request_id)}
                      style={
                        exitState === "approve"
                          ? { animation: "hud-approve-exit 0.3s var(--arrive) forwards" }
                          : exitState === "deny"
                          ? { animation: "hud-deny-exit 0.46s var(--arrive) forwards" }
                          : undefined
                      }
                      className={`hud-kc flex cursor-pointer flex-wrap items-center justify-between gap-3 ${
                        isSel
                          ? "border-[var(--signal)] bg-[color-mix(in_srgb,var(--warn)_9%,var(--glass))]"
                          : "is-blocked"
                      }`}
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`badge ${isHigh ? "error hud-risk-pulse" : "warn"}`}>
                            {isHigh ? "HIGH RISK" : "CONFIRM"}
                          </span>
                          <span className="font-data text-xs font-medium text-[var(--text)]">
                            {req.tool_name}
                          </span>
                          {req.step && req.total_steps && (
                            <span className="font-data text-[10px] text-[var(--muted)]">
                              STEP {req.step}/{req.total_steps}
                            </span>
                          )}
                        </div>
                        <div className="truncate font-sans text-sm text-[var(--text)]">{req.summary}</div>
                      </div>
                      <div className="flex shrink-0 gap-1.5">
                        <button
                          type="button"
                          data-jarvis-id={`approval-deny-${req.request_id}`}
                          data-jarvis-label="Deny action"
                          data-jarvis-protected="true"
                          className="btn btn-danger hud-btn danger"
                          onClick={(e) => {
                            e.stopPropagation();
                            decideWithFx(req.request_id, false, e.clientX, e.clientY);
                          }}
                        >
                          DENY
                        </button>
                        <button
                          type="button"
                          data-jarvis-id={`approval-approve-${req.request_id}`}
                          data-jarvis-label="Approve action"
                          data-jarvis-protected="true"
                          className="btn btn-primary hud-btn primary"
                          onClick={(e) => {
                            e.stopPropagation();
                            decideWithFx(req.request_id, true, e.clientX, e.clientY);
                          }}
                        >
                          APPROVE
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card flex flex-col justify-between gap-4 p-4 lg:col-span-5">
            {selected ? (
              <>
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-[var(--text)]">Details</h2>
                    <span className="font-mono text-[11px] text-[var(--muted)]">
                      {selected.tool_name}
                    </span>
                  </div>
                  <p className="text-sm font-medium text-[var(--text)]">{selected.summary}</p>
                  {selected.warning_message && (
                    <div className="rounded-lg border border-[var(--alert)]/40 bg-[var(--bg-input)] p-2.5 text-xs text-[var(--alert)]">
                      {selected.warning_message}
                    </div>
                  )}
                  <div className="space-y-1.5 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-3 font-mono text-xs">
                    {Object.entries(selected.arguments ?? {}).map(([k, v]) => (
                      <div key={k} className="flex justify-between gap-3">
                        <span className="text-[var(--muted)]">{k}</span>
                        <span className="break-all text-right text-[var(--text)]">
                          {typeof v === "string" ? v : JSON.stringify(v)}
                        </span>
                      </div>
                    ))}
                    {Object.keys(selected.arguments ?? {}).length === 0 && (
                      <span className="text-[var(--muted)]">No parameters</span>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-3">
                  <button
                    type="button"
                    disabled={
                      STRICT_BLOCK_AUTO.has(selected.tool_name) ||
                      selected.risk_tier === "restricted"
                    }
                    title={
                      STRICT_BLOCK_AUTO.has(selected.tool_name) ||
                      selected.risk_tier === "restricted"
                        ? "Protected action cannot be auto-allowed"
                        : "Always allow this tool"
                    }
                    onClick={async (e) => {
                      await setToolTier(selected.tool_name, "safe");
                      spawnBurst(e.clientX, e.clientY, "var(--accent)");
                      void resolveConfirmation(selected.request_id, true);
                    }}
                    className="btn hud-btn"
                  >
                    <Shield className="h-3.5 w-3.5" />
                    Always Allow
                  </button>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      data-jarvis-id={`approval-detail-deny-${selected.request_id}`}
                      data-jarvis-label="Deny action"
                      data-jarvis-protected="true"
                      className="btn btn-danger hud-btn danger"
                      onClick={(e) => {
                        decideWithFx(selected.request_id, false, e.clientX, e.clientY);
                      }}
                    >
                      <X className="h-3.5 w-3.5" />
                      DENY
                    </button>
                    <button
                      type="button"
                      data-jarvis-id={`approval-detail-approve-${selected.request_id}`}
                      data-jarvis-label="Approve action"
                      data-jarvis-protected="true"
                      className="btn btn-primary hud-btn primary"
                      onClick={(e) => {
                        decideWithFx(selected.request_id, true, e.clientX, e.clientY);
                      }}
                    >
                      <Check className="h-3.5 w-3.5" />
                      APPROVE
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <div className="space-y-3 text-xs">
                <h2 className="text-sm font-semibold text-[var(--text)]">Allowed Folders</h2>
                {allowedRoots.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {allowedRoots.map((r) => (
                      <span key={r} className="badge font-mono">
                        {r}
                      </span>
                    ))}
                  </div>
                )}
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={newRootDraft}
                    onChange={(e) => setNewRootDraft(e.target.value)}
                    placeholder="Add allowed folder path..."
                    className="input hud-input flex-1"
                  />
                  <button
                    type="button"
                    className="btn btn-primary hud-btn primary"
                    onClick={async () => {
                      if (!newRootDraft.trim()) return;
                      try {
                        await api("/api/security/guardrails", {
                          method: "POST",
                          body: { allowed_roots: [...allowedRoots, newRootDraft.trim()], persist: true },
                        });
                        setNewRootDraft("");
                        await loadSecurityData();
                        pushToast("Added allowed folder.", "success");
                      } catch (err) {
                        pushToast(
                          err instanceof Error ? err.message : "Failed saving folder",
                          "error"
                        );
                      }
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      ) : (
        <section className="card space-y-4 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-[var(--text)]">Permissions</h2>
            <button
              type="button"
              className="btn hud-btn"
              onClick={async () => {
                try {
                  await api("/api/security/tool-tier", {
                    method: "POST",
                    body: { reset_all: true },
                  });
                  await loadSecurityData();
                  pushToast("Reset permission overrides.", "info");
                } catch (err) {
                  pushToast(err instanceof Error ? err.message : "Reset failed", "error");
                }
              }}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Overrides
            </button>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 text-xs">
            {(
              [
                { id: "strict", title: "Strict", desc: "Ask before edits and apps" },
                { id: "balanced", title: "Balanced", desc: "Default checks" },
                { id: "autonomous", title: "Autonomous", desc: "Auto-run routine actions" },
              ] as Array<{ id: SafetyPreset; title: string; desc: string }>
            ).map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => void setSafetyPreset(p.id)}
                className={`rounded-lg border p-3 text-left transition-colors ${
                  snapshot.safety_preset === p.id
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : "border-[var(--line)] bg-[var(--bg-input)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="font-semibold text-[var(--text)]">{p.title}</div>
                <div className="mt-0.5 text-[11px] text-[var(--muted)]">{p.desc}</div>
              </button>
            ))}
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted)]" />
            <input
              type="text"
              value={tierQuery}
              onChange={(e) => setTierQuery(e.target.value)}
              placeholder="Filter tools..."
              className="input hud-input w-full pl-8"
            />
          </div>

          <div className="max-h-96 space-y-1.5 overflow-y-auto pr-1 text-xs">
            {tools
              .filter(
                (t) =>
                  !tierQuery.trim() ||
                  t.name.toLowerCase().includes(tierQuery.toLowerCase()) ||
                  t.category.toLowerCase().includes(tierQuery.toLowerCase())
              )
              .map((t) => (
                <div
                  key={t.name}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-medium text-[var(--text)]">{t.name}</span>
                    <span className="badge">{t.effective_tier}</span>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(["default", "safe", "confirm", "restricted", "disabled"] as const).map(
                      (choice) => (
                        <button
                          key={choice}
                          type="button"
                          onClick={() => void setToolTier(t.name, choice)}
                          className={`btn hud-btn ${
                            t.override_tier === choice ? "btn-primary primary" : ""
                          }`}
                        >
                          {choice === "default" ? `Default (${t.default_tier})` : choice}
                        </button>
                      )
                    )}
                  </div>
                </div>
              ))}
          </div>
        </section>
      )}

      {(showAuditChart || showAuditLog) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {showAuditChart && (
            <section className={`card space-y-3 p-4 ${showAuditLog ? "lg:col-span-5" : "lg:col-span-12"}`}>
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-[var(--text)]">Audit</h2>
                <span className="tabular font-mono text-xs text-[var(--muted)]">
                  {auditStats.counts.total} total
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono text-xs">
                <div className="rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-2.5">
                  <div className="text-[10px] text-[var(--muted)]">Total</div>
                  <div className="tabular text-lg font-semibold text-[var(--text)]">
                    {auditStats.counts.total}
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-2.5">
                  <div className="text-[10px] text-[var(--muted)]">Allowed</div>
                  <div className="tabular text-lg font-semibold text-[var(--ok)]">
                    {auditStats.counts.allowed}
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-2.5">
                  <div className="text-[10px] text-[var(--muted)]">Denied</div>
                  <div className="tabular text-lg font-semibold text-[var(--alert)]">
                    {auditStats.counts.denied}
                  </div>
                </div>
              </div>
              <HourlyChart24h hours={auditStats.hourly_24h} />
            </section>
          )}

          {showAuditLog && (
            <section className={`card space-y-3 p-4 ${showAuditChart ? "lg:col-span-7" : "lg:col-span-12"}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-[var(--text)]">Audit Log</h2>
                <div className="flex gap-1.5">
                  <a href="/api/audit/export?format=csv" className="btn hud-btn">
                    <Download className="h-3.5 w-3.5" />
                    CSV
                  </a>
                  <a href="/api/audit/export?format=json" className="btn hud-btn">
                    <Download className="h-3.5 w-3.5" />
                    JSON
                  </a>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <input
                  type="text"
                  value={auditQuery}
                  onChange={(e) => setAuditQuery(e.target.value)}
                  placeholder="Search tool or outcome..."
                  className="input hud-input min-w-0 flex-1"
                />
                <select
                  value={auditTier}
                  onChange={(e) => setAuditTier(e.target.value)}
                  className="input hud-input w-36"
                >
                  <option value="all">All</option>
                  <option value="safe">Safe</option>
                  <option value="confirm">Confirm</option>
                  <option value="restricted">Restricted</option>
                </select>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left font-mono text-[11px]">
                  <thead className="border-b border-[var(--line)] text-[10px] text-[var(--muted)]">
                    <tr>
                      <th className="py-1.5 pr-3">Time</th>
                      <th className="py-1.5 pr-3">Tool</th>
                      <th className="py-1.5 pr-3">Decision</th>
                      <th className="py-1.5">Outcome</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--line)]/60">
                    {auditEntries.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="py-4 text-center text-[var(--muted)]">
                          No matching entries.
                        </td>
                      </tr>
                    ) : (
                      auditEntries.slice(0, 20).map((e) => (
                        <tr key={e.id}>
                          <td className="tabular whitespace-nowrap py-1.5 pr-3 text-[var(--muted)]">
                            {String(e.timestamp).slice(0, 19).replace("T", " ")}
                          </td>
                          <td className="py-1.5 pr-3 font-medium text-[var(--text)]">
                            {e.tool_name}
                          </td>
                          <td className="py-1.5 pr-3">
                            <span
                              className={`badge ${
                                e.decision.startsWith("denied") ? "error" : ""
                              }`}
                            >
                              {e.decision}
                            </span>
                          </td>
                          <td className="max-w-[220px] truncate py-1.5 text-[var(--text-secondary)]">
                            {e.outcome}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
};
