import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Globe,
  KeyRound,
  Mail,
  Play,
  Plug,
  Plus,
  Puzzle,
  RefreshCw,
  Send,
  Server,
  Trash2,
  Webhook,
  Wrench,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow, NoteTaskItem } from "../types";
import { HudPanel } from "../components/HudPanel";
import { ToolsStudioView } from "./ToolsStudioView";
import { WorkspaceView } from "./WorkspaceView";

interface CommandViewProps {
  mobile?: boolean;
}

interface WorkflowRow {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  trigger_type: string;
  trigger_summary: string;
}

interface PluginRow {
  id: string;
  name: string;
  version: string;
  status: string;
  enabled: boolean;
  risk_tier: string;
  description: string;
  error?: string;
}

interface McpRow {
  id: string;
  transport: string;
  status: string;
  enabled: boolean;
  tool_count: number;
  target: string;
  error?: string;
}

interface GallerySecretFieldRow {
  key: string;
  label: string;
  required: boolean;
  is_secret: boolean;
  placeholder?: string;
  has_value: boolean;
  value?: string;
}

interface GalleryRow {
  id: string;
  name: string;
  category?: string;
  kind?: "native" | "mcp" | string;
  enabled: boolean;
  configured?: boolean;
  status?: string;
  description?: string;
  tools?: string[];
  secret_fields?: GallerySecretFieldRow[];
  auth_status?: {
    oauth_connected?: boolean;
    has_client_id?: boolean;
    app_password_configured?: boolean;
    gmail_address?: string;
    active_mode?: string;
  };
}

interface RestRow {
  id: string;
  name: string;
  base_url: string;
  enabled: boolean;
  tools: string[];
  error?: string;
}

