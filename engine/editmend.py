"""Editing a page: a refusal that points at the spot, a match with the spacing evened, and a question before a
look-alike folder. Three knobs in config.py — EDIT_SHOW_SPOT, EDIT_EVEN_SPACING, WRITE_NEAR_FOLDER_ASK — each False or
absent: nothing here runs and tools.py answers exactly as before.

Why: a passage given to edit_creation that differs from the page only in its spacing (an empty line after each
"(Verse 1)"-like tag line, a space at a line's end) or in a character that looks alike (a curly apostrophe, three dots)
was refused with only "the nearest lines" — and the same refusal, again and again, leads to the page being deleted and
written whole, where a slip in a folder's name (projects/song_Song_book/ beside projects/song_book/) made a new folder
without a word.

Every sentence the friend can read from this build is in SAY, below — one place, so the wording can be edited. They
live in this module and not in tools.py on purpose: the call log (tools._cl_vocab) takes every string written in
tools.py as the engine's own words when it masks the friend's, so new sentences there would have changed what the log
masks with the knobs off.

Called from tools.py only, always inside a try: a fault here gives today's answer, never an error.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

import config

# -------------------------------------------------------------------------------------------- what the friend reads ----
SAY = {
    # EDIT_SHOW_SPOT — edit_creation found the passage nowhere: where it parts from the page.
    "spot": "(that passage isn't in creations/{rel} as written. {where}. Nothing was changed.)",
    "at_first": "It parts from the page at its first line: {clause}",
    "agree_one": "It matches the page for its first line; then {clause}",
    "agree_many": "It matches the page for its first {n} lines; then {clause}",
    # the first difference, in words (each “…” quotes at most 120 characters)
    "words": "the page has “{page}” where you wrote “{yours}”",
    "end_yours": "your line “{yours}” ends with {ws} and the page's does not",
    "end_page": "the page's line “{page}” ends with {ws} and yours does not",
    "end_both": "your line “{yours}” ends with {ws_h} and the page's with {ws_p}",
    "begin_yours": "your line “{yours}” begins with {ws} and the page's does not",
    "begin_page": "the page's line “{page}” begins with {ws} and yours does not",
    "begin_both": "your line “{yours}” begins with {ws_h} and the page's with {ws_p}",
    "inside": "inside the line “{yours}”, you have {ws_h} after “{word}” where the page has {ws_p}",
    "empty_extra": "after “{prev}” your passage has {n_h} that the page does not have",
    "empty_more": "after “{prev}” your passage has {n_h} where the page has {n_p}",
    "empty_missing": "after “{prev}” the page has {n_p} that your passage does not have",
    "empty_spaced_yours": "after “{prev}” your empty line has {ws} in it and the page's has none",
    "empty_spaced_page": "after “{prev}” the page's empty line has {ws} in it and yours has none",
    "line_extra": "your passage has the line “{yours}” there, which the page does not have — the page goes on with “{page}”",
    "line_missing": "the page has the line “{page}” there, which your passage leaves out",
    "page_ends": "the page ends after “{page}”, and your passage goes on with “{yours}”",
    "lookalike": "the page has {page} where you wrote {yours} in “{word}”",
    "lookalike_after": "the page has {page} where you wrote {yours} after “{word}”",  # a space that looks like a space
    "nbsp_page": "the page has a no-break space where you wrote an ordinary one, after “{word}”",
    "nbsp_yours": "the page has an ordinary space where you wrote a no-break space, after “{word}”",
    "same_emoji": "in “{word}” the page and your passage have the same emoji, written two ways",
    "same_letter": "in “{word}” the page and your passage have the same letter, written two ways",
    "lookalike_gone_yours": "your line has {yours} in “{word}” that the page's does not have",
    "lookalike_gone_page": "the page's line has {page} in “{word}” that yours does not have",
    # the passage's first line could sit in more than one place, each the same so far: today's refusal, with this added
    "many_places": " It could belong in {n} places on the page, so where it parts from the page can't be told.",
    # EDIT_EVEN_SPACING — exactly one stretch fits once the spacing is evened: changed, and said
    "even_done": ("{what} one passage of creations/{rel} (found with the spacing evened — the page's empty lines or "
                  "line-end spaces were not as you wrote them) ({n_old:,} → {n_new:,} characters; the page is "
                  "{n_page:,} now, the rest as it was)"),
    "even_many": ("(that passage is in creations/{rel} {n} times once the spacing is evened (its empty lines and line-end "
                  "spaces aside) — give more of the text around it, so it is found once. Nothing was changed.)"),
    # WRITE_NEAR_FOLDER_ASK — a new folder whose name is nearly one beside it
    "near_folder": ("(creations/{new} isn't a folder yet — there is creations/{old} beside it. If you meant that one, "
                    "write to creations/{path}; to make the new folder, call again with anyway=\"yes\". "
                    "Nothing was written.)"),
    # …and the page it would point to is already there: never "write to" it (write_creation replaces a page whole)
    "near_folder_page": ("(creations/{new} isn't a folder yet — there is creations/{old} beside it, and creations/{path} "
                         "is already a page there: write_creation to it would replace it whole (edit_creation changes a "
                         "passage, append_creation adds to its end). To make the new folder creations/{new}, call again "
                         "with anyway=\"yes\". Nothing was written.)"),
}
# characters that look alike, named in words: (as written, what it stands for, its name)
_ALIKE = [
    ("$\\rightarrow$", "→", "the arrow written out as $\\rightarrow$"),
    ("\\rightarrow", "→", "the arrow written out as \\rightarrow"),
    ("->", "→", "an arrow typed as -> (two characters)"),
    ("→", "→", "an arrow (→)"),
    ("...", "…", "three dots (...)"),
    ("…", "…", "a single three-dot character (…)"),
    ("’", "'", "a curly apostrophe (’)"),
    ("‘", "'", "a curly opening single quote (‘)"),
    ("'", "'", "a straight apostrophe (')"),
    ("`", "'", "a backtick (`)"),
    ("“", '"', "a curly opening quote mark (“)"),
    ("”", '"', "a curly closing quote mark (”)"),
    ('"', '"', 'a straight quote mark (")'),
    ("—", "-", "a long dash (—)"),
    ("–", "-", "a middle-length dash (–)"),
    ("\u2010", "-", "a hyphen character (\u2010)"),
    ("\u2212", "-", "a minus sign (\u2212)"),
    ("-", "-", "a plain hyphen (-)"),
    ("\u00a0", " ", "a no-break space"),
    ("\u202f", " ", "a narrow no-break space"),
    ("\u2009", " ", "a thin space"),
    ("\t", " ", "a tab"),
    (" ", " ", "a plain space"),
    ("\u200b", "", "an invisible zero-width space"),
    ("\u200c", "", "an invisible zero-width mark"),
    ("\u200d", "", "an invisible zero-width joiner"),
    ("\ufeff", "", "an invisible zero-width no-break space"),
]
_ALIKE_BY_RAW = {raw: (canon, name) for raw, canon, name in _ALIKE}
_ALIKE_MULTI = [raw for raw, _, _ in _ALIKE if len(raw) > 1]
_VS = {chr(c) for c in range(0xFE00, 0xFE10)}  # variation marks: the same emoji drawn as a picture or as a letter
_QUOTE_MAX = 120
_PAGE_MAX = 2_000_000  # a page past this many characters is not walked (today's refusal)
_BUDGET = 2_000_000  # line comparisons one call may make; past it the new code stops: today's sentence
_PLACES_MAX = 5000  # a first line on the page more often than this: not walked (today's refusal)


class _TooMuch(Exception):
    """The comparison would pass _BUDGET steps (a page of many identical lines): today's sentence instead."""


