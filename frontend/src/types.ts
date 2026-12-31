export type UiStatusTone = "active" | "sleeping" | "warning" | "error";

export type StudioTheme = "cyan" | "blue" | "ember" | "ice";

export type SafetyPreset = "strict" | "balanced" | "autonomous";

export type WorkspaceTabId = "home" | "command" | "systems" | "activity";

export type CommandSectionId = "chat" | "workspace" | "tools";

export type ActivitySectionId = "approvals" | "schedules" | "activity" | "settings";

export type SubsystemId =
  | "jarvis_voice"
  | "ollama_local"
  | "tool_engine"
  | "memory_rag"
  | "mcp_mesh"
  | "workspace_mail"
  | "screen_vision"
  | "browser_cdp";

export type SpatialSlot = "left" | "right" | "bottom" | "float";

export type SpatialPanelId =
  | "system"
  | "roster"
  | "approvals"
  | "activity"
  | "chat"
  | "workspace"
  | "tools"
  | "audio"
  | "pc"
  | "screen"
  | "extensions"
  | "apps"
  | "schedules"
  | "telemetry"
  | "settings";

export function normalizeHudTheme(raw: unknown): StudioTheme {
  const s = String(raw ?? "")
    .trim()
    .toLowerCase();
  if (s === "blue" || s === "ember" || s === "ice" || s === "cyan") {
    return s;
  }
  return "ember";
}

export interface TranscriptItem {
  speaker: "user" | "jarvis" | "system";
  text: string;
  language?: string;
  is_final?: boolean;
}

export interface GenerativeCardEvent {
  id: string;
  ts: string;
  tool_name: string;
  success: boolean;
  summary: string;
  data: Record<string, unknown>;
  transcriptAnchor: number;
}

export interface PendingConfirmation {
  request_id: string;
  tool_name: string;
  risk_tier: "confirm" | "restricted" | string;
  summary: string;
  timeout_seconds: number;
  arguments: Record<string, unknown>;
  step?: number;
  total_steps?: number;
  warning_message?: string;
}

export interface VisionStats {
  enabled: boolean;
  streaming: boolean;
  target: string;
  frames_sent?: number;
  frames_skipped_static?: number;
  frames_skipped_sensitive?: number;
  last_error?: string | null;
}

export interface GuiLayoutState {
  active_tab: WorkspaceTabId | string;
  command_section: CommandSectionId | string;
  activity_section: ActivitySectionId | string;
  order: Record<string, string[]>;
  spans: Record<string, number>;
  hidden: string[];
  pinned: string[];
  open_panels?: string[];
  panel_slots?: Record<string, string>;
}

export type GuiWidgetType =
  | "note"
  | "kpi"
  | "list"
  | "table"
  | "progress"
  | "alert"
  | "markdown";

export type GuiWidgetTone = "neutral" | "active" | "warning" | "error" | "ok";

