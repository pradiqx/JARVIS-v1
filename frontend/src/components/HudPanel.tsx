import React, { useEffect, useRef, useState } from "react";
import { useJarvis } from "../store";

interface HudPanelProps {
  title: string;
  chip?: string;
  chipTone?: "signal" | "warn" | "alert" | "muted";
  headerRight?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
  allowLock?: boolean;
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
  allowLock = true,
  onPanelHover,
  children,
}) => {
  const { snapshot } = useJarvis();
  const [locked, setLocked] = useState(false);
  const panelRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = panelRef.current;
    if (!el || snapshot.reduced_motion) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const onMove = (e: MouseEvent) => {
      const rect = el.getBoundingClientRect();
      if (rect.height >= 500 || rect.width === 0) return;
      const nx = (e.clientX - rect.left) / rect.width - 0.5;
      const ny = (e.clientY - rect.top) / rect.height - 0.5;
      el.style.setProperty("--px", `${(nx * 2.4).toFixed(2)}px`);
      el.style.setProperty("--py", `${(ny * 2.4).toFixed(2)}px`);
    };
    const onLeave = () => {
      el.style.setProperty("--px", "0px");
      el.style.setProperty("--py", "0px");
    };
    el.addEventListener("mousemove", onMove);
    el.addEventListener("mouseleave", onLeave);
    return () => {
      el.removeEventListener("mousemove", onMove);
      el.removeEventListener("mouseleave", onLeave);
    };
  }, [snapshot.reduced_motion]);

  const handlePanelClick = (e: React.MouseEvent<HTMLElement>) => {
    if (!allowLock) return;
    const target = e.target as HTMLElement | null;
    if (
      target &&
      target.closest(
        "button, a, input, select, textarea, label, [role='button'], [data-interactive]"
      )
    ) {
      return;
    }
    setLocked((prev) => !prev);
  };

  const badgeText = locked ? "LOCKED" : chip;
  const badgeTone = locked ? "signal" : chipTone;

  return (
    <section
      ref={panelRef}
      style={style}
      onClick={handlePanelClick}
      onMouseEnter={() => onPanelHover?.(true)}
      onMouseLeave={() => onPanelHover?.(false)}
      aria-pressed={allowLock ? locked : undefined}
      className={`hud-pn ${locked ? "locked" : ""} ${className}`}
    >
      <div className="hud-pn-edge" />
      <div className="hud-pn-fill" />
      <i className="hud-bk tl" />
      <i className="hud-bk tr" />
      <i className="hud-bk bl" />
      <i className="hud-bk br" />
      <i className="hud-trace" />
      <i className="hud-trace-b" />

      <div className="hud-pn-inner">
        <header className="hud-pn-hd">
          <span className="hud-pn-title">{title}</span>
          <div className="flex items-center gap-2">
            {headerRight}
            {badgeText && (
              <span
                className={`hud-chip ${badgeTone === "signal" ? "" : badgeTone}`}
              >
                {badgeText}
              </span>
            )}
          </div>
        </header>

        <div className="hud-pn-body">{children}</div>

        {footer && <footer className="hud-pn-ft">{footer}</footer>}
      </div>
    </section>
  );
};
