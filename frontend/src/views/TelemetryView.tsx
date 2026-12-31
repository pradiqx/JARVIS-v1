import React, { useCallback, useEffect, useState } from "react";
import { AudioLines, BookOpen, FolderPlus, KeyRound, Plus, RefreshCw, Save, Search, Terminal, Trash2 } from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import { HudPanel } from "../components/HudPanel";
import { MeterBar, StackedBarChart14d } from "../components/HudWidgets";

interface TelemetryViewProps {
  mobile?: boolean;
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
  lang: string;
  gender: string;
}

interface AudioDevRow {
  spec: string;
  index: number;
  name: string;
}

export const TelemetryView: React.FC<TelemetryViewProps> = ({ mobile = false }) => {
  const {
    snapshot,
    telemetry,
    auditStats,
    refreshAuditStats,
    refreshSnapshot,
    setReducedMotion,
    setOnboardingOpen,
    pushToast,
    lastEventCounter,
  } = useJarvis();

  const [rightTab, setRightTab] = useState<"memory_rag" | "limits">("memory_rag");
  const [bottomLeftTab, setBottomLeftTab] = useState<"tools" | "logs">("tools");

  // Memory & RAG
  const [memItems, setMemItems] = useState<MemoryItem[]>([]);
  const [memQuery, setMemQuery] = useState("");
  const [factKey, setFactKey] = useState("");
  const [factVal, setFactVal] = useState("");
  const [ragDocs, setRagDocs] = useState<RagDoc[]>([]);
  const [ragFolder, setRagFolder] = useState("docs");

  // Logs & Env
  const [logs, setLogs] = useState<string[]>([]);
  const [envSummary, setEnvSummary] = useState("");

  // Voices, Audio Devices & Defaults
  const [voices, setVoices] = useState<VoicePresetRow[]>([]);
  const [selectedVoice, setSelectedVoice] = useState(snapshot.voice_name);
  const [inputs, setInputs] = useState<AudioDevRow[]>([]);
  const [outputs, setOutputs] = useState<AudioDevRow[]>([]);
  const [selectedIn, setSelectedIn] = useState("");
  const [selectedOut, setSelectedOut] = useState("");
  const [ollamaModel, setOllamaModel] = useState(snapshot.ollama_model);
  const [googleSearch, setGoogleSearch] = useState(snapshot.enable_google_search);
  const [personaRegister, setPersonaRegister] = useState(snapshot.persona_register || "direct");
  const [geminiSafetyMode, setGeminiSafetyMode] = useState(snapshot.gemini_safety_mode || "off");

  const loadAll = useCallback(async () => {
    try {
      const [mem, rag, lgs, diag, vc, devs] = await Promise.all([
        api<{ items: MemoryItem[] }>(`/api/memory${memQuery ? `?q=${encodeURIComponent(memQuery)}` : ""}`),
        api<{ documents: RagDoc[] }>("/api/rag"),
        api<{ lines: string[] }>("/api/logs?limit=45"),
        api<{ python_version?: string; free_disk_gb?: number; ollama_model?: string }>("/api/diagnostics/env"),
        api<{ voices: VoicePresetRow[] }>("/api/voices"),
        api<{ inputs: AudioDevRow[]; outputs: AudioDevRow[] }>("/api/audio/devices"),
      ]);
      setMemItems(mem.items ?? []);
      setRagDocs(rag.documents ?? []);
      setLogs(lgs.lines ?? []);
      setEnvSummary(
        `Python ${diag.python_version ?? "?"} • ${diag.free_disk_gb ?? "?"}GB FREE • Ollama ${diag.ollama_model ?? "qwen2.5:3b"}`
      );
      setVoices(vc.voices ?? []);
      setInputs(devs.inputs ?? []);
      setOutputs(devs.outputs ?? []);
    } catch {
      /* ignore background settings load issue */
    }
  }, [memQuery]);

  useEffect(() => {
    void loadAll();
    void refreshAuditStats();
  }, [loadAll, refreshAuditStats, lastEventCounter]);

  const diskEntry = Object.entries(telemetry.disks ?? {})[0];
  const allowPct =
    auditStats.counts.total > 0
      ? Math.round((auditStats.counts.allowed / auditStats.counts.total) * 100)
      : 100;

  const renderKpiStrip = (
    <HudPanel
      title="TELEMETRY SUMMARY"
      chip="$0.00 LOCAL COMPUTE"
      style={mobile ? undefined : { position: "absolute", left: 32, top: 84, width: 1376, height: 136 }}
    >
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 font-mono">
        <div>
          <div className="text-[9.5px] text-[var(--muted)]">TTFA LATENCY</div>
          <div className="tabular text-[28px] font-medium leading-tight text-[var(--signal-hi)]">
            {snapshot.ttfa_ms >= 0 ? `${snapshot.ttfa_ms}ms` : "--"}
          </div>
          <div className="text-[10px] text-[var(--second)]">{snapshot.echo_guard_mode.toUpperCase()}</div>
        </div>
        <div>
          <div className="text-[9.5px] text-[var(--muted)]">AUDITED TOOLS (14D)</div>
          <div className="tabular text-[28px] font-medium leading-tight text-[var(--text)]">
            {auditStats.counts.total}
          </div>
          <div className="text-[10px] text-[var(--second)]">
            ALLOW {auditStats.counts.allowed} · DENY {auditStats.counts.denied}
          </div>
        </div>
        <div>
          <div className="text-[9.5px] text-[var(--muted)]">POLICY ALLOW RATE</div>
          <div className="tabular text-[28px] font-medium leading-tight text-[var(--signal)]">
            {allowPct}%
          </div>
          <div className="text-[10px] text-[var(--second)]">
            PRESET: {snapshot.safety_preset.toUpperCase()}
          </div>
        </div>
        <div>
          <div className="text-[9.5px] text-[var(--muted)]">HOST UPTIME &amp; DISK FREE</div>
          <div className="tabular text-[28px] font-medium leading-tight text-[var(--text)]">
            {diskEntry ? `${diskEntry[1].free_gb.toFixed(1)} GB` : "--"}
          </div>
          <div className="text-[10px] text-[var(--muted)]">UPTIME {telemetry.uptime}</div>
        </div>
      </div>
    </HudPanel>
  );

  const render14DayChart = (
    <HudPanel
      title="14-DAY ACTIVITY BY RISK TIER (SQLITE WAL)"
      chip="14D REAL DATA"
      style={mobile ? undefined : { position: "absolute", left: 32, top: 236, width: 900, height: 364 }}
    >
      <StackedBarChart14d days={auditStats.daily_14d} />
    </HudPanel>
  );

  const renderRightMid = (
    <HudPanel
      title={rightTab === "memory_rag" ? "MEMORY & LOCAL RAG" : "SYSTEM RESOURCE LIMITS"}
      chip={`${ragDocs.length} DOCS`}
      style={mobile ? undefined : { position: "absolute", left: 952, top: 236, width: 456, height: 364 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${rightTab === "memory_rag" ? "primary" : ""}`}
            onClick={() => setRightTab("memory_rag")}
          >
            <BookOpen className="h-3 w-3" /> MEMORY/RAG
          </button>
          <button
            type="button"
            className={`hud-btn ${rightTab === "limits" ? "primary" : ""}`}
            onClick={() => setRightTab("limits")}
          >
            LIMITS
          </button>
        </div>
      }
    >
      {rightTab === "memory_rag" ? (
        <div className="space-y-2.5 text-xs">
          <div className="flex gap-1.5" data-interactive="true">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2 top-2 h-3 w-3 text-[var(--muted)]" />
              <input
                type="text"
                value={memQuery}
                onChange={(e) => setMemQuery(e.target.value)}
                placeholder="Search profile facts / episodes..."
                className="hud-input pl-7 py-1 text-xs"
              />
            </div>
            <button
              type="button"
              className="hud-btn"
              onClick={() =>
                void api("/api/memory/action/consolidate", { method: "POST" }).then(() => loadAll())
              }
            >
              CONSOLIDATE
            </button>
          </div>

          <div className="grid grid-cols-5 gap-1" data-interactive="true">
            <input
              type="text"
              value={factKey}
              onChange={(e) => setFactKey(e.target.value)}
              placeholder="Fact key"
              className="hud-input col-span-2 py-1 text-xs"
            />
            <input
              type="text"
              value={factVal}
              onChange={(e) => setFactVal(e.target.value)}
              placeholder="Fact value"
              className="hud-input col-span-2 py-1 text-xs"
            />
            <button
              type="button"
              className="hud-btn primary"
              onClick={async () => {
                if (!factKey.trim() || !factVal.trim()) return;
                await api("/api/memory/fact", {
                  method: "POST",
                  body: { key: factKey.trim(), value: factVal.trim() },
                });
                setFactKey("");
                setFactVal("");
                await loadAll();
              }}
            >
              <Plus className="h-3 w-3" />
            </button>
          </div>

          <div className="flex gap-1.5" data-interactive="true">
            <input
              type="text"
              value={ragFolder}
              onChange={(e) => setRagFolder(e.target.value)}
              placeholder="Allowed folder (e.g. docs)"
              className="hud-input flex-1 py-1 text-xs"
            />
            <button
              type="button"
              className="hud-btn primary"
              onClick={async () => {
                await api("/api/rag/index", { method: "POST", body: { path: ragFolder.trim() } });
                await refreshSnapshot();
                await loadAll();
                pushToast(`Indexed ${ragFolder}`, "success");
              }}
            >
              <FolderPlus className="h-3 w-3" /> INDEX
            </button>
          </div>

          <div className="max-h-36 space-y-1 overflow-y-auto">
            {memItems.slice(0, 10).map((m) => (
              <div
                key={`${m.kind}-${m.id}`}
                className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-2 py-1"
              >
                <span className="truncate text-[11px] text-[var(--text)]">
                  <strong className="font-mono text-[var(--signal)]">{m.title}:</strong> {m.content}
                </span>
                <button
                  type="button"
                  className="hud-btn danger"
                  onClick={() =>
                    void api(`/api/memory/${m.id}?kind=${encodeURIComponent(m.kind)}`, {
                      method: "DELETE",
                    }).then(() => loadAll())
                  }
                >
                  <Trash2 className="h-2.5 w-2.5" />
                </button>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-3 text-xs">
          <div>
            <div className="mb-1 flex justify-between font-mono text-[10px]">
              <span>CPU USAGE</span>
              <span>{Math.round(telemetry.cpu_percent)}%</span>
            </div>
            <MeterBar value={telemetry.cpu_percent} segments={40} />
          </div>
          <div>
            <div className="mb-1 flex justify-between font-mono text-[10px]">
              <span>RAM UTILIZATION</span>
              <span>{Math.round(telemetry.ram_percent)}%</span>
            </div>
            <MeterBar value={telemetry.ram_percent} segments={40} />
          </div>
          <div>
            <div className="mb-1 flex justify-between font-mono text-[10px]">
              <span>DISK CAPACITY USED</span>
              <span>{diskEntry ? `${Math.round(diskEntry[1].percent_used)}%` : "--"}</span>
            </div>
            <MeterBar value={diskEntry ? diskEntry[1].percent_used : 0} segments={40} />
          </div>
        </div>
      )}
    </HudPanel>
  );

  const renderBottomLeft = (
    <HudPanel
      title={bottomLeftTab === "tools" ? "TOP EXECUTED TOOLS (14D)" : "SYSTEM HEALTH & LOGS"}
      chip={bottomLeftTab === "tools" ? `${auditStats.top_tools.length} TOOLS` : "LIVE TAIL"}
      style={mobile ? undefined : { position: "absolute", left: 32, top: 616, width: 900, height: 256 }}
      headerRight={
        <div className="flex gap-1" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${bottomLeftTab === "tools" ? "primary" : ""}`}
            onClick={() => setBottomLeftTab("tools")}
          >
            TOOL METRICS
          </button>
          <button
            type="button"
            className={`hud-btn ${bottomLeftTab === "logs" ? "primary" : ""}`}
            onClick={() => setBottomLeftTab("logs")}
          >
            <Terminal className="h-3 w-3" /> HEALTH &amp; LOGS
          </button>
        </div>
      }
    >
      {bottomLeftTab === "tools" ? (
        <table className="w-full border-collapse text-left font-mono text-[11px]">
          <thead className="border-b border-[var(--line)] text-[9.5px] uppercase text-[var(--muted)]">
            <tr>
              <th className="py-1">TOOL NAME</th>
              <th className="py-1">TIER</th>
              <th className="py-1">RUNS</th>
              <th className="py-1">AVG MS</th>
              <th className="py-1">DENIED</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--line)]/50">
            {auditStats.top_tools.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-6 text-center text-[var(--muted)]">
                  No tool executions recorded yet.
                </td>
              </tr>
            ) : (
              auditStats.top_tools.map((t) => (
                <tr key={t.tool_name}>
                  <td className="py-1 font-semibold text-[var(--signal-hi)]">{t.tool_name}</td>
                  <td className="py-1 uppercase text-[var(--second)]">{t.risk_tier}</td>
                  <td className="tabular py-1 text-[var(--text)]">{t.count}</td>
                  <td className="tabular py-1 text-[var(--text)]">{t.avg_duration_ms}</td>
                  <td className="tabular py-1 text-[var(--alert)]">{t.denied_count}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      ) : (
        <div className="space-y-2">
          <div className="flex items-center justify-between font-mono text-[10px] text-[var(--signal)]">
            <span>{envSummary}</span>
            <button type="button" className="hud-btn" onClick={() => void loadAll()}>
              <RefreshCw className="h-2.5 w-2.5" />
            </button>
          </div>
          <pre className="max-h-32 overflow-y-auto border border-[var(--line)] bg-[var(--void)] p-2 font-mono text-[10px] text-[var(--text)]">
            {logs.slice(-30).join("\n") || "Log tail clear."}
          </pre>
        </div>
      )}
    </HudPanel>
  );

  const renderSettingsPanel = (
    <HudPanel
      title="VOICE, KEYS & AUDIO CONFIG"
      chip={snapshot.has_gemini_api_key ? "KEY SET" : "KEY MISSING"}
      chipTone={snapshot.has_gemini_api_key ? "signal" : "warn"}
      style={mobile ? undefined : { position: "absolute", left: 952, top: 616, width: 456, height: 256 }}
      headerRight={
        <button
          type="button"
          className="hud-btn"
          data-interactive="true"
          onClick={() => setOnboardingOpen(true)}
        >
          <KeyRound className="h-3 w-3" /> VAULT WIZARD
        </button>
      }
    >
      <div className="space-y-2 text-xs">
        <div className="grid grid-cols-2 gap-1.5">
          <div>
            <div className="mb-0.5 font-mono text-[9.5px] text-[var(--muted)]">
              <AudioLines className="mr-1 inline h-3 w-3" /> VOICE ({voices.length})
            </div>
            <select
              value={selectedVoice}
              onChange={(e) => setSelectedVoice(e.target.value)}
              className="hud-input py-1 text-xs"
            >
              {voices.slice(0, 80).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.id} ({v.lang})
                </option>
              ))}
            </select>
          </div>

          <div>
            <div className="mb-0.5 font-mono text-[9.5px] text-[var(--muted)]">OLLAMA MODEL</div>
            <input
              type="text"
              value={ollamaModel}
              onChange={(e) => setOllamaModel(e.target.value)}
              className="hud-input py-1 text-xs"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <select
            value={selectedIn}
            onChange={(e) => {
              setSelectedIn(e.target.value);
              void api("/api/settings", {
                method: "PATCH",
                body: { audio: { input_device: e.target.value } },
              });
            }}
            className="hud-input py-1 text-xs"
          >
            <option value="">Mic: Default</option>
            {inputs.map((d) => (
              <option key={d.index} value={d.spec}>
                {d.name}
              </option>
            ))}
          </select>

          <select
            value={selectedOut}
            onChange={(e) => {
              setSelectedOut(e.target.value);
              void api("/api/settings", {
                method: "PATCH",
                body: { audio: { output_device: e.target.value } },
              });
            }}
            className="hud-input py-1 text-xs"
          >
            <option value="">Speaker: Default</option>
            {outputs.map((d) => (
              <option key={d.index} value={d.spec}>
                {d.name}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <select
            value={personaRegister}
            onChange={(e) => setPersonaRegister(e.target.value)}
            className="hud-input py-1 text-xs"
            aria-label="Persona Register"
          >
            <option value="direct">Persona: Direct</option>
            <option value="respectful_tanglish">Persona: Polite Tanglish</option>
            <option value="casual_buddy">Persona: Casual Buddy</option>
            <option value="formal_butler">Persona: Formal Butler</option>
          </select>

          <select
            value={geminiSafetyMode}
            onChange={(e) => setGeminiSafetyMode(e.target.value)}
            className="hud-input py-1 text-xs"
            aria-label="Gemini Safety Mode"
          >
            <option value="off">Filter: Off (Relaxed)</option>
            <option value="relaxed">Filter: High Only</option>
            <option value="default">Filter: Default</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <label className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[var(--second)]">
            <input
              type="checkbox"
              checked={snapshot.reduced_motion}
              onChange={(e) => void setReducedMotion(e.target.checked)}
            />
            REDUCED MOTION
          </label>
          <label className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[var(--second)]">
            <input
              type="checkbox"
              checked={googleSearch}
              onChange={(e) => setGoogleSearch(e.target.checked)}
            />
            GOOGLE SEARCH
          </label>
          <button
            type="button"
            className="hud-btn primary"
            onClick={async () => {
              await api("/api/settings", {
                method: "PATCH",
                body: {
                  brain: {
                    voice_name: selectedVoice,
                    enable_google_search: googleSearch,
                    persona_register: personaRegister,
                    gemini_safety_mode: geminiSafetyMode,
                  },
                  offline: { ollama_model: ollamaModel },
                  save_defaults: true,
                },
              });
              await refreshSnapshot();
              pushToast("Saved voice & model defaults.", "success");
            }}
          >
            <Save className="h-3 w-3" /> SAVE DEFAULTS
          </button>
        </div>
      </div>
    </HudPanel>
  );

  if (mobile) {
    return (
      <div className="space-y-3">
        {renderKpiStrip}
        {render14DayChart}
        {renderRightMid}
        {renderBottomLeft}
        {renderSettingsPanel}
      </div>
    );
  }

  return (
    <div className="relative h-full w-full">
      {renderKpiStrip}
      {render14DayChart}
      {renderRightMid}
      {renderBottomLeft}
      {renderSettingsPanel}
    </div>
  );
};