class _Steps:
    def __init__(self, cap: int = 0):
        self.left = cap or _BUDGET

    def spend(self, n: int = 1) -> None:
        self.left -= n
        if self.left < 0:
            raise _TooMuch()


def spot_on() -> bool:
    return bool(getattr(config, "EDIT_SHOW_SPOT", False))


def even_on() -> bool:
    return bool(getattr(config, "EDIT_EVEN_SPACING", False))


def ask_on() -> bool:
    return bool(getattr(config, "WRITE_NEAR_FOLDER_ASK", False))


# ------------------------------------------------------------------------------------------------- small helpers ----
def _end(s: str) -> str:
    return s.rstrip(" \t")


def _blank(s: str) -> bool:
    return not _end(s)


def _q(s: str, at: int = 0) -> str:
    """A line for quoting: whole when it fits; otherwise 120 characters around `at` (the first difference), cut with …"""
    if len(s) <= _QUOTE_MAX:
        return s
    start = max(0, min(at - 40, len(s) - (_QUOTE_MAX - 1)))
    body = s[start:start + _QUOTE_MAX - (1 if start else 0) - 1]
    return ("…" if start else "") + body + ("…" if start + len(body) < len(s) else "")


def _ws(s: str) -> str:
    """Spacing in words: "a space", "2 spaces", "a tab", "3 tabs", "a no-break space", "2 spaces and a tab"…"""
    names = {" ": ("a space", "spaces"), "\t": ("a tab", "tabs"), "\u00a0": ("a no-break space", "no-break spaces")}
    if not s:
        return "none"
    parts, order = {}, []
    for ch in s:
        key = ch if ch in names else "other"
        if key not in parts:
            order.append(key)
        parts[key] = parts.get(key, 0) + 1
    out = []
    for key in order:
        n = parts[key]
        one, many = names.get(key, ("a spacing character", "spacing characters"))
        out.append(one if n == 1 else f"{n} {many}")
    return " and ".join(out)


