use pyo3::prelude::*;

const PULLI: char = '\u{0BCD}';
const AYTHAM: char = '\u{0B83}';

#[inline]
fn is_tamil_char(ch: char) -> bool {
    ('\u{0B80}'..='\u{0BFF}').contains(&ch)
}

#[inline]
fn contains_tamil_impl(text: &str) -> bool {
    // Fast UTF-8 byte scan: U+0B80..=U+0BFF encodes as [0xE0, 0xAE..=0xAF, 0x80..=0xBF].
    let bytes = text.as_bytes();
    let mut i = 0;
    while i + 2 < bytes.len() {
        if bytes[i] == 0xE0 && (bytes[i + 1] == 0xAE || bytes[i + 1] == 0xAF) {
            return true;
        }
        i += 1;
    }
    false
}

#[inline]
fn spoken_word_map(word: &str) -> Option<&'static str> {
    Some(match word {
        "வணக்கம்" => "vanakkam",
        "நன்றி" => "nandri",
        "ஆமா" => "aama",
        "ஆமாம்" => "aama",
        "சரி" => "seri",
        "வேண்டாம்" => "vendam",
        "வேணாம்" => "vendam",
        "இல்ல" => "illa",
        "இல்லை" => "illa",
        "ஆம்" => "aama",
        "எப்படி" => "epdi",
        "நல்லா" => "nalla",
        "நன்று" => "nandru",
        "நன்றாக" => "nandraga",
        "இருக்கேன்" => "irukken",
        "இருக்கீங்க" => "irukkeenga",
        "இருக்கீங்களா" => "irukkeengala",
        "இருக்கு" => "irukku",
        "இருக்க" => "irukka",
        "இருந்தது" => "irundhadhu",
        "சார்" => "sir",
        "நண்பா" => "nanba",
        "நண்பர்" => "nanbar",
        "தாங்கள்" => "thangal",
        "நீங்க" => "neenga",
        "நீ" => "nee",
        "நான்" => "naan",
        "நாம" => "naama",
        "என்ன" => "enna",
        "எது" => "edhu",
        "எங்கே" => "enga",
        "எங்க" => "enga",
        "எப்போ" => "eppo",
        "எப்போது" => "eppo",
        "ஏன்" => "yen",
        "யார்" => "yaar",
        "உங்களுக்கு" => "ungalukku",
        "உங்கள்" => "ungal",
        "உங்க" => "unga",
        "எனக்கு" => "enakku",
        "என்" => "en",
        "என்னுடைய" => "ennudaiya",
        "சொல்லுங்க" => "sollunga",
        "சொல்லு" => "sollu",
        "சொல்றேன்" => "solren",
        "பண்ணுங்க" => "pannunga",
        "பண்ணு" => "pannu",
        "பண்றேன்" => "panren",
        "பண்ணிட்டேன்" => "pannitten",
        "பண்ணிடுறேன்" => "pannidren",
        "செய்கிறேன்" => "seigiren",
        "செய்கிறோம்" => "seigirom",
        "செய்யலாம்" => "seiyalam",
        "செய்" => "sei",
        "பார்க்கலாம்" => "paarkalam",
        "பாக்குறேன்" => "paakuren",
        "பாருங்க" => "paarunga",
        "பண்ண" => "panna",
        "போறேன்" => "poren",
        "போங்க" => "ponga",
        "வாங்க" => "vaanga",
        "வரேன்" => "varen",
        "வந்தாச்சு" => "vandhaachu",
        "கொஞ்சம்" => "konjam",
        "ரொம்ப" => "romba",
        "ஒரு" => "oru",
        "நிமிஷம்" => "nimisham",
        "காலை" => "kaalai",
        "மாலை" => "maalai",
        "இரவு" => "iravu",
        "இன்னைக்கு" => "innaiku",
        "இன்று" => "indru",
        "நாளைக்கு" => "naalaiku",
        "நேத்து" => "nethu",
        "நேரம்" => "neram",
        "உதவி" => "udhavi",
        "வேணும்" => "venum",
        "வேண்டும்" => "venum",
        "முடியும்" => "mudiyum",
        "முடியாது" => "mudiyadhu",
        "தெரியும்" => "theriyum",
        "தெரியாது" => "theriyadhu",
        "புரியுது" => "puriyudhu",
        "புரியல" => "puriyala",
        "உள்ளது" => "ullathu",
        "தயாராக" => "thayaraaga",
        "மற்றும்" => "matrum",
        "தமிழ்" => "tamil",
        "சென்னை" => "chennai",
        "காபி" => "kaapi",
        "நிரல்" => "niral",
        "பாடம்" => "paadam",
        "தூங்கு" => "thoongu",
        "இப்போ" => "ippo",
        "அப்புறம்" => "appuram",
        "ஓகே" => "ok",
        "மன்னிக்கவும்" => "mannikkavum",
        "நல்ல" => "nalla",
        "கண்டிப்பா" => "kandippa",
        "அது" => "adhu",
        "இது" => "idhu",
        "அதை" => "adhai",
        "இதை" => "idhai",
        "ஆனால்" => "aanal",
        "அதனால" => "adhanaala",
        "இருக்கிறது" => "irukkiradhu",
        "போல" => "pola",
        "கூட" => "kooda",
        "மட்டும்" => "mattum",
        "எல்லாம்" => "ellam",
        "எல்லா" => "ella",
        _ => return None,
    })
}

