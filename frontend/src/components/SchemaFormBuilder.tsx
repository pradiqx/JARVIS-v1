import React, { useEffect, useState } from "react";
import { Code2, Plus, X } from "lucide-react";

interface SchemaProperty {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  minimum?: number;
  maximum?: number;
  items?: { type?: string };
}

interface SchemaFormBuilderProps {
  schema: {
    properties?: Record<string, Record<string, unknown>>;
    required?: string[];
  };
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  disabled?: boolean;
}

function isLongStringField(name: string, prop: SchemaProperty): boolean {
  const lower = name.toLowerCase();
  const desc = (prop.description ?? "").toLowerCase();
  return (
    lower.includes("content") ||
    lower.includes("body") ||
    lower.includes("prompt") ||
    lower.includes("text") ||
    lower.includes("script") ||
    lower.includes("command") ||
    desc.includes("multiline")
  );
}

export const SchemaFormBuilder: React.FC<SchemaFormBuilderProps> = ({
  schema,
  value,
  onChange,
  disabled = false,
}) => {
  const [showRaw, setShowRaw] = useState(false);
  const [rawDraft, setRawDraft] = useState("");
  const [rawError, setRawError] = useState("");
  const [arrayDrafts, setArrayDrafts] = useState<Record<string, string>>({});

  const properties = (schema?.properties ?? {}) as Record<string, SchemaProperty>;
  const required = new Set(schema?.required ?? []);
  const entries = Object.entries(properties);

  useEffect(() => {
    setRawDraft(JSON.stringify(value, null, 2));
    setRawError("");
  }, [value]);

  const setField = (key: string, nextVal: unknown) => {
    const next = { ...value };
    if (nextVal === undefined || nextVal === "") {
      delete next[key];
    } else {
      next[key] = nextVal;
    }
    onChange(next);
  };

  if (entries.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-input)] px-4 py-4 text-xs text-[var(--text-secondary)]">
        This tool takes no parameters. Click <strong>Execute Tool</strong> to run it directly.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="space-y-3">
        {entries.map(([key, prop]) => {
          const isReq = required.has(key);
          const propType = prop.type ?? (Array.isArray(prop.enum) ? "string" : "string");
          const currentVal = value[key];
          const label = prop.title || key.replace(/_/g, " ");

          if (Array.isArray(prop.enum) && prop.enum.length > 0) {
            return (
              <div key={key} className="space-y-1">
                <label className="flex items-center justify-between text-xs font-medium text-[var(--text-primary)]">
                  <span>
                    {label}
                    {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                  </span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">enum</span>
                </label>
                <select
                  disabled={disabled}
                  value={currentVal === undefined ? "" : String(currentVal)}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v && !isReq) {
                      setField(key, undefined);
                    } else {
                      setField(key, v);
                    }
                  }}
                  className="studio-input w-full"
                >
                  {!isReq && <option value="">(default / unset)</option>}
                  {prop.enum.map((opt) => (
                    <option key={String(opt)} value={String(opt)}>
                      {String(opt)}
                    </option>
                  ))}
                </select>
                {prop.description && (
                  <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
                )}
              </div>
            );
          }

          if (propType === "boolean") {
            const checked = Boolean(currentVal ?? prop.default ?? false);
            return (
              <div
                key={key}
                className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] px-3 py-2.5"
              >
                <div>
                  <div className="text-xs font-medium text-[var(--text-primary)]">
                    {label}
                    {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                  </div>
                  {prop.description && (
                    <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
                  )}
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={checked}
                  disabled={disabled}
                  onClick={() => setField(key, !checked)}
                  className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
                    checked
                      ? "border-[var(--accent)] bg-[var(--accent)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-card)]"
                  }`}
                >
                  <span
                    className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                      checked ? "translate-x-5" : "translate-x-1"
                    }`}
                  />
                </button>
              </div>
            );
          }

          if (propType === "integer" || propType === "number") {
            const hasRange =
              typeof prop.minimum === "number" && typeof prop.maximum === "number";
            const numericVal =
              typeof currentVal === "number"
                ? currentVal
                : typeof prop.default === "number"
                ? prop.default
                : "";
            return (
              <div key={key} className="space-y-1">
                <label className="flex items-center justify-between text-xs font-medium text-[var(--text-primary)]">
                  <span>
                    {label}
                    {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                  </span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">
                    {propType}
                  </span>
                </label>
                <div className="flex items-center gap-3">
                  {hasRange && (
                    <input
                      type="range"
                      disabled={disabled}
                      min={prop.minimum}
                      max={prop.maximum}
                      step={propType === "integer" ? 1 : 0.1}
                      value={typeof numericVal === "number" ? numericVal : prop.minimum}
                      onChange={(e) =>
                        setField(
                          key,
                          propType === "integer"
                            ? parseInt(e.target.value, 10)
                            : parseFloat(e.target.value)
                        )
                      }
                      className="flex-1 accent-[var(--accent)]"
                    />
                  )}
                  <input
                    type="number"
                    disabled={disabled}
                    step={propType === "integer" ? 1 : "any"}
                    value={numericVal}
                    placeholder={
                      prop.default !== undefined && prop.default !== null
                        ? String(prop.default)
                        : ""
                    }
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw === "") {
                        setField(key, undefined);
                      } else {
                        const parsed =
                          propType === "integer" ? parseInt(raw, 10) : parseFloat(raw);
                        if (!Number.isNaN(parsed)) setField(key, parsed);
                      }
                    }}
                    className={`studio-input tabular font-mono ${hasRange ? "w-24" : "w-full"}`}
                  />
                </div>
                {prop.description && (
                  <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
                )}
              </div>
            );
          }

          if (propType === "array") {
            const itemsList = Array.isArray(currentVal) ? currentVal.map(String) : [];
            const draft = arrayDrafts[key] ?? "";
            const addTag = () => {
              const trimmed = draft.trim();
              if (!trimmed) return;
              setField(key, [...itemsList, trimmed]);
              setArrayDrafts((prev) => ({ ...prev, [key]: "" }));
            };
            return (
              <div key={key} className="space-y-1.5">
                <label className="flex items-center justify-between text-xs font-medium text-[var(--text-primary)]">
                  <span>
                    {label}
                    {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                  </span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">list</span>
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {itemsList.map((item, idx) => (
                    <span
                      key={`${key}-${idx}`}
                      className="inline-flex items-center gap-1 rounded-full border border-[var(--border-accent)] bg-[var(--accent-glow)] px-2.5 py-0.5 text-xs text-[var(--text-primary)]"
                    >
                      <span>{item}</span>
                      <button
                        type="button"
                        disabled={disabled}
                        onClick={() =>
                          setField(
                            key,
                            itemsList.filter((_, i) => i !== idx)
                          )
                        }
                        aria-label={`Remove ${item}`}
                        className="text-[var(--text-secondary)] hover:text-[var(--danger)]"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex gap-2">
                  <input
                    type="text"
                    disabled={disabled}
                    value={draft}
                    onChange={(e) =>
                      setArrayDrafts((prev) => ({ ...prev, [key]: e.target.value }))
                    }
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addTag();
                      }
                    }}
                    placeholder={`Add ${label} item...`}
                    className="studio-input flex-1"
                  />
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={addTag}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1.5 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-accent)]"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add
                  </button>
                </div>
                {prop.description && (
                  <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
                )}
              </div>
            );
          }

          if (propType === "object") {
            const objText =
              typeof currentVal === "object" && currentVal !== null
                ? JSON.stringify(currentVal, null, 2)
                : "";
            return (
              <div key={key} className="space-y-1">
                <label className="flex items-center justify-between text-xs font-medium text-[var(--text-primary)]">
                  <span>
                    {label}
                    {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                  </span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">object</span>
                </label>
                <textarea
                  rows={3}
                  disabled={disabled}
                  defaultValue={objText}
                  onBlur={(e) => {
                    const txt = e.target.value.trim();
                    if (!txt) {
                      setField(key, undefined);
                      return;
                    }
                    try {
                      setField(key, JSON.parse(txt));
                    } catch {
                      /* wait until valid JSON */
                    }
                  }}
                  placeholder='{"key": "value"}'
                  className="studio-input w-full font-mono text-xs"
                />
                {prop.description && (
                  <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
                )}
              </div>
            );
          }

          const strVal = currentVal === undefined ? "" : String(currentVal);
          const multiline = isLongStringField(key, prop);

          return (
            <div key={key} className="space-y-1">
              <label className="flex items-center justify-between text-xs font-medium text-[var(--text-primary)]">
                <span>
                  {label}
                  {isReq && <span className="ml-1 text-[var(--danger)]">*</span>}
                </span>
                <span className="font-mono text-[10px] text-[var(--text-muted)]">string</span>
              </label>
              {multiline ? (
                <textarea
                  rows={3}
                  disabled={disabled}
                  value={strVal}
                  onChange={(e) => setField(key, e.target.value)}
                  placeholder={
                    prop.default !== undefined && prop.default !== null
                      ? String(prop.default)
                      : prop.description
                  }
                  className="studio-input w-full resize-y"
                />
              ) : (
                <input
                  type="text"
                  disabled={disabled}
                  value={strVal}
                  onChange={(e) => setField(key, e.target.value)}
                  placeholder={
                    prop.default !== undefined && prop.default !== null
                      ? String(prop.default)
                      : prop.description
                  }
                  className="studio-input w-full"
                />
              )}
              {prop.description && (
                <p className="text-[11px] text-[var(--text-muted)]">{prop.description}</p>
              )}
            </div>
          );
        })}
      </div>

      <div className="pt-1">
        <button
          type="button"
          onClick={() => setShowRaw((p) => !p)}
          className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--accent)]"
        >
          <Code2 className="h-3.5 w-3.5" />
          {showRaw ? "Hide Raw JSON Payload" : "Inspect / Edit Raw JSON Payload"}
        </button>
        {showRaw && (
          <div className="mt-2 space-y-1.5">
            <textarea
              rows={4}
              value={rawDraft}
              onChange={(e) => {
                setRawDraft(e.target.value);
                try {
                  const parsed = JSON.parse(e.target.value);
                  if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
                    onChange(parsed as Record<string, unknown>);
                    setRawError("");
                  }
                } catch (err) {
                  setRawError(err instanceof Error ? err.message : "Invalid JSON");
                }
              }}
              className="studio-input w-full font-mono text-xs"
            />
            {rawError && <p className="text-[11px] text-[var(--danger)]">{rawError}</p>}
          </div>
        )}
      </div>
    </div>
  );
};
