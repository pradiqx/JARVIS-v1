import React, { useCallback, useEffect, useState } from "react";
import {
  FolderPlus,
  KeyRound,
  Plus,
  RefreshCw,
  Save,
  Search,
  Trash2,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import { MeterBar, StackedBarChart14d } from "../components/HudWidgets";

interface TelemetryViewProps {
  mobile?: boolean;
  section?: "activity" | "settings";
}

interface MemoryItem {
  id: number;
  kind: "profile" | "episode" | "turn";
  category: string;
  title: string;
  content: string;
}

interface RagDoc {
  id: number;
  filename: string;
  chunk_count: number;
  status: string;
}

interface VoicePresetRow {
  id: string;
  name?: string;
  lang: string;
  gender: string;
}

interface AudioDevRow {
  spec: string;
  index: number;
  name: string;
}

interface SettingsResponse {
  audio?: {
    input_device?: string | number | null;
    output_device?: string | number | null;
  };
  brain?: {
    voice_name?: string;
    language_mode?: string;
    enable_google_search?: boolean;
    persona_register?: string;
    gemini_safety_mode?: string;
  };
  offline?: {
    ollama_model?: string;
  };
}

const RELEVANT_ACTIVITY_EVENTS = new Set(["tool_res", "rag", "memory", "snapshot"]);

export const TelemetryView: React.FC<TelemetryViewProps> = ({ section = "activity" }) => {
  const {
    loaded,
    snapshot,
    telemetry,
    auditStats,
    refreshAuditStats,
    refreshSnapshot,
    setReducedMotion,
    setOnboardingOpen,
    pushToast,
    lastEventCounter,
    lastEventType,
  } = useJarvis();

  // Memory & RAG
  const [memItems, setMemItems] = useState<MemoryItem[]>([]);
  const [memQuery, setMemQuery] = useState("");
  const [factKey, setFactKey] = useState("");
  const [factVal, setFactVal] = useState("");
  const [ragDocs, setRagDocs] = useState<RagDoc[]>([]);
  const [ragFolder, setRagFolder] = useState("");

  // Logs & Env
  const [logs, setLogs] = useState<string[]>([]);
  const [envSummary, setEnvSummary] = useState("");

  // Settings (loaded from real API — zero fake defaults when !loaded)
  const [settingsLoaded, setSettingsLoaded] = useState(false);
  const [voices, setVoices] = useState<VoicePresetRow[]>([]);
  const [selectedVoice, setSelectedVoice] = useState("");
  const [languageMode, setLanguageMode] = useState("");
  const [inputs, setInputs] = useState<AudioDevRow[]>([]);
  const [outputs, setOutputs] = useState<AudioDevRow[]>([]);
  const [selectedIn, setSelectedIn] = useState("");
  const [selectedOut, setSelectedOut] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");
  const [googleSearch, setGoogleSearch] = useState(false);
  const [personaRegister, setPersonaRegister] = useState("");
  const [geminiSafetyMode, setGeminiSafetyMode] = useState("");
  const [saving, setSaving] = useState(false);

  const loadActivity = useCallback(async () => {
    try {
      const [mem, rag, lgs, diag] = await Promise.all([
        api<{ items: MemoryItem[] }>(
          `/api/memory${memQuery ? `?q=${encodeURIComponent(memQuery)}` : ""}`
        ),
        api<{ documents: RagDoc[] }>("/api/rag"),
        api<{ lines: string[] }>("/api/logs?limit=60"),
        api<{ python_version?: string; free_disk_gb?: number; ollama_model?: string }>(
          "/api/diagnostics/env"
        ),
      ]);
      setMemItems(mem.items ?? []);
      setRagDocs(rag.documents ?? []);
      setLogs(lgs.lines ?? []);
      const parts: string[] = [];
      if (diag.python_version) parts.push(`Python ${diag.python_version}`);
      if (typeof diag.free_disk_gb === "number") parts.push(`${diag.free_disk_gb} GB free`);
      if (diag.ollama_model) parts.push(diag.ollama_model);
      setEnvSummary(parts.join(" · "));
    } catch {
      /* ignore background load issue */
    }
  }, [memQuery]);

  const loadSettings = useCallback(async () => {
    try {
      const [cfg, vc, devs] = await Promise.all([
        api<SettingsResponse>("/api/settings"),
        api<{ voices: VoicePresetRow[] }>("/api/voices"),
        api<{ inputs: AudioDevRow[]; outputs: AudioDevRow[] }>("/api/audio/devices"),
      ]);
      setVoices(vc.voices ?? []);
      setInputs(devs.inputs ?? []);
      setOutputs(devs.outputs ?? []);
      setSelectedVoice(cfg.brain?.voice_name ?? "");
      setLanguageMode(cfg.brain?.language_mode ?? "");
      setGoogleSearch(Boolean(cfg.brain?.enable_google_search));
      setPersonaRegister(cfg.brain?.persona_register ?? "");
      setGeminiSafetyMode(cfg.brain?.gemini_safety_mode ?? "");
      setOllamaModel(cfg.offline?.ollama_model ?? "");
      setSelectedIn(cfg.audio?.input_device != null ? String(cfg.audio.input_device) : "");
      setSelectedOut(cfg.audio?.output_device != null ? String(cfg.audio.output_device) : "");
      setSettingsLoaded(true);
    } catch {
      /* keep unloaded state if fetch fails */
    }
  }, []);

  useEffect(() => {
    if (section === "activity") {
      void loadActivity();
      void refreshAuditStats();
    } else {
      void loadSettings();
    }
  }, [section, loadActivity, loadSettings, refreshAuditStats]);

  useEffect(() => {
    if (
      section === "activity" &&
      lastEventCounter > 0 &&
      RELEVANT_ACTIVITY_EVENTS.has(lastEventType)
    ) {
      void loadActivity();
      void refreshAuditStats();
    }
  }, [section, lastEventCounter, lastEventType, loadActivity, refreshAuditStats]);

  if (section === "settings") {
    if (!loaded || !settingsLoaded) {
      return (
        <section className="card p-6 text-xs text-[var(--muted)]">
          Loading settings...
        </section>
      );
    }

    const saveSettings = async () => {
      setSaving(true);
      try {
        await api("/api/settings", {
          method: "PATCH",
          body: {
            brain: {
              ...(selectedVoice ? { voice_name: selectedVoice } : {}),
              ...(languageMode ? { language_mode: languageMode } : {}),
              ...(personaRegister ? { persona_register: personaRegister } : {}),
              ...(geminiSafetyMode ? { gemini_safety_mode: geminiSafetyMode } : {}),
              enable_google_search: googleSearch,
            },
            offline: ollamaModel.trim() ? { ollama_model: ollamaModel.trim() } : {},
            save_defaults: true,
          },
        });
        await refreshSnapshot();
        pushToast("Settings saved.", "success");
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed saving settings", "error");
      } finally {
        setSaving(false);
      }
    };

    return (
      <section className="card max-w-3xl space-y-5 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-[var(--text)]">Settings</h2>
            <span className={`badge ${snapshot.has_gemini_api_key ? "ok" : "warn"}`}>
              {snapshot.has_gemini_api_key ? "API Key Set" : "API Key Missing"}
            </span>
          </div>
          <button
            type="button"
            className="btn hud-btn"
            onClick={() => setOnboardingOpen(true)}
          >
            <KeyRound className="h-3.5 w-3.5" />
            Setup Wizard
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 text-xs">
          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">
              Voice{voices.length > 0 ? ` (${voices.length})` : ""}
            </span>
            <select
              value={selectedVoice}
              onChange={(e) => setSelectedVoice(e.target.value)}
              className="input hud-input w-full"
            >
              {selectedVoice && !voices.some((v) => v.id === selectedVoice) && (
                <option value={selectedVoice}>{selectedVoice}</option>
              )}
              {voices.slice(0, 120).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name || v.id} ({v.lang})
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Language</span>
            <select
              value={languageMode}
              onChange={(e) => setLanguageMode(e.target.value)}
              className="input hud-input w-full"
            >
              <option value="adaptive">Adaptive</option>
              <option value="english">English</option>
              <option value="tamil">Tanglish</option>
            </select>
          </label>

          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Microphone</span>
            <select
              value={selectedIn}
              onChange={(e) => {
                const val = e.target.value;
                setSelectedIn(val);
                void api("/api/settings", {
                  method: "PATCH",
                  body: { audio: { input_device: val } },
                }).catch((err) =>
                  pushToast(err instanceof Error ? err.message : "Failed updating mic", "error")
                );
              }}
              className="input hud-input w-full"
            >
              <option value="">System Default</option>
              {inputs.map((d) => (
                <option key={d.index} value={d.spec}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Speaker</span>
            <select
              value={selectedOut}
              onChange={(e) => {
                const val = e.target.value;
                setSelectedOut(val);
                void api("/api/settings", {
                  method: "PATCH",
                  body: { audio: { output_device: val } },
                }).catch((err) =>
                  pushToast(err instanceof Error ? err.message : "Failed updating speaker", "error")
                );
              }}
              className="input hud-input w-full"
            >
              <option value="">System Default</option>
              {outputs.map((d) => (
                <option key={d.index} value={d.spec}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Ollama Model</span>
            <input
              type="text"
              value={ollamaModel}
              onChange={(e) => setOllamaModel(e.target.value)}
              className="input hud-input w-full"
            />
          </label>

          <label className="space-y-1">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Persona</span>
            <select
              value={personaRegister}
              onChange={(e) => setPersonaRegister(e.target.value)}
              className="input hud-input w-full"
            >
              <option value="direct">Direct</option>
              <option value="respectful_tanglish">Polite Tanglish</option>
              <option value="casual_buddy">Casual Buddy</option>
              <option value="formal_butler">Formal Butler</option>
            </select>
          </label>

          <label className="space-y-1 sm:col-span-2">
            <span className="block text-[11px] font-medium text-[var(--muted)]">Safety Filter</span>
            <select
              value={geminiSafetyMode}
              onChange={(e) => setGeminiSafetyMode(e.target.value)}
              className="input hud-input w-full sm:max-w-xs"
            >
              <option value="off">Off</option>
              <option value="relaxed">High Only</option>
              <option value="default">Default</option>
            </select>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[var(--line)] pt-4 text-xs">
          <div className="flex flex-wrap items-center gap-5">
            <label className="inline-flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={googleSearch}
                onChange={(e) => setGoogleSearch(e.target.checked)}
                className="accent-[var(--accent)]"
              />
              Google Search
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={snapshot.reduced_motion}
                onChange={(e) => void setReducedMotion(e.target.checked)}
                className="accent-[var(--accent)]"
              />
              Reduced Motion
            </label>
          </div>
          <button
            type="button"
            disabled={saving}
            className="btn btn-primary hud-btn primary"
            onClick={() => void saveSettings()}
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save"}
          </button>
        </div>
      </section>
    );
  }

  // Activity section
  const diskEntry = Object.entries(telemetry.disks ?? {})[0];
  const allowPct =
    auditStats.counts.total > 0
      ? Math.round((auditStats.counts.allowed / auditStats.counts.total) * 100)
      : null;

  const summaryItems: Array<{ label: string; value: string; accent?: boolean }> = [];
  if (snapshot.ttfa_ms >= 0) {
    summaryItems.push({ label: "Latency", value: `${snapshot.ttfa_ms} ms`, accent: true });
  }
  summaryItems.push({ label: "Actions", value: String(auditStats.counts.total) });
  if (allowPct !== null) {
    summaryItems.push({ label: "Allowed", value: `${allowPct}%` });
  }
  if (diskEntry) {
    summaryItems.push({ label: "Disk Free", value: `${diskEntry[1].free_gb.toFixed(1)} GB` });
  }
  if (telemetry.uptime && telemetry.uptime !== "--") {
    summaryItems.push({ label: "Uptime", value: telemetry.uptime });
  }

  const hasResources =
    telemetry.ram_total_gb > 0 || telemetry.cpu_percent > 0 || Boolean(diskEntry);

  return (
    <div className="space-y-4">
      {/* Real summary metrics */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {summaryItems.map((item) => (
          <div key={item.label} className="card p-3.5">
            <div className="text-[11px] font-medium text-[var(--muted)]">{item.label}</div>
            <div
              className={`tabular mt-1 font-mono text-2xl font-semibold ${
                item.accent ? "text-[var(--accent)]" : "text-[var(--text)]"
              }`}
            >
              {item.value}
            </div>
          </div>
        ))}
      </div>

      {/* 14-day chart (hidden when 0 actions) + Resources */}
      {(auditStats.counts.total > 0 || hasResources) && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {auditStats.counts.total > 0 && (
            <section className={`card space-y-3 p-4 ${hasResources ? "lg:col-span-8" : "lg:col-span-12"}`}>
              <h2 className="text-sm font-semibold text-[var(--text)]">Activity (14 days)</h2>
              <div className="h-64">
                <StackedBarChart14d days={auditStats.daily_14d} />
              </div>
            </section>
          )}

          {hasResources && (
            <section className={`card space-y-3 p-4 ${auditStats.counts.total > 0 ? "lg:col-span-4" : "lg:col-span-12"}`}>
              <h2 className="text-sm font-semibold text-[var(--text)]">Resources</h2>
              <div className="space-y-3 text-xs">
                <div>
                  <div className="mb-1 flex justify-between font-mono text-[11px]">
                    <span className="text-[var(--muted)]">CPU</span>
                    <span className="tabular text-[var(--text)]">{Math.round(telemetry.cpu_percent)}%</span>
                  </div>
                  <MeterBar value={telemetry.cpu_percent} />
                </div>
                {telemetry.ram_total_gb > 0 && (
                  <div>
                    <div className="mb-1 flex justify-between font-mono text-[11px]">
                      <span className="text-[var(--muted)]">Memory</span>
                      <span className="tabular text-[var(--text)]">{Math.round(telemetry.ram_percent)}%</span>
                    </div>
                    <MeterBar value={telemetry.ram_percent} />
                  </div>
                )}
                {diskEntry && (
                  <div>
                    <div className="mb-1 flex justify-between font-mono text-[11px]">
                      <span className="text-[var(--muted)]">Disk</span>
                      <span className="tabular text-[var(--text)]">
                        {Math.round(diskEntry[1].percent_used)}%
                      </span>
                    </div>
                    <MeterBar value={diskEntry[1].percent_used} />
                  </div>
                )}
              </div>
            </section>
          )}
        </div>
      )}

      {/* Memory & Knowledge */}
      <section className="card space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-[var(--text)]">Memory</h2>
          {ragDocs.length > 0 && (
            <span className="badge tabular">{ragDocs.length} indexed</span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 text-xs">
          <div className="space-y-2">
            <div className="flex gap-1.5">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted)]" />
                <input
                  type="text"
                  value={memQuery}
                  onChange={(e) => setMemQuery(e.target.value)}
                  placeholder="Search memory..."
                  className="input hud-input w-full pl-8"
                />
              </div>
              <button
                type="button"
                className="btn hud-btn"
                onClick={() =>
                  void api("/api/memory/action/consolidate", { method: "POST" }).then(() =>
                    loadActivity()
                  )
                }
              >
                Consolidate
              </button>
            </div>

            <div className="grid grid-cols-5 gap-1.5">
              <input
                type="text"
                value={factKey}
                onChange={(e) => setFactKey(e.target.value)}
                placeholder="Key"
                className="input hud-input col-span-2"
              />
              <input
                type="text"
                value={factVal}
                onChange={(e) => setFactVal(e.target.value)}
                placeholder="Value"
                className="input hud-input col-span-2"
              />
              <button
                type="button"
                className="btn btn-primary hud-btn primary"
                aria-label="Add fact"
                onClick={async () => {
                  if (!factKey.trim() || !factVal.trim()) return;
                  try {
                    await api("/api/memory/fact", {
                      method: "POST",
                      body: { key: factKey.trim(), value: factVal.trim() },
                    });
                    setFactKey("");
                    setFactVal("");
                    await loadActivity();
                  } catch (err) {
                    pushToast(err instanceof Error ? err.message : "Failed adding fact", "error");
                  }
                }}
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>

            {memItems.length > 0 && (
              <div className="max-h-52 space-y-1.5 overflow-y-auto pr-1">
                {memItems.slice(0, 20).map((m) => (
                  <div
                    key={`${m.kind}-${m.id}`}
                    className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5"
                  >
                    <span className="min-w-0 truncate text-[11px] text-[var(--text)]">
                      <span className="font-mono font-medium text-[var(--accent)]">{m.title}:</span>{" "}
                      {m.content}
                    </span>
                    <button
                      type="button"
                      className="btn btn-danger hud-btn danger"
                      aria-label={`Delete ${m.title}`}
                      onClick={() =>
                        void api(`/api/memory/${m.id}?kind=${encodeURIComponent(m.kind)}`, {
                          method: "DELETE",
                        }).then(() => loadActivity())
                      }
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-2">
            <div className="flex gap-1.5">
              <input
                type="text"
                value={ragFolder}
                onChange={(e) => setRagFolder(e.target.value)}
                placeholder="Folder path to index..."
                className="input hud-input flex-1"
              />
              <button
                type="button"
                className="btn btn-primary hud-btn primary"
                disabled={!ragFolder.trim()}
                onClick={async () => {
                  try {
                    await api("/api/rag/index", {
                      method: "POST",
                      body: { path: ragFolder.trim() },
                    });
                    setRagFolder("");
                    await Promise.all([refreshSnapshot(), loadActivity()]);
                    pushToast("Indexed folder.", "success");
                  } catch (err) {
                    pushToast(err instanceof Error ? err.message : "Index failed", "error");
                  }
                }}
              >
                <FolderPlus className="h-3.5 w-3.5" />
                Index
              </button>
            </div>

            {ragDocs.length > 0 && (
              <div className="max-h-52 space-y-1.5 overflow-y-auto pr-1">
                {ragDocs.map((doc) => (
                  <div
                    key={doc.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-[var(--line)] bg-[var(--bg-input)] px-3 py-1.5"
                  >
                    <div className="min-w-0 truncate">
                      <span className="font-mono text-[11px] text-[var(--text)]">
                        {doc.filename}
                      </span>
                      <span className="ml-2 font-mono text-[10px] text-[var(--muted)]">
                        {doc.chunk_count} chunks
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-danger hud-btn danger"
                      aria-label={`Remove ${doc.filename}`}
                      onClick={() =>
                        void api(`/api/rag/${doc.id}`, { method: "DELETE" })
                          .then(() => Promise.all([refreshSnapshot(), loadActivity()]))
                          .catch((err) =>
                            pushToast(err instanceof Error ? err.message : "Remove failed", "error")
                          )
                      }
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Top tools (hidden when empty) */}
      {auditStats.top_tools.length > 0 && (
        <section className="card space-y-3 p-4">
          <h2 className="text-sm font-semibold text-[var(--text)]">Top Tools</h2>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left font-mono text-[11px]">
              <thead className="border-b border-[var(--line)] text-[10px] text-[var(--muted)]">
                <tr>
                  <th className="py-1.5 pr-3">Tool</th>
                  <th className="py-1.5 pr-3">Tier</th>
                  <th className="py-1.5 pr-3">Runs</th>
                  <th className="py-1.5 pr-3">Avg ms</th>
                  <th className="py-1.5">Denied</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--line)]/60">
                {auditStats.top_tools.map((t) => (
                  <tr key={t.tool_name}>
                    <td className="py-1.5 pr-3 font-medium text-[var(--text)]">{t.tool_name}</td>
                    <td className="py-1.5 pr-3 text-[var(--muted)]">{t.risk_tier}</td>
                    <td className="tabular py-1.5 pr-3 text-[var(--text)]">{t.count}</td>
                    <td className="tabular py-1.5 pr-3 text-[var(--text)]">{t.avg_duration_ms}</td>
                    <td className="tabular py-1.5 text-[var(--alert)]">{t.denied_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Logs (hidden when empty) */}
      {logs.length > 0 && (
        <section className="card space-y-2 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-[var(--text)]">Logs</h2>
            <div className="flex items-center gap-2">
              {envSummary && (
                <span className="font-mono text-[11px] text-[var(--muted)]">{envSummary}</span>
              )}
              <button
                type="button"
                className="btn hud-btn"
                aria-label="Refresh logs"
                onClick={() => void loadActivity()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
          <pre className="max-h-56 overflow-y-auto rounded-lg border border-[var(--line)] bg-[var(--void)] p-3 font-mono text-[11px] text-[var(--text-secondary)]">
            {logs.slice(-45).join("\n")}
          </pre>
        </section>
      )}
    </div>
  );
};