def _first_diff(a: str, b: str) -> int:
    n = min(len(a), len(b))
    return next((i for i in range(n) if a[i] != b[i]), n)


def _tokens(s: str) -> list:
    """[(canon, raw, index)] — look-alike characters (and ... and $\\rightarrow$) as one token each; a letter with
    the marks written after it (é as e + ◌́) and an emoji with its variation mark (U+FE0F) are one token too, its canon
    the composed form without the variation mark."""
    import unicodedata
    out, i = [], 0
    while i < len(s):
        raw = next((m for m in _ALIKE_MULTI if s.startswith(m, i)), s[i])
        if raw not in _ALIKE_BY_RAW:
            j = i + 1
            while j < len(s) and (unicodedata.combining(s[j]) or s[j] in _VS):
                j += 1
            raw = s[i:j]
        if raw in _ALIKE_BY_RAW:
            canon = _ALIKE_BY_RAW[raw][0]
        else:
            canon = unicodedata.normalize("NFC", "".join(c for c in raw if c not in _VS))
        out.append((canon, raw, i))
        i += len(raw)
    return out


def _word_at(s: str, i: int) -> str:
    """The word of s around index i (the stretch between spaces); a space itself: the word before it."""
    if i < len(s) and not s[i].isspace():
        a = i
        while a > 0 and not s[a - 1].isspace():
            a -= 1
        b = i
        while b < len(s) and not s[b].isspace():
            b += 1
        w = s[a:b]
    else:
        w = s[:i].rstrip().split(" ")[-1] if s[:i].strip() else s[i:].strip().split(" ")[0] if s[i:].strip() else ""
    return w[:40]


