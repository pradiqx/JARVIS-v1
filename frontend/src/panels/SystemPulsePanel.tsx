import React from "react";
import { EcgWaveform } from "../components/hud/EcgWaveform";
import { SegmentedMeter } from "../components/hud/SegmentedMeter";
import { useJarvis } from "../store";
import { useCountUp } from "../utils/hudFx";

export const SystemPulsePanel: React.FC = () => {
  const { snapshot, telemetry, audioIn, audioOut } = useJarvis();

  const cpuPct = Math.round(Math.max(0, Math.min(100, telemetry.cpu_percent)));
  const ramPct = Math.round(Math.max(0, Math.min(100, telemetry.ram_percent)));
  const diskEntries = Object.entries(telemetry.disks ?? {});
  const primaryDisk = diskEntries[0];
  const diskPct = primaryDisk ? Math.round(Math.max(0, Math.min(100, primaryDisk[1].percent_used))) : null;
  const hasBattery = telemetry.battery?.has_battery === true;
  const batPct = hasBattery ? Math.round(Math.max(0, Math.min(100, telemetry.battery.percent ?? 0))) : null;

  const animatedCpu = Math.round(useCountUp(cpuPct));
  const ecgIntensity = Math.max(cpuPct / 100, audioIn, audioOut, 0.22);

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between gap-3">
        <div>
          <div className="hud-lbl">CPU Load</div>
          <div className="flex items-baseline gap-1.5 mt-1">
            <span className="hud-kpi-lg">{animatedCpu}</span>
            <span className="font-data text-xs text-[var(--muted)]">%</span>
          </div>
        </div>
        <div className="flex-1 max-w-[170px]">
          <EcgWaveform intensity={ecgIntensity} height={34} />
        </div>
      </div>

      <div className="space-y-3">
        <SegmentedMeter
          label="CPU UTILIZATION"
          percent={cpuPct}
          segments={24}
          valueText={`${cpuPct}%`}
          subText={telemetry.cpu_cores > 0 ? `${telemetry.cpu_cores} logical cores` : undefined}
        />

        <SegmentedMeter
          label="MEMORY ALLOCATED"
          percent={ramPct}
          segments={24}
          valueText={`${ramPct}%`}
          subText={
            telemetry.ram_total_gb > 0
              ? `${telemetry.ram_used_gb.toFixed(1)} / ${telemetry.ram_total_gb.toFixed(1)} GB`
              : undefined
          }
        />

        {primaryDisk && diskPct !== null && (
          <SegmentedMeter
            label={`STORAGE (${primaryDisk[0].replace(/\\+$/, "")})`}
            percent={diskPct}
            segments={24}
            valueText={`${diskPct}%`}
            subText={`${primaryDisk[1].free_gb.toFixed(1)} GB free of ${primaryDisk[1].total_gb.toFixed(1)} GB`}
          />
        )}

        {hasBattery && batPct !== null && (
          <SegmentedMeter
            label="POWER CELL"
            percent={batPct}
            segments={24}
            valueText={`${batPct}%`}
            subText={telemetry.battery.plugged_in ? "External AC connected" : "Running on battery"}
          />
        )}
      </div>

      <div className="grid grid-cols-3 gap-2 border-t border-[var(--line)] pt-2.5 font-data text-[9.5px] tracking-[0.08em] uppercase">
        <div>
          <div className="text-[var(--muted)]">UPTIME</div>
          <div className="text-[var(--text)] mt-0.5 truncate">{telemetry.uptime || "--"}</div>
        </div>
        <div>
          <div className="text-[var(--muted)]">LATENCY</div>
          <div className="text-[var(--signal)] mt-0.5 tabular">
            {snapshot.ttfa_ms >= 0 ? `${snapshot.ttfa_ms} ms` : "--"}
          </div>
        </div>
        <div>
          <div className="text-[var(--muted)]">TOOLS</div>
          <div className="text-[var(--text)] mt-0.5 tabular">{snapshot.tools_count}</div>
        </div>
      </div>
    </div>
  );
};
