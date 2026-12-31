import React, { useCallback, useEffect, useState } from "react";
import { Check, Download, Plus, RotateCcw, Search, Shield, X } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow, SafetyPreset, ToolCatalogEntry } from "../types";
import { HudPanel } from "../components/HudPanel";
import { HourlyChart24h, spawnBurst } from "../components/HudWidgets";

interface ApprovalsViewProps {
  mobile?: boolean;
}

const STRICT_BLOCK_AUTO = new Set(["power_control", "set_screen_vision", "run_powershell", "delete_file"]);

export const ApprovalsView: React.FC<ApprovalsViewProps> = ({ mobile = false }) => {
  const {
    snapshot,
    auditStats,
    resolveConfirmation,
    setSafetyPreset,
    refreshAuditStats,
    pushToast,
    lastEventCounter,
  } = useJarvis();

  const [queueMode, setQueueMode] = useState<"queue" | "matrix">("queue");
  const [selectedReqId, setSelectedReqId] = useState<string>("");
  const [tools, setTools] = useState<ToolCatalogEntry[]>([]);
  const [tierQuery, setTierQuery] = useState("");
  const [auditEntries, setAuditEntries] = useState<AuditRow[]>([]);
  const [auditQuery, setAuditQuery] = useState("");
  const [auditTier, setAuditTier] = useState("all");
  const [allowedRoots, setAllowedRoots] = useState<string[]>([]);
  const [blockedPaths, setBlockedPaths] = useState<string[]>([]);
  const [newRootDraft, setNewRootDraft] = useState("");

  const pending = snapshot.pending_confirmations ?? [];
  const selected =
    pending.find((p) => p.request_id === selectedReqId) ?? pending[0] ?? null;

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
      setBlockedPaths(guardRes.blocked_paths ?? []);
      setAuditEntries(audRes.entries ?? []);
    } catch {
      /* ignore transient fetch failure */
    }
  }, [auditQuery, auditTier]);

  useEffect(() => {
    void loadSecurityData();
    void refreshAuditStats();
  }, [loadSecurityData, refreshAuditStats, lastEventCounter]);

  const setToolTier = async (toolName: string, tier: string) => {
    try {
      await api("/api/security/tool-tier", {
        method: "POST",
        body: { tool_name: toolName, tier },
      });
      await loadSecurityData();
      pushToast(`Policy updated: ${toolName} -> ${tier.toUpperCase()}`, "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed setting tier", "error");
    }
  };

  const renderQueueOrMatrix = (
    <HudPanel
      title={queueMode === "queue" ? "APPROVAL QUEUE" : `PER-TOOL POLICY MATRIX (${tools.length})`}
      chip={pending.length > 0 ? `${pending.length} PENDING` : "CLEAR"}
      chipTone={pending.length > 0 ? "warn" : "signal"}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 860, height: 520 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${queueMode === "queue" ? "primary" : ""}`}
            onClick={() => setQueueMode("queue")}
          >
            QUEUE ({pending.length})
          </button>
          <button
            type="button"
            className={`hud-btn ${queueMode === "matrix" ? "primary" : ""}`}
            onClick={() => setQueueMode("matrix")}
          >
            POLICY MATRIX ({tools.length})
          </button>
        </div>
      }
    >
      {queueMode === "queue" ? (
        <div className="space-y-2">
          {pending.length === 0 ? (
            <div className="border border-dashed border-[var(--line)] px-4 py-12 text-center font-mono text-xs text-[var(--muted)]">
              &gt; Zero actions awaiting confirmation. Tier-2/3 requests (power actions, deletes,
              scripts, unlisted apps) appear here in real time.
            </div>
          ) : (
            pending.map((req) => {
              const isSel = selected?.request_id === req.request_id;
              const isHigh = req.risk_tier === "restricted";
              return (
                <div
                  key={req.request_id}
                  onClick={() => setSelectedReqId(req.request_id)}
                  className={`flex cursor-pointer items-center justify-between gap-3 border p-3 transition-colors ${
                    isSel
                      ? "border-[var(--signal)] bg-[var(--accent-glow)]"
                      : "border-[var(--line)] bg-[var(--bg-input)] hover:border-[var(--signal-dim)]"
                  }`}
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`hud-chip ${isHigh ? "alert" : "warn"}`}>
                        {isHigh ? "HIGH · TIER 3" : "MEDIUM · TIER 2"}
                      </span>
                      <span
                        className="font-mono text-xs font-semibold text-[var(--signal-hi)]"
                        style={isHigh ? { animation: "riskp 1.6s ease-in-out infinite" } : undefined}
                      >
                        {req.tool_name}
                      </span>
                      {req.step && req.total_steps && (
                        <span className="font-mono text-[10px] text-[var(--warn)]">
                          STEP {req.step}/{req.total_steps}
                        </span>
                      )}
                    </div>
                    <div className="truncate text-sm text-[var(--text)]">{req.summary}</div>
                  </div>
                  <div className="flex shrink-0 gap-1.5" data-interactive="true">
                    <button
                      type="button"
                      className="hud-btn danger"
                      onClick={(e) => {
                        e.stopPropagation();
                        spawnBurst(e.clientX, e.clientY, "var(--alert)");
                        void resolveConfirmation(req.request_id, false);
                      }}
                    >
                      DENY
                    </button>
                    <button
                      type="button"
                      className="hud-btn primary"
                      onClick={(e) => {
                        e.stopPropagation();
                        spawnBurst(e.clientX, e.clientY, "var(--signal-hi)");
                        void resolveConfirmation(req.request_id, true);
                      }}
                    >
                      APPROVE
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : (
        <div className="space-y-3">
          {/* Safety Presets + PathGuard Roots */}
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {(
              [
                { id: "strict", title: "STRICT", desc: "Ask before edits/apps/clipboard" },
                { id: "balanced", title: "BALANCED", desc: "Default safe reads + Tier 2/3 asks" },
                { id: "autonomous", title: "AUTONOMOUS", desc: "Auto-run Tier-2 PC/shell/UI/vision; delete & power protected" },
              ] as Array<{ id: SafetyPreset; title: string; desc: string }>
            ).map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => void setSafetyPreset(p.id)}
                className={`border p-2.5 text-left ${
                  snapshot.safety_preset === p.id
                    ? "border-[var(--signal)] bg-[var(--accent-glow)]"
                    : "border-[var(--line)] bg-[var(--bg-input)]"
                }`}
              >
                <div className="font-mono text-xs font-semibold text-[var(--text)]">{p.title}</div>
                <div className="text-[11px] text-[var(--muted)]">{p.desc}</div>
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted)]" />
              <input
                type="text"
                value={tierQuery}
                onChange={(e) => setTierQuery(e.target.value)}
                placeholder="Filter tools by name or category..."
                className="hud-input pl-8"
              />
            </div>
            <button
              type="button"
              className="hud-btn warn"
              onClick={async () => {
                await api("/api/security/tool-tier", { method: "POST", body: { reset_all: true } });
                await loadSecurityData();
                pushToast("Reset all custom tool tiers.", "info");
              }}
            >
              <RotateCcw className="h-3 w-3" /> RESET OVERRIDES
            </button>
          </div>

          <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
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
                  className="flex flex-wrap items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5 text-xs"
                >
                  <div>
                    <strong className="font-mono text-[var(--text)]">{t.name}</strong>
                    <span className="ml-2 font-mono text-[10px] text-[var(--muted)]">
                      ({t.effective_tier.toUpperCase()})
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {["default", "safe", "confirm", "restricted", "disabled"].map((choice) => (
                      <button
                        key={choice}
                        type="button"
                        onClick={() => void setToolTier(t.name, choice)}
                        className={`hud-btn ${t.override_tier === choice ? "primary" : ""}`}
                      >
                        {choice === "default" ? `DEF(${t.default_tier})` : choice.toUpperCase()}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
          </div>
        </div>
      )}
    </HudPanel>
  );

  const renderRequestDetail = (
    <HudPanel
      title="REQUEST INSPECTOR"
      chip={selected ? selected.tool_name.toUpperCase() : "IDLE"}
      chipTone={selected?.risk_tier === "restricted" ? "alert" : "signal"}
      style={mobile ? undefined : { position: "absolute", left: 912, top: 84, width: 496, height: 520 }}
      footer={
        selected ? (
          <div className="flex w-full flex-wrap items-center justify-between gap-2" data-interactive="true">
            <button
              type="button"
              disabled={STRICT_BLOCK_AUTO.has(selected.tool_name) || selected.risk_tier === "restricted"}
              title={
                STRICT_BLOCK_AUTO.has(selected.tool_name) || selected.risk_tier === "restricted"
                  ? "Tier-3 and destructive tools cannot be auto-allowed"
                  : "Promote this tool to Tier-1 Always Allow"
              }
              onClick={async (e) => {
                await setToolTier(selected.tool_name, "safe");
                spawnBurst(e.clientX, e.clientY, "var(--signal-hi)");
                void resolveConfirmation(selected.request_id, true);
              }}
              className="hud-btn"
            >
              <Shield className="h-3 w-3" /> ALWAYS ALLOW
            </button>
            <div className="flex gap-1.5">
              <button
                type="button"
                className="hud-btn big danger"
                onClick={(e) => {
                  spawnBurst(e.clientX, e.clientY, "var(--alert)");
                  void resolveConfirmation(selected.request_id, false);
                }}
              >
                <X className="h-3.5 w-3.5" /> DENY
              </button>
              <button
                type="button"
                className="hud-btn big primary"
                onClick={(e) => {
                  spawnBurst(e.clientX, e.clientY, "var(--signal-hi)");
                  void resolveConfirmation(selected.request_id, true);
                }}
              >
                <Check className="h-3.5 w-3.5" /> APPROVE
              </button>
            </div>
          </div>
        ) : undefined
      }
    >
      {selected ? (
        <div className="space-y-3">
          <h2
            className="break-all text-xl font-medium text-[var(--text)]"
            style={{ fontFamily: "var(--chakra)" }}
          >
            {selected.summary}
          </h2>
          {selected.warning_message && (
            <div className="border border-[var(--alert)] bg-red-500/10 p-2.5 font-mono text-xs text-[var(--alert)]">
              {selected.warning_message}
            </div>
          )}
          <div className="space-y-1">
            <div className="font-mono text-[10px] text-[var(--muted)]">REDACTED PARAMETERS</div>
            <div className="space-y-1 border border-[var(--line)] bg-[var(--bg-input)] p-2.5 font-mono text-xs">
              {Object.entries(selected.arguments ?? {}).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-2">
                  <span className="text-[var(--second)]">{k}</span>
                  <span className="break-all text-right text-[var(--text)]">
                    {typeof v === "string" ? v : JSON.stringify(v)}
                  </span>
                </div>
              ))}
              {Object.keys(selected.arguments ?? {}).length === 0 && (
                <span className="text-[var(--muted)]">No arguments</span>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-3 text-xs">
          <p className="font-mono text-[var(--muted)]">
            &gt; Select a pending request or manage PathGuard allowed workspace roots below:
          </p>
          <div className="font-mono text-[10px] text-[var(--second)]">
            ALLOWED WORKSPACE ROOTS ({allowedRoots.length}) · BLOCKED ({blockedPaths.length})
          </div>
          <div className="flex flex-wrap gap-1.5">
            {allowedRoots.map((r) => (
              <span key={r} className="hud-chip">
                {r}
              </span>
            ))}
          </div>
          <div className="flex gap-2" data-interactive="true">
            <input
              type="text"
              value={newRootDraft}
              onChange={(e) => setNewRootDraft(e.target.value)}
              placeholder="Add PathGuard allowed folder..."
              className="hud-input flex-1"
            />
            <button
              type="button"
              className="hud-btn primary"
              onClick={async () => {
                if (!newRootDraft.trim()) return;
                const next = [...allowedRoots, newRootDraft.trim()];
                await api("/api/security/guardrails", {
                  method: "POST",
                  body: { allowed_roots: next, persist: true },
                });
                setNewRootDraft("");
                await loadSecurityData();
                pushToast("Updated PathGuard allowed roots.", "success");
              }}
            >
              <Plus className="h-3 w-3" /> ADD ROOT
            </button>
          </div>
        </div>
      )}
    </HudPanel>
  );

  const renderDecisions = (
    <HudPanel
      title="DECISIONS (24H SQLITE WAL)"
      chip={`ALLOWED ${auditStats.counts.allowed}`}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 620, width: 668, height: 252 }}
    >
      <div className="space-y-2">
        <div className="grid grid-cols-3 gap-3 font-mono text-xs">
          <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2">
            <div className="text-[9.5px] text-[var(--muted)]">TOTAL AUDITED</div>
            <div className="tabular text-lg font-medium text-[var(--text)]">
              {auditStats.counts.total}
            </div>
          </div>
          <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2">
            <div className="text-[9.5px] text-[var(--muted)]">ALLOWED</div>
            <div className="tabular text-lg font-medium text-[var(--signal)]">
              {auditStats.counts.allowed}
            </div>
          </div>
          <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2">
            <div className="text-[9.5px] text-[var(--muted)]">DENIED</div>
            <div className="tabular text-lg font-medium text-[var(--alert)]">
              {auditStats.counts.denied}
            </div>
          </div>
        </div>
        <HourlyChart24h hours={auditStats.hourly_24h} />
      </div>
    </HudPanel>
  );

  const renderAuditSearch = (
    <HudPanel
      title="SQLITE WAL SECURITY AUDIT LOG"
      chip={`${auditEntries.length} ROWS`}
      style={mobile ? undefined : { position: "absolute", left: 720, top: 620, width: 688, height: 252 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          <a href="/api/audit/export?format=csv" className="hud-btn">
            <Download className="h-3 w-3" /> CSV
          </a>
          <a href="/api/audit/export?format=json" className="hud-btn">
            <Download className="h-3 w-3" /> JSON
          </a>
        </div>
      }
    >
      <div className="space-y-2">
        <div className="flex gap-2" data-interactive="true">
          <input
            type="text"
            value={auditQuery}
            onChange={(e) => setAuditQuery(e.target.value)}
            placeholder="Search audit history by tool or outcome..."
            className="hud-input flex-1 py-1 text-xs"
          />
          <select
            value={auditTier}
            onChange={(e) => setAuditTier(e.target.value)}
            className="hud-input w-28 py-1 text-xs"
          >
            <option value="all">ALL TIERS</option>
            <option value="safe">SAFE (T1)</option>
            <option value="confirm">CONFIRM (T2)</option>
            <option value="restricted">TIER 3</option>
          </select>
        </div>

        <table className="w-full border-collapse text-left font-mono text-[10.5px]">
          <thead className="border-b border-[var(--line)] text-[9.5px] uppercase text-[var(--muted)]">
            <tr>
              <th className="py-1 pr-2">TIME (UTC)</th>
              <th className="py-1 pr-2">TOOL</th>
              <th className="py-1 pr-2">TIER</th>
              <th className="py-1 pr-2">DECISION</th>
              <th className="py-1">OUTCOME</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--line)]/50">
            {auditEntries.slice(0, 16).map((e) => (
              <tr key={e.id}>
                <td className="tabular whitespace-nowrap py-1 pr-2 text-[var(--muted)]">
                  {String(e.timestamp).slice(0, 19).replace("T", " ")}
                </td>
                <td className="py-1 pr-2 font-semibold text-[var(--text)]">{e.tool_name}</td>
                <td className="py-1 pr-2 uppercase text-[var(--second)]">{e.risk_tier}</td>
                <td className="py-1 pr-2">
                  <span
                    className={`hud-chip ${
                      e.decision.startsWith("denied") ? "alert" : ""
                    }`}
                  >
                    {e.decision}
                  </span>
                </td>
                <td className="max-w-[160px] truncate py-1 text-[var(--text)]">{e.outcome}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        {renderQueueOrMatrix}
        {renderRequestDetail}
        {renderDecisions}
        {renderAuditSearch}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {renderQueueOrMatrix}
      {renderRequestDetail}
      {renderDecisions}
      {renderAuditSearch}
    </div>
  );
};
