import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  FolderPlus,
  KeyRound,
  MonitorCheck,
  Rocket,
  Settings,
  X,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";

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
  { id: 0, title: "Checks", icon: MonitorCheck },
  { id: 1, title: "Key & Language", icon: KeyRound },
  { id: 2, title: "Documents", icon: FolderPlus },
  { id: 3, title: "Desktop", icon: Settings },
];

export const OnboardingModal: React.FC = () => {
  const { onboardingOpen, setOnboardingOpen, snapshot, refreshSnapshot, pushToast } = useJarvis();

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
      pushToast("Setup complete.", "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to complete setup", "error");
    } finally {
      setBusy(false);
    }
  };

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
          aria-label="Setup assistant"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.97, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: 8 }}
            transition={{ duration: 0.14 }}
            className="card w-full max-w-xl overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-4">
              <div>
                <h2 className="text-base font-semibold text-[var(--text)]">Setup</h2>
                <p className="text-xs text-[var(--muted)]">
                  Step {step + 1} of {STEPS.length}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOnboardingOpen(false)}
                aria-label="Close setup"
                className="btn btn-ghost p-1.5"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex gap-1 border-b border-[var(--border)] bg-[var(--input-bg)] px-4 py-2">
              {STEPS.map((s) => {
                const Icon = s.icon;
                const active = s.id === step;
                const done = s.id < step;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setStep(s.id)}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-[var(--radius-sm)] py-1.5 text-xs font-medium transition-colors ${
                      active
                        ? "bg-[var(--accent-soft)] text-[var(--accent-hi)]"
                        : done
                        ? "text-[var(--ok)]"
                        : "text-[var(--muted)] hover:text-[var(--text)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">{s.title}</span>
                  </button>
                );
              })}
            </div>

            <div className="min-h-[240px] p-5">
              {step === 0 && (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {[
                    {
                      label: "Python",
                      val: env.python_version ?? "Checking...",
                      ok: Boolean(env.python_ok),
                    },
                    {
                      label: "Disk space",
                      val: env.free_disk_gb !== undefined ? `${env.free_disk_gb} GB free` : "--",
                      ok: (env.free_disk_gb ?? 0) > 1,
                    },
                    {
                      label: "FFmpeg",
                      val: env.ffmpeg_found ? "Installed" : "Not found",
                      ok: Boolean(env.ffmpeg_found),
                    },
                    {
                      label: "Ollama",
                      val: env.ollama_daemon_ok
                        ? env.ollama_model
                          ? `Ready (${env.ollama_model})`
                          : "Ready"
                        : "Not running",
                      ok: Boolean(env.ollama_daemon_ok),
                    },
                  ].map((item) => (
                    <div
                      key={item.label}
                      className="flex items-center justify-between rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--input-bg)] p-3"
                    >
                      <div>
                        <div className="text-xs font-medium text-[var(--text)]">{item.label}</div>
                        <div className="text-xs text-[var(--muted)]">{item.val}</div>
                      </div>
                      <span className={`badge ${item.ok ? "ok" : "warn"}`}>
                        {item.ok ? "Ready" : "Check"}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {step === 1 && (
                <div className="space-y-4">
                  <div className="text-xs text-[var(--text-secondary)]">
                    API key: {snapshot.has_gemini_api_key ? "Configured" : "Missing"}
                    {snapshot.gemini_key_source && snapshot.gemini_key_source !== "missing"
                      ? ` (${snapshot.gemini_key_source})`
                      : ""}
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="password"
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      placeholder="Paste GEMINI_API_KEY"
                      className="input flex-1"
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
                          pushToast("API key saved.", "success");
                        } catch (err) {
                          pushToast(
                            err instanceof Error ? err.message : "Failed to save key",
                            "error"
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                      className="btn btn-primary"
                    >
                      Save
                    </button>
                  </div>

                  <div className="space-y-2">
                    <div className="text-xs font-medium text-[var(--text-secondary)]">Language</div>
                    <div className="flex gap-2">
                      {[
                        { id: "adaptive", label: "Adaptive" },
                        { id: "english", label: "English" },
                        { id: "tamil", label: "Tanglish" },
                      ].map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          onClick={async () => {
                            setLangMode(m.id);
                            await api("/api/settings", {
                              method: "PATCH",
                              body: { brain: { language_mode: m.id } },
                            });
                            await refreshSnapshot();
                          }}
                          className={`btn flex-1 ${langMode === m.id ? "btn-primary" : ""}`}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {step === 2 && (
                <div className="space-y-4">
                  <div className="text-xs text-[var(--text-secondary)]">
                    Indexed: {snapshot.rag_stats.doc_count} docs ({snapshot.rag_stats.chunk_count}{" "}
                    chunks)
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={ragFolder}
                      onChange={(e) => setRagFolder(e.target.value)}
                      placeholder="Folder path (e.g. docs)"
                      className="input flex-1"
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
                      className="btn btn-primary"
                    >
                      Index
                    </button>
                  </div>
                </div>
              )}

              {step === 3 && (
                <div className="space-y-3">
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
                      className="btn"
                    >
                      {onb.desktop_shortcut_exists ? "Shortcuts installed" : "Install shortcuts"}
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
                          `Autostart ${res.autostart_enabled ? "enabled" : "disabled"}.`
                        );
                      }}
                      className="btn"
                    >
                      Autostart: {onb.autostart_enabled ? "On" : "Off"}
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="flex items-center justify-between border-t border-[var(--border)] px-5 py-3.5">
              <button
                type="button"
                disabled={step === 0}
                onClick={() => setStep((s) => Math.max(0, s - 1))}
                className="btn"
              >
                Back
              </button>
              {step < STEPS.length - 1 ? (
                <button
                  type="button"
                  onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
                  className="btn btn-primary"
                >
                  Next
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void finishWizard()}
                  className="btn btn-primary"
                >
                  <Rocket className="h-3.5 w-3.5" /> Finish
                </button>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
