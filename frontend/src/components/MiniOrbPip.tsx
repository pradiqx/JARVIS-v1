import React, { useEffect, useRef, useState } from "react";
import { PictureInPicture2, X } from "lucide-react";
import { useJarvis } from "../store";

interface DocPipApi {
  requestWindow: (opts?: { width?: number; height?: number }) => Promise<Window>;
}

const TONE_HEX = {
  active: "#F0A060",
  sleeping: "#8C8073",
  warning: "#FFD166",
  error: "#FF4D3D",
} as const;

export const MiniOrbPip: React.FC = () => {
  const { snapshot, statusTone, audioIn, audioOut, sessionAction, pushToast } = useJarvis();
  const pipWindowRef = useRef<Window | null>(null);
  const [pipOpen, setPipOpen] = useState(false);

  const renderPipDom = (win: Window) => {
    const doc = win.document;
    const isSleeping = snapshot.state === "sleeping";
    const statusText = snapshot.muted
      ? "Muted"
      : snapshot.state.charAt(0).toUpperCase() + snapshot.state.slice(1).replace(/_/g, " ");
    const energy = Math.min(100, Math.round(Math.max(audioIn, audioOut) * 100));
    const accent = snapshot.muted ? TONE_HEX.error : TONE_HEX[statusTone];

    const badgeEl = doc.getElementById("jarvis-pip-state");
    const meterEl = doc.getElementById("jarvis-pip-meter");
    const wakeBtn = doc.getElementById("jarvis-pip-wake") as HTMLButtonElement | null;
    const muteBtn = doc.getElementById("jarvis-pip-mute") as HTMLButtonElement | null;
    const dotEl = doc.getElementById("jarvis-pip-dot");

    if (badgeEl) {
      badgeEl.textContent = statusText;
      badgeEl.style.color = accent;
    }
    if (meterEl) {
      meterEl.style.width = `${Math.max(2, energy)}%`;
      meterEl.style.background = accent;
    }
    if (wakeBtn) wakeBtn.textContent = isSleeping ? "Wake" : "Sleep";
    if (muteBtn) muteBtn.textContent = snapshot.muted ? "Unmute" : "Mute";
    if (dotEl) {
      dotEl.style.background = accent;
      dotEl.style.transform = `scale(${1 + Math.min(0.35, energy / 250)})`;
    }
  };

  useEffect(() => {
    if (pipWindowRef.current && !pipWindowRef.current.closed) {
      renderPipDom(pipWindowRef.current);
    } else if (pipOpen) {
      setPipOpen(false);
    }
  });

  useEffect(() => {
    return () => {
      if (pipWindowRef.current && !pipWindowRef.current.closed) {
        pipWindowRef.current.close();
      }
    };
  }, []);

  const openMiniOrb = async () => {
    if (pipWindowRef.current && !pipWindowRef.current.closed) {
      pipWindowRef.current.close();
      pipWindowRef.current = null;
      setPipOpen(false);
      return;
    }

    let win: Window | null = null;
    const docPip = (window as unknown as { documentPictureInPicture?: DocPipApi })
      .documentPictureInPicture;

    try {
      if (docPip && typeof docPip.requestWindow === "function") {
        win = await docPip.requestWindow({ width: 260, height: 220 });
      } else {
        win = window.open("", "JarvisMiniOrb", "width=260,height=230,resizable=yes");
      }
    } catch {
      win = window.open("", "JarvisMiniOrb", "width=260,height=230,resizable=yes");
    }

    if (!win) {
      pushToast("Popup blocked. Allow popups or Picture-in-Picture.", "warning");
      return;
    }

    pipWindowRef.current = win;
    setPipOpen(true);

    win.document.title = "J.A.R.V.I.S.";
    win.document.body.innerHTML = "";
    win.document.body.style.margin = "0";
    win.document.body.style.background = "#0A0E12";
    win.document.body.style.color = "#EADBCB";
    win.document.body.style.fontFamily = '"Chakra Petch", "Segoe UI", system-ui, sans-serif';
    win.document.body.style.display = "flex";
    win.document.body.style.alignItems = "center";
    win.document.body.style.justifyContent = "center";
    win.document.body.style.minHeight = "100vh";

    const container = win.document.createElement("div");
    container.id = "jarvis-pip-root";
    container.style.cssText =
      "width: 232px; padding: 16px; background: #10161C; border: 1px solid #8A5A38; clip-path: polygon(0 0, calc(100% - 12px) 0, 100% 12px, 100% 100%, 12px 100%, 0 calc(100% - 12px)); box-sizing: border-box;";

    container.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
        <div style="display:flex;align-items:center;gap:8px;">
          <span id="jarvis-pip-dot" style="width:8px;height:8px;transform:rotate(45deg);background:#F0A060;display:inline-block;transition:transform 80ms linear,background 160ms ease;"></span>
          <span style="font-size:12px;font-weight:600;letter-spacing:0.18em;">J.A.R.V.I.S.</span>
        </div>
        <span id="jarvis-pip-state" style="font-size:10px;font-weight:500;letter-spacing:0.1em;text-transform:uppercase;"></span>
      </div>
      <div style="height:5px;width:100%;background:#18212A;overflow:hidden;margin-bottom:14px;">
        <div id="jarvis-pip-meter" style="height:100%;width:4%;background:#F0A060;transition:width 80ms linear;"></div>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
        <button id="jarvis-pip-wake" style="padding:7px 8px;border:1px solid #2A3540;background:#18212A;color:#EADBCB;font-size:10px;font-weight:600;letter-spacing:0.12em;text-transform:uppercase;cursor:pointer;"></button>
        <button id="jarvis-pip-mute" style="padding:7px 8px;border:1px solid #2A3540;background:#18212A;color:#EADBCB;font-size:10px;font-weight:600;letter-spacing:0.12em;text-transform:uppercase;cursor:pointer;"></button>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
        <button id="jarvis-pip-stop" style="padding:6px 8px;border:1px solid #2A3540;background:transparent;color:#C8B6A2;font-size:10px;letter-spacing:0.12em;text-transform:uppercase;cursor:pointer;">Stop</button>
        <button id="jarvis-pip-end" style="padding:6px 8px;border:1px solid rgba(255,77,61,0.5);background:rgba(255,77,61,0.12);color:#FF4D3D;font-size:10px;letter-spacing:0.12em;text-transform:uppercase;cursor:pointer;">End</button>
      </div>
    `;

    win.document.body.appendChild(container);
    win.document.getElementById("jarvis-pip-wake")?.addEventListener("click", () => {
      void sessionAction(snapshot.state === "sleeping" ? "wake" : "sleep");
    });
    win.document.getElementById("jarvis-pip-mute")?.addEventListener("click", () => {
      void sessionAction(snapshot.muted ? "unmute" : "mute");
    });
    win.document.getElementById("jarvis-pip-stop")?.addEventListener("click", () => {
      void sessionAction("stop");
    });
    win.document.getElementById("jarvis-pip-end")?.addEventListener("click", () => {
      void sessionAction("end_audio");
    });
    win.addEventListener("pagehide", () => {
      pipWindowRef.current = null;
      setPipOpen(false);
    });
    win.addEventListener("unload", () => {
      pipWindowRef.current = null;
      setPipOpen(false);
    });

    renderPipDom(win);
  };

  return (
    <button
      type="button"
      onClick={() => void openMiniOrb()}
      title={pipOpen ? "Close mini window" : "Open mini window"}
      aria-label={pipOpen ? "Close mini window" : "Open mini window"}
      className={`btn btn-ghost px-2 py-1.5 ${pipOpen ? "text-[var(--accent-hi)]" : ""}`}
    >
      {pipOpen ? <X className="h-4 w-4" /> : <PictureInPicture2 className="h-4 w-4" />}
    </button>
  );
};
