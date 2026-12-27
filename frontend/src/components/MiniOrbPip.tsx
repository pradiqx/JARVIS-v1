import React, { useEffect, useRef, useState } from "react";
import { PictureInPicture2, X } from "lucide-react";
import { useJarvis } from "../store";

interface DocPipApi {
  requestWindow: (opts?: { width?: number; height?: number }) => Promise<Window>;
}

export const MiniOrbPip: React.FC = () => {
  const { snapshot, audioIn, audioOut, sessionAction, pushToast } = useJarvis();
  const pipWindowRef = useRef<Window | null>(null);
  const [pipOpen, setPipOpen] = useState(false);

  const renderPipDom = (win: Window) => {
    const doc = win.document;
    const isSleeping = snapshot.state === "sleeping";
    const statusText = snapshot.muted ? "MUTED" : snapshot.state.toUpperCase();
    const energy = Math.min(100, Math.round(Math.max(audioIn, audioOut) * 100));

    const root = doc.getElementById("jarvis-pip-root");
    if (!root) return;

    const badgeEl = doc.getElementById("jarvis-pip-state");
    const meterEl = doc.getElementById("jarvis-pip-meter");
    const wakeBtn = doc.getElementById("jarvis-pip-wake") as HTMLButtonElement | null;
    const muteBtn = doc.getElementById("jarvis-pip-mute") as HTMLButtonElement | null;
    const ringEl = doc.getElementById("jarvis-pip-ring");

    if (badgeEl) badgeEl.textContent = statusText;
    if (meterEl) meterEl.style.width = `${Math.max(8, energy)}%`;
    if (wakeBtn) wakeBtn.textContent = isSleeping ? "Wake JARVIS" : "Sleep";
    if (muteBtn) muteBtn.textContent = snapshot.muted ? "Unmute Mic" : "Mute Mic";
    if (ringEl) {
      const color = snapshot.muted
        ? "#ff5252"
        : isSleeping
        ? "#38bdf8"
        : snapshot.state === "speaking"
        ? "#b388ff"
        : "#00e5ff";
      ringEl.style.borderColor = color;
      ringEl.style.boxShadow = `0 0 ${14 + Math.round(energy * 0.25)}px ${color}`;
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
        win = await docPip.requestWindow({ width: 270, height: 290 });
      } else {
        win = window.open("", "JarvisMiniOrb", "width=270,height=300,resizable=yes");
      }
    } catch {
      win = window.open("", "JarvisMiniOrb", "width=270,height=300,resizable=yes");
    }

    if (!win) {
      pushToast("Pop-up blocked: allow localhost popups or Picture-in-Picture", "warning");
      return;
    }

    pipWindowRef.current = win;
    setPipOpen(true);

    win.document.title = "JARVIS Mini-Orb";
    win.document.body.innerHTML = "";
    win.document.body.style.margin = "0";
    win.document.body.style.background = "#050912";
    win.document.body.style.color = "#eef7fc";
    win.document.body.style.fontFamily = '"Segoe UI", "Nirmala UI", sans-serif';
    win.document.body.style.display = "flex";
    win.document.body.style.alignItems = "center";
    win.document.body.style.justifyContent = "center";
    win.document.body.style.minHeight = "100vh";

    const container = win.document.createElement("div");
    container.id = "jarvis-pip-root";
    container.style.cssText =
      "width: 232px; padding: 16px; border-radius: 18px; background: rgba(11,18,32,0.95); border: 1px solid rgba(0,229,255,0.35); text-align: center; box-sizing: border-box;";

    container.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <span style="font-size:11px;font-weight:700;letter-spacing:0.12em;color:#00e5ff;">JARVIS ORB</span>
        <span id="jarvis-pip-state" style="font-size:10px;font-weight:700;padding:2px 8px;border-radius:999px;background:rgba(0,229,255,0.12);border:1px solid rgba(0,229,255,0.4);"></span>
      </div>
      <div id="jarvis-pip-ring" style="width:82px;height:82px;margin:0 auto 12px;border-radius:999px;border:3px solid #00e5ff;display:flex;align-items:center;justify-content:center;transition:all 120ms ease;cursor:pointer;">
        <div style="width:36px;height:36px;border-radius:999px;background:radial-gradient(circle,#ffffff,#00e5ff 60%,transparent);"></div>
      </div>
      <div style="height:6px;width:100%;border-radius:999px;background:#0e1726;overflow:hidden;margin-bottom:12px;">
        <div id="jarvis-pip-meter" style="height:100%;width:10%;background:#00e5ff;transition:width 80ms linear;"></div>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:6px;">
        <button id="jarvis-pip-wake" style="padding:7px 8px;border-radius:9px;border:1px solid rgba(0,229,255,0.5);background:rgba(0,229,255,0.14);color:#eef7fc;font-size:11px;font-weight:600;cursor:pointer;"></button>
        <button id="jarvis-pip-mute" style="padding:7px 8px;border-radius:9px;border:1px solid rgba(148,163,184,0.35);background:#0f172a;color:#eef7fc;font-size:11px;font-weight:600;cursor:pointer;"></button>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
        <button id="jarvis-pip-stop" style="padding:6px 8px;border-radius:9px;border:1px solid rgba(255,179,0,0.45);background:rgba(255,179,0,0.1);color:#fde68a;font-size:11px;font-weight:600;cursor:pointer;">Stop Speech</button>
        <button id="jarvis-pip-end" style="padding:6px 8px;border-radius:9px;border:1px solid rgba(255,82,82,0.45);background:rgba(255,82,82,0.1);color:#fecaca;font-size:11px;font-weight:600;cursor:pointer;">End Audio</button>
      </div>
    `;

    win.document.body.appendChild(container);
    win.document.getElementById("jarvis-pip-ring")?.addEventListener("click", () => {
      void sessionAction(snapshot.state === "sleeping" ? "wake" : "sleep");
    });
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
      title="Pop out always-on-top Mini-Orb window"
      className={`hud-btn ${pipOpen ? "primary" : ""}`}
    >
      {pipOpen ? <X className="h-3 w-3" /> : <PictureInPicture2 className="h-3 w-3" />}
      <span>{pipOpen ? "CLOSE PIP" : "PIP"}</span>
    </button>
  );
};
