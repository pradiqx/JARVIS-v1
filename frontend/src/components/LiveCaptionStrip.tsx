import React, { useEffect, useState } from "react";
import { useJarvis } from "../store";

function timeOfDayGreeting(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning,";
  if (h < 17) return "Good afternoon,";
  return "Good evening,";
}

interface HeroGreetingProps {
  compact?: boolean;
}

export const HeroGreeting: React.FC<HeroGreetingProps> = ({ compact = false }) => {
  const { snapshot, guiState } = useJarvis();
  const [greeting, setGreeting] = useState(timeOfDayGreeting);

  useEffect(() => {
    const id = window.setInterval(() => setGreeting(timeOfDayGreeting()), 60000);
    return () => window.clearInterval(id);
  }, []);

  const pendingCount = snapshot.pending_confirmations?.length ?? 0;
  const swarmActive = guiState.swarm_tasks.filter(
    (t) => t.status === "queued" || t.status === "running"
  ).length;

  return (
    <div className={`text-center select-none transition-all duration-300 ${compact ? "mb-1" : "mb-3"}`}>
      <h1
        className={`font-hud font-medium tracking-[-0.01em] leading-[1.1] text-[var(--text)] ${
          compact ? "text-[22px] sm:text-[26px]" : "text-[28px] sm:text-[36px]"
        }`}
      >
        {greeting} <em className="not-italic text-[var(--signal)]">sir.</em>
      </h1>

      {(pendingCount > 0 || swarmActive > 0 || snapshot.is_offline) && (
        <p className="mt-1.5 font-sans text-[13px] sm:text-[15px] font-light text-[var(--text-sec)]">
          {snapshot.is_offline && (
            <span className="text-[var(--alert)] font-medium">Offline mode active. </span>
          )}
          {swarmActive > 0 && (
            <span>
              {swarmActive} background task{swarmActive === 1 ? "" : "s"} running.{" "}
            </span>
          )}
          {pendingCount > 0 && (
            <strong className="font-medium text-[var(--warn)]">
              {pendingCount} action{pendingCount === 1 ? " needs" : "s need"} your OK.
            </strong>
          )}
        </p>
      )}
    </div>
  );
};

export const LiveCaptionStrip: React.FC = () => {
  const { snapshot } = useJarvis();
  const transcripts = snapshot.transcripts ?? [];
  const last = transcripts.length > 0 ? transcripts[transcripts.length - 1] : null;
  const [visible, setVisible] = useState(false);

  const activeSpeech =
    snapshot.state === "listening" ||
    snapshot.state === "speaking" ||
    snapshot.state === "thinking";

  useEffect(() => {
    if (!last || !last.text.trim()) {
      setVisible(false);
      return;
    }
    setVisible(true);
    if (activeSpeech) return;
    const timer = window.setTimeout(() => setVisible(false), 6500);
    return () => window.clearTimeout(timer);
  }, [last?.text, last?.speaker, activeSpeech]);

  const speakerTag = last?.speaker === "user" ? "YOU" : last?.speaker === "jarvis" ? "JARVIS" : "SYS";

  return (
    <div
      className="relative z-20 mt-3 min-h-[28px] max-w-xl px-4 text-center transition-opacity duration-500"
      style={{ opacity: visible && last?.text ? 1 : 0 }}
      aria-live="polite"
    >
      {last?.text && (
        <p className="inline-flex items-baseline gap-2.5 bg-[color-mix(in_srgb,var(--void)_88%,transparent)] backdrop-blur-sm border border-[color-mix(in_srgb,var(--line)_70%,transparent)] px-3 py-1 font-sans text-[13.5px] leading-snug text-[var(--text)]">
          <span
            className="font-data text-[9.5px] tracking-[0.14em] uppercase shrink-0"
            style={{
              color: last.speaker === "user" ? "var(--second)" : "var(--signal)",
            }}
          >
            {speakerTag}
          </span>
          <span className="break-words">{last.text}</span>
          {activeSpeech && <span className="hud-blink-cursor">_</span>}
        </p>
      )}
    </div>
  );
};