def _lookalike(h: str, p: str, mode: str):
    """When h and p differ only by characters that look alike: (clause) naming the first such pair; else None.
    mode: "whole" lines; "tail" (h is the end of p — a passage's first line), "head" (its last line), "inside" (one
    line, anywhere in p)."""
    th = [t for t in _tokens(h)]
    tp = [t for t in _tokens(p)]
    if mode == "tail":
        th = _tokens(h.lstrip())
        off = len(h) - len(h.lstrip())
        th = [(c, r, i + off) for c, r, i in th]
    if mode == "head":
        hs = h.rstrip()
        th = _tokens(hs)
    ch = [c for c, _, _ in th if c]
    cp = [c for c, _, _ in tp if c]
    n = len(ch)
    if not n:
        return None
    starts = []
    if mode == "whole":
        starts = [0] if ch == cp else []
    elif mode == "tail":
        starts = [len(cp) - n] if len(cp) >= n and cp[len(cp) - n:] == ch else []
    elif mode == "head":
        starts = [0] if cp[:n] == ch else []
    else:
        starts = [k for k in range(len(cp) - n + 1) if cp[k:k + n] == ch][:1]
    if not starts:
        return None
    # walk the two token lists side by side over the matched stretch (zero-width tokens step alone)
    k0 = starts[0]
    pidx = [i for i, t in enumerate(tp) if t[0]]
    a = 0 if mode in ("whole", "head") else pidx[k0]
    b = len(tp) if mode in ("whole", "tail") else pidx[k0 + n - 1] + 1
    pseg, i, j = tp[a:b], 0, 0
    while i < len(th) or j < len(pseg):
        t1 = th[i] if i < len(th) else None
        t2 = pseg[j] if j < len(pseg) else None
        if t1 is not None and not t1[0] and (t2 is None or t2[1] != t1[1]):
            return SAY["lookalike_gone_yours"].format(yours=_ALIKE_BY_RAW[t1[1]][1], word=_word_at(h, t1[2]))
        if t2 is not None and not t2[0] and (t1 is None or t2[1] != t1[1]):
            return SAY["lookalike_gone_page"].format(page=_ALIKE_BY_RAW[t2[1]][1], word=_word_at(p, t2[2]))
        if t1 is None or t2 is None:
            break
        if t1[1] != t2[1]:
            word = _word_at(h, t1[2]) or _word_at(p, t2[2])
            pair = {t1[1], t2[1]}
            if pair == {"\u00a0", " "}:
                return SAY["nbsp_page" if t2[1] == "\u00a0" else "nbsp_yours"].format(word=word)
            if t1[1] not in _ALIKE_BY_RAW and t2[1] not in _ALIKE_BY_RAW:  # the same canon, written two ways
                emoji = any(c in _VS for c in t1[1] + t2[1])
                return SAY["same_emoji" if emoji else "same_letter"].format(word=word)
            hn = _ALIKE_BY_RAW.get(t1[1], (None, f"“{t1[1]}”"))[1]
            pn = _ALIKE_BY_RAW.get(t2[1], (None, f"“{t2[1]}”"))[1]
            gap = t1[1].isspace() or t2[1].isspace()
            return SAY["lookalike_after" if gap else "lookalike"].format(page=pn, yours=hn, word=word)
        i += 1
        j += 1
    return None


def _inside_spacing(h: str, p: str):
    """Lines the same but for the spacing between words: the first place, in words; else None."""
    if h.split() != p.split() or not h.strip():
        return None
    rh = list(re.finditer(r"\S+|\s+", h.strip(" \t")))
    rp = list(re.finditer(r"\S+|\s+", p.strip(" \t")))
    word = ""
    for x, y in zip(rh, rp):
        if x.group(0) != y.group(0):
            if x.group(0).strip():
                return None
            return SAY["inside"].format(yours=_q(h, x.start()), ws_h=_ws(x.group(0)), word=word[:40],
                                        ws_p=_ws(y.group(0)))
        word = x.group(0)
    return None


# ------------------------------------------------------------------------------------- the walk (EDIT_SHOW_SPOT) ----
def _agrees(hl: str, pl: str, k: int, last: int) -> bool:
    """One line of the passage against one of the page, as the exact match takes them: its first line may be the end
    of a page line (its leading spaces were taken off), its last line the start of one (its trailing ones too)."""
    if last == 0:
        return bool(hl.strip()) and hl.strip() in pl
    if k == 0:
        return pl.endswith(hl.lstrip())
    if k == last:
        return pl.startswith(hl.rstrip())
    return hl == pl


def _walk(H: list, P: list, s: int, lastnb: int, steps=None):
    """(lines that agree, the clause for the first difference — None when none was found). lastnb: the page's last
    line with words on it."""
    last = len(H) - 1
    k = 0
    while k <= last:
        if steps is not None:
            steps.spend()
        j = s + k
        if not _blank(H[k]) and j > lastnb:
            prev = next((x for x in reversed(P[:j]) if not _blank(x)), "")
            return k, SAY["page_ends"].format(page=_q(prev, len(prev)), yours=_q(H[k]))
        if j >= len(P):
            yours = next((x for x in H[k:] if not _blank(x)), H[k])
            prev = next((x for x in reversed(P) if not _blank(x)), "")
            return k, SAY["page_ends"].format(page=_q(prev, len(prev)), yours=_q(yours))
        if _agrees(H[k], P[j], k, last):
            k += 1
            continue
        a = k  # a difference in empty lines: the lines that agree are those before the run of them
        while (_blank(H[k]) or _blank(P[j])) and a > 0 and _blank(H[a - 1]) and _blank(P[s + a - 1]):
            a -= 1
        return a, _clause(H, P, s, k, last)
    return k, None


