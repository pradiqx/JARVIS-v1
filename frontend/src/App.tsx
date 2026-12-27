import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  CalendarClock,
  CheckSquare,
  Cpu,
  LayoutGrid,
  Search,
  Shield,
  ShieldAlert,
  Terminal,
  X,
} from "lucide-react";
import { CommandPalette } from "./components/CommandPalette";
import { ConfirmationModal } from "./components/ConfirmationModal";
import { MiniOrbPip } from "./components/MiniOrbPip";
import { OnboardingModal } from "./components/OnboardingModal";
import { JarvisProvider, useJarvis } from "./store";
import type { StudioTheme, WorkspaceTabId } from "./types";
import { ApprovalsView } from "./views/ApprovalsView";
import { CommandView } from "./views/CommandView";
import { OverviewView } from "./views/OverviewView";
import { SchedulesView } from "./views/SchedulesView";
import { SystemsView } from "./views/SystemsView";
import { TelemetryView } from "./views/TelemetryView";

const NAV_TABS: Array<{
  id: WorkspaceTabId;
  label: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
}> = [
  { id: "overview", label: "OVERVIEW", icon: LayoutGrid },
  { id: "systems", label: "SYSTEMS", icon: Cpu },
  { id: "approvals", label: "APPROVALS", icon: CheckSquare },
  { id: "command", label: "COMMAND", icon: Terminal },
  { id: "schedules", label: "SCHEDULES", icon: CalendarClock },
  { id: "telemetry", label: "TELEMETRY", icon: BarChart3 },
];

const PALETTES: Array<{ id: StudioTheme; label: string; color: string }> = [
  { id: "cyan", label: "CYAN", color: "#3FD8F0" },
  { id: "blue", label: "BLUE", color: "#2E9BFF" },
  { id: "ember", label: "EMBER", color: "#F0A060" },
  { id: "ice", label: "ICE", color: "#D9E4EC" },
];

function useClockString(): { time: string; date: string } {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  const time = now.toLocaleTimeString([], { hour12: false });
  const day = now.toLocaleDateString("en-US", { weekday: "short" }).toUpperCase();
  const num = String(now.getDate()).padStart(2, "0");
  const mon = now.toLocaleDateString("en-US", { month: "short" }).toUpperCase();
  const yr = now.getFullYear();
  return { time, date: `${day} ${num} ${mon} ${yr}` };
}

