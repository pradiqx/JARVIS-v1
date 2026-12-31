import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  Cpu,
  Layers,
  Lock,
  Mic,
  MicOff,
  Pause,
  Play,
  Power,
  Radar,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Volume2,
  VolumeX,
  Wrench,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { ToolCatalogEntry } from "../types";
import { HUD_PALETTES, SPATIAL_PANELS } from "../utils/spatialPanels";

interface PaletteItem {
  id: string;
  title: string;
  subtitle?: string;
  searchText?: string;
  category: string;
  swatch?: string;
  activeTag?: string;
  icon: React.ReactNode;
  run: () => void | Promise<void>;
}

export const CommandPalette: React.FC = () => {
  const {
    commandPaletteOpen,
    setCommandPaletteOpen,
    openPanels,
    togglePanel,
    clearStage,
    snapshot,
    setTheme,
    hudSfxEnabled,
    setHudSfxEnabled,
    guiState,
    guiAction,
    swarmDockOpen,
    setSwarmDockOpen,
    triggerRollCall,
    sessionAction,
    reconnectBrain,
    togglePrivacyMode,
    privacyActive,
    setReducedMotion,
    setOnboardingOpen,
    pushToast,
  } = useJarvis();

  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [tools, setTools] = useState<ToolCatalogEntry[]>([]);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!commandPaletteOpen) {
      setQuery("");
      setSelectedIndex(0);
      return;
    }
    window.setTimeout(() => inputRef.current?.focus(), 24);
    api<{ tools: ToolCatalogEntry[] }>("/api/tools")
      .then((res) => setTools(res.tools ?? []))
      .catch(() => {});
  }, [commandPaletteOpen]);

  const panelItems: PaletteItem[] = useMemo(
    () =>
      SPATIAL_PANELS.map((p) => {
        const isOpen = openPanels.includes(p.id);
        return {
          id: `panel-${p.id}`,
          title: isOpen ? `Close ${p.label}` : `Summon ${p.label}`,
          subtitle: `${p.defaultSlot.toUpperCase()} SLOT · ${p.category}`,
          searchText: p.keywords,
          category: p.category,
          activeTag: isOpen ? "OPEN" : undefined,
          icon: <Layers className="h-3.5 w-3.5 text-[var(--signal)]" />,
          run: () => togglePanel(p.id, p.defaultSlot),
        };
      }),
    [openPanels, togglePanel]
  );

  const paletteItems: PaletteItem[] = useMemo(
    () =>
      HUD_PALETTES.map((pal) => ({
        id: `palette-${pal.id}`,
        title: `Palette — ${pal.label}`,
        subtitle: pal.note,
        category: "HUD",
        swatch: pal.swatch,
        activeTag: snapshot.theme === pal.id ? "ACTIVE" : undefined,
        icon: (
          <span
            className="block h-3 w-3"
            style={{ backgroundColor: pal.swatch }}
            aria-hidden="true"
          />
        ),
        run: () => setTheme(pal.id),
      })),
    [setTheme, snapshot.theme]
  );

  const actionItems: PaletteItem[] = useMemo(() => {
    const isSleeping = snapshot.state === "sleeping" || snapshot.state === "warm_standby";
    return [
      {
        id: "act-clear-stage",
        title: "Clear Stage (Back to Arc Reactor)",
        subtitle: "Close all summoned spatial panels",
        category: "Stage",
        icon: <XCircle className="h-3.5 w-3.5 text-[var(--signal)]" />,
        run: () => clearStage(),
      },
      {
        id: "act-roll-call",
        title: "Subsystem Roll Call",
        subtitle: "Ping core & inspect all live subsystems",
        category: "Stage",
        icon: <Radar className="h-3.5 w-3.5 text-[var(--signal-hi)]" />,
        run: () => triggerRollCall(),
      },
      {
        id: "act-swarm-dock",
        title: swarmDockOpen ? "Hide Swarm Dock" : "Show Swarm Dock",
        subtitle: `${guiState.swarm_tasks.length} task(s)`,
        category: "Stage",
        icon: <Activity className="h-3.5 w-3.5 text-[var(--signal)]" />,
        run: () => setSwarmDockOpen(!swarmDockOpen),
      },
      {
        id: "act-reset-layout",
        title: "Reset Layout & Widgets",
        subtitle: "Restore default stage geometry",
        category: "Stage",
        icon: <RotateCcw className="h-3.5 w-3.5 text-[var(--warn)]" />,
        run: () => void guiAction("reset_layout"),
      },
      {
        id: "act-gui-pause",
        title: guiState.paused ? "Resume AI GUI Control" : "Pause AI GUI Control",
        subtitle: guiState.paused ? "Currently paused by user" : "Allow JARVIS autonomous control",
        category: "Security",
        activeTag: guiState.paused ? "PAUSED" : undefined,
        icon: guiState.paused ? (
          <Play className="h-3.5 w-3.5 text-[var(--second)]" />
        ) : (
          <Pause className="h-3.5 w-3.5 text-[var(--warn)]" />
        ),
        run: () => void guiAction("set_paused", { paused: !guiState.paused }),
      },
      {
        id: "act-sfx",
        title: hudSfxEnabled ? "Mute HUD SFX" : "Enable HUD SFX",
        subtitle: "Synthesized Stark Web Audio micro-chimes",
        searchText: "sfx sound effects audio chime mute unmute volume beep ping",
        category: "HUD",
        activeTag: hudSfxEnabled ? "ON" : "OFF",
        icon: hudSfxEnabled ? (
          <Volume2 className="h-3.5 w-3.5 text-[var(--signal)]" />
        ) : (
          <VolumeX className="h-3.5 w-3.5 text-[var(--muted)]" />
        ),
        run: () => setHudSfxEnabled(!hudSfxEnabled),
      },
      {
        id: "act-listen",
        title: isSleeping ? "Wake JARVIS" : "Sleep JARVIS",
        category: "Control",
        icon: <Power className="h-3.5 w-3.5 text-[var(--second)]" />,
        run: () => sessionAction(isSleeping ? "wake" : "sleep"),
      },
      {
        id: "act-mute",
        title: snapshot.muted ? "Unmute Microphone" : "Mute Microphone",
        category: "Control",
        icon: snapshot.muted ? (
          <Mic className="h-3.5 w-3.5 text-[var(--second)]" />
        ) : (
          <MicOff className="h-3.5 w-3.5 text-[var(--warn)]" />
        ),
        run: () => sessionAction(snapshot.muted ? "unmute" : "mute"),
      },
      {
        id: "act-privacy",
        title: privacyActive ? "Disable Privacy Lock" : "Enable Privacy Lock",
        category: "Security",
        activeTag: privacyActive ? "LOCKED" : undefined,
        icon: <Lock className="h-3.5 w-3.5 text-[var(--alert)]" />,
        run: () => togglePrivacyMode(),
      },
      {
        id: "act-offline",
        title: snapshot.is_offline ? "Switch to Cloud (Online)" : "Switch to Local (Offline)",
        category: "Control",
        icon: <Cpu className="h-3.5 w-3.5 text-[var(--signal)]" />,
        run: () => sessionAction(snapshot.is_offline ? "online" : "offline"),
      },
      {
        id: "act-reconnect",
        title: "Reconnect Brain Session",
        category: "Control",
        icon: <RefreshCw className="h-3.5 w-3.5 text-[var(--signal)]" />,
        run: () => reconnectBrain(),
      },
      {
        id: "act-motion",
        title: snapshot.reduced_motion ? "Enable Full HUD Motion" : "Enable Reduced Motion",
        category: "HUD",
        icon: <Sparkles className="h-3.5 w-3.5 text-[var(--text-sec)]" />,
        run: () => setReducedMotion(!snapshot.reduced_motion),
      },
      {
        id: "act-wizard",
        title: "Open Setup Assistant",
        category: "HUD",
        icon: <Sparkles className="h-3.5 w-3.5 text-[var(--signal)]" />,
        run: () => setOnboardingOpen(true),
      },
    ];
  }, [
    snapshot.state,
    snapshot.muted,
    snapshot.is_offline,
    snapshot.reduced_motion,
    hudSfxEnabled,
    setHudSfxEnabled,
    guiState.paused,
    guiState.swarm_tasks.length,
    guiAction,
    swarmDockOpen,
    setSwarmDockOpen,
    clearStage,
    triggerRollCall,
    privacyActive,
    togglePrivacyMode,
    sessionAction,
    reconnectBrain,
    setReducedMotion,
    setOnboardingOpen,
  ]);

  const toolItems: PaletteItem[] = useMemo(
    () =>
      tools.map((t) => ({
        id: `tool-${t.name}`,
        title: t.name,
        subtitle: t.category,
        category: "Tool",
        icon: <Wrench className="h-3.5 w-3.5 text-[var(--muted)]" />,
        run: () => {
          togglePanel("tools", "bottom");
          window.setTimeout(() => {
            window.dispatchEvent(new CustomEvent("jarvis:select-tool", { detail: t.name }));
          }, 80);
          pushToast(`Opened ${t.name}`, "info");
        },
      })),
    [tools, togglePanel, pushToast]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const all = [...paletteItems, ...actionItems, ...panelItems, ...toolItems];
    if (!q) return [...paletteItems, ...actionItems, ...panelItems];
    return all
      .filter(
        (item) =>
          item.title.toLowerCase().includes(q) ||
          (item.subtitle ?? "").toLowerCase().includes(q) ||
          (item.searchText ?? "").toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q)
      )
      .slice(0, 24);
  }, [query, actionItems, paletteItems, panelItems, toolItems]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [query]);

  const executeItem = async (item: PaletteItem | undefined) => {
    if (!item) return;
    setCommandPaletteOpen(false);
    await item.run();
  };

  return (
    <AnimatePresence>
      {commandPaletteOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.14 }}
          className="fixed inset-0 z-50 flex items-start justify-center bg-[color-mix(in_srgb,var(--void)_78%,transparent)] px-4 pt-20 backdrop-blur-sm"
          onClick={() => setCommandPaletteOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Command launcher"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.985, y: -6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.985, y: -6 }}
            transition={{ duration: 0.16 }}
            onClick={(e) => e.stopPropagation()}
            className="pn is-locked w-full max-w-xl"
          >
            <div className="pn-edge" />
            <div className="pn-fill" />
            <span className="bk tl" />
            <span className="bk tr" />
            <span className="bk bl" />
            <span className="bk br" />
            <div className="trace top" />

            <div className="pn-content">
              <div className="flex items-center gap-3 border-b border-[var(--line)] px-4 py-3">
                <Search className="h-4 w-4 shrink-0 text-[var(--signal)]" />
                <input
                  ref={inputRef}
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "ArrowDown") {
                      e.preventDefault();
                      setSelectedIndex((prev) => (prev + 1) % Math.max(1, filtered.length));
                    } else if (e.key === "ArrowUp") {
                      e.preventDefault();
                      setSelectedIndex((prev) =>
                        prev - 1 < 0 ? Math.max(0, filtered.length - 1) : prev - 1
                      );
                    } else if (e.key === "Enter") {
                      e.preventDefault();
                      void executeItem(filtered[selectedIndex]);
                    } else if (e.key === "Escape") {
                      setCommandPaletteOpen(false);
                    }
                  }}
                  placeholder="SUMMON PANEL, PALETTE, ACTION, OR TOOL..."
                  className="w-full bg-transparent font-data text-xs tracking-[0.06em] text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none"
                />
                <kbd className="border border-[var(--line)] px-1.5 py-0.5 font-data text-[9.5px] tracking-[0.1em] text-[var(--muted)]">
                  ESC
                </kbd>
              </div>

              <div className="max-h-[420px] overflow-y-auto p-1.5">
                {filtered.length === 0 ? (
                  <div className="py-10 text-center font-data text-xs text-[var(--muted)]">
                    NO MATCH FOR &ldquo;{query}&rdquo;
                  </div>
                ) : (
                  filtered.map((item, idx) => {
                    const active = idx === selectedIndex;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onMouseEnter={() => setSelectedIndex(idx)}
                        onClick={() => void executeItem(item)}
                        className={`flex w-full items-center justify-between px-3 py-2 text-left transition-colors ${
                          active
                            ? "bg-[color-mix(in_srgb,var(--signal)_12%,transparent)] border-l-2 border-[var(--signal)]"
                            : "border-l-2 border-transparent hover:bg-[color-mix(in_srgb,var(--signal)_7%,transparent)]"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center border border-[var(--line)] bg-[var(--input-bg)]">
                            {item.icon}
                          </span>
                          <div className="min-w-0">
                            <div className="truncate font-hud text-xs font-medium tracking-[0.06em] text-[var(--text)]">
                              {item.title}
                            </div>
                            {item.subtitle && (
                              <div className="truncate font-data text-[10px] text-[var(--muted)]">
                                {item.subtitle}
                              </div>
                            )}
                          </div>
                        </div>
                        <div className="ml-3 flex shrink-0 items-center gap-1.5">
                          {item.activeTag && <span className="badge ok">{item.activeTag}</span>}
                          <span className="badge muted">{item.category}</span>
                        </div>
                      </button>
                    );
                  })
                )}
              </div>

              <div className="flex items-center justify-between border-t border-[var(--line)] px-4 py-2 font-data text-[9px] tracking-[0.12em] uppercase text-[var(--muted)]">
                <span>↑↓ NAVIGATE · ENTER EXECUTE · ESC CLOSE</span>
                <span>VOICE-FIRST · CTRL+K FALLBACK</span>
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
