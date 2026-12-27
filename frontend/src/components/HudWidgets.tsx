import React, { useEffect, useId, useRef, useState } from "react";
import { animate, svg } from "animejs";
import type { AuditDayPoint, AuditHourPoint } from "../types";

export function spawnBurst(x: number, y: number, color = "var(--signal-hi)") {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  for (let i = 0; i < 10; i++) {
    const el = document.createElement("span");
    el.className = "hud-spark";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.style.background = color;
    document.body.appendChild(el);
    const angle = (Math.PI * 2 * i) / 10;
    const dist = 24 + Math.random() * 26;
    animate(el, {
      translateX: Math.cos(angle) * dist,
      translateY: Math.sin(angle) * dist,
      opacity: [1, 0],
      scale: [1.2, 0.2],
      duration: 520,
      ease: "outCubic",
      onComplete: () => el.remove(),
    });
  }
}

export const MeterBar: React.FC<{
  value: number;
  max?: number;
  segments?: 24 | 30 | 40;
  warnPct?: number;
  alertPct?: number;
}> = ({ value, max = 100, segments = 24, warnPct = 72, alertPct = 88 }) => {
  const pct = Math.max(0, Math.min(100, (value / Math.max(1, max)) * 100));
  const litCount = Math.round((pct / 100) * segments);
  const warnIdx = Math.floor((warnPct / 100) * segments);
  const alertIdx = Math.floor((alertPct / 100) * segments);

  return (
    <div className="hud-meter" role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      {Array.from({ length: segments }).map((_, i) => {
        if (i >= litCount) return <span key={i} />;
        const cls = i >= alertIdx ? "alert" : i >= warnIdx ? "warn" : "on";
        return <span key={i} className={cls} />;
      })}
    </div>
  );
};