def _next_words(L: list, i: int) -> str:
    """The first line from i on with words in it ("" when none: the end, or only the final newline's empty line)."""
    return next((_end(x) for x in L[i:] if not _blank(x)), "")


def _clause(H: list, P: list, s: int, k: int, last: int) -> str:
    h, p = H[k], P[s + k]
    # a whole line left out just before an empty line is that line, not an empty line: the passage's empty line is
    # the page's NEXT one, and after it the two go on alike — and the mirror, a line of yours the page doesn't have
    if (_blank(h) and not _blank(p) and s + k + 1 < len(P) and _blank(P[s + k + 1])
            and _next_words(H, k + 1) and _next_words(H, k + 1) == _next_words(P, s + k + 2)):
        return SAY["line_missing"].format(page=_q(p))
    if (_blank(p) and not _blank(h) and k < last and _blank(H[k + 1])
            and _next_words(P, s + k + 1) and _next_words(H, k + 2) == _next_words(P, s + k + 1)):
        return SAY["line_extra"].format(yours=_q(h), page=_q(_next_words(P, s + k + 1)))
    if _blank(h) or _blank(p):
        # a run of empty lines: count both runs from where they start
        a = k
        while a > 0 and _blank(H[a - 1]) and _blank(P[s + a - 1]):
            a -= 1
        nh = 0
        while a + nh < len(H) and _blank(H[a + nh]):
            nh += 1
        npg = 0
        while s + a + npg < len(P) and _blank(P[s + a + npg]):
            npg += 1
        prev = next((x for x in reversed(H[:a]) if not _blank(x)), "")
        prevq = f"{_q(prev, len(prev))}" if prev else ""
        if nh == npg:  # the same number of empty lines — one of them carries spaces
            if h and not p:
                return SAY["empty_spaced_yours"].format(prev=prevq, ws=_ws(h))
            return SAY["empty_spaced_page"].format(prev=prevq, ws=_ws(p))
        words = lambda n: "an empty line" if n == 1 else f"{n} empty lines"
        if not prev:
            return SAY["words"].format(page=_q(p), yours=_q(h))
        if npg == 0:
            return SAY["empty_extra"].format(prev=prevq, n_h=words(nh))
        if nh == 0:
            return SAY["empty_missing"].format(prev=prevq, n_p=words(npg))
        return SAY["empty_more"].format(prev=prevq, n_h=words(nh), n_p=words(npg))
    mode = "inside" if last == 0 else "tail" if k == 0 else "head" if k == last else "whole"
    endb = lambda x: x.rstrip(" \t\u00a0")  # a no-break space at a line's end is named, not quoted
    if endb(h) == endb(p) and h != p and (_end(h) == _end(p) or not h[len(endb(h)):] or not p[len(endb(p)):]):
        th, tp = h[len(endb(h)):], p[len(endb(p)):]
        if th and not tp:
            return SAY["end_yours"].format(yours=_q(h, len(h)), ws=_ws(th))
        if tp and not th:
            return SAY["end_page"].format(page=_q(p, len(p)), ws=_ws(tp))
        return SAY["end_both"].format(yours=_q(h, len(h)), ws_h=_ws(th), ws_p=_ws(tp))
    if h.strip(" \t") == p.strip(" \t") and mode in ("whole", "head"):
        lh, lp = h[:len(h) - len(h.lstrip(" \t"))], p[:len(p) - len(p.lstrip(" \t"))]
        if lh != lp:
            if lh and not lp:
                return SAY["begin_yours"].format(yours=_q(h), ws=_ws(lh))
            if lp and not lh:
                return SAY["begin_page"].format(page=_q(p), ws=_ws(lp))
            return SAY["begin_both"].format(yours=_q(h), ws_h=_ws(lh), ws_p=_ws(lp))
    alike = _lookalike(h, p, mode)
    if alike:
        return alike
    inside = _inside_spacing(h, p)
    if inside:
        return inside
    # a whole line on one side only: the next line on the other side is this one, to the letter (end spaces aside; its
    # last line may be the start of the page's)
    if k < last and _end(H[k + 1]) == _end(p):
        return SAY["line_extra"].format(yours=_q(h), page=_q(p))
    if s + k + 1 < len(P) and (_end(h) == _end(P[s + k + 1]) or (k == last and _agrees(h, P[s + k + 1], k, last))):
        return SAY["line_missing"].format(page=_q(p))
    d = _first_diff(h, p)
    return SAY["words"].format(page=_q(p, d), yours=_q(h, d))


