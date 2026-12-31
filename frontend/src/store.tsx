import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "./api";
import {
  normalizeHudTheme,
  type AuditStatsResponse,
  type GenerativeCardEvent,
  type PendingConfirmation,
  type SafetyPreset,
  type StudioSnapshot,
  type StudioTheme,
  type SubsystemId,
  type TelemetryData,
  type ToastNotice,
  type TranscriptItem,
  type WorkspaceTabId,
  type WsPacket,
} from "./types";

const CARD_SUPPORTED_TOOLS = new Set([
  "manage_timer_alarm",
  "add_reminder",
  "get_system_status",
  "audio_volume",
  "control_media",
  "screen_brightness",
  "get_weather",
  "web_search",
  "fetch_webpage",
  "rag_search",
  "list_windows",
  "conn_gmail_list",
  "conn_gmail_read",
  "conn_gmail_send",
  "conn_gcal_list_events",
  "conn_gcal_create_event",
  "conn_gdrive_files",
]);

const DEFAULT_SNAPSHOT: StudioSnapshot = {
  state: "sleeping",
  is_offline: false,
  muted: false,
  incognito: false,
  vision: { enabled: false, streaming: false, target: "primary" },
  language_mode: "adaptive",
  persona_register: "direct",
  gemini_safety_mode: "off",
  custom_instructions: "",
  thinking_level: "minimal",
  voice_name: "ta-in-techagent-2",
  ollama_model: "qwen2.5:3b",
  enable_google_search: false,
  echo_guard_mode: "half_duplex",
  ttfa_ms: -1,
  has_gemini_api_key: false,
  gemini_key_source: "missing",
  gemini_key_conflict: false,
  rag_stats: { doc_count: 0, chunk_count: 0 },
  rag_auto_inject: false,
  plugins_loaded: 0,
  mcp_connected: 0,
  workflows_enabled: 0,
  connectors_count: 0,
  browser_connected: false,
  tools_count: 51,
  transcripts: [],
  pending_confirmations: [],
  web_url: "",
  theme: "cyan",
  reduced_motion: false,
  sidebar_collapsed: false,
  developer_mode: false,
  safety_preset: "autonomous",
  onboarding_completed: true,
  hotkey: "Ctrl+Shift+J",
};

const DEFAULT_TELEMETRY: TelemetryData = {
  cpu_percent: 0,
  cpu_cores: 1,
  ram_used_gb: 0,
  ram_total_gb: 0,
  ram_percent: 0,
  disks: {},
  battery: { has_battery: false, power_source: "AC" },
  uptime: "--",
  alerts_active_count: 0,
  pending_alerts: [],
};

const DEFAULT_AUDIT_STATS: AuditStatsResponse = {
  counts: { total: 0, allowed: 0, denied: 0, other: 0 },
  daily_14d: [],
  hourly_24h: [],
  top_tools: [],
};

interface JarvisContextValue {
  activeTab: WorkspaceTabId;
  setActiveTab: (tab: WorkspaceTabId) => void;
  selectedSubsystem: SubsystemId;
  setSelectedSubsystem: (id: SubsystemId) => void;
  snapshot: StudioSnapshot;
  telemetry: TelemetryData;
  auditStats: AuditStatsResponse;
  refreshAuditStats: () => Promise<void>;
  audioIn: number;
  audioOut: number;
  wsStatus: "connecting" | "live" | "reconnecting";
  ttfaHistory: number[];
  wsFeed: WsPacket[];
  inlineCards: GenerativeCardEvent[];
  dismissInlineCard: (id: string) => void;
  toasts: ToastNotice[];
  onboardingOpen: boolean;
  setOnboardingOpen: (open: boolean) => void;
  commandPaletteOpen: boolean;
  setCommandPaletteOpen: (open: boolean) => void;
  wipeKey: number;
  privacyActive: boolean;
  togglePrivacyMode: () => Promise<void>;
  pushToast: (message: string, level?: ToastNotice["level"]) => void;
  dismissToast: (id: string) => void;
  refreshSnapshot: () => Promise<void>;
  sessionAction: (action: string, extra?: Record<string, unknown>) => Promise<void>;
  reconnectBrain: () => Promise<void>;
  setTheme: (theme: StudioTheme) => Promise<void>;
  setReducedMotion: (reduced: boolean) => Promise<void>;
  setSafetyPreset: (preset: SafetyPreset) => Promise<void>;
  resolveConfirmation: (requestId: string, approved: boolean) => Promise<void>;
  lastEventCounter: number;
  lastEventType: string;
}