export interface GuiWidget {
  id: string;
  widget_type: GuiWidgetType;
  title: string;
  data: Record<string, unknown>;
  x: number;
  y: number;
  w: number;
  h: number;
  tone: GuiWidgetTone;
  pinned: boolean;
  minimized: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface GuiSwarmTask {
  id: string;
  title: string;
  kind: "llm" | "tool" | string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  status_text: string;
  result?: string | null;
  error?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface GuiStateSnapshot {
  paused: boolean;
  has_custom_layout: boolean;
  layout: GuiLayoutState;
  widgets: GuiWidget[];
  swarm_tasks: GuiSwarmTask[];
  client_count: number;
  live_client_state: Record<string, unknown>;
}

export interface GuiActionCommand {
  cmd_id: string;
  action: string;
  args: Record<string, unknown>;
}

export interface GuiCursorTarget {
  x: number;
  y: number;
  width: number;
  height: number;
  label?: string;
  action?: string;
  expiresAt: number;
}

export interface StudioSnapshot {
  state: string;
  is_offline: boolean;
  muted: boolean;
  incognito: boolean;
  vision: VisionStats;
  language_mode: "adaptive" | "english" | "tamil" | string;
  persona_register: string;
  gemini_safety_mode?: "off" | "relaxed" | "default" | string;
  custom_instructions?: string;
  thinking_level: string;
  voice_name: string;
  ollama_model: string;
  enable_google_search: boolean;
  echo_guard_mode: string;
  ttfa_ms: number;
  has_gemini_api_key: boolean;
  gemini_key_source: string;
  gemini_key_conflict: boolean;
  rag_stats: { doc_count: number; chunk_count: number };
  rag_auto_inject: boolean;
  plugins_loaded: number;
  mcp_connected: number;
  workflows_enabled: number;
  connectors_count: number;
  browser_connected: boolean;
  tools_count: number;
  transcripts: TranscriptItem[];
  pending_confirmations: PendingConfirmation[];
  web_url: string;
  theme: StudioTheme;
  reduced_motion: boolean;
  hud_sfx_enabled?: boolean;
  sidebar_collapsed: boolean;
  developer_mode: boolean;
  safety_preset: SafetyPreset;
  onboarding_completed: boolean;
  hotkey: string;
  gui_state?: GuiStateSnapshot;
}

export interface AlertItem {
  id: number;
  kind: "timer" | "alarm" | "reminder";
  title: string;
  trigger_at_local: string;
  trigger_at_utc: string;
  duration_seconds: number | null;
  status: string;
}

export interface NoteTaskItem {
  id: number;
  kind: "note" | "task";
  content: string;
  completed: boolean;
  created_at_local: string;
}

export interface TelemetryData {
  cpu_percent: number;
  cpu_cores: number;
  ram_used_gb: number;
  ram_total_gb: number;
  ram_percent: number;
  disks: Record<string, { free_gb: number; total_gb: number; percent_used: number }>;
  battery: {
    has_battery: boolean;
    percent?: number;
    plugged_in?: boolean;
    minutes_left?: number | null;
    power_source?: string;
  };
  uptime: string;
  alerts_active_count: number;
  pending_alerts: AlertItem[];
}

export interface AuditDayPoint {
  date: string;
  label: string;
  safe: number;
  confirm: number;
  restricted: number;
  denied: number;
  total: number;
}

export interface AuditHourPoint {
  hour: string;
  allowed: number;
  denied: number;
}

export interface TopToolStat {
  tool_name: string;
  count: number;
  denied_count: number;
  avg_duration_ms: number;
  risk_tier: string;
}

export interface AuditStatsResponse {
  counts: { total: number; allowed: number; denied: number; other: number };
  daily_14d: AuditDayPoint[];
  hourly_24h: AuditHourPoint[];
  top_tools: TopToolStat[];
}

export interface AuditRow {
  id: number;
  timestamp: string;
  session_id: string;
  tool_name: string;
  args_json: string;
  risk_tier: string;
  decision: string;
  channel: string;
  outcome: string;
  duration_ms: number;
}

export interface ToolCatalogEntry {
  name: string;
  category: string;
  description: string;
  default_tier: string;
  override_tier: string;
  effective_tier: string;
  untrusted_output: boolean;
  schema: {
    properties?: Record<string, Record<string, unknown>>;
    required?: string[];
  };
}

export interface PcStatusData {
  volume: { level: number | null; muted: boolean; error: string };
  brightness: { level: number | null; error: string };
  media: {
    has_session: boolean;
    app_id?: string;
    title?: string;
    artist?: string;
    album?: string;
    playback_status?: string;
  };
  windows: Array<{ hwnd: number; pid: number; process_name: string; title: string }>;
  browser_cdp: {
    connected?: boolean;
    cdp_port?: number;
    tabs?: Array<{ target_id: string; title: string; url: string }>;
  };
}

export interface StartMenuAppItem {
  id: string;
  name: string;
  path: string;
}

export interface WorkspaceFileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size_bytes: number;
  modified_local: string;
  category: string;
  exists?: boolean;
}

export interface ToastNotice {
  id: string;
  message: string;
  level: "info" | "success" | "warning" | "error";
}

export interface WsPacket {
  ts: string;
  type: string;
  payload: Record<string, unknown>;
}
