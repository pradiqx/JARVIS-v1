import React from "react";
import { useJarvis } from "../store";

interface RosterRow {
  code: string;
  role: string;
  status: string;
  tone: "signal" | "ok" | "warn" | "alert" | "muted";
  meta?: string;
}

export const SubsystemRosterPanel: React.FC = () => {
  const { loaded, snapshot, guiState } = useJarvis();

  const rows: RosterRow[] = [
    {
      code: "BRAIN",
      role: snapshot.is_offline ? (snapshot.ollama_model || "Ollama local") : "Gemini Live",
      status: !loaded ? "INIT" : snapshot.is_offline ? "LOCAL" : (snapshot.state || "READY").toUpperCase(),
      tone: snapshot.is_offline ? "alert" : "signal",
    },
    {
      code: "AUDIO",
      role: "Voice capture & TTS",
      status: snapshot.muted ? "MUTED" : "LIVE",
      tone: snapshot.muted ? "warn" : "ok",
    },
    {
      code: "MEMORY",
      role: "RAG & facts store",
      status: `${snapshot.rag_stats.doc_count} DOC`,
      tone: snapshot.rag_stats.doc_count > 0 ? "ok" : "muted",
      meta: `${snapshot.rag_stats.chunk_count} chunks`,
    },
    {
      code: "VISION",
      role: "Screen capture",
      status: snapshot.vision?.enabled ? (snapshot.vision.streaming ? "STREAM" : "ON") : "OFF",
      tone: snapshot.vision?.enabled ? "ok" : "muted",
    },
    {
      code: "BROWSER",
      role: "CDP session",
      status: snapshot.browser_connected ? "LINKED" : "IDLE",
      tone: snapshot.browser_connected ? "ok" : "muted",
    },
    {
      code: "MCP",
      role: "External servers",
      status: snapshot.mcp_connected > 0 ? `${snapshot.mcp_connected} ON` : "0 ON",
      tone: snapshot.mcp_connected > 0 ? "ok" : "muted",
    },
    {
      code: "PLUGINS",
      role: "Loaded extensions",
      status: snapshot.plugins_loaded > 0 ? `${snapshot.plugins_loaded} LOAD` : "0 LOAD",
      tone: snapshot.plugins_loaded > 0 ? "ok" : "muted",
    },
    {
      code: "FLOWS",
      role: "Automation jobs",
      status: snapshot.workflows_enabled > 0 ? `${snapshot.workflows_enabled} ON` : "0 ON",
      tone: snapshot.workflows_enabled > 0 ? "ok" : "muted",
    },
  ];

  const activeSwarm = guiState.swarm_tasks.filter(
    (t) => t.status === "queued" || t.status === "running"
  );

  const toneColor = (tone: RosterRow["tone"]) => {
    switch (tone) {
      case "ok":
        return "var(--second)";
      case "warn":
        return "var(--warn)";
      case "alert":
        return "var(--alert)";
      case "signal":
        return "var(--signal)";
      default:
        return "var(--muted)";
    }
  };

  return (
    <div className="space-y-3">
      <div className="divide-y divide-[color-mix(in_srgb,var(--line)_55%,transparent)]">
        {rows.map((r) => (
          <div key={r.code} className="flex items-center justify-between gap-2 py-1.5 text-xs">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="font-hud text-[10.5px] font-semibold tracking-[0.12em] text-[var(--text)] w-16 shrink-0">
                {r.code}
              </span>
              <span className="truncate font-sans text-[12px] text-[var(--muted)]">
                {r.role}
              </span>
            </div>
            <span
              className="font-data text-[9.5px] tracking-[0.1em] uppercase shrink-0"
              style={{ color: toneColor(r.tone) }}
            >
              {r.status}
            </span>
          </div>
        ))}
      </div>

      {activeSwarm.length > 0 && (
        <div className="border-t border-[var(--line)] pt-2.5 space-y-1.5">
          <div className="hud-lbl text-[var(--signal)]">Active Swarm ({activeSwarm.length})</div>
          {activeSwarm.slice(0, 4).map((t) => (
            <div key={t.id} className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="truncate text-[var(--text)]">{t.title}</span>
                <span className="font-data text-[9px] uppercase text-[var(--signal)]">
                  {t.status}
                </span>
              </div>
              <div className="kc-p">
                <i />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