#[inline]
fn independent_vowel(ch: char) -> Option<&'static str> {
    Some(match ch {
        '\u{0B85}' => "a",
        '\u{0B86}' => "aa",
        '\u{0B87}' => "i",
        '\u{0B88}' => "ee",
        '\u{0B89}' => "u",
        '\u{0B8A}' => "oo",
        '\u{0B8E}' => "e",
        '\u{0B8F}' => "e",
        '\u{0B90}' => "ai",
        '\u{0B92}' => "o",
        '\u{0B93}' => "o",
        '\u{0B94}' => "au",
        _ => return None,
    })
}

#[inline]
fn vowel_sign(ch: char) -> Option<&'static str> {
    Some(match ch {
        '\u{0BBE}' => "aa",
        '\u{0BBF}' => "i",
        '\u{0BC0}' => "ee",
        '\u{0BC1}' => "u",
        '\u{0BC2}' => "oo",
        '\u{0BC6}' => "e",
        '\u{0BC7}' => "e",
        '\u{0BC8}' => "ai",
        '\u{0BCA}' => "o",
        '\u{0BCB}' => "o",
        '\u{0BCC}' => "au",
        _ => return None,
    })
}

#[inline]
fn base_consonant(ch: char) -> Option<&'static str> {
    Some(match ch {
        'க' => "k",
        'ங' => "ng",
        'ச' => "s",
        'ஞ' => "nj",
        'ட' => "t",
        'ண' => "n",
        'த' => "th",
        'ந' => "n",
        'ப' => "p",
        'ம' => "m",
        'ய' => "y",
        'ர' => "r",
        'ல' => "l",
        'வ' => "v",
        'ழ' => "zh",
        'ள' => "l",
        'ற' => "r",
        'ன' => "n",
        'ஜ' => "j",
        'ஷ' => "sh",
        'ஸ' => "s",
        'ஹ' => "h",
        'ஶ' => "sh",
        _ => return None,
    })
}

#[inline]
fn nasal_voiced(ch: char) -> Option<&'static str> {
    Some(match ch {
        'க' => "g",
        'ச' => "j",
        'ட' => "d",
        'த' => "dh",
        'ப' => "b",
        'ற' => "dr",
        _ => return None,
    })
}

#[inline]
fn intervocalic_voiced(ch: char) -> Option<&'static str> {
    Some(match ch {
        'க' => "g",
        'ட' => "d",
        'ப' => "b",
        _ => return None,
    })
}

#[inline]
fn is_nasal(ch: char) -> bool {
    matches!(ch, 'ங' | 'ஞ' | 'ண' | 'ந' | 'ம' | 'ன')
}

