"""Zero-dependency Tamil Unicode to natural spoken ASCII Tanglish transliterator."""

from __future__ import annotations

import re

from jarvis.core.native_accel import rs_module

_TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
_TAMIL_RUN_RE = re.compile(r"[\u0B80-\u0BFF]+")
_TAMIL_CONSONANT_SET = frozenset("கஙசஞடணதநபமயரலவழளறனஜஷஸஹஶ")
_PULLI = "\u0BCD"
_AYTHAM = "\u0B83"

_INDEPENDENT_VOWELS: dict[str, str] = {
    "\u0B85": "a",  # அ
    "\u0B86": "aa",  # ஆ
    "\u0B87": "i",  # இ
    "\u0B88": "ee",  # ஈ
    "\u0B89": "u",  # உ
    "\u0B8A": "oo",  # ஊ
    "\u0B8E": "e",  # எ
    "\u0B8F": "e",  # ஏ
    "\u0B90": "ai",  # ஐ
    "\u0B92": "o",  # ஒ
    "\u0B93": "o",  # ஓ
    "\u0B94": "au",  # ஔ
}

_VOWEL_SIGNS: dict[str, str] = {
    "\u0BBE": "aa",  # ா
    "\u0BBF": "i",  # ி
    "\u0BC0": "ee",  # ீ
    "\u0BC1": "u",  # ு
    "\u0BC2": "oo",  # ூ
    "\u0BC6": "e",  # ெ
    "\u0BC7": "e",  # ே
    "\u0BC8": "ai",  # ை
    "\u0BCA": "o",  # ொ
    "\u0BCB": "o",  # ோ
    "\u0BCC": "au",  # ௌ
}

_TAMIL_DIGITS: dict[str, str] = {chr(0x0BE6 + i): str(i) for i in range(10)}

# Natural spoken Tanglish dictionary for high-frequency words & approval terms.
_SPOKEN_WORD_MAP: dict[str, str] = {
    "வணக்கம்": "vanakkam",
    "நன்றி": "nandri",
    "ஆமா": "aama",
    "ஆமாம்": "aama",
    "சரி": "seri",
    "வேண்டாம்": "vendam",
    "வேணாம்": "vendam",
    "இல்ல": "illa",
    "இல்லை": "illa",
    "ஆம்": "aama",
    "எப்படி": "epdi",
    "நல்லா": "nalla",
    "நன்று": "nandru",
    "நன்றாக": "nandraga",
    "இருக்கேன்": "irukken",
    "இருக்கீங்க": "irukkeenga",
    "இருக்கீங்களா": "irukkeengala",
    "இருக்கு": "irukku",
    "இருக்க": "irukka",
    "இருந்தது": "irundhadhu",
    "சார்": "sir",
    "நண்பா": "nanba",
    "நண்பர்": "nanbar",
    "தாங்கள்": "thangal",
    "நீங்க": "neenga",
    "நீ": "nee",
    "நான்": "naan",
    "நாம": "naama",
    "என்ன": "enna",
    "எது": "edhu",
    "எங்கே": "enga",
    "எங்க": "enga",
    "எப்போ": "eppo",
    "எப்போது": "eppo",
    "ஏன்": "yen",
    "யார்": "yaar",
    "உங்களுக்கு": "ungalukku",
    "உங்கள்": "ungal",
    "உங்க": "unga",
    "எனக்கு": "enakku",
    "என்": "en",
    "என்னுடைய": "ennudaiya",
    "சொல்லுங்க": "sollunga",
    "சொல்லு": "sollu",
    "சொல்றேன்": "solren",
    "பண்ணுங்க": "pannunga",
    "பண்ணு": "pannu",
    "பண்றேன்": "panren",
    "பண்ணிட்டேன்": "pannitten",
    "பண்ணிடுறேன்": "pannidren",
    "செய்கிறேன்": "seigiren",
    "செய்கிறோம்": "seigirom",
    "செய்யலாம்": "seiyalam",
    "செய்": "sei",
    "பார்க்கலாம்": "paarkalam",
    "பாக்குறேன்": "paakuren",
    "பாருங்க": "paarunga",
    "பண்ண": "panna",
    "போறேன்": "poren",
    "போங்க": "ponga",
    "வாங்க": "vaanga",
    "வரேன்": "varen",
    "வந்தாச்சு": "vandhaachu",
    "கொஞ்சம்": "konjam",
    "ரொம்ப": "romba",
    "ஒரு": "oru",
    "நிமிஷம்": "nimisham",
    "காலை": "kaalai",
    "மாலை": "maalai",
    "இரவு": "iravu",
    "இன்னைக்கு": "innaiku",
    "இன்று": "indru",
    "நாளைக்கு": "naalaiku",
    "நேத்து": "nethu",
    "நேரம்": "neram",
    "உதவி": "udhavi",
    "வேணும்": "venum",
    "வேண்டும்": "venum",
    "முடியும்": "mudiyum",
    "முடியாது": "mudiyadhu",
    "தெரியும்": "theriyum",
    "தெரியாது": "theriyadhu",
    "புரியுது": "puriyudhu",
    "புரியல": "puriyala",
    "உள்ளது": "ullathu",
    "தயாராக": "thayaraaga",
    "மற்றும்": "matrum",
    "தமிழ்": "tamil",
    "சென்னை": "chennai",
    "காபி": "kaapi",
    "நிரல்": "niral",
    "பாடம்": "paadam",
    "தூங்கு": "thoongu",
    "இப்போ": "ippo",
    "அப்புறம்": "appuram",
    "ஓகே": "ok",
    "மன்னிக்கவும்": "mannikkavum",
    "நல்ல": "nalla",
    "கண்டிப்பா": "kandippa",
    "அது": "adhu",
    "இது": "idhu",
    "அதை": "adhai",
    "இதை": "idhai",
    "ஆனால்": "aanal",
    "அதனால": "adhanaala",
    "இருக்கிறது": "irukkiradhu",
    "போல": "pola",
    "கூட": "kooda",
    "மட்டும்": "mattum",
    "எல்லாம்": "ellam",
    "எல்லா": "ella",
}

