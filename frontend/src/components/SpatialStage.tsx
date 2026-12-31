import React, { useMemo, useRef, useState } from "react";
import { useJarvis } from "../store";
import type { SpatialPanelId, SpatialSlot } from "../types";
import { SPATIAL_PANEL_MAP } from "../utils/spatialPanels";
import { ActivityFeedPanel } from "../panels/ActivityFeedPanel";
import { HudSettingsPanel } from "../panels/HudSettingsPanel";
import { SchedulesGanttPanel } from "../panels/SchedulesGanttPanel";
import { SubsystemRosterPanel } from "../panels/SubsystemRosterPanel";
import { SystemPulsePanel } from "../panels/SystemPulsePanel";
import { ActivitySettingsView } from "../views/ActivitySettingsView";
import { ApprovalsView } from "../views/ApprovalsView";
import { CommandView } from "../views/CommandView";
import { SystemsView } from "../views/SystemsView";
import { TelemetryView } from "../views/TelemetryView";
import { ToolsStudioView } from "../views/ToolsStudioView";
import { WorkspaceView } from "../views/WorkspaceView";
import { ArcReactorCore } from "./ArcReactorCore";
import { HudPanel } from "./HudPanel";
import { LeaderLines } from "./LeaderLines";
import { HeroGreeting, LiveCaptionStrip } from "./LiveCaptionStrip";

function renderPanelContent(panelId: SpatialPanelId): React.ReactNode {
  switch (panelId) {
    case "chat":
      return <CommandView fixedSection="chat" />;
    case "workspace":
      return <WorkspaceView />;
    case "tools":
      return <ToolsStudioView />;
    case "approvals":
      return <ApprovalsView />;
    case "schedules":
      return <SchedulesGanttPanel />;
    case "activity":
      return <ActivityFeedPanel />;
    case "telemetry":
      return <TelemetryView section="activity" />;
    case "settings":
      return <HudSettingsPanel />;
    case "audio":
    case "pc":
    case "screen":
    case "extensions":
    case "apps":
      return <SystemsView />;
    case "system":
      return <SystemPulsePanel />;
    case "roster":
      return <SubsystemRosterPanel />;
    default:
      return <ActivitySettingsView />;
  }
}

export interface SpatialStageProps {
  /** Optional override map so Inches 7–9 plug in bespoke Stark HUD panels cleanly. */
  customRenderers?: Partial<Record<SpatialPanelId, () => React.ReactNode>>;
  /** Optional chip label override per panel. */
  customChips?: Partial<Record<SpatialPanelId, { text: string; tone?: "signal" | "warn" | "alert" | "ok" | "muted" }>>;
  /** Optional extra transient dock rendered beside the Reactor when real tool cards arrive. */
  transientSlot?: React.ReactNode;
}

