import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { AuditRow } from "../types";
import { TypingCursor } from "../utils/hudFx";

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(11, 19) || "--:--:--";
  return d.toLocaleTimeString([], { hour12: false });
}

export const ActivityFeedPanel: React.FC = () => {
  const { lastEventCounter } = useJarvis();
  const [rows, setRows] = useState<AuditRow[]>([]);

  const load = useCallback(async () => {
    try {
      const res = await api<{ entries: AuditRow[] }>("/api/audit?limit=12");
      setRows(res.entries ?? []);
    } catch {
      /* keep previous rows on transient error */
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, lastEventCounter]);

  if (rows.length === 0) {
    return (
      <div className="py-6 text-center font-data text-[10.5px] tracking-[0.1em] uppercase text-[var(--muted)]">
        NO RECORDED EVENTS YET
      </div>
    );
  }

  return (
    <div className="space-y-1.5 font-data text-[11px]">
      {rows.map((entry, idx) => {
        const dec = (entry.decision || "").toLowerCase();
        const isAlert = dec.includes("deny") || dec.includes("block") || entry.outcome === "error";
        const isConfirm = entry.risk_tier === "confirm" || entry.risk_tier === "restricted";
        return (
          <div
            key={entry.id}
            className="flex items-start gap-2.5 border-b border-[color-mix(in_srgb,var(--line)_45%,transparent)] pb-1.5 last:border-b-0"
          >
            <span className="tabular text-[9.5px] text-[var(--muted)] shrink-0 pt-[1px]">
              {formatTime(entry.timestamp)}
            </span>
            <span
              className="uppercase tracking-[0.08em] text-[9.5px] shrink-0 pt-[1px] font-medium"
              style={{
                color: isAlert
                  ? "var(--alert)"
                  : isConfirm
                  ? "var(--warn)"
                  : "var(--signal)",
              }}
            >
              {entry.tool_name}
            </span>
            <span
              className="min-w-0 flex-1 truncate font-sans text-[12px]"
              style={{
                color: isAlert ? "var(--alert)" : isConfirm ? "var(--warn)" : "var(--text-sec)",
              }}
            >
              {entry.decision}
              {entry.duration_ms > 0 ? ` · ${entry.duration_ms}ms` : ""}
              {idx === 0 && (
                <>
                  {" "}
                  <TypingCursor />
                </>
              )}
            </span>
          </div>
        );
      })}
    </div>
  );
};
