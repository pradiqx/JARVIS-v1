"""Unit tests for pure-Python Tamil Unicode to ASCII Tanglish transliteration."""

from __future__ import annotations

import pytest

from jarvis.core.tanglish import StreamingTanglishBuffer, contains_tamil, tamil_to_tanglish


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("Hello Sir, 100% ready!", "Hello Sir, 100% ready!"),
        ("வணக்கம்", "vanakkam"),
        ("ஆமா", "aama"),
        ("ஆமாம்", "aama"),
        ("சரி", "seri"),
        ("வேண்டாம்", "vendam"),
        ("வேணாம்", "vendam"),
        ("வணக்கம் சார், எப்படி இருக்கீங்க?", "vanakkam sir, epdi irukkeenga?"),
        ("நன்றி நண்பா!", "nandri nanba!"),
        ("https://example.com/?q=தமிழ்", "https://example.com/?q=tamil"),
        ("தாங்கள் / செய்கிறேன்", "thangal / seigiren"),
    ],
)
def test_tamil_to_tanglish_spoken_words_and_passthrough(raw: str, expected: str) -> None:
    out = tamil_to_tanglish(raw)
    assert out == expected
    assert contains_tamil(out) is False


def test_tamil_to_tanglish_conjuncts_grantha_digits_and_zero_unicode() -> None:
    samples = [
        "க்ஷேத்திரம் ஸ்ரீராம் ஜாவா ஷேர் ஸூப்பர் ஹலோ",
        "கற்றுக்கொள்ள பச்சை மழை கொஞ்சம் ரொம்ப",
        "எண் ௧௨௩ மற்றும் ஆஃபீஸ்",
        "\u0BBE\u0BCD",  # stray combining marks must be stripped cleanly
    ]
    for sample in samples:
        out = tamil_to_tanglish(sample)
        assert contains_tamil(out) is False, f"Tamil Unicode leaked in: {out!r}"

    assert "sri" in tamil_to_tanglish("ஸ்ரீராம்")
    assert "ksh" in tamil_to_tanglish("க்ஷ")
    assert "123" in tamil_to_tanglish("௧௨௩")
    assert tamil_to_tanglish("ஜாவா").startswith("j")
    assert tamil_to_tanglish("ஹலோ").startswith("h")


def test_streaming_tanglish_buffer_handles_split_syllables() -> None:
    buf = StreamingTanglishBuffer()
    parts = [
        buf.feed("வணக்"),
        buf.feed("கம் "),
        buf.feed("எப்"),
        buf.feed("படி "),
        buf.feed("இருக்"),
        buf.feed("கீங்க?"),
    ]
    parts.append(buf.flush())
    joined = "".join(parts)
    assert joined == "vanakkam epdi irukkeenga?"
    assert contains_tamil(joined) is False
    # Reset discards buffered word cleanly
    assert buf.feed("வண") == ""
    buf.reset()
    assert buf.flush() == ""


def test_streaming_tanglish_buffer_flushes_long_unspaced_run() -> None:
    buf = StreamingTanglishBuffer(max_hold_chars=8)
    emitted = buf.feed("அகரமுதலஎழுத்தெல்லாம்")
    assert emitted != ""
    assert contains_tamil(emitted) is False
    final = emitted + buf.flush()
    assert contains_tamil(final) is False
