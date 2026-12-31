"""Unit tests for Windows Bluetooth HFP diagnostics and PortAudio hot-rescan."""

from __future__ import annotations

from unittest.mock import patch

import sounddevice as sd

from jarvis.audio.bt_hfp import activate_handsfree_service, diagnose_hfp_endpoint
from jarvis.audio.devices import reinitialize_portaudio


def test_diagnose_hfp_endpoint_state_codes_and_hints() -> None:
    d_active = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(1, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[
            (1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)"),
            (1, "Headset", "Headset (OnePlus Nord Buds 4 Pro Hands-Free)"),
        ],
        btag_status="running",
    )
    assert d_active.capture_state == "active"
    assert d_active.mic_active is True
    assert d_active.a2dp_render_state == "active"
    assert d_active.hfp_render_state == "active"

    d_disabled = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(2, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[(1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)")],
        btag_status="running",
    )
    assert d_disabled.capture_state == "disabled"
    assert d_disabled.mic_active is False
    assert "Enable" in d_disabled.hint

    d_not_present = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(4, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[
            (1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)"),
            (4, "Headset", "Headset (OnePlus Nord Buds 4 Pro Hands-Free)"),
        ],
        btag_status="running",
    )
    assert d_not_present.capture_state == "not_present"
    assert "stereo audio only" in d_not_present.summary.lower()
    assert "phone" in d_not_present.hint.lower()

    d_unplugged = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(8, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[],
        btag_status="running",
    )
    assert d_unplugged.capture_state == "unplugged"


def test_activate_handsfree_service_short_circuits_and_polls() -> None:
    active_diag = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(1, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[(1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)")],
        btag_status="running",
    )
    with (
        patch("jarvis.audio.bt_hfp.diagnose_hfp_endpoint", return_value=active_diag),
        patch("jarvis.audio.bt_hfp._toggle_bt_hfp_service_win32") as mock_toggle,
    ):
        ok, diag = activate_handsfree_service("OnePlus Nord Buds 4 Pro")
        assert ok is True
        assert diag.mic_active is True
        mock_toggle.assert_not_called()

    inactive_diag = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(4, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[(1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)")],
        btag_status="running",
    )
    with (
        patch(
            "jarvis.audio.bt_hfp.diagnose_hfp_endpoint",
            side_effect=[inactive_diag, active_diag],
        ),
        patch(
            "jarvis.audio.bt_hfp._toggle_bt_hfp_service_win32",
            return_value=(True, "C4600A69AD6D", "ok"),
        ),
    ):
        ok, diag = activate_handsfree_service(
            "OnePlus Nord Buds 4 Pro", poll_timeout_s=1.0, poll_interval_s=0.1
        )
        assert ok is True
        assert diag.bt_address == "C4600A69AD6D"
        assert diag.mic_active is True

    with (
        patch("jarvis.audio.bt_hfp.diagnose_hfp_endpoint", return_value=inactive_diag),
        patch(
            "jarvis.audio.bt_hfp._toggle_bt_hfp_service_win32",
            return_value=(False, "C4600A69AD6D", "Access denied"),
        ),
    ):
        ok, diag = activate_handsfree_service("OnePlus Nord Buds 4 Pro")
        assert ok is False
        assert "Access denied" in diag.hint

    with (
        patch("jarvis.audio.bt_hfp.diagnose_hfp_endpoint", return_value=inactive_diag),
        patch(
            "jarvis.audio.bt_hfp._toggle_bt_hfp_service_win32",
            return_value=(True, "C4600A69AD6D", "Cycled"),
        ),
    ):
        ok, diag = activate_handsfree_service(
            "OnePlus Nord Buds 4 Pro", poll_timeout_s=0.2, poll_interval_s=0.1
        )
        assert ok is False
        assert "Remove device and Re-pair" in diag.hint


def test_reinitialize_portaudio_calls_term_and_init_and_handles_error() -> None:
    events: list[str] = []
    with (
        patch.object(sd, "_terminate", side_effect=lambda: events.append("term")),
        patch.object(sd, "_initialize", side_effect=lambda: events.append("init")),
    ):
        assert reinitialize_portaudio() is True
    assert events == ["term", "init"]

    with patch.object(sd, "_terminate", side_effect=RuntimeError("busy")):
        assert reinitialize_portaudio() is False


def test_diagnose_hfp_endpoint_reports_intel_sco_offload() -> None:
    d_offload = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(4, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[(1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)")],
        btag_status="running",
        sco_support_type=2,
    )
    assert d_offload.sco_support_type == 2
    assert "Sco Support Type=2" in d_offload.hint
    assert "fix_bt_sco_offload.ps1" in d_offload.hint

    d_inband = diagnose_hfp_endpoint(
        "OnePlus Nord Buds 4 Pro",
        capture_rows=[(4, "Headset", "Headset (OnePlus Nord Buds 4 Pro)")],
        render_rows=[(1, "Headphones", "Headphones (OnePlus Nord Buds 4 Pro)")],
        btag_status="running",
        sco_support_type=0,
    )
    assert d_inband.sco_support_type == 0
    assert "fix_bt_sco_offload.ps1" not in d_inband.hint
    assert "Connect Earbuds Mic" in d_inband.hint
