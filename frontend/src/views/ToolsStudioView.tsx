import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Play, RefreshCw, Search, Shield, Wrench } from "lucide-react";
import { api } from "../api";
import { SchemaFormBuilder } from "../components/SchemaFormBuilder";
import { useJarvis } from "../store";
import type { ToolCatalogEntry } from "../types";

export const ToolsStudioView: React.FC = () => {
  const { pushToast } = useJarvis();
  const [tools, setTools] = useState<ToolCatalogEntry[]>([]);
  const [query, setQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("all");
  const [selectedName, setSelectedName] = useState("");
  const [argsState, setArgsState] = useState<Record<string, unknown>>({});
  const [executing, setExecuting] = useState(false);
  const [result, setResult] = useState<unknown>(null);
  const [errorMsg, setErrorMsg] = useState("");

  const loadTools = useCallback(async () => {
    try {
      const data = await api<{ tools: ToolCatalogEntry[] }>("/api/tools");
      const list = data.tools ?? [];
      setTools(list);
      if (list.length > 0 && !selectedName) {
        setSelectedName(list[0].name);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load tool catalog", "error");
    }
  }, [pushToast, selectedName]);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  useEffect(() => {
    const onSelectEvent = (ev: Event) => {
      const custom = ev as CustomEvent<string>;
      if (custom.detail) {
        setSelectedName(custom.detail);
        setArgsState({});
        setResult(null);
        setErrorMsg("");
      }
    };
    window.addEventListener("jarvis:select-tool", onSelectEvent);
    return () => window.removeEventListener("jarvis:select-tool", onSelectEvent);
  }, []);

  const categories = useMemo(() => {
    const cats = Array.from(new Set(tools.map((t) => t.category))).sort();
    return ["all", ...cats];
  }, [tools]);

  const filteredTools = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tools.filter((t) => {
      if (selectedCategory !== "all" && t.category !== selectedCategory) return false;
      if (!q) return true;
      return (
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.category.toLowerCase().includes(q)
      );
    });
  }, [tools, query, selectedCategory]);

  const activeTool = useMemo(
    () => tools.find((t) => t.name === selectedName) ?? filteredTools[0],
    [tools, filteredTools, selectedName]
  );

  const selectTool = (name: string) => {
    setSelectedName(name);
    setArgsState({});
    setResult(null);
    setErrorMsg("");
  };

  const runTool = async () => {
    if (!activeTool || executing) return;
    setExecuting(true);
    setErrorMsg("");
    try {
      const out = await api("/api/tools/execute", {
        method: "POST",
        body: { tool_name: activeTool.name, args: argsState },
      });
      setResult(out);
      pushToast(`Executed ${activeTool.name}`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Tool execution failed";
      setErrorMsg(msg);
      pushToast(msg, "error");
    } finally {
      setExecuting(false);
    }
  };

  const tierStyle = (tier: string) => {
    if (tier === "restricted") return "bg-red-500/15 text-[var(--danger)] border-red-500/35";
    if (tier === "confirm") return "bg-amber-500/15 text-[var(--warn)] border-amber-500/35";
    if (tier === "disabled") return "bg-slate-500/15 text-[var(--text-muted)] border-slate-500/35";
    return "bg-emerald-500/15 text-[var(--ok)] border-emerald-500/35";
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Catalog Sidebar */}
      <section className="studio-card flex flex-col space-y-2.5 p-3 lg:col-span-5">
        <div className="flex items-center justify-between">
          <h2 className="inline-flex items-center gap-2 font-mono text-xs font-semibold uppercase tracking-wider text-[var(--text)]">
            <Wrench className="h-3.5 w-3.5 text-[var(--signal)]" />
            Tools Catalog ({filteredTools.length})
          </h2>
          <button
            type="button"
            onClick={() => void loadTools()}
            className="hud-btn"
          >
            <RefreshCw className="h-3 w-3" /> REFRESH
          </button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted)]" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search 51+ tools (Built-in, Plugin, MCP, REST)..."
            className="hud-input w-full pl-8"
          />
        </div>

        <div className="flex flex-wrap gap-1">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setSelectedCategory(cat)}
              className={`hud-btn ${selectedCategory === cat ? "primary" : ""}`}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="max-h-[410px] space-y-1.5 overflow-y-auto pr-1">
          {filteredTools.map((t) => {
            const active = activeTool?.name === t.name;
            return (
              <button
                key={t.name}
                type="button"
                onClick={() => selectTool(t.name)}
                className={`w-full border p-2.5 text-left transition-colors ${
                  active
                    ? "border-[var(--signal)] bg-[var(--accent-glow)]"
                    : "border-[var(--line)] bg-[var(--bg-input)] hover:border-[var(--signal-dim)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-mono text-xs font-semibold text-[var(--text)]">
                    {t.name}
                  </span>
                  <span
                    className={`hud-chip shrink-0 ${
                      t.effective_tier === "restricted"
                        ? "alert"
                        : t.effective_tier === "confirm"
                        ? "warn"
                        : ""
                    }`}
                  >
                    {t.effective_tier}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-[11px] text-[var(--second)]">
                  {t.description}
                </p>
              </button>
            );
          })}
        </div>
      </section>

      {/* Right Interactive Schema Form Runner */}
      <section className="studio-card space-y-3 p-4 lg:col-span-7">
        {activeTool ? (
          <>
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--line)] pb-2.5">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-mono text-sm font-bold text-[var(--signal-hi)]">
                    {activeTool.name}
                  </h3>
                  <span className={`hud-chip ${tierStyle(activeTool.effective_tier) ? "" : ""}`}>
                    TIER: {activeTool.effective_tier}
                  </span>
                </div>
                <p className="mt-1 text-xs text-[var(--second)]">
                  {activeTool.description}
                </p>
              </div>
              <span className="hud-chip muted inline-flex items-center gap-1">
                <Shield className="h-3 w-3 text-[var(--signal)]" /> {activeTool.category}
              </span>
            </div>

            <SchemaFormBuilder
              schema={activeTool.schema}
              value={argsState}
              onChange={setArgsState}
              disabled={executing}
            />

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <span className="font-mono text-[10px] text-[var(--muted)]">
                Executes via ToolExecutor + SecurityPolicyEngine + ConfirmationBroker.
              </span>
              <button
                type="button"
                disabled={executing || activeTool.effective_tier === "disabled"}
                onClick={() => void runTool()}
                className="hud-btn big primary"
              >
                <Play className="h-3.5 w-3.5" />
                {executing ? "EXECUTING..." : "EXECUTE TOOL"}
              </button>
            </div>

            {(result !== null || errorMsg) && (
              <div className="space-y-1.5 border-t border-[var(--line)] pt-2.5">
                <div className="font-mono text-[10px] font-semibold uppercase text-[var(--second)]">
                  Execution Output
                </div>
                {errorMsg ? (
                  <pre className="overflow-x-auto border border-[var(--alert)] bg-red-500/10 p-2.5 font-mono text-xs text-[var(--alert)]">
                    {errorMsg}
                  </pre>
                ) : (
                  <pre className="max-h-56 overflow-auto border border-[var(--line)] bg-[var(--bg-input)] p-2.5 font-mono text-xs text-[var(--text)]">
                    {typeof result === "string" ? result : JSON.stringify(result, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </>
        ) : (
          <div className="py-12 text-center font-mono text-xs text-[var(--muted)]">
            Select a tool from the catalog to configure and run it.
          </div>
        )}
      </section>
    </div>
  );
};
