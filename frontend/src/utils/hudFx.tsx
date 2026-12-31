import React, { useEffect, useState } from "react";

const SCRAMBLE_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/:#-";

export function isMotionReduced(): boolean {
  if (typeof window === "undefined") return false;
  if (document.documentElement.getAttribute("data-reduced-motion") === "true") return true;
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

/** Expanding ring + 10 square sparks exploding from button click coordinates. */
export function spawnSparkBurst(x: number, y: number, color = "var(--signal-hi)"): void {
  if (typeof document === "undefined" || isMotionReduced()) return;

  const ring = document.createElement("span");
  ring.className = "hud-spark-ring";
  ring.style.left = `${x}px`;
  ring.style.top = `${y}px`;
  ring.style.borderColor = color;
  document.body.appendChild(ring);

  ring.animate(
    [
      { transform: "scale(0.25)", opacity: 0.95 },
      { transform: "scale(4.1)", opacity: 0 },
    ],
    { duration: 600, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)", fill: "forwards" }
  );
  window.setTimeout(() => ring.remove(), 650);

  const count = 10;
  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 2 + (Math.random() - 0.5) * 0.3;
    const dist = 28 + Math.random() * 34;
    const dx = Math.cos(angle) * dist;
    const dy = Math.sin(angle) * dist;

    const dot = document.createElement("span");
    dot.className = "hud-spark-dot";
    dot.style.left = `${x}px`;
    dot.style.top = `${y}px`;
    dot.style.backgroundColor = color;
    document.body.appendChild(dot);

    dot.animate(
      [
        { transform: "translate(0, 0) scale(1)", opacity: 1 },
        { transform: `translate(${dx}px, ${dy}px) scale(0.3)`, opacity: 0 },
      ],
      { duration: 520 + Math.random() * 140, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)", fill: "forwards" }
    );
    window.setTimeout(() => dot.remove(), 700);
  }
}

/** Terminal decode scramble text effect resolving left-to-right. */
export function useScrambleText(text: string, triggerKey?: string | number, durationMs = 460): string {
  const [out, setOut] = useState(text);

  useEffect(() => {
    if (!text || isMotionReduced()) {
      setOut(text);
      return;
    }
    const start = performance.now();
    let rafId = 0;
    const frame = (now: number) => {
      const progress = Math.min(1, (now - start) / Math.max(120, durationMs));
      const revealed = Math.floor(progress * text.length);
      let next = "";
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        if (i < revealed || ch === " " || ch === "." || ch === "," || ch === "/") {
          next += ch;
        } else {
          next += SCRAMBLE_GLYPHS[(i * 7 + Math.floor(now / 36)) % SCRAMBLE_GLYPHS.length];
        }
      }
      setOut(next);
      if (progress < 1) {
        rafId = window.requestAnimationFrame(frame);
      } else {
        setOut(text);
      }
    };
    rafId = window.requestAnimationFrame(frame);
    return () => window.cancelAnimationFrame(rafId);
  }, [text, triggerKey, durationMs]);

  return out;
}

/** Smooth outExpo numeric roll-up for KPI figures. */
export function useCountUp(target: number, durationMs = 750): number {
  const [val, setVal] = useState(target);

  useEffect(() => {
    if (!Number.isFinite(target) || isMotionReduced()) {
      setVal(target);
      return;
    }
    const from = val;
    if (Math.abs(target - from) < 0.01) {
      setVal(target);
      return;
    }
    const start = performance.now();
    let rafId = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / Math.max(120, durationMs));
      const ease = t === 1 ? 1 : 1 - Math.pow(2, -10 * t);
      setVal(from + (target - from) * ease);
      if (t < 1) {
        rafId = window.requestAnimationFrame(step);
      } else {
        setVal(target);
      }
    };
    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, [target, durationMs]);

  return val;
}

/** Blinking typewriter cursor `_`. */
export const TypingCursor: React.FC = () => (
  <span className="hud-blink-cursor" aria-hidden="true">
    _
  </span>
);

/** One-shot horizontal laser scan sweep on HUD boot. */
export const BootWipe: React.FC = () => {
  const [alive, setAlive] = useState(() => !isMotionReduced());

  useEffect(() => {
    if (!alive) return;
    const timer = window.setTimeout(() => setAlive(false), 980);
    return () => window.clearTimeout(timer);
  }, [alive]);

  if (!alive) return null;
  return <div className="hud-wipe" aria-hidden="true" />;
};
