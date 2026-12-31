import React, { useId, useState } from "react";
import type { AuditDayPoint, AuditHourPoint } from "../types";

import { spawnSparkBurst } from "../utils/hudFx";

export function spawnBurst(x: number, y: number, color?: string) {
  spawnSparkBurst(x, y, color);
}

export const MeterBar: React.FC<{
  value: number;
  max?: number;
  segments?: number;
  warnPct?: number;
  alertPct?: number;
}> = ({ value, max = 100, warnPct = 72, alertPct = 88 }) => {
  const pct = Math.max(0, Math.min(100, (value / Math.max(1, max)) * 100));
  const toneClass = pct >= alertPct ? "alert" : pct >= warnPct ? "warn" : "";

  return (
    <div
      className="meter"
      role="meter"
      aria-valuenow={Math.round(pct)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div className={`meter-fill ${toneClass}`} style={{ width: `${pct}%` }} />
    </div>
  );
};

export const EcgWave: React.FC<{ energy?: number }> = ({ energy = 0 }) => {
  const pct = Math.max(0, Math.min(100, Math.round(energy * 100)));
  return (
    <div className="meter h-2" aria-label={`Audio level ${pct}%`}>
      <div className="meter-fill" style={{ width: `${pct}%` }} />
    </div>
  );
};

export const SparkArea: React.FC<{
  values: number[];
  labels?: string[];
  unit?: string;
}> = ({ values, labels, unit = "" }) => {
  const gradId = useId();
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  if (!values.length) {
    return null;
  }

  const pts = values.length > 1 ? values : [0, values[0]];
  const maxVal = Math.max(1, ...pts);
  const width = 220;
  const height = 56;

  const coords = pts.map((v, idx) => {
    const x = (idx / Math.max(1, pts.length - 1)) * width;
    const y = height - 4 - (v / maxVal) * (height - 10);
    return { x, y, v };
  });

  const linePath = coords
    .map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
    .join(" ");
  const areaPath = `${linePath} L${width},${height} L0,${height} Z`;

  return (
    <div className="relative" data-interactive="true">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-14 w-full"
        onMouseLeave={() => setHoverIdx(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const relX = Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width)));
          const idx = Math.round(relX * (coords.length - 1));
          setHoverIdx(idx);
        }}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.22" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path d={areaPath} fill={`url(#${gradId})`} />
        <path d={linePath} fill="none" stroke="var(--accent)" strokeWidth="1.75" />
        {hoverIdx !== null && coords[hoverIdx] && (
          <>
            <line
              x1={coords[hoverIdx].x}
              y1={0}
              x2={coords[hoverIdx].x}
              y2={height}
              stroke="var(--border-strong)"
              strokeDasharray="2 2"
            />
            <circle cx={coords[hoverIdx].x} cy={coords[hoverIdx].y} r={3} fill="var(--accent-hi)" />
          </>
        )}
      </svg>
      {hoverIdx !== null && coords[hoverIdx] && (
        <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-[var(--text-secondary)]">
          <span>{labels?.[hoverIdx] ?? `#${hoverIdx + 1}`}</span>
          <span className="tabular font-medium text-[var(--text)]">
            {coords[hoverIdx].v}
            {unit}
          </span>
        </div>
      )}
    </div>
  );
};

