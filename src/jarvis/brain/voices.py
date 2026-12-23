"""Preset voice discovery and formatting for Gemini 4 Live (v1beta)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from google import genai

from jarvis.config.settings import JarvisSettings

ClientFactory = Callable[[str, str], Any]


@dataclass(frozen=True)
class VoiceInfo:
    """Metadata for a Gemini Live prebuilt preset voice."""

    voice_id: str
    display_name: str
    language_code: str
    gender: str
    accent: str
    persona: str
    description: str


def _default_client_factory(api_key: str, api_version: str) -> genai.Client:
    return genai.Client(api_key=api_key, http_options={"api_version": api_version})


def list_prebuilt_voices(
    settings: JarvisSettings,
    language_filter: str | None = None,
    query: str | None = None,
    client_factory: ClientFactory | None = None,
) -> list[VoiceInfo]:
    """Fetch and filter the 2,150+ prebuilt preset voices via v1beta Voices API."""
    if not settings.has_gemini_api_key or settings.gemini_api_key is None:
        raise RuntimeError("GEMINI_API_KEY is missing. Set it in your environment or .env.")

    api_key = settings.gemini_api_key.get_secret_value().strip()
    factory = client_factory or _default_client_factory
    client = factory(api_key, settings.brain.api_version)

    raw_voices: list[Any] = []
    seen_tokens: set[str] = set()
    token: str | None = None

    while True:
        if token is not None:
            resp = client.voices.list(type_=["prebuilt"], page_token=token)
        else:
            resp = client.voices.list(type_=["prebuilt"])
        raw_voices.extend(getattr(resp, "voices", None) or [])
        next_token = getattr(resp, "next_page_token", None)
        if not next_token or next_token in seen_tokens:
            break
        seen_tokens.add(next_token)
        token = next_token

    lang_needle = language_filter.strip().lower() if language_filter else None
    text_needle = query.strip().lower() if query else None

    results: list[VoiceInfo] = []
    for item in raw_voices:
        voice_id = str(getattr(item, "id", "") or "")
        if not voice_id:
            continue
        lang_code = str(getattr(item, "language_code", "") or "")
        display_name = str(getattr(item, "display_name", "") or voice_id)
        gender = str(getattr(item, "gender", "") or "unknown")
        accent = str(getattr(item, "accent", "") or "")
        persona = str(getattr(item, "persona", "") or "")
        description = str(getattr(item, "description", "") or "")

        if lang_needle and not lang_code.lower().startswith(lang_needle):
            continue
        if text_needle:
            haystack = " ".join((voice_id, display_name, accent, persona, description)).lower()
            if text_needle not in haystack:
                continue

        results.append(
            VoiceInfo(
                voice_id=voice_id,
                display_name=display_name,
                language_code=lang_code,
                gender=gender,
                accent=accent,
                persona=persona,
                description=description,
            )
        )

    results.sort(key=lambda v: (v.language_code.lower(), v.voice_id.lower()))
    return results


def format_voices_table(voices: Sequence[VoiceInfo], max_rows: int = 80) -> str:
    """Format prebuilt voices into a readable terminal table."""
    if not voices:
        return "No matching preset voices found."

    shown = list(voices[:max_rows])
    lines = [
        f"Showing {len(shown)} of {len(voices)} preset voice(s):",
        "Voice ID               | Lang   | Gender  | Display Name            | Notes",
        "-" * 96,
    ]
    for v in shown:
        note = v.description or v.persona or v.accent
        if len(note) > 42:
            note = note[:39] + "..."
        lines.append(
            f"{v.voice_id[:22]:<22} | {v.language_code[:6]:<6} | {v.gender[:7]:<7} "
            f"| {v.display_name[:23]:<23} | {note}"
        )
    if len(voices) > max_rows:
        omitted = len(voices) - max_rows
        lines.append(
            f"... {omitted} more voices omitted; pass --voice-lang (e.g. ta-IN) to filter."
        )
    return "\n".join(lines)
