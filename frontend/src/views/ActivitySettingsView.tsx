import React from "react";
import { useJarvis } from "../store";
import type { ActivitySectionId } from "../types";
import { ApprovalsView } from "./ApprovalsView";
import { SchedulesView } from "./SchedulesView";
import { TelemetryView } from "./TelemetryView";

interface ActivitySettingsViewProps {
  mobile?: boolean;
}

const SECTIONS: Array<{ id: ActivitySectionId; label: string }> = [
  { id: "approvals", label: "Approvals" },
  { id: "schedules", label: "Schedules" },
  { id: "activity", label: "Activity" },
  { id: "settings", label: "Settings" },
];

export const ActivitySettingsView: React.FC<ActivitySettingsViewProps> = ({ mobile = false }) => {
  const { activitySection, setActivitySection, snapshot } = useJarvis();
  const pendingCount = snapshot.pending_confirmations?.length ?? 0;

  return (
    <div className="space-y-4">
      <div className="tab-bar inline-flex flex-wrap gap-1" role="tablist" aria-label="Activity and settings sections">
        {SECTIONS.map((sec) => {
          const active = activitySection === sec.id;
          return (
            <button
              key={sec.id}
              type="button"
              role="tab"
              data-jarvis-id={`act-tab-${sec.id}`}
              data-jarvis-label={sec.label}
              aria-selected={active}
              onClick={() => setActivitySection(sec.id)}
              className={`tab-item inline-flex items-center gap-1.5 ${active ? "active" : ""}`}
            >
              <span>{sec.label}</span>
              {sec.id === "approvals" && pendingCount > 0 && (
                <span className="badge warn tabular">{pendingCount}</span>
              )}
            </button>
          );
        })}
      </div>

      {activitySection === "approvals" && <ApprovalsView mobile={mobile} />}
      {activitySection === "schedules" && <SchedulesView mobile={mobile} />}
      {activitySection === "activity" && <TelemetryView mobile={mobile} section="activity" />}
      {activitySection === "settings" && <TelemetryView mobile={mobile} section="settings" />}
    </div>
  );
};
