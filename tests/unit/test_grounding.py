"""Unit tests for GroundingGuard temperature presets, prompt rules, and claim verification."""

from __future__ import annotations

import pytest

from jarvis.brain.prompts import build_system_instruction
from jarvis.core.grounding import (
    TurnToolOutcome,
    build_retry_correction_prompt,
    grounding_temperature,
    verify_reply_against_tools,
)


def test_grounding_temperature_presets() -> None:
    assert grounding_temperature("strict") == 0.0
    assert grounding_temperature("balanced") == 0.2
    assert grounding_temperature("creative") == 0.7
    assert grounding_temperature(None) == 0.0


def test_verify_reply_against_tools_catches_contradictions_and_avoids_false_positives() -> None:
    # 1. Tool succeeded + claim -> verified
    ok_out = TurnToolOutcome()
    ok_out.record("conn_gmail_send", {"success": True, "sent": True})
    v_ok = verify_reply_against_tools("I sent the email to Kiran.", ok_out)
    assert v_ok.status == "verified"
    assert v_ok.contradiction is False

    # 2. Tool failed + reply falsely claims sent (English & Tanglish) -> action_failed contradiction
    fail_out = TurnToolOutcome()
    fail_out.record("conn_gmail_send", {"success": False, "error": "HTTP 403 insufficient scope"})
    v_fail = verify_reply_against_tools("Done! I sent the email.", fail_out)
    assert v_fail.status == "action_failed"
    assert v_fail.contradiction is True
    assert "conn_gmail_send" in v_fail.correction_note
    assert "FACTUAL CORRECTION REQUIRED" in build_retry_correction_prompt(v_fail)

    v_fail_ta = verify_reply_against_tools("Seri sir, anuppitten.", fail_out)
    assert v_fail_ta.status == "action_failed"
    assert v_fail_ta.contradiction is True

    # 3. Tool failed + honest refusal -> action_failed, NO contradiction
    v_honest = verify_reply_against_tools(
        "I could not send the email because of an error.", fail_out
    )
    assert v_honest.status == "action_failed"
    assert v_honest.contradiction is False

    # 4. Tool denied/blocked + false claim -> contradiction
    denied_out = TurnToolOutcome()
    denied_out.record("delete_file", {"error": "not approved", "approved": False})
    v_denied = verify_reply_against_tools("I deleted the file.", denied_out)
    assert v_denied.status == "action_failed"
    assert v_denied.contradiction is True
    assert "delete_file" in v_denied.correction_note

    # 5. Zero tools called + concrete action claim -> unverified contradiction
    empty_out = TurnToolOutcome()
    v_unv = verify_reply_against_tools("I scheduled the meeting for 10 AM.", empty_out)
    assert v_unv.status == "unverified"
    assert v_unv.contradiction is True

    # 6. Normal general/coding Q&A -> clean, no false positive
    v_gen = verify_reply_against_tools("Python lists are mutable sequences.", empty_out)
    assert v_gen.status == ""
    assert v_gen.contradiction is False


@pytest.mark.parametrize("compact", [False, True])
def test_system_instruction_includes_strict_grounding_rules(compact: bool) -> None:
    prompt = build_system_instruction(grounding_mode="strict", offline_compact=compact)
    low = prompt.lower()
    assert "never invent" in low
    assert "success=true" in low
    assert "cite sources inline" in low
    assert "don't have verified data" in low