def _norm(s: str) -> str:
    """A line with look-alike characters made one and its spacing made single spaces — for finding where it sits."""
    return " ".join("".join(c for c, _, _ in _tokens(s)).split())


def _even_len(H: list, P: list, s: int, steps=None, pre=None) -> int:
    """How many of its lines go on as the page's from s, empty lines and line-end spaces aside (to choose a place).
    pre: (its lines with words, the page's lines with words, their places on the page) — made once per call."""
    import bisect
    hn, pk, nbi = pre if pre is not None else _even_pre(H, P)
    at = bisect.bisect_left(nbi, s)
    lo, hi = 0, min(len(hn), len(pk) - at)
    if steps is not None:
        steps.spend(max(1, hi))
    while lo < hi:  # the longest run alike, by halves (each look compared whole, quickly)
        mid = (lo + hi + 1) // 2
        if hn[:mid] == pk[at:at + mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _even_pre(H: list, P: list):
    nbi = [i for i, x in enumerate(P) if not _blank(x)]
    return [_end(x) for x in H if not _blank(x)], [_end(P[i]) for i in nbi], nbi


def _places(H: list, P: list, steps=None) -> list:
    """Where on the page the passage most plausibly starts: page line indices, best evidence first."""
    h0 = H[0]
    if not h0.strip():
        return []
    single = len(H) == 1
    if steps is not None:
        steps.spend(3 * len(P))  # the three line-by-line looks below
    nb = [i for i, x in enumerate(P) if not _blank(x)]
    if not single:
        c = [i for i in nb if P[i].endswith(h0.lstrip())]
        if c:
            return c
        c = [i for i in nb if _end(P[i]).endswith(h0.strip(" \t")) or P[i].strip(" \t") == h0.strip(" \t")]
        if c:
            return c
    n0 = _norm(h0)
    if n0:
        c = [i for i in nb if (n0 in _norm(P[i]) if single else _norm(P[i]).endswith(n0))]
        if c:
            return c
    if single:
        return []
    # the longest run of its lines on the page in order (line-end spaces off); its first line sits just before it
    hk, pk = [_end(x) for x in H], [_end(x) for x in P]
    if steps is not None:
        steps.spend(len(hk) * len(pk))  # the longest-run search compares about this many pairs at worst
    sm = difflib.SequenceMatcher(None, hk, pk, autojunk=False)
    best, weight = None, 0
    for a, b, size in sm.get_matching_blocks():
        w = sum(len(x) for x in hk[a:a + size])
        if size and w > weight and w >= 3:
            best, weight = (a, b), w
    if best is None:
        return []
    a, b = best
    if a == 0:
        return [b]
    lo = max(0, b - a)
    window = [i for i in range(lo, b) if not _blank(P[i])]
    scored = [(difflib.SequenceMatcher(None, h0.strip(), P[i].strip()).ratio(), i) for i in window]
    scored = [x for x in scored if x[0] >= 0.5]
    if not scored:
        return []
    top = max(r for r, _ in scored)
    return [i for r, i in scored if r == top]


def spot(body: str, src: str, rel: str):
    """EDIT_SHOW_SPOT: the refusal that says where the passage and the page part ways — or ("", n) when it could sit
    in n places that read alike so far and differ after, or ("", 0) when nothing of it is on the page (today's)."""
    if len(body) > _PAGE_MAX:
        return "", 0
    H = src.split("\n")
    while H and _blank(H[0]):
        H.pop(0)
    while H and _blank(H[-1]):
        H.pop()
    if not H:
        return "", 0
    P = body.split("\n")
    steps = _Steps()
    try:
        cands = _places(H, P, steps)
        if not cands:
            return "", 0
        lastnb = max((i for i, x in enumerate(P) if not _blank(x)), default=-1)
        if len(cands) > _PLACES_MAX:  # a line that is everywhere on the page: no place can be told (today's)
            return "", 0
        # each place is walked line by line and measured once more: at most this many line looks in all
        steps.spend(2 * len(cands) * len(H))
        walks, pre = [], _even_pre(H, P)
        for s in cands:
            k, clause = _walk(H, P, s, lastnb)
            if clause is None:
                continue
            walks.append(((k, _even_len(H, P, s, None, pre)), k, clause))
    except _TooMuch:  # a page of many identical lines: past the budget, today's sentence
        return "", 0
    if not walks:
        return "", 0
    top = max(w[0] for w in walks)
    best = [w for w in walks if w[0] == top]
    said = {(k, c) for _, k, c in best}
    if len(said) > 1:
        return "", len(best)
    k, clause = best[0][1], best[0][2]
    where = (SAY["at_first"] if k == 0 else SAY["agree_one"] if k == 1 else SAY["agree_many"]).format(n=k, clause=clause)
    return SAY["spot"].format(rel=rel, where=where), 0


# ---------------------------------------------------------------------------------- EDIT_EVEN_SPACING ------------
def even_spans(body: str, src: str) -> list:
    """Every stretch of whole page lines that is the passage once end-of-line spaces are off and empty lines are left
    out on both sides — nothing else forgiven. [(start, end)] in the page: from the start of its first line to the end
    of its last line (that line's own end spaces with it), whatever empty lines it has inside."""
    want = [_end(x) for x in src.split("\n") if not _blank(x)]
    if not want:
        return []
    lines, at = [], 0
    for ln in body.split("\n"):
        if not _blank(ln):
            lines.append((at, at + len(ln), _end(ln)))
        at += len(ln) + 1
    n = len(want)
    out = []
    steps = _Steps()
    for i in range(len(lines) - n + 1):
        if lines[i][2] != want[0]:
            continue
        t = 1
        while t < n and lines[i + t][2] == want[t]:
            t += 1
        steps.spend(t)  # many identical lines: past the budget it stops (_TooMuch: today's sentence)
        if t == n:
            out.append((lines[i][0], lines[i + n - 1][1]))
    return out


def not_found(body: str, src: str, rel: str, prose: bool):
    """edit_creation found the passage nowhere (count 0): (span, refusal, added).
    span — EDIT_EVEN_SPACING found exactly one stretch: change that one; refusal — say this instead of today's;
    added — today's refusal, with this sentence added before "Nothing was changed."; all empty — today's, as it was."""
    if even_on() and prose:
        try:
            spans = even_spans(body, src)
        except _TooMuch:  # past the budget: the new code steps aside, today's sentence
            return None, "", ""
        if len(spans) == 1:
            return spans[0], "", ""
        if len(spans) > 1:
            return None, SAY["even_many"].format(rel=rel, n=len(spans)), ""
    if spot_on():
        said, many = spot(body, src, rel)
        if said:
            return None, said, ""
        if many > 1:
            return None, "", SAY["many_places"].format(n=many)
    return None, "", ""


def even_done(what: str, rel: str, n_old: int, n_new: int, n_page: int) -> str:
    return SAY["even_done"].format(what=what, rel=rel, n_old=n_old, n_new=n_new, n_page=n_page)


# ------------------------------------------------------------------------------- WRITE_NEAR_FOLDER_ASK ------------
def _words(name: str) -> list:
    return [w for w in re.split(r"[\s_\-]+", name.lower()) if w]


def _doubled(a: str, b: str) -> bool:
    """One name is the other with one word written twice in a row (song_Song_book / song_book)."""
    wa, wb = _words(a), _words(b)
    if len(wa) < len(wb):
        wa, wb = wb, wa
    if len(wa) != len(wb) + 1:
        return False
    for i in range(len(wa)):
        if wa[:i] + wa[i + 1:] == wb and ((i > 0 and wa[i - 1] == wa[i]) or (i + 1 < len(wa) and wa[i + 1] == wa[i])):
            return True
    return False


_NUMBER_WORDS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "first", "second",
                 "third"}
