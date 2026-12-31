import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Info,
  Layers,
  Maximize2,
  Minus,
  Pin,
  RotateCcw,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { useJarvis } from "../store";
import type {
  ActivitySectionId,
  CommandSectionId,
  GuiActionCommand,
  GuiSwarmTask,
  GuiWidget,
  GuiWidgetTone,
  WorkspaceTabId,
} from "../types";

const PROTECTED_ID_FRAGMENTS = [
  "confirm-approve",
  "confirm-deny",
  "confirm_approve",
  "confirm_deny",
  "confirmation-modal",
  "approval-approve",
  "approval-deny",
  "protected",
];

const VALID_TABS = new Set<WorkspaceTabId>(["home", "command", "systems", "activity"]);
const VALID_CMD_SECTIONS = new Set<CommandSectionId>(["chat", "workspace", "tools"]);
const VALID_ACT_SECTIONS = new Set<ActivitySectionId>([
  "approvals",
  "schedules",
  "activity",
  "settings",
]);

function isProtectedId(rawId: string | null | undefined): boolean {
  if (!rawId) return false;
  const lower = rawId.toLowerCase();
  return PROTECTED_ID_FRAGMENTS.some((frag) => lower.includes(frag));
}

function isProtectedElement(el: Element | null, targetIdHint?: string): boolean {
  if (isProtectedId(targetIdHint)) return true;
  if (!el) return false;
  let cur: Element | null = el;
  while (cur) {
    if (cur.getAttribute("data-jarvis-protected") === "true") return true;
    const jid = cur.getAttribute("data-jarvis-id");
    if (isProtectedId(jid) || isProtectedId(cur.id)) return true;
    cur = cur.parentElement;
  }
  return false;
}

function isPasswordField(el: Element): boolean {
  if (el instanceof HTMLInputElement) {
    const t = el.type.toLowerCase();
    if (t === "password") return true;
    const ac = (el.autocomplete || "").toLowerCase();
    if (ac === "current-password" || ac === "new-password") return true;
  }
  return false;
}

function isElementVisible(el: Element): boolean {
  if (!(el instanceof HTMLElement || el instanceof SVGElement)) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
    return false;
  }
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
}

function escapeAttrValue(val: string): string {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(val);
  }
  return val.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

function resolveTargetElement(rawTarget: string): HTMLElement | null {
  const target = rawTarget.trim();
  if (!target) return null;

  const byDataId = Array.from(
    document.querySelectorAll<HTMLElement>(`[data-jarvis-id="${escapeAttrValue(target)}"]`)
  );
  if (byDataId.length > 0) {
    return byDataId.find(isElementVisible) ?? byDataId[0];
  }

  const byId = document.getElementById(target);
  if (byId) return byId;

  try {
    const bySelector = Array.from(document.querySelectorAll<HTMLElement>(target));
    if (bySelector.length > 0) {
      return bySelector.find(isElementVisible) ?? bySelector[0];
    }
  } catch {
    /* ignore invalid CSS selectors */
  }
  return null;
}

function setNativeValue(
  el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement,
  value: string
): void {
  const proto =
    el instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : el instanceof HTMLSelectElement
      ? HTMLSelectElement.prototype
      : HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
  if (descriptor?.set) {
    descriptor.set.call(el, value);
  } else {
    el.value = value;
  }
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

function clamp(n: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, n));
}

function clampWidgetRect(
  x: number,
  y: number,
  w: number,
  h: number,
  minimized: boolean,
  vw: number,
  vh: number
): { x: number; y: number; w: number; h: number } {
  const maxW = Math.max(220, vw - 16);
  const clampedW = clamp(Math.round(w), 200, maxW);
  const maxH = Math.max(120, vh - 80);
  const clampedH = clamp(Math.round(h), 96, maxH);
  const effectiveH = minimized ? 40 : clampedH;
  const clampedX = clamp(Math.round(x), 8, Math.max(8, vw - clampedW - 8));
  const clampedY = clamp(Math.round(y), 64, Math.max(64, vh - effectiveH - 8));
  return { x: clampedX, y: clampedY, w: clampedW, h: clampedH };
}

function toneColor(tone: GuiWidgetTone): string {
  switch (tone) {
    case "active":
      return "var(--accent-hi)";
    case "warning":
      return "var(--warn)";
    case "error":
      return "var(--alert)";
    case "ok":
      return "var(--ok)";
    default:
      return "var(--muted)";
  }
}

function renderSafeMarkdownLines(rawText: string): React.ReactNode {
  const lines = rawText.split(/\r?\n/);
  return (
    <div className="space-y-1.5 text-xs leading-relaxed text-[var(--text)]">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <div key={idx} className="h-1.5" />;
        }
        if (trimmed.startsWith("### ")) {
          return (
            <div key={idx} className="pt-1 text-xs font-semibold text-[var(--text)]">
              {trimmed.slice(4)}
            </div>
          );
        }
        if (trimmed.startsWith("## ")) {
          return (
            <div key={idx} className="pt-1 text-[13px] font-semibold text-[var(--text)]">
              {trimmed.slice(3)}
            </div>
          );
        }
        if (trimmed.startsWith("# ")) {
          return (
            <div key={idx} className="pt-0.5 text-sm font-semibold text-[var(--accent-hi)]">
              {trimmed.slice(2)}
            </div>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" />
              <span className="min-w-0 break-words">{trimmed.slice(2)}</span>
            </div>
          );
        }
        const numbered = /^(\d+)\.\s+(.*)$/.exec(trimmed);
        if (numbered) {
          return (
            <div key={idx} className="flex items-start gap-1.5 pl-1">
              <span className="shrink-0 font-mono text-[11px] text-[var(--muted)] tabular">
                {numbered[1]}.
              </span>
              <span className="min-w-0 break-words">{numbered[2]}</span>
            </div>
          );
        }
        return (
          <p key={idx} className="m-0 break-words text-[var(--text-secondary)]">
            {line}
          </p>
        );
      })}
    </div>
  );
}