fn transliterate_tamil_word(word: &str, out: &mut String) {
    if word.is_empty() {
        return;
    }
    if let Some(mapped) = spoken_word_map(word) {
        out.push_str(mapped);
        return;
    }

    let chars: Vec<char> = word.chars().collect();
    let n = chars.len();
    let mut i = 0usize;
    let mut prev_nasal = false;
    let mut prev_vowel = false;
    let mut prev_geminate: Option<char> = None;

    while i < n {
        let ch = chars[i];

        // ஸ்ரீ = ஸ + ் + ர + ீ (4 codepoints)
        if i + 4 <= n && chars[i..i + 4] == ['ஸ', '\u{0BCD}', 'ர', '\u{0BC0}'] {
            out.push_str("sri");
            i += 4;
            prev_nasal = false;
            prev_vowel = true;
            prev_geminate = None;
            continue;
        }
        // க்ஷ = க + ் + ஷ (3 codepoints)
        if i + 3 <= n && chars[i..i + 3] == ['க', '\u{0BCD}', 'ஷ'] {
            out.push_str("ksh");
            i += 3;
            if i < n && chars[i] == PULLI {
                i += 1;
                prev_vowel = false;
            } else if i < n {
                if let Some(vs) = vowel_sign(chars[i]) {
                    out.push_str(vs);
                    i += 1;
                    prev_vowel = true;
                } else {
                    out.push('a');
                    prev_vowel = true;
                }
            } else {
                out.push('a');
                prev_vowel = true;
            }
            prev_nasal = false;
            prev_geminate = None;
            continue;
        }

        if ('\u{0BE6}'..='\u{0BEF}').contains(&ch) {
            out.push(((ch as u32 - 0x0BE6 + '0' as u32) as u8) as char);
            i += 1;
            prev_nasal = false;
            prev_vowel = false;
            prev_geminate = None;
            continue;
        }

        if let Some(v) = independent_vowel(ch) {
            out.push_str(v);
            i += 1;
            prev_nasal = false;
            prev_vowel = true;
            prev_geminate = None;
            continue;
        }

        if ch == AYTHAM {
            out.push('h');
            i += 1;
            prev_nasal = false;
            prev_vowel = false;
            prev_geminate = None;
            continue;
        }

        if let Some(base) = base_consonant(ch) {
            let next_ch = chars.get(i + 1).copied();
            let has_pulli = next_ch == Some(PULLI);
            let vs = next_ch.and_then(vowel_sign);

            let roman = if prev_geminate == Some('ச') && ch == 'ச' {
                "ch"
            } else if prev_geminate == Some('ற') && ch == 'ற' {
                "tr"
            } else if prev_geminate == Some('த') && ch == 'த' {
                "th"
            } else if prev_geminate == Some(ch) {
                base
            } else if prev_nasal {
                nasal_voiced(ch).unwrap_or(base)
            } else if prev_vowel && !has_pulli {
                intervocalic_voiced(ch).unwrap_or(base)
            } else {
                base
            };

            if has_pulli {
                let after_pulli = chars.get(i + 2).copied();
                if ch == 'ற' && after_pulli == Some('ற') {
                    out.push('t');
                } else if ch == 'ச' && after_pulli == Some('ச') {
                    out.push('c');
                } else if ch == 'த' && after_pulli == Some('த') {
                    out.push('t');
                } else {
                    out.push_str(roman);
                }
                prev_geminate = if after_pulli == Some(ch) {
                    Some(ch)
                } else {
                    None
                };
                prev_nasal = is_nasal(ch);
                prev_vowel = false;
                i += 2;
                continue;
            }

            if let Some(v) = vs {
                out.push_str(roman);
                out.push_str(v);
                prev_vowel = true;
                i += 2;
            } else {
                out.push_str(roman);
                out.push('a');
                prev_vowel = true;
                i += 1;
            }
            prev_nasal = false;
            prev_geminate = None;
            continue;
        }

        // Drop standalone combining marks or unmapped Tamil symbols.
        i += 1;
        prev_geminate = None;
    }
}

fn tamil_to_tanglish_impl(text: &str) -> String {
    if text.is_empty() || !contains_tamil_impl(text) {
        return text.to_owned();
    }
    let mut out = String::with_capacity(text.len());
    let mut run_start: Option<usize> = None;

    for (idx, ch) in text.char_indices() {
        if is_tamil_char(ch) {
            if run_start.is_none() {
                run_start = Some(idx);
            }
        } else {
            if let Some(start) = run_start.take() {
                transliterate_tamil_word(&text[start..idx], &mut out);
            }
            out.push(ch);
        }
    }
    if let Some(start) = run_start {
        transliterate_tamil_word(&text[start..], &mut out);
    }
    out.retain(|c| !is_tamil_char(c));
    out
}

