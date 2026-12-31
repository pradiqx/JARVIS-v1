import type { SpatialPanelId, SpatialSlot } from "../types";

export interface SpatialPanelMeta {
  id: SpatialPanelId;
  label: string;
  shortLabel: string;
  leaderLabel: string;
  defaultSlot: SpatialSlot;
  keywords: string;
  category: "Core" | "Command" | "Systems" | "Operations";
}

export const SPATIAL_PANELS: SpatialPanelMeta[] = [
  {
    id: "system",
    label: "System Pulse",
    shortLabel: "SYSTEM",
    leaderLabel: "SYSTEM",
    defaultSlot: "left",
    keywords: "cpu ram memory disk battery uptime latency health status metrics",
    category: "Core",
  },
  {
    id: "roster",
    label: "Subsystem Roster",
    shortLabel: "ROSTER",
    leaderLabel: "ROSTER",
    defaultSlot: "right",
    keywords: "agents subsystems brain audio vision browser mcp plugins workflows swarm",
    category: "Core",
  },
  {
    id: "approvals",
    label: "Approvals & Rules",
    shortLabel: "APPROVALS",
    leaderLabel: "WAITING",
    defaultSlot: "bottom",
    keywords: "confirmations queue deny approve security tiers rules permissions",
    category: "Core",
  },
  {
    id: "activity",
    label: "Live Activity Log",
    shortLabel: "ACTIVITY",
    leaderLabel: "ACTIVITY",
    defaultSlot: "right",
    keywords: "audit events logs history live actions",
    category: "Core",
  },
  {
    id: "chat",
    label: "Conversation Terminal",
    shortLabel: "TERMINAL",
    leaderLabel: "CHAT",
    defaultSlot: "bottom",
    keywords: "messages transcript conversation talk prompt send text",
    category: "Command",
  },
  {
    id: "workspace",
    label: "Google Workspace",
    shortLabel: "WORKSPACE",
    leaderLabel: "WORKSPACE",
    defaultSlot: "bottom",
    keywords: "gmail email mail calendar drive contacts tasks telegram",
    category: "Command",
  },
  {
    id: "tools",
    label: "Tools Studio",
    shortLabel: "TOOLS",
    leaderLabel: "TOOLS",
    defaultSlot: "bottom",
    keywords: "tool catalog run execute schema tiers",
    category: "Command",
  },
  {
    id: "audio",
    label: "Audio & Earbuds",
    shortLabel: "AUDIO",
    leaderLabel: "AUDIO",
    defaultSlot: "left",
    keywords: "microphone speaker earbuds bluetooth oneplus nord voice input output",
    category: "Systems",
  },
  {
    id: "pc",
    label: "PC & Media Control",
    shortLabel: "PC CTRL",
    leaderLabel: "PC",
    defaultSlot: "left",
    keywords: "volume brightness media play pause lock sleep restart shutdown",
    category: "Systems",
  },
  {
    id: "screen",
    label: "Screen Vision",
    shortLabel: "VISION",
    leaderLabel: "VISION",
    defaultSlot: "right",
    keywords: "camera screen capture monitor ocr preview",
    category: "Systems",
  },
  {
    id: "extensions",
    label: "Extensions Mesh",
    shortLabel: "MESH",
    leaderLabel: "MESH",
    defaultSlot: "right",
    keywords: "plugins mcp servers connectors org chart",
    category: "Systems",
  },
  {
    id: "apps",
    label: "Apps & Browser",
    shortLabel: "APPS",
    leaderLabel: "APPS",
    defaultSlot: "bottom",
    keywords: "start menu launch chrome edge cdp browser tabs url",
    category: "Systems",
  },
  {
    id: "schedules",
    label: "Schedules & Gantt",
    shortLabel: "SCHEDULES",
    leaderLabel: "SCHEDULE",
    defaultSlot: "bottom",
    keywords: "timers alarms reminders cron jobs workflows gantt overnight",
    category: "Operations",
  },
  {
    id: "telemetry",
    label: "Telemetry & RAG",
    shortLabel: "TELEMETRY",
    leaderLabel: "USAGE",
    defaultSlot: "bottom",
    keywords: "analytics chart audit 14d hourly memory rag stats",
    category: "Operations",
  },
  {
    id: "settings",
    label: "HUD & Core Settings",
    shortLabel: "SETTINGS",
    leaderLabel: "CONFIG",
    defaultSlot: "right",
    keywords: "palette theme sfx motion safety preset persona model ollama gemini",
    category: "Operations",
  },
];

export const SPATIAL_PANEL_MAP: Record<SpatialPanelId, SpatialPanelMeta> = Object.fromEntries(
  SPATIAL_PANELS.map((p) => [p.id, p])
) as Record<SpatialPanelId, SpatialPanelMeta>;

export const VALID_SPATIAL_PANEL_IDS = new Set<string>(SPATIAL_PANELS.map((p) => p.id));

export const HUD_PALETTES: Array<{
  id: "ember" | "cyan" | "blue" | "ice";
  label: string;
  swatch: string;
  note: string;
}> = [
  { id: "ember", label: "EMBER", swatch: "#F0A060", note: "Mark-series gold + teal" },
  { id: "cyan", label: "CYAN", swatch: "#3FD8F0", note: "Arc Reactor cyan" },
  { id: "blue", label: "BLUE", swatch: "#2E9BFF", note: "Deep blueprint blue" },
  { id: "ice", label: "ICE", swatch: "#D9E4EC", note: "Monochrome silver" },
];
