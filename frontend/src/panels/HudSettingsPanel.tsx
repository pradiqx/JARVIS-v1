import React from "react";
import { Pause, RotateCcw, ShieldCheck, Sparkles, Volume2, VolumeX } from "lucide-react";
import { useJarvis } from "../store";
import type { SafetyPreset } from "../types";
import { hudSfx } from "../utils/hudSfx";
import { HUD_PALETTES } from "../utils/spatialPanels";
import { TelemetryView } from "../views/TelemetryView";

const SAFETY_PRESETS: Array<{ id: SafetyPreset; label: string }> = [
  { id: "strict", label: "STRICT" },
  { id: "balanced", label: "BALANCED" },
  { id: "autonomous", label: "AUTONOMOUS" },
];

export const HudSettingsPanel: React.FC = () => {
  const {
    snapshot,
    setTheme,
    hudSfxEnabled,
    setHudSfxEnabled,
    setReducedMotion,
    setSafetyPreset,
    guiState,
    guiAction,
    setOnboardingOpen,
  } = useJarvis();

  return (
    <div className="space-y-4">
      {/* 4 Live Chamfered Reference Palettes */}
      <div className="space-y-2">
        <div className="hud-lbl">HUD Palette</div>
        <div className="flex flex-wrap gap-2">
          {HUD_PALETTES.map((pal) => {
            const active = snapshot.theme === pal.id;
            return (
              <button
                key={pal.id}
                type="button"
                data-jarvis-id={`btn-palette-${pal.id}`}
                data-jarvis-label={`Switch palette to ${pal.label}`}
                onClick={() => void setTheme(pal.id)}
                className={`pc ${active ? "is-active" : ""}`}
                title={pal.note}
              >
                <span
                  className="block h-[7px] w-[7px] border border-[rgba(0,0,0,0.45)]"
                  style={{ backgroundColor: pal.swatch }}
                  aria-hidden="true"
                />
                {pal.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Motion, SFX, AI Control & Setup */}
      <div className="grid grid-cols-1 gap-2 border-t border-[var(--line)] pt-3">
        <div className="flex items-center justify-between gap-2">
          <span className="font-hud text-[10px] tracking-[0.12em] uppercase text-[var(--text-sec)]">
            HUD Sound FX
          </span>
          <button
            type="button"
            data-jarvis-id="btn-toggle-sfx"
            data-jarvis-label="Toggle HUD sound effects"
            onClick={() => {
              const next = !hudSfxEnabled;
              void setHudSfxEnabled(next);
              if (next) window.setTimeout(() => hudSfx.paletteShift(), 30);
            }}
            className={`btn ${hudSfxEnabled ? "btn-primary" : ""}`}
          >
            {hudSfxEnabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
            {hudSfxEnabled ? "ON" : "MUTED"}
          </button>
        </div>

        <div className="flex items-center justify-between gap-2">
          <span className="font-hud text-[10px] tracking-[0.12em] uppercase text-[var(--text-sec)]">
            Stark Choreography
          </span>
          <button
            type="button"
            data-jarvis-id="btn-toggle-motion"
            data-jarvis-label="Toggle reduced motion"
            onClick={() => void setReducedMotion(!snapshot.reduced_motion)}
            className={`btn ${!snapshot.reduced_motion ? "btn-primary" : ""}`}
          >
            {snapshot.reduced_motion ? "REDUCED" : "FULL"}
          </button>
        </div>

        <div className="flex items-center justify-between gap-2">
          <span className="font-hud text-[10px] tracking-[0.12em] uppercase text-[var(--text-sec)]">
            Autonomous GUI
          </span>
          <button
            type="button"
            data-jarvis-id="btn-gui-pause"
            data-jarvis-label={guiState.paused ? "Resume GUI control" : "Pause GUI control"}
            data-jarvis-protected="true"
            onClick={() => void guiAction("set_paused", { paused: !guiState.paused })}
            className={`btn ${guiState.paused ? "hud-btn warn" : "btn-primary"}`}
          >
            {guiState.paused ? <Pause className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
            {guiState.paused ? "PAUSED" : "ACTIVE"}
          </button>
        </div>
      </div>

      {/* Safety Preset */}
      <div className="space-y-2 border-t border-[var(--line)] pt-3">
        <div className="hud-lbl">Autonomy Preset</div>
        <div className="flex flex-wrap gap-1.5">
          {SAFETY_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => void setSafetyPreset(p.id)}
              className={`btn ${snapshot.safety_preset === p.id ? "btn-primary" : ""}`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-t border-[var(--line)] pt-3">
        <button
          type="button"
          onClick={() => void guiAction("reset_layout")}
          className="btn"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Reset Stage
        </button>
        <button
          type="button"
          onClick={() => setOnboardingOpen(true)}
          className="btn"
        >
          <Sparkles className="h-3.5 w-3.5" />
          Setup Assistant
        </button>
      </div>

      {/* Full Core Settings (voice, language, model, audio devices) */}
      <div className="border-t border-[var(--line)] pt-3">
        <TelemetryView section="settings" />
      </div>
    </div>
  );
};