#[inline]
fn is_word_byte_or_char(s: &str, byte_idx: usize, before: bool) -> bool {
    if before {
        if byte_idx == 0 {
            return false;
        }
        s[..byte_idx]
            .chars()
            .next_back()
            .is_some_and(|c| c.is_alphanumeric() || c == '_')
    } else {
        if byte_idx >= s.len() {
            return false;
        }
        s[byte_idx..]
            .chars()
            .next()
            .is_some_and(|c| c.is_alphanumeric() || c == '_')
    }
}

#[inline]
fn consume_ws(s: &str, mut pos: usize) -> Option<usize> {
    let start = pos;
    while pos < s.len() {
        let ch = s[pos..].chars().next()?;
        if ch.is_whitespace() {
            pos += ch.len_utf8();
        } else {
            break;
        }
    }
    (pos > start).then_some(pos)
}

#[inline]
fn match_lit(s: &str, pos: usize, lit: &str) -> Option<usize> {
    s.get(pos..)?.starts_with(lit).then_some(pos + lit.len())
}

#[inline]
fn match_any(s: &str, pos: usize, opts: &[&str]) -> Option<usize> {
    let rest = s.get(pos..)?;
    for &opt in opts {
        if rest.starts_with(opt) {
            return Some(pos + opt.len());
        }
    }
    None
}

#[inline]
fn match_opt_is_or_has_been(s: &str, pos: usize) -> usize {
    if let Some(p) = match_lit(s, pos, "is").and_then(|p| consume_ws(s, p)) {
        return p;
    }
    if let Some(p) = match_lit(s, pos, "has")
        .and_then(|p| consume_ws(s, p))
        .and_then(|p| match_lit(s, p, "been"))
        .and_then(|p| consume_ws(s, p))
    {
        return p;
    }
    pos
}

