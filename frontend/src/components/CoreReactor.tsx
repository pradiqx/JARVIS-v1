import React, { useId, useState } from "react";
import { Cpu, Mic, MicOff, RefreshCw, Square } from "lucide-react";
import { useJarvis } from "../store";

const RING_SUBSYSTEMS = [
  "VOICE LINK",
  "GEMINI BRAIN",
  "POLICY GUARD",
  "TOOL ENGINE",
  "MEMORY / RAG",
  "MCP MESH",
  "WIN HARDWARE",
];

export const CoreReactor: React.FC<{
  compact?: boolean;
  onShowControls?: boolean;
}> = ({ compact = false, onShowControls = true }) => {
  const {
    snapshot,
    audioIn,
    audioOut,
    sessionAction,
    reconnectBrain,
  } = useJarvis();
  const [hovered, setHovered] = useState(false);
  const [polarDeg, setPolarDeg] = useState(0);
  const [pingCount, setPingCount] = useState(0);
  const gradId = useId();
  const pathId = useId();

  const isSleeping = snapshot.state === "sleeping";
  const energy = Math.max(audioIn, audioOut);
  const scaleBoost = snapshot.reduced_motion ? 1 : 1 + Math.min(0.08, energy * 0.14);

  const pendingCount = snapshot.pending_confirmations?.length ?? 0;
  const activeCount = snapshot.is_offline ? 5 : 7;

  const stateLabel = snapshot.is_offline
    ? "OLLAMA"
    : snapshot.state.toUpperCase().replace("_", " ");

  const topReadout = hovered
    ? isSleeping
      ? "CLICK TO WAKE"
      : "CLICK TO SLEEP"
    : snapshot.muted
    ? "MIC MUTED"
    : `SYSTEM ${activeCount}/7`;

  const subReadout =
    pendingCount > 0
      ? `${pendingCount} APPROVAL${pendingCount > 1 ? "S" : ""} WAITING`
      : snapshot.is_offline
      ? `${snapshot.ollama_model}`
      : `${snapshot.voice_name}`;

  const sectorIdx = Math.floor(((polarDeg + 360) % 360) / (360 / RING_SUBSYSTEMS.length)) % RING_SUBSYSTEMS.length;
  const polarLabel = RING_SUBSYSTEMS[sectorIdx];

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - (r.left + r.width / 2);
    const dy = e.clientY - (r.top + r.height / 2);
    setPolarDeg((Math.atan2(dy, dx) * 180) / Math.PI);
  };

  const handleCoreClick = () => {
    setPingCount((p) => p + 1);
    void sessionAction(isSleeping ? "wake" : "sleep");
  };

  return (
    <div className="flex flex-col items-center justify-center">
      <div
        className={`hud-reactor ${hovered ? "hov" : ""}`}
        style={{
          width: compact ? 286 : 362,
          height: compact ? 286 : 362,
        }}
        role="button"
        tabIndex={0}
        aria-label={`JARVIS Core Reactor (${stateLabel}). Click to ${isSleeping ? "wake" : "sleep"}.`}
        onClick={handleCoreClick}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            handleCoreClick();
          }
        }}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onMouseMove={handleMouseMove}
      >
        {pingCount > 0 && <span key={pingCount} className="hud-ar-ping" />}

        <div
          className="hud-ar-ret"
          style={{ transform: `rotate(${polarDeg.toFixed(1)}deg)` }}
        />

        <svg viewBox="0 0 400 400" className="hud-reactor-svg">
          <defs>
            <radialGradient id={gradId} cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="var(--void)" stopOpacity="0.95" />
              <stop offset="62%" stopColor="var(--signal)" stopOpacity={snapshot.muted ? 0.14 : 0.25 + energy * 0.22} />
              <stop offset="100%" stopColor="var(--signal-hi)" stopOpacity="0.06" />
            </radialGradient>
            <path id={pathId} d="M 200,200 m -188,0 a 188,188 0 1,1 376,0 a 188,188 0 1,1 -376,0" />
          </defs>

          {/* 1. Outer orbital text ring */}
          <g className="hud-spin" style={{ transformOrigin: "200px 200px", animation: "ar-spin 120s linear infinite" }}>
            <circle cx="200" cy="200" r="186" fill="none" stroke="var(--line)" strokeWidth="0.9" />
            <text
              fill="var(--muted)"
              fontFamily="JetBrains Mono, monospace"
              fontSize="7.8"
              letterSpacing="0.26em"
            >
              <textPath href={`#${pathId}`}>
                JARVIS OS • GEMINI 4 LIVE • POLICY GUARD • LOCAL RAG • SYSTEM TELEMETRY •
              </textPath>
            </text>
          </g>

          {/* 2. 120-tick precision dial */}
          <g stroke="var(--signal-dim)">
            {Array.from({ length: 120 }).map((_, i) => {
              const a = (i * 3 * Math.PI) / 180;
              const r1 = i % 10 === 0 ? 168 : 172;
              const r2 = 176;
              return (
                <line
                  key={i}
                  x1={200 + Math.cos(a) * r1}
                  y1={200 + Math.sin(a) * r1}
                  x2={200 + Math.cos(a) * r2}
                  y2={200 + Math.sin(a) * r2}
                  strokeWidth={i % 10 === 0 ? 1.4 : 0.7}
                  opacity={i % 10 === 0 ? 0.9 : 0.5}
                />
              );
            })}
          </g>

          {/* 3. Thick 22px dual segmented outer arc */}
          <g
            className="hud-spin"
            style={{
              transformOrigin: "200px 200px",
              animation: "ar-spin 90s linear infinite",
              filter: "var(--glow)",
            }}
          >
            <circle
              cx="200"
              cy="200"
              r="148"
              fill="none"
              stroke={snapshot.muted ? "var(--alert)" : isSleeping ? "var(--signal-dim)" : "var(--signal)"}
              strokeWidth="20"
              strokeDasharray="190 55 120 40 240 60"
              opacity={0.28}
            />
            <circle
              cx="200"
              cy="200"
              r="148"
              fill="none"
              stroke={snapshot.muted ? "var(--alert)" : "var(--signal-hi)"}
              strokeWidth="2.2"
              strokeDasharray="190 55 120 40 240 60"
              opacity={0.85}
            />
          </g>

          {/* 4. Counter-rotating dashed orbit */}
          <g className="hud-spin" style={{ transformOrigin: "200px 200px", animation: "ar-spin 140s linear infinite reverse" }}>
            <circle
              cx="200"
              cy="200"
              r="124"
              fill="none"
              stroke="var(--second)"
              strokeWidth="1.3"
              strokeDasharray="8 6 2 6"
              opacity={0.75}
            />
          </g>

          {/* 5. Hairline inner guide */}
          <circle cx="200" cy="200" r="110" fill="none" stroke="var(--line)" strokeWidth="0.8" />

          {/* 6. Segmented notched telemetry ring */}
          <g className="hud-spin" style={{ transformOrigin: "200px 200px", animation: "ar-spin 60s linear infinite" }}>
            <circle
              cx="200"
              cy="200"
              r="98"
              fill="none"
              stroke="var(--signal)"
              strokeWidth="4.5"
              strokeDasharray="36 14 18 14"
              opacity={0.7}
            />
          </g>

          {/* 7. Glowing core sphere + audio-reactive outer stroke */}
          <g
            style={{
              transformOrigin: "200px 200px",
              transform: `scale(${scaleBoost.toFixed(3)})`,
              transition: "transform 80ms linear",
            }}
          >
            <circle cx="200" cy="200" r="80" fill={`url(#${gradId})`} />
            <circle
              cx="200"
              cy="200"
              r="80"
              fill="none"
              stroke={snapshot.muted ? "var(--alert)" : pendingCount > 0 ? "var(--warn)" : "var(--signal-hi)"}
              strokeWidth="1.8"
              style={{ filter: "var(--glow)" }}
            />
          </g>

          {/* 8. Innermost dotted ring */}
          <g className="hud-spin" style={{ transformOrigin: "200px 200px", animation: "ar-spin 30s linear infinite reverse" }}>
            <circle
              cx="200"
              cy="200"
              r="66"
              fill="none"
              stroke="var(--signal-dim)"
              strokeWidth="1.5"
              strokeDasharray="2 7"
            />
          </g>

          {/* 9. Hover crosshairs */}
          <g className="hud-ar-x" stroke="var(--signal-dim)" strokeWidth="0.8" strokeDasharray="3 4">
            <line x1="8" y1="200" x2="112" y2="200" />
            <line x1="288" y1="200" x2="392" y2="200" />
            <line x1="200" y1="8" x2="200" y2="112" />
            <line x1="200" y1="288" x2="200" y2="392" />
          </g>
        </svg>

        {/* Center text readout overlay */}
        <div className="hud-ar-o">
          <div className="hud-ar-top">{hovered ? polarLabel : topReadout}</div>
          <div className="hud-ar-val">{stateLabel}</div>
          <div
            className="hud-ar-sub"
            style={{ color: pendingCount > 0 ? "var(--warn)" : "var(--muted)" }}
          >
            {subReadout}
          </div>
        </div>
      </div>

      {onShowControls && (
        <div className="mt-2 flex flex-wrap items-center justify-center gap-1.5" data-interactive="true">
          <button
            type="button"
            className={`hud-btn ${snapshot.muted ? "danger" : ""}`}
            onClick={() => void sessionAction(snapshot.muted ? "unmute" : "mute")}
          >
            {snapshot.muted ? <MicOff className="h-3 w-3" /> : <Mic className="h-3 w-3" />}
            {snapshot.muted ? "UNMUTE" : "MUTE"}
          </button>
          <button
            type="button"
            className="hud-btn warn"
            onClick={() => void sessionAction("stop")}
          >
            <Square className="h-3 w-3" /> STOP
          </button>
          <button
            type="button"
            className={`hud-btn ${!snapshot.is_offline ? "primary" : ""}`}
            onClick={() => void sessionAction("online")}
          >
            CLOUD
          </button>
          <button
            type="button"
            className={`hud-btn ${snapshot.is_offline ? "primary" : ""}`}
            onClick={() => void sessionAction("offline")}
          >
            <Cpu className="h-3 w-3" /> OLLAMA
          </button>
          <button
            type="button"
            className="hud-btn"
            onClick={() => void reconnectBrain()}
            title="Reconnect Live Brain Engine"
          >
            <RefreshCw className="h-3 w-3" /> SYNC
          </button>
        </div>
      )}
    </div>
  );
};
