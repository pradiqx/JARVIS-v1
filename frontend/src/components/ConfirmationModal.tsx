import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Check, ShieldAlert, X } from "lucide-react";
import { useJarvis } from "../store";
import { spawnSparkBurst } from "../utils/hudFx";
import { hudSfx } from "../utils/hudSfx";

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
          aria-label="Action confirmation"
          data-jarvis-id="confirmation-modal"
          data-jarvis-label="Action confirmation modal"
          data-jarvis-protected="true"
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.97, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: 8 }}
            transition={{ duration: 0.14 }}
            className={`pn w-full max-w-lg ${isRestricted ? "is-alert" : "is-warn"}`}
            data-jarvis-protected="true"
          >
            <div className="pn-edge" aria-hidden="true" />
            <div className="pn-fill" aria-hidden="true" />
            <span className="bk tl" aria-hidden="true" />
            <span className="bk tr" aria-hidden="true" />
            <span className="bk bl" aria-hidden="true" />
            <span className="bk br" aria-hidden="true" />
            <div className="trace top" aria-hidden="true" />

            <div className="pn-content">
            <div className="h-[2px] w-full bg-[var(--grid)]">
              <div
                className="h-full transition-all duration-200"
                style={{
                  width: `${pct}%`,
                  backgroundColor: isRestricted ? "var(--alert)" : "var(--warn)",
                }}
              />
            </div>

            <div className="space-y-4 p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div
                    className="flex h-9 w-9 shrink-0 items-center justify-center border bg-[var(--input-bg)]"
                    style={{
                      borderColor: isRestricted ? "var(--alert)" : "var(--warn)",
                      color: isRestricted ? "var(--alert)" : "var(--warn)",
                    }}
                  >
                    {isRestricted ? (
                      <ShieldAlert className="h-4 w-4" />
                    ) : (
                      <AlertTriangle className="h-4 w-4" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className={`badge ${isRestricted ? "error hud-risk-pulse" : "warn"}`}>
                        {isRestricted ? "HIGH RISK" : "CONFIRM"}
                      </span>
                      {pending.step && pending.total_steps && (
                        <span className="font-data text-[10px] text-[var(--muted)]">
                          STEP {pending.step}/{pending.total_steps}
                        </span>
                      )}
                    </div>
                    <h2 className="mt-1 truncate font-hud text-base font-semibold tracking-[0.06em] text-[var(--text)]">
                      {pending.tool_name}
                    </h2>
                  </div>
                </div>
                <span className="tabular font-data text-xs text-[var(--warn)]">
                  {Math.ceil(remainingSec)}S
                </span>
              </div>

              <p className="break-words border border-[var(--line)] bg-[var(--void)] px-3 py-2 font-data text-xs text-[var(--text)]">
                $ {pending.summary}
              </p>

              <p className="font-hud text-[10px] tracking-[0.14em] uppercase text-[var(--muted)]">
                Say &ldquo;approve&rdquo; or &ldquo;deny&rdquo; · or press Y / N
              </p>

              {pending.warning_message && (
                <p className="break-words border border-[var(--alert)]/60 bg-[var(--alert)]/10 px-3 py-2 text-xs text-[var(--alert)]">
                  {pending.warning_message}
                </p>
              )}

              {argsList.length > 0 && (
                <div className="max-h-40 space-y-1.5 overflow-y-auto border border-[var(--line)] bg-[var(--void)] p-3 text-xs">
                  {argsList.map(([k, v]) => (
                    <div key={k} className="flex items-start justify-between gap-3">
                      <span className="font-data text-[var(--muted)]">{k}</span>
                      <span className="break-all text-right font-data text-[var(--text)]">
                        {typeof v === "string" ? v : JSON.stringify(v)}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={busy}
                  data-jarvis-id="confirm-deny"
                  data-jarvis-label="Deny action"
                  data-jarvis-protected="true"
                  onClick={(e) => {
                    const r = e.currentTarget.getBoundingClientRect();
                    spawnSparkBurst(r.left + r.width / 2, r.top + r.height / 2, "var(--alert)");
                    hudSfx.denyPulse();
                    setBusy(true);
                    void resolveConfirmation(pending.request_id, false);
                  }}
                  className="btn btn-danger px-4 py-2"
                >
                  <X className="h-3.5 w-3.5" /> DENY (N)
                </button>
                <button
                  type="button"
                  disabled={busy}
                  data-jarvis-id="confirm-approve"
                  data-jarvis-label="Approve action"
                  data-jarvis-protected="true"
                  onClick={(e) => {
                    const r = e.currentTarget.getBoundingClientRect();
                    spawnSparkBurst(r.left + r.width / 2, r.top + r.height / 2, "var(--signal-hi)");
                    hudSfx.approveChord();
                    setBusy(true);
                    void resolveConfirmation(pending.request_id, true);
                  }}
                  className="btn btn-primary px-4 py-2"
                >
                  <Check className="h-3.5 w-3.5" /> APPROVE (Y)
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
