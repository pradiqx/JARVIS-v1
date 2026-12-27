import React, { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  BookOpen,
  Cpu,
  LayoutDashboard,
  MessageSquare,
  Mic,
  MicOff,
  Palette,
  Power,
  Puzzle,
  RefreshCw,
  Search,
  Settings,
  Shield,
  Sparkles,
  Wrench,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { StudioTheme, ToolCatalogEntry } from "../types";

interface PaletteItem {
  id: string;
  title: string;
  subtitle: string;
  category: string;
  icon: React.ReactNode;
  run: () => void | Promise<void>;
}

export const CommandPalette: React.FC = () => {
  const {
    commandPaletteOpen,
    setCommandPaletteOpen,
    setActiveTab,
    sessionAction,
    reconnectBrain,
    togglePrivacyMode,
    privacyActive,
    setTheme,
    setReducedMotion,
    snapshot,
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
    window.setTimeout(() => inputRef.current?.focus(), 30);
    api<{ tools: ToolCatalogEntry[] }>("/api/tools")
      .then((res) => setTools(res.tools ?? []))
      .catch(() => {});
  }, [commandPaletteOpen]);

  const navItems: PaletteItem[] = useMemo(
    () => [
      {
        id: "nav-overview",
        title: "Go to OVERVIEW",
        subtitle: "Core Reactor, Hardware Limits, Audio/ECG, Knowledge & Waiting Queue",
        category: "HUD Tab",
        icon: <LayoutDashboard className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("overview"),
      },
      {
        id: "nav-systems",
        title: "Go to SYSTEMS",
        subtitle: "Subsystem Roster, PC Apps/Power, Vision, Browser & Live Voice Chat",
        category: "HUD Tab",
        icon: <MessageSquare className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("systems"),
      },
      {
        id: "nav-approvals",
        title: "Go to APPROVALS",
        subtitle: "Tier-2/3 Confirmation Queue, 24h Decisions & 51-Tool Policy Matrix",
        category: "HUD Tab",
        icon: <Shield className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("approvals"),
      },
      {
        id: "nav-command",
        title: "Go to COMMAND",
        subtitle: "Ask JARVIS Router, Interactive 51-Tool Runner, Plugins, MCP & REST",
        category: "HUD Tab",
        icon: <Puzzle className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("command"),
      },
      {
        id: "nav-schedules",
        title: "Go to SCHEDULES",
        subtitle: "Cron Workflows, Timers, 24h Timeline & PathGuard File Explorer",
        category: "HUD Tab",
        icon: <BookOpen className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("schedules"),
      },
      {
        id: "nav-telemetry",
        title: "Go to TELEMETRY",
        subtitle: "14-Day Tier Histogram, Memory/RAG Workspace, Voices (2150+) & Hardware",
        category: "HUD Tab",
        icon: <Settings className="h-4 w-4 text-[var(--signal)]" />,
        run: () => setActiveTab("telemetry"),
      },
    ],
    [setActiveTab]
  );

  const actionItems: PaletteItem[] = useMemo(() => {
    const isSleeping = snapshot.state === "sleeping";
    const themes: Array<{ id: StudioTheme; label: string }> = [
      { id: "cyan", label: "Palette: CYAN (#3FD8F0)" },
      { id: "blue", label: "Palette: BLUE (#2E9BFF)" },
      { id: "ember", label: "Palette: EMBER (#F0A060)" },
      { id: "ice", label: "Palette: ICE (#D9E4EC)" },
    ];
    return [
      {
        id: "act-listen",
        title: isSleeping ? "Start Listening" : "Pause Listening",
        subtitle: `Voice state: ${snapshot.state}`,
        category: "Voice",
        icon: <Power className="h-4 w-4 text-[var(--ok)]" />,
        run: () => sessionAction(isSleeping ? "wake" : "sleep"),
      },
      {
        id: "act-mute",
        title: snapshot.muted ? "Unmute Microphone" : "Mute Microphone",
        subtitle: "Toggle voice input mute",
        category: "Voice",
        icon: snapshot.muted ? (
          <Mic className="h-4 w-4 text-[var(--ok)]" />
        ) : (
          <MicOff className="h-4 w-4 text-[var(--warn)]" />
        ),
        run: () => sessionAction(snapshot.muted ? "unmute" : "mute"),
      },
      {
        id: "act-privacy",
        title: privacyActive ? "Turn Off Privacy Mode" : "Turn On Privacy Mode",
        subtitle: "Mutes microphone, pauses screen access, and disables memory recording",
        category: "Privacy",
        icon: <Shield className="h-4 w-4 text-[var(--danger)]" />,
        run: () => togglePrivacyMode(),
      },
      {
        id: "act-offline",
        title: snapshot.is_offline ? "Switch to Online Cloud Mode" : "Switch to Local Offline Mode",
        subtitle: "Switch between Gemini Live and local Ollama",
        category: "Engine",
        icon: <Cpu className="h-4 w-4 text-[var(--accent)]" />,
        run: () => sessionAction(snapshot.is_offline ? "online" : "offline"),
      },
      {
        id: "act-reconnect",
        title: "Reconnect Live Brain Engine",
        subtitle: "Refresh active voice/LLM session with current settings",
        category: "Engine",
        icon: <RefreshCw className="h-4 w-4 text-[var(--accent)]" />,
        run: () => reconnectBrain(),
      },
      {
        id: "act-wizard",
        title: "Open Setup Assistant",
        subtitle: "Configure API key, voice language, docs folder & Windows shortcuts",
        category: "Preferences",
        icon: <Sparkles className="h-4 w-4 text-[var(--accent)]" />,
        run: () => setOnboardingOpen(true),
      },
      {
        id: "act-motion",
        title: snapshot.reduced_motion ? "Enable Smooth Motion" : "Enable Reduced Motion",
        subtitle: "Accessibility animation toggle",
        category: "Preferences",
        icon: <Palette className="h-4 w-4 text-[var(--accent)]" />,
        run: () => setReducedMotion(!snapshot.reduced_motion),
      },
      ...themes.map((t) => ({
        id: `theme-${t.id}`,
        title: t.label,
        subtitle: "Apply studio appearance theme",
        category: "Theme",
        icon: <Palette className="h-4 w-4 text-[var(--purple)]" />,
        run: () => setTheme(t.id),
      })),
    ];
  }, [
    snapshot,
    privacyActive,
    togglePrivacyMode,
    sessionAction,
    reconnectBrain,
    setTheme,
    setReducedMotion,
    setOnboardingOpen,
  ]);

  const toolItems: PaletteItem[] = useMemo(
    () =>
      tools.map((t) => ({
        id: `tool-${t.name}`,
        title: `Run Tool: ${t.name}`,
        subtitle: `${t.category} • ${t.description.slice(0, 72)}`,
        category: "Tool",
        icon: <Wrench className="h-4 w-4 text-[var(--text-secondary)]" />,
        run: () => {
          setActiveTab("command");
          window.setTimeout(() => {
            window.dispatchEvent(new CustomEvent("jarvis:select-tool", { detail: t.name }));
          }, 60);
          pushToast(`Opened ${t.name} in COMMAND Tool Runner`, "info");
        },
      })),
    [tools, setActiveTab, pushToast]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const all = [...navItems, ...actionItems, ...toolItems];
    if (!q) return all.slice(0, 14);
    return all
      .filter(
        (item) =>
          item.title.toLowerCase().includes(q) ||
          item.subtitle.toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q)
      )
      .slice(0, 16);
  }, [query, actionItems, navItems, toolItems]);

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
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 px-4 pt-20 backdrop-blur-sm"
          onClick={() => setCommandPaletteOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="JARVIS Quick Search"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.98, y: -6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.98, y: -6 }}
            transition={{ duration: 0.14 }}
            onClick={(e) => e.stopPropagation()}
            className="hud-pn w-full max-w-xl"
          >
            <div className="hud-pn-edge" style={{ background: "var(--signal-dim)" }} />
            <div className="hud-pn-fill" />
            <i className="hud-bk tl" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk tr" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk bl" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk br" style={{ opacity: 1, transform: "none" }} />
            <div className="relative z-10">
            <div className="flex items-center gap-3 border-b border-[var(--line)] px-4 py-3.5">
              <Search className="h-4 w-4 text-[var(--accent)]" />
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
                placeholder="Jump to workspace, switch engine, or search 51+ tools..."
                className="w-full bg-transparent text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
              />
              <kbd className="rounded border border-[var(--border-subtle)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--text-muted)]">
                ESC
              </kbd>
            </div>

            <div className="max-h-[380px] overflow-y-auto p-2">
              {filtered.length === 0 ? (
                <div className="py-10 text-center text-sm text-[var(--text-muted)]">
                  No matching action, workspace, or tool for &ldquo;{query}&rdquo;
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
                      className={`flex w-full items-center justify-between px-3.5 py-2.5 text-left transition-colors ${
                        active
                          ? "bg-[var(--bg-card-hover)] border border-[var(--signal)]"
                          : "border border-transparent hover:bg-[var(--bg-card-hover)]"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center border border-[var(--line)] bg-[var(--bg-input)]">
                          {item.icon}
                        </span>
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium text-[var(--text)]">
                            {item.title}
                          </div>
                          <div className="truncate text-xs text-[var(--second)]">
                            {item.subtitle}
                          </div>
                        </div>
                      </div>
                      <span className="hud-chip muted ml-3 shrink-0">
                        {item.category}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
