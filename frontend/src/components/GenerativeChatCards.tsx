import React from "react";
import {
  Activity,
  AlarmClock,
  BookOpen,
  Calendar,
  CheckCircle2,
  CloudSun,
  ExternalLink,
  FolderOpen,
  Globe,
  Mail,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";
import type { GenerativeCardEvent } from "../types";

interface GenerativeChatCardProps {
  card: GenerativeCardEvent;
  onDismiss: (id: string) => void;
}

export const GenerativeChatCard: React.FC<GenerativeChatCardProps> = ({ card, onDismiss }) => {
  const { pushToast } = useJarvis();
  const data = card.data ?? {};
  const args =
    typeof data._args === "object" && data._args !== null
      ? (data._args as Record<string, unknown>)
      : {};

  // 1. Timer / Reminder Card
  if (card.tool_name === "manage_timer_alarm" || card.tool_name === "add_reminder") {
    const label =
      String(data.title || args.title || args.message || data.message || "Scheduled Alert");
    const triggerAt = String(data.trigger_at_local || data.when || args.remind_at || "");
    const mins = args.in_minutes ?? data.duration_minutes;

    return (
      <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3.5 text-xs">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            <AlarmClock className="h-4 w-4 text-[var(--accent)]" />
            <span>{label}</span>
          </div>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[var(--text-secondary)]">
          <span>
            {triggerAt
              ? `Scheduled for ${triggerAt}`
              : mins
              ? `Countdown set for ${String(mins)} minute(s)`
              : card.summary}
          </span>
          <span className="rounded-full bg-[var(--accent-glow)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent)]">
            Active in Right Now shelf
          </span>
        </div>
      </div>
    );
  }

  // 2. PC Health Card
  if (card.tool_name === "get_system_status") {
    const cpu = data.cpu_percent ?? "--";
    const ramPct = data.ram_percent ?? "--";
    const bat =
      typeof data.battery === "object" && data.battery !== null
        ? (data.battery as Record<string, unknown>)
        : null;

    return (
      <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3.5 text-xs space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            <Activity className="h-4 w-4 text-[var(--ok)]" />
            System Health Snapshot
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
        <div className="grid grid-cols-3 gap-2">
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-2.5">
            <div className="text-[var(--text-muted)]">CPU Load</div>
            <div className="tabular mt-0.5 text-sm font-bold text-[var(--text-primary)]">
              {String(cpu)}%
            </div>
          </div>
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-2.5">
            <div className="text-[var(--text-muted)]">Memory</div>
            <div className="tabular mt-0.5 text-sm font-bold text-[var(--text-primary)]">
              {String(ramPct)}%
            </div>
          </div>
          <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-2.5">
            <div className="text-[var(--text-muted)]">Power</div>
            <div className="tabular mt-0.5 text-sm font-bold text-[var(--text-primary)]">
              {bat && bat.percent !== undefined ? `${String(bat.percent)}%` : "AC"}
            </div>
          </div>
        </div>
      </div>
    );
  }

  // 3. Interactive Volume / Media Card
  if (card.tool_name === "audio_volume" || card.tool_name === "control_media") {
    const level = typeof data.volume === "number" ? data.volume : typeof data.level === "number" ? data.level : null;
    const isMuted = Boolean(data.muted);

    return (
      <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3.5 text-xs space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            {isMuted ? (
              <VolumeX className="h-4 w-4 text-[var(--danger)]" />
            ) : (
              <Volume2 className="h-4 w-4 text-[var(--accent)]" />
            )}
            {card.tool_name === "audio_volume"
              ? `Speaker Volume${level !== null ? ` • ${level}%` : ""}`
              : "Media Playback Controls"}
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {card.tool_name === "audio_volume" ? (
            <>
              <button
                type="button"
                onClick={() =>
                  void api("/api/pc/volume", { method: "POST", body: { muted: !isMuted } }).then(
                    () => pushToast(isMuted ? "Speaker unmuted" : "Speaker muted")
                  )
                }
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1 font-medium text-[var(--text-primary)]"
              >
                {isMuted ? "Unmute Speaker" : "Mute Speaker"}
              </button>
              {[25, 50, 75].map((pct) => (
                <button
                  key={pct}
                  type="button"
                  onClick={() =>
                    void api("/api/pc/volume", {
                      method: "POST",
                      body: { level: pct, muted: false },
                    }).then(() => pushToast(`Volume set to ${pct}%`))
                  }
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1 tabular font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  {pct}%
                </button>
              ))}
            </>
          ) : (
            <>
              {[
                { action: "previous", icon: SkipBack, label: "Previous" },
                { action: "play", icon: Play, label: "Play" },
                { action: "pause", icon: Pause, label: "Pause" },
                { action: "next", icon: SkipForward, label: "Next" },
              ].map((ctrl) => {
                const Icon = ctrl.icon;
                return (
                  <button
                    key={ctrl.action}
                    type="button"
                    aria-label={ctrl.label}
                    onClick={() =>
                      void api("/api/pc/media", {
                        method: "POST",
                        body: { action: ctrl.action },
                      }).then(() => pushToast(`Media: ${ctrl.label}`))
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-1 text-[var(--text-primary)] hover:border-[var(--border-accent)]"
                  >
                    <Icon className="h-3.5 w-3.5" /> {ctrl.label}
                  </button>
                );
              })}
            </>
          )}
        </div>
      </div>
    );
  }

  // 4. Weather / Web Search Card
  if (
    card.tool_name === "get_weather" ||
    card.tool_name === "web_search" ||
    card.tool_name === "fetch_webpage"
  ) {
    const location = data.location || args.location;
    const temp = data.temperature_c ?? data.temperature;
    const condition = data.condition || data.weather;
    const results = Array.isArray(data.results)
      ? (data.results as Array<Record<string, unknown>>)
      : [];

    return (
      <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3.5 text-xs space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            {card.tool_name === "get_weather" ? (
              <CloudSun className="h-4 w-4 text-[var(--warn)]" />
            ) : (
              <Globe className="h-4 w-4 text-[var(--accent)]" />
            )}
            {card.tool_name === "get_weather"
              ? `Weather${location ? ` • ${String(location)}` : ""}`
              : card.tool_name === "web_search"
              ? `Web Search: ${String(args.query ?? "")}`
              : `Web Summary: ${String(data.title ?? args.url ?? "Page")}`}
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        {card.tool_name === "get_weather" && (
          <div className="flex items-baseline gap-3">
            {temp !== undefined && (
              <span className="tabular text-lg font-bold text-[var(--text-primary)]">
                {String(temp)}°C
              </span>
            )}
            {Boolean(condition) && (
              <span className="text-[var(--text-secondary)]">{String(condition)}</span>
            )}
          </div>
        )}

        {results.length > 0 && (
          <div className="space-y-1.5">
            {results.slice(0, 3).map((r, i) => (
              <a
                key={`${String(r.url ?? i)}-${i}`}
                href={String(r.url ?? "#")}
                target="_blank"
                rel="noreferrer"
                className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] px-2.5 py-2 hover:border-[var(--border-accent)]"
              >
                <span className="truncate font-medium text-[var(--text-primary)]">
                  {String(r.title ?? r.url ?? "Result")}
                </span>
                <ExternalLink className="h-3 w-3 shrink-0 text-[var(--accent)]" />
              </a>
            ))}
          </div>
        )}
      </div>
    );
  }

  // 5. Docs Citation Card
  if (card.tool_name === "rag_search") {
    const matches = Array.isArray(data.matches)
      ? (data.matches as Array<Record<string, unknown>>)
      : [];

    return (
      <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-input)] p-3.5 text-xs space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            <BookOpen className="h-4 w-4 text-[var(--ok)]" />
            Local Document Sources
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
        {matches.length > 0 ? (
          <div className="space-y-1.5">
            {matches.slice(0, 2).map((m, idx) => (
              <div
                key={`${String(m.citation ?? idx)}-${idx}`}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] p-2.5"
              >
                <div className="font-medium text-[var(--accent)]">
                  {String(m.citation ?? "Source")}
                </div>
                <p className="mt-1 line-clamp-2 text-[var(--text-secondary)]">
                  {String(m.text ?? "")}
                </p>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-[var(--text-secondary)]">{card.summary}</p>
        )}
      </div>
    );
  }

  // 6. Gmail Inline Cards
  if (
    card.tool_name === "conn_gmail_list" ||
    card.tool_name === "conn_gmail_read" ||
    card.tool_name === "conn_gmail_send"
  ) {
    const msgs = Array.isArray(data.messages)
      ? (data.messages as Array<Record<string, unknown>>)
      : [];
    return (
      <div className="mt-2 border border-[var(--line)] bg-[var(--bg-input)] p-3 text-xs space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 font-mono font-semibold text-[var(--signal-hi)]">
            <Mail className="h-3.5 w-3.5 text-[var(--signal)]" />
            {card.tool_name === "conn_gmail_send"
              ? `Gmail Sent → ${String(args.to ?? "")}`
              : card.tool_name === "conn_gmail_read"
              ? String(data.subject ?? "Gmail Message")
              : `Gmail Inbox (${String(data.count ?? msgs.length)})`}
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--muted)] hover:text-[var(--text)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        {card.tool_name === "conn_gmail_send" && (
          <div className="flex items-center gap-1.5 text-[var(--ok)]">
            <CheckCircle2 className="h-3.5 w-3.5" /> Delivered ({String(data.subject ?? args.subject ?? "Message")})
          </div>
        )}

        {card.tool_name === "conn_gmail_read" && (
          <div className="space-y-1">
            <div className="font-mono text-[10px] text-[var(--second)]">
              FROM: {String(data.from ?? "")}
            </div>
            <div className="line-clamp-3 text-[var(--text)]">{String(data.body ?? card.summary)}</div>
          </div>
        )}

        {msgs.length > 0 && (
          <div className="space-y-1">
            {msgs.slice(0, 4).map((m, idx) => (
              <div
                key={`${String(m.id ?? idx)}-${idx}`}
                className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--void)]/50 px-2.5 py-1.5"
              >
                <div className="min-w-0">
                  <div className="truncate font-semibold text-[var(--text)]">
                    {String(m.subject ?? "(No subject)")}
                  </div>
                  <div className="truncate font-mono text-[10px] text-[var(--muted)]">
                    {String(m.from ?? "")}
                  </div>
                </div>
                {Boolean(m.unread) && <span className="hud-chip">NEW</span>}
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  // 7. Google Calendar & Drive Cards
  if (
    card.tool_name === "conn_gcal_list_events" ||
    card.tool_name === "conn_gcal_create_event" ||
    card.tool_name === "conn_gdrive_files"
  ) {
    const events = Array.isArray(data.events)
      ? (data.events as Array<Record<string, unknown>>)
      : [];
    const files = Array.isArray(data.files)
      ? (data.files as Array<Record<string, unknown>>)
      : [];
    return (
      <div className="mt-2 border border-[var(--line)] bg-[var(--bg-input)] p-3 text-xs space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 font-mono font-semibold text-[var(--signal-hi)]">
            {card.tool_name === "conn_gdrive_files" ? (
              <FolderOpen className="h-3.5 w-3.5 text-[var(--second)]" />
            ) : (
              <Calendar className="h-3.5 w-3.5 text-[var(--signal)]" />
            )}
            {card.tool_name === "conn_gcal_create_event"
              ? `Event Scheduled: ${String(data.summary ?? args.summary ?? "")}`
              : card.tool_name === "conn_gdrive_files"
              ? `Google Drive (${String(data.count ?? files.length)})`
              : `Google Calendar (${String(data.count ?? events.length)})`}
          </span>
          <button
            type="button"
            aria-label="Hide card"
            onClick={() => onDismiss(card.id)}
            className="text-[var(--muted)] hover:text-[var(--text)]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        {events.slice(0, 4).map((ev, idx) => (
          <div
            key={`${String(ev.id ?? idx)}-${idx}`}
            className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--void)]/50 px-2.5 py-1.5"
          >
            <span className="truncate font-medium text-[var(--text)]">{String(ev.summary ?? "")}</span>
            <span className="shrink-0 font-mono text-[10px] text-[var(--second)]">
              {String(ev.start ?? "").slice(0, 16)}
            </span>
          </div>
        ))}

        {files.slice(0, 4).map((f, idx) => (
          <div
            key={`${String(f.id ?? idx)}-${idx}`}
            className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--void)]/50 px-2.5 py-1.5"
          >
            <span className="truncate font-medium text-[var(--text)]">{String(f.name ?? "")}</span>
            <span className="shrink-0 font-mono text-[10px] text-[var(--muted)]">
              {String(f.mime_type ?? "").split(".").pop()}
            </span>
          </div>
        ))}
      </div>
    );
  }

  return null;
};