const JarvisContext = createContext<JarvisContextValue | null>(null);

export const JarvisProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("overview");
  const [selectedSubsystem, setSelectedSubsystem] = useState<SubsystemId>("jarvis_voice");
  const [snapshot, setSnapshot] = useState<StudioSnapshot>(DEFAULT_SNAPSHOT);
  const [telemetry, setTelemetry] = useState<TelemetryData>(DEFAULT_TELEMETRY);
  const [auditStats, setAuditStats] = useState<AuditStatsResponse>(DEFAULT_AUDIT_STATS);
  const [audioIn, setAudioIn] = useState(0);
  const [audioOut, setAudioOut] = useState(0);
  const [wsStatus, setWsStatus] = useState<"connecting" | "live" | "reconnecting">("connecting");
  const [ttfaHistory, setTtfaHistory] = useState<number[]>([]);
  const [wsFeed, setWsFeed] = useState<WsPacket[]>([]);
  const [inlineCards, setInlineCards] = useState<GenerativeCardEvent[]>([]);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [wipeKey, setWipeKey] = useState(0);
  const [lastEventCounter, setLastEventCounter] = useState(0);
  const [lastEventType, setLastEventType] = useState("");
  const onboardingAutoChecked = useRef(false);
  const transcriptCountRef = useRef(0);

  const pushToast = useCallback((message: string, level: ToastNotice["level"] = "info") => {
    const id = `${Date.now()}-${Math.random().toString(16).slice(2, 7)}`;
    setToasts((prev) => [...prev.slice(-4), { id, message, level }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const dismissInlineCard = useCallback((id: string) => {
    setInlineCards((prev) => prev.filter((c) => c.id !== id));
  }, []);

  const applyThemeAttrs = useCallback((theme: StudioTheme, reducedMotion: boolean) => {
    const resolved = normalizeHudTheme(theme);
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.setAttribute("data-reduced-motion", reducedMotion ? "true" : "false");
  }, []);

  const refreshAuditStats = useCallback(async () => {
    try {
      const data = await api<AuditStatsResponse>("/api/audit/stats");
      setAuditStats(data);
    } catch {
      /* ignore background chart refresh error */
    }
  }, []);

  const refreshSnapshot = useCallback(async () => {
    try {
      const s = await api<StudioSnapshot>("/api/state");
      const theme = normalizeHudTheme(s.theme);
      setSnapshot({ ...s, theme });
      transcriptCountRef.current = s.transcripts?.length ?? 0;
      applyThemeAttrs(theme, Boolean(s.reduced_motion));
      if (!onboardingAutoChecked.current) {
        onboardingAutoChecked.current = true;
        if (!s.onboarding_completed) {
          setOnboardingOpen(true);
        }
      }
      if (s.ttfa_ms >= 0) {
        setTtfaHistory((prev) => (prev.length ? prev : [s.ttfa_ms]));
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed syncing HUD state", "error");
    }
  }, [applyThemeAttrs, pushToast]);

  const sessionAction = useCallback(
    async (action: string, extra: Record<string, unknown> = {}) => {
      try {
        await api("/api/session/action", { method: "POST", body: { action, ...extra } });
        await refreshSnapshot();
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Action failed", "error");
      }
    },
    [pushToast, refreshSnapshot]
  );

  const reconnectBrain = useCallback(async () => {
    try {
      await api("/api/session/reconnect", { method: "POST" });
      await refreshSnapshot();
      pushToast("Reconnected live brain engine cleanly.", "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Reconnect failed", "error");
    }
  }, [pushToast, refreshSnapshot]);

  const privacyActive = Boolean(
    snapshot.muted && snapshot.incognito && !snapshot.vision?.enabled
  );

  const togglePrivacyMode = useCallback(async () => {
    const want = !privacyActive;
    await sessionAction("privacy_mode", { enabled: want });
  }, [privacyActive, sessionAction]);

  const setTheme = useCallback(
    async (theme: StudioTheme) => {
      const resolved = normalizeHudTheme(theme);
      setSnapshot((prev) => ({ ...prev, theme: resolved }));
      applyThemeAttrs(resolved, snapshot.reduced_motion);
      if (!snapshot.reduced_motion) {
        setWipeKey((k) => k + 1);
      }
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { theme: resolved } } });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed saving palette", "error");
      }
    },
    [applyThemeAttrs, pushToast, snapshot.reduced_motion]
  );

  const setReducedMotion = useCallback(
    async (reduced: boolean) => {
      setSnapshot((prev) => ({ ...prev, reduced_motion: reduced }));
      applyThemeAttrs(snapshot.theme, reduced);
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { reduced_motion: reduced } } });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed saving motion preference", "error");
      }
    },
    [applyThemeAttrs, pushToast, snapshot.theme]
  );

  const setSafetyPreset = useCallback(
    async (preset: SafetyPreset) => {
      setSnapshot((prev) => ({ ...prev, safety_preset: preset }));
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { safety_preset: preset } } });
        pushToast(`Safety preset applied: ${preset.toUpperCase()}`, "success");
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed saving safety preset", "error");
      }
    },
    [pushToast]
  );

  const resolveConfirmation = useCallback(
    async (requestId: string, approved: boolean) => {
      try {
        await api(`/api/confirmations/${encodeURIComponent(requestId)}/resolve`, {
          method: "POST",
          body: { approved },
        });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Confirmation resolve failed", "error");
      }
    },
    [pushToast]
  );

  useEffect(() => {
    void refreshSnapshot();
    void refreshAuditStats();
    void api<TelemetryData>("/api/telemetry")
      .then((t) => setTelemetry(t))
      .catch(() => {});
  }, [refreshAuditStats, refreshSnapshot]);

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let pingTimer: number | undefined;
    let reconnectTimer: number | undefined;

    const connect = () => {
      if (closed) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${location.host}/ws`);
      ws.onopen = () => {
        setWsStatus("live");
        pingTimer = window.setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) ws.send("ping");
        }, 20000);
      };
      ws.onmessage = (ev) => {
        let pkt: { type: string; payload: Record<string, unknown> };
        try {
          pkt = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (pkt.type === "pong") return;
        const ts = new Date().toLocaleTimeString([], { hour12: false });
        const payload = pkt.payload ?? {};
        setWsFeed((prev) => [{ ts, type: pkt.type, payload }, ...prev].slice(0, 80));
        setLastEventType(pkt.type);
        setLastEventCounter((c) => c + 1);

        if (pkt.type === "snapshot") {
          const snap = payload as unknown as StudioSnapshot;
          const theme = normalizeHudTheme(snap.theme);
          setSnapshot({ ...snap, theme });
          transcriptCountRef.current = snap.transcripts?.length ?? 0;
          applyThemeAttrs(theme, Boolean(snap.reduced_motion));
        } else if (pkt.type === "state") {
          setSnapshot((prev) => ({
            ...prev,
            state: String(payload.state ?? prev.state),
            is_offline: Boolean(payload.is_offline ?? prev.is_offline),
          }));
        } else if (pkt.type === "audio_level") {
          const rms = Math.min(1, Math.max(0, Number(payload.rms ?? 0) * 3.5));
          if (payload.direction === "input") setAudioIn(rms);
          else setAudioOut(rms);
        } else if (pkt.type === "ttfa") {
          const ms = Number(payload.ttfa_ms ?? -1);
          if (ms >= 0) {
            setSnapshot((prev) => ({ ...prev, ttfa_ms: ms }));
            setTtfaHistory((prev) => [...prev.slice(-23), ms]);
          }
        } else if (pkt.type === "transcript") {
          const item = payload as unknown as TranscriptItem;
          setSnapshot((prev) => {
            const list = [...prev.transcripts];
            const last = list[list.length - 1];
            if (last && last.speaker === item.speaker && last.is_final === false && !item.is_final) {
              list[list.length - 1] = { ...last, text: `${last.text}${item.text}` };
            } else {
              list.push(item);
            }
            const nextList = list.slice(-120);
            transcriptCountRef.current = nextList.length;
            return { ...prev, transcripts: nextList };
          });
        } else if (pkt.type === "confirm_req") {
          const req = payload as unknown as PendingConfirmation;
          setSnapshot((prev) => ({
            ...prev,
            pending_confirmations: [
              ...prev.pending_confirmations.filter((c) => c.request_id !== req.request_id),
              req,
            ],
          }));
        } else if (pkt.type === "confirm_resp") {
          const rid = String(payload.request_id ?? "");
          setSnapshot((prev) => ({
            ...prev,
            pending_confirmations: prev.pending_confirmations.filter((c) => c.request_id !== rid),
          }));
        } else if (pkt.type === "tool_res") {
          const tName = String(payload.tool_name ?? "");
          if (CARD_SUPPORTED_TOOLS.has(tName) && payload.success) {
            const card: GenerativeCardEvent = {
              id: `${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
              ts,
              tool_name: tName,
              success: Boolean(payload.success),
              summary: String(payload.summary ?? "ok"),
              data: (payload.data as Record<string, unknown>) ?? {},
              transcriptAnchor: transcriptCountRef.current,
            };
            setInlineCards((prev) => [...prev.slice(-11), card]);
          }
          void refreshAuditStats();
        } else if (pkt.type === "vision") {
          setSnapshot((prev) => ({
            ...prev,
            vision: {
              ...prev.vision,
              enabled: Boolean(payload.enabled),
              streaming: Boolean(payload.streaming),
              target: String(payload.target ?? prev.vision.target),
            },
          }));
        } else if (pkt.type === "memory") {
          setSnapshot((prev) => ({
            ...prev,
            incognito:
              payload.operation === "incognito_on"
                ? true
                : payload.operation === "incognito_off"
                ? false
                : prev.incognito,
          }));
        } else if (pkt.type === "rag") {
          setSnapshot((prev) => ({
            ...prev,
            rag_stats: {
              doc_count: Number(payload.doc_count ?? prev.rag_stats.doc_count),
              chunk_count: Number(payload.chunk_count ?? prev.rag_stats.chunk_count),
            },
          }));
        } else if (pkt.type === "telemetry") {
          setTelemetry(payload as unknown as TelemetryData);
        } else if (pkt.type === "alert") {
          const lvl = String(payload.level ?? "info");
          pushToast(
            String(payload.message ?? ""),
            lvl === "error" ? "error" : lvl === "warning" ? "warning" : "info"
          );
        }
      };
      ws.onclose = () => {
        if (pingTimer) window.clearInterval(pingTimer);
        if (!closed) {
          setWsStatus("reconnecting");
          reconnectTimer = window.setTimeout(connect, 1600);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (pingTimer) window.clearInterval(pingTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [applyThemeAttrs, pushToast, refreshAuditStats]);

  return (
    <JarvisContext.Provider
      value={{
        activeTab,
        setActiveTab,
        selectedSubsystem,
        setSelectedSubsystem,
        snapshot,
        telemetry,
        auditStats,
        refreshAuditStats,
        audioIn,
        audioOut,
        wsStatus,
        ttfaHistory,
        wsFeed,
        inlineCards,
        dismissInlineCard,
        toasts,
        onboardingOpen,
        setOnboardingOpen,
        commandPaletteOpen,
        setCommandPaletteOpen,
        wipeKey,
        privacyActive,
        togglePrivacyMode,
        pushToast,
        dismissToast,
        refreshSnapshot,
        sessionAction,
        reconnectBrain,
        setTheme,
        setReducedMotion,
        setSafetyPreset,
        resolveConfirmation,
        lastEventCounter,
        lastEventType,
      }}
    >
      {children}
    </JarvisContext.Provider>
  );
};

export function useJarvis(): JarvisContextValue {
  const ctx = useContext(JarvisContext);
  if (!ctx) throw new Error("useJarvis must be used inside JarvisProvider");
  return ctx;
}