_BASE_CONSONANT: dict[str, str] = {
    "க": "k",
    "ங": "ng",
    "ச": "s",
    "ஞ": "nj",
    "ட": "t",
    "ண": "n",
    "த": "th",
    "ந": "n",
    "ப": "p",
    "ம": "m",
    "ய": "y",
    "ர": "r",
    "ல": "l",
    "வ": "v",
    "ழ": "zh",
    "ள": "l",
    "ற": "r",
    "ன": "n",
    "ஜ": "j",
    "ஷ": "sh",
    "ஸ": "s",
    "ஹ": "h",
    "ஶ": "sh",
}

_NASAL_VOICED: dict[str, str] = {
    "க": "g",
    "ச": "j",
    "ட": "d",
    "த": "dh",
    "ப": "b",
    "ற": "dr",
}

_INTERVOCALIC_VOICED: dict[str, str] = {
    "க": "g",
    "ட": "d",
    "ப": "b",
}

_NASALS = frozenset("ஙஞணநமன")


def contains_tamil(text: str) -> bool:
    """Return True if text contains any Tamil Unicode codepoint (U+0B80-U+0BFF)."""
    if not text:
        return False
    rs = rs_module()
    if rs is not None:
        try:
            return bool(rs.contains_tamil_fast(text))
        except OSError:
            pass
    return bool(_TAMIL_CHAR_RE.search(text))