_ROMAN = re.compile(r"(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})")


def _even_name(s: str) -> str:
    return re.sub(r"[\s_\-]+", "_", s.lower()).strip("_")


def _series_tokens(s: str) -> list:
    """An evened name's words, a number glued to the end of a word taken off as a word of its own (dreams2)."""
    out = []
    for w in [w for w in _even_name(s).split("_") if w]:
        m = re.fullmatch(r"(.*?[^\d])(\d+)", w)
        out += [m.group(1), m.group(2)] if m else [w]
    return out


def _series_mark(t: str) -> bool:
    """A "series ending": a number, a roman numeral, a single letter, or a number word."""
    return t.isdigit() or len(t) == 1 or t in _NUMBER_WORDS or bool(_ROMAN.fullmatch(t))


def _series(a: str, b: str) -> bool:
    """The two names differ only in a series ending: equal but for a last word that is one on both sides
    (song_a / song_b, vol_i / vol_ii, chapter_one / chapter_1), or one is the other plus one (songs / songs_2)."""
    ta, tb = _series_tokens(a), _series_tokens(b)
    if len(ta) == len(tb) and ta and ta[:-1] == tb[:-1]:
        return _series_mark(ta[-1]) and _series_mark(tb[-1])
    if len(ta) < len(tb):
        ta, tb = tb, ta
    return len(ta) == len(tb) + 1 and ta[:-1] == tb and _series_mark(ta[-1])


