/* Pure Web Audio API Stark HUD Micro-SFX Synthesizer (offline-safe, muted by default) */

let audioCtx: AudioContext | null = null;
let sfxEnabled = false;

export function setSfxMasterEnabled(enabled: boolean): void {
  sfxEnabled = Boolean(enabled);
}

export function isSfxMasterEnabled(): boolean {
  return sfxEnabled;
}

function getCtx(): AudioContext | null {
  if (!sfxEnabled || typeof window === "undefined") return null;
  try {
    const Ctor =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return null;
    if (!audioCtx) audioCtx = new Ctor();
    if (audioCtx.state === "suspended") {
      void audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  } catch {
    return null;
  }
}

function playTone(
  freqStart: number,
  freqEnd: number,
  durationSec: number,
  gainPeak: number,
  type: OscillatorType = "sine",
  delaySec = 0
): void {
  const ctx = getCtx();
  if (!ctx) return;
  try {
    const t0 = ctx.currentTime + delaySec;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freqStart, t0);
    if (freqEnd !== freqStart) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), t0 + durationSec);
    }
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.linearRampToValueAtTime(gainPeak, t0 + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + durationSec);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(t0);
    osc.stop(t0 + durationSec + 0.02);
  } catch {
    /* ignore blocked autoplay */
  }
}

export const hudSfx = {
  bootLock(): void {
    playTone(220, 440, 0.22, 0.03, "sine", 0);
    playTone(440, 660, 0.26, 0.025, "triangle", 0.09);
  },
  panelSummon(): void {
    playTone(320, 640, 0.14, 0.024, "sine", 0);
    playTone(640, 780, 0.12, 0.012, "triangle", 0.04);
  },
  panelDismiss(): void {
    playTone(540, 260, 0.13, 0.02, "sine", 0);
  },
  rollCallPing(): void {
    playTone(880, 860, 0.38, 0.035, "sine", 0);
    playTone(1320, 1280, 0.22, 0.012, "sine", 0.05);
  },
  approveChord(): void {
    playTone(523.25, 523.25, 0.16, 0.03, "triangle", 0);
    playTone(783.99, 783.99, 0.24, 0.028, "sine", 0.06);
  },
  denyPulse(): void {
    playTone(210, 180, 0.12, 0.032, "sawtooth", 0);
    playTone(165, 130, 0.16, 0.026, "triangle", 0.08);
  },
  paletteShift(): void {
    playTone(660, 880, 0.08, 0.018, "sine", 0);
  },
  alertChime(): void {
    playTone(587.33, 587.33, 0.18, 0.028, "triangle", 0);
    playTone(880, 880, 0.24, 0.026, "sine", 0.11);
  },
};
