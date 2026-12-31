import React, { useEffect, useState } from "react";

interface LeaderLineItem {
  id: string;
  label: string;
  points: string;
  dotX: number;
  dotY: number;
  labelX: number;
  labelY: number;
  anchor: "start" | "end" | "middle";
  urgent: boolean;
}

interface LeaderLinesProps {
  stageRef: React.RefObject<HTMLDivElement | null>;
  reactorRef: React.RefObject<HTMLDivElement | null>;
  activeHoverId: string | null;
  layoutKey: string;
  urgentIds?: string[];
}

export const LeaderLines: React.FC<LeaderLinesProps> = ({
  stageRef,
  reactorRef,
  activeHoverId,
  layoutKey,
  urgentIds = [],
}) => {
  const [lines, setLines] = useState<LeaderLineItem[]>([]);
  const [dims, setDims] = useState({ w: 0, h: 0 });

  useEffect(() => {
    const stage = stageRef.current;
    const reactor = reactorRef.current;
    if (!stage || !reactor) return;

    const urgentSet = new Set(urgentIds);
    let rafId = 0;

    const measure = () => {
      const stageRect = stage.getBoundingClientRect();
      if (stageRect.width < 1024) {
        setLines([]);
        return;
      }
      const rRect = reactor.getBoundingClientRect();
      const cx = rRect.left - stageRect.left + rRect.width / 2;
      const cy = rRect.top - stageRect.top + rRect.height / 2;
      const radius = rRect.width / 2;

      const panelNodes = Array.from(
        stage.querySelectorAll<HTMLElement>("[data-leader-panel]")
      );
      const next: LeaderLineItem[] = [];

      for (const node of panelNodes) {
        const id = node.getAttribute("data-leader-panel") || "";
        const label = (node.getAttribute("data-leader-label") || id).toUpperCase();
        const slot = node.getAttribute("data-slot") || "";
        const pRect = node.getBoundingClientRect();
        if (!id || pRect.width === 0 || pRect.height === 0) continue;

        const pxLeft = pRect.left - stageRect.left;
        const pxRight = pRect.right - stageRect.left;
        const pxTop = pRect.top - stageRect.top;
        const pxMidX = pxLeft + pRect.width / 2;
        const pxMidY = pxTop + Math.min(pRect.height * 0.42, 86);

        if (slot === "left") {
          const sx = pxRight;
          const sy = pxMidY;
          const dy = sy - cy;
          const clampedDy = Math.max(-radius * 0.88, Math.min(radius * 0.88, dy));
          const ringX = cx - Math.sqrt(Math.max(0, radius * radius - clampedDy * clampedDy)) + 2;
          const elbowDx = Math.min(48, Math.max(16, Math.abs(dy - clampedDy) * 0.7));
          const midX = Math.max(sx + 16, ringX - elbowDx);
          next.push({
            id,
            label,
            points: `${sx.toFixed(1)},${sy.toFixed(1)} ${midX.toFixed(1)},${sy.toFixed(1)} ${ringX.toFixed(1)},${(cy + clampedDy).toFixed(1)}`,
            dotX: ringX - 3,
            dotY: cy + clampedDy - 3,
            labelX: sx + 8,
            labelY: sy - 6,
            anchor: "start",
            urgent: urgentSet.has(id),
          });
        } else if (slot === "right") {
          const sx = pxLeft;
          const sy = pxMidY;
          const dy = sy - cy;
          const clampedDy = Math.max(-radius * 0.88, Math.min(radius * 0.88, dy));
          const ringX = cx + Math.sqrt(Math.max(0, radius * radius - clampedDy * clampedDy)) - 2;
          const elbowDx = Math.min(48, Math.max(16, Math.abs(dy - clampedDy) * 0.7));
          const midX = Math.min(sx - 16, ringX + elbowDx);
          next.push({
            id,
            label,
            points: `${sx.toFixed(1)},${sy.toFixed(1)} ${midX.toFixed(1)},${sy.toFixed(1)} ${ringX.toFixed(1)},${(cy + clampedDy).toFixed(1)}`,
            dotX: ringX - 3,
            dotY: cy + clampedDy - 3,
            labelX: sx - 8,
            labelY: sy - 6,
            anchor: "end",
            urgent: urgentSet.has(id),
          });
        } else if (slot === "bottom") {
          const sx = Math.max(cx - 2, Math.min(cx + 2, pxMidX));
          const sy = pxTop;
          const ey = cy + radius - 2;
          if (sy <= ey + 4) continue;
          next.push({
            id,
            label,
            points: `${sx.toFixed(1)},${sy.toFixed(1)} ${sx.toFixed(1)},${ey.toFixed(1)}`,
            dotX: sx - 3,
            dotY: ey - 3,
            labelX: sx + 10,
            labelY: sy - 7,
            anchor: "start",
            urgent: urgentSet.has(id),
          });
        }
      }

      setDims({ w: stageRect.width, h: stageRect.height });
      setLines(next);
    };

    const schedule = () => {
      window.cancelAnimationFrame(rafId);
      rafId = window.requestAnimationFrame(measure);
    };

    schedule();
    const t1 = window.setTimeout(schedule, 120);
    const t2 = window.setTimeout(schedule, 480);

    const ro = new ResizeObserver(schedule);
    ro.observe(stage);
    ro.observe(reactor);
    window.addEventListener("resize", schedule);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      ro.disconnect();
      window.removeEventListener("resize", schedule);
    };
  }, [stageRef, reactorRef, layoutKey, urgentIds.join(",")]);

  if (!lines.length || dims.w < 1024) return null;

  return (
    <svg
      className="pointer-events-none absolute inset-0 z-[2] hidden lg:block overflow-visible"
      width={dims.w}
      height={dims.h}
      viewBox={`0 0 ${dims.w} ${dims.h}`}
      aria-hidden="true"
    >
      {lines.map((line, idx) => {
        const hot = activeHoverId === line.id;
        const strokeColor = line.urgent
          ? "var(--warn)"
          : hot
          ? "var(--signal-hi)"
          : "var(--signal-dim)";
        const textColor = line.urgent
          ? "var(--warn)"
          : hot
          ? "var(--signal-hi)"
          : "var(--muted)";
        return (
          <g key={line.id}>
            <polyline
              points={line.points}
              fill="none"
              stroke={strokeColor}
              strokeWidth={hot ? 1.5 : 1}
              pathLength={1}
              style={{
                strokeDasharray: 1,
                strokeDashoffset: 1,
                filter: hot || line.urgent ? "var(--glow)" : undefined,
                animation: `leader-draw 0.8s var(--arrive) ${idx * 70}ms forwards`,
                transition: "stroke 0.18s ease, stroke-width 0.18s ease",
              }}
            />
            <rect
              x={line.dotX}
              y={line.dotY}
              width={6}
              height={6}
              fill={line.urgent ? "var(--warn)" : hot ? "var(--signal-hi)" : "var(--signal)"}
              style={{
                filter: hot ? "var(--glow)" : undefined,
              }}
            />
            <text
              x={line.labelX}
              y={line.labelY}
              textAnchor={line.anchor}
              fill={textColor}
              fontFamily="var(--mono)"
              fontSize="9"
              letterSpacing="1.2"
            >
              {line.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
};
