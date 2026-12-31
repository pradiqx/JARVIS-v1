"""Unit tests for independent Bluetooth Earbuds detection, routing, and live switching."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.audio.capture import AudioCapture
from jarvis.audio.devices import AudioDeviceError, AudioDeviceInfo
from jarvis.audio.earbuds import (
    detect_bluetooth_earbuds,
    filter_clean_endpoints,
    resolve_mode_devices,
)
from jarvis.audio.playback import AudioPlayback
from jarvis.cli.parser import build_repl_parser
from jarvis.config.settings import load_settings


def _mock_host_devices(*, include_hfp_mic: bool = False, include_buds: bool = True) -> list[Any]:
    devs = [
        AudioDeviceInfo(
            index=1,
            name="Microphone Array (Intel Smart",
            hostapi="MME",
            max_input_channels=4,
            max_output_channels=0,
            default_samplerate=44100,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=11,
            name="Speakers (Realtek(R) Audio)",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=True,
        ),
        AudioDeviceInfo(
            index=12,
            name="Microphone Array (Intel Smart Sound Technology)",
            hostapi="Windows WASAPI",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=48000,
            is_default_input=True,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=14,
            name=r"Output 1 (@System32\drivers\btha2dp.sys,#1;(OnePlus Nord Buds 4 Pro))",
            hostapi="Windows WDM-KS",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]
    if include_buds:
        devs.extend(
            [
                AudioDeviceInfo(
                    index=3,
                    name="Headphones (OnePlus Nord Buds 4",
                    hostapi="MME",
                    max_input_channels=0,
                    max_output_channels=2,
                    default_samplerate=44100,
                    is_default_input=False,
                    is_default_output=False,
                ),
                AudioDeviceInfo(
                    index=10,
                    name="Headphones (OnePlus Nord Buds 4 Pro)",
                    hostapi="Windows WASAPI",
                    max_input_channels=0,
                    max_output_channels=2,
                    default_samplerate=48000,
                    is_default_input=False,
                    is_default_output=False,
                ),
            ]
        )
    if include_hfp_mic:
        devs.append(
            AudioDeviceInfo(
                index=18,
                name="Headset (OnePlus Nord Buds 4 Pro Hands-Free)",
                hostapi="Windows WASAPI",
                max_input_channels=1,
                max_output_channels=0,
                default_samplerate=16000,
                is_default_input=False,
                is_default_output=False,
            )
        )
    return devs


def _mock_pnp_rows() -> list[dict[str, str]]:
    return [
        {"Status": "OK", "Class": "Bluetooth", "FriendlyName": "OnePlus Nord Buds 4 Pro"},
        {
            "Status": "OK",
            "Class": "Bluetooth",
            "FriendlyName": "OnePlus Nord Buds 4 Pro Avrcp Transport",
        },
        {
            "Status": "OK",
            "Class": "AudioEndpoint",
            "FriendlyName": "Headphones (OnePlus Nord Buds 4 Pro)",
        },
        {
            "Status": "Unknown",
            "Class": "AudioEndpoint",
            "FriendlyName": "Headset (OnePlus Nord Buds 4 Pro Hands-Free)",
        },
        {"Status": "OK", "Class": "Bluetooth", "FriendlyName": "OnePlus Nord Buds 2r"},
    ]


def test_detect_bluetooth_earbuds_prefers_wasapi_and_excludes_wdmks() -> None:
    devs = _mock_host_devices(include_hfp_mic=False)
    found = detect_bluetooth_earbuds(
        target_name="OnePlus Nord Buds 4 Pro",
        devices=devs,
        pnp_rows=_mock_pnp_rows(),
    )
    assert len(found) == 2
    assert found[0].name == "OnePlus Nord Buds 4 Pro"
    assert found[0].is_target is True
    assert found[0].is_connected is True
    assert found[0].output_active is True
    assert found[0].input_active is False
    assert found[0].output_device_index == 10
    assert found[0].hostapi == "Windows WASAPI"
    assert found[0].status == "Connected (Stereo)"

    assert found[1].name == "OnePlus Nord Buds 2r"
    assert found[1].is_target is False
    assert found[1].is_connected is False
    assert found[1].status == "Paired (Disconnected)"

    clean_out = filter_clean_endpoints("output", devices=devs)
    assert all("@system32" not in r["name"].lower() for r in clean_out)
    assert all("Buds 4 Pro" in r["name"] or "Realtek" in r["name"] for r in clean_out)


def test_resolve_mode_devices_system_hybrid_full_and_disconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.input_device = 12
    settings.audio.output_device = 11

    # 1. System Audio mode keeps existing mic/speaker untouched
    settings.audio.earbuds.mode = "system"
    r_sys = resolve_mode_devices(
        settings, devices=_mock_host_devices(), pnp_rows=_mock_pnp_rows()
    )
    assert r_sys.mode == "system"
    assert r_sys.input_spec == 12
    assert r_sys.output_spec == 11

    # 2. Earbuds hybrid mode (A2DP speaker active, Hands-Free mic inactive)
    settings.audio.earbuds.mode = "earbuds"
    r_hyb = resolve_mode_devices(
        settings, devices=_mock_host_devices(include_hfp_mic=False), pnp_rows=_mock_pnp_rows()
    )
    assert r_hyb.mode == "earbuds"
    assert r_hyb.output_spec == 10
    assert r_hyb.input_spec == 12
    assert r_hyb.hybrid_mic_fallback is True
    assert settings.audio.input_device == 12
    assert settings.audio.output_device == 11

    # 3. Earbuds full mode (both speaker & Hands-Free mic active)
    r_full = resolve_mode_devices(
        settings, devices=_mock_host_devices(include_hfp_mic=True), pnp_rows=_mock_pnp_rows()
    )
    assert r_full.mode == "earbuds"
    assert r_full.output_spec == 10
    assert r_full.input_spec == 18
    assert r_full.hybrid_mic_fallback is False

    # 4. Disconnected auto-fallback returns System Audio cleanly
    settings.audio.earbuds.auto_fallback_to_system = True
    r_fb = resolve_mode_devices(
        settings, devices=_mock_host_devices(include_buds=False), pnp_rows=[]
    )
    assert r_fb.mode == "system"
    assert r_fb.disconnected_fallback is True
    assert r_fb.output_spec == 11

    # 5. Disconnected with auto-fallback disabled raises AudioDeviceError
    settings.audio.earbuds.auto_fallback_to_system = False
    with pytest.raises(AudioDeviceError, match="OnePlus Nord Buds 4 Pro"):
        resolve_mode_devices(
            settings, devices=_mock_host_devices(include_buds=False), pnp_rows=[]
        )


@pytest.mark.asyncio
async def test_capture_and_playback_switch_device_non_destructive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.input_device = 12
    settings.audio.output_device = 11

    cap = AudioCapture(settings.audio)
    pb = AudioPlayback(settings.audio)
    await cap.switch_device(18, persist_to_config=False)
    await pb.switch_device(10, persist_to_config=False)

    assert cap._active_spec == 18
    assert pb._active_spec == 10
    assert settings.audio.input_device == 12
    assert settings.audio.output_device == 11


def test_cli_audio_subparser_actions() -> None:
    parser = build_repl_parser()
    ns1 = parser.parse_args(["audio", "earbuds"])
    assert ns1.command == "audio" and ns1.cli_action == "earbuds"
    ns2 = parser.parse_args(["audio", "mode", "earbuds", "--device", "OnePlus Nord Buds 4 Pro"])
    assert ns2.mode == "earbuds" and ns2.device == "OnePlus Nord Buds 4 Pro"
    ns3 = parser.parse_args(["audio", "test-speaker", "--device", "10"])
    assert ns3.cli_action == "test-speaker" and ns3.device == "10"


def test_resolve_mode_devices_sanitizes_wdmks_system_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.input_device = 16
    settings.audio.output_device = 11

    devs = [
        *_mock_host_devices(include_hfp_mic=False, include_buds=True),
        AudioDeviceInfo(
            index=16,
            name=r"Input (@System32\drivers\btha2dp.sys,#1;(OnePlus Nord Buds 4 Pro))",
            hostapi="Windows WDM-KS",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]

    # System Audio mode replaces unusable WDM-KS #16 with None (OS default) without mutating config.
    settings.audio.earbuds.mode = "system"
    r_sys = resolve_mode_devices(settings, devices=devs, pnp_rows=_mock_pnp_rows())
    assert r_sys.input_spec is None
    assert r_sys.output_spec == 11
    assert "saved #16 unavailable" in r_sys.input_label
    assert settings.audio.input_device == 16

    # Earbuds hybrid mode also routes mic to OS default (None) instead of crashing on #16.
    settings.audio.earbuds.mode = "earbuds"
    r_hyb = resolve_mode_devices(settings, devices=devs, pnp_rows=_mock_pnp_rows())
    assert r_hyb.mode == "earbuds"
    assert r_hyb.output_spec == 10
    assert r_hyb.input_spec is None
    assert r_hyb.hybrid_mic_fallback is True
    assert "saved #16 unavailable" in r_hyb.input_label
    assert settings.audio.input_device == 16


def test_resolve_mode_devices_hfp_pairing_ptt_and_8khz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.input_device = 12
    settings.audio.output_device = 11
    settings.audio.earbuds.mode = "earbuds"
    settings.audio.earbuds.pair_hfp_output_with_mic = True

    devs = [
        *_mock_host_devices(include_hfp_mic=False, include_buds=True),
        AudioDeviceInfo(
            index=18,
            name="Headset (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WASAPI",
            max_input_channels=1,
            max_output_channels=0,
            default_samplerate=8000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=19,
            name="Headset (OnePlus Nord Buds 4 Pro Hands-Free)",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=1,
            default_samplerate=16000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]

    # Always-On pairs 8 kHz CVSD HFP mic #18 with HFP call speaker #19 automatically.
    settings.audio.earbuds.mic_mode = "always_on"
    r_on = resolve_mode_devices(settings, devices=devs, pnp_rows=_mock_pnp_rows())
    assert r_on.input_spec == 18
    assert r_on.output_spec == 19
    assert r_on.waiting_for_hfp_mic is False

    # Disabling HFP speaker pairing keeps A2DP stereo #10.
    settings.audio.earbuds.pair_hfp_output_with_mic = False
    r_a2dp = resolve_mode_devices(settings, devices=devs, pnp_rows=_mock_pnp_rows())
    assert r_a2dp.input_spec == 18
    assert r_a2dp.output_spec == 10

    # Push-to-Talk idle stays on crisp A2DP stereo #10 and System mic #12.
    settings.audio.earbuds.pair_hfp_output_with_mic = True
    settings.audio.earbuds.mic_mode = "push_to_talk"
    r_idle = resolve_mode_devices(
        settings, devices=devs, pnp_rows=_mock_pnp_rows(), ptt_active=False
    )
    assert r_idle.mic_mode == "push_to_talk"
    assert r_idle.ptt_active is False
    assert r_idle.input_spec == 12
    assert r_idle.output_spec == 10

    # Push-to-Talk active opens earbuds mic #18 + paired HFP call speaker #19.
    r_ptt = resolve_mode_devices(
        settings, devices=devs, pnp_rows=_mock_pnp_rows(), ptt_active=True
    )
    assert r_ptt.ptt_active is True
    assert r_ptt.input_spec == 18
    assert r_ptt.output_spec == 19


def test_cli_audio_connect_mic_mode_and_ptt_subparsers() -> None:
    parser = build_repl_parser()
    ns1 = parser.parse_args(["audio", "connect-mic"])
    assert ns1.cli_action == "connect-mic"
    ns2 = parser.parse_args(["audio", "mic-mode", "push_to_talk"])
    assert ns2.cli_action == "mic-mode" and ns2.mic_mode == "push_to_talk"
    ns3 = parser.parse_args(["audio", "ptt"])
    assert ns3.cli_action == "ptt"


def test_find_explicit_device_promotes_directsound_and_mme_to_wasapi() -> None:
    from jarvis.audio.earbuds import _find_explicit_device

    catalog = [
        AudioDeviceInfo(
            index=3,
            name="Headphones (OnePlus Nord Buds 4",
            hostapi="MME",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=44100,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=10,
            name="Headphones (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows DirectSound",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=12,
            name="Headphones (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=15,
            name="Speakers (USB DAC Only)",
            hostapi="Windows DirectSound",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]

    promoted_ds = _find_explicit_device(10, "output", catalog)
    assert promoted_ds is not None and promoted_ds.index == 12
    assert promoted_ds.hostapi == "Windows WASAPI"

    promoted_mme = _find_explicit_device("3", "output", catalog)
    assert promoted_mme is not None and promoted_mme.index == 12
    assert promoted_mme.hostapi == "Windows WASAPI"

    # No matching WASAPI endpoint exists -> retain original DirectSound device.
    unmatched = _find_explicit_device(15, "output", catalog)
    assert unmatched is not None and unmatched.index == 15
    assert unmatched.hostapi == "Windows DirectSound"
