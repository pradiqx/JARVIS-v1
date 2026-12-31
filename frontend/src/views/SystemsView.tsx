import React, { useCallback, useEffect, useState } from "react";
import {
  Camera,
  ExternalLink,
  Eye,
  Lock,
  Mic,
  MicOff,
  Moon,
  Pause,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  SkipBack,
  SkipForward,
  Sun,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { PcStatusData, StartMenuAppItem } from "../types";

interface SystemsViewProps {
  mobile?: boolean;
}

interface AudioDevRow {
  spec: string;
  index: number;
  name: string;
}

interface PluginRow {
  id: string;
  name: string;
  version?: string;
  enabled: boolean;
  status: string;
  tools?: string[];
  error?: string;
}

interface McpRow {
  id: string;
  transport: string;
  enabled: boolean;
  status: string;
  tool_count: number;
  target?: string;
  error?: string;
}

interface RestConnectorRow {
  id: string;
  name: string;
  enabled: boolean;
  status: string;
  tool_names?: string[];
  error?: string;
}

interface SettingsSubset {
  audio?: {
    input_device?: string | number | null;
    output_device?: string | number | null;
    echo_guard_mode?: string;
  };
}

const RELEVANT_EVENTS = new Set(["snapshot", "vision", "tool_res", "rag", "state", "confirm_resp"]);

function statusBadgeClass(status: string): string {
  const s = status.toLowerCase();
  if (s === "error" || s === "failed" || s === "missing_secrets") return "badge error";
  if (s === "connected" || s === "loaded" || s === "active" || s === "ready") return "badge ok";
  if (s === "connecting" || s === "warning") return "badge warn";
  return "badge";
}

const SYS_CARD_DEFAULT_ORDER = ["audio", "pc", "screen", "extensions", "apps"] as const;
type SysCardId = (typeof SYS_CARD_DEFAULT_ORDER)[number];

const SYS_DEFAULT_SPANS: Record<SysCardId, number> = {
  audio: 1,
  pc: 1,
  screen: 1,
  extensions: 1,
  apps: 2,
};

const SYS_SPAN_CLASS: Record<number, string> = {
  1: "lg:col-span-1",
  2: "lg:col-span-2",
};

function sysSpanClass(spans: Record<string, number> | undefined, id: SysCardId): string {
  const raw = spans?.[id];
  const value =
    typeof raw === "number" && Number.isFinite(raw) ? Math.round(raw) : SYS_DEFAULT_SPANS[id];
  const clamped = Math.max(1, Math.min(2, value));
  return SYS_SPAN_CLASS[clamped] ?? "lg:col-span-1";
}

function sortSysCards(
  ids: SysCardId[],
  layout?: { order?: Record<string, string[]>; hidden?: string[]; pinned?: string[] }
): SysCardId[] {
  const hiddenSet = new Set(layout?.hidden ?? []);
  const pinnedSet = new Set(layout?.pinned ?? []);
  const orderList = layout?.order?.systems ?? [];
  const orderIndex = new Map(orderList.map((id, idx) => [id, idx]));
  const defaultIndex = new Map(SYS_CARD_DEFAULT_ORDER.map((id, idx) => [id, idx]));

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

export const SystemsView: React.FC<SystemsViewProps> = () => {
  const {
    loaded,
    snapshot,
    sessionAction,
    refreshSnapshot,
    pushToast,
    lastEventCounter,
    lastEventType,
    guiState,
  } = useJarvis();

  const [audioInputs, setAudioInputs] = useState<AudioDevRow[]>([]);
  const [audioOutputs, setAudioOutputs] = useState<AudioDevRow[]>([]);
  const [audioLoaded, setAudioLoaded] = useState(false);
  const [selectedIn, setSelectedIn] = useState("");
  const [selectedOut, setSelectedOut] = useState("");
  const [audioMode, setAudioMode] = useState<string>("");

  const [pc, setPc] = useState<PcStatusData | null>(null);
  const [volDraft, setVolDraft] = useState<number | null>(null);
  const [brightDraft, setBrightDraft] = useState<number | null>(null);

  const [apps, setApps] = useState<StartMenuAppItem[]>([]);
  const [appFilter, setAppFilter] = useState("");
  const [navUrl, setNavUrl] = useState("");

  const [visionTarget, setVisionTarget] = useState("");
  const [visionTick, setVisionTick] = useState(0);

  const [plugins, setPlugins] = useState<PluginRow[]>([]);
  const [mcpServers, setMcpServers] = useState<McpRow[]>([]);
  const [restConnectors, setRestConnectors] = useState<RestConnectorRow[]>([]);
  const [extLoaded, setExtLoaded] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const loadAudioAndSettings = useCallback(async () => {
    try {
      const [devs, cfg] = await Promise.all([
        api<{ inputs: AudioDevRow[]; outputs: AudioDevRow[] }>("/api/audio/devices"),
        api<SettingsSubset>("/api/settings"),
      ]);
      setAudioInputs(devs.inputs ?? []);
      setAudioOutputs(devs.outputs ?? []);
      setSelectedIn(cfg.audio?.input_device != null ? String(cfg.audio.input_device) : "");
      setSelectedOut(cfg.audio?.output_device != null ? String(cfg.audio.output_device) : "");
      setAudioMode(cfg.audio?.echo_guard_mode ?? "");
      setAudioLoaded(true);
    } catch {
      /* keep real loaded state unchanged */
    }
  }, []);

  const loadPcAndApps = useCallback(async () => {
    try {
      const [pcRes, appsRes] = await Promise.all([
        api<PcStatusData>("/api/pc/status"),
        api<{ apps: StartMenuAppItem[] }>("/api/pc/apps"),
      ]);
      setPc(pcRes);
      setApps(appsRes.apps ?? []);
      setVolDraft(
        pcRes?.volume?.level !== null && pcRes?.volume?.level !== undefined
          ? pcRes.volume.level
          : null
      );
      setBrightDraft(
        pcRes?.brightness?.level !== null && pcRes?.brightness?.level !== undefined
          ? pcRes.brightness.level
          : null
      );
    } catch {
      /* ignore transient fetch failure */
    }
  }, []);

  const loadExtensions = useCallback(async () => {
    try {
      const [plugRes, mcpRes, extRes] = await Promise.all([
        api<{ plugins: PluginRow[] }>("/api/plugins"),
        api<{ servers: McpRow[] }>("/api/mcp"),
        api<{ rest_connectors?: RestConnectorRow[] }>("/api/extensions/overview"),
      ]);
      setPlugins(plugRes.plugins ?? []);
      setMcpServers(mcpRes.servers ?? []);
      setRestConnectors(extRes.rest_connectors ?? []);
      setExtLoaded(true);
    } catch {
      /* ignore transient fetch failure */
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    await Promise.all([loadAudioAndSettings(), loadPcAndApps(), loadExtensions()]);
    setRefreshing(false);
  }, [loadAudioAndSettings, loadPcAndApps, loadExtensions]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (loaded && !visionTarget && snapshot.vision?.target) {
      setVisionTarget(snapshot.vision.target);
    }
  }, [loaded, snapshot.vision?.target, visionTarget]);

  useEffect(() => {
    if (loaded && !audioMode && snapshot.echo_guard_mode) {
      setAudioMode(snapshot.echo_guard_mode);
    }
  }, [loaded, audioMode, snapshot.echo_guard_mode]);

  useEffect(() => {
    if (lastEventCounter > 0 && RELEVANT_EVENTS.has(lastEventType)) {
      void loadPcAndApps();
      if (lastEventType === "snapshot" || lastEventType === "tool_res") {
        void loadExtensions();
      }
      if (lastEventType === "vision") {
        setVisionTick((k) => k + 1);
      }
    }
  }, [lastEventCounter, lastEventType, loadPcAndApps, loadExtensions]);

  const updateAudioSetting = async (patch: Record<string, unknown>, msg?: string) => {
    try {
      await api("/api/settings", { method: "PATCH", body: { audio: patch } });
      await refreshSnapshot();
      if (msg) pushToast(msg, "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed updating audio settings", "error");
    }
  };

  const commitVolume = async (level: number) => {
    try {
      const res = await api<{ level: number; muted: boolean }>("/api/pc/volume", {
        method: "POST",
        body: { level },
      });
      setPc((prev) =>
        prev ? { ...prev, volume: { ...prev.volume, level: res.level, muted: res.muted } } : prev
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed setting volume", "error");
    }
  };

  const toggleMuteVolume = async () => {
    if (!pc) return;
    try {
      const res = await api<{ level: number; muted: boolean }>("/api/pc/volume", {
        method: "POST",
        body: { muted: !pc.volume.muted },
      });
      setPc((prev) =>
        prev ? { ...prev, volume: { ...prev.volume, level: res.level, muted: res.muted } } : prev
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed toggling mute", "error");
    }
  };

  const commitBrightness = async (level: number) => {
    try {
      const res = await api<{ level: number }>("/api/pc/brightness", {
        method: "POST",
        body: { level },
      });
      setPc((prev) =>
        prev ? { ...prev, brightness: { ...prev.brightness, level: res.level } } : prev
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed setting brightness", "error");
    }
  };

  const sendMediaAction = async (action: "play" | "pause" | "next" | "previous") => {
    try {
      await api("/api/pc/media", { method: "POST", body: { action } });
      await loadPcAndApps();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Media action failed", "error");
    }
  };

  const effectiveAudioMode = audioMode || (loaded ? snapshot.echo_guard_mode : "");
  const windows = pc?.windows ?? [];
  const browserConnected = Boolean(pc?.browser_cdp?.connected);
  const browserTabs = browserConnected ? pc?.browser_cdp?.tabs ?? [] : [];
  const showAppsCard = windows.length > 0 || browserConnected || apps.length > 0;
  const filteredApps = apps
    .filter((a) => !appFilter.trim() || a.name.toLowerCase().includes(appFilter.toLowerCase()))
    .slice(0, 24);

  const pluginsLoadedCount = plugins.filter(
    (p) => p.enabled && p.status.toLowerCase() === "loaded"
  ).length;
  const mcpConnectedCount = mcpServers.filter(
    (s) => s.status.toLowerCase() === "connected"
  ).length;
  const restConnectedCount = restConnectors.filter(
    (r) => r.status.toLowerCase() === "connected"
  ).length;
  const hasAnyExtension =
    plugins.length > 0 || mcpServers.length > 0 || restConnectors.length > 0;

  const layout = guiState?.layout;
  const availableCardIds: SysCardId[] = ["audio", "pc", "screen", "extensions"];
  if (showAppsCard) availableCardIds.push("apps");
  const visibleCardIds = sortSysCards(availableCardIds, layout);

  const renderCard = (cardId: SysCardId) => {
    const spanClass = sysSpanClass(layout?.spans, cardId);
    switch (cardId) {
      case "audio":
        return (
          <section
            key="audio"
            data-jarvis-id="card-sys-audio"
            data-jarvis-label="Audio"
            className={`card space-y-4 p-4 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Audio</h2>
              {loaded && (
                <button
                  type="button"
                  data-jarvis-id="btn-sys-mic-mute"
                  data-jarvis-label={snapshot.muted ? "Unmute microphone" : "Mute microphone"}
                  className={`btn hud-btn ${snapshot.muted ? "btn-danger danger" : ""}`}
                  onClick={() => void sessionAction(snapshot.muted ? "unmute" : "mute")}
                >
                  {snapshot.muted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
                  {snapshot.muted ? "Muted" : "Mic On"}
                </button>
              )}
            </div>

            {!audioLoaded && !loaded ? (
              <div className="text-xs text-[var(--muted)]">Loading audio devices...</div>
            ) : (
              <div className="space-y-3 text-xs">
                {effectiveAudioMode && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-[var(--muted)]">Mode</div>
                    <div className="tab-bar inline-flex flex-wrap gap-1">
                      {(
                        [
                          { id: "half_duplex", label: "System" },
                          { id: "adaptive_vad", label: "Adaptive" },
                          { id: "full_duplex", label: "Earbuds" },
                        ] as const
                      ).map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          data-jarvis-id={`btn-audio-mode-${m.id}`}
                          data-jarvis-label={`Audio mode: ${m.label}`}
                          className={`tab-item ${effectiveAudioMode === m.id ? "active" : ""}`}
                          onClick={() => {
                            setAudioMode(m.id);
                            void updateAudioSetting({ echo_guard_mode: m.id }, `Audio mode: ${m.label}`);
                          }}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="space-y-1">
                    <span className="block text-[11px] font-medium text-[var(--muted)]">Microphone</span>
                    <select
                      data-jarvis-id="select-audio-input"
                      data-jarvis-label="Microphone device"
                      value={selectedIn}
                      onChange={(e) => {
                        const val = e.target.value;
                        setSelectedIn(val);
                        void updateAudioSetting({ input_device: val });
                      }}
                      className="input hud-input w-full"
                    >
                      <option value="">System Default</option>
                      {audioInputs.map((d) => (
                        <option key={d.index} value={d.spec}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="space-y-1">
                    <span className="block text-[11px] font-medium text-[var(--muted)]">Speaker</span>
                    <select
                      data-jarvis-id="select-audio-output"
                      data-jarvis-label="Speaker device"
                      value={selectedOut}
                      onChange={(e) => {
                        const val = e.target.value;
                        setSelectedOut(val);
                        void updateAudioSetting({ output_device: val });
                      }}
                      className="input hud-input w-full"
                    >
                      <option value="">System Default</option>
                      {audioOutputs.map((d) => (
                        <option key={d.index} value={d.spec}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              </div>
            )}
          </section>
        );

      case "pc":
        return (
          <section
            key="pc"
            data-jarvis-id="card-sys-pc"
            data-jarvis-label="PC Controls"
            className={`card space-y-4 p-4 ${spanClass}`}
          >
            <h2 className="text-sm font-semibold text-[var(--text)]">PC</h2>

            {!pc ? (
              <div className="text-xs text-[var(--muted)]">Loading PC status...</div>
            ) : (
              <div className="space-y-4 text-xs">
                {volDraft !== null ? (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <button
                        type="button"
                        data-jarvis-id="btn-sys-volume-mute"
                        data-jarvis-label={pc.volume.muted ? "Unmute system volume" : "Mute system volume"}
                        className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text)]"
                        onClick={() => void toggleMuteVolume()}
                      >
                        {pc.volume.muted ? (
                          <VolumeX className="h-3.5 w-3.5 text-[var(--alert)]" />
                        ) : (
                          <Volume2 className="h-3.5 w-3.5" />
                        )}
                        {pc.volume.muted ? "Volume (Muted)" : "Volume"}
                      </button>
                      <span className="tabular font-mono text-[11px] text-[var(--text)]">
                        {volDraft}%
                      </span>
                    </div>
                    <input
                      type="range"
                      data-jarvis-id="slider-sys-volume"
                      data-jarvis-label="System volume"
                      min={0}
                      max={100}
                      value={volDraft}
                      onChange={(e) => setVolDraft(Number(e.target.value))}
                      onPointerUp={() => void commitVolume(volDraft)}
                      onKeyUp={() => void commitVolume(volDraft)}
                      className="w-full accent-[var(--accent)]"
                    />
                  </div>
                ) : pc.volume.error ? (
                  <div className="text-[11px] text-[var(--muted)]">{pc.volume.error}</div>
                ) : null}

                {brightDraft !== null && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
                        <Sun className="h-3.5 w-3.5" />
                        Brightness
                      </span>
                      <span className="tabular font-mono text-[11px] text-[var(--text)]">
                        {brightDraft}%
                      </span>
                    </div>
                    <input
                      type="range"
                      data-jarvis-id="slider-sys-brightness"
                      data-jarvis-label="Screen brightness"
                      min={0}
                      max={100}
                      value={brightDraft}
                      onChange={(e) => setBrightDraft(Number(e.target.value))}
                      onPointerUp={() => void commitBrightness(brightDraft)}
                      onKeyUp={() => void commitBrightness(brightDraft)}
                      className="w-full accent-[var(--accent)]"
                    />
                  </div>
                )}

                {pc.media?.has_session && (
                  <div className="flex items-center justify-between gap-3 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-2.5">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[var(--text)]">
                        {pc.media.title || pc.media.app_id || "Media"}
                      </div>
                      {pc.media.artist && (
                        <div className="truncate text-[11px] text-[var(--muted)]">
                          {pc.media.artist}
                        </div>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        data-jarvis-id="btn-media-prev"
                        data-jarvis-label="Previous track"
                        className="btn hud-btn"
                        aria-label="Previous track"
                        onClick={() => void sendMediaAction("previous")}
                      >
                        <SkipBack className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        data-jarvis-id="btn-media-play-pause"
                        data-jarvis-label={pc.media.playback_status === "Playing" ? "Pause media" : "Play media"}
                        className="btn btn-primary hud-btn primary"
                        aria-label={pc.media.playback_status === "Playing" ? "Pause" : "Play"}
                        onClick={() =>
                          void sendMediaAction(
                            pc.media.playback_status === "Playing" ? "pause" : "play"
                          )
                        }
                      >
                        {pc.media.playback_status === "Playing" ? (
                          <Pause className="h-3.5 w-3.5" />
                        ) : (
                          <Play className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        data-jarvis-id="btn-media-next"
                        data-jarvis-label="Next track"
                        className="btn hud-btn"
                        aria-label="Next track"
                        onClick={() => void sendMediaAction("next")}
                      >
                        <SkipForward className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap gap-2 pt-1">
                  {(
                    [
                      { id: "lock", label: "Lock", icon: Lock },
                      { id: "sleep", label: "Sleep", icon: Moon },
                      { id: "restart", label: "Restart", icon: RotateCcw },
                      { id: "shutdown", label: "Shutdown", icon: Power },
                    ] as const
                  ).map((p) => {
                    const Icon = p.icon;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        data-jarvis-id={`btn-power-${p.id}`}
                        data-jarvis-label={`${p.label} PC`}
                        className="btn hud-btn flex-1"
                        onClick={() =>
                          void api("/api/pc/power", { method: "POST", body: { action: p.id } }).catch(
                            (err) =>
                              pushToast(
                                err instanceof Error ? err.message : "Power action failed",
                                "error"
                              )
                          )
                        }
                      >
                        <Icon className="h-3.5 w-3.5" />
                        {p.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </section>
        );

      case "screen":
        return (
          <section
            key="screen"
            data-jarvis-id="card-sys-screen"
            data-jarvis-label="Screen"
            className={`card space-y-3 p-4 ${spanClass}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Screen</h2>
              <span className={`badge ${snapshot.vision?.enabled ? "ok" : "muted"}`}>
                {snapshot.vision?.enabled ? "Active" : "Off"}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <input
                type="text"
                data-jarvis-id="input-vision-target"
                data-jarvis-label="Screen target"
                value={visionTarget}
                onChange={(e) => setVisionTarget(e.target.value)}
                placeholder="primary"
                className="input hud-input min-w-0 flex-1"
                aria-label="Screen target"
              />
              <button
                type="button"
                data-jarvis-id="btn-vision-toggle"
                data-jarvis-label={snapshot.vision?.enabled ? "Stop screen vision" : "Start screen vision"}
                className={`btn hud-btn ${snapshot.vision?.enabled ? "btn-danger danger" : "btn-primary primary"}`}
                onClick={async () => {
                  try {
                    const act = snapshot.vision?.enabled ? "stop" : "start";
                    await api(`/api/vision/${act}`, {
                      method: "POST",
                      body: { target: visionTarget.trim() || "primary" },
                    });
                    await refreshSnapshot();
                    setVisionTick((k) => k + 1);
                  } catch (err) {
                    pushToast(err instanceof Error ? err.message : "Vision toggle failed", "error");
                  }
                }}
              >
                <Eye className="h-3.5 w-3.5" />
                {snapshot.vision?.enabled ? "Stop" : "Start"}
              </button>
              {snapshot.vision?.enabled && (
                <button
                  type="button"
                  data-jarvis-id="btn-vision-refresh"
                  data-jarvis-label="Refresh screen preview"
                  className="btn hud-btn"
                  title="Refresh preview"
                  aria-label="Refresh preview"
                  onClick={() => setVisionTick((k) => k + 1)}
                >
                  <Camera className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {snapshot.vision?.last_error && (
              <div className="rounded-lg border border-[var(--alert)]/40 bg-[var(--bg-input)] px-3 py-2 text-xs text-[var(--alert)]">
                {snapshot.vision.last_error}
              </div>
            )}

            {snapshot.vision?.enabled && (
              <div className="space-y-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-2.5">
                <img
                  src={`/api/vision/preview.jpg?t=${visionTick}`}
                  alt="Live screen preview"
                  className="max-h-56 w-full rounded object-contain border border-[var(--line)] bg-[var(--void)]"
                />
                <div className="flex flex-wrap gap-3 font-mono text-[11px] text-[var(--muted)]">
                  <span>Target: {snapshot.vision.target}</span>
                  {typeof snapshot.vision.frames_sent === "number" && (
                    <span>Frames: {snapshot.vision.frames_sent}</span>
                  )}
                  {(snapshot.vision.frames_skipped_sensitive ?? 0) > 0 && (
                    <span>Skipped: {snapshot.vision.frames_skipped_sensitive}</span>
                  )}
                </div>
              </div>
            )}
          </section>
        );

      case "extensions":
        return (
          <section
            key="extensions"
            data-jarvis-id="card-sys-extensions"
            data-jarvis-label="Extensions"
            className={`card space-y-3 p-4 ${spanClass}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[var(--text)]">Extensions</h2>
              {extLoaded && hasAnyExtension && (
                <div className="flex flex-wrap gap-1.5 font-mono text-[11px] text-[var(--muted)]">
                  {plugins.length > 0 && <span>Plugins {pluginsLoadedCount}/{plugins.length}</span>}
                  {mcpServers.length > 0 && <span>MCP {mcpConnectedCount}/{mcpServers.length}</span>}
                  {restConnectors.length > 0 && (
                    <span>Connectors {restConnectedCount}/{restConnectors.length}</span>
                  )}
                </div>
              )}
            </div>

            {!extLoaded ? (
              <div className="text-xs text-[var(--muted)]">Loading extensions...</div>
            ) : !hasAnyExtension ? (
              <div className="text-xs text-[var(--muted)]">No extensions configured.</div>
            ) : (
              <div className="space-y-3 text-xs">
                {plugins.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-[var(--muted)]">Plugins</div>
                    <div className="space-y-1.5">
                      {plugins.map((p) => (
                        <div
                          key={p.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="truncate font-medium text-[var(--text)]">{p.name}</span>
                              <span className={statusBadgeClass(p.status)}>{p.status}</span>
                            </div>
                            {p.error && (
                              <div className="truncate text-[11px] text-[var(--alert)]">{p.error}</div>
                            )}
                          </div>
                          <button
                            type="button"
                            data-jarvis-id={`btn-plugin-toggle-${p.id}`}
                            data-jarvis-label={`${p.enabled ? "Disable" : "Enable"} plugin ${p.name}`}
                            className="btn hud-btn"
                            onClick={() =>
                              void api("/api/plugins/action", {
                                method: "POST",
                                body: { action: p.enabled ? "disable" : "enable", plugin_id: p.id },
                              })
                                .then(() => Promise.all([loadExtensions(), refreshSnapshot()]))
                                .catch((err) =>
                                  pushToast(
                                    err instanceof Error ? err.message : "Plugin update failed",
                                    "error"
                                  )
                                )
                            }
                          >
                            {p.enabled ? "Disable" : "Enable"}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {mcpServers.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-[var(--muted)]">MCP Servers</div>
                    <div className="space-y-1.5">
                      {mcpServers.map((s) => (
                        <div
                          key={s.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="truncate font-medium text-[var(--text)]">{s.id}</span>
                              <span className={statusBadgeClass(s.status)}>{s.status}</span>
                              {s.tool_count > 0 && (
                                <span className="font-mono text-[10px] text-[var(--muted)]">
                                  {s.tool_count} tools
                                </span>
                              )}
                            </div>
                            {s.error && (
                              <div className="truncate text-[11px] text-[var(--alert)]">{s.error}</div>
                            )}
                          </div>
                          <button
                            type="button"
                            data-jarvis-id={`btn-mcp-toggle-${s.id}`}
                            data-jarvis-label={`${s.enabled ? "Disable" : "Enable"} MCP server ${s.id}`}
                            className="btn hud-btn"
                            onClick={() =>
                              void api(`/api/mcp/${encodeURIComponent(s.id)}`, {
                                method: "POST",
                                body: { action: s.enabled ? "disable" : "enable" },
                              })
                                .then(() => Promise.all([loadExtensions(), refreshSnapshot()]))
                                .catch((err) =>
                                  pushToast(
                                    err instanceof Error ? err.message : "MCP update failed",
                                    "error"
                                  )
                                )
                            }
                          >
                            {s.enabled ? "Disable" : "Enable"}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {restConnectors.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-[var(--muted)]">Connectors</div>
                    <div className="space-y-1.5">
                      {restConnectors.map((r) => (
                        <div
                          key={r.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="truncate font-medium text-[var(--text)]">{r.name}</span>
                              <span className={statusBadgeClass(r.status)}>{r.status}</span>
                            </div>
                            {r.error && (
                              <div className="truncate text-[11px] text-[var(--alert)]">{r.error}</div>
                            )}
                          </div>
                          <button
                            type="button"
                            data-jarvis-id={`btn-connector-toggle-${r.id}`}
                            data-jarvis-label={`${r.enabled ? "Disable" : "Enable"} connector ${r.name}`}
                            className="btn hud-btn"
                            onClick={() =>
                              void api(`/api/rest-connectors/${encodeURIComponent(r.id)}`, {
                                method: "POST",
                                body: { enabled: !r.enabled },
                              })
                                .then(() => Promise.all([loadExtensions(), refreshSnapshot()]))
                                .catch((err) =>
                                  pushToast(
                                    err instanceof Error ? err.message : "Connector update failed",
                                    "error"
                                  )
                                )
                            }
                          >
                            {r.enabled ? "Disable" : "Enable"}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>
        );

      case "apps":
        return (
          <section
            key="apps"
            data-jarvis-id="card-sys-apps"
            data-jarvis-label="Apps & Browser"
            className={`card space-y-4 p-4 ${spanClass}`}
          >
            <h2 className="text-sm font-semibold text-[var(--text)]">Apps &amp; Browser</h2>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 text-xs">
              {windows.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-medium text-[var(--muted)]">
                    Running Windows ({windows.length})
                  </div>
                  <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                    {windows.map((w) => (
                      <div
                        key={w.hwnd}
                        className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                      >
                        <span className="min-w-0 truncate text-[var(--text)]">
                          <span className="font-medium">{w.process_name}</span>
                          {w.title && <span className="text-[var(--muted)]"> — {w.title}</span>}
                        </span>
                        <div className="flex shrink-0 gap-1">
                          <button
                            type="button"
                            className="btn hud-btn"
                            onClick={() =>
                              void api("/api/pc/windows/focus", {
                                method: "POST",
                                body: { hwnd: w.hwnd },
                              })
                            }
                          >
                            Focus
                          </button>
                          <button
                            type="button"
                            className="btn btn-danger hud-btn danger"
                            aria-label={`Close ${w.title || w.process_name}`}
                            onClick={() =>
                              void api("/api/pc/windows/close", {
                                method: "POST",
                                body: { target: w.title || w.process_name },
                              }).then(() => loadPcAndApps())
                            }
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {browserConnected && (
                <div className="space-y-2">
                  <div className="text-[11px] font-medium text-[var(--muted)]">
                    Browser Tabs ({browserTabs.length})
                  </div>
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      data-jarvis-id="input-browser-url"
                      data-jarvis-label="Browser URL"
                      value={navUrl}
                      onChange={(e) => setNavUrl(e.target.value)}
                      placeholder="https://..."
                      className="input hud-input flex-1"
                    />
                    <button
                      type="button"
                      data-jarvis-id="btn-browser-open"
                      data-jarvis-label="Open browser URL"
                      className="btn btn-primary hud-btn primary"
                      disabled={!navUrl.trim()}
                      onClick={() =>
                        void api("/api/pc/browser", {
                          method: "POST",
                          body: { action: "navigate", url: navUrl.trim() },
                        })
                          .then(() => {
                            setNavUrl("");
                            return loadPcAndApps();
                          })
                          .catch((err) =>
                            pushToast(err instanceof Error ? err.message : "Navigate failed", "error")
                          )
                      }
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      Open
                    </button>
                  </div>
                  {browserTabs.length > 0 && (
                    <div className="max-h-48 space-y-1.5 overflow-y-auto pr-1">
                      {browserTabs.map((tab) => (
                        <div
                          key={tab.target_id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-medium text-[var(--text)]">
                              {tab.title || tab.url}
                            </div>
                            <div className="truncate font-mono text-[10px] text-[var(--muted)]">
                              {tab.url}
                            </div>
                          </div>
                          <div className="flex shrink-0 gap-1">
                            <button
                              type="button"
                              className="btn hud-btn"
                              onClick={() =>
                                void api("/api/pc/browser", {
                                  method: "POST",
                                  body: { action: "switch_tab", target_id: tab.target_id },
                                })
                              }
                            >
                              Switch
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger hud-btn danger"
                              aria-label="Close tab"
                              onClick={() =>
                                void api("/api/pc/browser", {
                                  method: "POST",
                                  body: { action: "close_tab", target_id: tab.target_id },
                                }).then(() => loadPcAndApps())
                              }
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {apps.length > 0 && (
                <div className={`space-y-2 ${windows.length > 0 && browserConnected ? "lg:col-span-2" : ""}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] font-medium text-[var(--muted)]">
                      Apps ({apps.length})
                    </span>
                    <input
                      type="text"
                      data-jarvis-id="input-apps-filter"
                      data-jarvis-label="Filter apps"
                      value={appFilter}
                      onChange={(e) => setAppFilter(e.target.value)}
                      placeholder="Filter apps..."
                      className="input hud-input w-48"
                    />
                  </div>
                  <div className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
                    {filteredApps.map((app) => (
                      <button
                        key={app.id}
                        type="button"
                        className="btn hud-btn"
                        onClick={async () => {
                          try {
                            await api("/api/pc/apps/launch", {
                              method: "POST",
                              body: { app_name: app.name },
                            });
                            pushToast(`Launching ${app.name}`, "info");
                            void loadPcAndApps();
                          } catch (err) {
                            pushToast(
                              err instanceof Error ? err.message : "Launch failed",
                              "error"
                            );
                          }
                        }}
                      >
                        {app.name}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </section>
        );
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-end">
        <button
          type="button"
          data-jarvis-id="btn-sys-refresh"
          data-jarvis-label="Refresh systems"
          className="btn hud-btn"
          disabled={refreshing}
          onClick={() => void refreshAll()}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {visibleCardIds.map(renderCard)}
      </div>
    </div>
  );
};
