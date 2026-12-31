import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import { CommandPalette } from "./components/CommandPalette";
import { ConfirmationModal } from "./components/ConfirmationModal";
import { GuiAutonomousLayer } from "./components/GuiAutonomousLayer";
import { OnboardingModal } from "./components/OnboardingModal";
import { SpatialStage } from "./components/SpatialStage";
import { TransientResultDock } from "./components/TransientResultDock";
import { JarvisProvider, useJarvis } from "./store";
import { BootWipe } from "./utils/hudFx";
import { hudSfx } from "./utils/hudSfx";

function useLiveClock(): { time: string; dateLine: string } {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  const hh = String(now.getHours()).padStart(2, "0");
  const mm = String(now.getMinutes()).padStart(2, "0");
  const ss = String(now.getSeconds()).padStart(2, "0");
  const weekday = now.toLocaleDateString("en-US", { weekday: "short" }).toUpperCase();
  const day = String(now.getDate()).padStart(2, "0");
  const month = now.toLocaleDateString("en-US", { month: "short" }).toUpperCase();
  const year = now.getFullYear();
  return { time: `${hh}:${mm}:${ss}`, dateLine: `${weekday} ${day} ${month} ${year}` };
}

function getStateLabel(
  rawState: string,
  isOffline: boolean,
  wsStatus: "connecting" | "live" | "reconnecting"
): string {
  if (wsStatus === "reconnecting") return "RECONNECTING";
  if (isOffline) return "OFFLINE";
  switch (rawState) {
    case "listening":
      return "LISTENING";
    case "speaking":
      return "SPEAKING";
    case "thinking":
      return "THINKING";
    case "sleeping":
    case "warm_standby":
      return "STANDBY";
    default:
      return rawState ? rawState.replace(/_/g, " ").toUpperCase() : "STANDBY";
  }
}

const AppShell: React.FC = () => {
  const {
    loaded,
    snapshot,
    telemetry,
    wsStatus,
    setCommandPaletteOpen,
    guiState,
    openPanels,
    toasts,
    dismissToast,
  } = useJarvis();

  const clock = useLiveClock();
  const pendingCount = snapshot.pending_confirmations?.length ?? 0;
  const stateLabel = loaded
    ? getStateLabel(snapshot.state, snapshot.is_offline, wsStatus)
    : wsStatus === "reconnecting"
    ? "RECONNECTING"
    : "INITIALIZING";

  const hasUptime = Boolean(telemetry.uptime && telemetry.uptime !== "--");
  const modeLabel = snapshot.is_offline ? "LOCAL NODE" : loaded ? "CLOUD LINK" : "";

  useEffect(() => {
    hudSfx.bootLock();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setCommandPaletteOpen]);

  const hideModal = openPanels.includes("approvals") || pendingCount > 0;

  return (
    <div className="relative min-h-screen flex flex-col bg-[var(--void)] text-[var(--text)]">
      {/* Blueprint grid + soft central ambient radial glow */}
      <BootWipe />
      <div className="hud-grid-bg" aria-hidden="true" />
      <div className={`hud-spot ${pendingCount > 0 ? "is-alert" : ""}`} aria-hidden="true" />

      {/* Outer HUD viewport corner frame ticks */}
      <div className="fc-l tl" aria-hidden="true" />
      <div className="fc-l tr" aria-hidden="true" />
      <div className="fc-l bl" aria-hidden="true" />
      <div className="fc-l br" aria-hidden="true" />

      {/* Ultra-minimal tabless hairline topbar */}
      <header className="fixed top-0 left-0 right-0 z-30 h-14 border-b border-[var(--line)] bg-[color-mix(in_srgb,var(--void)_84%,transparent)] backdrop-blur-sm">
        <div className="flex h-full w-full items-center justify-between gap-4 px-6 sm:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <span className="status-dot" aria-hidden="true" />
            <div className="flex items-baseline gap-3">
              <span className="font-hud text-[13px] font-semibold tracking-[0.22em] text-[var(--text)]">
                J.A.R.V.I.S.
              </span>
              <span
                className={`font-data text-[10px] tracking-[0.14em] whitespace-nowrap ${
                  pendingCount > 0
                    ? "text-[var(--warn)]"
                    : snapshot.is_offline
                    ? "text-[var(--alert)]"
                    : "text-[var(--signal)]"
                }`}
              >
                {pendingCount > 0 ? (
                  <>
                    <span className="hidden sm:inline">ACTION REQUIRED ({pendingCount})</span>
                    <span className="sm:hidden">{pendingCount} PENDING</span>
                  </>
                ) : (
                  stateLabel
                )}
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-4">
            {guiState.paused && (
              <span
                className="badge warn"
                data-jarvis-id="badge-gui-paused"
                data-jarvis-label="GUI control paused"
              >
                GUI PAUSED
              </span>
            )}
            <div className="text-right leading-tight">
              <div className="font-data tabular text-[15px] font-medium tracking-[0.06em] text-[var(--text)]">
                {clock.time}
              </div>
              <div className="font-data text-[9px] tracking-[0.14em] text-[var(--muted)]">
                {clock.dateLine}
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* Main Spatial Multi-Panel Holographic Stage */}
      <main className="relative z-10 flex-1 w-full pt-14 pb-9 px-4 sm:px-8 flex flex-col min-w-0">
        <SpatialStage transientSlot={<TransientResultDock />} />
      </main>

      {/* Bottom real-data hairline readout rails inside outer corner frame ticks */}
      <footer
        className="fixed bottom-0 left-0 right-0 z-20 h-7 pointer-events-none flex items-center justify-between px-10 sm:px-11 font-data text-[9px] tracking-[0.14em] uppercase text-[var(--muted)]"
        aria-hidden="true"
      >
        <div className="flex items-center gap-4">
          <span>{openPanels.length > 0 ? `${openPanels.length} ACTIVE` : "STANDBY"}</span>
          {hasUptime && <span>UPTIME {telemetry.uptime}</span>}
        </div>
        <div className="flex items-center gap-4">
          {snapshot.tools_count > 0 && <span>{snapshot.tools_count} TOOLS</span>}
          {modeLabel && <span>{modeLabel}</span>}
        </div>
      </footer>

      <CommandPalette />
      {!hideModal && <ConfirmationModal />}
      <OnboardingModal />
      <GuiAutonomousLayer />

      {/* Chamfered Toast Notifications */}
      {toasts.length > 0 && (
        <div
          className="fixed bottom-9 right-6 z-50 flex flex-col gap-2 max-w-sm"
          role="status"
          aria-live="polite"
        >
          {toasts.map((t) => {
            const borderColor =
              t.level === "error"
                ? "var(--alert)"
                : t.level === "warning"
                ? "var(--warn)"
                : t.level === "success"
                ? "var(--second)"
                : "var(--signal)";
            return (
              <div
                key={t.id}
                className="flex items-start justify-between gap-3 border bg-[color-mix(in_srgb,var(--glass)_96%,transparent)] backdrop-blur-sm px-3.5 py-2.5 text-xs text-[var(--text)]"
                style={{
                  borderColor,
                  clipPath:
                    "polygon(0 0, calc(100% - 8px) 0, 100% 8px, 100% 100%, 8px 100%, 0 calc(100% - 8px))",
                }}
              >
                <span className="break-words leading-relaxed">{t.message}</span>
                <button
                  type="button"
                  onClick={() => dismissToast(t.id)}
                  aria-label="Dismiss notification"
                  className="text-[var(--muted)] hover:text-[var(--text)] shrink-0"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export function App() {
  return (
    <JarvisProvider>
      <AppShell />
    </JarvisProvider>
  );
}

export default App;
