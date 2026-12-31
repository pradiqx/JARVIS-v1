import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useJarvis } from "../store";

interface ArcReactorCoreProps {
  /** Hero solo size when idle (`true`) vs compact hub when panels are open (`false`). */
  solo?: boolean;
  /** Optional ref forwarded onto the circular outer wrapper for ResizeObserver leader lines. */
  reactorRef?: React.Ref<HTMLDivElement>;
}

interface PingWave {
  id: number;
  delayMs: number;
}

const SPECTRUM_BAR_COUNT = 36;

export const ArcReactorCore: React.FC<ArcReactorCoreProps> = ({ solo = true, reactorRef }) => {
  const {
    loaded,
    snapshot,
    audioIn,
    audioOut,
    guiState,
    rollCallSeq,
    triggerRollCall,
  } = useJarvis();

  const uid = useId().replace(/:/g, "");
  const [hovering, setHovering] = useState(false);
  const [rolling, setRolling] = useState(false);
  const [pings, setPings] = useState<PingWave[]>([]);
  const rollTimerRef = useRef<number | null>(null);
  const prevRollSeqRef = useRef(rollCallSeq);

  const energy = Math.min(1, Math.max(0, Math.max(audioIn, audioOut)));
  const isSpeaking = snapshot.state === "speaking" || audioOut > 0.04;
  const isListening = snapshot.state === "listening" || audioIn > 0.04;
  const isThinking = snapshot.state === "thinking";
  const isSleeping = snapshot.state === "sleeping" || snapshot.state === "warm_standby";
  const pendingCount = snapshot.pending_confirmations?.length ?? 0;
  const swarmActive = guiState.swarm_tasks.filter(
    (t) => t.status === "queued" || t.status === "running"
  ).length;

  // Real subsystem online tally (zero fake agents)
  const subsystemCounts = useMemo(() => {
    const checks: boolean[] = [
      loaded, // Brain
      !snapshot.muted, // Audio mic path
      snapshot.rag_stats.doc_count >= 0, // Memory/RAG store initialized
      Boolean(snapshot.vision?.enabled), // Screen vision
      Boolean(snapshot.browser_connected), // Browser CDP
      snapshot.mcp_connected > 0, // External MCP mesh
      snapshot.plugins_loaded > 0, // Local plugins
      snapshot.workflows_enabled > 0, // Automation workflows
    ];
    const online = checks.filter(Boolean).length;
    return { online, total: checks.length };
  }, [
    loaded,
    snapshot.muted,
    snapshot.rag_stats.doc_count,
    snapshot.vision?.enabled,
    snapshot.browser_connected,
    snapshot.mcp_connected,
    snapshot.plugins_loaded,
    snapshot.workflows_enabled,
  ]);

  const primaryHue = pendingCount > 0
    ? "var(--warn)"
    : snapshot.is_offline
    ? "var(--alert)"
    : "var(--signal)";
  const highlightHue = pendingCount > 0
    ? "var(--warn)"
    : snapshot.is_offline
    ? "var(--alert)"
    : "var(--signal-hi)";

  // Dynamic ticker text strictly from real JARVIS state
  const tickerText = useMemo(() => {
    const stateTag = pendingCount > 0
      ? `APPROVAL PENDING (${pendingCount})`
      : snapshot.is_offline
      ? "OFFLINE LOCAL NODE"
      : (snapshot.state || "STANDBY").replace(/_/g, " ").toUpperCase();
    const parts = [
      "J.A.R.V.I.S. CORE",
      stateTag,
      snapshot.is_offline
        ? (snapshot.ollama_model || "OLLAMA").toUpperCase()
        : "CLOUD LINK",
      `${snapshot.tools_count} TOOLS`,
      snapshot.mcp_connected > 0 ? `${snapshot.mcp_connected} MCP` : "MCP STANDBY",
      snapshot.plugins_loaded > 0 ? `${snapshot.plugins_loaded} PLUGINS` : "PLUGINS READY",
      snapshot.workflows_enabled > 0 ? `${snapshot.workflows_enabled} WORKFLOWS` : "NO WORKFLOWS",
    ];
    if (swarmActive > 0) parts.push(`${swarmActive} SWARM ACTIVE`);
    if (snapshot.muted) parts.push("MIC MUTED");
    return `${parts.join(" // ")} // `;
  }, [
    pendingCount,
    snapshot.is_offline,
    snapshot.state,
    snapshot.ollama_model,
    snapshot.tools_count,
    snapshot.mcp_connected,
    snapshot.plugins_loaded,
    snapshot.workflows_enabled,
    snapshot.muted,
    swarmActive,
  ]);

  // Fire concentric ping waves whenever rollCallSeq increments
  useEffect(() => {
    if (rollCallSeq === prevRollSeqRef.current) return;
    prevRollSeqRef.current = rollCallSeq;

    const baseId = Date.now();
    setPings([
      { id: baseId, delayMs: 0 },
      { id: baseId + 1, delayMs: 180 },
      { id: baseId + 2, delayMs: 360 },
    ]);
    setRolling(true);

    if (rollTimerRef.current) window.clearTimeout(rollTimerRef.current);
    rollTimerRef.current = window.setTimeout(() => {
      setRolling(false);
      setPings([]);
    }, 2200);
  }, [rollCallSeq]);

  useEffect(() => {
    return () => {
      if (rollTimerRef.current) window.clearTimeout(rollTimerRef.current);
    };
  }, []);

  const blockSpinDur = isSpeaking ? "26s" : isThinking ? "18s" : isListening ? "42s" : "90s";
  const turbineSpinDur = isSpeaking ? "14s" : isThinking ? "10s" : isListening ? "24s" : "60s";
  const innerSpinDur = isSpeaking ? "9s" : isThinking ? "7s" : "30s";

  const topReadout = pendingCount > 0
    ? "ACTION REQUIRED"
    : rolling
    ? `${subsystemCounts.online} OF ${subsystemCounts.total} RESPONDING`
    : hovering
    ? "CLICK FOR ROLL CALL"
    : snapshot.is_offline
    ? "LOCAL NODE"
    : isSpeaking
    ? "SPEAKING"
    : isListening
    ? "LISTENING"
    : isThinking
    ? "PROCESSING"
    : "CORE SYSTEMS";

  const bottomReadout = pendingCount > 0
    ? "SAY APPROVE / DENY"
    : snapshot.muted
    ? "MIC MUTED"
    : swarmActive > 0
    ? `${swarmActive} SWARM ACTIVE`
    : isSleeping
    ? "ONLINE · READY"
    : `${snapshot.tools_count} TOOLS ACTIVE`;

  const hoverPillLabel = pendingCount > 0
    ? `${pendingCount} PENDING`
    : `JARVIS ${(snapshot.state || "STANDBY").replace(/_/g, " ").toUpperCase()}`;

  // Voice-reactive radial spectrum bars (only visible above noise floor)
  const spectrumBars = useMemo(() => {
    if (energy < 0.025 && !isSpeaking && !isListening) return [];
    const bars: Array<{ x1: number; y1: number; x2: number; y2: number; opacity: number }> = [];
    for (let i = 0; i < SPECTRUM_BAR_COUNT; i++) {
      const angle = (i / SPECTRUM_BAR_COUNT) * Math.PI * 2 - Math.PI / 2;
      const harmonic =
        0.55 +
        0.45 * Math.sin(i * 1.3 + energy * 18) * Math.cos(i * 0.7 - energy * 11);
      const len = 3 + energy * 19 * Math.abs(harmonic);
      const r0 = 83;
      const r1 = r0 + len;
      bars.push({
        x1: 200 + Math.cos(angle) * r0,
        y1: 200 + Math.sin(angle) * r0,
        x2: 200 + Math.cos(angle) * r1,
        y2: 200 + Math.sin(angle) * r1,
        opacity: Math.min(0.95, 0.28 + energy * 0.72),
      });
    }
    return bars;
  }, [energy, isSpeaking, isListening]);

  return (
    <div
      ref={reactorRef}
      role="button"
      tabIndex={0}
      data-jarvis-id="arc-reactor-core"
      data-jarvis-label="Arc Reactor Core — click for roll call"
      aria-label={`JARVIS Arc Reactor Core: ${subsystemCounts.online} of ${subsystemCounts.total} subsystems online. Click for roll call.`}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      onFocus={() => setHovering(true)}
      onBlur={() => setHovering(false)}
      onClick={() => triggerRollCall()}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          triggerRollCall();
        }
      }}
      className="relative select-none cursor-pointer outline-none shrink-0"
      style={{
        width: solo ? "min(490px, 78vw, 56vh)" : "min(370px, 74vw, 44vh)",
        aspectRatio: "1 / 1",
        containerType: "size",
        transition: "width 0.45s cubic-bezier(0.2, 0.8, 0.2, 1)",
      }}
    >
      {/* Expanding concentric Roll Call ping rings */}
      {pings.map((p) => (
        <span
          key={p.id}
          aria-hidden="true"
          className="pointer-events-none absolute inset-[10%] rounded-full"
          style={{
            border: `1.5px solid ${highlightHue}`,
            animation: `ar-ping-ring 1.15s var(--arrive) ${p.delayMs}ms forwards`,
          }}
        />
      ))}

      {/* Core ambient inner halo reacting to real voice energy */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-[18%] rounded-full"
        style={{
          background: `radial-gradient(circle, color-mix(in srgb, ${highlightHue} ${Math.round(
            (isSleeping ? 7 : 14) + energy * 24
          )}%, transparent) 0%, transparent 72%)`,
          transition: "background 120ms linear",
        }}
      />

      {/* Exact 10-Layer Concentric Arc Reactor SVG */}
      <svg
        viewBox="0 0 400 400"
        className="h-full w-full overflow-visible"
        aria-hidden="true"
      >
        <defs>
          <path
            id={`ar-ticker-path-${uid}`}
            d="M 200, 200 m -194, 0 a 194,194 0 1,1 388,0 a 194,194 0 1,1 -388,0"
          />
          <radialGradient id={`ar-core-grad-${uid}`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="var(--void)" stopOpacity="0.92" />
            <stop offset="68%" stopColor="var(--void)" stopOpacity="0.86" />
            <stop
              offset="85%"
              stopColor={primaryHue}
              stopOpacity={Math.min(0.62, 0.3 + energy * 0.28)}
            />
            <stop
              offset="96%"
              stopColor={highlightHue}
              stopOpacity={Math.min(0.95, 0.65 + energy * 0.28)}
            />
            <stop offset="100%" stopColor={highlightHue} stopOpacity="0" />
          </radialGradient>
          <clipPath id={`ar-inner-clip-${uid}`}>
            <circle cx="200" cy="200" r="80" />
          </clipPath>
        </defs>

        {/* Layer 1: Outer static hairline r=186 */}
        <circle
          cx="200"
          cy="200"
          r="186"
          fill="none"
          stroke="var(--line)"
          strokeWidth="1"
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 560ms both",
          }}
        />

        {/* Layer 2: Circular live status ticker r=194 (CW 120s) */}
        <g
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 600ms both",
          }}
        >
          <g
            style={{
              transformOrigin: "200px 200px",
              animation: "ar-spin-cw 120s linear infinite",
            }}
          >
            <text
              fill="var(--muted)"
              fontFamily="var(--mono)"
              fontSize="7"
              letterSpacing="0.18em"
            >
              <textPath href={`#ar-ticker-path-${uid}`} startOffset="0%">
                {tickerText}
                {tickerText}
              </textPath>
            </text>
          </g>
        </g>

        {/* Layer 3: 120 fine radial vernier ticks r=174 */}
        <circle
          cx="200"
          cy="200"
          r="174"
          fill="none"
          stroke={pendingCount > 0 ? "var(--warn)" : "var(--signal-dim)"}
          strokeWidth="8"
          pathLength="120"
          strokeDasharray="0.12 0.88"
          opacity={pendingCount > 0 ? 0.85 : 0.9}
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 500ms both",
          }}
        />

        {/* Layer 4: Heavy 10-block arc ring + dual glowing highlight blocks r=150 (CW) */}
        <g
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 400ms both",
          }}
        >
          <g
            style={{
              transformOrigin: "200px 200px",
              animation: `ar-spin-cw ${blockSpinDur} linear infinite`,
            }}
          >
            <circle
              cx="200"
              cy="200"
              r="150"
              fill="none"
              stroke={pendingCount > 0 ? "color-mix(in srgb, var(--warn) 42%, var(--line))" : "var(--signal-dim)"}
              strokeWidth="22"
              pathLength="100"
              strokeDasharray="8 2"
              opacity={0.78 + energy * 0.22}
            />
            <circle
              cx="200"
              cy="200"
              r="150"
              fill="none"
              stroke={highlightHue}
              strokeWidth="22"
              pathLength="100"
              strokeDasharray="8 42"
              style={{
                filter: "var(--glow)",
              }}
            />
          </g>
        </g>

        {/* Layer 5: Thin opposing arcs r=124 (CCW 140s) */}
        <g
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 320ms both",
          }}
        >
          <circle
            cx="200"
            cy="200"
            r="124"
            fill="none"
            stroke={primaryHue}
            strokeWidth="2"
            pathLength="100"
            strokeDasharray="30 20"
            style={{
              transformOrigin: "200px 200px",
              animation: "ar-spin-ccw 140s linear infinite",
            }}
          />
        </g>

        {/* Layer 6: Static inner hairline r=110 */}
        <circle
          cx="200"
          cy="200"
          r="110"
          fill="none"
          stroke="var(--line)"
          strokeWidth="1"
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 260ms both",
          }}
        />

        {/* Layer 7: Voice-reactive turbine dash ring r=98 (CW) */}
        <g
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 200ms both",
          }}
        >
          <circle
            cx="200"
            cy="200"
            r="98"
            fill="none"
            stroke={primaryHue}
            strokeWidth={5 + energy * 2.5}
            pathLength="100"
            strokeDasharray="4 1"
            opacity={0.78 + energy * 0.22}
            style={{
              transformOrigin: "200px 200px",
              animation: `ar-spin-cw ${turbineSpinDur} linear infinite`,
              filter: energy > 0.1 ? "var(--glow)" : undefined,
            }}
          />
        </g>

        {/* Voice-reactive circular harmonic spectrum bars (hidden when silent) */}
        {spectrumBars.length > 0 && (
          <g aria-hidden="true">
            {spectrumBars.map((b, idx) => (
              <line
                key={idx}
                x1={b.x1}
                y1={b.y1}
                x2={b.x2}
                y2={b.y2}
                stroke={highlightHue}
                strokeWidth="1.6"
                opacity={b.opacity}
              />
            ))}
          </g>
        )}

        {/* Layer 8: Inner core radial gradient fill r=80 */}
        <circle
          cx="200"
          cy="200"
          r="80"
          fill={`url(#ar-core-grad-${uid})`}
          style={{
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 0ms both",
          }}
        />

        {/* Layer 9: Glowing inner core rim r=80 */}
        <circle
          cx="200"
          cy="200"
          r="80"
          fill="none"
          stroke={highlightHue}
          strokeWidth={1.5 + energy * 1.1}
          style={{
            filter: "var(--glow-hi)",
            transformOrigin: "200px 200px",
            animation: "ar-boot 0.9s var(--arrive) 40ms both",
          }}
        />

        {/* Layer 10: Fine dotted inner core ring r=66 (CCW) */}
        <circle
          cx="200"
          cy="200"
          r="66"
          fill="none"
          stroke={primaryHue}
          strokeWidth="1"
          strokeDasharray="2 3"
          opacity={0.7}
          style={{
            transformOrigin: "200px 200px",
            animation: `ar-boot 0.9s var(--arrive) 60ms both, ar-spin-ccw ${innerSpinDur} linear infinite`,
          }}
        />

        {/* Hover Crosshair & Subtle Targeting Frame (never crosses '/') */}
        {hovering && (
          <g clipPath={`url(#ar-inner-clip-${uid})`}>
            <line x1="120" y1="200" x2="152" y2="200" stroke={primaryHue} strokeWidth="0.9" opacity="0.5" />
            <line x1="248" y1="200" x2="280" y2="200" stroke={primaryHue} strokeWidth="0.9" opacity="0.5" />
            <line x1="200" y1="120" x2="200" y2="146" stroke={primaryHue} strokeWidth="0.9" opacity="0.5" />
            <line x1="200" y1="254" x2="200" y2="280" stroke={primaryHue} strokeWidth="0.9" opacity="0.5" />
            <rect
              x="164"
              y="164"
              width="72"
              height="72"
              fill="none"
              stroke={highlightHue}
              strokeWidth="0.75"
              strokeDasharray="6 12"
              opacity="0.45"
              transform="rotate(45 200 200)"
            />
          </g>
        )}
      </svg>

      {/* Container-scaled Center Readout (`cqw` scales crisply from 340px to 520px) */}
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center px-[22%]">
        <span
          className="font-hud font-semibold uppercase tracking-[0.16em]"
          style={{
            fontSize: "clamp(8px, 2.1cqw, 11px)",
            color: pendingCount > 0 ? "var(--warn)" : "var(--muted)",
          }}
        >
          {topReadout}
        </span>

        <div
          className="font-data tabular font-medium leading-none my-[1.8cqw]"
          style={{
            fontSize: "clamp(24px, 8.8cqw, 46px)",
            color: pendingCount > 0 ? "var(--warn)" : "var(--text)",
            filter: pendingCount > 0 || hovering ? "var(--glow)" : undefined,
          }}
        >
          {pendingCount > 0 ? (
            <span>{pendingCount}</span>
          ) : (
            <>
              <span>{subsystemCounts.online}</span>
              <span style={{ color: primaryHue, margin: "0 0.14em" }}>/</span>
              <span className="opacity-75">{subsystemCounts.total}</span>
            </>
          )}
        </div>

        <span
          className="font-data uppercase tracking-[0.1em] leading-tight"
          style={{
            fontSize: "clamp(6.8px, 1.65cqw, 9px)",
            color: pendingCount > 0 ? "var(--warn)" : "var(--text-sec)",
          }}
        >
          {bottomReadout}
        </span>
      </div>

      {/* Hover floating state pill — sits cleanly above inner rim with zero text overlap */}
      {hovering && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-[22%] -translate-x-1/2 border px-2 py-0.5 font-data text-[9px] tracking-[0.14em] uppercase whitespace-nowrap"
          style={{
            borderColor: primaryHue,
            backgroundColor: "color-mix(in srgb, var(--void) 94%, transparent)",
            color: highlightHue,
            clipPath: "polygon(0 0, calc(100% - 4px) 0, 100% 4px, 100% 100%, 4px 100%, 0 calc(100% - 4px))",
          }}
        >
          {hoverPillLabel}
        </div>
      )}
    </div>
  );
};