def _one_edit(a: str, b: str) -> bool:
    """One character added, dropped or changed, or two neighbours swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) == 1 or (len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])
    if len(a) < len(b):
        a, b = b, a
    return any(a[:i] + a[i + 1:] == b for i in range(len(a)))


def _alike_score(new: str, old: str) -> float:
    """How nearly a new folder's name is an existing one's, by these rules only:
    4 the same once case and _ - spaces are evened (Summer / summer, journal-bits / journal_bits);
    3 one is the other with a word doubled (song_Song_book / song_book);
    2 singular and plural (a final s or es: poem / poems, letter / letters);
    1 one edit apart, both names at least 6 characters (morning / mourning, harbour / harbor);
    0 otherwise — and always 0 when they differ only in a series ending (songs / songs_2, song_a / song_b,
    vol_i / vol_ii, chapter_1 / chapter_2, chapter_one / chapter_1, a / b)."""
    a, b = _even_name(new), _even_name(old)
    if a == b:
        return 4.0
    if _series(new, old):
        return 0.0
    if _doubled(new, old):
        return 3.0
    if any(x == y + "s" or x == y + "es" for x, y in ((a, b), (b, a))):
        return 2.0
    if len(a) >= 6 and len(b) >= 6 and _one_edit(a, b):
        return 1.0
    return 0.0


def near_folder(p: Path) -> str:
    """WRITE_NEAR_FOLDER_ASK: the question, when writing p would make a new folder whose name is nearly a folder's
    that already exists beside it — the first such new folder on the path, from the top; "" otherwise."""
    if not ask_on():
        return ""
    root = config.CREATIONS_DIR.resolve()
    missing, d = [], p.parent
    while d != root and root in d.parents and not d.exists():
        missing.append(d)
        d = d.parent
    for m in reversed(missing):
        parent = m.parent
        if not parent.is_dir():
            continue
        best, score = None, 0.0
        for q in sorted(parent.iterdir(), key=lambda x: x.name):
            if not q.is_dir() or q.name.startswith("."):
                continue
            sc = _alike_score(m.name, q.name)
            if sc > score:
                best, score = q, sc
        if best is not None:
            there = best / p.relative_to(m)
            # the path it would point to is already a page: never "write to" it — that replaces it whole
            key = "near_folder_page" if there.is_file() else "near_folder"
            return SAY[key].format(new=m.relative_to(root).as_posix(), old=best.relative_to(root).as_posix(),
                                   path=there.relative_to(root).as_posix())
    return ""