fn match_action_claim_at(lower: &str, start: usize) -> bool {
    const I_VERBS: &[&str] = &[
        "uninstalled",
        "downloaded",
        "scheduled",
        "organized",
        "completed",
        "installed",
        "restarted",
        "uploaded",
        "disabled",
        "archived",
        "emailed",
        "deleted",
        "removed",
        "trashed",
        "created",
        "updated",
        "written",
        "enabled",
        "unmuted",
        "opened",
        "closed",
        "launched",
        "copied",
        "marked",
        "booked",
        "locked",
        "muted",
        "saved",
        "wrote",
        "moved",
        "added",
        "sent",
        "set",
    ];
    const FILE_VERBS: &[&str] = &["deleted", "saved", "created", "moved", "copied"];
    const ITEM_NOUNS: &[&str] = &["event", "meeting", "reminder", "alarm", "timer", "task"];
    const ITEM_VERBS: &[&str] = &[
        "scheduled",
        "completed",
        "created",
        "deleted",
        "updated",
        "added",
        "set",
    ];
    const DONE_VERBS: &[&str] = &[
        "scheduled",
        "deleted",
        "created",
        "updated",
        "opened",
        "closed",
        "saved",
        "sent",
    ];
    const PANNITTEN_VERBS: &[&str] = &[
        "schedule",
        "delete",
        "create",
        "update",
        "remove",
        "close",
        "save",
        "open",
        "set",
    ];

    let check_end = |end: usize| !is_word_byte_or_char(lower, end, false);

    let rest = &lower[start..];
    let first = match rest.as_bytes().first().copied() {
        Some(b) => b,
        None => return false,
    };

    match first {
        b'i' => {
            let mut p = start + 1;
            if let Some(p2) = match_lit(lower, p, "'ve") {
                p = p2;
            } else if let Some(p2) = match_lit(lower, p, " have") {
                p = p2;
            }
            if let Some(p) = consume_ws(lower, p) {
                if let Some(p2) = match_lit(lower, p, "turned")
                    .and_then(|x| consume_ws(lower, x))
                    .and_then(|x| match_any(lower, x, &["on", "off"]))
                {
                    if check_end(p2) {
                        return true;
                    }
                }
                if let Some(p2) = match_any(lower, p, I_VERBS) {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
        }
        b'e' => {
            if let Some(p) = match_lit(lower, start, "email").and_then(|x| consume_ws(lower, x)) {
                let p = match_opt_is_or_has_been(lower, p);
                if let Some(p2) = match_lit(lower, p, "sent") {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
            if let Some(p) = match_lit(lower, start, "event").and_then(|x| consume_ws(lower, x)) {
                let p = match_opt_is_or_has_been(lower, p);
                if let Some(p2) = match_any(lower, p, ITEM_VERBS) {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
        }
        b'f' => {
            if let Some(p) = match_lit(lower, start, "file").and_then(|x| consume_ws(lower, x)) {
                let p = match_opt_is_or_has_been(lower, p);
                if let Some(p2) = match_any(lower, p, FILE_VERBS) {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
        }
        b'm' | b'r' | b'a' | b't' => {
            if let Some(p) = match_any(lower, start, &["anuppitten", "anupiten"]) {
                if check_end(p) {
                    return true;
                }
            }
            if let Some(p) = match_any(lower, start, ITEM_NOUNS).and_then(|x| consume_ws(lower, x))
            {
                let p = match_opt_is_or_has_been(lower, p);
                if let Some(p2) = match_any(lower, p, ITEM_VERBS) {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
            if let Some(p) = match_lit(lower, start, "remove")
                .and_then(|x| consume_ws(lower, x))
                .and_then(|x| match_lit(lower, x, "pannitten"))
            {
                if check_end(p) {
                    return true;
                }
            }
        }
        b'd' => {
            if let Some(mut p) = match_lit(lower, start, "done") {
                if matches!(lower.as_bytes().get(p), Some(b'!' | b'.' | b',')) {
                    p += 1;
                }
                if let Some(p2) = consume_ws(lower, p).and_then(|x| match_any(lower, x, DONE_VERBS))
                {
                    if check_end(p2) {
                        return true;
                    }
                }
            }
            if let Some(p) = match_lit(lower, start, "delete")
                .and_then(|x| consume_ws(lower, x))
                .and_then(|x| match_lit(lower, x, "pannitten"))
            {
                if check_end(p) {
                    return true;
                }
            }
        }
        b's' | b'o' | b'c' | b'u' => {
            if let Some(p) = match_any(lower, start, PANNITTEN_VERBS)
                .and_then(|x| consume_ws(lower, x))
                .and_then(|x| match_lit(lower, x, "pannitten"))
            {
                if check_end(p) {
                    return true;
                }
            }
        }
        _ => {}
    }

    false
}

fn match_failure_ack_at(lower: &str, start: usize) -> bool {
    const NOT_WORDS: &[&str] = &[
        "connected",
        "available",
        "approved",
        "verified",
        "executed",
        "deleted",
        "created",
        "saved",
        "found",
        "sent",
    ];
    const EXACT_WORDS: &[&str] = &[
        "unavailable",
        "mudiyadhu",
        "theriyadhu",
        "anuppala",
        "mudiyala",
        "skipped",
        "blocked",
        "pannala",
        "denied",
        "unable",
        "aagala",
        "didn't",
        "wasn't",
        "error",
        "couldn't",
        "could not",
        "cann't",
        "cannot",
        "failed",
        "failure",
        "fail",
    ];

    let check_end = |end: usize| !is_word_byte_or_char(lower, end, false);

    if let Some(p) = match_any(lower, start, EXACT_WORDS) {
        if check_end(p) {
            return true;
        }
    }
    if let Some(p) = match_lit(lower, start, "timed")
        .and_then(|x| consume_ws(lower, x))
        .and_then(|x| match_lit(lower, x, "out"))
    {
        if check_end(p) {
            return true;
        }
    }
    if let Some(p) = match_lit(lower, start, "not")
        .and_then(|x| consume_ws(lower, x))
        .and_then(|x| match_any(lower, x, NOT_WORDS))
    {
        if check_end(p) {
            return true;
        }
    }
    if let Some(p) = match_lit(lower, start, "did")
        .and_then(|x| consume_ws(lower, x))
        .and_then(|x| match_lit(lower, x, "not"))
    {
        if check_end(p) {
            return true;
        }
    }
    if let Some(p) = match_lit(lower, start, "was")
        .and_then(|x| consume_ws(lower, x))
        .and_then(|x| match_lit(lower, x, "not"))
    {
        if check_end(p) {
            return true;
        }
    }
    if let Some(p) = match_lit(lower, start, "no")
        .and_then(|x| consume_ws(lower, x))
        .and_then(|x| match_lit(lower, x, "permission"))
    {
        if check_end(p) {
            return true;
        }
    }
    false
}

fn has_action_claim_impl(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    let lower = text.to_lowercase();
    for (idx, ch) in lower.char_indices() {
        if (ch.is_alphanumeric() || ch == '_')
            && !is_word_byte_or_char(&lower, idx, true)
            && match_action_claim_at(&lower, idx)
        {
            return true;
        }
    }
    false
}

fn has_failure_ack_impl(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    let lower = text.to_lowercase();
    for (idx, ch) in lower.char_indices() {
        if (ch.is_alphanumeric() || ch == '_')
            && !is_word_byte_or_char(&lower, idx, true)
            && match_failure_ack_at(&lower, idx)
        {
            return true;
        }
    }
    false
}

fn chunk_text_impl(text: &str, max_chars: usize, overlap: usize) -> Vec<String> {
    if text.is_empty() {
        return Vec::new();
    }
    if max_chars == 0 {
        return vec![text.to_owned()];
    }

    // Build char-index -> byte-index map so slicing matches Python's str indexing exactly.
    let mut char_to_byte: Vec<usize> = text.char_indices().map(|(b, _)| b).collect();
    let total = char_to_byte.len();
    if total <= max_chars {
        return vec![text.to_owned()];
    }
    char_to_byte.push(text.len());

    let mut pieces = Vec::new();
    let mut start = 0usize;
    let step_floor = 80usize.max(max_chars.saturating_sub(overlap));

    while start < total {
        let mut end = total.min(start + max_chars);
        if end < total {
            let min_cut = start + ((max_chars as f64) * 0.55) as usize;
            let slice_start = char_to_byte[min_cut.min(end)];
            let slice_end = char_to_byte[end];
            let window = &text[slice_start..slice_end];
            let base_char = min_cut.min(end);

            let mut cut: isize = -1;
            for (sep, sep_chars) in [("\n\n", 2usize), ("\n", 1usize), (". ", 2usize), (" ", 1usize)]
            {
                if let Some(byte_rel) = window.rfind(sep) {
                    let pos_chars = (base_char + window[..byte_rel].chars().count()) as isize;
                    if pos_chars > cut {
                        cut = pos_chars + (sep_chars as isize);
                    }
                }
            }
            if cut > (start as isize) {
                end = (cut as usize).min(total);
            }
        }

        let chunk = text[char_to_byte[start]..char_to_byte[end]].trim();
        if !chunk.is_empty() {
            pieces.push(chunk.to_owned());
        }
        if end >= total {
            break;
        }
        let next_start = (start + step_floor).max(end.saturating_sub(overlap));
        start = total.min(next_start);
    }

    pieces
}

#[pyfunction]
#[pyo3(signature = (text))]
pub fn contains_tamil_fast(text: &str) -> bool {
    contains_tamil_impl(text)
}

#[pyfunction]
#[pyo3(signature = (text))]
pub fn tamil_to_tanglish_fast(text: &str) -> String {
    tamil_to_tanglish_impl(text)
}

#[pyfunction]
#[pyo3(signature = (text))]
pub fn has_action_claim_fast(text: &str) -> bool {
    has_action_claim_impl(text)
}

#[pyfunction]
#[pyo3(signature = (text))]
pub fn has_failure_ack_fast(text: &str) -> bool {
    has_failure_ack_impl(text)
}

#[pyfunction]
#[pyo3(signature = (text, max_chars, overlap))]
pub fn chunk_text_fast(
    py: Python<'_>,
    text: &str,
    max_chars: usize,
    overlap: usize,
) -> Vec<String> {
    if text.len() >= 16384 {
        py.detach(|| chunk_text_impl(text, max_chars, overlap))
    } else {
        chunk_text_impl(text, max_chars, overlap)
    }
}
