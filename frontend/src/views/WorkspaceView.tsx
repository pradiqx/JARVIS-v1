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

const FOLDERS = ["INBOX", "UNREAD", "STARRED", "SENT", "DRAFTS"] as const;

export const WorkspaceView: React.FC<WorkspaceViewProps> = () => {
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
          setMailError(res.error || "Could not load messages.");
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
      pushToast(`Updated (${action})`, "success");
      await loadInbox();
      if (action === "trash" || action === "delete" || action === "archive") {
        setSelectedMsg(null);
      } else if (selectedMsg?.id === messageId) {
        await openMessage(messageId);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Update failed", "error");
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
        pushToast(res.error || "Send cancelled or failed", "warning");
        return;
      }
      pushToast("Email sent", "success");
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
      pushToast("Draft saved", "success");
      await loadDrafts();
    } finally {
      setBusy(false);
    }
  };

  const handleSaveAppPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gmailAddress.trim() || !gmailAppPassword.trim()) {
      pushToast("Enter Gmail address and App Password.", "warning");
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
      pushToast("Gmail connected", "success");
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
      pushToast("Google OAuth2 connected", "success");
      setSubTab("inbox");
      await loadInbox("INBOX", "");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "OAuth2 failed", "error");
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
      pushToast("Disconnected", "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Disconnect failed", "error");
    }
  };

  const modeBadge = status?.oauth_connected
    ? "OAuth2"
    : status?.app_password_configured
    ? "App Password"
    : "Not connected";

  return (
    <div className="flex h-full flex-col gap-4 text-sm">
      {/* Sub-navigation */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-3">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              { id: "inbox", label: "Inbox", icon: Inbox },
              { id: "compose", label: "Compose", icon: PenSquare },
              { id: "calendar", label: "Calendar", icon: Calendar },
              { id: "drive_tasks", label: "Drive & Tasks", icon: FolderOpen },
              { id: "auth", label: "Connect", icon: KeyRound },
            ] as const
          ).map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                className={subTab === t.id ? "btn btn-primary" : "btn"}
                onClick={() => {
                  setSubTab(t.id);
                  if (t.id === "compose") void loadDrafts();
                  if (t.id === "calendar") void loadCalendar();
                  if (t.id === "drive_tasks") void loadDriveAndTasks();
                }}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {status?.gmail_address && (
            <span className="font-mono text-[var(--text-secondary)]">{status.gmail_address}</span>
          )}
          <span
            className={
              status?.configured && status?.enabled ? "badge ok" : "badge muted"
            }
          >
            {modeBadge}
          </span>
        </div>
      </div>

      {/* Setup banner when unconfigured */}
      {status && (!status.configured || !status.enabled) && subTab !== "auth" && (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-sm,8px)] border px-4 py-3 text-xs"
          style={{
            borderColor: "rgba(245, 166, 35, 0.4)",
            backgroundColor: "rgba(245, 166, 35, 0.1)",
          }}
        >
          <span className="text-[var(--text)]">Google Workspace is not connected.</span>
          <button type="button" className="btn btn-primary" onClick={() => setSubTab("auth")}>
            <KeyRound className="h-3.5 w-3.5" />
            Connect
          </button>
        </div>
      )}

      {/* 1. Inbox */}
      {subTab === "inbox" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 md:grid-cols-12">
          <div
            className={`${
              selectedMsg ? "hidden md:flex" : "flex"
            } min-h-0 min-w-0 flex-col gap-2.5 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-3 md:col-span-5`}
          >
            <div className="flex flex-wrap gap-1">
              {FOLDERS.map((lbl) => (
                <button
                  key={lbl}
                  type="button"
                  className={folderLabel === lbl ? "btn btn-primary" : "btn"}
                  onClick={() => {
                    setFolderLabel(lbl);
                    void loadInbox(lbl, mailQuery);
                  }}
                >
                  {lbl.charAt(0) + lbl.slice(1).toLowerCase()}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void loadInbox(folderLabel, mailQuery);
              }}
              className="flex gap-1.5"
            >
              <input
                type="text"
                value={mailQuery}
                onChange={(e) => setMailQuery(e.target.value)}
                placeholder="Search mail..."
                className="input flex-1"
              />
              <button type="submit" className="btn btn-primary" disabled={busy} aria-label="Search">
                <Search className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => void loadInbox(folderLabel, mailQuery)}
                disabled={busy}
                aria-label="Refresh"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </form>

            {mailError && (
              <div
                className="rounded-[var(--radius-sm,8px)] border p-2.5 text-xs text-[var(--alert)]"
                style={{
                  borderColor: "rgba(255, 90, 79, 0.4)",
                  backgroundColor: "rgba(255, 90, 79, 0.1)",
                }}
              >
                {mailError}
              </div>
            )}

            <div className="min-h-[200px] flex-1 space-y-1.5 overflow-y-auto pr-1">
              {messages.length === 0 && !mailError && (
                <div className="py-10 text-center text-xs text-[var(--muted)]">
                  No messages.
                </div>
              )}
              {messages.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => void openMessage(m.id)}
                  className={`w-full rounded-[var(--radius-sm,8px)] border p-2.5 text-left transition-colors ${
                    selectedMsg?.id === m.id
                      ? "border-[var(--accent-border)] bg-[var(--accent-soft)]"
                      : "border-[var(--border)] bg-[var(--bg-card)] hover:bg-[var(--bg-card-hover)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold text-[var(--text)]">
                      {m.unread && (
                        <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-[var(--accent)]" />
                      )}
                      {m.from || "(Unknown sender)"}
                    </span>
                    <span className="shrink-0 font-mono text-[11px] tabular text-[var(--muted)]">
                      {m.starred ? "★ " : ""}
                      {m.date.slice(0, 16)}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate text-xs font-medium text-[var(--text)]">
                    {m.subject || "(No subject)"}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-[var(--muted)]">{m.snippet}</div>
                </button>
              ))}
            </div>
          </div>

          <div
            className={`${
              selectedMsg ? "flex" : "hidden md:flex"
            } min-h-0 min-w-0 flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-7`}
          >
            {!selectedMsg ? (
              <div className="flex min-h-[240px] flex-1 flex-col items-center justify-center gap-2 text-xs text-[var(--muted)]">
                <Mail className="h-5 w-5" />
                Select a message.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--border)] pb-3">
                  <div className="min-w-0">
                    <button
                      type="button"
                      className="btn mb-2 md:hidden"
                      onClick={() => setSelectedMsg(null)}
                    >
                      &larr; Back
                    </button>
                    <div className="text-base font-semibold text-[var(--text)]">
                      {selectedMsg.subject || "(No subject)"}
                    </div>
                    <div className="mt-0.5 text-xs text-[var(--text-secondary)]">
                      {selectedMsg.from}
                      {selectedMsg.to ? ` → ${selectedMsg.to}` : ""}
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-[var(--muted)]">
                      {selectedMsg.date}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      className="btn btn-primary"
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
                      <Reply className="h-3.5 w-3.5" />
                      Reply
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        void handleTriage(
                          selectedMsg.id,
                          selectedMsg.unread ? "mark_read" : "mark_unread"
                        )
                      }
                    >
                      {selectedMsg.unread ? "Read" : "Unread"}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        void handleTriage(selectedMsg.id, selectedMsg.starred ? "unstar" : "star")
                      }
                    >
                      <Star className="h-3.5 w-3.5" />
                      {selectedMsg.starred ? "Unstar" : "Star"}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => void handleTriage(selectedMsg.id, "archive")}
                    >
                      <Archive className="h-3.5 w-3.5" />
                      Archive
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={() => void handleTriage(selectedMsg.id, "trash")}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Trash
                    </button>
                  </div>
                </div>

                {selectedMsg.attachments && selectedMsg.attachments.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 border-b border-[var(--border)] pb-3">
                    {selectedMsg.attachments.map((att) => (
                      <button
                        key={att.filename}
                        type="button"
                        className="btn"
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
                            pushToast(res.error || "Attachment failed", "warning");
                          } else {
                            pushToast(
                              `Saved ${att.filename} to ${res.saved_attachment?.saved_path || "downloads"}`,
                              "success"
                            );
                          }
                        }}
                      >
                        <Download className="h-3.5 w-3.5" />
                        {att.filename} ({Math.max(1, Math.round(att.size_bytes / 1024))} KB)
                      </button>
                    ))}
                  </div>
                )}

                <div className="flex-1 overflow-y-auto whitespace-pre-wrap rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] p-4 text-sm leading-relaxed text-[var(--text)]">
                  {selectedMsg.body || selectedMsg.snippet}
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* 2. Compose & Drafts */}
      {subTab === "compose" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 md:grid-cols-12">
          <form
            onSubmit={handleSendEmail}
            className="flex min-w-0 flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-8"
          >
            <div className="text-sm font-semibold text-[var(--text)]">
              New message{editingDraftId ? ` · Draft ${editingDraftId}` : ""}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                type="text"
                value={composeTo}
                onChange={(e) => setComposeTo(e.target.value)}
                placeholder="To"
                className="input"
              />
              <input
                type="text"
                value={composeCc}
                onChange={(e) => setComposeCc(e.target.value)}
                placeholder="Cc"
                className="input"
              />
            </div>
            <input
              type="text"
              value={composeSubject}
              onChange={(e) => setComposeSubject(e.target.value)}
              placeholder="Subject"
              className="input"
            />
            <textarea
              value={composeBody}
              onChange={(e) => setComposeBody(e.target.value)}
              placeholder="Write a message..."
              rows={8}
              className="input flex-1 resize-y"
            />
            <div className="flex flex-wrap justify-between gap-2">
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void handleSaveDraft()}
              >
                Save draft
              </button>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                <Send className="h-3.5 w-3.5" />
                Send
              </button>
            </div>
          </form>

          <div className="flex min-h-0 min-w-0 flex-col gap-2.5 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-4">
            <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
              <span className="text-xs font-semibold text-[var(--text)]">
                Drafts ({drafts.length})
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => void loadDrafts()}
                aria-label="Refresh drafts"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {drafts.length === 0 ? (
                <div className="py-6 text-center text-xs text-[var(--muted)]">No drafts.</div>
              ) : (
                drafts.map((d) => {
                  const did = d.draft_id || d.id;
                  return (
                    <div
                      key={did}
                      className="space-y-2 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] p-3"
                    >
                      <div className="truncate text-xs font-semibold text-[var(--text)]">
                        {d.subject || "(No subject)"}
                      </div>
                      <div className="truncate text-xs text-[var(--muted)]">{d.snippet}</div>
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          className="btn btn-primary"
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
                          Load
                        </button>
                        <button
                          type="button"
                          className="btn btn-danger"
                          onClick={async () => {
                            const res = await api<{ success?: boolean; error?: string }>(
                              "/api/workspace/gmail/draft",
                              { method: "POST", body: { action: "delete", draft_id: did } }
                            );
                            if (res.success === false) {
                              pushToast(res.error || "Draft delete failed", "warning");
                            } else {
                              await loadDrafts();
                            }
                          }}
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* 3. Calendar */}
      {subTab === "calendar" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 md:grid-cols-12">
          <div className="flex min-h-0 min-w-0 flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-7">
            <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
              <span className="text-xs font-semibold text-[var(--text)]">
                Events ({events.length})
              </span>
              <button type="button" className="btn" onClick={() => void loadCalendar()}>
                <RefreshCw className="h-3.5 w-3.5" />
                Refresh
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {events.length === 0 ? (
                <div className="py-8 text-center text-xs text-[var(--muted)]">
                  No upcoming events.
                </div>
              ) : (
                events.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-3 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] p-3"
                  >
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-[var(--text)]">{ev.summary}</div>
                      <div className="font-mono text-xs text-[var(--text-secondary)]">
                        {ev.start} → {ev.end}
                      </div>
                      {ev.location && (
                        <div className="text-xs text-[var(--muted)]">{ev.location}</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn btn-danger shrink-0"
                      aria-label="Delete event"
                      onClick={async () => {
                        const res = await api<{ success?: boolean; error?: string }>(
                          "/api/workspace/calendar",
                          { method: "POST", body: { action: "delete", event_id: ev.id } }
                        );
                        if (res.success === false) {
                          pushToast(res.error || "Delete failed", "warning");
                        } else {
                          pushToast("Event deleted", "success");
                          await loadCalendar();
                        }
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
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
                pushToast(res.error || "Create failed", "warning");
              } else {
                pushToast("Event created", "success");
                setEvSummary("");
                setEvLocation("");
                await loadCalendar();
              }
            }}
            className="flex min-w-0 flex-col gap-2.5 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-5"
          >
            <div className="text-xs font-semibold text-[var(--text)]">New event</div>
            <input
              type="text"
              value={evSummary}
              onChange={(e) => setEvSummary(e.target.value)}
              placeholder="Title"
              className="input"
            />
            <input
              type="text"
              value={evStart}
              onChange={(e) => setEvStart(e.target.value)}
              placeholder="Start (2026-12-26T10:00:00+05:30)"
              className="input"
            />
            <input
              type="text"
              value={evEnd}
              onChange={(e) => setEvEnd(e.target.value)}
              placeholder="End (2026-12-26T11:00:00+05:30)"
              className="input"
            />
            <input
              type="text"
              value={evLocation}
              onChange={(e) => setEvLocation(e.target.value)}
              placeholder="Location"
              className="input"
            />
            <button type="submit" className="btn btn-primary mt-auto">
              <Plus className="h-3.5 w-3.5" />
              Create event
            </button>
          </form>
        </div>
      )}

      {/* 4. Drive & Tasks */}
      {subTab === "drive_tasks" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 md:grid-cols-12">
          <div className="flex min-h-0 min-w-0 flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-6">
            <div className="text-xs font-semibold text-[var(--text)]">Drive</div>
            <div className="flex gap-1.5">
              <input
                type="text"
                value={driveQuery}
                onChange={(e) => setDriveQuery(e.target.value)}
                placeholder="Search Drive..."
                className="input flex-1"
              />
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void loadDriveAndTasks()}
                aria-label="Search Drive"
              >
                <Search className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto">
              {driveFiles.map((f) => (
                <div
                  key={f.id}
                  className="flex items-center justify-between gap-2 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] p-2.5"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 truncate text-xs font-medium text-[var(--text)]">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-[var(--muted)]" />
                      <span className="truncate">{f.name}</span>
                    </div>
                    <div className="truncate font-mono text-[11px] text-[var(--muted)]">
                      {f.mime_type}
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-1.5">
                    <button
                      type="button"
                      className="btn"
                      onClick={async () => {
                        const res = await api<{ success?: boolean; content?: string; error?: string }>(
                          "/api/workspace/drive",
                          { method: "POST", body: { action: "download_text", file_id: f.id } }
                        );
                        if (res.success === false) {
                          pushToast(res.error || "Could not read file", "warning");
                        } else {
                          setDrivePreview({ name: f.name, content: res.content || "(Binary file)" });
                        }
                      }}
                    >
                      Read
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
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
                          pushToast(res.error || "Save failed", "warning");
                        } else {
                          pushToast(
                            `Saved ${f.name} (${res.rag_indexed_chunks ?? 0} chunks)`,
                            "success"
                          );
                        }
                      }}
                    >
                      Save
                    </button>
                  </div>
                </div>
              ))}
              {drivePreview && (
                <div className="rounded-[var(--radius-sm,8px)] border border-[var(--accent-border)] bg-[var(--bg-card)] p-3">
                  <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-[var(--text)]">
                    <span className="truncate">{drivePreview.name}</span>
                    <button
                      type="button"
                      className="text-[var(--muted)] hover:text-[var(--text)]"
                      onClick={() => setDrivePreview(null)}
                    >
                      Close
                    </button>
                  </div>
                  <div className="max-h-32 overflow-y-auto whitespace-pre-wrap text-xs text-[var(--text-secondary)]">
                    {drivePreview.content}
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="flex min-h-0 min-w-0 flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4 md:col-span-6">
            <div className="text-xs font-semibold text-[var(--text)]">Tasks</div>
            <div className="flex gap-1.5">
              <input
                type="text"
                value={newTaskTitle}
                onChange={(e) => setNewTaskTitle(e.target.value)}
                placeholder="New task..."
                className="input flex-1"
              />
              <button
                type="button"
                className="btn btn-primary"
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
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </div>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {tasks.map((t) => (
                <div
                  key={t.id}
                  className="flex items-center justify-between gap-2 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] px-3 py-2 text-xs"
                >
                  <span
                    className={
                      t.status === "completed"
                        ? "text-[var(--muted)] line-through"
                        : "text-[var(--text)]"
                    }
                  >
                    {t.title}
                  </span>
                  <div className="flex shrink-0 gap-1">
                    {t.status !== "completed" && (
                      <button
                        type="button"
                        className="btn"
                        aria-label="Complete task"
                        onClick={() =>
                          void api("/api/workspace/contacts_tasks", {
                            method: "POST",
                            body: { action: "complete_task", task_id: t.id },
                          }).then(() => loadDriveAndTasks())
                        }
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-danger"
                      aria-label="Delete task"
                      onClick={() =>
                        void api("/api/workspace/contacts_tasks", {
                          method: "POST",
                          body: { action: "delete_task", task_id: t.id },
                        }).then(() => loadDriveAndTasks())
                      }
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}

              <div className="flex items-center gap-1.5 pt-3 text-xs font-semibold text-[var(--text)]">
                <Users className="h-3.5 w-3.5 text-[var(--muted)]" />
                Contacts
              </div>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={contactQuery}
                  onChange={(e) => setContactQuery(e.target.value)}
                  placeholder="Search contacts..."
                  className="input flex-1"
                />
                <button
                  type="button"
                  className="btn"
                  onClick={() => void loadDriveAndTasks()}
                  aria-label="Search contacts"
                >
                  <Search className="h-3.5 w-3.5" />
                </button>
              </div>
              {contacts.map((c, idx) => (
                <div
                  key={`${c.email}-${idx}`}
                  className="flex items-center justify-between gap-2 rounded-[var(--radius-sm,8px)] border border-[var(--border)] bg-[var(--bg-card)] px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="truncate font-medium text-[var(--text)]">
                      {c.name || "(No name)"}
                    </div>
                    <div className="truncate font-mono text-[11px] text-[var(--muted)]">
                      {c.email}
                    </div>
                  </div>
                  {c.email && (
                    <button
                      type="button"
                      className="btn btn-primary shrink-0"
                      onClick={() => {
                        setComposeTo(c.email);
                        setSubTab("compose");
                      }}
                    >
                      Email
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 5. Connect / Auth */}
      {subTab === "auth" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-y-auto md:grid-cols-2">
          <form
            onSubmit={handleSaveAppPassword}
            className="flex flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4"
          >
            <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
              <span className="text-sm font-semibold text-[var(--text)]">Gmail App Password</span>
              {status?.app_password_configured && <span className="badge ok">Active</span>}
            </div>
            <input
              type="email"
              value={gmailAddress}
              onChange={(e) => setGmailAddress(e.target.value)}
              placeholder="you@gmail.com"
              className="input"
            />
            <input
              type="password"
              value={gmailAppPassword}
              onChange={(e) => setGmailAppPassword(e.target.value)}
              placeholder="16-character App Password"
              className="input"
            />
            <button type="submit" className="btn btn-primary mt-auto" disabled={busy}>
              <KeyRound className="h-3.5 w-3.5" />
              Save &amp; connect
            </button>
          </form>

          <form
            onSubmit={handleStartOAuth}
            className="flex flex-col gap-3 rounded-[var(--radius-md,12px)] border border-[var(--border)] bg-[var(--bg-input)] p-4"
          >
            <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
              <span className="text-sm font-semibold text-[var(--text)]">Google OAuth2</span>
              {status?.oauth_connected && <span className="badge ok">Connected</span>}
            </div>
            <input
              type="text"
              value={oauthClientId}
              onChange={(e) => setOauthClientId(e.target.value)}
              placeholder="Client ID"
              className="input"
            />
            <input
              type="password"
              value={oauthClientSecret}
              onChange={(e) => setOauthClientSecret(e.target.value)}
              placeholder="Client secret (optional)"
              className="input"
            />
            <div className="mt-auto flex flex-wrap justify-between gap-2">
              {status?.configured && (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => void handleDisconnect()}
                >
                  <LogOut className="h-3.5 w-3.5" />
                  Disconnect
                </button>
              )}
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Sign in with Google
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