export const StackedBarChart14d: React.FC<{ days: AuditDayPoint[] }> = ({ days }) => {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  if (!days.length) return null;

  const maxTotal = Math.max(1, ...days.map((d) => d.total));
  const chartW = 580;
  const chartH = 190;
  const colW = chartW / days.length;
  const barW = Math.max(12, colW - 10);

  return (
    <div className="flex h-full flex-col gap-2" data-interactive="true">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-secondary)]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block h-2 w-2 rounded-sm bg-[var(--accent)]" /> Safe
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block h-2 w-2 rounded-sm bg-[var(--text-secondary)]" /> Confirm
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block h-2 w-2 rounded-sm bg-[var(--warn)]" /> Restricted
          </span>
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block h-2 w-2 rounded-sm bg-[var(--alert)]" /> Denied
          </span>
        </div>
        {hoverIdx !== null && days[hoverIdx] && (
          <span className="tabular font-mono text-[11px] text-[var(--text)]">
            {days[hoverIdx].label}: {days[hoverIdx].total} total
            {days[hoverIdx].denied > 0 ? `, ${days[hoverIdx].denied} denied` : ""}
          </span>
        )}
      </div>

      <svg
        viewBox={`-30 -6 ${chartW + 40} ${chartH + 28}`}
        className="w-full"
        onMouseLeave={() => setHoverIdx(null)}
      >
        {[0, 0.5, 1].map((frac) => {
          const y = chartH - frac * chartH;
          return (
            <g key={frac}>
              <line x1={0} y1={y} x2={chartW} y2={y} stroke="var(--border)" strokeWidth="1" />
              <text
                x={-8}
                y={y + 3}
                textAnchor="end"
                fill="var(--muted)"
                fontFamily="JetBrains Mono, ui-monospace, monospace"
                fontSize="9"
              >
                {Math.round(frac * maxTotal)}
              </text>
            </g>
          );
        })}

        {days.map((d, idx) => {
          const x = idx * colW + (colW - barW) / 2;
          const unitH = (val: number) => (val / maxTotal) * chartH;
          let curY = chartH;
          const segs: Array<{ y: number; h: number; fill: string }> = [];
          for (const [h, fill] of [
            [unitH(d.safe), "var(--accent)"],
            [unitH(d.confirm), "var(--text-secondary)"],
            [unitH(d.restricted), "var(--warn)"],
            [unitH(d.denied), "var(--alert)"],
          ] as Array<[number, string]>) {
            if (h > 0.5) {
              curY -= h;
              segs.push({ y: curY, h, fill });
            }
          }

          return (
            <g key={d.date} onMouseEnter={() => setHoverIdx(idx)} style={{ cursor: "default" }}>
              <rect
                x={idx * colW}
                y={0}
                width={colW}
                height={chartH}
                fill={hoverIdx === idx ? "var(--accent-soft)" : "transparent"}
                rx={4}
              />
              {segs.map((s, si) => (
                <rect
                  key={si}
                  x={x}
                  y={s.y}
                  width={barW}
                  height={Math.max(2, s.h - 1)}
                  fill={s.fill}
                  rx={2}
                />
              ))}
              {idx % 2 === 0 && (
                <text
                  x={x + barW / 2}
                  y={chartH + 15}
                  textAnchor="middle"
                  fill={hoverIdx === idx ? "var(--text)" : "var(--muted)"}
                  fontFamily="JetBrains Mono, ui-monospace, monospace"
                  fontSize="8.5"
                >
                  {d.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
};

export const HourlyChart24h: React.FC<{ hours: AuditHourPoint[] }> = ({ hours }) => {
  if (!hours.length) return null;
  const maxY = Math.max(1, ...hours.map((h) => h.allowed + h.denied));

  return (
    <svg viewBox="0 0 480 86" className="h-24 w-full">
      <line x1={0} y1={70} x2={480} y2={70} stroke="var(--border)" strokeWidth="1" />
      {hours.map((h, idx) => {
        const x = idx * 20 + 3;
        const tot = h.allowed + h.denied;
        const barH = (tot / maxY) * 60;
        const denyH = (h.denied / maxY) * 60;
        const allowH = Math.max(0, barH - denyH);
        return (
          <g key={h.hour}>
            <title>{`${h.hour}:00 — Allowed ${h.allowed}, Denied ${h.denied}`}</title>
            {allowH > 0 && (
              <rect x={x} y={70 - allowH} width={14} height={allowH} fill="var(--accent)" rx={2} />
            )}
            {denyH > 0 && (
              <rect
                x={x}
                y={70 - allowH - denyH}
                width={14}
                height={denyH}
                fill="var(--alert)"
                rx={2}
              />
            )}
            {idx % 4 === 0 && (
              <text
                x={x + 7}
                y={83}
                textAnchor="middle"
                fill="var(--muted)"
                fontFamily="JetBrains Mono, ui-monospace, monospace"
                fontSize="8.5"
              >
                {h.hour}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
};

/* Compatibility placeholder; SystemsView no longer renders a topology diagram. */
export const TopologySvg: React.FC<{
  activeNode?: string;
  reducedMotion?: boolean;
}> = () => null;
