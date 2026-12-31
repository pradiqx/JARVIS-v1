import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AlertItem } from "../types";
import { SchedulesView } from "../views/SchedulesView";

interface WorkflowRunRow {
  id: string;
  workflow_name: string;
  status: string;
  summary: string;
  started_at_local?: string;
}

interface WorkflowRow {
  id: string;
  name: string;
  enabled: boolean;
  trigger_type: string;
}

function hourFractionFromIso(iso?: string): number | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.getHours() + d.getMinutes() / 60;
}

export const SchedulesGanttPanel: React.FC = () => {
  const { lastEventCounter } = useJarvis();
  const [runs, setRuns] = useState<WorkflowRunRow[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowRow[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [nowPct, setNowPct] = useState(() => {
    const n = new Date();
    return ((n.getHours() + n.getMinutes() / 60) / 24) * 100;
  });

  const load = useCallback(async () => {
    try {
      const [wf, prod] = await Promise.all([
        api<{ workflows: WorkflowRow[]; runs: WorkflowRunRow[] }>("/api/workflows"),
        api<{ alerts: AlertItem[] }>("/api/productivity"),
      ]);
      setWorkflows(wf.workflows ?? []);
      setRuns(wf.runs ?? []);
      setAlerts(prod.alerts ?? []);
    } catch {
      /* ignore transient fetch failure */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, lastEventCounter]);

  useEffect(() => {
    const id = window.setInterval(() => {
      const n = new Date();
      setNowPct(((n.getHours() + n.getMinutes() / 60) / 24) * 100);
    }, 60000);
    return () => window.clearInterval(id);
  }, []);

  const lanes = Array.from(
    new Set([
      ...workflows.slice(0, 6).map((w) => w.name),
      ...alerts.slice(0, 4).map((a) => a.title || a.kind.toUpperCase()),
      ...runs.slice(0, 6).map((r) => r.workflow_name),
    ])
  ).slice(0, 7);

  const nowLabel = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });

  return (
    <div className="space-y-4">
      {/* Real 24h Gantt Timeline with NOW playhead */}
      {lanes.length > 0 && (
        <div className="border border-[var(--line)] bg-[var(--void)] p-3 space-y-2">
          <div className="flex items-center justify-between">
            <span className="hud-lbl">24H Execution Timeline</span>
            <span className="badge tabular">NOW {nowLabel}</span>
          </div>

          {/* Hour tick axis */}
          <div className="grid grid-cols-[110px_1fr] items-center gap-2 font-data text-[9px] text-[var(--muted)]">
            <span />
            <div className="flex justify-between">
              {["00:00", "06:00", "12:00", "18:00", "23:59"].map((t) => (
                <span key={t}>{t}</span>
              ))}
            </div>
          </div>

          <div className="relative space-y-1.5">
            {lanes.map((lane) => {
              const laneRuns = runs.filter((r) => r.workflow_name === lane);
              const laneAlerts = alerts.filter(
                (a) => (a.title || a.kind.toUpperCase()) === lane
              );
              return (
                <div
                  key={lane}
                  className="grid grid-cols-[110px_1fr] items-center gap-2"
                >
                  <span className="truncate font-hud text-[9.5px] tracking-[0.08em] uppercase text-[var(--text-sec)]">
                    {lane}
                  </span>
                  <div className="relative h-5 border-b border-[color-mix(in_srgb,var(--line)_55%,transparent)] bg-[color-mix(in_srgb,var(--grid)_45%,transparent)]">
                    {/* Past / completed workflow run blocks (filled) */}
                    {laneRuns.map((run) => {
                      const hr = hourFractionFromIso(run.started_at_local);
                      if (hr === null) return null;
                      const left = Math.max(0, Math.min(96, (hr / 24) * 100));
                      const failed = run.status === "failed" || run.status === "error";
                      return (
                        <span
                          key={run.id}
                          title={`${run.workflow_name}: ${run.status}`}
                          className="absolute top-1 h-3"
                          style={{
                            left: `${left}%`,
                            width: "3.2%",
                            minWidth: "6px",
                            backgroundColor: failed ? "var(--warn)" : "var(--signal)",
                          }}
                        />
                      );
                    })}

                    {/* Upcoming scheduled alerts/timers (hollow outline blocks) */}
                    {laneAlerts.map((alert) => {
                      const hr = hourFractionFromIso(alert.trigger_at_utc);
                      if (hr === null) return null;
                      const left = Math.max(0, Math.min(96, (hr / 24) * 100));
                      return (
                        <span
                          key={alert.id}
                          title={`${alert.title} (${alert.trigger_at_local})`}
                          className="absolute top-1 h-3 border"
                          style={{
                            left: `${left}%`,
                            width: "3.2%",
                            minWidth: "6px",
                            borderColor: "var(--signal-hi)",
                            backgroundColor: "transparent",
                          }}
                        />
                      );
                    })}
                  </div>
                </div>
              );
            })}

            {/* Glowing vertical NOW playhead line */}
            <div
              className="pointer-events-none absolute top-0 bottom-0 left-[118px] right-0"
              aria-hidden="true"
            >
              <div
                className="absolute top-0 bottom-0 w-[1.5px]"
                style={{
                  left: `${nowPct}%`,
                  backgroundColor: "var(--signal-hi)",
                  boxShadow: "0 0 8px var(--signal)",
                }}
              />
            </div>
          </div>
        </div>
      )}

      {/* Real Schedules & File Browser View */}
      <SchedulesView />
    </div>
  );
};
