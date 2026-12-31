import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowUp,
  BookOpen,
  Clipboard,
  FileText,
  Folder,
  Play,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AlertItem, WorkspaceFileEntry } from "../types";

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

const RELEVANT_EVENTS = new Set(["snapshot", "tool_res", "rag", "alert"]);

export const SchedulesView: React.FC<SchedulesViewProps> = () => {
  const { refreshSnapshot, pushToast, lastEventCounter, lastEventType } = useJarvis();

  const [workflows, setWorkflows] = useState<WorkflowRow[]>([]);
  const [templates, setTemplates] = useState<TemplateRow[]>([]);
  const [runs, setRuns] = useState<WorkflowRunRow[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

  const [alertKind, setAlertKind] = useState<"timer" | "reminder" | "alarm">("timer");
  const [alertTitle, setAlertTitle] = useState("");
  const [alertValue, setAlertValue] = useState("300");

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
        pushToast(err instanceof Error ? err.message : "Folder unavailable", "error");
      }
    },
    [pushToast]
  );

  useEffect(() => {
    void loadAll();
    void loadDir("");
  }, [loadAll, loadDir]);

  useEffect(() => {
    if (lastEventCounter > 0 && RELEVANT_EVENTS.has(lastEventType)) {
      void loadAll();
    }
  }, [lastEventCounter, lastEventType, loadAll]);

  const createAlert = async () => {
    const label = alertTitle.trim() || alertKind[0].toUpperCase() + alertKind.slice(1);
    try {
      await api("/api/productivity/alerts", {
        method: "POST",
        body:
          alertKind === "timer"
            ? { kind: "timer", title: label, seconds: Number(alertValue) || 60 }
            : { kind: alertKind, title: label, time_str: alertValue.trim() },
      });
      setAlertTitle("");
      await loadAll();
      pushToast(`Added ${alertKind}: ${label}`, "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed creating item", "error");
    }
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {/* Timers */}
      <section className="card space-y-4 p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[var(--text)]">Timers</h2>
          {alerts.length > 0 && (
            <span className="badge tabular">{alerts.length}</span>
          )}
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          <select
            value={alertKind}
            onChange={(e) => {
              const k = e.target.value as typeof alertKind;
              setAlertKind(k);
              setAlertValue(k === "timer" ? "300" : "5:00 PM");
            }}
            className="input hud-input w-28"
          >
            <option value="timer">Timer (s)</option>
            <option value="reminder">Reminder</option>
            <option value="alarm">Alarm</option>
          </select>
          <input
            type="text"
            value={alertTitle}
            onChange={(e) => setAlertTitle(e.target.value)}
            placeholder="Label"
            className="input hud-input min-w-0 flex-1"
          />
          <input
            type="text"
            value={alertValue}
            onChange={(e) => setAlertValue(e.target.value)}
            placeholder={alertKind === "timer" ? "300" : "5:00 PM"}
            className="input hud-input w-24"
          />
          <button
            type="button"
            className="btn btn-primary hud-btn primary"
            onClick={() => void createAlert()}
          >
            <Plus className="h-3.5 w-3.5" />
            Add
          </button>
        </div>

        {alerts.length > 0 && (
          <div className="space-y-1.5 text-xs">
            {alerts.map((a) => (
              <div
                key={a.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="badge">{a.kind}</span>
                    <span className="truncate font-medium text-[var(--text)]">{a.title}</span>
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] text-[var(--muted)]">
                    {a.trigger_at_local}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-danger hud-btn danger"
                  onClick={() =>
                    void api(`/api/productivity/alerts/${a.id}`, {
                      method: "POST",
                      body: { action: "cancel" },
                    }).then(() => loadAll())
                  }
                >
                  Cancel
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Routines */}
      <section className="card space-y-4 p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[var(--text)]">Routines</h2>
          {workflows.length > 0 && (
            <span className="badge tabular">{workflows.length}</span>
          )}
        </div>

        {workflows.length === 0 ? (
          <div className="text-xs text-[var(--muted)]">No routines configured.</div>
        ) : (
          <div className="space-y-1.5 text-xs">
            {workflows.map((w) => (
              <div
                key={w.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate font-medium text-[var(--text)]">{w.name}</div>
                  <div className="truncate font-mono text-[10px] text-[var(--muted)]">
                    {w.trigger_summary}
                  </div>
                </div>
                <div className="flex shrink-0 gap-1">
                  <button
                    type="button"
                    className={`btn hud-btn ${w.enabled ? "btn-primary primary" : ""}`}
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
                    {w.enabled ? "On" : "Off"}
                  </button>
                  <button
                    type="button"
                    className="btn hud-btn"
                    aria-label={`Run ${w.name}`}
                    onClick={() =>
                      void api(`/api/workflows/${encodeURIComponent(w.id)}`, {
                        method: "POST",
                        body: { action: "run" },
                      })
                        .then(() => loadAll())
                        .catch((err) =>
                          pushToast(err instanceof Error ? err.message : "Run failed", "error")
                        )
                    }
                  >
                    <Play className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {templates.length > 0 && (
          <div className="space-y-1.5 border-t border-[var(--line)] pt-3 text-xs">
            <div className="text-[11px] font-medium text-[var(--muted)]">Templates</div>
            <div className="flex flex-wrap gap-1.5">
              {templates.map((tpl) => (
                <button
                  key={tpl.id}
                  type="button"
                  className="btn hud-btn"
                  onClick={async () => {
                    try {
                      await api("/api/workflows", {
                        method: "POST",
                        body: { template_id: tpl.id, enabled: true },
                      });
                      await refreshSnapshot();
                      await loadAll();
                      pushToast(`Added ${tpl.name}`, "success");
                    } catch (err) {
                      pushToast(err instanceof Error ? err.message : "Install failed", "error");
                    }
                  }}
                >
                  <Plus className="h-3 w-3" />
                  {tpl.name}
                </button>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Files */}
      <section className="card space-y-3 p-4 lg:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-[var(--text)]">Files</h2>
          <div className="flex flex-wrap items-center gap-1">
            {currentDir && (
              <button type="button" className="btn hud-btn" onClick={() => void loadDir(parentDir)}>
                <ArrowUp className="h-3.5 w-3.5" />
                Up
              </button>
            )}
            <button type="button" className="btn hud-btn" onClick={() => void loadDir("")}>
              Roots
            </button>
            {roots.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => void loadDir(r)}
                className={`btn hud-btn ${currentDir === r ? "btn-primary primary" : ""}`}
              >
                {r.split("\\").pop() || r}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 text-xs">
          <div className="space-y-2 lg:col-span-7">
            <div className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
              {files.length === 0 ? (
                <div className="py-4 text-[var(--muted)]">No files in this folder.</div>
              ) : (
                files.map((f) => (
                  <div
                    key={f.path}
                    className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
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
                            pushToast(
                              err instanceof Error ? err.message : "Preview unavailable",
                              "error"
                            );
                          }
                        }
                      }}
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                    >
                      {f.is_dir ? (
                        <Folder className="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
                      ) : (
                        <FileText className="h-3.5 w-3.5 shrink-0 text-[var(--muted)]" />
                      )}
                      <span className="truncate font-mono text-[11px] text-[var(--text)]">
                        {f.name}
                      </span>
                    </button>
                    <div className="flex shrink-0 gap-1">
                      <button
                        type="button"
                        className="btn hud-btn"
                        title="Index into knowledge base"
                        aria-label={`Index ${f.name}`}
                        onClick={() =>
                          void api("/api/rag/index", { method: "POST", body: { path: f.path } })
                            .then(() => {
                              void refreshSnapshot();
                              pushToast(`Indexed ${f.name}`, "success");
                            })
                            .catch((err) =>
                              pushToast(err instanceof Error ? err.message : "Index failed", "error")
                            )
                        }
                      >
                        <BookOpen className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger hud-btn danger"
                        title="Move to Recycle Bin"
                        aria-label={`Delete ${f.name}`}
                        onClick={() =>
                          void api("/api/pc/files/delete", {
                            method: "POST",
                            body: { path: f.path },
                          })
                            .then(() => loadDir(currentDir))
                            .catch((err) =>
                              pushToast(err instanceof Error ? err.message : "Delete failed", "error")
                            )
                        }
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>

            {preview && (
              <div className="rounded-lg border border-[var(--line)] bg-[var(--void)] p-3">
                <div className="mb-1.5 flex items-center justify-between font-mono text-[11px] text-[var(--text-secondary)]">
                  <span>{preview.name}</span>
                  <button
                    type="button"
                    className="btn hud-btn"
                    onClick={() => setPreview(null)}
                  >
                    Close
                  </button>
                </div>
                <pre className="max-h-40 overflow-auto font-mono text-[11px] text-[var(--text)]">
                  {preview.content}
                </pre>
              </div>
            )}
          </div>

          <div className="space-y-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] p-3 lg:col-span-5">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--muted)]">
                <Clipboard className="h-3.5 w-3.5" />
                Clipboard
              </span>
              <button
                type="button"
                className="btn hud-btn"
                aria-label="Refresh clipboard"
                onClick={() =>
                  void api<{ text: string }>("/api/pc/clipboard").then((c) =>
                    setClipText(c.text ?? "")
                  )
                }
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </div>
            <textarea
              rows={4}
              value={clipText}
              onChange={(e) => setClipText(e.target.value)}
              className="input hud-input w-full font-mono text-[11px]"
            />
            <button
              type="button"
              className="btn btn-primary hud-btn primary"
              onClick={() =>
                void api("/api/pc/clipboard", { method: "POST", body: { text: clipText } })
                  .then(() => pushToast("Clipboard updated.", "success"))
                  .catch((err) =>
                    pushToast(err instanceof Error ? err.message : "Clipboard update failed", "error")
                  )
              }
            >
              Update Clipboard
            </button>
          </div>
        </div>
      </section>

      {/* Execution log (hidden when empty) */}
      {runs.length > 0 && (
        <section className="card space-y-2 p-4 lg:col-span-2">
          <h2 className="text-sm font-semibold text-[var(--text)]">Recent Runs</h2>
          <div className="space-y-1.5 font-mono text-[11px]">
            {runs.map((r) => (
              <div
                key={r.id}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--line)]/60 py-1.5"
              >
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  <span className={`badge ${r.status === "failed" ? "error" : ""}`}>
                    {r.status}
                  </span>
                  <span className="font-medium text-[var(--text)]">{r.workflow_name}</span>
                  <span className="truncate text-[var(--muted)]">{r.summary}</span>
                </div>
                {r.started_at_local && (
                  <span className="tabular text-[10px] text-[var(--muted)]">
                    {r.started_at_local}
                  </span>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
