import React, { useEffect, useState } from "react";
import { useJarvis } from "../store";
import { GenerativeChatCard } from "./GenerativeChatCards";

/**
 * Automatically flies in the latest real tool result card (Weather, Timer, Email,
 * Calendar, System, Web, RAG) right below the Arc Reactor / live caption strip.
 * Auto-fades after 14s so the cinema room stays calm and uncluttered.
 */
export const TransientResultDock: React.FC = () => {
  const { inlineCards, dismissInlineCard, openPanels } = useJarvis();
  const [hiddenIds, setHiddenIds] = useState<Set<string>>(() => new Set());

  const visibleCards = inlineCards
    .filter((c) => !hiddenIds.has(c.id))
    .slice(-2);

  useEffect(() => {
    if (visibleCards.length === 0) return;
    const latest = visibleCards[visibleCards.length - 1];
    const timer = window.setTimeout(() => {
      setHiddenIds((prev) => {
        const next = new Set(prev);
        next.add(latest.id);
        return next;
      });
    }, 14000);
    return () => window.clearTimeout(timer);
  }, [visibleCards.map((c) => c.id).join(",")]);

  // Avoid duplicating cards when the full Conversation Terminal panel is already open.
  if (openPanels.includes("chat") || visibleCards.length === 0) {
    return null;
  }

  return (
    <div
      className="mt-4 w-full max-w-md space-y-2 text-left"
      data-jarvis-id="transient-result-dock"
      data-jarvis-label="Live tool result fly-ins"
      aria-live="polite"
    >
      {visibleCards.map((card) => (
        <div
          key={card.id}
          className="pn hud-panel-enter"
        >
          <div className="pn-edge" aria-hidden="true" />
          <div className="pn-fill" aria-hidden="true" />
          <span className="bk tl" aria-hidden="true" />
          <span className="bk br" aria-hidden="true" />
          <div className="trace top" aria-hidden="true" />
          <div className="pn-content px-3 py-2">
            <GenerativeChatCard
              card={card}
              onDismiss={(id) => {
                setHiddenIds((prev) => {
                  const next = new Set(prev);
                  next.add(id);
                  return next;
                });
                dismissInlineCard(id);
              }}
            />
          </div>
        </div>
      ))}
    </div>
  );
};