export const SpatialStage: React.FC<SpatialStageProps> = ({
  customRenderers,
  customChips,
  transientSlot,
}) => {
  const { snapshot, openPanels, panelSlots, closePanel, swarmDockOpen, guiState } = useJarvis();
  const hasVisibleSwarm = swarmDockOpen && guiState.swarm_tasks.length > 0;
  const stageRef = useRef<HTMLDivElement | null>(null);
  const reactorRef = useRef<HTMLDivElement | null>(null);
  const [hoverPanelId, setHoverPanelId] = useState<string | null>(null);

  const pendingCount = snapshot.pending_confirmations?.length ?? 0;

  // Auto-summon Approvals into the bottom center slot whenever Tier-2/3 confirmation is pending.
  const effectivePanels = useMemo<SpatialPanelId[]>(() => {
    const list = [...openPanels];
    if (pendingCount > 0 && !list.includes("approvals")) {
      list.push("approvals");
    }
    return list;
  }, [openPanels, pendingCount]);

  const urgentIds = useMemo(
    () => (pendingCount > 0 ? ["approvals"] : []),
    [pendingCount]
  );

  const slotBuckets = useMemo(() => {
    const left: SpatialPanelId[] = [];
    const right: SpatialPanelId[] = [];
    const bottom: SpatialPanelId[] = [];
    for (const pid of effectivePanels) {
      const slot: SpatialSlot =
        pid === "approvals" && pendingCount > 0
          ? "bottom"
          : panelSlots[pid] ?? SPATIAL_PANEL_MAP[pid]?.defaultSlot ?? "right";
      if (slot === "left") left.push(pid);
      else if (slot === "bottom") bottom.push(pid);
      else right.push(pid);
    }
    return { left, right, bottom };
  }, [effectivePanels, panelSlots, pendingCount]);

  const isSolo = effectivePanels.length === 0;
  const layoutKey = `${effectivePanels.join(",")}|${Object.entries(panelSlots)
    .map(([k, v]) => `${k}:${v}`)
    .join(",")}|${pendingCount}`;

  const renderHudCard = (pid: SpatialPanelId, slot: "left" | "right" | "bottom") => {
    const meta = SPATIAL_PANEL_MAP[pid];
    const isUrgent = pid === "approvals" && pendingCount > 0;
    const chipMeta = isUrgent
      ? { text: `${pendingCount} PENDING`, tone: "warn" as const }
      : customChips?.[pid];
    const body = customRenderers?.[pid]?.() ?? renderPanelContent(pid);

    return (
      <HudPanel
        key={pid}
        panelId={pid}
        leaderLabel={meta?.leaderLabel ?? pid.toUpperCase()}
        slot={slot}
        title={meta?.label ?? pid.toUpperCase()}
        chip={chipMeta?.text}
        chipTone={chipMeta?.tone ?? "signal"}
        tone={isUrgent ? "warn" : "default"}
        onClose={isUrgent ? undefined : () => closePanel(pid)}
        onPanelHover={(hovering) => setHoverPanelId(hovering ? pid : null)}
        className={
          slot === "bottom"
            ? "max-h-[38vh] lg:max-h-[310px] w-full"
            : "max-h-[calc(44vh-36px)] lg:max-h-[330px] w-full"
        }
      >
        {body}
      </HudPanel>
    );
  };

  if (isSolo) {
    return (
      <div
        ref={stageRef}
        className="relative flex-1 flex flex-col items-center justify-center text-center min-h-[calc(100vh-110px)]"
        data-jarvis-id="hud-idle-stage"
        data-jarvis-label="Idle Arc Reactor cinema stage"
      >
        <HeroGreeting />
        <ArcReactorCore solo reactorRef={reactorRef} />
        <LiveCaptionStrip />
        {transientSlot}
      </div>
    );
  }

  return (
    <div
      ref={stageRef}
      className="relative flex-1 w-full max-w-[1680px] mx-auto py-2 flex flex-col gap-3"
      data-jarvis-id="hud-spatial-stage"
      data-jarvis-label="Spatial multi-panel holographic stage"
    >
      {/* Dynamic ResizeObserver SVG Elbow Leader Lines connecting panels to Arc Reactor */}
      <LeaderLines
        stageRef={stageRef}
        reactorRef={reactorRef}
        activeHoverId={hoverPanelId}
        layoutKey={`${layoutKey}|${hasVisibleSwarm}`}
        urgentIds={urgentIds}
      />

      {/* Main 3-Column Desktop Spatial Grid (single DOM mount; Approvals hoist first on mobile) */}
      <div className="relative z-10 grid grid-cols-1 lg:grid-cols-[minmax(300px,356px)_1fr_minmax(300px,356px)] gap-4 items-center flex-1 min-h-0">
        {/* Left Orbital Column */}
        <div className="flex flex-col gap-3 min-w-0 order-3 lg:order-1">
          {slotBuckets.left.map((pid) => renderHudCard(pid, "left"))}
        </div>

        {/* Center Arc Reactor Hub */}
        <div className="flex flex-col items-center justify-center text-center order-2 py-1">
          <HeroGreeting compact />
          <ArcReactorCore solo={false} reactorRef={reactorRef} />
          <LiveCaptionStrip />
          {transientSlot}
        </div>

        {/* Right Orbital Column */}
        <div className="flex flex-col gap-3 min-w-0 order-4 lg:order-3">
          {slotBuckets.right.map((pid) => renderHudCard(pid, "right"))}
        </div>

        {/* Bottom Wide Slot (hoisted above Reactor on mobile when approvals urgent, spans cleanly & avoids Swarm Dock on desktop) */}
        {slotBuckets.bottom.length > 0 && (
          <div
            className={`relative z-10 order-1 lg:order-4 lg:col-span-3 grid grid-cols-1 ${
              slotBuckets.bottom.length > 1
                ? "lg:grid-cols-2"
                : hasVisibleSwarm
                ? "lg:max-w-[900px] lg:ml-6 lg:mr-[368px] w-full"
                : "lg:max-w-[980px] lg:mx-auto w-full"
            } gap-3`}
          >
            {slotBuckets.bottom.map((pid) => renderHudCard(pid, "bottom"))}
          </div>
        )}
      </div>
    </div>
  );
};
