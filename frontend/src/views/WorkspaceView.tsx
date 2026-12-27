import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Archive,
  Calendar,
  CheckCircle2,
  Download,
  FileText,
  FolderOpen,
  Inbox,
  KeyRound,
  LogOut,
  Mail,
  PenSquare,
  Plus,
  RefreshCw,
  Reply,
  Search,
  Send,
  Star,
  Trash2,
  Users,
} from "lucide-react";
import { api } from "../api";
import { useJarvis } from "../store";

interface WorkspaceAuthStatus {
  enabled: boolean;
  configured: boolean;
  oauth_connected: boolean;
  has_client_id: boolean;
  has_refresh_token: boolean;
  app_password_configured: boolean;
  gmail_address: string;
  active_mode: string;
  calendar_ready: boolean;
  drive_ready: boolean;
}

interface GmailMsgSummary {
  id: string;
  thread_id?: string;
  from: string;
  subject: string;
  date: string;
  snippet: string;
  unread?: boolean;
  starred?: boolean;
  labels?: string[];
  draft_id?: string;
}

interface GmailAttachment {
  filename: string;
  mime_type: string;
  size_bytes: number;
}

interface GmailMsgDetail extends GmailMsgSummary {
  to?: string;
  cc?: string;
  body?: string;
  message_id_header?: string;
  attachments?: GmailAttachment[];
  thread_messages?: GmailMsgDetail[];
}

interface CalendarEvent {
  id: string;
  summary: string;
  start: string;
  end: string;
  location?: string;
  description?: string;
  htmlLink?: string;
}

interface DriveFile {
  id: string;
  name: string;
  mime_type: string;
  size?: string;
  modified_time?: string;
  web_view_link?: string;
}

interface ContactItem {
  name: string;
  email: string;
  phone: string;
}

interface TaskItem {
  id: string;
  title: string;
  status: string;
  due?: string;
  notes?: string;
}

type WorkspaceSubTab = "inbox" | "compose" | "calendar" | "drive_tasks" | "auth";

