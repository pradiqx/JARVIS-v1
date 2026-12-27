import React, { useCallback, useEffect, useState } from "react";
import { ArrowUp, BookOpen, Clipboard, FileText, Folder, Play, Plus, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AlertItem, WorkspaceFileEntry } from "../types";
import { HudPanel } from "../components/HudPanel";

interface SchedulesViewProps {
  mobile?: boolean;
}

interface WorkflowRow {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  trigger_type: string;
  trigger_summary: string;
  steps_count: number;
}

interface WorkflowRunRow {
  id: string;
  workflow_name: string;
  status: string;
  summary: string;
  started_at_local?: string;
}

interface TemplateRow {
  id: string;
  name: string;
  category: string;
  description: string;
}

export const SchedulesView: React.FC<SchedulesViewProps> = ({ mobile = false }) => {
  const { refreshSnapshot, pushToast, lastEventCounter } = useJarvis();
  const [leftTab, setLeftTab] = useState<"schedules" | "files">("schedules");

  // Workflows + Timers
  const [workflows, setWorkflows] = useState<WorkflowRow[]>([]);
  const [templates, setTemplates] = useState<TemplateRow[]>([]);
  const [runs, setRuns] = useState<WorkflowRunRow[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

  const [alertKind, setAlertKind] = useState<"timer" | "reminder" | "alarm">("timer");
  const [alertTitle, setAlertTitle] = useState("Stretch & Hydrate");
  const [alertValue, setAlertValue] = useState("300");

  // Files & Clipboard (PathGuard enforced)
  const [currentDir, setCurrentDir] = useState("");
  const [parentDir, setParentDir] = useState("");
  const [roots, setRoots] = useState<string[]>([]);
  const [files, setFiles] = useState<WorkspaceFileEntry[]>([]);
  const [preview, setPreview] = useState<{ path: string; name: string; content: string } | null>(
    null
  );
  const [clipText, setClipText] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [wf, prod, clip] = await Promise.all([
        api<{ workflows: WorkflowRow[]; templates: TemplateRow[]; runs: WorkflowRunRow[] }>(
          "/api/workflows"
        ),
        api<{ alerts: AlertItem[] }>("/api/productivity"),
        api<{ text: string }>("/api/pc/clipboard"),
      ]);
      setWorkflows(wf.workflows ?? []);
      setTemplates(wf.templates ?? []);
      setRuns(wf.runs ?? []);
      setAlerts(prod.alerts ?? []);
      setClipText(clip.text ?? "");
    } catch {
      /* ignore transient fetch error */
    }
  }, []);

  const loadDir = useCallback(
    async (dir = "") => {
      try {
        const res = await api<{
          current_path: string;
          parent_path: string;
          roots: string[];
          entries: WorkspaceFileEntry[];
        }>(`/api/pc/files${dir ? `?path=${encodeURIComponent(dir)}` : ""}`);
        setCurrentDir(res.current_path ?? "");
        setParentDir(res.parent_path ?? "");
        setRoots(res.roots ?? []);
        setFiles(res.entries ?? []);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Folder blocked by PathGuard", "error");
      }
    },
    [pushToast]
  );

  useEffect(() => {
    void loadAll();
    void loadDir("");
  }, [loadAll, loadDir, lastEventCounter]);

  const nowDate = new Date();
  const nowPct = ((nowDate.getHours() * 60 + nowDate.getMinutes()) / 1440) * 100;

  const renderLeftPanel = (
    <HudPanel
      title={leftTab === "schedules" ? "SCHEDULED JOBS & TIMERS" : "FILES & CLIPBOARD"}
      chip={leftTab === "schedules" ? `${workflows.length} JOBS` : `${files.length} ITEMS`}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 440, height: 788 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${leftTab === "schedules" ? "primary" : ""}`}
            onClick={() => setLeftTab("schedules")}
          >
            CRON / TIMERS
          </button>
          <button
            type="button"
            className={`hud-btn ${leftTab === "files" ? "primary" : ""}`}
            onClick={() => setLeftTab("files")}
          >
            FILES &amp; CLIP
          </button>
        </div>
      }
    >
      {leftTab === "schedules" ? (
        <div className="space-y-3 text-xs">
          {/* Create Timer / Reminder / Alarm */}
          <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2.5 space-y-2">
            <div className="font-mono text-[10px] text-[var(--second)]">
              NEW TIMER / REMINDER / ALARM
            </div>
            <div className="flex gap-1.5">
              <select
                value={alertKind}
                onChange={(e) => {
                  const k = e.target.value as typeof alertKind;
                  setAlertKind(k);
                  setAlertValue(k === "timer" ? "300" : "5:00 PM");
                }}
                className="hud-input w-28"
              >
                <option value="timer">Timer (s)</option>
                <option value="reminder">Reminder</option>
                <option value="alarm">Alarm</option>
              </select>
              <input
                type="text"
                value={alertTitle}
                onChange={(e) => setAlertTitle(e.target.value)}
                placeholder="Label..."
                className="hud-input flex-1"
              />
              <input
                type="text"
                value={alertValue}
                onChange={(e) => setAlertValue(e.target.value)}
                placeholder={alertKind === "timer" ? "300" : "5:00 PM"}
                className="hud-input w-20"
              />
            </div>
            <button
              type="button"
              className="hud-btn primary"
              onClick={async () => {
                await api("/api/productivity/alerts", {
                  method: "POST",
                  body:
                    alertKind === "timer"
                      ? { kind: "timer", title: alertTitle.trim(), seconds: Number(alertValue) || 60 }
                      : { kind: alertKind, title: alertTitle.trim(), time_str: alertValue.trim() },
                });
                await loadAll();
                pushToast(`Scheduled ${alertKind}: ${alertTitle}`, "success");
              }}
            >
              <Plus className="h-3 w-3" /> ADD {alertKind.toUpperCase()}
            </button>
          </div>

          {/* Cron Workflows */}
          <div className="space-y-1.5">
            <div className="font-mono text-[10px] text-[var(--second)]">
              CRON WORKFLOWS ({workflows.length})
            </div>
            {workflows.map((w) => (
              <div
                key={w.id}
                className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] px-2.5 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate font-semibold text-[var(--text)]">{w.name}</div>
                  <div className="truncate font-mono text-[9.5px] text-[var(--muted)]">
                    {w.trigger_summary}
                  </div>
                </div>
                <div className="flex shrink-0 gap-1">
                  <button
                    type="button"
                    className={`hud-btn ${w.enabled ? "primary" : ""}`}
                    onClick={() =>
                      void api(`/api/workflows/${encodeURIComponent(w.id)}`, {
                        method: "POST",
                        body: { action: "toggle", enabled: !w.enabled },
                      }).then(() => {
                        void refreshSnapshot();
                        void loadAll();
                      })
                    }
                  >
                    {w.enabled ? "ON" : "OFF"}
                  </button>
                  <button
                    type="button"
                    className="hud-btn"
                    onClick={() =>
                      void api(`/api/workflows/${encodeURIComponent(w.id)}`, {
                        method: "POST",
                        body: { action: "run" },
                      }).then(() => loadAll())
                    }
                  >
                    <Play className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Starter Templates */}
          {templates.length > 0 && (
            <div className="space-y-1.5">
              <div className="font-mono text-[10px] text-[var(--muted)]">INSTALLABLE TEMPLATES</div>
              <div className="flex flex-wrap gap-1.5">
                {templates.map((tpl) => (
                  <button
                    key={tpl.id}
                    type="button"
                    className="hud-btn"
                    onClick={async () => {
                      await api("/api/workflows", {
                        method: "POST",
                        body: { template_id: tpl.id, enabled: true },
                      });
                      await refreshSnapshot();
                      await loadAll();
                      pushToast(`Installed template: ${tpl.name}`, "success");
                    }}
                  >
                    <Plus className="h-2.5 w-2.5" /> {tpl.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-3 text-xs">
          <div className="flex flex-wrap items-center gap-1" data-interactive="true">
            {currentDir && (
              <button
                type="button"
                className="hud-btn"
                onClick={() => void loadDir(parentDir)}
              >
                <ArrowUp className="h-3 w-3" /> UP
              </button>
            )}
            <button type="button" className="hud-btn" onClick={() => void loadDir("")}>
              ROOTS
            </button>
            {roots.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => void loadDir(r)}
                className={`hud-btn ${currentDir === r ? "primary" : ""}`}
              >
                {r.split("\\").pop() || r}
              </button>
            ))}
          </div>

          <div className="max-h-72 space-y-1 overflow-y-auto">
            {files.map((f) => (
              <div
                key={f.path}
                className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] px-2.5 py-1.5"
              >
                <button
                  type="button"
                  onClick={async () => {
                    if (f.is_dir) {
                      void loadDir(f.path);
                    } else {
                      try {
                        const res = await api<{ path: string; name: string; content: string }>(
                          `/api/pc/files/read?path=${encodeURIComponent(f.path)}`
                        );
                        setPreview(res);
                      } catch (err) {
                        pushToast(err instanceof Error ? err.message : "Preview blocked", "error");
                      }
                    }
                  }}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  {f.is_dir ? (
                    <Folder className="h-3.5 w-3.5 shrink-0 text-[var(--signal)]" />
                  ) : (
                    <FileText className="h-3.5 w-3.5 shrink-0 text-[var(--second)]" />
                  )}
                  <span className="truncate font-mono text-[11px] text-[var(--text)]">{f.name}</span>
                </button>
                <div className="flex shrink-0 gap-1">
                  <button
                    type="button"
                    className="hud-btn"
                    title="Index into Local RAG"
                    onClick={() =>
                      void api("/api/rag/index", { method: "POST", body: { path: f.path } }).then(
                        () => pushToast(`Indexed ${f.name}`, "success")
                      )
                    }
                  >
                    <BookOpen className="h-3 w-3" />
                  </button>
                  <button
                    type="button"
                    className="hud-btn danger"
                    title="Recycle Bin Delete (Tier 2)"
                    onClick={() =>
                      void api("/api/pc/files/delete", { method: "POST", body: { path: f.path } }).then(
                        () => loadDir(currentDir)
                      )
                    }
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          {preview && (
            <div className="border border-[var(--line)] bg-[var(--void)] p-2">
              <div className="mb-1 flex justify-between font-mono text-[10px] text-[var(--signal)]">
                <span>PREVIEW: {preview.name}</span>
                <button type="button" onClick={() => setPreview(null)}>
                  CLOSE
                </button>
              </div>
              <pre className="max-h-28 overflow-auto font-mono text-[10px] text-[var(--text)]">
                {preview.content}
              </pre>
            </div>
          )}

          {/* Windows Clipboard */}
          <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2.5 space-y-1.5">
            <div className="flex items-center justify-between font-mono text-[10px] text-[var(--second)]">
              <span className="inline-flex items-center gap-1">
                <Clipboard className="h-3 w-3" /> WINDOWS CLIPBOARD (REDACTED)
              </span>
              <button
                type="button"
                className="hud-btn"
                onClick={() =>
                  void api<{ text: string }>("/api/pc/clipboard").then((c) =>
                    setClipText(c.text ?? "")
                  )
                }
              >
                <RefreshCw className="h-2.5 w-2.5" />
              </button>
            </div>
            <textarea
              rows={2}
              value={clipText}
              onChange={(e) => setClipText(e.target.value)}
              className="hud-input font-mono text-[11px]"
            />
            <button
              type="button"
              className="hud-btn primary"
              onClick={() =>
                void api("/api/pc/clipboard", { method: "POST", body: { text: clipText } })
              }
            >
              WRITE CLIPBOARD
            </button>
          </div>
        </div>
      )}
    </HudPanel>
  );

  const renderTimeline = (
    <HudPanel
      title="TODAY ACROSS SUBSYSTEMS (24H TIMELINE)"
      chip={`NOW ${nowDate.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false })}`}
      style={mobile ? undefined : { position: "absolute", left: 492, top: 84, width: 916, height: 400 }}
    >
      <div className="relative flex h-full flex-col justify-between">
        {/* Hour ruler */}
        <div className="flex justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[9.5px] text-[var(--muted)]">
          {["00:00", "04:00", "08:00", "12:00", "16:00", "20:00", "24:00"].map((h) => (
            <span key={h}>{h}</span>
          ))}
        </div>

        {/* Swimlanes */}
        <div className="relative my-2 flex-1 space-y-2.5 overflow-y-auto">
          <div
            className="pointer-events-none absolute top-0 bottom-0 z-10 w-[2px]"
            style={{
              left: `${nowPct.toFixed(1)}%`,
              background: "var(--signal-hi)",
              boxShadow: "0 0 10px var(--signal)",
            }}
          />
          {[
            { label: "CRON ENGINE", items: workflows.map((w) => w.name) },
            { label: "TIMERS & ALERTS", items: alerts.map((a) => `${a.title} (${a.trigger_at_local})`) },
            { label: "VOICE SESSION", items: ["Warm Standby 90s", "EchoGuard Half-Duplex"] },
            { label: "LOCAL RAG", items: ["FTS5 + Multilingual ONNX Auto Sync"] },
          ].map((lane, lidx) => (
            <div
              key={lane.label}
              className="relative flex items-center border border-[var(--line)]/60 bg-[var(--bg-input)] px-3 py-3"
            >
              <div className="w-32 shrink-0 font-mono text-[10px] font-semibold text-[var(--second)]">
                {lane.label}
              </div>
              <div className="relative flex flex-1 flex-wrap gap-1.5">
                {lane.items.length === 0 ? (
                  <span className="font-mono text-[10px] text-[var(--muted)]">Standing by</span>
                ) : (
                  lane.items.slice(0, 4).map((txt, idx) => (
                    <span
                      key={`${lidx}-${idx}`}
                      className="hud-chip"
                      style={{ borderColor: idx === 0 ? "var(--signal)" : "var(--signal-dim)" }}
                    >
                      {txt}
                    </span>
                  ))
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </HudPanel>
  );

  const renderLog = (
    <HudPanel
      title="EXECUTION & NOTIFICATION LOG"
      chip={`${runs.length + alerts.length} EVENTS`}
      style={mobile ? undefined : { position: "absolute", left: 492, top: 500, width: 916, height: 372 }}
    >
      <div className="space-y-1.5 font-mono text-[11px]">
        {alerts.map((a) => (
          <div
            key={`al-${a.id}`}
            className="flex items-center justify-between border-b border-[var(--line)]/60 py-1.5"
          >
            <div>
              <span className="hud-chip warn mr-2">{a.kind.toUpperCase()}</span>
              <span className="text-[var(--text)]">{a.title}</span>
              <span className="ml-2 text-[10px] text-[var(--muted)]">{a.trigger_at_local}</span>
            </div>
            <button
              type="button"
              className="hud-btn danger"
              onClick={() =>
                void api(`/api/productivity/alerts/${a.id}`, {
                  method: "POST",
                  body: { action: "cancel" },
                }).then(() => loadAll())
              }
            >
              CANCEL
            </button>
          </div>
        ))}
        {runs.map((r) => (
          <div
            key={r.id}
            className="flex items-center justify-between border-b border-[var(--line)]/60 py-1.5"
          >
            <div>
              <span className={`hud-chip mr-2 ${r.status === "failed" ? "alert" : ""}`}>
                {r.status.toUpperCase()}
              </span>
              <strong className="text-[var(--signal-hi)]">{r.workflow_name}</strong>
              <span className="ml-2 text-[var(--second)]">{r.summary}</span>
            </div>
            <span className="text-[10px] text-[var(--muted)]">{r.started_at_local || ""}</span>
          </div>
        ))}
        {alerts.length === 0 && runs.length === 0 && (
          <div className="py-8 text-center text-[var(--muted)]">
            &gt; No recent workflow runs or scheduled notifications recorded.
          </div>
        )}
      </div>
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        {renderLeftPanel}
        {renderTimeline}
        {renderLog}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {renderLeftPanel}
      {renderTimeline}
      {renderLog}
    </div>
  );
};
