import React, { useCallback, useEffect, useState } from "react";
import {
  Camera,
  Eye,
  ExternalLink,
  Globe,
  Lock,
  Moon,
  Pause,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  Send,
  SkipBack,
  SkipForward,
  Sun,
  X,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type {
  AuditRow,
  PcStatusData,
  StartMenuAppItem,
  SubsystemId,
} from "../types";
import { GenerativeChatCard } from "../components/GenerativeChatCards";
import { HudPanel } from "../components/HudPanel";
import { MeterBar, TopologySvg } from "../components/HudWidgets";

interface SystemsViewProps {
  mobile?: boolean;
}

export const SystemsView: React.FC<SystemsViewProps> = ({ mobile = false }) => {
  const {
    snapshot,
    selectedSubsystem,
    setSelectedSubsystem,
    setActiveTab,
    inlineCards,
    dismissInlineCard,
    sessionAction,
    reconnectBrain,
    refreshSnapshot,
    pushToast,
    lastEventCounter,
  } = useJarvis();

  const [inspectorTab, setInspectorTab] = useState<"engine" | "apps" | "hardware">("engine");
  const [pc, setPc] = useState<PcStatusData | null>(null);
  const [apps, setApps] = useState<StartMenuAppItem[]>([]);
  const [appFilter, setAppFilter] = useState("");
  const [recentHandoffs, setRecentHandoffs] = useState<AuditRow[]>([]);
  const [chatPrompt, setChatPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [volDraft, setVolDraft] = useState(50);
  const [brightDraft, setBrightDraft] = useState(80);
  const [navUrl, setNavUrl] = useState("https://example.com");
  const [visionTarget, setVisionTarget] = useState(snapshot.vision?.target || "primary");
  const [visionTick, setVisionTick] = useState(0);

  const loadData = useCallback(async () => {
    try {
      const [pcRes, appsRes, audRes] = await Promise.all([
        api<PcStatusData>("/api/pc/status"),
        api<{ apps: StartMenuAppItem[] }>("/api/pc/apps"),
        api<{ entries: AuditRow[] }>("/api/audit?limit=12"),
      ]);
      setPc(pcRes);
      setApps(appsRes.apps ?? []);
      setRecentHandoffs(audRes.entries ?? []);
      if (pcRes?.volume?.level !== null && pcRes?.volume?.level !== undefined) {
        setVolDraft(pcRes.volume.level);
      }
      if (pcRes?.brightness?.level !== null && pcRes?.brightness?.level !== undefined) {
        setBrightDraft(pcRes.brightness.level);
      }
    } catch {
      /* ignore transient refresh error */
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData, lastEventCounter]);

  const subsystems: Array<{
    id: SubsystemId;
    name: string;
    model: string;
    status: string;
    pct: number;
    summary: string;
    tools: string[];
  }> = [
    {
      id: "jarvis_voice",
      name: "JARVIS VOICE",
      model: "Gemini 4 Live",
      status: snapshot.is_offline ? "STANDBY" : snapshot.state.toUpperCase(),
      pct: snapshot.is_offline ? 25 : 82,
      summary: `Voice preset ${snapshot.voice_name} · ${snapshot.language_mode} · EchoGuard ${snapshot.echo_guard_mode}`,
      tools: ["Audio Duplex", "Barge-In", "Tamil/Tanglish", "TTFA Telemetry"],
    },
    {
      id: "ollama_local",
      name: "OLLAMA FALLBACK",
      model: snapshot.ollama_model,
      status: snapshot.is_offline ? "ACTIVE" : "READY",
      pct: snapshot.is_offline ? 88 : 34,
      summary: `Zero-cost offline brain using ${snapshot.ollama_model} with SAPI5 / faster-whisper`,
      tools: ["Local Inference", "Tool Calling", "Auto-Recover"],
    },
    {
      id: "tool_engine",
      name: "TOOL ENGINE",
      model: `${snapshot.tools_count} Registered`,
      status: snapshot.safety_preset.toUpperCase(),
      pct: 68,
      summary: `Enforces 3-tier confirmation, PathGuard sandboxing, shell denylist & SQLite WAL audit.`,
      tools: ["Windows System", "Start Apps", "Files & Recycle Bin", "PowerShell"],
    },
    {
      id: "memory_rag",
      name: "MEMORY & RAG",
      model: `${snapshot.rag_stats.doc_count} Docs`,
      status: snapshot.incognito ? "INCOGNITO" : "INDEXED",
      pct: snapshot.incognito ? 15 : 64,
      summary: `${snapshot.rag_stats.chunk_count} FTS5 + multilingual-e5-small ONNX chunks`,
      tools: ["Profile Facts", "Session Episodes", "FTS5 + Cosine RRF"],
    },
    {
      id: "mcp_mesh",
      name: "MCP & CONNECTORS",
      model: `${snapshot.mcp_connected} MCP / ${snapshot.plugins_loaded} PLUGINS`,
      status: "HOT-RELOAD",
      pct: 48,
      summary: `Supports local Python plugins, stdio/HTTP MCP servers & custom REST webhooks`,
      tools: ["Plugin Loader", "MCP Adapter", "Connector Vault"],
    },
    {
      id: "workspace_mail",
      name: "GMAIL & WORKSPACE",
      model: `${snapshot.tools_count > 51 ? "10 WORKSPACE TOOLS" : "OAUTH2 / IMAP"}`,
      status: snapshot.tools_count > 51 ? "CONNECTED" : "READY",
      pct: snapshot.tools_count > 51 ? 74 : 24,
      summary: `Real Gmail (App Password IMAP/SMTP + OAuth2), Calendar, Drive, Contacts & Tasks`,
      tools: ["conn_gmail_*", "conn_gcal_*", "conn_gdrive_files", "conn_google_people_tasks"],
    },
    {
      id: "screen_vision",
      name: "SCREEN VISION",
      model: snapshot.vision?.target || "primary",
      status: snapshot.vision?.enabled ? "STREAMING" : "TIER-3 OFF",
      pct: snapshot.vision?.enabled ? 76 : 12,
      summary: `Opt-in screen capture (${snapshot.vision?.frames_sent ?? 0} frames, sensitive window guard)`,
      tools: ["Diff Throttling", "Privacy Guard", "look_at_screen"],
    },
    {
      id: "browser_cdp",
      name: "BROWSER CDP",
      model: "Edge / Chrome",
      status: pc?.browser_cdp?.connected ? "CONNECTED" : "IDLE",
      pct: pc?.browser_cdp?.connected ? 70 : 18,
      summary: `Isolated browser profile on CDP port ${pc?.browser_cdp?.cdp_port ?? 9222}`,
      tools: ["Tabs Control", "DOM Inspect", "Safe Navigate"],
    },
  ];

  const activeSub = subsystems.find((s) => s.id === selectedSubsystem) ?? subsystems[0];
  const filteredApps = apps
    .filter((a) => !appFilter.trim() || a.name.toLowerCase().includes(appFilter.toLowerCase()))
    .slice(0, 28);

  const sendChat = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = chatPrompt.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await api("/api/session/text", { method: "POST", body: { text } });
      setChatPrompt("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed sending message", "error");
    } finally {
      setSending(false);
    }
  };

  const renderRoster = (
    <HudPanel
      title="SUBSYSTEM ROSTER"
      chip={`${subsystems.length} NODES`}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 340, height: 788 }}
    >
      <div className="space-y-2">
        {subsystems.map((sub) => {
          const active = sub.id === activeSub.id;
          return (
            <button
              key={sub.id}
              type="button"
              onClick={() => setSelectedSubsystem(sub.id)}
              className={`w-full border p-2.5 text-left transition-colors ${
                active
                  ? "border-[var(--signal)] bg-[var(--accent-glow)]"
                  : "border-[var(--line)] bg-[var(--bg-input)] hover:border-[var(--signal-dim)]"
              }`}
            >
              <div className="flex items-center justify-between">
                <span
                  className="text-xs font-semibold tracking-wider text-[var(--text)]"
                  style={{ fontFamily: "var(--chakra)" }}
                >
                  {sub.name}
                </span>
                <span className="hud-chip">{sub.status}</span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-[var(--second)]">{sub.model}</div>
              <div className="mt-2">
                <MeterBar value={sub.pct} segments={24} />
              </div>
            </button>
          );
        })}
      </div>
    </HudPanel>
  );

  const renderInspector = (
    <HudPanel
      title={`INSPECTOR · ${activeSub.name}`}
      chip={activeSub.status}
      style={mobile ? undefined : { position: "absolute", left: 392, top: 84, width: 656, height: 380 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          {(["engine", "apps", "hardware"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setInspectorTab(t)}
              className={`hud-btn ${inspectorTab === t ? "primary" : ""}`}
            >
              {t === "engine" ? "ENGINE / VISION" : t === "apps" ? "APPS & CDP" : "VOLUME / POWER"}
            </button>
          ))}
        </div>
      }
    >
      {inspectorTab === "engine" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div
                className="text-2xl font-medium tracking-wider text-[var(--signal-hi)]"
                style={{ fontFamily: "var(--chakra)" }}
              >
                {activeSub.name}
              </div>
              <p className="mt-0.5 text-xs text-[var(--second)]">{activeSub.summary}</p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {activeSub.id === "workspace_mail" && (
                <button
                  type="button"
                  className="hud-btn primary"
                  onClick={() => {
                    setActiveTab("command");
                    window.setTimeout(() => {
                      window.dispatchEvent(new CustomEvent("jarvis:open-workspace"));
                    }, 20);
                  }}
                >
                  OPEN WORKSPACE &amp; MAIL
                </button>
              )}
              <button
                type="button"
                className="hud-btn"
                onClick={() => void reconnectBrain()}
              >
                <RefreshCw className="h-3 w-3" /> RECONNECT BRAIN
              </button>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {activeSub.tools.map((tl) => (
              <span key={tl} className="hud-chip muted">
                {tl}
              </span>
            ))}
          </div>

          {/* Live Brain Language / Thinking / Vision Quick Bar */}
          <div className="grid grid-cols-1 gap-2 border-t border-[var(--line)] pt-3 sm:grid-cols-3 text-xs">
            <div>
              <div className="mb-1 font-mono text-[9.5px] text-[var(--muted)]">LANGUAGE MODE</div>
              <div className="flex gap-1">
                {(["adaptive", "english", "tamil"] as const).map((lang) => (
                  <button
                    key={lang}
                    type="button"
                    onClick={() => void sessionAction("language", { mode: lang })}
                    className={`hud-btn flex-1 ${snapshot.language_mode === lang ? "primary" : ""}`}
                  >
                    {lang === "tamil" ? "தமிழ்" : lang.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="mb-1 font-mono text-[9.5px] text-[var(--muted)]">VISION CAPTURE</div>
              <div className="flex gap-1">
                <input
                  type="text"
                  value={visionTarget}
                  onChange={(e) => setVisionTarget(e.target.value)}
                  className="hud-input w-20 min-w-0 flex-1 text-xs"
                  aria-label="Vision capture target"
                />
                <button
                  type="button"
                  onClick={async () => {
                    const act = snapshot.vision?.enabled ? "stop" : "start";
                    await api(`/api/vision/${act}`, {
                      method: "POST",
                      body: { target: visionTarget },
                    });
                    await refreshSnapshot();
                    setVisionTick((k) => k + 1);
                  }}
                  className={`hud-btn ${snapshot.vision?.enabled ? "danger" : "primary"}`}
                >
                  <Eye className="h-3 w-3" /> {snapshot.vision?.enabled ? "STOP" : "START"}
                </button>
                <button
                  type="button"
                  onClick={() => setVisionTick((k) => k + 1)}
                  className="hud-btn"
                  title="Refresh vision snapshot"
                >
                  <Camera className="h-3 w-3" />
                </button>
              </div>
            </div>

            <div>
              <div className="mb-1 font-mono text-[9.5px] text-[var(--muted)]">LIVE MEDIA SESSION</div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => void api("/api/pc/media", { method: "POST", body: { action: "prev" } })}
                >
                  <SkipBack className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  className="hud-btn primary"
                  onClick={() =>
                    void api("/api/pc/media", {
                      method: "POST",
                      body: {
                        action: pc?.media?.playback_status === "Playing" ? "pause" : "play",
                      },
                    }).then(() => loadData())
                  }
                >
                  {pc?.media?.playback_status === "Playing" ? (
                    <Pause className="h-3 w-3" />
                  ) : (
                    <Play className="h-3 w-3" />
                  )}
                </button>
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => void api("/api/pc/media", { method: "POST", body: { action: "next" } })}
                >
                  <SkipForward className="h-3 w-3" />
                </button>
                <span className="truncate font-mono text-[10px] text-[var(--text)]">
                  {pc?.media?.has_session ? pc.media.title : "Idle"}
                </span>
              </div>
            </div>
          </div>

          {snapshot.vision?.enabled && (
            <div className="flex items-center gap-3 border border-[var(--line)] bg-[var(--void)] p-2">
              <img
                src={`/api/vision/preview.jpg?t=${visionTick}`}
                alt="Screen vision preview"
                className="h-20 w-36 object-cover border border-[var(--line)]"
              />
              <div className="font-mono text-[10px] text-[var(--second)]">
                <div>TARGET: {snapshot.vision.target}</div>
                <div>FRAMES SENT: {snapshot.vision.frames_sent ?? 0}</div>
                <div>SENSITIVE SKIPPED: {snapshot.vision.frames_skipped_sensitive ?? 0}</div>
              </div>
            </div>
          )}
        </div>
      )}

      {inspectorTab === "apps" && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] text-[var(--second)]">
                START MENU APPS ({apps.length})
              </span>
              <input
                type="text"
                value={appFilter}
                onChange={(e) => setAppFilter(e.target.value)}
                placeholder="Filter app..."
                className="hud-input w-36 py-1 text-xs"
              />
            </div>
            <div className="flex max-h-48 flex-wrap gap-1 overflow-y-auto">
              {filteredApps.map((app) => (
                <button
                  key={app.id}
                  type="button"
                  onClick={async () => {
                    await api("/api/pc/apps/launch", {
                      method: "POST",
                      body: { app_name: app.name },
                    });
                    pushToast(`Launch requested: ${app.name}`, "info");
                    void loadData();
                  }}
                  className="hud-btn"
                >
                  {app.name}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] text-[var(--second)]">
                RUNNING WINDOWS ({pc?.windows?.length ?? 0}) &amp; BROWSER CDP
              </span>
              <button
                type="button"
                className="hud-btn"
                onClick={() =>
                  void api("/api/pc/browser", { method: "POST", body: { action: "launch" } }).then(
                    () => loadData()
                  )
                }
              >
                <Globe className="h-3 w-3" /> LAUNCH CDP
              </button>
            </div>
            <div className="flex gap-1">
              <input
                type="text"
                value={navUrl}
                onChange={(e) => setNavUrl(e.target.value)}
                className="hud-input flex-1 text-xs"
              />
              <button
                type="button"
                className="hud-btn primary"
                onClick={() =>
                  void api("/api/pc/browser", {
                    method: "POST",
                    body: { action: "navigate", url: navUrl },
                  })
                }
              >
                <ExternalLink className="h-3 w-3" /> GO
              </button>
            </div>
            <div className="max-h-36 space-y-1 overflow-y-auto">
              {(pc?.windows ?? []).slice(0, 8).map((w) => (
                <div
                  key={w.hwnd}
                  className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-2 py-1"
                >
                  <span className="truncate font-mono text-[10px] text-[var(--text)]">
                    {w.process_name}: {w.title}
                  </span>
                  <div className="flex shrink-0 gap-1">
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() =>
                        void api("/api/pc/windows/focus", {
                          method: "POST",
                          body: { hwnd: w.hwnd },
                        })
                      }
                    >
                      FOCUS
                    </button>
                    <button
                      type="button"
                      className="hud-btn danger"
                      onClick={() =>
                        void api("/api/pc/windows/close", {
                          method: "POST",
                          body: { hwnd: w.hwnd },
                        })
                      }
                    >
                      <X className="h-2.5 w-2.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {inspectorTab === "hardware" && (
        <div className="space-y-4 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="border border-[var(--line)] bg-[var(--bg-input)] p-3">
              <div className="mb-1 flex justify-between font-mono text-[10px] text-[var(--second)]">
                <span>SPEAKER VOLUME</span>
                <span>{volDraft}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={100}
                value={volDraft}
                onChange={(e) => setVolDraft(Number(e.target.value))}
                onMouseUp={() =>
                  void api("/api/pc/volume", { method: "POST", body: { level: volDraft } })
                }
                className="w-full accent-[var(--signal)]"
              />
            </div>

            <div className="border border-[var(--line)] bg-[var(--bg-input)] p-3">
              <div className="mb-1 flex justify-between font-mono text-[10px] text-[var(--second)]">
                <span className="inline-flex items-center gap-1">
                  <Sun className="h-3 w-3" /> BRIGHTNESS
                </span>
                <span>{brightDraft}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={100}
                value={brightDraft}
                onChange={(e) => setBrightDraft(Number(e.target.value))}
                onMouseUp={() =>
                  void api("/api/pc/brightness", { method: "POST", body: { level: brightDraft } })
                }
                className="w-full accent-[var(--signal)]"
              />
            </div>
          </div>

          <div className="border border-[var(--alert)]/40 bg-[var(--bg-input)] p-3">
            <div className="mb-2 font-mono text-[10px] text-[var(--warn)]">
              TIER-3 PROTECTED POWER ACTIONS (2X CONFIRMATION ENFORCED)
            </div>
            <div className="grid grid-cols-4 gap-2">
              {[
                { id: "lock", label: "LOCK", icon: Lock },
                { id: "sleep", label: "SLEEP", icon: Moon },
                { id: "restart", label: "RESTART", icon: RotateCcw },
                { id: "shutdown", label: "SHUTDOWN", icon: Power },
              ].map((p) => {
                const Icon = p.icon;
                return (
                  <button
                    key={p.id}
                    type="button"
                    className="hud-btn big danger"
                    onClick={() => void api("/api/pc/power", { method: "POST", body: { action: p.id } })}
                  >
                    <Icon className="h-3.5 w-3.5" /> {p.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </HudPanel>
  );

  const renderTranscript = (
    <HudPanel
      title="LIVE TRANSCRIPT & VOICE CHAT"
      chip={`${snapshot.transcripts.length} TURNS`}
      style={mobile ? undefined : { position: "absolute", left: 392, top: 480, width: 656, height: 392 }}
      footer={
        <form onSubmit={sendChat} className="flex w-full items-center gap-2" data-interactive="true">
          <input
            type="text"
            value={chatPrompt}
            onChange={(e) => setChatPrompt(e.target.value)}
            placeholder="Message JARVIS in English, தமிழ், or Tanglish..."
            className="hud-input flex-1"
          />
          <button type="submit" disabled={sending || !chatPrompt.trim()} className="hud-btn big primary">
            <Send className="h-3.5 w-3.5" /> SEND
          </button>
        </form>
      }
    >
      <div className="space-y-2">
        {snapshot.transcripts.length === 0 ? (
          <div className="py-10 text-center font-mono text-xs text-[var(--muted)]">
            &gt; No live transcript yet. Speak into mic or enter a prompt below.
          </div>
        ) : (
          snapshot.transcripts.map((item, idx) => {
            const attached = inlineCards.filter((c) => c.transcriptAnchor <= idx + 1 && c.transcriptAnchor >= idx);
            return (
              <div key={idx} className="space-y-1">
                <div
                  className="border-l-2 px-3 py-1.5 text-xs"
                  style={{
                    borderColor: item.speaker === "user" ? "var(--signal)" : "var(--second)",
                    background: "var(--bg-input)",
                  }}
                >
                  <div className="mb-0.5 flex items-center justify-between font-mono text-[9.5px] uppercase text-[var(--muted)]">
                    <span>{item.speaker}</span>
                    {item.language && <span>{item.language}</span>}
                  </div>
                  <div className="whitespace-pre-wrap text-[var(--text)]">{item.text}</div>
                </div>
                {item.speaker === "jarvis" &&
                  attached.map((card) => (
                    <GenerativeChatCard
                      key={card.id}
                      card={card}
                      onDismiss={dismissInlineCard}
                    />
                  ))}
              </div>
            );
          })
        )}
      </div>
    </HudPanel>
  );

  const renderTopology = (
    <HudPanel
      title="ORG / SIGNAL TOPOLOGY"
      chip="LIVE PACKETS"
      style={mobile ? undefined : { position: "absolute", left: 1068, top: 84, width: 340, height: 420 }}
    >
      <TopologySvg
        activeNode={activeSub.id === "workspace_mail" ? "mcp_mesh" : activeSub.id}
        reducedMotion={snapshot.reduced_motion}
      />
    </HudPanel>
  );

  const renderHandoffs = (
    <HudPanel
      title="RECENT HANDOFFS & TOOLS"
      chip={`${recentHandoffs.length}`}
      style={mobile ? undefined : { position: "absolute", left: 1068, top: 520, width: 340, height: 352 }}
    >
      <div className="space-y-1.5 font-mono text-[10.5px]">
        {recentHandoffs.length === 0 ? (
          <div className="text-[var(--muted)]">&gt; No tool executions logged yet.</div>
        ) : (
          recentHandoffs.map((h) => (
            <div key={h.id} className="border-b border-[var(--line)]/60 pb-1.5">
              <div className="flex justify-between">
                <span className="font-medium text-[var(--signal-hi)]">{h.tool_name}</span>
                <span className="tabular text-[9.5px] text-[var(--muted)]">{h.duration_ms}ms</span>
              </div>
              <div className="truncate text-[10px] text-[var(--second)]">
                {h.decision} ({h.risk_tier}) → {h.outcome}
              </div>
            </div>
          ))
        )}
      </div>
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        {renderInspector}
        {renderTranscript}
        {renderRoster}
        {renderTopology}
        {renderHandoffs}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {renderRoster}
      {renderInspector}
      {renderTranscript}
      {renderTopology}
      {renderHandoffs}
    </div>
  );
};
