import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Play, RefreshCw, Search, Wrench } from "lucide-react";
import { api } from "../api";
import { SchemaFormBuilder } from "../components/SchemaFormBuilder";
import { useJarvis } from "../store";
import type { ToolCatalogEntry } from "../types";

function tierBadgeClass(tier: string): string {
  if (tier === "restricted") return "badge alert";
  if (tier === "confirm") return "badge warn";
  if (tier === "disabled") return "badge muted";
  return "badge ok";
}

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
      pushToast(err instanceof Error ? err.message : "Failed to load tools", "error");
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

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Catalog */}
      <section className="card flex flex-col gap-3 p-4 lg:col-span-5">
        <div className="flex items-center justify-between gap-2">
          <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-[var(--text)]">
            <Wrench className="h-4 w-4 text-[var(--muted)]" />
            Tools <span className="font-mono text-xs tabular text-[var(--muted)]">({filteredTools.length})</span>
          </h2>
          <button type="button" onClick={() => void loadTools()} className="btn">
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--muted)]" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search tools..."
            className="input w-full pl-9"
          />
        </div>

        <div className="flex flex-wrap gap-1.5">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setSelectedCategory(cat)}
              className={selectedCategory === cat ? "btn btn-primary" : "btn"}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="max-h-[480px] space-y-1.5 overflow-y-auto pr-1">
          {filteredTools.map((t) => {
            const active = activeTool?.name === t.name;
            return (
              <button
                key={t.name}
                type="button"
                onClick={() => selectTool(t.name)}
                className={`w-full rounded-[var(--radius-sm,8px)] border p-3 text-left transition-colors ${
                  active
                    ? "border-[var(--accent-border)] bg-[var(--accent-soft)]"
                    : "border-[var(--border)] bg-[var(--bg-input)] hover:bg-[var(--bg-card-hover)]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-mono text-xs font-semibold text-[var(--text)]">
                    {t.name}
                  </span>
                  <span className={`${tierBadgeClass(t.effective_tier)} shrink-0`}>
                    {t.effective_tier}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-[var(--muted)]">
                  {t.description}
                </p>
              </button>
            );
          })}
        </div>
      </section>

      {/* Runner */}
      <section className="card flex flex-col gap-4 p-4 sm:p-5 lg:col-span-7">
        {activeTool ? (
          <>
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] pb-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-mono text-sm font-semibold text-[var(--text)]">
                    {activeTool.name}
                  </h3>
                  <span className={tierBadgeClass(activeTool.effective_tier)}>
                    {activeTool.effective_tier}
                  </span>
                </div>
                <p className="mt-1 text-xs text-[var(--text-secondary)]">
                  {activeTool.description}
                </p>
              </div>
              <span className="badge muted shrink-0">
                {activeTool.category}
              </span>
            </div>

            <SchemaFormBuilder
              schema={activeTool.schema}
              value={argsState}
              onChange={setArgsState}
              disabled={executing}
            />

            <div className="flex items-center justify-end pt-1">
              <button
                type="button"
                disabled={executing || activeTool.effective_tier === "disabled"}
                onClick={() => void runTool()}
                className="btn btn-primary"
              >
                <Play className="h-3.5 w-3.5" />
                {executing ? "Running..." : "Run"}
              </button>
            </div>

            {(result !== null || errorMsg) && (
              <div className="space-y-2 border-t border-[var(--border)] pt-3">
                <div className="text-xs font-medium text-[var(--text-secondary)]">Output</div>
                {errorMsg ? (
                  <pre
                    className="overflow-x-auto rounded-[var(--radius-sm,8px)] border p-3 font-mono text-xs text-[var(--alert)]"
                    style={{
                      borderColor: "rgba(255, 90, 79, 0.4)",
                      backgroundColor: "rgba(255, 90, 79, 0.1)",
                    }}
                  >
                    {errorMsg}
                  </pre>
                ) : (
                  <pre className="max-h-64 overflow-auto rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-input)] p-3 font-mono text-xs text-[var(--text)]">
                    {typeof result === "string" ? result : JSON.stringify(result, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </>
        ) : (
          <div className="flex min-h-[240px] items-center justify-center text-sm text-[var(--muted)]">
            Select a tool.
          </div>
        )}
      </section>
    </div>
  );
};
