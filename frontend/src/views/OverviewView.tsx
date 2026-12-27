import React, { useCallback, useEffect, useState } from "react";
import { ArrowRight, Cpu, Volume2, VolumeX } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow, PcStatusData, SubsystemId } from "../types";
import { CoreReactor } from "../components/CoreReactor";
import { HudPanel } from "../components/HudPanel";
import { EcgWave, MeterBar, SparkArea, spawnBurst } from "../components/HudWidgets";

interface OverviewViewProps {
  mobile?: boolean;
}

type LeaderKey =
  | "limits"
  | "schedule"
  | "pulse"
  | "memory"
  | "roster"
  | "activity"
  | "waiting"
  | null;

function greetingPhrase(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning, ";
  if (h < 17) return "Good afternoon, ";
  return "Good evening, ";
}

function countdownLabel(isoUtc: string): string {
  const target = Date.parse(isoUtc);
  if (!Number.isFinite(target)) return "SOON";
  const sec = Math.max(0, Math.round((target - Date.now()) / 1000));
  if (sec < 60) return `${sec}S`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}M ${sec % 60}S`;
  const hrs = Math.floor(mins / 60);
  return `${hrs}H ${mins % 60}M`;
}

export const OverviewView: React.FC<OverviewViewProps> = ({ mobile = false }) => {
  const {
    snapshot,
    telemetry,
    auditStats,
    audioIn,
    audioOut,
    setActiveTab,
    setSelectedSubsystem,
    resolveConfirmation,
    lastEventCounter,
    pushToast,
  } = useJarvis();

  const [hoveredLeader, setHoveredLeader] = useState<LeaderKey>(null);
  const [recentAudit, setRecentAudit] = useState<AuditRow[]>([]);
  const [pc, setPc] = useState<PcStatusData | null>(null);
  const [volDraft, setVolDraft] = useState(50);
  const [quickPrompt, setQuickPrompt] = useState("");
  const [sending, setSending] = useState(false);

  const loadExtras = useCallback(async () => {
    try {
      const [aud, pcData] = await Promise.all([
        api<{ entries: AuditRow[] }>("/api/audit?limit=8"),
        api<PcStatusData>("/api/pc/status"),
      ]);
      setRecentAudit(aud.entries ?? []);
      setPc(pcData);
      if (pcData?.volume?.level !== null && pcData?.volume?.level !== undefined) {
        setVolDraft(pcData.volume.level);
      }
    } catch {
      /* ignore non-critical overview background fetch errors */
    }
  }, []);

  useEffect(() => {
    void loadExtras();
  }, [loadExtras, lastEventCounter]);

  const diskEntry = Object.entries(telemetry.disks ?? {})[0];
  const diskPct = diskEntry ? diskEntry[1].percent_used : 0;
  const battPct = telemetry.battery?.has_battery ? Number(telemetry.battery.percent ?? 100) : 100;
  const pendingConfirms = snapshot.pending_confirmations ?? [];
  const pendingAlerts = telemetry.pending_alerts ?? [];

  const sparkValues = auditStats.daily_14d.map((d) => d.total);
  const sparkLabels = auditStats.daily_14d.map((d) => d.label);

  const subsystems: Array<{ id: SubsystemId; name: string; role: string; ok: boolean; meta: string }> = [
    {
      id: "jarvis_voice",
      name: "GEMINI LIVE",
      role: snapshot.voice_name,
      ok: !snapshot.is_offline,
      meta: snapshot.is_offline ? "STANDBY" : snapshot.state.toUpperCase(),
    },
    {
      id: "ollama_local",
      name: "OLLAMA",
      role: snapshot.ollama_model,
      ok: true,
      meta: snapshot.is_offline ? "PRIMARY" : "READY",
    },
    {
      id: "tool_engine",
      name: "TOOL ENGINE",
      role: `${snapshot.tools_count} tools`,
      ok: true,
      meta: snapshot.safety_preset.toUpperCase(),
    },
    {
      id: "memory_rag",
      name: "MEMORY RAG",
      role: `${snapshot.rag_stats.doc_count} docs / ${snapshot.rag_stats.chunk_count} ch`,
      ok: !snapshot.incognito,
      meta: snapshot.incognito ? "INCOGNITO" : "ACTIVE",
    },
    {
      id: "mcp_mesh",
      name: "EXTENSIONS",
      role: `${snapshot.plugins_loaded} plugins • ${snapshot.mcp_connected} MCP`,
      ok: true,
      meta: `${snapshot.connectors_count} REST`,
    },
    {
      id: "screen_vision",
      name: "VISION",
      role: snapshot.vision?.target || "primary",
      ok: Boolean(snapshot.vision?.enabled),
      meta: snapshot.vision?.enabled ? "STREAMING" : "GATED",
    },
    {
      id: "browser_cdp",
      name: "BROWSER CDP",
      role: "Edge / Chrome",
      ok: Boolean(snapshot.browser_connected),
      meta: snapshot.browser_connected ? "ATTACHED" : "IDLE",
    },
  ];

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

  const renderHardwareLimits = (
    <HudPanel
      title="HARDWARE LIMITS"
      chip={telemetry.cpu_percent > 85 || telemetry.ram_percent > 90 ? "WATCH" : "OK"}
      chipTone={telemetry.cpu_percent > 85 || telemetry.ram_percent > 90 ? "warn" : "signal"}
      onPanelHover={(h) => setHoveredLeader(h ? "limits" : null)}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 340, height: 200 }}
    >
      <div className="space-y-2.5 text-[11px]">
        <div>
          <div className="mb-1 flex justify-between font-mono text-[10px]">
            <span className="text-[var(--muted)]">CPU ({telemetry.cpu_cores} CORES)</span>
            <span className="tabular text-[var(--text)]">{Math.round(telemetry.cpu_percent)}%</span>
          </div>
          <MeterBar value={telemetry.cpu_percent} segments={24} />
        </div>
        <div>
          <div className="mb-1 flex justify-between font-mono text-[10px]">
            <span className="text-[var(--muted)]">
              RAM ({telemetry.ram_used_gb.toFixed(1)}/{telemetry.ram_total_gb.toFixed(0)} GB)
            </span>
            <span className="tabular text-[var(--text)]">{Math.round(telemetry.ram_percent)}%</span>
          </div>
          <MeterBar value={telemetry.ram_percent} segments={24} />
        </div>
        <div>
          <div className="mb-1 flex justify-between font-mono text-[10px]">
            <span className="text-[var(--muted)]">
              {diskEntry ? `DISK (${diskEntry[0]})` : "STORAGE"} • BATT {Math.round(battPct)}%
            </span>
            <span className="tabular text-[var(--text)]">
              {diskEntry ? `${diskEntry[1].free_gb.toFixed(1)} GB FREE` : "--"}
            </span>
          </div>
          <MeterBar value={diskPct} segments={24} warnPct={80} alertPct={92} />
        </div>
      </div>
    </HudPanel>
  );

  const renderSchedulePanel = (
    <HudPanel
      title="TODAY / SCHEDULE"
      chip={pendingAlerts.length > 0 ? `${pendingAlerts.length} ACTIVE` : "ON TIME"}
      chipTone={pendingAlerts.length > 0 ? "warn" : "signal"}
      onPanelHover={(h) => setHoveredLeader(h ? "schedule" : null)}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 300, width: 340, height: 284 }}
      footer={
        <>
          <span className="font-mono text-[9.5px] text-[var(--muted)]">
            {snapshot.workflows_enabled} CRON ROUTINES ON
          </span>
          <button
            type="button"
            className="hud-btn"
            onClick={() => setActiveTab("schedules")}
          >
            OPEN SCHEDULES <ArrowRight className="h-2.5 w-2.5" />
          </button>
        </>
      }
    >
      <div className="space-y-1.5">
        {pendingAlerts.length === 0 ? (
          <div className="border border-dashed border-[var(--line)] px-3 py-4 font-mono text-[11px] text-[var(--muted)]">
            &gt; No pending timers or alarms. Click OPEN SCHEDULES to schedule jobs or inspect files.
          </div>
        ) : (
          pendingAlerts.slice(0, 5).map((a) => (
            <div
              key={a.id}
              className="flex items-center justify-between border-b border-[var(--line)]/60 py-1.5 text-xs"
            >
              <div className="min-w-0 pr-2">
                <div className="truncate font-medium text-[var(--text)]">{a.title}</div>
                <div className="font-mono text-[9.5px] uppercase text-[var(--muted)]">
                  {a.kind} · {a.trigger_at_local}
                </div>
              </div>
              <span className="hud-chip warn tabular">{countdownLabel(a.trigger_at_utc)}</span>
            </div>
          ))
        )}
      </div>
    </HudPanel>
  );

  const renderPulsePanel = (
    <HudPanel
      title="AUDIO & PULSE"
      chip={snapshot.ttfa_ms >= 0 ? `TTFA ${snapshot.ttfa_ms}MS` : snapshot.echo_guard_mode.toUpperCase()}
      onPanelHover={(h) => setHoveredLeader(h ? "pulse" : null)}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 600, width: 340, height: 272 }}
      footer={
        <div className="flex w-full items-center gap-2" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${pc?.volume?.muted ? "danger" : ""}`}
            onClick={() =>
              void api("/api/pc/volume", {
                method: "POST",
                body: { muted: !pc?.volume?.muted },
              }).then(() => loadExtras())
            }
          >
            {pc?.volume?.muted ? <VolumeX className="h-3 w-3" /> : <Volume2 className="h-3 w-3" />}
            {volDraft}%
          </button>
          <input
            type="range"
            min={0}
            max={100}
            value={volDraft}
            onChange={(e) => setVolDraft(Number(e.target.value))}
            onMouseUp={() =>
              void api("/api/pc/volume", {
                method: "POST",
                body: { level: volDraft, muted: false },
              }).then(() => loadExtras())
            }
            onKeyUp={() =>
              void api("/api/pc/volume", {
                method: "POST",
                body: { level: volDraft, muted: false },
              }).then(() => loadExtras())
            }
            className="flex-1 accent-[var(--signal)]"
            aria-label="Master speaker volume"
          />
        </div>
      }
    >
      <div className="space-y-2.5">
        <EcgWave energy={Math.max(audioIn, audioOut)} />
        <div>
          <div className="mb-1 flex justify-between font-mono text-[10px]">
            <span className="text-[var(--muted)]">MIC INPUT LEVEL</span>
            <span className="tabular text-[var(--signal)]">{Math.round(audioIn * 100)}%</span>
          </div>
          <MeterBar value={audioIn * 100} segments={30} />
        </div>
        <div>
          <div className="mb-1 flex justify-between font-mono text-[10px]">
            <span className="text-[var(--muted)]">VOICE OUTPUT LEVEL</span>
            <span className="tabular text-[var(--second)]">{Math.round(audioOut * 100)}%</span>
          </div>
          <MeterBar value={audioOut * 100} segments={30} />
        </div>
      </div>
    </HudPanel>
  );

  const renderKnowledgeStats = (
    <HudPanel
      title="KNOWLEDGE & AUDIT"
      chip={`RAG ${snapshot.rag_stats.doc_count} DOCS`}
      onPanelHover={(h) => setHoveredLeader(h ? "memory" : null)}
      style={mobile ? undefined : { position: "absolute", left: 1068, top: 84, width: 340, height: 214 }}
    >
      <div className="space-y-2">
        <div className="flex items-baseline justify-between">
          <div>
            <div className="font-mono text-[26px] font-medium leading-none tabular text-[var(--signal-hi)]">
              {auditStats.counts.total}
            </div>
            <div className="mt-1 font-mono text-[9.5px] tracking-wider text-[var(--muted)]">
              AUDITED EXECUTIONS · $0.00 LOCAL
            </div>
          </div>
          <div className="text-right font-mono text-[10px]">
            <div className="text-[var(--signal)]">ALLOW {auditStats.counts.allowed}</div>
            <div className="text-[var(--alert)]">DENY {auditStats.counts.denied}</div>
          </div>
        </div>
        <SparkArea values={sparkValues} labels={sparkLabels} unit=" ops" />
        <div className="flex justify-between font-mono text-[9.5px] text-[var(--second)]">
          <span>CHUNKS: {snapshot.rag_stats.chunk_count}</span>
          <span>AUTO-INJECT: {snapshot.rag_auto_inject ? "ON" : "OFF"}</span>
        </div>
      </div>
    </HudPanel>
  );

  const renderRoster = (
    <HudPanel
      title="SUBSYSTEM ROSTER"
      chip={`${snapshot.is_offline ? 5 : 7} / 7 READY`}
      onPanelHover={(h) => setHoveredLeader(h ? "roster" : null)}
      style={mobile ? undefined : { position: "absolute", left: 1068, top: 312, width: 340, height: 278 }}
    >
      <div className="space-y-0.5">
        {subsystems.map((sub) => (
          <button
            key={sub.id}
            type="button"
            onClick={() => {
              setSelectedSubsystem(sub.id);
              setActiveTab("systems");
            }}
            className="flex w-full items-center justify-between border-b border-[var(--line)]/50 px-1 py-0.5 text-left hover:bg-[var(--bg-card-hover)]"
          >
            <div className="min-w-0 pr-2">
              <div className="flex items-center gap-1.5 font-mono text-[10.5px] font-medium text-[var(--text)]">
                <span
                  className="inline-block h-1.5 w-1.5"
                  style={{
                    backgroundColor: sub.ok ? "var(--signal)" : "var(--muted)",
                    boxShadow: sub.ok ? "0 0 6px var(--signal)" : "none",
                  }}
                />
                <span>{sub.name}</span>
              </div>
              <div className="truncate font-mono text-[9px] text-[var(--muted)]">{sub.role}</div>
            </div>
            <span className={`hud-chip ${sub.ok ? "" : "muted"}`}>{sub.meta}</span>
          </button>
        ))}
      </div>
    </HudPanel>
  );

  const renderActivity = (
    <HudPanel
      title="ACTIVITY"
      chip="LIVE"
      onPanelHover={(h) => setHoveredLeader(h ? "activity" : null)}
      style={mobile ? undefined : { position: "absolute", left: 1068, top: 600, width: 340, height: 272 }}
    >
      <div className="space-y-1.5 font-mono text-[10.5px]">
        {recentAudit.length === 0 ? (
          <div className="text-[var(--muted)]">
            &gt; Listening on loopback WebSocket. Tool calls &amp; system events stream here live.
            <span style={{ animation: "hud-blink 1s step-end infinite" }}>_</span>
          </div>
        ) : (
          recentAudit.slice(0, 7).map((row, idx) => (
            <div key={row.id} className="border-b border-[var(--line)]/50 pb-1">
              <div className="flex items-center justify-between text-[var(--second)]">
                <span>
                  {row.tool_name}
                  {idx === 0 && (
                    <span
                      className="ml-0.5 text-[var(--signal-hi)]"
                      style={{ animation: "hud-blink 1s step-end infinite" }}
                    >
                      _
                    </span>
                  )}
                </span>
                <span className="tabular text-[9px] text-[var(--muted)]">
                  {String(row.timestamp).slice(11, 19)}
                </span>
              </div>
              <div className="truncate text-[10px] text-[var(--text)]">
                {row.decision.toUpperCase()} ({row.channel}) · {row.outcome}
              </div>
            </div>
          ))
        )}
      </div>
    </HudPanel>
  );

  const renderWaitingPanel = (
    <HudPanel
      title={pendingConfirms.length > 0 ? "WAITING ON YOU" : "COMMAND & LATEST TURN"}
      chip={pendingConfirms.length > 0 ? `${pendingConfirms.length} PENDING` : "CLEAR"}
      chipTone={pendingConfirms.length > 0 ? "warn" : "signal"}
      onPanelHover={(h) => setHoveredLeader(h ? "waiting" : null)}
      style={mobile ? undefined : { position: "absolute", left: 392, top: 648, width: 656, height: 224 }}
      footer={
        pendingConfirms.length > 0 ? (
          <>
            <span className="font-mono text-[9.5px] text-[var(--warn)]">
              TIER-2/3 EXPLICIT CONFIRMATION ENFORCED
            </span>
            <button type="button" className="hud-btn warn" onClick={() => setActiveTab("approvals")}>
              OPEN QUEUE ({pendingConfirms.length})
            </button>
          </>
        ) : (
          <form onSubmit={sendQuick} className="flex w-full items-center gap-2" data-interactive="true">
            <input
              type="text"
              value={quickPrompt}
              onChange={(e) => setQuickPrompt(e.target.value)}
              placeholder="Ask JARVIS directly (English / தமிழ் / Tanglish)..."
              className="hud-input flex-1"
            />
            <button type="submit" disabled={sending || !quickPrompt.trim()} className="hud-btn primary">
              <Cpu className="h-3 w-3" /> SEND
            </button>
          </form>
        )
      }
    >
      {pendingConfirms.length > 0 ? (
        <div className="space-y-1.5">
          {pendingConfirms.slice(0, 3).map((req) => (
            <div
              key={req.request_id}
              className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className={`hud-chip ${req.risk_tier === "restricted" ? "alert" : "warn"}`}>
                    {req.tool_name}
                  </span>
                  <span className="truncate text-xs text-[var(--text)]">{req.summary}</span>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5" data-interactive="true">
                <button
                  type="button"
                  className="hud-btn danger"
                  onClick={(e) => {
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
                    spawnBurst(e.clientX, e.clientY, "var(--signal-hi)");
                    void resolveConfirmation(req.request_id, true);
                  }}
                >
                  APPROVE
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-1.5">
          {snapshot.transcripts.slice(-2).length === 0 ? (
            <p className="font-mono text-xs text-[var(--muted)]">
              &gt; No live turns yet. Click Core Reactor to Wake/Sleep or send a command below.
            </p>
          ) : (
            snapshot.transcripts.slice(-2).map((t, idx) => (
              <div
                key={idx}
                className="border-l-2 px-2.5 py-1 text-xs"
                style={{
                  borderColor: t.speaker === "user" ? "var(--signal)" : "var(--second)",
                  background: "var(--bg-input)",
                }}
              >
                <span className="mr-2 font-mono text-[9.5px] uppercase text-[var(--muted)]">
                  {t.speaker}:
                </span>
                <span className="text-[var(--text)]">{t.text}</span>
              </div>
            ))
          )}
        </div>
      )}
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        <div className="border-b border-[var(--line)] pb-2">
          <h1
            className="text-2xl font-medium tracking-tight text-[var(--text)]"
            style={{ fontFamily: "var(--chakra)" }}
          >
            {greetingPhrase()}
            <span style={{ color: "var(--signal)" }}>sir.</span>
          </h1>
          <p className="text-xs text-[var(--second)]">
            {snapshot.workflows_enabled} routines ON · {snapshot.tools_count} tools ready.{" "}
            <span style={{ color: pendingConfirms.length > 0 ? "var(--warn)" : "var(--signal)" }}>
              {pendingConfirms.length > 0
                ? `${pendingConfirms.length} need your OK.`
                : "All guardrails clear."}
            </span>
          </p>
        </div>
        <div className="py-2">
          <CoreReactor compact />
        </div>
        {renderWaitingPanel}
        {renderHardwareLimits}
        {renderSchedulePanel}
        {renderPulsePanel}
        {renderKnowledgeStats}
        {renderRoster}
        {renderActivity}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {/* 7 SVG Leader Lines connecting Core Reactor to Peripheral Panels */}
      <svg
        viewBox="0 0 1440 900"
        className="pointer-events-none absolute inset-0 h-[900px] w-[1440px] z-[2]"
      >
        {[
          { key: "limits" as const, d: "M372,184 L486,184 L574,256", lx: 416, ly: 176, label: "LIMITS", tx: 372, ty: 184 },
          { key: "schedule" as const, d: "M372,400 L506,400 L542,374", lx: 416, ly: 392, label: "SCHEDULE", tx: 372, ty: 400 },
          { key: "pulse" as const, d: "M372,626 L456,626 L576,496", lx: 392, ly: 618, label: "PULSE", tx: 372, ty: 626 },
          { key: "memory" as const, d: "M1068,184 L954,184 L866,256", lx: 992, ly: 176, label: "MEMORY", tx: 1068, ty: 184 },
          { key: "roster" as const, d: "M1068,400 L934,400 L898,374", lx: 992, ly: 392, label: "ROSTER", tx: 1068, ty: 400 },
          { key: "activity" as const, d: "M1068,626 L984,626 L864,496", lx: 992, ly: 618, label: "ACTIVITY", tx: 1068, ty: 626 },
          { key: "waiting" as const, d: "M720,648 L720,574", lx: 730, ly: 618, label: "WAITING", tx: 720, ty: 648 },
        ].map((line) => {
          const active = hoveredLeader === line.key;
          return (
            <g key={line.key}>
              <path
                d={line.d}
                fill="none"
                stroke={active ? "var(--signal)" : "var(--signal-dim)"}
                strokeWidth={active ? 1.5 : 1}
                opacity={active ? 1 : 0.72}
              />
              <rect
                x={line.tx - 3}
                y={line.ty - 3}
                width="6"
                height="6"
                fill={active ? "var(--signal-hi)" : "var(--signal-dim)"}
              />
              <text
                x={line.lx}
                y={line.ly}
                fill={active ? "var(--signal-hi)" : "var(--muted)"}
                fontFamily="JetBrains Mono, monospace"
                fontSize="8.5"
                letterSpacing="0.14em"
              >
                {line.label}
              </text>
            </g>
          );
        })}
      </svg>

      {/* Greeting Header (x:392, y:84, w:656) */}
      <div className="absolute left-[392px] top-[76px] w-[656px] text-center z-10">
        <h1
          className="text-[32px] font-medium leading-tight tracking-[-0.01em] text-[var(--text)]"
          style={{ fontFamily: "var(--chakra)" }}
        >
          {greetingPhrase()}
          <span style={{ color: "var(--signal)" }}>sir.</span>
        </h1>
        <p className="mt-0.5 text-[14.5px] font-light text-[var(--second)]">
          {snapshot.workflows_enabled} active routines · {snapshot.tools_count} tools ready.{" "}
          <span style={{ color: pendingConfirms.length > 0 ? "var(--warn)" : "var(--signal)" }}>
            {pendingConfirms.length > 0
              ? `${pendingConfirms.length} need your OK.`
              : "All guardrails standing by."}
          </span>
        </p>
      </div>

      {/* Central Core Reactor (x:485, y:158, w:470) */}
      <div className="absolute left-[485px] top-[158px] flex w-[470px] flex-col items-center justify-center z-10">
        <CoreReactor />
      </div>

      {/* Peripheral 6 Panels + Bottom Waiting Queue */}
      {renderHardwareLimits}
      {renderSchedulePanel}
      {renderPulsePanel}
      {renderKnowledgeStats}
      {renderRoster}
      {renderActivity}
      {renderWaitingPanel}
    </div>
  );
};
