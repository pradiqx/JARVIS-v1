import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import {
  normalizeHudTheme,
  type ActivitySectionId,
  type AuditStatsResponse,
  type CommandSectionId,
  type GenerativeCardEvent,
  type GuiActionCommand,
  type GuiCursorTarget,
  type GuiStateSnapshot,
  type PendingConfirmation,
  type SafetyPreset,
  type SpatialPanelId,
  type SpatialSlot,
  type StudioSnapshot,
  type StudioTheme,
  type SubsystemId,
  type TelemetryData,
  type ToastNotice,
  type TranscriptItem,
  type UiStatusTone,
  type WorkspaceTabId,
  type WsPacket,
} from "./types";
import { SPATIAL_PANEL_MAP, VALID_SPATIAL_PANEL_IDS } from "./utils/spatialPanels";
import { hudSfx, setSfxMasterEnabled } from "./utils/hudSfx";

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
  gemini_safety_mode: "default",
  custom_instructions: "",
  thinking_level: "minimal",
  voice_name: "",
  ollama_model: "",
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
  tools_count: 0,
  transcripts: [],
  pending_confirmations: [],
  web_url: "",
  theme: "ember",
  reduced_motion: false,
  hud_sfx_enabled: false,
  sidebar_collapsed: false,
  developer_mode: false,
  safety_preset: "balanced",
  onboarding_completed: true,
  hotkey: "Ctrl+Shift+J",
};