def _transliterate_tamil_word(word: str) -> str:
    """Transliterate a contiguous Tamil Unicode run into plain ASCII spoken Tanglish."""
    if not word:
        return ""
    mapped = _SPOKEN_WORD_MAP.get(word)
    if mapped is not None:
        return mapped

    out: list[str] = []
    n = len(word)
    i = 0
    prev_nasal = False
    prev_vowel = False
    prev_geminate: str | None = None

    while i < n:
        ch = word[i]

        # Special multi-codepoint conjuncts (ஸ்ரீ is 4 codepoints: ஸ + ் + ர + ீ)
        if word[i : i + 4] == "ஸ்ரீ":
            out.append("sri")
            i += 4
            prev_nasal = False
            prev_vowel = True
            prev_geminate = None
            continue
        if word[i : i + 3] == "க்ஷ":
            consonant = "ksh"
            i += 3
            if i < n and word[i] == _PULLI:
                out.append(consonant)
                i += 1
                prev_vowel = False
            elif i < n and word[i] in _VOWEL_SIGNS:
                out.append(consonant + _VOWEL_SIGNS[word[i]])
                i += 1
                prev_vowel = True
            else:
                out.append(consonant + "a")
                prev_vowel = True
            prev_nasal = False
            prev_geminate = None
            continue

        if ch in _TAMIL_DIGITS:
            out.append(_TAMIL_DIGITS[ch])
            i += 1
            prev_nasal = False
            prev_vowel = False
            prev_geminate = None
            continue

        if ch in _INDEPENDENT_VOWELS:
            out.append(_INDEPENDENT_VOWELS[ch])
            i += 1
            prev_nasal = False
            prev_vowel = True
            prev_geminate = None
            continue

        if ch == _AYTHAM:
            out.append("h")
            i += 1
            prev_nasal = False
            prev_vowel = False
            prev_geminate = None
            continue

        if ch in _TAMIL_CONSONANT_SET:
            next_ch = word[i + 1] if i + 1 < n else ""
            has_pulli = next_ch == _PULLI
            vowel_sign = _VOWEL_SIGNS.get(next_ch)

            if prev_geminate == "ச" and ch == "ச":
                roman = "ch"
            elif prev_geminate == "ற" and ch == "ற":
                roman = "tr"
            elif prev_geminate == "த" and ch == "த":
                roman = "th"
            elif prev_geminate == ch:
                roman = _BASE_CONSONANT[ch]
            elif prev_nasal and ch in _NASAL_VOICED:
                roman = _NASAL_VOICED[ch]
            elif prev_vowel and not has_pulli and ch in _INTERVOCALIC_VOICED:
                roman = _INTERVOCALIC_VOICED[ch]
            else:
                roman = _BASE_CONSONANT[ch]

            if has_pulli:
                after_pulli = word[i + 2] if i + 2 < n else ""
                if ch == "ற" and after_pulli == "ற":
                    out.append("t")
                elif ch == "ச" and after_pulli == "ச":
                    out.append("c")
                elif ch == "த" and after_pulli == "த":
                    out.append("t")
                else:
                    out.append(roman)
                prev_geminate = ch if after_pulli == ch else None
                prev_nasal = ch in _NASALS
                prev_vowel = False
                i += 2
                continue

            if vowel_sign is not None:
                out.append(roman + vowel_sign)
                prev_vowel = True
                i += 2
            else:
                # Word-final bare consonant rarely drops intrinsic 'a' except rare loanwords
                out.append(roman + "a")
                prev_vowel = True
                i += 1
            prev_nasal = False
            prev_geminate = None
            continue

        # Drop standalone combining marks or unmapped Tamil symbols (zero Tamil script output)
        i += 1
        prev_geminate = None

    return "".join(out)


def tamil_to_tanglish(text: str) -> str:
    """Convert any Tamil Unicode runs in text into natural spoken ASCII Tanglish."""
    if not text:
        return text
    rs = rs_module()
    if rs is not None:
        try:
            return str(rs.tamil_to_tanglish_fast(text))
        except OSError:
            pass
    if not _TAMIL_CHAR_RE.search(text):
        return text
    converted = _TAMIL_RUN_RE.sub(lambda m: _transliterate_tamil_word(m.group(0)), text)
    return _TAMIL_CHAR_RE.sub("", converted)


class StreamingTanglishBuffer:
    """Buffers an in-progress trailing Tamil word across streaming chunks."""

    def __init__(self, max_hold_chars: int = 32) -> None:
        self._max_hold_chars = max(8, max_hold_chars)
        self._buf = ""

    def reset(self) -> None:
        """Discard any buffered characters."""
        self._buf = ""

    def feed(self, chunk: str) -> str:
        """Consume a streaming chunk and emit completed ASCII/Tanglish prefix."""
        if not chunk:
            return ""
        self._buf += chunk
        if not contains_tamil(self._buf):
            out = self._buf
            self._buf = ""
            return out

        match = re.search(r"[\u0B80-\u0BFF]+$", self._buf)
        if match is None:
            # Buffer ends on a boundary (space, punctuation, or Latin char); safe to flush all.
            out = tamil_to_tanglish(self._buf)
            self._buf = ""
            return out

        tail = match.group(0)
        head = self._buf[: match.start()]
        if len(tail) <= self._max_hold_chars:
            self._buf = tail
            return tamil_to_tanglish(head) if head else ""

        # Safety valve for abnormally long unspaced Tamil runs: emit up to a consonant boundary.
        split_at = len(tail) - 2
        while split_at > 0 and (tail[split_at] in _VOWEL_SIGNS or tail[split_at] == _PULLI):
            split_at -= 1
        if split_at <= 0:
            self._buf = tail
            return tamil_to_tanglish(head) if head else ""

        emit_raw = head + tail[:split_at]
        self._buf = tail[split_at:]
        return tamil_to_tanglish(emit_raw)

    def flush(self) -> str:
        """Transliterate and emit any remaining buffered text."""
        if not self._buf:
            return ""
        out = tamil_to_tanglish(self._buf)
        self._buf = ""
        return out


__all__ = [
    "StreamingTanglishBuffer",
    "contains_tamil",
    "tamil_to_tanglish",
]
