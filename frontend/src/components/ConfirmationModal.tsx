import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Check, ShieldAlert, X } from "lucide-react";
import { useJarvis } from "../store";

export const ConfirmationModal: React.FC = () => {
  const { snapshot, resolveConfirmation } = useJarvis();
  const pending = snapshot.pending_confirmations?.[0];
  const [remainingSec, setRemainingSec] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!pending) return;
    const total = Math.max(1, pending.timeout_seconds || 30);
    setRemainingSec(total);
    setBusy(false);

    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000;
      setRemainingSec(Math.max(0, total - elapsed));
    }, 200);
    return () => window.clearInterval(timer);
  }, [pending?.request_id]);

  useEffect(() => {
    if (!pending) return;
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) return;
      if (e.key === "y" || e.key === "Y") {
        e.preventDefault();
        setBusy(true);
        void resolveConfirmation(pending.request_id, true);
      } else if (e.key === "n" || e.key === "N" || e.key === "Escape") {
        e.preventDefault();
        setBusy(true);
        void resolveConfirmation(pending.request_id, false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pending, resolveConfirmation]);

  const isRestricted = pending?.risk_tier === "restricted";
  const pct = pending
    ? Math.max(0, Math.min(100, (remainingSec / Math.max(1, pending.timeout_seconds || 30)) * 100))
    : 0;
  const argsList = pending ? Object.entries(pending.arguments ?? {}) : [];

  return (
    <AnimatePresence>
      {pending && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="Tool confirmation required"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.96, y: 10 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 10 }}
            transition={{ type: "spring", stiffness: 320, damping: 26 }}
            className="hud-pn w-full max-w-lg"
            style={{ minHeight: 240 }}
          >
            <div
              className="hud-pn-edge"
              style={{ background: isRestricted ? "var(--alert)" : "var(--warn)" }}
            />
            <div className="hud-pn-fill" />
            <i className="hud-bk tl" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk tr" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk bl" style={{ opacity: 1, transform: "none" }} />
            <i className="hud-bk br" style={{ opacity: 1, transform: "none" }} />
            <div className="hud-pn-inner">
              <div className="h-1 w-full bg-[var(--grid)] mb-3">
                <div
                  className="h-full transition-all duration-200"
                  style={{
                    width: `${pct}%`,
                    backgroundColor: isRestricted ? "var(--alert)" : "var(--warn)",
                  }}
                />
              </div>

              <div className="space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div
                      className="flex h-9 w-9 items-center justify-center border"
                      style={{
                        borderColor: isRestricted ? "var(--alert)" : "var(--warn)",
                        color: isRestricted ? "var(--alert)" : "var(--warn)",
                        background: "var(--bg-input)",
                      }}
                    >
                      {isRestricted ? (
                        <ShieldAlert className="h-4 w-4" />
                      ) : (
                        <AlertTriangle className="h-4 w-4" />
                      )}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className={`hud-chip ${isRestricted ? "alert" : "warn"}`}>
                          {isRestricted ? "Tier 3 Restricted" : "Tier 2 Confirmation"}
                        </span>
                        {pending.step && pending.total_steps && (
                          <span className="font-mono text-[10px] uppercase text-[var(--muted)]">
                            Step {pending.step} / {pending.total_steps}
                          </span>
                        )}
                      </div>
                      <h2
                        className="mt-1 text-base font-semibold uppercase tracking-wider text-[var(--text)]"
                        style={{ fontFamily: "var(--chakra)" }}
                      >
                        {pending.tool_name}
                      </h2>
                    </div>
                  </div>
                  <span className="tabular font-mono text-xs text-[var(--second)]">
                {Math.ceil(remainingSec)}s
              </span>
            </div>

            <p className="break-all border border-[var(--line)] bg-[var(--bg-input)] px-3 py-2 text-sm text-[var(--text)]">
              {pending.summary}
            </p>

            {pending.warning_message && (
              <p className="break-all border border-[var(--alert)] bg-red-500/10 px-3 py-2 text-xs text-[var(--alert)]">
                {pending.warning_message}
              </p>
            )}

            {argsList.length > 0 && (
              <div className="space-y-1.5">
                <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-[var(--muted)]">
                  Redacted Action Parameters
                </div>
                <div className="max-h-40 space-y-1 overflow-y-auto border border-[var(--line)] bg-[var(--bg-input)] p-2.5 text-xs">
                  {argsList.map(([k, v]) => (
                    <div key={k} className="flex items-start justify-between gap-3">
                      <span className="font-mono text-[var(--second)]">{k}</span>
                      <span className="break-all text-right font-mono text-[var(--text)]">
                        {typeof v === "string" ? v : JSON.stringify(v)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setBusy(true);
                  void resolveConfirmation(pending.request_id, false);
                }}
                className="hud-btn big danger"
              >
                <X className="h-3.5 w-3.5" /> DENY (N)
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setBusy(true);
                  void resolveConfirmation(pending.request_id, true);
                }}
                className={`hud-btn big ${isRestricted ? "warn" : "primary"}`}
              >
                <Check className="h-3.5 w-3.5" /> APPROVE ONCE (Y)
              </button>
            </div>
          </div>
        </div>
      </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