export const EcgWave: React.FC<{ energy?: number }> = ({ energy = 0.2 }) => {
  const amp = 1 + Math.min(1.5, energy * 2);
  const mid = 20;
  const p = `M0 ${mid} L38 ${mid} L44 ${mid - 4 * amp} L49 ${mid + 3 * amp} L55 ${
    mid - 14 * amp
  } L61 ${mid + 12 * amp} L66 ${mid - 3 * amp} L72 ${mid} L128 ${mid} L134 ${
    mid - 3 * amp
  } L139 ${mid + 2 * amp} L145 ${mid - 11 * amp} L151 ${mid + 9 * amp} L156 ${
    mid - 2 * amp
  } L162 ${mid} L200 ${mid}`;

  return (
    <div className="w-full overflow-hidden border border-[var(--line)] bg-[var(--void)]/60 py-1">
      <svg viewBox="0 0 200 40" className="h-8 w-[200%] hud-ecg-anim" style={{ animation: "hp-ecg 1.6s linear infinite" }}>
        <g>
          <path d={p} fill="none" stroke="var(--signal)" strokeWidth="1.4" />
          <path d={p} transform="translate(200,0)" fill="none" stroke="var(--signal)" strokeWidth="1.4" />
        </g>
      </svg>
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
  const pts = values.length > 1 ? values : [0, ...values, 1];
  const maxVal = Math.max(1, ...pts);
  const width = 200;
  const height = 60;

  const coords = pts.map((v, idx) => {
    const x = (idx / Math.max(1, pts.length - 1)) * width;
    const y = height - 6 - (v / maxVal) * (height - 14);
    return { x, y, v };
  });

  const linePath = coords.map((c, idx) => `${idx === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${width},${height} L0,${height} Z`;

  return (
    <div className="relative" data-interactive="true">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-14 w-full overflow-visible"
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
            <stop offset="0%" stopColor="var(--signal)" stopOpacity="0.32" />
            <stop offset="100%" stopColor="var(--signal)" stopOpacity="0.02" />
          </linearGradient>
        </defs>
        <path d={areaPath} fill={`url(#${gradId})`} />
        <path d={linePath} fill="none" stroke="var(--signal)" strokeWidth="1.5" />
        {hoverIdx !== null && coords[hoverIdx] && (
          <>
            <line
              x1={coords[hoverIdx].x}
              y1={0}
              x2={coords[hoverIdx].x}
              y2={height}
              stroke="var(--signal-dim)"
              strokeDasharray="2 2"
            />
            <circle
              cx={coords[hoverIdx].x}
              cy={coords[hoverIdx].y}
              r={3}
              fill="var(--signal-hi)"
            />
          </>
        )}
      </svg>
      {hoverIdx !== null && coords[hoverIdx] && (
        <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-[var(--second)]">
          <span>{labels?.[hoverIdx] ?? `T-${coords.length - 1 - hoverIdx}`}</span>
          <span className="tabular font-medium text-[var(--signal-hi)]">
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
  const series = days.length
    ? days
    : Array.from({ length: 14 }).map((_, i) => ({
        date: `D${i}`,
        label: `D-${13 - i}`,
        safe: 0,
        confirm: 0,
        restricted: 0,
        denied: 0,
        total: 0,
      }));
  const maxTotal = Math.max(4, ...series.map((d) => d.total));
  const chartW = 580;
  const chartH = 196;
  const colW = chartW / series.length;
  const barW = Math.max(14, colW - 10);

  return (
    <div className="flex h-full flex-col justify-between" data-interactive="true">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 font-mono text-[10px]">
        <div className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1.5 text-[var(--text)]">
            <i className="inline-block h-2 w-2 bg-[var(--signal)]" /> TIER 1 SAFE
          </span>
          <span className="inline-flex items-center gap-1.5 text-[var(--text)]">
            <i className="inline-block h-2 w-2 bg-[var(--second)]" /> TIER 2 CONFIRM
          </span>
          <span className="inline-flex items-center gap-1.5 text-[var(--text)]">
            <i className="inline-block h-2 w-2 bg-[var(--warn)]" /> TIER 3 / GUARDED
          </span>
          <span className="inline-flex items-center gap-1.5 text-[var(--text)]">
            <i className="inline-block h-2 w-2 bg-[var(--alert)]" /> DENIED
          </span>
        </div>
        {hoverIdx !== null && series[hoverIdx] ? (
          <span className="tabular text-[var(--signal-hi)]">
            {series[hoverIdx].label} · TOTAL {series[hoverIdx].total} (T1 {series[hoverIdx].safe} / T2{" "}
            {series[hoverIdx].confirm} / T3 {series[hoverIdx].restricted} / DENY{" "}
            {series[hoverIdx].denied})
          </span>
        ) : (
          <span className="text-[var(--muted)]">HOVER COLUMN FOR BREAKDOWN</span>
        )}
      </div>

      <svg
        viewBox={`-34 -6 ${chartW + 44} ${chartH + 30}`}
        className="w-full flex-1"
        onMouseLeave={() => setHoverIdx(null)}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
          const y = chartH - frac * chartH;
          return (
            <g key={frac}>
              <line x1={0} y1={y} x2={chartW} y2={y} stroke="var(--grid)" strokeWidth="1" />
              <text
                x={-8}
                y={y + 3}
                textAnchor="end"
                fill="var(--muted)"
                fontFamily="JetBrains Mono, monospace"
                fontSize="9"
              >
                {Math.round(frac * maxTotal)}
              </text>
            </g>
          );
        })}

        {series.map((d, idx) => {
          const x = idx * colW + (colW - barW) / 2;
          const unitH = (val: number) => (val / maxTotal) * chartH;
          const hSafe = unitH(d.safe);
          const hConf = unitH(d.confirm);
          const hRest = unitH(d.restricted);
          const hDeny = unitH(d.denied);

          let curY = chartH;
          const segs: Array<{ y: number; h: number; fill: string }> = [];
          for (const [h, fill] of [
            [hSafe, "var(--signal)"],
            [hConf, "var(--second)"],
            [hRest, "var(--warn)"],
            [hDeny, "var(--alert)"],
          ] as Array<[number, string]>) {
            if (h > 0.5) {
              curY -= h;
              segs.push({ y: curY, h, fill });
            }
          }

          return (
            <g
              key={d.date}
              onMouseEnter={() => setHoverIdx(idx)}
              style={{ cursor: "crosshair" }}
            >
              <rect
                x={idx * colW}
                y={0}
                width={colW}
                height={chartH}
                fill={hoverIdx === idx ? "rgba(63,216,240,0.06)" : "transparent"}
              />
              {d.total === 0 && (
                <rect x={x} y={chartH - 3} width={barW} height={3} fill="var(--grid)" />
              )}
              {segs.map((s, si) => (
                <rect
                  key={si}
                  x={x}
                  y={s.y}
                  width={barW}
                  height={Math.max(1.5, s.h - 1)}
                  fill={s.fill}
                />
              ))}
              {idx % 2 === 0 && (
                <text
                  x={x + barW / 2}
                  y={chartH + 15}
                  textAnchor="middle"
                  fill={hoverIdx === idx ? "var(--signal-hi)" : "var(--muted)"}
                  fontFamily="JetBrains Mono, monospace"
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
  const series = hours.length
    ? hours
    : Array.from({ length: 24 }).map((_, i) => ({
        hour: `${String(i).padStart(2, "0")}`,
        allowed: 0,
        denied: 0,
      }));
  const maxY = Math.max(3, ...series.map((h) => h.allowed + h.denied));

  return (
    <svg viewBox="0 0 480 86" className="h-24 w-full">
      <line x1={0} y1={70} x2={480} y2={70} stroke="var(--line)" strokeWidth="1" />
      {series.map((h, idx) => {
        const x = idx * 20 + 3;
        const tot = h.allowed + h.denied;
        const barH = (tot / maxY) * 60;
        const denyH = (h.denied / maxY) * 60;
        const allowH = Math.max(0, barH - denyH);
        return (
          <g key={h.hour}>
            <title>{`${h.hour}:00 — Allowed ${h.allowed}, Denied ${h.denied}`}</title>
            {tot === 0 ? (
              <rect x={x} y={67} width={14} height={3} fill="var(--grid)" />
            ) : (
              <>
                {allowH > 0 && (
                  <rect x={x} y={70 - allowH} width={14} height={allowH} fill="var(--signal)" />
                )}
                {denyH > 0 && (
                  <rect
                    x={x}
                    y={70 - allowH - denyH}
                    width={14}
                    height={denyH}
                    fill="var(--alert)"
                  />
                )}
              </>
            )}
            {idx % 4 === 0 && (
              <text
                x={x + 7}
                y={83}
                textAnchor="middle"
                fill="var(--muted)"
                fontFamily="JetBrains Mono, monospace"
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

export const TopologySvg: React.FC<{
  activeNode: string;
  reducedMotion: boolean;
}> = ({ activeNode, reducedMotion }) => {
  const pktRefs = useRef<Array<SVGCircleElement | null>>([]);
  const pathRefs = useRef<Array<SVGPathElement | null>>([]);

  useEffect(() => {
    if (reducedMotion || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const anims: Array<{ pause?: () => void }> = [];
    pathRefs.current.forEach((p, idx) => {
      const dot = pktRefs.current[idx];
      if (!p || !dot) return;
      try {
        const motion = svg.createMotionPath(p);
        const a = animate(dot, {
          ...motion,
          duration: 1800 + idx * 350,
          loop: true,
          ease: "linear",
        });
        anims.push(a);
      } catch {
        /* fallback static dot */
      }
    });
    return () => {
      anims.forEach((a) => a.pause?.());
    };
  }, [reducedMotion]);

  const nodes = [
    { id: "jarvis_voice", x: 150, y: 36, label: "VOICE ENGINE" },
    { id: "ollama_local", x: 54, y: 120, label: "OLLAMA" },
    { id: "tool_engine", x: 150, y: 126, label: "POLICY + TOOLS" },
    { id: "memory_rag", x: 246, y: 120, label: "MEMORY / RAG" },
    { id: "mcp_mesh", x: 64, y: 230, label: "MCP · MAIL" },
    { id: "screen_vision", x: 150, y: 230, label: "VISION" },
    { id: "browser_cdp", x: 236, y: 230, label: "BROWSER CDP" },
  ];

  const paths = [
    "M150,52 L150,110",
    "M150,82 L54,82 L54,104",
    "M150,82 L246,82 L246,104",
    "M150,144 L150,214",
    "M150,180 L64,180 L64,214",
    "M150,180 L236,180 L236,214",
  ];

  return (
    <svg viewBox="0 0 300 272" className="h-full w-full">
      {paths.map((d, idx) => (
        <g key={d}>
          <path
            ref={(el) => {
              pathRefs.current[idx] = el;
            }}
            d={d}
            fill="none"
            stroke="var(--signal-dim)"
            strokeWidth="1.2"
          />
          <circle
            ref={(el) => {
              pktRefs.current[idx] = el;
            }}
            r="2.8"
            fill="var(--signal-hi)"
          />
        </g>
      ))}
      {nodes.map((n) => {
        const active = activeNode === n.id;
        return (
          <g key={n.id} transform={`translate(${n.x - 42}, ${n.y - 16})`}>
            <polygon
              points="0,0 76,0 84,8 84,32 8,32 0,24"
              fill={active ? "color-mix(in srgb, var(--signal) 22%, var(--glass))" : "var(--glass)"}
              stroke={active ? "var(--signal)" : "var(--line)"}
              strokeWidth="1.2"
            />
            <text
              x="42"
              y="20"
              textAnchor="middle"
              fill={active ? "var(--signal-hi)" : "var(--text)"}
              fontFamily="Chakra Petch, sans-serif"
              fontSize="8.5"
              fontWeight="600"
              letterSpacing="0.08em"
            >
              {n.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
};