interface WorkspaceViewProps {
  mobile?: boolean;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({ mobile = false }) => {
  const { pushToast, refreshSnapshot } = useJarvis();
  const [subTab, setSubTab] = useState<WorkspaceSubTab>("inbox");
  const [status, setStatus] = useState<WorkspaceAuthStatus | null>(null);
  const [busy, setBusy] = useState(false);

  // Inbox / Reader state
  const [folderLabel, setFolderLabel] = useState("INBOX");
  const [mailQuery, setMailQuery] = useState("");
  const [messages, setMessages] = useState<GmailMsgSummary[]>([]);
  const [selectedMsg, setSelectedMsg] = useState<GmailMsgDetail | null>(null);
  const [mailError, setMailError] = useState("");

  // Compose & Drafts state
  const [drafts, setDrafts] = useState<GmailMsgSummary[]>([]);
  const [editingDraftId, setEditingDraftId] = useState("");
  const [composeTo, setComposeTo] = useState("");
  const [composeCc, setComposeCc] = useState("");
  const [composeSubject, setComposeSubject] = useState("");
  const [composeBody, setComposeBody] = useState("");
  const [replyToHeader, setReplyToHeader] = useState("");
  const [replyThreadId, setReplyThreadId] = useState("");

  // Calendar state
  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [evSummary, setEvSummary] = useState("");
  const [evStart, setEvStart] = useState("");
  const [evEnd, setEvEnd] = useState("");
  const [evLocation, setEvLocation] = useState("");

  // Drive, Contacts, Tasks state
  const [driveQuery, setDriveQuery] = useState("");
  const [driveFiles, setDriveFiles] = useState<DriveFile[]>([]);
  const [drivePreview, setDrivePreview] = useState<{ name: string; content: string } | null>(null);
  const [contactQuery, setContactQuery] = useState("");
  const [contacts, setContacts] = useState<ContactItem[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [newTaskTitle, setNewTaskTitle] = useState("");

  // Auth setup state
  const [gmailAddress, setGmailAddress] = useState("");
  const [gmailAppPassword, setGmailAppPassword] = useState("");
  const [oauthClientId, setOauthClientId] = useState("");
  const [oauthClientSecret, setOauthClientSecret] = useState("");

  const loadStatus = useCallback(async () => {
    try {
      const st = await api<WorkspaceAuthStatus>("/api/workspace/status");
      setStatus(st);
      if (st.gmail_address && !gmailAddress) {
        setGmailAddress(st.gmail_address);
      }
      return st;
    } catch {
      return null;
    }
  }, [gmailAddress]);

  const loadInbox = useCallback(
    async (lbl = folderLabel, q = mailQuery) => {
      setBusy(true);
      setMailError("");
      try {
        const params = new URLSearchParams({ label: lbl, q, max_results: "15" });
        const res = await api<{ success?: boolean; error?: string; messages?: GmailMsgSummary[] }>(
          `/api/workspace/gmail/messages?${params.toString()}`
        );
        if (res.success === false) {
          setMailError(res.error || "Could not load Gmail messages.");
          setMessages([]);
        } else {
          setMessages(res.messages ?? []);
        }
      } catch (err) {
        setMailError(err instanceof Error ? err.message : "Gmail fetch failed");
      } finally {
        setBusy(false);
      }
    },
    [folderLabel, mailQuery]
  );

  const openMessage = async (msgId: string) => {
    setBusy(true);
    try {
      const res = await api<{ success?: boolean; error?: string } & GmailMsgDetail>(
        `/api/workspace/gmail/message/${encodeURIComponent(msgId)}?include_thread=true`
      );
      if (res.success === false) {
        pushToast(res.error || "Failed reading message", "error");
        return;
      }
      setSelectedMsg(res);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed reading message", "error");
    } finally {
      setBusy(false);
    }
  };

  const loadDrafts = useCallback(async () => {
    try {
      const res = await api<{ success?: boolean; drafts?: GmailMsgSummary[] }>(
        "/api/workspace/gmail/drafts"
      );
      if (res.success !== false) {
        setDrafts(res.drafts ?? []);
      }
    } catch {
      /* ignore draft poll error */
    }
  }, []);

  const loadCalendar = useCallback(async () => {
    try {
      const res = await api<{ success?: boolean; events?: CalendarEvent[]; error?: string }>(
        "/api/workspace/calendar?max_results=15"
      );
      if (res.success === false && res.error) {
        pushToast(res.error, "warning");
      } else {
        setEvents(res.events ?? []);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Calendar fetch failed", "error");
    }
  }, [pushToast]);

  const loadDriveAndTasks = useCallback(async () => {
    try {
      const [drv, tsk, cnt] = await Promise.all([
        api<{ success?: boolean; files?: DriveFile[] }>(
          `/api/workspace/drive?q=${encodeURIComponent(driveQuery)}`
        ),
        api<{ success?: boolean; tasks?: TaskItem[] }>(
          "/api/workspace/contacts_tasks?action=list_tasks"
        ),
        api<{ success?: boolean; contacts?: ContactItem[] }>(
          `/api/workspace/contacts_tasks?action=search_contacts&q=${encodeURIComponent(contactQuery)}`
        ),
      ]);
      if (drv.success !== false) setDriveFiles(drv.files ?? []);
      if (tsk.success !== false) setTasks(tsk.tasks ?? []);
      if (cnt.success !== false) setContacts(cnt.contacts ?? []);
    } catch {
      /* ignore background workspace poll */
    }
  }, [contactQuery, driveQuery]);

  const initializedRef = useRef(false);

  useEffect(() => {
    if (initializedRef.current) return;
    initializedRef.current = true;
    void loadStatus().then((st) => {
      if (st?.enabled && st?.configured) {
        void loadInbox("INBOX", "");
      }
    });
  }, [loadStatus, loadInbox]);

  const handleTriage = async (messageId: string, action: string) => {
    try {
      const res = await api<{ success?: boolean; error?: string }>("/api/workspace/gmail/modify", {
        method: "POST",
        body: { message_id: messageId, action },
      });
      if (res.success === false) {
        pushToast(res.error || "Action cancelled or failed", "warning");
        return;
      }
      pushToast(`Email updated (${action})`, "success");
      await loadInbox();
      if (action === "trash" || action === "delete" || action === "archive") {
        setSelectedMsg(null);
      } else if (selectedMsg?.id === messageId) {
        await openMessage(messageId);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Gmail update failed", "error");
    }
  };

  const handleSendEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!composeTo.trim() || !composeSubject.trim() || !composeBody.trim()) {
      pushToast("Provide To, Subject, and Body.", "warning");
      return;
    }
    setBusy(true);
    try {
      const res = await api<{ success?: boolean; error?: string }>("/api/workspace/gmail/send", {
        method: "POST",
        body: {
          to: composeTo.trim(),
          cc: composeCc.trim(),
          subject: composeSubject.trim(),
          body: composeBody,
          reply_to_message_id: replyToHeader,
          thread_id: replyThreadId,
        },
      });
      if (res.success === false) {
        pushToast(res.error || "Email send cancelled or failed", "warning");
        return;
      }
      pushToast("Email sent via Gmail!", "success");
      setComposeTo("");
      setComposeCc("");
      setComposeSubject("");
      setComposeBody("");
      setReplyToHeader("");
      setReplyThreadId("");
      setEditingDraftId("");
      setSubTab("inbox");
      await loadInbox();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Send failed", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDraft = async () => {
    setBusy(true);
    try {
      const res = await api<{ success?: boolean; error?: string; draft_id?: string }>(
        "/api/workspace/gmail/draft",
        {
          method: "POST",
          body: {
            action: editingDraftId ? "update" : "create",
            draft_id: editingDraftId,
            to: composeTo.trim(),
            cc: composeCc.trim(),
            subject: composeSubject.trim(),
            body: composeBody,
          },
        }
      );
      if (res.success === false) {
        pushToast(res.error || "Could not save draft", "error");
        return;
      }
      if (res.draft_id) setEditingDraftId(res.draft_id);
      pushToast("Draft saved to Gmail", "success");
      await loadDrafts();
    } finally {
      setBusy(false);
    }
  };

  const handleSaveAppPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gmailAddress.trim() || !gmailAppPassword.trim()) {
      pushToast("Enter your Gmail address and 16-char App Password.", "warning");
      return;
    }
    setBusy(true);
    try {
      await api("/api/gallery/action", {
        method: "POST",
        body: {
          preset_id: "google_workspace",
          action: "secrets",
          values: {
            GMAIL_ADDRESS: gmailAddress.trim(),
            GMAIL_APP_PASSWORD: gmailAppPassword.replace(/\s+/g, ""),
          },
        },
      });
      await api("/api/gallery/action", {
        method: "POST",
        body: { preset_id: "google_workspace", action: "toggle", enabled: true },
      });
      setGmailAppPassword("");
      await refreshSnapshot();
      await loadStatus();
      pushToast("Gmail App Password saved cleanly in DPAPI vault & enabled.", "success");
      setSubTab("inbox");
      await loadInbox("INBOX", "");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed saving App Password", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleStartOAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      if (oauthClientId.trim() || oauthClientSecret.trim()) {
        await api("/api/gallery/action", {
          method: "POST",
          body: {
            preset_id: "google_workspace",
            action: "secrets",
            values: {
              ...(oauthClientId.trim() ? { GOOGLE_OAUTH_CLIENT_ID: oauthClientId.trim() } : {}),
              ...(oauthClientSecret.trim()
                ? { GOOGLE_OAUTH_CLIENT_SECRET: oauthClientSecret.trim() }
                : {}),
            },
          },
        });
      }
      await api("/api/gallery/action", {
        method: "POST",
        body: {
          preset_id: "google_workspace",
          action: "google_oauth",
          client_id: oauthClientId.trim() || undefined,
          client_secret: oauthClientSecret.trim() || undefined,
          open_browser: true,
        },
      });
      await refreshSnapshot();
      await loadStatus();
      pushToast("Google OAuth2 connected (Gmail, Calendar, Drive, Contacts, Tasks).", "success");
      setSubTab("inbox");
      await loadInbox("INBOX", "");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Google OAuth2 failed", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleDisconnect = async () => {
    try {
      await api("/api/gallery/action", {
        method: "POST",
        body: { preset_id: "google_workspace", action: "google_disconnect" },
      });
      await refreshSnapshot();
      await loadStatus();
      setMessages([]);
      setSelectedMsg(null);
      pushToast("Google Workspace disconnected cleanly.", "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Disconnect failed", "error");
    }
  };

  const modeBadge = status?.oauth_connected
    ? "OAUTH2 FULL WORKSPACE"
    : status?.app_password_configured
    ? "IMAP/SMTP APP PASSWORD"
    : "NOT CONFIGURED";

  return (
    <div className="flex h-full flex-col gap-2.5 text-xs">
      {/* Top Sub-Navigation Bar */}
      <div
        className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--line)] pb-2"
        data-interactive="true"
      >
        <div className="flex flex-wrap gap-1">
          {(
            [
              { id: "inbox", label: "INBOX & THREADS", icon: Inbox },
              { id: "compose", label: "COMPOSE / DRAFTS", icon: PenSquare },
              { id: "calendar", label: "CALENDAR", icon: Calendar },
              { id: "drive_tasks", label: "DRIVE & TASKS", icon: FolderOpen },
              { id: "auth", label: "CONNECT / AUTH", icon: KeyRound },
            ] as const
          ).map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                className={`hud-btn ${subTab === t.id ? "primary" : ""}`}
                onClick={() => {
                  setSubTab(t.id);
                  if (t.id === "compose") void loadDrafts();
                  if (t.id === "calendar") void loadCalendar();
                  if (t.id === "drive_tasks") void loadDriveAndTasks();
                }}
              >
                <Icon className="h-3 w-3" /> {t.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
          {status?.gmail_address && (
            <span className="text-[var(--second)]">{status.gmail_address}</span>
          )}
          <span className={`hud-chip ${status?.configured && status?.enabled ? "" : "muted"}`}>
            {modeBadge}
          </span>
        </div>
      </div>

      {/* Onboarding CTA banner when unconfigured */}
      {status && (!status.configured || !status.enabled) && subTab !== "auth" && (
        <div className="flex flex-wrap items-center justify-between gap-2 border border-[var(--warn)]/60 bg-[var(--warn)]/10 px-3 py-2">
          <span className="text-[var(--text)]">
            Connect your Gmail with a 16-char <b>App Password</b> (30 seconds) or <b>Google OAuth2</b>{" "}
            to unlock real email, calendar, Drive, contacts &amp; tasks.
          </span>
          <button
            type="button"
            className="hud-btn primary"
            onClick={() => setSubTab("auth")}
          >
            <KeyRound className="h-3 w-3" /> SETUP WORKSPACE
          </button>
        </div>
      )}

      {/* 1. INBOX & THREADS */}
      {subTab === "inbox" && (
        <div
          className={`grid flex-1 min-h-0 gap-3 ${
            mobile ? "grid-cols-1" : "grid-cols-12"
          }`}
        >
          {/* Left pane: folder chips + search + list */}
          <div
            className={`${mobile && selectedMsg ? "hidden" : "flex"} ${
              mobile ? "min-w-0" : "col-span-5 min-w-0"
            } flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-2.5 min-h-0`}
          >
            <div className="flex flex-wrap gap-1">
              {["INBOX", "UNREAD", "STARRED", "SENT", "DRAFTS"].map((lbl) => (
                <button
                  key={lbl}
                  type="button"
                  className={`hud-btn ${folderLabel === lbl ? "primary" : ""}`}
                  onClick={() => {
                    setFolderLabel(lbl);
                    void loadInbox(lbl, mailQuery);
                  }}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void loadInbox(folderLabel, mailQuery);
              }}
              className="flex gap-1"
            >
              <input
                type="text"
                value={mailQuery}
                onChange={(e) => setMailQuery(e.target.value)}
                placeholder="Search Gmail (e.g. invoice, from:...)"
                className="hud-input flex-1 py-1 text-xs"
              />
              <button type="submit" className="hud-btn primary" disabled={busy}>
                <Search className="h-3 w-3" />
              </button>
              <button
                type="button"
                className="hud-btn"
                onClick={() => void loadInbox(folderLabel, mailQuery)}
                disabled={busy}
              >
                <RefreshCw className="h-3 w-3" />
              </button>
            </form>

            {mailError && (
              <div className="border border-[var(--danger)]/50 bg-[var(--danger)]/10 p-2 font-mono text-[10.5px] text-[var(--danger)]">
                {mailError}
              </div>
            )}

            <div className="flex-1 space-y-1.5 overflow-y-auto pr-1">
              {messages.length === 0 && !mailError && (
                <div className="py-8 text-center font-mono text-[11px] text-[var(--muted)]">
                  No messages in {folderLabel}.
                </div>
              )}
              {messages.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => void openMessage(m.id)}
                  className={`w-full border p-2 text-left transition-colors ${
                    selectedMsg?.id === m.id
                      ? "border-[var(--signal)] bg-[var(--accent-glow)]"
                      : "border-[var(--line)] bg-[var(--bg-input)] hover:border-[var(--signal-dim)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-semibold text-[var(--text)]">
                      {m.unread && (
                        <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-[var(--signal-hi)]" />
                      )}
                      {m.from || "(Unknown sender)"}
                    </span>
                    <span className="shrink-0 font-mono text-[9.5px] text-[var(--muted)]">
                      {m.starred ? "★ " : ""}
                      {m.date.slice(0, 16)}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate font-medium text-[var(--signal-hi)]">
                    {m.subject || "(No subject)"}
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-[var(--muted)]">{m.snippet}</div>
                </button>
              ))}
            </div>
          </div>

          {/* Right pane: Full Email Reader & Actions */}
          <div
            className={`${mobile && !selectedMsg ? "hidden" : "flex"} ${
              mobile ? "min-w-0" : "col-span-7 min-w-0"
            } flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3 min-h-0`}
          >
            {!selectedMsg ? (
              <div className="flex flex-1 flex-col items-center justify-center gap-2 font-mono text-[11px] text-[var(--muted)]">
                <Mail className="h-6 w-6 text-[var(--signal-dim)]" />
                Select a Gmail message on the left to read body, thread &amp; attachments.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--line)] pb-2">
                  <div className="min-w-0">
                    {mobile && (
                      <button
                        type="button"
                        className="hud-btn mb-1.5"
                        onClick={() => setSelectedMsg(null)}
                      >
                        &larr; BACK TO INBOX
                      </button>
                    )}
                    <div className="text-sm font-semibold text-[var(--signal-hi)]">
                      {selectedMsg.subject || "(No subject)"}
                    </div>
                    <div className="font-mono text-[10px] text-[var(--second)]">
                      FROM: {selectedMsg.from} {selectedMsg.to ? `· TO: ${selectedMsg.to}` : ""}
                    </div>
                    <div className="font-mono text-[9.5px] text-[var(--muted)]">
                      {selectedMsg.date}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    <button
                      type="button"
                      className="hud-btn primary"
                      onClick={() => {
                        setComposeTo(selectedMsg.from);
                        setComposeSubject(
                          selectedMsg.subject.toLowerCase().startsWith("re:")
                            ? selectedMsg.subject
                            : `Re: ${selectedMsg.subject}`
                        );
                        setReplyToHeader(selectedMsg.message_id_header || "");
                        setReplyThreadId(selectedMsg.thread_id || "");
                        setSubTab("compose");
                      }}
                    >
                      <Reply className="h-3 w-3" /> REPLY
                    </button>
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() =>
                        void handleTriage(
                          selectedMsg.id,
                          selectedMsg.unread ? "mark_read" : "mark_unread"
                        )
                      }
                    >
                      {selectedMsg.unread ? "MARK READ" : "UNREAD"}
                    </button>
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() =>
                        void handleTriage(selectedMsg.id, selectedMsg.starred ? "unstar" : "star")
                      }
                    >
                      <Star className="h-3 w-3" /> {selectedMsg.starred ? "UNSTAR" : "STAR"}
                    </button>
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() => void handleTriage(selectedMsg.id, "archive")}
                    >
                      <Archive className="h-3 w-3" /> ARCHIVE
                    </button>
                    <button
                      type="button"
                      className="hud-btn danger"
                      onClick={() => void handleTriage(selectedMsg.id, "trash")}
                    >
                      <Trash2 className="h-3 w-3" /> TRASH
                    </button>
                  </div>
                </div>

                {/* Attachments */}
                {selectedMsg.attachments && selectedMsg.attachments.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 border-b border-[var(--line)] pb-2">
                    {selectedMsg.attachments.map((att) => (
                      <button
                        key={att.filename}
                        type="button"
                        className="hud-btn"
                        onClick={async () => {
                          const res = await api<{
                            success?: boolean;
                            error?: string;
                            saved_attachment?: { saved_path: string };
                          }>("/api/workspace/gmail/attachment", {
                            method: "POST",
                            body: {
                              message_id: selectedMsg.id,
                              attachment_name: att.filename,
                              index_to_rag: true,
                            },
                          });
                          if (res.success === false) {
                            pushToast(res.error || "Attachment blocked or denied", "warning");
                          } else {
                            pushToast(
                              `Saved ${att.filename} to ${res.saved_attachment?.saved_path || "downloads"}`,
                              "success"
                            );
                          }
                        }}
                      >
                        <Download className="h-3 w-3" /> {att.filename} (
                        {Math.max(1, Math.round(att.size_bytes / 1024))} KB)
                      </button>
                    ))}
                  </div>
                )}

                <div className="flex-1 overflow-y-auto whitespace-pre-wrap bg-[var(--bg-input)] p-3 text-xs leading-relaxed text-[var(--text)]">
                  {selectedMsg.body || selectedMsg.snippet}
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* 2. COMPOSE & DRAFTS */}
      {subTab === "compose" && (
        <div className="grid flex-1 min-h-0 grid-cols-1 gap-3 md:grid-cols-12">
          <form
            onSubmit={handleSendEmail}
            className="md:col-span-8 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3"
          >
            <div className="font-mono text-[10.5px] font-semibold text-[var(--signal-hi)]">
              COMPOSE GMAIL MESSAGE {editingDraftId ? `(DRAFT ${editingDraftId})` : ""}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={composeTo}
                onChange={(e) => setComposeTo(e.target.value)}
                placeholder="To: recipient@example.com"
                className="hud-input text-xs"
              />
              <input
                type="text"
                value={composeCc}
                onChange={(e) => setComposeCc(e.target.value)}
                placeholder="Cc: (optional)"
                className="hud-input text-xs"
              />
            </div>
            <input
              type="text"
              value={composeSubject}
              onChange={(e) => setComposeSubject(e.target.value)}
              placeholder="Subject..."
              className="hud-input text-xs"
            />
            <textarea
              value={composeBody}
              onChange={(e) => setComposeBody(e.target.value)}
              placeholder="Write your message (sending prompts Tier-2 confirmation)..."
              rows={8}
              className="hud-input flex-1 text-xs"
            />
            <div className="flex flex-wrap justify-between gap-2">
              <button
                type="button"
                className="hud-btn"
                disabled={busy}
                onClick={() => void handleSaveDraft()}
              >
                SAVE DRAFT (TIER 1)
              </button>
              <button type="submit" className="hud-btn primary" disabled={busy}>
                <Send className="h-3 w-3" /> SEND EMAIL (TIER 2 CONFIRM)
              </button>
            </div>
          </form>

          <div className="md:col-span-4 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3 min-h-0">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--second)]">
              <span>SAVED DRAFTS ({drafts.length})</span>
              <button type="button" className="hud-btn" onClick={() => void loadDrafts()}>
                <RefreshCw className="h-3 w-3" />
              </button>
            </div>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {drafts.map((d) => {
                const did = d.draft_id || d.id;
                return (
                  <div
                    key={did}
                    className="space-y-1 border border-[var(--line)] bg-[var(--bg-input)] p-2"
                  >
                    <div className="truncate font-semibold text-[var(--text)]">
                      {d.subject || "(No subject)"}
                    </div>
                    <div className="truncate text-[11px] text-[var(--muted)]">{d.snippet}</div>
                    <div className="flex gap-1">
                      <button
                        type="button"
                        className="hud-btn primary"
                        onClick={async () => {
                          const det = await api<{ success?: boolean } & GmailMsgDetail>(
                            "/api/workspace/gmail/draft",
                            { method: "POST", body: { action: "get", draft_id: did } }
                          );
                          if (det.success !== false) {
                            setEditingDraftId(did);
                            setComposeTo(det.to || "");
                            setComposeCc(det.cc || "");
                            setComposeSubject(det.subject || "");
                            setComposeBody(det.body || "");
                          }
                        }}
                      >
                        LOAD
                      </button>
                      <button
                        type="button"
                        className="hud-btn danger"
                        onClick={async () => {
                          const res = await api<{ success?: boolean; error?: string }>(
                            "/api/workspace/gmail/draft",
                            { method: "POST", body: { action: "delete", draft_id: did } }
                          );
                          if (res.success === false) {
                            pushToast(res.error || "Draft delete declined", "warning");
                          } else {
                            await loadDrafts();
                          }
                        }}
                      >
                        DELETE
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* 3. CALENDAR */}
      {subTab === "calendar" && (
        <div className="grid flex-1 min-h-0 grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-7 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3 min-h-0">
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5 font-mono text-[10px] font-semibold text-[var(--signal-hi)]">
              <span>UPCOMING GOOGLE CALENDAR EVENTS ({events.length})</span>
              <button type="button" className="hud-btn" onClick={() => void loadCalendar()}>
                <RefreshCw className="h-3 w-3" /> SYNC
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {events.length === 0 ? (
                <div className="py-6 text-center font-mono text-[11px] text-[var(--muted)]">
                  No upcoming events loaded (requires Google OAuth2 sign-in).
                </div>
              ) : (
                events.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] p-2.5"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-[var(--text)]">{ev.summary}</div>
                      <div className="font-mono text-[10px] text-[var(--second)]">
                        {ev.start} &rarr; {ev.end}
                      </div>
                      {ev.location && (
                        <div className="text-[11px] text-[var(--muted)]">{ev.location}</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="hud-btn danger"
                      onClick={async () => {
                        const res = await api<{ success?: boolean; error?: string }>(
                          "/api/workspace/calendar",
                          { method: "POST", body: { action: "delete", event_id: ev.id } }
                        );
                        if (res.success === false) {
                          pushToast(res.error || "Event delete declined", "warning");
                        } else {
                          pushToast("Calendar event deleted", "success");
                          await loadCalendar();
                        }
                      }}
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const res = await api<{ success?: boolean; error?: string }>(
                "/api/workspace/calendar",
                {
                  method: "POST",
                  body: {
                    action: "create",
                    summary: evSummary.trim(),
                    start_iso: evStart.trim(),
                    end_iso: evEnd.trim(),
                    location: evLocation.trim(),
                  },
                }
              );
              if (res.success === false) {
                pushToast(res.error || "Create event declined/failed", "warning");
              } else {
                pushToast("Calendar event created!", "success");
                setEvSummary("");
                setEvLocation("");
                await loadCalendar();
              }
            }}
            className="md:col-span-5 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3"
          >
            <div className="font-mono text-[10px] font-semibold text-[var(--second)]">
              CREATE CALENDAR EVENT (TIER 2 CONFIRM)
            </div>
            <input
              type="text"
              value={evSummary}
              onChange={(e) => setEvSummary(e.target.value)}
              placeholder="Event title (e.g. Architecture Review)"
              className="hud-input text-xs"
            />
            <input
              type="text"
              value={evStart}
              onChange={(e) => setEvStart(e.target.value)}
              placeholder="Start RFC3339 (e.g. 2026-12-26T10:00:00+05:30)"
              className="hud-input text-xs"
            />
            <input
              type="text"
              value={evEnd}
              onChange={(e) => setEvEnd(e.target.value)}
              placeholder="End RFC3339 (e.g. 2026-12-26T11:00:00+05:30)"
              className="hud-input text-xs"
            />
            <input
              type="text"
              value={evLocation}
              onChange={(e) => setEvLocation(e.target.value)}
              placeholder="Location / Meet link (optional)"
              className="hud-input text-xs"
            />
            <button type="submit" className="hud-btn primary mt-auto">
              <Plus className="h-3 w-3" /> CREATE EVENT
            </button>
          </form>
        </div>
      )}

      {/* 4. DRIVE, CONTACTS & TASKS */}
      {subTab === "drive_tasks" && (
        <div className="grid flex-1 min-h-0 grid-cols-1 gap-3 md:grid-cols-12">
          {/* Drive Files */}
          <div className="md:col-span-6 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3 min-h-0">
            <div className="flex gap-1">
              <input
                type="text"
                value={driveQuery}
                onChange={(e) => setDriveQuery(e.target.value)}
                placeholder="Search Google Drive files..."
                className="hud-input flex-1 py-1 text-xs"
              />
              <button type="button" className="hud-btn primary" onClick={() => void loadDriveAndTasks()}>
                <Search className="h-3 w-3" />
              </button>
            </div>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {driveFiles.map((f) => (
                <div
                  key={f.id}
                  className="flex items-center justify-between gap-2 border border-[var(--line)] bg-[var(--bg-input)] p-2"
                >
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-[var(--text)]">
                      <FileText className="mr-1 inline h-3 w-3 text-[var(--signal)]" />
                      {f.name}
                    </div>
                    <div className="truncate font-mono text-[9.5px] text-[var(--muted)]">
                      {f.mime_type}
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={async () => {
                        const res = await api<{ success?: boolean; content?: string; error?: string }>(
                          "/api/workspace/drive",
                          { method: "POST", body: { action: "download_text", file_id: f.id } }
                        );
                        if (res.success === false) {
                          pushToast(res.error || "Could not read Drive file", "warning");
                        } else {
                          setDrivePreview({ name: f.name, content: res.content || "(Binary file)" });
                        }
                      }}
                    >
                      READ
                    </button>
                    <button
                      type="button"
                      className="hud-btn primary"
                      onClick={async () => {
                        const res = await api<{
                          success?: boolean;
                          saved_path?: string;
                          rag_indexed_chunks?: number;
                          error?: string;
                        }>("/api/workspace/drive", {
                          method: "POST",
                          body: {
                            action: "download_text",
                            file_id: f.id,
                            filename: f.name,
                            index_to_rag: true,
                          },
                        });
                        if (res.success === false) {
                          pushToast(res.error || "Download cancelled/failed", "warning");
                        } else {
                          pushToast(
                            `Saved ${f.name} (${res.rag_indexed_chunks ?? 0} RAG chunks)`,
                            "success"
                          );
                        }
                      }}
                    >
                      SAVE + RAG
                    </button>
                  </div>
                </div>
              ))}
              {drivePreview && (
                <div className="border border-[var(--signal)]/50 bg-[var(--void)] p-2">
                  <div className="mb-1 flex justify-between font-mono text-[10px] text-[var(--signal-hi)]">
                    <span>PREVIEW: {drivePreview.name}</span>
                    <button type="button" onClick={() => setDrivePreview(null)}>
                      CLOSE
                    </button>
                  </div>
                  <div className="max-h-28 overflow-y-auto whitespace-pre-wrap text-[11px] text-[var(--text)]">
                    {drivePreview.content}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Contacts & Google Tasks */}
          <div className="md:col-span-6 min-w-0 flex flex-col gap-2 border border-[var(--line)] bg-[var(--void)]/45 p-3 min-h-0">
            <div className="font-mono text-[10px] font-semibold text-[var(--second)]">
              GOOGLE TASKS &amp; CONTACTS
            </div>
            <div className="flex gap-1">
              <input
                type="text"
                value={newTaskTitle}
                onChange={(e) => setNewTaskTitle(e.target.value)}
                placeholder="New Google Task..."
                className="hud-input flex-1 py-1 text-xs"
              />
              <button
                type="button"
                className="hud-btn primary"
                onClick={async () => {
                  if (!newTaskTitle.trim()) return;
                  const res = await api<{ success?: boolean; error?: string }>(
                    "/api/workspace/contacts_tasks",
                    {
                      method: "POST",
                      body: { action: "create_task", title: newTaskTitle.trim() },
                    }
                  );
                  if (res.success === false) {
                    pushToast(res.error || "Task creation failed", "warning");
                  } else {
                    setNewTaskTitle("");
                    await loadDriveAndTasks();
                  }
                }}
              >
                <Plus className="h-3 w-3" /> ADD TASK
              </button>
            </div>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {tasks.map((t) => (
                <div
                  key={t.id}
                  className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-2.5 py-1.5"
                >
                  <span
                    className={
                      t.status === "completed"
                        ? "line-through text-[var(--muted)]"
                        : "text-[var(--text)]"
                    }
                  >
                    {t.title}
                  </span>
                  <div className="flex gap-1">
                    {t.status !== "completed" && (
                      <button
                        type="button"
                        className="hud-btn"
                        onClick={() =>
                          void api("/api/workspace/contacts_tasks", {
                            method: "POST",
                            body: { action: "complete_task", task_id: t.id },
                          }).then(() => loadDriveAndTasks())
                        }
                      >
                        <CheckCircle2 className="h-3 w-3" />
                      </button>
                    )}
                    <button
                      type="button"
                      className="hud-btn danger"
                      onClick={() =>
                        void api("/api/workspace/contacts_tasks", {
                          method: "POST",
                          body: { action: "delete_task", task_id: t.id },
                        }).then(() => loadDriveAndTasks())
                      }
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              ))}

              <div className="pt-2 font-mono text-[10px] text-[var(--second)]">
                <Users className="mr-1 inline h-3 w-3" /> CONTACTS SEARCH
              </div>
              <div className="flex gap-1">
                <input
                  type="text"
                  value={contactQuery}
                  onChange={(e) => setContactQuery(e.target.value)}
                  placeholder="Filter contacts by name/email..."
                  className="hud-input flex-1 py-1 text-xs"
                />
                <button type="button" className="hud-btn" onClick={() => void loadDriveAndTasks()}>
                  <Search className="h-3 w-3" />
                </button>
              </div>
              {contacts.map((c, idx) => (
                <div
                  key={`${c.email}-${idx}`}
                  className="flex items-center justify-between border border-[var(--line)] bg-[var(--bg-input)] px-2.5 py-1.5"
                >
                  <div>
                    <div className="font-semibold text-[var(--text)]">{c.name || "(No name)"}</div>
                    <div className="font-mono text-[10px] text-[var(--second)]">{c.email}</div>
                  </div>
                  {c.email && (
                    <button
                      type="button"
                      className="hud-btn primary"
                      onClick={() => {
                        setComposeTo(c.email);
                        setSubTab("compose");
                      }}
                    >
                      MAIL
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 5. CONNECT / AUTH */}
      {subTab === "auth" && (
        <div className="grid flex-1 min-h-0 grid-cols-1 gap-3 md:grid-cols-2 overflow-y-auto">
          <form
            onSubmit={handleSaveAppPassword}
            className="flex flex-col gap-2.5 border border-[var(--line)] bg-[var(--void)]/45 p-3"
          >
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5">
              <span className="font-mono text-[10.5px] font-semibold text-[var(--signal-hi)]">
                OPTION A · GMAIL APP PASSWORD (30-SECOND SETUP)
              </span>
              {status?.app_password_configured && <span className="hud-chip">ACTIVE</span>}
            </div>
            <p className="text-[11px] text-[var(--second)] leading-relaxed">
              No Google Cloud project required. Works via SSL IMAP (993) + SMTP (465) for real Gmail
              inbox read, search, send, reply, drafts, attachments &amp; triage. Generate a 16-char
              App Password under Google Account &rarr; Security &rarr; 2-Step Verification &rarr; App
              passwords.
            </p>
            <input
              type="email"
              value={gmailAddress}
              onChange={(e) => setGmailAddress(e.target.value)}
              placeholder="your.email@gmail.com"
              className="hud-input text-xs"
            />
            <input
              type="password"
              value={gmailAppPassword}
              onChange={(e) => setGmailAppPassword(e.target.value)}
              placeholder="16-character Gmail App Password"
              className="hud-input text-xs"
            />
            <button type="submit" className="hud-btn primary mt-auto" disabled={busy}>
              <KeyRound className="h-3 w-3" /> SAVE APP PASSWORD IN VAULT &amp; CONNECT
            </button>
          </form>

          <form
            onSubmit={handleStartOAuth}
            className="flex flex-col gap-2.5 border border-[var(--line)] bg-[var(--void)]/45 p-3"
          >
            <div className="flex items-center justify-between border-b border-[var(--line)] pb-1.5">
              <span className="font-mono text-[10.5px] font-semibold text-[var(--signal-hi)]">
                OPTION B · GOOGLE OAUTH2 (FULL WORKSPACE)
              </span>
              {status?.oauth_connected && <span className="hud-chip">SIGNED IN</span>}
            </div>
            <p className="text-[11px] text-[var(--second)] leading-relaxed">
              Enables Gmail REST + Google Calendar + Google Drive + Contacts + Tasks using PKCE local
              loopback OAuth2. Scopes:{" "}
              <span className="font-mono text-[10px]">
                gmail.modify, calendar.events, drive.readonly, contacts.readonly, tasks
              </span>
              .
            </p>
            <input
              type="text"
              value={oauthClientId}
              onChange={(e) => setOauthClientId(e.target.value)}
              placeholder="GOOGLE_OAUTH_CLIENT_ID (Desktop App JSON Client ID)"
              className="hud-input text-xs"
            />
            <input
              type="password"
              value={oauthClientSecret}
              onChange={(e) => setOauthClientSecret(e.target.value)}
              placeholder="GOOGLE_OAUTH_CLIENT_SECRET (optional for PKCE Desktop client)"
              className="hud-input text-xs"
            />
            <div className="mt-auto flex flex-wrap justify-between gap-2">
              {status?.configured && (
                <button type="button" className="hud-btn danger" onClick={() => void handleDisconnect()}>
                  <LogOut className="h-3 w-3" /> DISCONNECT ALL
                </button>
              )}
              <button type="submit" className="hud-btn primary" disabled={busy}>
                SIGN IN WITH GOOGLE (OAUTH2)
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
