"""Local low-latency audio I/O, resampling, VAD, wake-word, and ring buffers."""

from jarvis.audio.capture import AudioCapture
from jarvis.audio.devices import (
    AudioDeviceError,
    AudioDeviceInfo,
    list_audio_devices,
    negotiate_stream_format,
    resolve_device,
)
from jarvis.audio.echo_guard import EchoDecision, EchoGuard, EchoGuardMode
from jarvis.audio.pcm import (
    apply_fade_out_int16,
    bytes_to_int16,
    compute_rms,
    downmix_to_mono_int16,
    generate_tone_pcm16,
    resample_pcm16,
)
from jarvis.audio.playback import AudioPlayback
from jarvis.audio.ring_buffer import PCMByteRingBuffer
from jarvis.audio.vad import SileroVADDetector, VADResult
from jarvis.audio.wake_word import WakeWordDetector, WakeWordHit

__all__ = [
    "AudioCapture",
    "AudioDeviceError",
    "AudioDeviceInfo",
    "AudioPlayback",
    "EchoDecision",
    "EchoGuard",
    "EchoGuardMode",
    "PCMByteRingBuffer",
    "SileroVADDetector",
    "VADResult",
    "WakeWordDetector",
    "WakeWordHit",
    "apply_fade_out_int16",
    "bytes_to_int16",
    "compute_rms",
    "downmix_to_mono_int16",
    "generate_tone_pcm16",
    "list_audio_devices",
    "negotiate_stream_format",
    "resample_pcm16",
    "resolve_device",
]
