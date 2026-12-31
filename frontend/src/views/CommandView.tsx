import React, { useEffect, useRef, useState } from "react";
import { Mail, MessageSquare, Send, Wrench } from "lucide-react";
import { api } from "../api";
import { GenerativeChatCard } from "../components/GenerativeChatCards";
import { useJarvis } from "../store";
import type { CommandSectionId } from "../types";
import { TypingCursor } from "../utils/hudFx";
import { ToolsStudioView } from "./ToolsStudioView";
import { WorkspaceView } from "./WorkspaceView";

interface CommandViewProps {
  mobile?: boolean;
  /** When opened directly as a spatial panel, hide redundant internal tabs. */
  fixedSection?: CommandSectionId;
}

const SECTIONS: Array<{
  id: CommandSectionId;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "chat", label: "TERMINAL", icon: MessageSquare },
  { id: "workspace", label: "WORKSPACE", icon: Mail },
  { id: "tools", label: "TOOLS", icon: Wrench },
];

export const CommandView: React.FC<CommandViewProps> = ({ fixedSection }) => {
  const {
    snapshot,
    inlineCards,
    dismissInlineCard,
    commandSection,
    setCommandSection,
    pushToast,
  } = useJarvis();

  const activeSec = fixedSection ?? commandSection;
  const [prompt, setPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const isBusy =
    snapshot.state === "thinking" ||
    snapshot.state === "listening" ||
    snapshot.state === "speaking";

  useEffect(() => {
    if (fixedSection) return;
    const onSelectTool = () => setCommandSection("tools");
    const onOpenWorkspace = () => setCommandSection("workspace");
    window.addEventListener("jarvis:select-tool", onSelectTool);
    window.addEventListener("jarvis:open-workspace", onOpenWorkspace);
    return () => {
      window.removeEventListener("jarvis:select-tool", onSelectTool);
      window.removeEventListener("jarvis:open-workspace", onOpenWorkspace);
    };
  }, [fixedSection, setCommandSection]);

  useEffect(() => {
    if (activeSec !== "chat") return;
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [activeSec, snapshot.transcripts.length, inlineCards.length]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = prompt.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await api("/api/session/text", { method: "POST", body: { text } });
      setPrompt("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed sending message", "error");
    } finally {
      setSending(false);
    }
  };

  const transcripts = snapshot.transcripts ?? [];
  const trailingCards = inlineCards.filter(
    (c) => transcripts.length === 0 || c.transcriptAnchor > transcripts.length
  );

  return (
    <div className="flex flex-col gap-3 min-h-[260px]">
      {!fixedSection && (
        <div className="flex items-center justify-between">
          <div className="tab-bar inline-flex" role="tablist" aria-label="Command sections">
            {SECTIONS.map((sec) => {
              const Icon = sec.icon;
              const active = activeSec === sec.id;
              return (
                <button
                  key={sec.id}
                  type="button"
                  role="tab"
                  data-jarvis-id={`cmd-tab-${sec.id}`}
                  data-jarvis-label={sec.label}
                  aria-selected={active}
                  data-active={active ? "true" : "false"}
                  className={`tab-item inline-flex items-center gap-1.5 ${active ? "active" : ""}`}
                  onClick={() => setCommandSection(sec.id)}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {sec.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {activeSec === "chat" && (
        <div className="flex flex-col border border-[var(--line)] bg-[var(--void)]">
          <div className="max-h-[260px] flex-1 space-y-2 overflow-y-auto p-3.5 font-data text-[12px]">
            {transcripts.length === 0 && inlineCards.length === 0 ? (
              <div className="flex min-h-[140px] items-center justify-center font-data text-[10.5px] tracking-[0.12em] uppercase text-[var(--muted)]">
                AWAITING VOICE OR TEXT INPUT <TypingCursor />
              </div>
            ) : (
              <>
                {transcripts.map((item, idx) => {
                  const attachedCards = inlineCards.filter((c) =>
                    idx === 0 ? c.transcriptAnchor <= 1 : c.transcriptAnchor === idx + 1
                  );
                  const isUser = item.speaker === "user";
                  const isSystem = item.speaker === "system";
                  const isLast = idx === transcripts.length - 1;

                  return (
                    <div key={idx} className="space-y-1.5">
                      <div className="flex items-start gap-2.5 leading-relaxed">
                        <span
                          className="shrink-0 font-data text-[9.5px] tracking-[0.12em] uppercase pt-[2px] w-14"
                          style={{
                            color: isUser
                              ? "var(--second)"
                              : isSystem
                              ? "var(--muted)"
                              : "var(--signal)",
                          }}
                        >
                          {isUser ? "YOU" : isSystem ? "SYS" : "JARVIS"}
                        </span>
                        <span className="text-[var(--signal-dim)] shrink-0">&gt;</span>
                        <span className="min-w-0 flex-1 whitespace-pre-wrap break-words font-sans text-[13.5px] text-[var(--text)]">
                          {item.text}
                          {isLast && isBusy && (
                            <>
                              {" "}
                              <TypingCursor />
                            </>
                          )}
                        </span>
                      </div>
                      {attachedCards.map((card) => (
                        <div key={card.id} className="pl-[68px]">
                          <GenerativeChatCard card={card} onDismiss={dismissInlineCard} />
                        </div>
                      ))}
                    </div>
                  );
                })}
                {trailingCards.map((card) => (
                  <div key={card.id} className="pl-[68px]">
                    <GenerativeChatCard card={card} onDismiss={dismissInlineCard} />
                  </div>
                ))}
              </>
            )}
            <div ref={bottomRef} />
          </div>

          <form
            onSubmit={handleSend}
            className="flex items-center gap-2 border-t border-[var(--line)] bg-[var(--input-bg)] px-3 py-2"
          >
            <span className="font-hud text-[9.5px] font-semibold tracking-[0.16em] text-[var(--signal)] shrink-0">
              ASK JARVIS
            </span>
            <input
              type="text"
              data-jarvis-id="input-cmd-prompt"
              data-jarvis-label="Command prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Enter directive..."
              className="flex-1 bg-transparent px-2 py-1 font-data text-xs text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none"
            />
            <button
              type="submit"
              data-jarvis-id="btn-cmd-send"
              data-jarvis-label="Send message"
              disabled={sending || !prompt.trim()}
              className="btn btn-primary shrink-0"
            >
              <Send className="h-3 w-3" />
              SEND
            </button>
          </form>
        </div>
      )}

      {activeSec === "workspace" && <WorkspaceView />}
      {activeSec === "tools" && <ToolsStudioView />}
    </div>
  );
};