const WidgetContent: React.FC<{ widget: GuiWidget }> = ({ widget }) => {
  const data = widget.data ?? {};

  switch (widget.widget_type) {
    case "note": {
      const text = String(data.text ?? data.body ?? data.content ?? "");
      return (
        <p className="m-0 whitespace-pre-wrap break-words text-xs leading-relaxed text-[var(--text-secondary)]">
          {text || "—"}
        </p>
      );
    }
    case "kpi": {
      const value = data.value ?? "—";
      const unit = data.unit ? String(data.unit) : "";
      const label = data.label ? String(data.label) : "";
      const delta = data.delta ? String(data.delta) : "";
      const subtitle = data.subtitle ? String(data.subtitle) : "";
      return (
        <div className="flex h-full flex-col justify-center gap-1">
          {label && (
            <div className="text-[11px] font-medium uppercase tracking-wider text-[var(--muted)]">
              {label}
            </div>
          )}
          <div className="flex items-baseline gap-1.5">
            <span
              className="tabular font-mono text-2xl font-semibold tracking-tight"
              style={{ color: widget.tone === "neutral" ? "var(--text)" : toneColor(widget.tone) }}
            >
              {String(value)}
            </span>
            {unit && <span className="text-xs text-[var(--muted)]">{unit}</span>}
          </div>
          {(delta || subtitle) && (
            <div className="text-[11px] text-[var(--text-secondary)]">
              {delta && <span className="mr-2 font-mono">{delta}</span>}
              {subtitle}
            </div>
          )}
        </div>
      );
    }
    case "list": {
      const items = Array.isArray(data.items) ? data.items : [];
      if (items.length === 0) {
        return <div className="text-xs text-[var(--muted)]">No items</div>;
      }
      return (
        <ul className="m-0 list-none space-y-1.5 p-0 text-xs">
          {items.map((item, idx) => {
            if (item && typeof item === "object") {
              const rec = item as Record<string, unknown>;
              const label = String(rec.label ?? rec.title ?? rec.text ?? rec.name ?? "");
              const val = rec.value !== undefined ? String(rec.value) : "";
              return (
                <li
                  key={idx}
                  className="flex items-center justify-between gap-2 rounded-[6px] border border-[var(--border)] bg-[var(--input-bg)] px-2.5 py-1.5"
                >
                  <span className="min-w-0 break-words text-[var(--text)]">{label}</span>
                  {val && (
                    <span className="shrink-0 font-mono text-[11px] text-[var(--muted)] tabular">
                      {val}
                    </span>
                  )}
                </li>
              );
            }
            return (
              <li
                key={idx}
                className="flex items-start gap-2 rounded-[6px] border border-[var(--border)] bg-[var(--input-bg)] px-2.5 py-1.5 text-[var(--text-secondary)]"
              >
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" />
                <span className="min-w-0 break-words">{String(item)}</span>
              </li>
            );
          })}
        </ul>
      );
    }
    case "table": {
      const rawCols = Array.isArray(data.columns)
        ? data.columns
        : Array.isArray(data.headers)
        ? data.headers
        : [];
      const cols = rawCols.map((c) => String(c));
      const rows = Array.isArray(data.rows) ? data.rows : [];
      if (rows.length === 0) {
        return <div className="text-xs text-[var(--muted)]">No rows</div>;
      }
      const derivedCols =
        cols.length > 0
          ? cols
          : rows[0] && typeof rows[0] === "object" && !Array.isArray(rows[0])
          ? Object.keys(rows[0] as Record<string, unknown>)
          : [];
      return (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-[11.5px]">
            {derivedCols.length > 0 && (
              <thead>
                <tr className="border-b border-[var(--border)] text-[var(--muted)]">
                  {derivedCols.map((col, i) => (
                    <th key={i} className="whitespace-nowrap px-2 py-1 font-medium">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
            )}
            <tbody>
              {rows.map((row, rIdx) => {
                const cells = Array.isArray(row)
                  ? row
                  : row && typeof row === "object"
                  ? derivedCols.map((c) => (row as Record<string, unknown>)[c])
                  : [row];
                return (
                  <tr
                    key={rIdx}
                    className="border-b border-[var(--border)]/60 last:border-b-0"
                  >
                    {cells.map((cell, cIdx) => (
                      <td
                        key={cIdx}
                        className="px-2 py-1.5 align-top break-words text-[var(--text-secondary)]"
                      >
                        {cell === null || cell === undefined ? "—" : String(cell)}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      );
    }
    case "progress": {
      const pct = clamp(Number(data.percent ?? data.value ?? 0) || 0, 0, 100);
      const label = String(data.label ?? data.text ?? "");
      const detail = data.detail ? String(data.detail) : "";
      const fillClass =
        widget.tone === "error"
          ? "alert"
          : widget.tone === "warning"
          ? "warn"
          : "";
      return (
        <div className="flex h-full flex-col justify-center gap-2">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="truncate text-[var(--text)]">{label || "Progress"}</span>
            <span className="tabular font-mono text-[11px] text-[var(--text-secondary)]">
              {Math.round(pct)}%
            </span>
          </div>
          <div className="meter">
            <div
              className={`meter-fill ${fillClass}`}
              style={{
                width: `${pct}%`,
                backgroundColor: widget.tone === "ok" ? "var(--ok)" : undefined,
              }}
            />
          </div>
          {detail && <div className="text-[11px] text-[var(--muted)]">{detail}</div>}
        </div>
      );
    }
    case "alert": {
      const message = String(data.message ?? data.text ?? data.body ?? "");
      const detail = data.detail ? String(data.detail) : "";
      const Icon =
        widget.tone === "ok"
          ? CheckCircle2
          : widget.tone === "error" || widget.tone === "warning"
          ? AlertTriangle
          : Info;
      return (
        <div className="flex items-start gap-2.5 text-xs">
          <Icon
            className="mt-0.5 h-4 w-4 shrink-0"
            style={{ color: toneColor(widget.tone) }}
          />
          <div className="min-w-0 space-y-1">
            <div className="break-words font-medium text-[var(--text)]">{message || "Alert"}</div>
            {detail && (
              <div className="break-words text-[11px] text-[var(--text-secondary)]">
                {detail}
              </div>
            )}
          </div>
        </div>
      );
    }
    case "markdown": {
      const md = String(data.markdown ?? data.text ?? data.body ?? data.content ?? "");
      return md ? (
        renderSafeMarkdownLines(md)
      ) : (
        <div className="text-xs text-[var(--muted)]">—</div>
      );
    }
    default:
      return (
        <pre className="m-0 whitespace-pre-wrap break-words font-mono text-[11px] text-[var(--text-secondary)]">
          {JSON.stringify(data, null, 2)}
        </pre>
      );
  }
};

interface DragState {
  widgetId: string;
  mode: "move" | "resize";
  startX: number;
  startY: number;
  origX: number;
  origY: number;
  origW: number;
  origH: number;
  curX: number;
  curY: number;
  curW: number;
  curH: number;
}

const FloatingWidgetCard: React.FC<{
  widget: GuiWidget;
  viewport: { w: number; h: number };
  onAction: (action: string, payload?: Record<string, unknown>) => Promise<Record<string, unknown>>;
}> = ({ widget, viewport, onAction }) => {
  const [drag, setDrag] = useState<DragState | null>(null);
  const dragRef = useRef<DragState | null>(null);

  const clamped = useMemo(() => {
    const rawX = drag ? drag.curX : widget.x;
    const rawY = drag ? drag.curY : widget.y;
    const rawW = drag ? drag.curW : widget.w;
    const rawH = drag ? drag.curH : widget.h;
    return clampWidgetRect(rawX, rawY, rawW, rawH, widget.minimized, viewport.w, viewport.h);
  }, [drag, widget.x, widget.y, widget.w, widget.h, widget.minimized, viewport.w, viewport.h]);

  const startDrag = (e: React.PointerEvent, mode: "move" | "resize") => {
    if ((e.target as HTMLElement).closest("button")) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    const next: DragState = {
      widgetId: widget.id,
      mode,
      startX: e.clientX,
      startY: e.clientY,
      origX: clamped.x,
      origY: clamped.y,
      origW: clamped.w,
      origH: clamped.h,
      curX: clamped.x,
      curY: clamped.y,
      curW: clamped.w,
      curH: clamped.h,
    };
    dragRef.current = next;
    setDrag(next);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const cur = dragRef.current;
    if (!cur) return;
    const dx = e.clientX - cur.startX;
    const dy = e.clientY - cur.startY;
    const next: DragState =
      cur.mode === "move"
        ? { ...cur, curX: cur.origX + dx, curY: cur.origY + dy }
        : { ...cur, curW: cur.origW + dx, curH: cur.origH + dy };
    dragRef.current = next;
    setDrag(next);
  };

  const endDrag = (e: React.PointerEvent) => {
    const cur = dragRef.current;
    if (!cur) return;
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    const finalRect = clampWidgetRect(
      cur.curX,
      cur.curY,
      cur.curW,
      cur.curH,
      widget.minimized,
      viewport.w,
      viewport.h
    );
    dragRef.current = null;
    setDrag(null);
    if (cur.mode === "move") {
      if (finalRect.x !== cur.origX || finalRect.y !== cur.origY) {
        void onAction("widget_move", { widget_id: widget.id, x: finalRect.x, y: finalRect.y });
      }
    } else if (finalRect.w !== cur.origW || finalRect.h !== cur.origH) {
      void onAction("widget_resize", { widget_id: widget.id, w: finalRect.w, h: finalRect.h });
    }
  };

  const toneClass = `tone-${widget.tone || "neutral"}`;

  return (
    <div
      data-jarvis-id={`widget-${widget.id}`}
      data-jarvis-label={widget.title}
      className={`gui-widget ${toneClass} ${widget.minimized ? "is-minimized" : ""}`}
      style={{
        left: clamped.x,
        top: clamped.y,
        width: clamped.w,
        height: widget.minimized ? undefined : clamped.h,
      }}
    >
      <div
        className="gui-widget-header"
        onPointerDown={(e) => startDrag(e, "move")}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
      >
        <div className="flex min-w-0 items-center gap-2">
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: toneColor(widget.tone) }}
          />
          {widget.pinned && <Pin className="h-3 w-3 shrink-0 text-[var(--accent-hi)]" />}
          <span className="truncate text-xs font-semibold text-[var(--text)]">
            {widget.title}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            title={widget.minimized ? "Expand widget" : "Minimize widget"}
            aria-label={widget.minimized ? "Expand widget" : "Minimize widget"}
            onClick={() =>
              void onAction("widget_minimize", {
                widget_id: widget.id,
                minimized: !widget.minimized,
              })
            }
            className="rounded p-0.5 text-[var(--muted)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)]"
          >
            {widget.minimized ? (
              <Maximize2 className="h-3 w-3" />
            ) : (
              <Minus className="h-3 w-3" />
            )}
          </button>
          <button
            type="button"
            title="Close widget"
            aria-label="Close widget"
            onClick={() => void onAction("widget_close", { widget_id: widget.id })}
            className="rounded p-0.5 text-[var(--muted)] hover:bg-[var(--surface-hover)] hover:text-[var(--alert)]"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      </div>

      {!widget.minimized && (
        <>
          <div className="gui-widget-body">
            <WidgetContent widget={widget} />
          </div>
          <div
            className="gui-widget-resize"
            aria-hidden="true"
            onPointerDown={(e) => startDrag(e, "resize")}
            onPointerMove={onPointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
          />
        </>
      )}
    </div>
  );
};

function swarmStatusBadge(status: GuiSwarmTask["status"]): string {
  switch (status) {
    case "running":
      return "badge";
    case "queued":
      return "badge muted";
    case "completed":
      return "badge ok";
    case "failed":
      return "badge error";
    case "cancelled":
      return "badge warn";
    default:
      return "badge muted";
  }
}

export const GuiAutonomousLayer: React.FC = () => {
  const {
    activeTab,
    setActiveTab,
    commandSection,
    setCommandSection,
    activitySection,
    setActivitySection,
    commandPaletteOpen,
    setCommandPaletteOpen,
    onboardingOpen,
    setOnboardingOpen,
    snapshot,
    wsStatus,
    pushToast,
    guiState,
    guiAction,
    sendWsJson,
    registerGuiCommandHandler,
    swarmDockOpen,
    setSwarmDockOpen,
    guiCursor,
    setGuiCursor,
    setTheme,
    setHudSfxEnabled,
    triggerRollCall,
  } = useJarvis();

  const [viewport, setViewport] = useState(() => ({
    w: typeof window !== "undefined" ? window.innerWidth : 1280,
    h: typeof window !== "undefined" ? window.innerHeight : 800,
  }));
  const [scrollTick, setScrollTick] = useState(0);

  const stateRef = useRef({
    activeTab,
    commandSection,
    activitySection,
    commandPaletteOpen,
    onboardingOpen,
    guiState,
    snapshot,
  });
  stateRef.current = {
    activeTab,
    commandSection,
    activitySection,
    commandPaletteOpen,
    onboardingOpen,
    guiState,
    snapshot,
  };

  const sendWsJsonRef = useRef(sendWsJson);
  sendWsJsonRef.current = sendWsJson;

  const settersRef = useRef({
    setActiveTab,
    setCommandSection,
    setActivitySection,
    setCommandPaletteOpen,
    setOnboardingOpen,
    setSwarmDockOpen,
    setGuiCursor,
    pushToast,
    setTheme,
    setHudSfxEnabled,
    triggerRollCall,
  });
  settersRef.current = {
    setActiveTab,
    setCommandSection,
    setActivitySection,
    setCommandPaletteOpen,
    setOnboardingOpen,
    setSwarmDockOpen,
    setGuiCursor,
    pushToast,
    setTheme,
    setHudSfxEnabled,
    triggerRollCall,
  };

  // Track viewport size for widget clamping & cursor clamping
  useEffect(() => {
    const onResize = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Debounced scroll listener to feed live state reporter
  useEffect(() => {
    let timer: number | undefined;
    const onScroll = () => {
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(() => setScrollTick((t) => t + 1), 220);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  const collectClientState = useCallback(() => {
    const cur = stateRef.current;
    const elements: Array<{
      id: string;
      label: string;
      role: string;
      tag: string;
      value?: string | boolean;
      disabled?: boolean;
      protected: boolean;
    }> = [];
    const seen = new Set<string>();
    const nodes = document.querySelectorAll<HTMLElement>("[data-jarvis-id]");
    for (const el of nodes) {
      if (elements.length >= 160) break;
      const id = el.getAttribute("data-jarvis-id")?.trim();
      if (!id || seen.has(id)) continue;
      if (!isElementVisible(el)) continue;
      seen.add(id);

      const label = (
        el.getAttribute("data-jarvis-label") ||
        el.getAttribute("aria-label") ||
        (el.tagName !== "INPUT" && el.tagName !== "TEXTAREA" && el.tagName !== "SELECT"
          ? el.textContent?.trim().slice(0, 60)
          : "") ||
        id
      )
        .replace(/\s+/g, " ")
        .trim();

      const role =
        el.getAttribute("role") ||
        (el.tagName === "BUTTON"
          ? "button"
          : el.tagName === "A"
          ? "link"
          : el.tagName === "INPUT"
          ? (el as HTMLInputElement).type || "textbox"
          : el.tagName === "SELECT"
          ? "combobox"
          : el.tagName === "TEXTAREA"
          ? "textbox"
          : "region");

      const entry: (typeof elements)[number] = {
        id,
        label,
        role,
        tag: el.tagName.toLowerCase(),
        protected: isProtectedElement(el, id),
      };

      if (
        el instanceof HTMLButtonElement ||
        el instanceof HTMLInputElement ||
        el instanceof HTMLTextAreaElement ||
        el instanceof HTMLSelectElement
      ) {
        if (el.disabled) entry.disabled = true;
      }

      if (el instanceof HTMLInputElement) {
        if (el.type.toLowerCase() === "checkbox" || el.type.toLowerCase() === "radio") {
          entry.value = el.checked;
        } else if (!isPasswordField(el)) {
          entry.value = el.value.slice(0, 200);
        }
      } else if (el instanceof HTMLTextAreaElement) {
        entry.value = el.value.slice(0, 200);
      } else if (el instanceof HTMLSelectElement) {
        entry.value = el.value.slice(0, 200);
      }

      elements.push(entry);
    }

    return {
      active_tab: cur.activeTab,
      command_section: cur.commandSection,
      activity_section: cur.activitySection,
      command_palette_open: cur.commandPaletteOpen,
      onboarding_open: cur.onboardingOpen,
      scroll_y: Math.round(window.scrollY || 0),
      viewport: { width: window.innerWidth, height: window.innerHeight },
      visible_elements: elements,
      updated_at: new Date().toISOString(),
    };
  }, []);

  const pushClientStateNow = useCallback(() => {
    const payload = collectClientState();
    sendWsJsonRef.current({ type: "gui_client_state", payload });
    return payload;
  }, [collectClientState]);

  // Debounced live state push (~350 ms) whenever view/nav/modal/scroll/ws changes
  useEffect(() => {
    if (wsStatus !== "live") return;
    const timer = window.setTimeout(() => {
      pushClientStateNow();
    }, 350);
    return () => window.clearTimeout(timer);
  }, [
    wsStatus,
    activeTab,
    commandSection,
    activitySection,
    commandPaletteOpen,
    onboardingOpen,
    scrollTick,
    guiState.paused,
    guiState.layout,
    pushClientStateNow,
  ]);

  // Auto-expire cursor highlight
  useEffect(() => {
    if (!guiCursor) return;
    const delay = Math.max(80, guiCursor.expiresAt - Date.now());
    const timer = window.setTimeout(() => {
      setGuiCursor(null);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [guiCursor, setGuiCursor]);

  // Auto-open Swarm dock when new queued/running tasks appear
  const activeSwarmCount = useMemo(
    () => guiState.swarm_tasks.filter((t) => t.status === "queued" || t.status === "running").length,
    [guiState.swarm_tasks]
  );
  const prevActiveSwarmRef = useRef(0);
  useEffect(() => {
    // Auto-open Swarm dock on desktop only so mobile never covers the Arc Reactor.
    if (activeSwarmCount > prevActiveSwarmRef.current && window.innerWidth >= 1024) {
      setSwarmDockOpen(true);
    }
    prevActiveSwarmRef.current = activeSwarmCount;
  }, [activeSwarmCount, setSwarmDockOpen]);

  // Register safe command executor
  useEffect(() => {
    const showCursorOn = (
      el: Element,
      actionLabel: string,
      labelOverride?: string,
      durationMs = 1200
    ) => {
      const rect = el.getBoundingClientRect();
      const label =
        labelOverride ||
        el.getAttribute("data-jarvis-label") ||
        el.getAttribute("data-jarvis-id") ||
        actionLabel;
      settersRef.current.setGuiCursor({
        x: rect.left,
        y: rect.top,
        width: rect.width,
        height: rect.height,
        label,
        action: actionLabel,
        expiresAt: Date.now() + clamp(durationMs, 300, 10000),
      });
    };

    const ack = (cmdId: string, ok: boolean, detail: string, data?: Record<string, unknown>) => {
      if (!cmdId) return;
      sendWsJsonRef.current({
        type: "gui_ack",
        payload: data ? { cmd_id: cmdId, ok, detail, data } : { cmd_id: cmdId, ok, detail },
      });
    };

    const handler = (cmd: GuiActionCommand) => {
      const cmdId = cmd.cmd_id;
      const action = String(cmd.action || "").trim().toLowerCase();
      const args = cmd.args ?? {};
      const cur = stateRef.current;
      const reduced = Boolean(cur.snapshot.reduced_motion);

      if (action === "inspect_refresh") {
        const fresh = pushClientStateNow();
        ack(cmdId, true, "Refreshed live GUI state.", fresh);
        return;
      }

      if (cur.guiState.paused) {
        ack(cmdId, false, "GUI autonomous control is paused by user.");
        return;
      }

      const rawTarget = String(
        args.target ?? args.target_id ?? args.element_id ?? args.selector ?? args.id ?? ""
      ).trim();

      if (action === "roll_call") {
        settersRef.current.triggerRollCall();
        ack(cmdId, true, "Triggered Arc Reactor roll call.");
        return;
      }

      if (action === "set_palette") {
        const pal = String(args.palette ?? args.theme ?? "").trim().toLowerCase();
        if (pal === "ember" || pal === "cyan" || pal === "blue" || pal === "ice") {
          void settersRef.current.setTheme(pal);
          ack(cmdId, true, `Switched palette to ${pal}.`);
        } else {
          ack(cmdId, false, `Invalid palette: ${pal}`);
        }
        return;
      }

      if (action === "set_sfx") {
        const flag = Boolean(args.enabled);
        void settersRef.current.setHudSfxEnabled(flag);
        ack(cmdId, true, `HUD SFX ${flag ? "enabled" : "muted"}.`);
        return;
      }

      if (action === "navigate") {
        const tabRaw = String(args.tab ?? args.active_tab ?? "").trim().toLowerCase();
        const sectionRaw = String(
          args.section ?? args.command_section ?? args.activity_section ?? args.sub_tab ?? ""
        )
          .trim()
          .toLowerCase();
        const applied: string[] = [];

        if (tabRaw) {
          if (!VALID_TABS.has(tabRaw as WorkspaceTabId)) {
            ack(cmdId, false, `Unknown tab: ${tabRaw}`);
            return;
          }
          settersRef.current.setActiveTab(tabRaw as WorkspaceTabId);
          applied.push(`tab=${tabRaw}`);
        }
        if (sectionRaw) {
          const effectiveTab = tabRaw || cur.activeTab;
          if (effectiveTab === "command" && VALID_CMD_SECTIONS.has(sectionRaw as CommandSectionId)) {
            settersRef.current.setCommandSection(sectionRaw as CommandSectionId);
            applied.push(`command_section=${sectionRaw}`);
          } else if (
            effectiveTab === "activity" &&
            VALID_ACT_SECTIONS.has(sectionRaw as ActivitySectionId)
          ) {
            settersRef.current.setActivitySection(sectionRaw as ActivitySectionId);
            applied.push(`activity_section=${sectionRaw}`);
          } else if (VALID_CMD_SECTIONS.has(sectionRaw as CommandSectionId)) {
            settersRef.current.setActiveTab("command");
            settersRef.current.setCommandSection(sectionRaw as CommandSectionId);
            applied.push(`tab=command`, `command_section=${sectionRaw}`);
          } else if (VALID_ACT_SECTIONS.has(sectionRaw as ActivitySectionId)) {
            settersRef.current.setActiveTab("activity");
            settersRef.current.setActivitySection(sectionRaw as ActivitySectionId);
            applied.push(`tab=activity`, `activity_section=${sectionRaw}`);
          } else {
            ack(cmdId, false, `Unknown section: ${sectionRaw}`);
            return;
          }
        }
        if (applied.length === 0) {
          ack(cmdId, false, "No valid tab or section specified.");
          return;
        }
        ack(cmdId, true, `Navigated (${applied.join(", ")}).`);
        return;
      }

      if (action === "scroll") {
        if (rawTarget) {
          if (isProtectedId(rawTarget)) {
            ack(cmdId, false, `Target "${rawTarget}" is protected.`);
            return;
          }
          const el = resolveTargetElement(rawTarget);
          if (!el) {
            ack(cmdId, false, `Scroll target not found: ${rawTarget}`);
            return;
          }
          if (isProtectedElement(el, rawTarget)) {
            ack(cmdId, false, `Target "${rawTarget}" is protected.`);
            return;
          }
          el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
          showCursorOn(el, "Scroll", undefined, 900);
          ack(cmdId, true, `Scrolled to ${rawTarget}.`);
          return;
        }
        const behavior: ScrollBehavior = reduced ? "auto" : "smooth";
        if (typeof args.y === "number" || typeof args.top === "number") {
          const top = Number(args.y ?? args.top);
          window.scrollTo({ top, behavior });
          ack(cmdId, true, `Scrolled to y=${top}.`);
          return;
        }
        if (typeof args.delta === "number") {
          window.scrollBy({ top: Number(args.delta), behavior });
          ack(cmdId, true, `Scrolled by ${args.delta}px.`);
          return;
        }
        const dir = String(args.direction ?? "down").toLowerCase();
        if (dir === "top") window.scrollTo({ top: 0, behavior });
        else if (dir === "bottom")
          window.scrollTo({ top: document.documentElement.scrollHeight, behavior });
        else if (dir === "up") window.scrollBy({ top: -480, behavior });
        else window.scrollBy({ top: 480, behavior });
        ack(cmdId, true, `Scrolled ${dir}.`);
        return;
      }

      if (action === "modal") {
        const modal = String(args.modal ?? args.name ?? "").trim().toLowerCase();
        const shouldOpen = args.open === undefined ? true : Boolean(args.open);
        if (modal === "command_palette" || modal === "search" || modal === "palette") {
          settersRef.current.setCommandPaletteOpen(shouldOpen);
          ack(cmdId, true, `${shouldOpen ? "Opened" : "Closed"} command palette.`);
          return;
        }
        if (modal === "onboarding") {
          settersRef.current.setOnboardingOpen(shouldOpen);
          ack(cmdId, true, `${shouldOpen ? "Opened" : "Closed"} onboarding.`);
          return;
        }
        if (modal === "swarm" || modal === "swarm_dock") {
          settersRef.current.setSwarmDockOpen(shouldOpen);
          ack(cmdId, true, `${shouldOpen ? "Opened" : "Closed"} swarm dock.`);
          return;
        }
        if (modal === "close" || modal === "none" || modal === "all") {
          settersRef.current.setCommandPaletteOpen(false);
          settersRef.current.setOnboardingOpen(false);
          settersRef.current.setSwarmDockOpen(false);
          ack(cmdId, true, "Closed modals.");
          return;
        }
        ack(cmdId, false, `Unknown modal: ${modal || "(empty)"}`);
        return;
      }

      if (action === "toast") {
        const message = String(args.message ?? args.text ?? "");
        const rawLevel = String(args.level ?? "info").toLowerCase();
        const level =
          rawLevel === "error" || rawLevel === "warning" || rawLevel === "success"
            ? rawLevel
            : "info";
        if (message) settersRef.current.pushToast(message, level);
        ack(cmdId, Boolean(message), message ? "Displayed toast." : "Empty toast message.");
        return;
      }

      // Remaining actions require a target element and strict protected-element rejection.
      if (!rawTarget) {
        ack(cmdId, false, `Action "${action}" requires a target.`);
        return;
      }
      if (isProtectedId(rawTarget)) {
        ack(cmdId, false, `Action denied: "${rawTarget}" is a protected control.`);
        return;
      }

      const el = resolveTargetElement(rawTarget);
      if (!el) {
        ack(cmdId, false, `Element not found: ${rawTarget}`);
        return;
      }
      if (isProtectedElement(el, rawTarget)) {
        ack(cmdId, false, `Action denied: "${rawTarget}" is protected.`);
        return;
      }

      const durationMs = Number(args.duration_ms ?? 1200) || 1200;

      if (action === "highlight") {
        el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        showCursorOn(el, "Highlight", args.label ? String(args.label) : undefined, durationMs);
        ack(cmdId, true, `Highlighted ${rawTarget}.`);
        return;
      }

      if (action === "focus") {
        el.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        el.focus();
        showCursorOn(el, "Focus", undefined, durationMs);
        ack(cmdId, true, `Focused ${rawTarget}.`);
        return;
      }

      if (action === "click") {
        // Support wrapper spans (e.g., PiP wrapper) that contain a single button.
        const clickable =
          el.matches("button, a, input, select, textarea, [role='button']")
            ? el
            : el.querySelector<HTMLElement>("button, a, [role='button']") ?? el;
        if (isProtectedElement(clickable, rawTarget)) {
          ack(cmdId, false, `Action denied: "${rawTarget}" contains a protected control.`);
          return;
        }
        if ((clickable as HTMLButtonElement).disabled) {
          ack(cmdId, false, `Element "${rawTarget}" is disabled.`);
          return;
        }
        clickable.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        showCursorOn(clickable, "Click", undefined, durationMs);
        clickable.click();
        ack(cmdId, true, `Clicked ${rawTarget}.`);
        return;
      }

      if (action === "fill") {
        const inputEl =
          el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement
            ? el
            : el.querySelector<HTMLInputElement | HTMLTextAreaElement>("input, textarea");
        if (!inputEl) {
          ack(cmdId, false, `Target "${rawTarget}" is not an input or textarea.`);
          return;
        }
        if (isProtectedElement(inputEl, rawTarget)) {
          ack(cmdId, false, `Action denied: "${rawTarget}" is protected.`);
          return;
        }
        if (isPasswordField(inputEl)) {
          ack(cmdId, false, "Action denied: cannot fill password inputs.");
          return;
        }
        if (inputEl.disabled || inputEl.readOnly) {
          ack(cmdId, false, `Input "${rawTarget}" is disabled or read-only.`);
          return;
        }
        const value = String(args.value ?? args.text ?? "");
        inputEl.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        inputEl.focus();
        setNativeValue(inputEl, value);
        showCursorOn(inputEl, "Fill", undefined, durationMs);

        if (args.submit) {
          if (inputEl.form && typeof inputEl.form.requestSubmit === "function") {
            inputEl.form.requestSubmit();
          } else {
            inputEl.dispatchEvent(
              new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true })
            );
            inputEl.dispatchEvent(
              new KeyboardEvent("keyup", { key: "Enter", code: "Enter", bubbles: true })
            );
          }
        }
        ack(cmdId, true, `Filled ${rawTarget}.`);
        return;
      }

      if (action === "select") {
        const selectEl =
          el instanceof HTMLSelectElement ? el : el.querySelector<HTMLSelectElement>("select");
        if (!selectEl) {
          ack(cmdId, false, `Target "${rawTarget}" is not a select element.`);
          return;
        }
        if (isProtectedElement(selectEl, rawTarget)) {
          ack(cmdId, false, `Action denied: "${rawTarget}" is protected.`);
          return;
        }
        if (selectEl.disabled) {
          ack(cmdId, false, `Select "${rawTarget}" is disabled.`);
          return;
        }
        const desired = String(args.value ?? args.label ?? "");
        const match = Array.from(selectEl.options).find(
          (opt) =>
            opt.value === desired ||
            opt.value.toLowerCase() === desired.toLowerCase() ||
            (opt.textContent ?? "").trim().toLowerCase() === desired.toLowerCase()
        );
        if (!match) {
          ack(cmdId, false, `Option "${desired}" not found in ${rawTarget}.`);
          return;
        }
        selectEl.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
        setNativeValue(selectEl, match.value);
        showCursorOn(selectEl, "Select", undefined, durationMs);
        ack(cmdId, true, `Selected "${match.value}" in ${rawTarget}.`);
        return;
      }

      if (action === "toggle") {
        const toggleEl =
          el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")
            ? el
            : el.matches("button, [role='switch'], [role='checkbox']")
            ? el
            : el.querySelector<HTMLElement>(
                "input[type='checkbox'], input[type='radio'], [role='switch'], button"
              ) ?? el;
        if (isProtectedElement(toggleEl, rawTarget)) {
          ack(cmdId, false, `Action denied: "${rawTarget}" is protected.`);
          return;
        }
        if ((toggleEl as HTMLInputElement).disabled) {
          ack(cmdId, false, `Toggle "${rawTarget}" is disabled.`);
          return;
        }
        const desiredRaw = args.checked ?? args.value ?? args.state;
        if (typeof desiredRaw === "boolean") {
          if (toggleEl instanceof HTMLInputElement) {
            if (toggleEl.checked !== desiredRaw) toggleEl.click();
          } else {
            const pressed =
              toggleEl.getAttribute("aria-pressed") ?? toggleEl.getAttribute("aria-checked");
            if (pressed === "true" || pressed === "false") {
              if ((pressed === "true") !== desiredRaw) toggleEl.click();
            } else {
              toggleEl.click();
            }
          }
        } else {
          toggleEl.click();
        }
        showCursorOn(toggleEl, "Toggle", undefined, durationMs);
        ack(cmdId, true, `Toggled ${rawTarget}.`);
        return;
      }

      ack(cmdId, false, `Unsupported GUI command action: ${action}`);
    };

    registerGuiCommandHandler(handler);
    return () => registerGuiCommandHandler(null);
  }, [pushClientStateNow, registerGuiCommandHandler]);

  const swarmTasks = guiState.swarm_tasks;
  const hasFinishedSwarm = swarmTasks.some(
    (t) => t.status === "completed" || t.status === "failed" || t.status === "cancelled"
  );

  // Cursor placement clamped inside viewport
  const cursorStyle = useMemo(() => {
    if (!guiCursor) return null;
    const rippleLeft = clamp(guiCursor.x - 4, 2, Math.max(2, viewport.w - 16));
    const rippleTop = clamp(guiCursor.y - 4, 2, Math.max(2, viewport.h - 16));
    const rippleWidth = clamp(guiCursor.width + 8, 24, viewport.w - rippleLeft - 2);
    const rippleHeight = clamp(guiCursor.height + 8, 24, viewport.h - rippleTop - 2);
    const pillLeft = clamp(guiCursor.x, 8, Math.max(8, viewport.w - 170));
    const pillTop = guiCursor.y > 38 ? guiCursor.y - 30 : Math.min(viewport.h - 32, guiCursor.y + guiCursor.height + 8);
    return {
      ripple: {
        left: rippleLeft,
        top: rippleTop,
        width: rippleWidth,
        height: rippleHeight,
      },
      pill: {
        left: pillLeft,
        top: pillTop,
      },
    };
  }, [guiCursor, viewport.w, viewport.h]);

  return (
    <>
      {/* Freeform Draggable / Resizable Widget Overlay */}
      {guiState.widgets.map((widget) => (
        <FloatingWidgetCard
          key={widget.id}
          widget={widget}
          viewport={viewport}
          onAction={guiAction}
        />
      ))}

      {/* Live Swarm Dock */}
      {swarmDockOpen && swarmTasks.length > 0 && (
        <aside
          data-jarvis-id="swarm-dock"
          data-jarvis-label="Live swarm dock"
          className="gui-swarm-dock"
          aria-label="Live swarm tasks"
        >
          <div className="gui-swarm-dock-header">
            <div className="flex min-w-0 items-center gap-2">
              <Layers className="h-3.5 w-3.5 shrink-0 text-[var(--signal)]" />
              <span className="font-hud text-[11px] font-semibold tracking-[0.14em] text-[var(--text)] whitespace-nowrap">
                SWARM
              </span>
              <span className="badge muted tabular px-1.5 py-0 text-[9.5px] whitespace-nowrap">
                {activeSwarmCount > 0 ? `${activeSwarmCount} RUN` : `${swarmTasks.length}`}
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {activeSwarmCount > 0 && (
                <button
                  type="button"
                  onClick={() => void guiAction("swarm_cancel", { task_id: "all" })}
                  title="Stop all active swarm tasks"
                  aria-label="Stop all active swarm tasks"
                  className="btn btn-ghost px-1.5 py-0.5 text-[var(--alert)]"
                >
                  <Square className="h-3 w-3" />
                </button>
              )}
              {hasFinishedSwarm && (
                <button
                  type="button"
                  onClick={() => void guiAction("swarm_clear_finished")}
                  title="Clear finished tasks"
                  aria-label="Clear finished tasks"
                  className="btn btn-ghost px-1.5 py-0.5"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              )}
              <button
                type="button"
                aria-label="Collapse swarm dock"
                title="Collapse swarm dock"
                onClick={() => setSwarmDockOpen(false)}
                className="btn btn-ghost px-1.5 py-0.5 text-[var(--muted)]"
              >
                <ChevronDown className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="gui-swarm-dock-list">
            {swarmTasks.map((task) => {
              const isActive = task.status === "queued" || task.status === "running";
              const canRetry = task.status === "failed" || task.status === "cancelled";
              const pct = clamp(Number(task.progress ?? 0) || 0, 0, 100);
              return (
                <div
                  key={task.id}
                  data-jarvis-id={`swarm-task-${task.id}`}
                  data-jarvis-label={task.title}
                  className="space-y-1.5 rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--input-bg)] p-2.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate text-xs font-medium text-[var(--text)]">
                        {task.title}
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                        <span className={`${swarmStatusBadge(task.status)} px-1.5 py-0 text-[10px]`}>
                          {task.status}
                        </span>
                        <span className="font-mono text-[10px] uppercase text-[var(--muted)]">
                          {task.kind}
                        </span>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {isActive && (
                        <button
                          type="button"
                          onClick={() => void guiAction("swarm_cancel", { task_id: task.id })}
                          title="Cancel task"
                          className="rounded border border-[var(--border)] px-1.5 py-0.5 text-[10.5px] text-[var(--text-secondary)] hover:border-[var(--alert)] hover:text-[var(--alert)]"
                        >
                          Cancel
                        </button>
                      )}
                      {canRetry && (
                        <button
                          type="button"
                          onClick={() => void guiAction("swarm_retry", { task_id: task.id })}
                          title="Retry task"
                          className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-1.5 py-0.5 text-[10.5px] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--accent-hi)]"
                        >
                          <RotateCcw className="h-2.5 w-2.5" />
                          Retry
                        </button>
                      )}
                    </div>
                  </div>

                  {isActive ? (
                    <div className="space-y-1">
                      <div className="kc-p">
                        <i />
                      </div>
                      <div className="meter">
                        <div className="meter-fill" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  ) : (
                    <div className="meter">
                      <div
                        className={`meter-fill ${
                          task.status === "failed"
                            ? "alert"
                            : task.status === "cancelled"
                            ? "warn"
                            : ""
                        }`}
                        style={{
                          width: `${task.status === "completed" ? 100 : pct}%`,
                          backgroundColor:
                            task.status === "completed" ? "var(--ok)" : undefined,
                        }}
                      />
                    </div>
                  )}

                  {task.status_text && (
                    <div className="truncate text-[11px] text-[var(--muted)]">
                      {task.status_text}
                    </div>
                  )}

                  {task.error && (
                    <div className="line-clamp-3 break-words rounded border border-[var(--alert)]/35 bg-[var(--alert)]/10 px-2 py-1 text-[11px] text-[var(--alert)]">
                      {task.error}
                    </div>
                  )}

                  {!task.error && task.result && (
                    <div className="line-clamp-3 break-words rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                      {task.result}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </aside>
      )}

      {/* Visual Cursor & Ripple Highlight */}
      {guiCursor && cursorStyle && (
        <>
          <div className="gui-ripple" style={cursorStyle.ripple} aria-hidden="true" />
          <div className="gui-cursor" style={cursorStyle.pill} aria-hidden="true">
            <span className="gui-cursor-dot" />
            <span>JARVIS</span>
            {guiCursor.action && (
              <span className="font-normal text-[var(--text-secondary)]">
                {guiCursor.action}
              </span>
            )}
          </div>
        </>
      )}
    </>
  );
};
