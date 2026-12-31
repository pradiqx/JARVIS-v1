import React from "react";
import { X } from "lucide-react";

interface HudPanelProps {
  title?: string;
  chip?: string;
  chipTone?: "signal" | "warn" | "alert" | "ok" | "muted";
  headerRight?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
  panelId?: string;
  leaderLabel?: string;
  slot?: string;
  tone?: "default" | "warn" | "alert" | "active";
  locked?: boolean;
  trace?: boolean;
  onClose?: () => void;
  onPanelHover?: (hovering: boolean) => void;
  children: React.ReactNode;
}

export const HudPanel: React.FC<HudPanelProps> = ({
  title,
  chip,
  chipTone = "signal",
  headerRight,
  footer,
  className = "",
  style,
  panelId,
  leaderLabel,
  slot,
  tone = "default",
  locked = false,
  trace = true,
  onClose,
  onPanelHover,
  children,
}) => {
  const showHeader = Boolean(title || headerRight || chip || onClose);
  const stateClasses = [
    "pn",
    "hud-panel-enter",
    tone === "warn" ? "is-warn" : "",
    tone === "alert" ? "is-alert" : "",
    tone === "active" ? "is-active" : "",
    locked ? "is-locked" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  const chipClass =
    chipTone === "signal" ? "badge" : `badge ${chipTone}`;

  return (
    <section
      style={style}
      data-leader-panel={panelId}
      data-leader-label={leaderLabel}
      data-slot={slot}
      data-jarvis-id={panelId ? `panel-${panelId}` : undefined}
      data-jarvis-label={title}
      onMouseEnter={() => onPanelHover?.(true)}
      onMouseLeave={() => onPanelHover?.(false)}
      onFocus={() => onPanelHover?.(true)}
      onBlur={() => onPanelHover?.(false)}
      className={stateClasses}
    >
      {/* Two-layer 45° chamfered border + frosted glass fill */}
      <div className="pn-edge" aria-hidden="true" />
      <div className="pn-fill" aria-hidden="true" />

      {/* Snap-in L-shaped corner brackets */}
      <span className="bk tl" aria-hidden="true" />
      <span className="bk tr" aria-hidden="true" />
      <span className="bk bl" aria-hidden="true" />
      <span className="bk br" aria-hidden="true" />

      {/* Edge light-packet rails */}
      {trace && (
        <>
          <span className="trace top" aria-hidden="true" />
          <span className="trace bottom" aria-hidden="true" />
        </>
      )}

      <div className="pn-content">
        {showHeader && (
          <header className="pn-hdr shrink-0">
            {title ? <h2 className="pn-title truncate">{title}</h2> : <span />}
            <div className="flex shrink-0 items-center gap-2">
              {headerRight}
              {chip && <span className={chipClass}>{chip}</span>}
              {onClose && (
                <button
                  type="button"
                  onClick={onClose}
                  aria-label={`Close ${title ?? panelId ?? "panel"}`}
                  className="btn btn-ghost px-1.5 py-0.5 text-[var(--muted)] hover:text-[var(--signal-hi)]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </header>
        )}

        <div className="pn-body flex-1 min-h-0 overflow-y-auto">{children}</div>

        {footer && <footer className="pn-ftr shrink-0">{footer}</footer>}
      </div>
    </section>
  );
};
