"""Unit tests for UTF-8 Tamil logging and automatic secret redaction."""

from __future__ import annotations

import logging
from pathlib import Path

from jarvis.config.logging_setup import configure_logging, get_logger, redact_text


def test_redact_text_masks_google_keys_and_bearer_tokens() -> None:
    sample = "Connected with AIzaSyA1234567890abcdef and Bearer tok_xyz123"
    scrubbed = redact_text(sample)

    assert "AIzaSyA1234567890abcdef" not in scrubbed
    assert "tok_xyz123" not in scrubbed
    assert "[REDACTED_GOOGLE_KEY]" in scrubbed
    assert "Bearer [REDACTED]" in scrubbed


def test_logging_writes_utf8_tamil_and_redacts_secrets(tmp_path: Path) -> None:
    log_file = configure_logging(tmp_path / "logs", level="INFO", console=False)
    logger = get_logger("tests.logging")

    secret = "AIzaSecretLeakCheck123456789"
    logger.info(
        "tamil_transcript",
        text="வணக்கம் JARVIS, chrome open pannu",
        api_key=secret,
        note=f"key={secret}",
    )

    logging.shutdown()
    contents = log_file.read_text(encoding="utf-8")

    assert "வணக்கம் JARVIS" in contents
    assert secret not in contents
    assert "[REDACTED]" in contents
    assert "[REDACTED_GOOGLE_KEY]" in contents