const DEFAULT_TELEMETRY: TelemetryData = {
  cpu_percent: 0,
  cpu_cores: 0,
  ram_used_gb: 0,
  ram_total_gb: 0,
  ram_percent: 0,
  disks: {},
  battery: { has_battery: false },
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

const DEFAULT_GUI_STATE: GuiStateSnapshot = {
  paused: false,
  has_custom_layout: false,
  layout: {
    active_tab: "home",
    command_section: "chat",
    activity_section: "approvals",
    order: {},
    spans: {},
    hidden: [],
    pinned: [],
    open_panels: [],
    panel_slots: {},
  },
  widgets: [],
  swarm_tasks: [],
  client_count: 0,
  live_client_state: {},
};

const VALID_TABS = new Set<WorkspaceTabId>(["home", "command", "systems", "activity"]);
const VALID_CMD_SECTIONS = new Set<CommandSectionId>(["chat", "workspace", "tools"]);
const VALID_ACT_SECTIONS = new Set<ActivitySectionId>(["approvals", "schedules", "activity", "settings"]);

function normalizeGuiState(raw?: Partial<GuiStateSnapshot> | null): GuiStateSnapshot {
  if (!raw || typeof raw !== "object") return DEFAULT_GUI_STATE;
  const layoutRaw = (raw.layout && typeof raw.layout === "object" ? raw.layout : {}) as Partial<
    GuiStateSnapshot["layout"]
  >;
  return {
    paused: Boolean(raw.paused),
    has_custom_layout: Boolean(raw.has_custom_layout),
    layout: {
      active_tab: typeof layoutRaw.active_tab === "string" ? layoutRaw.active_tab : "home",
      command_section:
        typeof layoutRaw.command_section === "string" ? layoutRaw.command_section : "chat",
      activity_section:
        typeof layoutRaw.activity_section === "string" ? layoutRaw.activity_section : "approvals",
      order:
        layoutRaw.order && typeof layoutRaw.order === "object" && !Array.isArray(layoutRaw.order)
          ? layoutRaw.order
          : {},
      spans:
        layoutRaw.spans && typeof layoutRaw.spans === "object" && !Array.isArray(layoutRaw.spans)
          ? layoutRaw.spans
          : {},
      hidden: Array.isArray(layoutRaw.hidden) ? layoutRaw.hidden : [],
      pinned: Array.isArray(layoutRaw.pinned) ? layoutRaw.pinned : [],
      open_panels: Array.isArray(layoutRaw.open_panels) ? layoutRaw.open_panels : [],
      panel_slots:
        layoutRaw.panel_slots &&
        typeof layoutRaw.panel_slots === "object" &&
        !Array.isArray(layoutRaw.panel_slots)
          ? layoutRaw.panel_slots
          : {},
    },
    widgets: Array.isArray(raw.widgets) ? raw.widgets : [],
    swarm_tasks: Array.isArray(raw.swarm_tasks) ? raw.swarm_tasks : [],
    client_count: Number(raw.client_count ?? 0) || 0,
    live_client_state:
      raw.live_client_state &&
      typeof raw.live_client_state === "object" &&
      !Array.isArray(raw.live_client_state)
        ? raw.live_client_state
        : {},
  };
}

interface JarvisContextValue {
  loaded: boolean;
  statusTone: UiStatusTone;
  activeTab: WorkspaceTabId;
  setActiveTab: (tab: WorkspaceTabId) => void;
  commandSection: CommandSectionId;
  setCommandSection: (section: CommandSectionId) => void;
  activitySection: ActivitySectionId;
  setActivitySection: (section: ActivitySectionId) => void;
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
  openCommandPalette: () => void;
  guiState: GuiStateSnapshot;
  guiAction: (
    action: string,
    payload?: Record<string, unknown>
  ) => Promise<Record<string, unknown>>;
  sendWsJson: (msg: Record<string, unknown>) => boolean;
  registerGuiCommandHandler: (fn: ((cmd: GuiActionCommand) => void) | null) => void;
  swarmDockOpen: boolean;
  setSwarmDockOpen: (open: boolean) => void;
  guiCursor: GuiCursorTarget | null;
  setGuiCursor: (target: GuiCursorTarget | null) => void;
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
  hudSfxEnabled: boolean;
  setHudSfxEnabled: (enabled: boolean) => Promise<void>;
  openPanels: SpatialPanelId[];
  panelSlots: Partial<Record<SpatialPanelId, SpatialSlot>>;
  openPanel: (id: SpatialPanelId, slot?: SpatialSlot) => void;
  closePanel: (id: SpatialPanelId) => void;
  togglePanel: (id: SpatialPanelId, slot?: SpatialSlot) => void;
  clearStage: () => void;
  rollCallSeq: number;
  triggerRollCall: () => void;
  setSafetyPreset: (preset: SafetyPreset) => Promise<void>;
  resolveConfirmation: (requestId: string, approved: boolean) => Promise<boolean>;
  lastEventCounter: number;
  lastEventType: string;
}

const JarvisContext = createContext<JarvisContextValue | null>(null);

export const JarvisProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [loaded, setLoaded] = useState(false);
  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("home");
  const [commandSection, setCommandSection] = useState<CommandSectionId>("chat");
  const [activitySection, setActivitySection] = useState<ActivitySectionId>("approvals");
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
  const [guiState, setGuiState] = useState<GuiStateSnapshot>(DEFAULT_GUI_STATE);
  const [swarmDockOpen, setSwarmDockOpen] = useState(false);
  const [guiCursor, setGuiCursor] = useState<GuiCursorTarget | null>(null);
  const [wipeKey] = useState(0);
  const [openPanels, setOpenPanels] = useState<SpatialPanelId[]>([]);
  const [panelSlots, setPanelSlots] = useState<Partial<Record<SpatialPanelId, SpatialSlot>>>({});
  const [rollCallSeq, setRollCallSeq] = useState(0);
  const [lastEventCounter, setLastEventCounter] = useState(0);
  const [lastEventType, setLastEventType] = useState("");
  const onboardingAutoChecked = useRef(false);
  const transcriptCountRef = useRef(0);
  const wsRef = useRef<WebSocket | null>(null);
  const guiCmdHandlerRef = useRef<((cmd: GuiActionCommand) => void) | null>(null);
  const prevGuiNavRef = useRef<{
    active_tab: string;
    command_section: string;
    activity_section: string;
  }>({
    active_tab: "home",
    command_section: "chat",
    activity_section: "approvals",
  });

  const openCommandPalette = useCallback(() => setCommandPaletteOpen(true), []);

  const sendWsJson = useCallback((msg: Record<string, unknown>): boolean => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
      return true;
    }
    return false;
  }, []);

  const registerGuiCommandHandler = useCallback(
    (fn: ((cmd: GuiActionCommand) => void) | null) => {
      guiCmdHandlerRef.current = fn;
    },
    []
  );

  const applyGuiState = useCallback(
    (raw?: Partial<GuiStateSnapshot> | null, syncNav = true) => {
      const next = normalizeGuiState(raw);
      setGuiState(next);
      const nextNav = {
        active_tab: next.layout.active_tab,
        command_section: next.layout.command_section,
        activity_section: next.layout.activity_section,
      };
      if (syncNav) {
        if (
          nextNav.active_tab !== prevGuiNavRef.current.active_tab &&
          VALID_TABS.has(nextNav.active_tab as WorkspaceTabId)
        ) {
          setActiveTab(nextNav.active_tab as WorkspaceTabId);
        }
        if (
          nextNav.command_section !== prevGuiNavRef.current.command_section &&
          VALID_CMD_SECTIONS.has(nextNav.command_section as CommandSectionId)
        ) {
          setCommandSection(nextNav.command_section as CommandSectionId);
        }
        if (
          nextNav.activity_section !== prevGuiNavRef.current.activity_section &&
          VALID_ACT_SECTIONS.has(nextNav.activity_section as ActivitySectionId)
        ) {
          setActivitySection(nextNav.activity_section as ActivitySectionId);
        }
      }
      if (syncNav && Array.isArray(raw?.layout?.open_panels)) {
        const cleanPanels = raw.layout.open_panels.filter((p): p is SpatialPanelId =>
          VALID_SPATIAL_PANEL_IDS.has(String(p))
        );
        setOpenPanels(cleanPanels);
      }
      if (syncNav && raw?.layout?.panel_slots && typeof raw.layout.panel_slots === "object") {
        const nextSlots: Partial<Record<SpatialPanelId, SpatialSlot>> = {};
        for (const [k, v] of Object.entries(raw.layout.panel_slots)) {
          if (
            VALID_SPATIAL_PANEL_IDS.has(k) &&
            (v === "left" || v === "right" || v === "bottom" || v === "float")
          ) {
            nextSlots[k as SpatialPanelId] = v;
          }
        }
        setPanelSlots(nextSlots);
      }
      prevGuiNavRef.current = nextNav;
    },
    []
  );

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

  const privacyActive = Boolean(
    snapshot.muted && snapshot.incognito && !snapshot.vision?.enabled
  );

  const statusTone: UiStatusTone = useMemo(() => {
    if (
      toasts.some((t) => t.level === "error") ||
      snapshot.is_offline === true ||
      privacyActive === true
    ) {
      return "error";
    }
    if (
      toasts.some((t) => t.level === "warning") ||
      wsStatus !== "live" ||
      (snapshot.pending_confirmations?.length ?? 0) > 0
    ) {
      return "warning";
    }
    if (snapshot.state === "sleeping" || snapshot.state === "warm_standby") {
      return "sleeping";
    }
    return "active";
  }, [toasts, snapshot.is_offline, snapshot.pending_confirmations, snapshot.state, privacyActive, wsStatus]);

  useEffect(() => {
    document.documentElement.dataset.status = statusTone;
  }, [statusTone]);

  useEffect(() => {
    document.documentElement.dataset.theme = normalizeHudTheme(snapshot.theme);
  }, [snapshot.theme]);

  useEffect(() => {
    document.documentElement.setAttribute(
      "data-reduced-motion",
      snapshot.reduced_motion ? "true" : "false"
    );
  }, [snapshot.reduced_motion]);

  useEffect(() => {
    setSfxMasterEnabled(Boolean(snapshot.hud_sfx_enabled));
  }, [snapshot.hud_sfx_enabled]);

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
      if (s.gui_state) {
        applyGuiState(s.gui_state, false);
      }
      setLoaded(true);
      transcriptCountRef.current = s.transcripts?.length ?? 0;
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
      pushToast(err instanceof Error ? err.message : "Failed to load state", "error");
    }
  }, [applyGuiState, pushToast]);

  const guiAction = useCallback(
    async (
      action: string,
      payload: Record<string, unknown> = {}
    ): Promise<Record<string, unknown>> => {
      try {
        const res = await api<Record<string, unknown>>("/api/gui/action", {
          method: "POST",
          body: { action, ...payload },
        });
        if (res && typeof res === "object" && "state" in res && res.state) {
          applyGuiState(res.state as Partial<GuiStateSnapshot>, action === "navigate");
        }
        if (res && res.ok === false && typeof res.error === "string" && res.error) {
          pushToast(res.error, "warning");
        }
        return res;
      } catch (err) {
        const msg = err instanceof Error ? err.message : "GUI action failed";
        pushToast(msg, "error");
        return { ok: false, error: msg };
      }
    },
    [applyGuiState, pushToast]
  );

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
      pushToast("Reconnected.", "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Reconnect failed", "error");
    }
  }, [pushToast, refreshSnapshot]);

  const togglePrivacyMode = useCallback(async () => {
    const want = !privacyActive;
    await sessionAction("privacy_mode", { enabled: want });
  }, [privacyActive, sessionAction]);

  const setTheme = useCallback(
    async (theme: StudioTheme) => {
      const normalized = normalizeHudTheme(theme);
      setSnapshot((prev) => ({ ...prev, theme: normalized }));
      document.documentElement.dataset.theme = normalized;
      hudSfx.paletteShift();
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { theme: normalized } } });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to save HUD palette", "error");
      }
    },
    [pushToast]
  );

  const hudSfxEnabled = Boolean(snapshot.hud_sfx_enabled);

  const setHudSfxEnabled = useCallback(
    async (enabled: boolean) => {
      setSnapshot((prev) => ({ ...prev, hud_sfx_enabled: enabled }));
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { hud_sfx_enabled: enabled } } });
      } catch {
        /* keep local toggle responsive even before backend schema update */
      }
    },
    []
  );

  const openPanel = useCallback((id: SpatialPanelId, slot?: SpatialSlot) => {
    const resolvedSlot = slot ?? SPATIAL_PANEL_MAP[id]?.defaultSlot ?? "right";
    setOpenPanels((prev) => {
      if (!prev.includes(id)) hudSfx.panelSummon();
      return prev.includes(id) ? prev : [...prev, id];
    });
    setPanelSlots((prev) => ({ ...prev, [id]: resolvedSlot }));
    void api("/api/gui/action", {
      method: "POST",
      body: { action: "panel_open", panel_id: id, slot: resolvedSlot },
    }).catch(() => {});
  }, []);

  const closePanel = useCallback((id: SpatialPanelId) => {
    hudSfx.panelDismiss();
    setOpenPanels((prev) => prev.filter((p) => p !== id));
    void api("/api/gui/action", {
      method: "POST",
      body: { action: "panel_close", panel_id: id },
    }).catch(() => {});
  }, []);

  const togglePanel = useCallback(
    (id: SpatialPanelId, slot?: SpatialSlot) => {
      setOpenPanels((prev) => {
        if (prev.includes(id)) {
          hudSfx.panelDismiss();
          void api("/api/gui/action", {
            method: "POST",
            body: { action: "panel_close", panel_id: id },
          }).catch(() => {});
          return prev.filter((p) => p !== id);
        }
        hudSfx.panelSummon();
        const resolvedSlot = slot ?? SPATIAL_PANEL_MAP[id]?.defaultSlot ?? "right";
        setPanelSlots((s) => ({ ...s, [id]: resolvedSlot }));
        void api("/api/gui/action", {
          method: "POST",
          body: { action: "panel_open", panel_id: id, slot: resolvedSlot },
        }).catch(() => {});
        return [...prev, id];
      });
    },
    []
  );

  const clearStage = useCallback(() => {
    hudSfx.panelDismiss();
    setOpenPanels([]);
    setPanelSlots({});
    void api("/api/gui/action", {
      method: "POST",
      body: { action: "clear_stage" },
    }).catch(() => {});
  }, []);

  const triggerRollCall = useCallback(() => {
    hudSfx.rollCallPing();
    setRollCallSeq((s) => s + 1);
  }, []);

  const setReducedMotion = useCallback(
    async (reduced: boolean) => {
      setSnapshot((prev) => ({ ...prev, reduced_motion: reduced }));
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { reduced_motion: reduced } } });
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to save motion preference", "error");
      }
    },
    [pushToast]
  );

  const setSafetyPreset = useCallback(
    async (preset: SafetyPreset) => {
      setSnapshot((prev) => ({ ...prev, safety_preset: preset }));
      try {
        await api("/api/settings", { method: "PATCH", body: { web: { safety_preset: preset } } });
        pushToast(`Safety preset set to ${preset}.`, "success");
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to save safety preset", "error");
      }
    },
    [pushToast]
  );

  const resolveConfirmation = useCallback(
    async (requestId: string, approved: boolean): Promise<boolean> => {
      try {
        await api(`/api/confirmations/${encodeURIComponent(requestId)}/resolve`, {
          method: "POST",
          body: { approved },
        });
        return true;
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Confirmation failed", "error");
        return false;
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
    void api<GuiStateSnapshot>("/api/gui/state")
      .then((gs) => applyGuiState(gs, false))
      .catch(() => {});
  }, [applyGuiState, refreshAuditStats, refreshSnapshot]);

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
        wsRef.current = ws;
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
          if (snap.gui_state) {
            applyGuiState(snap.gui_state, false);
          }
          setLoaded(true);
          transcriptCountRef.current = snap.transcripts?.length ?? 0;
        } else if (pkt.type === "gui_state") {
          applyGuiState(payload as unknown as Partial<GuiStateSnapshot>, true);
        } else if (pkt.type === "gui_cmd") {
          const cmd: GuiActionCommand = {
            cmd_id: String(payload.cmd_id ?? ""),
            action: String(payload.action ?? ""),
            args:
              payload.args && typeof payload.args === "object" && !Array.isArray(payload.args)
                ? (payload.args as Record<string, unknown>)
                : {},
          };
          guiCmdHandlerRef.current?.(cmd);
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
        if (wsRef.current === ws) wsRef.current = null;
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
      if (wsRef.current === ws) wsRef.current = null;
      ws?.close();
    };
  }, [applyGuiState, pushToast, refreshAuditStats]);

  return (
    <JarvisContext.Provider
      value={{
        loaded,
        statusTone,
        activeTab,
        setActiveTab,
        commandSection,
        setCommandSection,
        activitySection,
        setActivitySection,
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
        openCommandPalette,
        guiState,
        guiAction,
        sendWsJson,
        registerGuiCommandHandler,
        swarmDockOpen,
        setSwarmDockOpen,
        guiCursor,
        setGuiCursor,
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
        hudSfxEnabled,
        setHudSfxEnabled,
        openPanels,
        panelSlots,
        openPanel,
        closePanel,
        togglePanel,
        clearStage,
        rollCallSeq,
        triggerRollCall,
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
