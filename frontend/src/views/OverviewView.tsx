import React, { useCallback, useEffect, useState } from "react";
import { ArrowRight, Mic, MicOff, Send, Square } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow } from "../types";

interface OverviewViewProps {
  mobile?: boolean;
}

function formatStateLabel(state: string, isOffline: boolean): string {
  if (isOffline) return "Offline";
  switch (state) {
    case "listening":
      return "Listening";
    case "speaking":
      return "Speaking";
    case "thinking":
      return "Thinking";
    case "sleeping":
      return "Sleeping";
    case "warm_standby":
      return "Standby";
    default:
      return state ? state.charAt(0).toUpperCase() + state.slice(1).replace(/_/g, " ") : "Unknown";
  }
}

function countdownLabel(isoUtc: string, nowMs: number): string {
  const target = Date.parse(isoUtc);
  if (!Number.isFinite(target)) return "Soon";
  const sec = Math.max(0, Math.round((target - nowMs) / 1000));
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m ${sec % 60}s`;
  const hrs = Math.floor(mins / 60);
  return `${hrs}h ${mins % 60}m`;
}

function riskBadgeClass(tier: string): string {
  if (tier === "restricted") return "badge alert";
  return "badge warn";
}

function meterFillClass(pct: number, warnPct = 75, alertPct = 90): string {
  if (pct >= alertPct) return "meter-fill alert";
  if (pct >= warnPct) return "meter-fill warn";
  return "meter-fill";
}

const HOME_CARD_DEFAULT_ORDER = ["voice", "system", "approvals", "timers", "activity"] as const;
type HomeCardId = (typeof HOME_CARD_DEFAULT_ORDER)[number];

const HOME_DEFAULT_SPANS: Record<HomeCardId, number> = {
  voice: 2,
  system: 1,
  approvals: 1,
  timers: 1,
  activity: 1,
};

const HOME_SPAN_CLASS: Record<number, string> = {
  1: "lg:col-span-1",
  2: "lg:col-span-2",
  3: "lg:col-span-3",
};

function homeSpanClass(spans: Record<string, number> | undefined, id: HomeCardId): string {
  const raw = spans?.[id];
  const value =
    typeof raw === "number" && Number.isFinite(raw) ? Math.round(raw) : HOME_DEFAULT_SPANS[id];
  const clamped = Math.max(1, Math.min(3, value));
  return HOME_SPAN_CLASS[clamped] ?? "lg:col-span-1";
}

function sortHomeCards(
  ids: HomeCardId[],
  layout?: { order?: Record<string, string[]>; hidden?: string[]; pinned?: string[] }
): HomeCardId[] {
  const hiddenSet = new Set(layout?.hidden ?? []);
  const pinnedSet = new Set(layout?.pinned ?? []);
  const orderList = layout?.order?.home ?? [];
  const orderIndex = new Map(orderList.map((id, idx) => [id, idx]));
  const defaultIndex = new Map(HOME_CARD_DEFAULT_ORDER.map((id, idx) => [id, idx]));

  return ids
    .filter((id) => !hiddenSet.has(id))
    .sort((a, b) => {
      const aPinned = pinnedSet.has(a) ? 0 : 1;
      const bPinned = pinnedSet.has(b) ? 0 : 1;
      if (aPinned !== bPinned) return aPinned - bPinned;
      const aOrder = orderIndex.has(a)
        ? (orderIndex.get(a) as number)
        : orderList.length + (defaultIndex.get(a) ?? 0);
      const bOrder = orderIndex.has(b)
        ? (orderIndex.get(b) as number)
        : orderList.length + (defaultIndex.get(b) ?? 0);
      return aOrder - bOrder;
    });
}

export const OverviewView: React.FC<OverviewViewProps> = () => {
  const {
    snapshot,
    telemetry,
    audioIn,
    audioOut,
    setActiveTab,
    setActivitySection,
    sessionAction,
    resolveConfirmation,
    lastEventCounter,
    pushToast,
    guiState,
  } = useJarvis();

  const [recentAudit, setRecentAudit] = useState<AuditRow[]>([]);
  const [quickPrompt, setQuickPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const pendingConfirms = snapshot.pending_confirmations ?? [];
  const pendingAlerts = telemetry.pending_alerts ?? [];

  const loadAudit = useCallback(async () => {
    try {
      const res = await api<{ entries: AuditRow[] }>("/api/audit?limit=5");
      setRecentAudit(res.entries ?? []);
    } catch {
      /* leave prior state unchanged on transient error */
    }
  }, []);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit, lastEventCounter]);

  useEffect(() => {
    if (pendingAlerts.length === 0) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [pendingAlerts.length]);

  const sendQuick = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = quickPrompt.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await api("/api/session/text", { method: "POST", body: { text } });
      setQuickPrompt("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed sending prompt", "error");
    } finally {
      setSending(false);
    }
  };

  const isSleeping = snapshot.state === "sleeping" || snapshot.state === "warm_standby";
  const stateLabel = formatStateLabel(snapshot.state, snapshot.is_offline);
  const micPct = Math.round(Math.max(0, Math.min(100, audioIn * 100)));
  const spkPct = Math.round(Math.max(0, Math.min(100, audioOut * 100)));

  const cpuPct = Math.round(Math.max(0, Math.min(100, telemetry.cpu_percent)));
  const ramPct = Math.round(Math.max(0, Math.min(100, telemetry.ram_percent)));
  const diskEntry = Object.entries(telemetry.disks ?? {})[0];
  const diskPct = diskEntry ? Math.round(Math.max(0, Math.min(100, diskEntry[1].percent_used))) : null;
  const hasBattery = telemetry.battery?.has_battery === true;
  const hasUptime = Boolean(telemetry.uptime && telemetry.uptime !== "--");

  const layout = guiState?.layout;
  const availableIds: HomeCardId[] = ["voice", "system"];
  if (pendingConfirms.length > 0) availableIds.push("approvals");
  if (pendingAlerts.length > 0) availableIds.push("timers");
  if (recentAudit.length > 0) availableIds.push("activity");
  const visibleIds = sortHomeCards(availableIds, layout);

  const renderCard = (cardId: HomeCardId) => {
    const spanClass = homeSpanClass(layout?.spans, cardId);
    switch (cardId) {
      case "voice":
        return (
          <section
            key="voice"
            data-jarvis-id="card-home-voice"
            data-jarvis-label="Voice & Status"
            className={`card flex flex-col gap-4 p-5 ${spanClass}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ backgroundColor: "var(--accent)" }}
                />
                <span className="text-lg font-semibold tracking-tight" style={{ color: "var(--accent)" }}>
                  {stateLabel}
                </span>
              </div>
              {snapshot.ttfa_ms >= 0 && (
                <span className="font-mono text-xs tabular text-[var(--muted)]">
                  Latency {snapshot.ttfa_ms} ms
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                data-jarvis-id="btn-wake-sleep"
                data-jarvis-label={isSleeping ? "Wake JARVIS" : "Put JARVIS to sleep"}
                className={isSleeping ? "btn btn-primary" : "btn"}
                onClick={() => void sessionAction(isSleeping ? "wake" : "sleep")}
              >
                {isSleeping ? "Wake" : "Sleep"}
              </button>
              <button
                type="button"
                data-jarvis-id="btn-mute"
                data-jarvis-label={snapshot.muted ? "Unmute microphone" : "Mute microphone"}
                className={snapshot.muted ? "btn btn-danger" : "btn"}
                onClick={() => void sessionAction(snapshot.muted ? "unmute" : "mute")}
              >
                {snapshot.muted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
                {snapshot.muted ? "Unmute" : "Mute"}
              </button>
              <button
                type="button"
                data-jarvis-id="btn-stop"
                data-jarvis-label="Stop response"
                className="btn"
                onClick={() => void sessionAction("stop")}
              >
                <Square className="h-3.5 w-3.5" />
                Stop
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[var(--muted)]">Mic</span>
                  <span className="font-mono tabular text-[var(--text-secondary)]">{micPct}%</span>
                </div>
                <div className="meter" role="meter" aria-label="Mic level" aria-valuenow={micPct} aria-valuemin={0} aria-valuemax={100}>
                  <div
                    className="h-full rounded-full transition-[width] duration-75"
                    style={{ width: `${micPct}%`, backgroundColor: "var(--accent)" }}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[var(--muted)]">Speaker</span>
                  <span className="font-mono tabular text-[var(--text-secondary)]">{spkPct}%</span>
                </div>
                <div className="meter" role="meter" aria-label="Speaker level" aria-valuenow={spkPct} aria-valuemin={0} aria-valuemax={100}>
                  <div
                    className="h-full rounded-full transition-[width] duration-75"
                    style={{ width: `${spkPct}%`, backgroundColor: "var(--accent)" }}
                  />
                </div>
              </div>
            </div>

            <form onSubmit={sendQuick} className="mt-auto flex min-w-0 items-center gap-2 pt-1">
              <input
                type="text"
                data-jarvis-id="input-home-prompt"
                data-jarvis-label="Quick prompt"
                value={quickPrompt}
                onChange={(e) => setQuickPrompt(e.target.value)}
                placeholder="Message JARVIS..."
                className="input min-w-0 flex-1"
              />
              <button
                type="submit"
                data-jarvis-id="btn-home-send"
                data-jarvis-label="Send quick prompt"
                disabled={sending || !quickPrompt.trim()}
                className="btn btn-primary shrink-0"
              >
                <Send className="h-3.5 w-3.5" />
                Send
              </button>
            </form>
          </section>
        );

      case "system":
        return (
          <section
            key="system"
            data-jarvis-id="card-home-system"
            data-jarvis-label="System"
            className={`card flex flex-col gap-3.5 p-5 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">System</h2>
              {hasUptime && (
                <span className="font-mono text-xs tabular text-[var(--muted)]">
                  Uptime {telemetry.uptime}
                </span>
              )}
            </div>

            <div className="space-y-3">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[var(--text-secondary)]">
                    CPU <span className="text-[var(--muted)]">({telemetry.cpu_cores} cores)</span>
                  </span>
                  <span className="font-mono tabular text-[var(--text)]">{cpuPct}%</span>
                </div>
                <div className="meter" role="meter" aria-label="CPU usage" aria-valuenow={cpuPct} aria-valuemin={0} aria-valuemax={100}>
                  <div className={meterFillClass(cpuPct)} style={{ width: `${cpuPct}%` }} />
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[var(--text-secondary)]">
                    RAM{" "}
                    <span className="font-mono tabular text-[var(--muted)]">
                      {telemetry.ram_used_gb.toFixed(1)}/{telemetry.ram_total_gb.toFixed(0)} GB
                    </span>
                  </span>
                  <span className="font-mono tabular text-[var(--text)]">{ramPct}%</span>
                </div>
                <div className="meter" role="meter" aria-label="RAM usage" aria-valuenow={ramPct} aria-valuemin={0} aria-valuemax={100}>
                  <div className={meterFillClass(ramPct, 80, 92)} style={{ width: `${ramPct}%` }} />
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[var(--text-secondary)]">
                    {diskEntry ? (
                      <>
                        Disk {diskEntry[0]}{" "}
                        <span className="font-mono tabular text-[var(--muted)]">
                          {diskEntry[1].free_gb.toFixed(1)}/{diskEntry[1].total_gb.toFixed(0)} GB free
                        </span>
                      </>
                    ) : (
                      "Disk"
                    )}
                  </span>
                  <span className="font-mono tabular text-[var(--text)]">
                    {diskPct !== null ? `${diskPct}%` : "--"}
                  </span>
                </div>
                <div className="meter" role="meter" aria-label="Disk usage" aria-valuenow={diskPct ?? 0} aria-valuemin={0} aria-valuemax={100}>
                  <div
                    className={diskPct !== null ? meterFillClass(diskPct, 80, 92) : "meter-fill"}
                    style={{ width: `${diskPct ?? 0}%` }}
                  />
                </div>
              </div>

              {hasBattery && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-[var(--text-secondary)]">
                      Battery
                      {telemetry.battery.plugged_in !== undefined && (
                        <span className="ml-1.5 text-[var(--muted)]">
                          {telemetry.battery.plugged_in ? "Charging" : "On battery"}
                        </span>
                      )}
                    </span>
                    <span className="font-mono tabular text-[var(--text)]">
                      {telemetry.battery.percent !== undefined
                        ? `${Math.round(telemetry.battery.percent)}%`
                        : "--"}
                    </span>
                  </div>
                  {telemetry.battery.percent !== undefined && (
                    <div
                      className="meter"
                      role="meter"
                      aria-label="Battery level"
                      aria-valuenow={Math.round(telemetry.battery.percent)}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <div
                        className={telemetry.battery.percent <= 20 ? "meter-fill alert" : "meter-fill"}
                        style={{
                          width: `${Math.max(0, Math.min(100, telemetry.battery.percent))}%`,
                        }}
                      />
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>
        );

      case "approvals":
        return (
          <section
            key="approvals"
            data-jarvis-id="card-home-approvals"
            data-jarvis-label="Pending Approvals"
            className={`card flex flex-col gap-3 p-5 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Pending Approvals</h2>
              <span className="badge warn tabular">
                {pendingConfirms.length}
              </span>
            </div>
            <div className="space-y-2.5">
              {pendingConfirms.map((req) => (
                <div
                  key={req.request_id}
                  className="flex flex-col gap-2 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-input)] p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-[var(--text)]">
                      {req.tool_name}
                    </span>
                    <span className={riskBadgeClass(req.risk_tier)}>
                      {req.risk_tier}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--text-secondary)]">{req.summary}</p>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      data-jarvis-id={`approval-deny-${req.request_id}`}
                      data-jarvis-label={`Deny ${req.tool_name}`}
                      data-jarvis-protected="true"
                      className="btn btn-danger"
                      onClick={() => void resolveConfirmation(req.request_id, false)}
                    >
                      Deny
                    </button>
                    <button
                      type="button"
                      data-jarvis-id={`approval-approve-${req.request_id}`}
                      data-jarvis-label={`Approve ${req.tool_name}`}
                      data-jarvis-protected="true"
                      className="btn btn-primary"
                      onClick={() => void resolveConfirmation(req.request_id, true)}
                    >
                      Approve
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>
        );

      case "timers":
        return (
          <section
            key="timers"
            data-jarvis-id="card-home-timers"
            data-jarvis-label="Timers"
            className={`card flex flex-col gap-3 p-5 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Timers</h2>
              <button
                type="button"
                data-jarvis-id="btn-open-schedules"
                data-jarvis-label="Open schedules"
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text)]"
                onClick={() => {
                  setActiveTab("activity");
                  setActivitySection("schedules");
                }}
              >
                Schedules
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="divide-y divide-[var(--border)]">
              {pendingAlerts.slice(0, 5).map((alert) => (
                <div key={alert.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-[var(--text)]">{alert.title}</div>
                    <div className="text-xs text-[var(--muted)]">{alert.trigger_at_local}</div>
                  </div>
                  <span className="badge muted shrink-0 font-mono tabular text-[var(--text)]">
                    {countdownLabel(alert.trigger_at_utc, nowMs)}
                  </span>
                </div>
              ))}
            </div>
          </section>
        );

      case "activity":
        return (
          <section
            key="activity"
            data-jarvis-id="card-home-activity"
            data-jarvis-label="Recent Activity"
            className={`card flex flex-col gap-3 p-5 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Recent Activity</h2>
              <button
                type="button"
                data-jarvis-id="btn-open-activity"
                data-jarvis-label="View all activity"
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text)]"
                onClick={() => {
                  setActiveTab("activity");
                  setActivitySection("activity");
                }}
              >
                View all
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="divide-y divide-[var(--border)]">
              {recentAudit.slice(0, 5).map((row) => (
                <div key={row.id} className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0">
                  <div className="min-w-0">
                    <div className="truncate font-mono text-xs font-medium text-[var(--text)]">
                      {row.tool_name}
                    </div>
                    <div className="truncate text-xs text-[var(--muted)]">
                      {row.decision} · {row.outcome}
                    </div>
                  </div>
                  <span className="shrink-0 font-mono text-xs tabular text-[var(--muted)]">
                    {String(row.timestamp).slice(11, 19)}
                  </span>
                </div>
              ))}
            </div>
          </section>
        );
    }
  };

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
      {visibleIds.map(renderCard)}
    </div>
  );
};
