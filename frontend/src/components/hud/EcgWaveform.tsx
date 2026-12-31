import React from "react";

interface EcgWaveformProps {
  /** Normalized load or audio intensity 0..1 */
  intensity?: number;
  color?: string;
  height?: number;
}

export const EcgWaveform: React.FC<EcgWaveformProps> = ({
  intensity = 0.25,
  color = "var(--signal)",
  height = 36,
}) => {
  const amp = Math.max(0.25, Math.min(1, intensity));
  const peak = Math.round(6 + amp * 12);
  const dip = Math.round(24 + amp * 9);
  const mid = 20;

  // Seamless 200px repeating segment duplicated twice so CSS translateX(-200px) loops cleanly.
  const unit = `M0,${mid} L46,${mid} L54,${mid - 3} L60,${mid} L68,${mid} L74,${mid + 5} L82,${mid - peak} L90,${dip} L97,${mid} L124,${mid} L132,${mid - 4} L140,${mid} L200,${mid}`;
  const shiftUnit = `M200,${mid} L246,${mid} L254,${mid - 3} L260,${mid} L268,${mid} L274,${mid + 5} L282,${mid - peak} L290,${dip} L297,${mid} L324,${mid} L332,${mid - 4} L340,${mid} L400,${mid}`;

  return (
    <div
      className="relative w-full overflow-hidden"
      style={{ height }}
      aria-hidden="true"
    >
      <svg
        width="400"
        height="40"
        viewBox="0 0 400 40"
        preserveAspectRatio="none"
        className="h-full max-w-none"
        style={{
          width: "200%",
          animation: "hp-ecg 1.8s linear infinite",
          filter: "var(--glow)",
        }}
      >
        <path
          d={`${unit} ${shiftUnit}`}
          fill="none"
          stroke={color}
          strokeWidth="1.25"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </div>
  );
};
