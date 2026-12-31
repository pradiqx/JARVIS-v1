import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  CheckCircle2,
  FolderPlus,
  KeyRound,
  MonitorCheck,
  Palette,
  Rocket,
  ShieldCheck,
  X,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { StudioTheme } from "../types";

interface EnvCheckData {
  python_version?: string;
  python_ok?: boolean;
  free_disk_gb?: number;
  gemini_key_set?: boolean;
  gemini_key_source?: string;
  ffmpeg_found?: boolean;
  ollama_daemon_ok?: boolean;
  ollama_model?: string;
  ollama_model_ready?: boolean;
}

interface OnboardingStatus {
  completed?: boolean;
  desktop_shortcut_exists?: boolean;
  autostart_enabled?: boolean;
}

const STEPS = [
  { id: 0, title: "Readiness", icon: MonitorCheck },
  { id: 1, title: "Brain & Key", icon: KeyRound },
  { id: 2, title: "Docs RAG", icon: FolderPlus },
  { id: 3, title: "Theme & Desktop", icon: Palette },
];

export const OnboardingModal: React.FC = () => {
  const {
    onboardingOpen,
    setOnboardingOpen,
    snapshot,
    setTheme,
    refreshSnapshot,
    pushToast,
  } = useJarvis();

  const [step, setStep] = useState(0);
  const [env, setEnv] = useState<EnvCheckData>({});
  const [onb, setOnb] = useState<OnboardingStatus>({});
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [langMode, setLangMode] = useState(snapshot.language_mode || "adaptive");
  const [ragFolder, setRagFolder] = useState("docs");
  const [busy, setBusy] = useState(false);

  const loadWizardData = async () => {
    try {
      const [e, o] = await Promise.all([
        api<EnvCheckData>("/api/diagnostics/env"),
        api<OnboardingStatus>("/api/onboarding"),
      ]);
      setEnv(e);
      setOnb(o);
    } catch {
      /* ignore modal init error */
    }
  };

  useEffect(() => {
    if (onboardingOpen) {
      setStep(0);
      setLangMode(snapshot.language_mode || "adaptive");
      void loadWizardData();
    }
  }, [onboardingOpen, snapshot.language_mode]);

  const finishWizard = async () => {
    setBusy(true);
    try {
      await api("/api/onboarding/complete", { method: "POST" });
      await refreshSnapshot();
      setOnboardingOpen(false);
      pushToast("JARVIS Studio setup complete!", "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to complete setup", "error");
    } finally {
      setBusy(false);
    }
  };

  const themes: Array<{ id: StudioTheme; name: string; swatch: string; desc: string }> = [
    {
      id: "cyan",
      name: "CYAN",
      swatch: "linear-gradient(135deg,#05080C,#3FD8F0)",
      desc: "Default JARVIS HUD (#3FD8F0)",
    },
    {
      id: "blue",
      name: "BLUE",
      swatch: "linear-gradient(135deg,#030B18,#2E9BFF)",
      desc: "Deep Ocean Vector (#2E9BFF)",
    },
    {
      id: "ember",
      name: "EMBER",
      swatch: "linear-gradient(135deg,#0A0E12,#F0A060)",
      desc: "Amber Thermal Ops (#F0A060)",
    },
    {
      id: "ice",
      name: "ICE",
      swatch: "linear-gradient(135deg,#07080A,#D9E4EC)",
      desc: "High-Contrast Mono (#D9E4EC)",
    },
  ];

  return (
    <AnimatePresence>
      {onboardingOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="JARVIS First-Run Setup Wizard"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.96, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            className="studio-card w-full max-w-2xl overflow-hidden rounded-2xl"
          >
            <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-5 w-5 text-[var(--accent)]" />
                <div>
                  <h2 className="text-base font-semibold text-[var(--text-primary)]">
                    JARVIS Control Studio Setup
                  </h2>
                  <p className="text-xs text-[var(--text-secondary)]">
                    Step {step + 1} of 4 — Configure runtime, keys, docs & desktop launch
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOnboardingOpen(false)}
                aria-label="Close setup wizard"
                className="rounded-lg p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-card-hover)] hover:text-[var(--text-primary)]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex border-b border-[var(--border-subtle)] bg-[var(--bg-input)] px-5 py-2.5">
              {STEPS.map((s) => {
                const Icon = s.icon;
                const active = s.id === step;
                const done = s.id < step;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setStep(s.id)}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-medium transition-colors ${
                      active
                        ? "bg-[var(--accent-glow)] text-[var(--accent)]"
                        : done
                        ? "text-[var(--ok)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">{s.title}</span>
                  </button>
                );
              })}
            </div>

            <div className="min-h-[270px] p-5">
              {step === 0 && (
                <div className="space-y-3">
                  <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                    Local Environment Preflight
                  </h3>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    {[
                      {
                        label: "Python Runtime",
                        val: env.python_version ?? "Checking...",
                        ok: Boolean(env.python_ok),
                      },
                      {
                        label: "Disk Space",
                        val: env.free_disk_gb !== undefined ? `${env.free_disk_gb} GB free` : "--",
                        ok: (env.free_disk_gb ?? 0) > 1,
                      },
                      {
                        label: "FFmpeg Audio/Media",
                        val: env.ffmpeg_found ? "Installed" : "Not detected",
                        ok: Boolean(env.ffmpeg_found),
                      },
                      {
                        label: "Ollama Offline Brain",
                        val: env.ollama_daemon_ok
                          ? `Ready (${env.ollama_model ?? "qwen2.5:3b"})`
                          : "Offline / Optional",
                        ok: Boolean(env.ollama_daemon_ok),
                      },
                    ].map((item) => (
                      <div
                        key={item.label}
                        className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3"
                      >
                        <div>
                          <div className="text-xs font-semibold text-[var(--text-primary)]">
                            {item.label}
                          </div>
                          <div className="text-[11px] text-[var(--text-secondary)]">
                            {item.val}
                          </div>
                        </div>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                            item.ok
                              ? "bg-emerald-500/15 text-[var(--ok)]"
                              : "bg-amber-500/15 text-[var(--warn)]"
                          }`}
                        >
                          {item.ok ? "Ready" : "Check"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {step === 1 && (
                <div className="space-y-4">
                  <div>
                    <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                      Gemini Live Key (Windows DPAPI Encrypted) & Language
                    </h3>
                    <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
                      Current status: {snapshot.has_gemini_api_key ? "Key Configured" : "Missing"}{" "}
                      ({snapshot.gemini_key_source})
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="password"
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      placeholder="Paste GEMINI_API_KEY to store in Windows DPAPI..."
                      className="studio-input flex-1"
                    />
                    <button
                      type="button"
                      disabled={!apiKeyInput.trim() || busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api("/api/secrets/gemini-key", {
                            method: "POST",
                            body: { api_key: apiKeyInput.trim() },
                          });
                          setApiKeyInput("");
                          await refreshSnapshot();
                          pushToast("GEMINI_API_KEY encrypted with Windows DPAPI.", "success");
                        } catch (err) {
                          pushToast(
                            err instanceof Error ? err.message : "Failed to save key",
                            "error"
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                      className="rounded-xl bg-[var(--accent)] px-3.5 py-2 text-xs font-semibold text-[var(--accent-contrast)] disabled:opacity-50"
                    >
                      Save Key
                    </button>
                  </div>

                  <div className="space-y-1.5">
                    <div className="text-xs font-medium text-[var(--text-secondary)]">
                      Preferred Conversation Language
                    </div>
                    <div className="flex gap-2">
                      {["adaptive", "english", "tamil"].map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={async () => {
                            setLangMode(m);
                            await api("/api/settings", {
                              method: "PATCH",
                              body: { brain: { language_mode: m } },
                            });
                            await refreshSnapshot();
                          }}
                          className={`flex-1 rounded-xl border py-2 text-xs font-semibold capitalize transition-colors ${
                            langMode === m
                              ? "border-[var(--accent)] bg-[var(--accent-glow)] text-[var(--accent)]"
                              : "border-[var(--border-subtle)] bg-[var(--bg-input)] text-[var(--text-secondary)]"
                          }`}
                        >
                          {m === "adaptive"
                            ? "Adaptive (EN + Tanglish)"
                            : m === "tamil"
                              ? "Tanglish"
                              : m}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {step === 2 && (
                <div className="space-y-4">
                  <div>
                    <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                      Index Local Documents for Offline + Live RAG
                    </h3>
                    <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
                      Indexed right now: {snapshot.rag_stats.doc_count} docs (
                      {snapshot.rag_stats.chunk_count} chunks)
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={ragFolder}
                      onChange={(e) => setRagFolder(e.target.value)}
                      placeholder="Folder inside allowed roots (e.g. docs)"
                      className="studio-input flex-1"
                    />
                    <button
                      type="button"
                      disabled={!ragFolder.trim() || busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const r = await api<{ indexed_count: number; total_chunks: number }>(
                            "/api/rag/index",
                            { method: "POST", body: { path: ragFolder.trim() } }
                          );
                          await refreshSnapshot();
                          pushToast(
                            `Indexed ${r.indexed_count} doc(s), ${r.total_chunks} chunks.`,
                            "success"
                          );
                        } catch (err) {
                          pushToast(
                            err instanceof Error ? err.message : "Index failed",
                            "error"
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                      className="rounded-xl bg-[var(--accent)] px-3.5 py-2 text-xs font-semibold text-[var(--accent-contrast)] disabled:opacity-50"
                    >
                      Index Now
                    </button>
                  </div>
                  <p className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3 text-xs text-[var(--text-secondary)]">
                    PathGuard enforces strict workspace sandboxing. Only folders in{" "}
                    <strong>Allowed Roots</strong> can be indexed or read.
                  </p>
                </div>
              )}

              {step === 3 && (
                <div className="space-y-4">
                  <div className="space-y-2">
                    <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                      Choose Your Studio Theme
                    </h3>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      {themes.map((t) => {
                        const active = snapshot.theme === t.id;
                        return (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => void setTheme(t.id)}
                            className={`rounded-xl border p-3 text-left transition-all ${
                              active
                                ? "border-[var(--accent)] bg-[var(--accent-glow)]"
                                : "border-[var(--border-subtle)] bg-[var(--bg-input)] hover:border-[var(--border-accent)]"
                            }`}
                          >
                            <div
                              className="mb-2 h-6 w-full rounded-md"
                              style={{ background: t.swatch }}
                            />
                            <div className="flex items-center justify-between text-xs font-semibold text-[var(--text-primary)]">
                              <span>{t.name}</span>
                              {active && <CheckCircle2 className="h-3.5 w-3.5 text-[var(--accent)]" />}
                            </div>
                            <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                              {t.desc}
                            </p>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await api<{ message?: string }>("/api/onboarding/shortcuts", {
                          method: "POST",
                          body: { desktop: true, start_menu: true },
                        });
                        await loadWizardData();
                        pushToast(res.message || "Shortcuts installed.", "success");
                      }}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] px-3 py-2 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-accent)]"
                    >
                      {onb.desktop_shortcut_exists
                        ? "Shortcuts Installed ✓"
                        : "Install Desktop & Start Menu Shortcuts"}
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        const res = await api<{ autostart_enabled?: boolean }>(
                          "/api/onboarding/autostart",
                          {
                            method: "POST",
                            body: { enabled: !onb.autostart_enabled },
                          }
                        );
                        setOnb((prev) => ({
                          ...prev,
                          autostart_enabled: res.autostart_enabled,
                        }));
                        pushToast(
                          `Windows Autostart ${res.autostart_enabled ? "enabled" : "disabled"}.`
                        );
                      }}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] px-3 py-2 text-xs font-medium text-[var(--text-primary)] hover:border-[var(--border-accent)]"
                    >
                      Autostart at Login: {onb.autostart_enabled ? "ON" : "OFF"}
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-center justify-between border-t border-[var(--border-subtle)] px-5 py-3.5">
              <button
                type="button"
                disabled={step === 0}
                onClick={() => setStep((s) => Math.max(0, s - 1))}
                className="rounded-xl border border-[var(--border-subtle)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] disabled:opacity-40"
              >
                Back
              </button>
              <div className="flex items-center gap-2">
                {step < 3 ? (
                  <button
                    type="button"
                    onClick={() => setStep((s) => Math.min(3, s + 1))}
                    className="rounded-xl bg-[var(--accent)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-contrast)]"
                  >
                    Next Step
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void finishWizard()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--ok)] px-4 py-1.5 text-xs font-semibold text-slate-950"
                  >
                    <Rocket className="h-3.5 w-3.5" /> Launch Studio
                  </button>
                )}
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