const HudShell: React.FC = () => {
  const {
    activeTab,
    setActiveTab,
    snapshot,
    telemetry,
    wsStatus,
    setTheme,
    privacyActive,
    togglePrivacyMode,
    setCommandPaletteOpen,
    toasts,
    dismissToast,
    wipeKey,
  } = useJarvis();

  const [scale, setScale] = useState(1);
  const [isMobile, setIsMobile] = useState(() => window.innerWidth <= 768);
  const navRef = useRef<HTMLElement | null>(null);
  const btnRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [indStyle, setIndStyle] = useState<{ left: number; width: number }>({ left: 0, width: 0 });
  const clk = useClockString();

  useEffect(() => {
    const onResize = () => {
      const mobile = window.innerWidth <= 768;
      setIsMobile(mobile);
      if (!mobile) {
        const s = Math.min(window.innerWidth / 1440, window.innerHeight / 900);
        setScale(Math.max(0.45, s));
      }
    };
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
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

  useLayoutEffect(() => {
    const btn = btnRefs.current[activeTab];
    const navEl = navRef.current;
    if (btn && navEl) {
      setIndStyle({ left: btn.offsetLeft, width: btn.offsetWidth });
    }
  }, [activeTab, isMobile, snapshot.pending_confirmations?.length]);

  const pendingCount = snapshot.pending_confirmations?.length ?? 0;

  const renderActiveView = (mobileView: boolean) => {
    switch (activeTab) {
      case "overview":
        return <OverviewView mobile={mobileView} />;
      case "systems":
        return <SystemsView mobile={mobileView} />;
      case "approvals":
        return <ApprovalsView mobile={mobileView} />;
      case "command":
        return <CommandView mobile={mobileView} />;
      case "schedules":
        return <SchedulesView mobile={mobileView} />;
      case "telemetry":
        return <TelemetryView mobile={mobileView} />;
    }
  };

  return (
    <>
      {/* Desktop Scaled 1440x900 HUD Stage */}
      {!isMobile && (
        <div className="hud-stage">
          <div
            className="hud-desk hud-gridbg"
            style={{ transform: `scale(${scale})` }}
          >
            <div className="hud-spot" />
            {wipeKey > 0 && <div key={wipeKey} className="hud-wipe" />}

            {/* Topbar (60px) */}
            <header className="hud-topbar">
              <div className="hud-brand">
                <span className="hud-brand-title">JARVIS OS</span>
                <span className="hud-brand-sub">
                  <span className="hud-dot-pulse" />
                  {snapshot.is_offline
                    ? "LOCAL OLLAMA"
                    : `${snapshot.tools_count} TOOLS · ${wsStatus.toUpperCase()}`}
                </span>
              </div>

              <nav ref={navRef} className="hud-nav" aria-label="Primary HUD Navigation">
                {NAV_TABS.map((t) => {
                  const Icon = t.icon;
                  const active = activeTab === t.id;
                  return (
                    <button
                      key={t.id}
                      ref={(el) => {
                        btnRefs.current[t.id] = el;
                      }}
                      type="button"
                      title={t.label}
                      onClick={() => setActiveTab(t.id)}
                      className={`hud-nv ${active ? "on" : ""}`}
                    >
                      <Icon className="h-3.5 w-3.5" strokeWidth={1.35} />
                      <span>{t.label}</span>
                      {t.id === "approvals" && pendingCount > 0 && (
                        <span className="hud-badge">{pendingCount}</span>
                      )}
                    </button>
                  );
                })}
                <div className="hud-nv-ind" style={{ left: indStyle.left, width: indStyle.width }} />
              </nav>

              <div className="hud-tbr">
                <div className="hud-pal" role="group" aria-label="HUD Palette Selector">
                  {PALETTES.map((p) => {
                    const active = snapshot.theme === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        aria-pressed={active}
                        onClick={() => void setTheme(p.id)}
                        className={`hud-pc ${active ? "on" : ""}`}
                      >
                        <span className="hud-pc-swatch" style={{ background: p.color }} />
                        {p.label}
                      </button>
                    );
                  })}
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setCommandPaletteOpen(true)}
                    title="Quick Search (Ctrl+K)"
                    className="hud-btn"
                  >
                    <Search className="h-3 w-3" /> K
                  </button>
                  <MiniOrbPip />
                  <button
                    type="button"
                    onClick={() => void togglePrivacyMode()}
                    title="Toggle Privacy Mode"
                    className={`hud-btn ${privacyActive ? "danger" : ""}`}
                  >
                    {privacyActive ? (
                      <ShieldAlert className="h-3 w-3" />
                    ) : (
                      <Shield className="h-3 w-3" />
                    )}
                    {privacyActive ? "PRIVACY" : "SAFE"}
                  </button>
                </div>

                <div className="hud-clk">
                  <div className="hud-clk-time">{clk.time}</div>
                  <div className="hud-clk-date">{clk.date}</div>
                </div>
              </div>
            </header>

            {/* Active HUD Page inside 1440x900 Stage */}
            <main className="relative h-full w-full">{renderActiveView(false)}</main>

            {/* Bottom L-Brackets & Status Rails */}
            <i className="hud-fcl bl" />
            <i className="hud-fcl br" />
            <footer className="hud-foot l">
              <span>{activeTab.toUpperCase()}</span>
              <span>UPTIME {telemetry.uptime}</span>
            </footer>
            <footer className="hud-foot r">
              <span>{snapshot.tools_count} TOOLS · {snapshot.mcp_connected} MCP</span>
              <span>LOCAL NODE</span>
            </footer>
          </div>
        </div>
      )}

      {/* Mobile Stacked View (<=768px) */}
      {isMobile && (
        <div className="hud-mob relative">
          <i className="hud-fcl tl" />
          <i className="hud-fcl tr" />
          {wipeKey > 0 && <div key={wipeKey} className="hud-wipe" />}

          <header className="mb-3 flex items-center justify-between border-b border-[var(--line)] pb-2.5">
            <div>
              <div className="hud-brand-title">JARVIS OS</div>
              <div className="font-mono text-[9.5px] text-[var(--signal)]">
                <Activity className="mr-1 inline h-3 w-3" />
                VOICE READY · {clk.time}
              </div>
            </div>
            <div className="flex gap-1.5">
              <button
                type="button"
                className="hud-btn"
                onClick={() => setCommandPaletteOpen(true)}
              >
                <Search className="h-3 w-3" />
              </button>
              <button
                type="button"
                className={`hud-btn ${privacyActive ? "danger" : ""}`}
                onClick={() => void togglePrivacyMode()}
              >
                <Shield className="h-3 w-3" />
              </button>
            </div>
          </header>

          {/* 4-column Palette Switcher */}
          <div className="mb-2 grid grid-cols-4 gap-1">
            {PALETTES.map((p) => (
              <button
                key={p.id}
                type="button"
                aria-pressed={snapshot.theme === p.id}
                onClick={() => void setTheme(p.id)}
                className={`hud-pc justify-center py-2 ${snapshot.theme === p.id ? "on" : ""}`}
              >
                <span className="hud-pc-swatch" style={{ background: p.color }} />
                {p.label}
              </button>
            ))}
          </div>

          {/* Scrollable Tab Strip */}
          <div className="mb-3 flex gap-1 overflow-x-auto border-b border-[var(--line)] pb-2">
            {NAV_TABS.map((t) => {
              const Icon = t.icon;
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`hud-btn shrink-0 ${active ? "primary" : ""}`}
                >
                  <Icon className="h-3 w-3" /> {t.label}
                  {t.id === "approvals" && pendingCount > 0 && ` (${pendingCount})`}
                </button>
              );
            })}
          </div>

          <main>{renderActiveView(true)}</main>

          <footer className="mt-4 flex justify-between border-t border-[var(--line)] pt-2 font-mono text-[9.5px] text-[var(--muted)]">
            <span>{activeTab.toUpperCase()}</span>
            <span>UPTIME {telemetry.uptime} • LOCAL NODE</span>
          </footer>
        </div>
      )}

      {/* HUD Overlays & Safety Modals */}
      {activeTab !== "approvals" && <ConfirmationModal />}
      <OnboardingModal />
      <CommandPalette />

      {/* Toast Stack */}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-1.5" aria-live="polite">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className="flex items-center gap-2 border px-3 py-2 font-mono text-xs"
            style={{
              background: "var(--glass)",
              borderColor:
                toast.level === "error"
                  ? "var(--alert)"
                  : toast.level === "warning"
                  ? "var(--warn)"
                  : "var(--signal)",
              color: "var(--text)",
            }}
          >
            <span>{toast.message}</span>
            <button type="button" onClick={() => dismissToast(toast.id)}>
              <X className="h-3 w-3 text-[var(--muted)]" />
            </button>
          </div>
        ))}
      </div>
    </>
  );
};

export default function App() {
  return (
    <JarvisProvider>
      <HudShell />
    </JarvisProvider>
  );
}
