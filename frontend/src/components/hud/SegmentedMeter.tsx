import React from "react";

interface SegmentedMeterProps {
  label?: string;
  valueText?: string;
  subText?: string;
  percent: number;
  segments?: 24 | 30 | number;
  warnThreshold?: number;
  alertThreshold?: number;
}

export const SegmentedMeter: React.FC<SegmentedMeterProps> = ({
  label,
  valueText,
  subText,
  percent,
  segments = 24,
  warnThreshold = 80,
  alertThreshold = 92,
}) => {
  const pct = Math.max(0, Math.min(100, Number.isFinite(percent) ? percent : 0));
  const litCount = Math.round((pct / 100) * segments);
  const notchIdx = Math.floor(segments * 0.8);
  const toneClass = pct >= alertThreshold ? "is-alert" : pct >= warnThreshold ? "is-warn" : "";

  return (
    <div className="space-y-1.5">
      {(label || valueText) && (
        <div className="flex items-baseline justify-between gap-2">
          {label && (
            <span className="font-hud text-[10px] font-semibold tracking-[0.12em] uppercase text-[var(--text-sec)] truncate">
              {label}
            </span>
          )}
          {valueText && (
            <span
              className="font-data tabular text-[11px] font-medium shrink-0"
              style={{
                color:
                  pct >= alertThreshold
                    ? "var(--alert)"
                    : pct >= warnThreshold
                    ? "var(--warn)"
                    : "var(--signal)",
              }}
            >
              {valueText}
            </span>
          )}
        </div>
      )}

      <div
        className="seg-meter"
        role="meter"
        aria-label={label ?? "Metric"}
        aria-valuenow={Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        {Array.from({ length: segments }, (_, idx) => {
          const isOn = idx < litCount;
          const isNotch = idx === notchIdx;
          const cls = [
            "seg-tick",
            isOn ? "is-on" : "",
            isOn ? toneClass : "",
            isNotch ? "is-notch" : "",
          ]
            .filter(Boolean)
            .join(" ");
          return <span key={idx} className={cls} />;
        })}
      </div>

      {subText && (
        <div className="font-data text-[9.5px] tracking-[0.06em] text-[var(--muted)]">
          {subText}
        </div>
      )}
    </div>
  );
};