export const CommandView: React.FC<CommandViewProps> = ({ mobile = false }) => {
  const { snapshot, setActiveTab, refreshSnapshot, pushToast, lastEventCounter } = useJarvis();
  const [boardMode, setBoardMode] = useState<"kanban" | "tools" | "extensions" | "workspace">(
    "kanban"
  );
  const [expandedGalleryId, setExpandedGalleryId] = useState<string | null>(null);
  const [secretDrafts, setSecretDrafts] = useState<Record<string, string>>({});

  // Ask Jarvis / Task quick bar
  const [askPrompt, setAskPrompt] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [lastAck, setLastAck] = useState("");

  // Kanban live datasets
  const [notesTasks, setNotesTasks] = useState<NoteTaskItem[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowRow[]>([]);
  const [recentAudit, setRecentAudit] = useState<AuditRow[]>([]);
  const [newTaskDraft, setNewTaskDraft] = useState("");

  // Extensions (Plugins, MCP, Gallery, REST)
  const [plugins, setPlugins] = useState<PluginRow[]>([]);
  const [mcpServers, setMcpServers] = useState<McpRow[]>([]);
  const [gallery, setGallery] = useState<GalleryRow[]>([]);
  const [restList, setRestList] = useState<RestRow[]>([]);

  const [mcpId, setMcpId] = useState("local_mcp");
  const [mcpTransport, setMcpTransport] = useState<"stdio" | "streamable_http">("stdio");
  const [mcpCmd, setMcpCmd] = useState("uv");
  const [mcpArgs, setMcpArgs] = useState("run python -m my_mcp_server");
  const [mcpUrl, setMcpUrl] = useState("http://127.0.0.1:8080/mcp");

  const [restId, setRestId] = useState("custom_api");
  const [restName, setRestName] = useState("Custom API");
  const [restBaseUrl, setRestBaseUrl] = useState("https://api.example.com");

  const loadAll = useCallback(async () => {
    try {
      const [prod, wf, aud, plg, mcp, ext] = await Promise.all([
        api<{ notes_tasks: NoteTaskItem[] }>("/api/productivity"),
        api<{ workflows: WorkflowRow[] }>("/api/workflows"),
        api<{ entries: AuditRow[] }>("/api/audit?limit=15"),
        api<{ plugins: PluginRow[] }>("/api/plugins"),
        api<{ servers: McpRow[] }>("/api/mcp"),
        api<{ gallery: GalleryRow[]; rest_connectors: RestRow[] }>("/api/extensions/overview"),
      ]);
      setNotesTasks(prod.notes_tasks ?? []);
      setWorkflows(wf.workflows ?? []);
      setRecentAudit(aud.entries ?? []);
      setPlugins(plg.plugins ?? []);
      setMcpServers(mcp.servers ?? []);
      setGallery(ext.gallery ?? []);
      setRestList(ext.rest_connectors ?? []);
    } catch {
      /* ignore background load error */
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll, lastEventCounter]);

  useEffect(() => {
    const onSelectTool = () => setBoardMode("tools");
    const onOpenWorkspace = () => setBoardMode("workspace");
    window.addEventListener("jarvis:select-tool", onSelectTool);
    window.addEventListener("jarvis:open-workspace", onOpenWorkspace);
    return () => {
      window.removeEventListener("jarvis:select-tool", onSelectTool);
      window.removeEventListener("jarvis:open-workspace", onOpenWorkspace);
    };
  }, []);

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = askPrompt.trim();
    if (!q || submitting) return;
    setSubmitting(true);
    try {
      await api("/api/session/text", { method: "POST", body: { text: q } });
      setLastAck(`Dispatched: "${q}"`);
      setAskPrompt("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Dispatch failed", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const pendingConfirms = snapshot.pending_confirmations ?? [];
  const openTasks = notesTasks.filter((n) => !n.completed);
  const enabledWorkflows = workflows.filter((w) => w.enabled);

  const renderCommandBar = (
    <HudPanel
      title="COMMAND · ASK JARVIS"
      chip={`${snapshot.tools_count} TOOLS LIVE`}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 1376, height: 124 }}
      headerRight={
        <div className="flex flex-wrap gap-1" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${boardMode === "kanban" ? "primary" : ""}`}
            onClick={() => setBoardMode("kanban")}
          >
            PIPELINE BOARD
          </button>
          <button
            type="button"
            className={`hud-btn ${boardMode === "tools" ? "primary" : ""}`}
            onClick={() => setBoardMode("tools")}
          >
            <Wrench className="h-3 w-3" /> TOOL RUNNER ({snapshot.tools_count})
          </button>
          <button
            type="button"
            className={`hud-btn ${boardMode === "extensions" ? "primary" : ""}`}
            onClick={() => setBoardMode("extensions")}
          >
            <Puzzle className="h-3 w-3" /> PLUGINS · MCP · REST
          </button>
          <button
            type="button"
            className={`hud-btn ${boardMode === "workspace" ? "primary" : ""}`}
            onClick={() => setBoardMode("workspace")}
          >
            <Mail className="h-3 w-3" /> GMAIL &amp; WORKSPACE
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-1.5">
        <form onSubmit={handleAsk} className="flex gap-2" data-interactive="true">
          <input
            type="text"
            value={askPrompt}
            onChange={(e) => setAskPrompt(e.target.value)}
            placeholder="Command JARVIS (e.g. Open Notepad, Check battery, Search Tamil news, Create reminder at 6 PM)..."
            className="hud-input flex-1 text-sm"
          />
          <button type="submit" disabled={submitting || !askPrompt.trim()} className="hud-btn big primary">
            <Send className="h-3.5 w-3.5" /> DISPATCH
          </button>
        </form>
        {lastAck && (
          <div className="font-mono text-[10px] text-[var(--signal)]">
            &gt; {lastAck}
          </div>
        )}
      </div>
    </HudPanel>
  );

  const renderMainBoard = (
    <HudPanel
      title={
        boardMode === "kanban"
          ? "TASK & PIPELINE BOARD"
          : boardMode === "tools"
          ? `INTERACTIVE TOOL RUNNER (${snapshot.tools_count})`
          : boardMode === "workspace"
          ? "GOOGLE WORKSPACE · GMAIL, CALENDAR, DRIVE & TASKS"
          : "CONNECTED APPS, PLUGINS, MCP & REST"
      }
      chip={
        boardMode === "kanban"
          ? `${auditStatsDoneLabel(recentAudit)}`
          : boardMode === "workspace"
          ? "LIVE WORKSPACE"
          : "HOT-RELOAD"
      }
      style={mobile ? undefined : { position: "absolute", left: 32, top: 224, width: 1376, height: 648 }}
      headerRight={
        <button type="button" className="hud-btn" onClick={() => void loadAll()}>
          <RefreshCw className="h-3 w-3" /> SYNC
        </button>
      }
    >
      {boardMode === "kanban" && (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4 h-full">
          {/* Column 1: QUEUED NOTES & TASKS */}
          <div className="flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-2.5">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--second)]">
              <span>QUEUED / TASKS</span>
              <span className="hud-chip muted">{openTasks.length}</span>
            </div>
            <div className="flex gap-1" data-interactive="true">
              <input
                type="text"
                value={newTaskDraft}
                onChange={(e) => setNewTaskDraft(e.target.value)}
                placeholder="Quick add task..."
                className="hud-input flex-1 py-1 text-xs"
              />
              <button
                type="button"
                className="hud-btn primary"
                onClick={async () => {
                  if (!newTaskDraft.trim()) return;
                  await api("/api/productivity/notes", {
                    method: "POST",
                    body: { kind: "task", content: newTaskDraft.trim() },
                  });
                  setNewTaskDraft("");
                  await loadAll();
                }}
              >
                <Plus className="h-3 w-3" />
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {openTasks.map((t) => (
                <div key={t.id} className="hud-kc space-y-1.5">
                  <div className="text-xs font-medium text-[var(--text)]">{t.content}</div>
                  <div className="flex items-center justify-between font-mono text-[9.5px] text-[var(--muted)]">
                    <span>{t.kind.toUpperCase()}</span>
                    <div className="flex gap-1">
                      <button
                        type="button"
                        className="hud-btn"
                        onClick={() =>
                          void api(`/api/productivity/notes/${t.id}`, { method: "POST" }).then(() =>
                            loadAll()
                          )
                        }
                      >
                        <CheckCircle2 className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        className="hud-btn danger"
                        onClick={() =>
                          void api(`/api/productivity/notes/${t.id}`, { method: "DELETE" }).then(() =>
                            loadAll()
                          )
                        }
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Column 2: ACTIVE ROUTINES */}
          <div className="flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-2.5">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--signal)]">
              <span>RUNNING / ROUTINES</span>
              <span className="hud-chip">{enabledWorkflows.length}</span>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {enabledWorkflows.map((w) => (
                <div key={w.id} className="hud-kc space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[10px] font-semibold text-[var(--signal-hi)]">
                      {w.trigger_type.toUpperCase()}
                    </span>
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() =>
                        void api(`/api/workflows/${encodeURIComponent(w.id)}`, {
                          method: "POST",
                          body: { action: "run" },
                        }).then(() => {
                          pushToast(`Ran ${w.name}`, "success");
                          void loadAll();
                        })
                      }
                    >
                      <Play className="h-2.5 w-2.5" /> RUN
                    </button>
                  </div>
                  <div className="text-xs font-medium text-[var(--text)]">{w.name}</div>
                  <div className="h-1 w-full bg-[var(--grid)]">
                    <div className="h-full w-2/3 bg-[var(--signal)] opacity-80" />
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Column 3: NEEDS REVIEW (APPROVALS) */}
          <div className="flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-2.5">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--warn)]">
              <span>NEEDS APPROVAL</span>
              <span className="hud-chip warn">{pendingConfirms.length}</span>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {pendingConfirms.length === 0 ? (
                <div className="py-6 text-center font-mono text-[10px] text-[var(--muted)]">
                  Zero blocked actions.
                </div>
              ) : (
                pendingConfirms.map((c) => (
                  <div key={c.request_id} className="hud-kc space-y-1.5" style={{ borderColor: "var(--warn)" }}>
                    <div className="font-mono text-[10px] font-semibold text-[var(--warn)]">
                      BLOCKED · {c.tool_name}
                    </div>
                    <div className="text-xs text-[var(--text)]">{c.summary}</div>
                    <button
                      type="button"
                      className="hud-btn warn w-full"
                      onClick={() => setActiveTab("approvals")}
                    >
                      REVIEW IN APPROVALS
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Column 4: DONE / EXECUTED AUDIT */}
          <div className="flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-2.5">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--second)]">
              <span>EXECUTED</span>
              <span className="hud-chip muted">{recentAudit.length}</span>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {recentAudit.slice(0, 10).map((r) => (
                <div key={r.id} className="hud-kc space-y-1">
                  <div className="flex justify-between font-mono text-[10px]">
                    <span className="text-[var(--signal-hi)]">{r.tool_name}</span>
                    <span className="text-[var(--muted)]">{r.duration_ms}ms</span>
                  </div>
                  <div className="truncate text-[11px] text-[var(--second)]">
                    {r.decision} · {r.outcome}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {boardMode === "tools" && <ToolsStudioView />}

      {boardMode === "workspace" && <WorkspaceView mobile={mobile} />}

      {boardMode === "extensions" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 text-xs">
          {/* Local Python Plugins + App Gallery */}
          <div className="space-y-3">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5">
              <span className="font-mono font-semibold text-[var(--signal)]">
                LOCAL PLUGINS ({plugins.length}) &amp; CONNECTORS ({gallery.length})
              </span>
              <button
                type="button"
                className="hud-btn"
                onClick={() =>
                  void api("/api/plugins/action", { method: "POST", body: { action: "reload" } }).then(
                    () => {
                      void refreshSnapshot();
                      void loadAll();
                    }
                  )
                }
              >
                <RefreshCw className="h-3 w-3" /> RELOAD ALL
              </button>
            </div>
            <div className="space-y-1.5">
              {plugins.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                >
                  <div>
                    <div className="font-semibold text-[var(--text)]">
                      {p.name} <span className="font-mono text-[10px] text-[var(--muted)]">v{p.version}</span>
                    </div>
                    <div className="text-[11px] text-[var(--muted)]">{p.description}</div>
                  </div>
                  <button
                    type="button"
                    className={`hud-btn ${p.enabled ? "danger" : "primary"}`}
                    onClick={() =>
                      void api("/api/plugins/action", {
                        method: "POST",
                        body: { plugin_id: p.id, action: p.enabled ? "disable" : "enable" },
                      }).then(() => {
                        void refreshSnapshot();
                        void loadAll();
                      })
                    }
                  >
                    {p.enabled ? "DISABLE" : "ENABLE"}
                  </button>
                </div>
              ))}
              {gallery.map((g) => {
                const isExpanded = expandedGalleryId === g.id;
                const fields = g.secret_fields ?? [];
                return (
                  <div
                    key={g.id}
                    className="space-y-2 border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <Globe className="h-3.5 w-3.5 shrink-0 text-[var(--second)]" />
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5 font-semibold text-[var(--text)]">
                            <span>{g.name}</span>
                            <span className={`hud-chip ${g.configured ? "" : "muted"}`}>
                              {g.configured ? "READY" : "NEEDS KEYS"}
                            </span>
                            {g.id === "google_workspace" && g.auth_status?.active_mode && (
                              <span className="font-mono text-[9.5px] text-[var(--second)]">
                                {g.auth_status.active_mode.toUpperCase()}
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-[var(--muted)]">{g.description}</div>
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {fields.length > 0 && (
                          <button
                            type="button"
                            className={`hud-btn ${isExpanded ? "primary" : ""}`}
                            onClick={() => setExpandedGalleryId(isExpanded ? null : g.id)}
                          >
                            <KeyRound className="h-3 w-3" /> KEYS
                          </button>
                        )}
                        {g.id === "google_workspace" && (
                          <button
                            type="button"
                            className="hud-btn"
                            onClick={() => setBoardMode("workspace")}
                          >
                            <Mail className="h-3 w-3" /> OPEN MAIL
                          </button>
                        )}
                        {g.kind === "mcp" && !g.enabled && (
                          <button
                            type="button"
                            className="hud-btn"
                            onClick={() =>
                              void api("/api/gallery/action", {
                                method: "POST",
                                body: { preset_id: g.id, action: "install_mcp" },
                              }).then(() => {
                                pushToast(`Installed MCP template ${g.name}`, "success");
                                void refreshSnapshot();
                                void loadAll();
                              })
                            }
                          >
                            INSTALL MCP
                          </button>
                        )}
                        <button
                          type="button"
                          className={`hud-btn ${g.enabled ? "danger" : "primary"}`}
                          onClick={() =>
                            void api("/api/gallery/action", {
                              method: "POST",
                              body: { preset_id: g.id, action: "toggle", enabled: !g.enabled },
                            }).then(() => {
                              void refreshSnapshot();
                              void loadAll();
                            })
                          }
                        >
                          {g.enabled ? "DISABLE" : "CONNECT"}
                        </button>
                      </div>
                    </div>

                    {isExpanded && fields.length > 0 && (
                      <div className="space-y-2 border-t border-[var(--line)] pt-2">
                        {fields.map((f) => {
                          const draftKey = `${g.id}:${f.key}`;
                          return (
                            <div key={f.key} className="flex flex-wrap items-center gap-1.5">
                              <span className="w-44 truncate font-mono text-[10px] text-[var(--second)]">
                                {f.label} {f.has_value ? "✓" : f.required ? "*" : ""}
                              </span>
                              <input
                                type={f.is_secret ? "password" : "text"}
                                value={secretDrafts[draftKey] ?? (!f.is_secret && f.value ? f.value : "")}
                                onChange={(e) =>
                                  setSecretDrafts((prev) => ({
                                    ...prev,
                                    [draftKey]: e.target.value,
                                  }))
                                }
                                placeholder={
                                  f.has_value
                                    ? "Saved in DPAPI vault (enter to replace)"
                                    : f.placeholder || f.key
                                }
                                className="hud-input flex-1 py-1 text-xs"
                              />
                            </div>
                          );
                        })}
                        <div className="flex flex-wrap justify-between gap-2">
                          <div className="flex gap-1.5">
                            {g.id === "google_workspace" && (
                              <>
                                <button
                                  type="button"
                                  className="hud-btn primary"
                                  onClick={async () => {
                                    await api("/api/gallery/action", {
                                      method: "POST",
                                      body: {
                                        preset_id: "google_workspace",
                                        action: "google_oauth",
                                        open_browser: true,
                                      },
                                    });
                                    pushToast("Google OAuth2 connected!", "success");
                                    void refreshSnapshot();
                                    void loadAll();
                                  }}
                                >
                                  OAUTH SIGN IN
                                </button>
                                <button
                                  type="button"
                                  className="hud-btn danger"
                                  onClick={async () => {
                                    await api("/api/gallery/action", {
                                      method: "POST",
                                      body: {
                                        preset_id: "google_workspace",
                                        action: "google_disconnect",
                                      },
                                    });
                                    pushToast("Google Workspace disconnected", "info");
                                    void refreshSnapshot();
                                    void loadAll();
                                  }}
                                >
                                  DISCONNECT
                                </button>
                              </>
                            )}
                          </div>
                          <button
                            type="button"
                            className="hud-btn primary"
                            onClick={async () => {
                              const payloadSecrets: Record<string, string> = {};
                              fields.forEach((f) => {
                                const val = (secretDrafts[`${g.id}:${f.key}`] ?? "").trim();
                                if (val) payloadSecrets[f.key] = val;
                              });
                              if (Object.keys(payloadSecrets).length === 0) {
                                pushToast("Enter at least one credential field.", "warning");
                                return;
                              }
                              await api("/api/gallery/action", {
                                method: "POST",
                                body: {
                                  preset_id: g.id,
                                  action: "secrets",
                                  values: payloadSecrets,
                                },
                              });
                              pushToast(`Saved ${g.name} credentials in DPAPI vault`, "success");
                              await refreshSnapshot();
                              await loadAll();
                            }}
                          >
                            SAVE IN VAULT
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* MCP Servers & Custom REST Connectors */}
          <div className="space-y-3">
            <div className="font-mono font-semibold text-[var(--signal)] border-b border-[var(--line)] pb-1.5">
              MCP SERVERS ({mcpServers.length}) &amp; REST HOOKS ({restList.length})
            </div>
            <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2.5 space-y-2">
              <div className="font-mono text-[10px] text-[var(--second)]">
                <Server className="mr-1 inline h-3 w-3" /> ADD MCP CONNECTOR
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                <input
                  type="text"
                  value={mcpId}
                  onChange={(e) => setMcpId(e.target.value)}
                  placeholder="server_id"
                  className="hud-input text-xs"
                />
                <select
                  value={mcpTransport}
                  onChange={(e) => setMcpTransport(e.target.value as "stdio" | "streamable_http")}
                  className="hud-input text-xs"
                >
                  <option value="stdio">STDIO</option>
                  <option value="streamable_http">STREAMABLE_HTTP</option>
                </select>
              </div>
              {mcpTransport === "stdio" ? (
                <div className="grid grid-cols-3 gap-1.5">
                  <input
                    type="text"
                    value={mcpCmd}
                    onChange={(e) => setMcpCmd(e.target.value)}
                    placeholder="uv"
                    className="hud-input text-xs"
                  />
                  <input
                    type="text"
                    value={mcpArgs}
                    onChange={(e) => setMcpArgs(e.target.value)}
                    placeholder="args..."
                    className="hud-input col-span-2 text-xs"
                  />
                </div>
              ) : (
                <input
                  type="text"
                  value={mcpUrl}
                  onChange={(e) => setMcpUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8080/mcp"
                  className="hud-input text-xs"
                />
              )}
              <button
                type="button"
                className="hud-btn primary"
                onClick={async () => {
                  await api("/api/mcp", {
                    method: "POST",
                    body:
                      mcpTransport === "stdio"
                        ? {
                            id: mcpId.trim(),
                            transport: "stdio",
                            command: mcpCmd.trim(),
                            args: mcpArgs.trim().split(/\s+/).filter(Boolean),
                          }
                        : { id: mcpId.trim(), transport: "streamable_http", url: mcpUrl.trim() },
                  });
                  await refreshSnapshot();
                  await loadAll();
                  pushToast(`Added MCP ${mcpId}`, "success");
                }}
              >
                <Plug className="h-3 w-3" /> SAVE MCP
              </button>
            </div>

            <div className="border border-[var(--line)] bg-[var(--bg-input)] p-2.5 space-y-2">
              <div className="font-mono text-[10px] text-[var(--second)]">
                <Webhook className="mr-1 inline h-3 w-3" /> ADD REST CONNECTOR
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                <input
                  type="text"
                  value={restId}
                  onChange={(e) => setRestId(e.target.value)}
                  placeholder="id"
                  className="hud-input text-xs"
                />
                <input
                  type="text"
                  value={restName}
                  onChange={(e) => setRestName(e.target.value)}
                  placeholder="Name"
                  className="hud-input text-xs"
                />
                <input
                  type="text"
                  value={restBaseUrl}
                  onChange={(e) => setRestBaseUrl(e.target.value)}
                  placeholder="https://api..."
                  className="hud-input text-xs"
                />
              </div>
              <button
                type="button"
                className="hud-btn primary"
                onClick={async () => {
                  await api("/api/rest-connectors", {
                    method: "POST",
                    body: {
                      id: restId.trim(),
                      name: restName.trim(),
                      base_url: restBaseUrl.trim(),
                      enabled: true,
                      actions: [{ name: "ping", method: "GET", path: "/health", description: "Health check" }],
                    },
                  });
                  await refreshSnapshot();
                  await loadAll();
                  pushToast(`Saved REST ${restName}`, "success");
                }}
              >
                SAVE REST SERVICE
              </button>
            </div>

            {mcpServers.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5"
              >
                <span className="font-mono text-[var(--text)]">
                  MCP: {s.id} ({s.tool_count} tools) · {s.status}
                </span>
                <button
                  type="button"
                  className="hud-btn danger"
                  onClick={() =>
                    void api(`/api/mcp/${encodeURIComponent(s.id)}`, { method: "DELETE" }).then(() =>
                      loadAll()
                    )
                  }
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            ))}
            {restList.map((r) => (
              <div
                key={r.id}
                className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5"
              >
                <span className="font-mono text-[var(--text)]">
                  REST: {r.name} ({r.tools.length} actions)
                </span>
                <button
                  type="button"
                  className="hud-btn danger"
                  onClick={() =>
                    void api(`/api/rest-connectors/${encodeURIComponent(r.id)}`, {
                      method: "DELETE",
                    }).then(() => loadAll())
                  }
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        {renderCommandBar}
        {renderMainBoard}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {renderCommandBar}
      {renderMainBoard}
    </div>
  );
};

function auditStatsDoneLabel(entries: AuditRow[]): string {
  return `${entries.length} RECENT`;
}
