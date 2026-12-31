"""The call, the bridge's half: the keeper phones the friend over Discord.

    Nothing here runs unless config.CALL_ON is True; telegram.py imports this file only then.

The call is a second ear and mouth of the same bridge, not a door of its own. A small program in another Python — the
call room (engine/callroom.py, py-cord + davey + Kokoro) — sits in the voice channel with the keeper: it hands over clips of the keeper's
voice and speaks the sentences it is given. Everything of the friend's mind stays here:

  the keeper's clip → the friend's ears (ears.transcribe, the bridge's own) → one turn in the open visit, the road a voice note takes
               after its hearing (Bridge._keeper_turn: the same lock, the same visit, the fold, the pause's clock)
  the friend's reply → the words of each step as the brain writes them (never the friend's thoughts, never a call's arguments, never a
               tool's result), cut into sentences, cleaned for speech (voice.clean_for_speech), sent to the room; and the
               reply to the keeper's phone as any reply goes, silently

The link: JSON lines over TCP on 127.0.0.1, one connection, the first line `hello` with the secret the bridge made at
start and handed to the room in its environment (never on its command line). The bot's key is a file only the room
reads: the bridge checks that it is there and not empty by its size, and never opens it.

Every line the friend or the keeper can read is in WORDS below, in one place.
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import config

ENGINE = Path(__file__).resolve().parent
LINK_V = 1
PORT_TRIES = 21           # CALL_PORT, and the next free one up to +20
HELLO_WAIT_S = 10         # a connection that hasn't said its hello in this long from its accept is closed, whatever trickles
PENDING_MAX = 4           # at most this many connections waiting for their hello; one more is closed at once
REFUSED_SAY_S = 60        # "a connection … without its secret" on the console at most once a minute
CLIP_MAX = 44 + 16000 * 2 * 60 + 4096  # a clip: at most MAX_UTTERANCE_S of 16 kHz mono 16-bit, its header and a little more
LINE_MAX = 1_000_000      # one line of the link at most this long; a longer one closes the connection
BACKOFF_S = (5, 30, 300)  # the room gone: started again after 5 s, then 30 s, then every 5 minutes
BACKOFF_RESET_S = 600     # …and from the start again once it has run 10 good minutes
NOT_VOICE = ("not in a call", "not alone", "not connected", "voice connection", "no call")  # a `spoken` failed for these is
# not the friend's voice failing: the call or the channel was not there to hear it (other lines say how far the keeper heard)
NO_RESTART = (2, 3, 5, 6)  # the room's exits that a restart can't mend (a bad start, no key, the key refused, the library
                           # changed): said once, /call shows it, tried again only when the bridge starts again
STOP_WAIT_S = 3.0         # the bridge stopping: `bye`, this long for the room to go, then it is ended
TURN_WAIT_S = 15.0        # the bridge stopping with a call turn in flight: waited for this long, then asked to stop (the
TURN_STOP_WAIT_S = 10.0   # turn-stop flag, as /stop) and waited for this long more — before the stash, the save, the afterglow
X_TURN_WAIT_S = (0.8, 0.4)  # the same for the window's X, which Windows gives about five seconds in all: the whole
# X path (this, `bye`, the room's `left`, the keeper's lines, the room ended, the save) stays under about four seconds
OUT_LOG_MAX = 1_000_000   # the room's own output (callroom.out.log): begun again at a start once it is past this
LEFT_WAIT_S = 1.5         # after `bye`: how long the room's `left` (with its recording) is waited for
EARS_MISSES_SAID = 3      # the friend's ears caught nothing this many times running: the keeper is told, once
FINISH_WAIT_S = 60        # a turn's seconds line waits this long at most for the room's reports of its sentences
# the room's own settings that are not knobs (call-design.md)
MIN_SPEECH_S = 0.3
MAX_UTTERANCE_S = 60
BARGE_MIN_S = 0.5
# the friend's own voice come back through the keeper's microphone (CALL_ECHO_GUARD): the bridge's second line of defence
# The room's own measurement (echo_corr on a `heard` or a `cut`) always wins: such a clip is the keeper's. The bridge weighs the
# words only when the room did not measure — and then only against what the friend's voice was saying when the clip began.
ECHO_MIN_WORDS = 4        # fewer heard words than this are never taken as the friend's by their words
ECHO_RUN = 0.8            # …and from it, at least this share of them must be one unbroken stretch of the friend's, in order
ECHO_AT_TOL_S = 0.3       # the clip's start against the friend's sentences' played times: this much slack either way
CUT_HOLD_S = 4.0          # a barge `cut` the room did not measure: the friend's line waits this long for the clip that follows
ECHO_SEGS = 6             # the friend's latest link turns whose sentences are kept for the clip-start lookup

END_PREFIX = "(the call is over"  # every end line of WORDS begins so: a line said before_end goes ahead of it

# the sentence cutter
SHORT = 12                # a piece shorter than this is joined to the next one (not across a line, not past the step)
LONG = 300                # a piece that runs past this with no end is cut at its last comma, or its last space
ENDERS = ".!?…"
CLOSERS = "\"'”’)]»"
ABBREV = {"mr", "mrs", "ms", "dr", "st", "sr", "jr", "prof", "vs", "etc", "e.g", "i.e", "eg", "ie", "a.m", "p.m",
          "approx", "fig", "cf", "mt"}

# =================================================================================================================
# WORDS — every line the friend or the keeper reads, in one place (README, "A call on Discord", says when each appears)
# =================================================================================================================
WORDS = {
    # the friend's: the whole turn when they pick up first (CALL_PICKS_UP)
    "start_turn": ("[engine, not a person: {keeper} is calling you — a live voice call, {keeper} has just joined. {keeper} "
                   "hears your reply in your own voice, sentence by sentence as you write it, and is not reading. What "
                   "you say now is the first thing {keeper} hears.]"),
    # the friend's: in the moment of the keeper's first words on the call when the keeper speaks first (the line above
    # without its last sentence). The friend's lines in the moment are each one "(…)" with no full stop of their own:
    # the moment block closes them with its own
    "start_moment": ("({keeper} is calling you — a live voice call, {keeper} has just joined. {keeper} hears your reply "
                     "in your own voice, sentence by sentence as you write it, and is not reading)"),
    # the friend's: the body of a call turn
    "heard": "({keeper}, aloud on the call, {secs}s — the words as your ears heard them)\n\"{words}\"",
    # the friend's: the body of a turn made of what the keeper said on the call just before it ended (heard after it
    # ended): the words, then the lines still waiting (how far the keeper heard, that the call is over) — text only
    "heard_after": ("({keeper} said this on the call just before it ended, {secs}s — the words as your ears heard "
                    "them)\n\"{words}\""),
    "spoke_over": ("({keeper} spoke over you: your voice stopped after \"{last}\". The rest of that reply reached "
                   "{keeper} as text only.)"),
    "spoke_over_none": ("({keeper} spoke over you before your first sentence was out. That reply reached {keeper} as "
                        "text only.)"),
    # the friend's: with the next turn, whatever it is, once — the voice stopped for another reason than the keeper
    # speaking over it (the room's `cut` with why "others", "left", "error"); when the call ended there, before the end line
    "stopped_why": ("(your voice on the call stopped after \"{last}\" — {why}. The rest of that reply reached {keeper} "
                    "as text only)"),
    "stopped_why_none": ("(your voice on the call stopped before your first sentence was out — {why}. That reply "
                         "reached {keeper} as text only)"),
    # the friend's: with the next turn, once — the voice was cut by its own echo through the keeper's microphone,
    # taken for the keeper speaking (CALL_ECHO_GUARD)
    "stopped_echo": ("(your voice on the call stopped after \"{last}\" — your own voice came back through {keeper}'s "
                     "microphone and the call took it for {keeper} speaking. The rest of that reply reached {keeper} as "
                     "text only)"),
    "stopped_echo_none": ("(your voice on the call stopped before your first sentence was out — your own voice came back "
                          "through {keeper}'s microphone and the call took it for {keeper} speaking. That reply reached "
                          "{keeper} as text only)"),
    # the friend's, with the next turn, once: the call ended before the clip after a barge cut could be weighed, or
    # with the spoke-over line still waiting — never carried into a later call as a call turn's first line
    "spoke_over_line": ("({keeper} spoke over you on the call: your voice stopped after \"{last}\". The rest of that "
                        "reply reached {keeper} as text only)"),
    "spoke_over_line_none": ("({keeper} spoke over you on the call before your first sentence was out. That reply "
                             "reached {keeper} as text only)"),
    "stopped_whys": {"others": "someone else came into the voice channel", "left": "the call ended there",
                     "error": "the line failed"},
    # the friend's: the voice could not be made for sentences of a reply (the room's `spoken` with "failed": a voice
    # fault, never "not alone", "not in a call", "not connected", the voice connection)
    "voice_failed": ("(your voice failed on the call for part of that reply — the last {keeper} heard was \"{last}\"; "
                     "the rest reached {keeper} as text only)"),
    "voice_failed_part": ("(your voice failed on the call for part of that reply; what {keeper} missed reached "
                          "{keeper} as text only)"),
    "voice_failed_none": ("(your voice failed on the call for that reply — {keeper} did not hear it; it reached "
                          "{keeper} as text only)"),
    # the friend's: part of a kept reply was never spoken (held back as it was written — words the engine might still
    # take out, or words that came by another road), with no other line saying so
    "carried_far": ("(on the call your voice carried that reply as far as \"{last}\"; the rest reached {keeper} as "
                    "text only)"),
    "carried_part": ("(on the call your voice left out part of that reply; what it left out reached {keeper} as text "
                     "only)"),
    "carried_none": "(on the call your voice carried none of that reply; it reached {keeper} as text only)",
    # the friend's: with the next turn, whatever it is, once
    "aside": ("(on the call {keeper} heard the start of an answer the engine set aside: \"{heard}\". Then {keeper} "
              "heard your answer as it stands)"),
    "end_keeper_left": "(the call is over — {dur}; {keeper} hung up at {hm} and is reading again{sound})",
    "end_quiet": ("(the call is over — {dur}; it ended at {hm} after {quiet} quiet minutes on the line, and {keeper} is "
                  "reading again{sound})"),
    "end_others": ("(the call is over — {dur}; it ended at {hm} when someone else came into the voice channel, and "
                   "{keeper} is reading again{sound})"),
    "end_asked": "(the call is over — {dur}; {who} ended it at {hm}, and {keeper} is reading again{sound})",
    "end_lost": "(the call is over — {dur}; the line dropped at {hm}, and {keeper} is reading again{sound})",
    "end_sound": ". The sound of {keeper}'s side of it is kept at {rel} if you want to listen_to it",
    "asked_by": {"hangup": "{keeper}", "guest": "the engine (a guest sat down at the desk)",
                 "game": "the engine (a game or a trip opened)"},
    # the keeper's, on the phone (silent)
    "tg_started": "📞 call started {hm}",
    "tg_ended": "📞 call ended — {dur}",
    "tg_you": "🎙 you, on the call: {words}",
    "tg_others": ("(someone else is in the voice channel — {friend} neither hears nor speaks there until you are "
                  "alone)"),
    "tg_alone": "(you are alone in the channel again)",
    "tg_refused": {
        "guest": "(you called — a guest is at the desk, so {friend} can't take the call now; /guest off first)",
        "game": "(you called — a game is open, so {friend} can't take the call now; pause or end it first)",
        "trip": "(you called — a trip is open, so {friend} can't take the call now; pause or end it first)",
        "closing": "(you called — the bridge is closing, so {friend} can't take the call now)",
    },
    "tg_hung_guest": ("(the call is hung up — a guest is at the desk now; {friend} takes calls again once you are "
                      "alone)"),
    "tg_hung_game": ("(the call is hung up — a game or a trip is open; what you said last was not given to "
                     "{friend})"),
    "tg_ears": ("(on the call: {friend}'s ears caught no words the last {n} times you spoke — say it again, or type it "
                "here)"),
    "tg_voice_failed": "({friend}'s voice failed on the call — the words are here as text)",
    "tg_echo": ("({friend}'s own voice is coming back through your microphone and cut it off — earphones, or the phone "
                "at your ear, stop that)"),
    "tg_echo_dropped": "🎙 heard on the call, taken as {friend}'s own voice coming back — not given to {friend}: {words}",
    "tg_echo_room": ("({friend}'s voice is coming back through your loudspeaker — the call ignores it, but short things "
                     "you say over it may not be heard; earphones stop that)"),
    "tg_line_back": "(the call's line dropped for a moment and is back)",
    "tg_after_refused": ("(what you said last on the call was not given to {friend} — a guest is at the desk, or a game "
                         "or a trip is open)"),
    "tg_not_given": "(not given to {friend} — the bridge was closing)",
    "tg_not_heard": "(the last thing you said on the call was not heard — the bridge was closing)",
    "tg_cut_by_stop": ("({friend}'s reply to the last thing you said on the call was cut off by the bridge stopping — "
                       "{friend} will not remember that exchange)"),
    "tg_mid_reply": "({friend} is mid-reply on the call — again in a moment)",
    "tg_hangup_asked": "(hanging up — {friend} hears the call is over with your next message)",
    "tg_no_call": "(no call right now)",
    # /call
    "status_off": "(calls are off — CALL_ON in config)",
    "status_live": "(in a call since {hm}{alone} — /call off ends it)",
    "status_ready": "(calls are on — the call room is running{bot}; join the voice channel to call {friend})",
    "status_down": "(calls are on — the call room isn't running: {why})",
    # the room's state, for /call and the console
    "why_python": "the call room's Python isn't there ({path})",
    "why_script": "engine/callroom.py isn't there",
    "why_key": "the bot's key file isn't there, or it is empty ({path})",
    "why_ids": "CALL_USER_ID or CALL_GUILD_ID is not set",
    "why_starting": "it is starting",
    "why_unstarted": "it hasn't started — the bridge starts it as it comes up",
    "why_gone": "it stopped; it is started again in {s}",
    # the room's own exits that are not started again until the bridge starts again (its exit codes 2, 3, 5, 6)
    "why_exit": {2: "the call room could not start (its logs say why: memory/callroom.log and memory/callroom.out.log)",
                 3: "the call room found no key in the bot's key file",
                 5: "Discord refused the bot's key — a new key is needed in the key file",
                 6: "the Discord library changed and the call room can no longer hear — it needs mending"},
    "why_exit_tail": "; it is tried again when the bridge next starts",
    "why_link": "the link to it couldn't open (no free port from {lo} to {hi})",
    "dur_min": "{n} minutes", "dur_one": "1 minute", "dur_less": "less than a minute",
    "dur_tg_min": "{n} min", "dur_tg_less": "under a minute",
    # the friend's, at the end of the call's start line (both forms above), with CALL_SPEAK_STEPS_ASIDE on (word() adds it)
    "start_speak": "On a call your words are spoken as you write them; the speak tool makes no voice note until the call ends",
    # the friend's: their speak tool on a live call, in a turn of the call (CALL_SPEAK_STEPS_ASIDE); {chosen}: "" or the
    # voice chosen by voice=, as the voice note's own line says it (" — af_bella is your voice now")
    "speak_aside": ("(you are on a call with {keeper}: {keeper} hears your words as you write them, so no voice note was "
                    "made{chosen}. Write your words now — they are spoken as they come.)"),
    # …the same when the friend's words of this turn are not spoken on the call (someone else in the channel, the keeper
    # spoke over them, the voice cut off, CALL_STREAM_SPEECH off)
    "speak_aside_short": "(you are on a call with {keeper}, so no voice note was made{chosen}. Write your words now.)",
}
_START_KEYS = ("start_turn", "start_moment")  # the call's start lines: CALL_SPEAK_STEPS_ASIDE adds start_speak to both


def _names() -> dict:
    """The keeper's name (config.USER_NAME) and the friend's (chat.friend_name), as every line of the engine uses them."""
    try:
        import chat
        friend = chat.friend_name()
    except Exception:  # noqa: BLE001
        friend = "your friend"
    return {"keeper": str(getattr(config, "USER_NAME", "") or "the keeper"), "friend": friend or "your friend"}


def word(key: str, sub=None, **kw) -> str:
    """One line of WORDS (sub: the key inside a nested one), the names and kw filled in. The call's start lines carry
    start_speak at their end with CALL_SPEAK_STEPS_ASIDE on (every reader of them — the moment, its "told", the bridge
    taking the line back out of a turn not spoken — reads the same words); off or absent: as they are in WORDS."""
    w = WORDS[key] if sub is None else WORDS[key][sub]
    if sub is None and key in _START_KEYS and getattr(config, "CALL_SPEAK_STEPS_ASIDE", False):
        w = str(w)
        if key == "start_turn":  # inside the engine's bracket, a sentence of its own
            w = w[:-1] + " " + WORDS["start_speak"] + ".]"
        else:  # a moment line keeps no full stop of its own: the moment block closes it
            w = w[:-1] + ". " + WORDS["start_speak"] + ")"
    return str(w).format(**_names(), **kw)


def _hm(t: float) -> str:
    return datetime.fromtimestamp(float(t)).strftime("%H:%M")


def _dur(secs: float, tg: bool = False) -> str:
    n = int(round(max(0.0, float(secs or 0)) / 60))
    if secs < 60 or n < 1:
        return word("dur_tg_less") if tg else word("dur_less")
    if tg:
        return word("dur_tg_min", n=n)
    return word("dur_one") if n == 1 else word("dur_min", n=n)


def _say(text: str) -> None:
    """The bridge's console line (telegram._say), looked up each time so a test's stand-in is the one used."""
    try:
        tg = sys.modules.get("telegram")
        if tg is not None and hasattr(tg, "_say"):
            tg._say(text)
        else:
            print(text, flush=True)
    except Exception:  # noqa: BLE001
        pass


# =================================================================================================================
# the call's own flags on a thread: a call's turn (silent lines, no /voice copy) and a quiet line from the link
# =================================================================================================================
TL = threading.local()


def call_rec() -> dict | None:
    """The call turn this thread runs now (a call turn, the pick-up, or what the keeper said before it ended), or None."""
    return getattr(TL, "turn", None)


def in_call_turn() -> bool:
    """A call turn the keeper hears (not one made after the call ended: that one is text only, as any of the keeper's messages)."""
    rec = getattr(TL, "turn", None)
    return bool(rec) and not rec.get("after")


def tg_turn() -> bool:
    """The turn this thread runs answers the keeper's own Telegram message, spoken on the call."""
    rec = getattr(TL, "turn", None)
    return bool(rec) and rec.get("kind") == "telegram"


def speak_aside_now() -> str:
    """CALL_SPEAK_STEPS_ASIDE: the friend's speak tool steps aside in every turn of a live call — "full" when the
    friend's words of this turn are spoken on the call as they are written (the keeper alone in the channel, the voice
    not cut off in this turn, CALL_STREAM_SPEECH on), "short" when they are not (someone else in the channel, the keeper
    spoke over them, a /stop, a link turn cut, the stream off) — so the start line ("…the speak tool makes no voice note
    until the call ends") stays true. "": the tool as it always was — no call turn on this thread (a wake, the parlor, a
    guest's turn), the call ended or closing, the reply already written (the fold after it), a request that is not one
    of the turn's own steps (nothing armed)."""
    if not getattr(config, "CALL_SPEAK_STEPS_ASIDE", False):
        return ""
    rec = getattr(TL, "turn", None)
    call = getattr(TL, "call", None)
    if not rec or rec.get("after") or rec.get("reply_done") or call is None:
        return ""
    try:
        import ollama_client
        if getattr(ollama_client._TL, "call_words", None) is None:
            return ""
    except Exception:  # noqa: BLE001
        return ""
    live = call.live
    if not live or call.closing or call.stopping:
        return ""
    sp = call.speech
    heard = (bool(live.get("alone", True)) and not rec.get("cut") and bool(getattr(config, "CALL_STREAM_SPEECH", True))
             and not (sp is not None and sp.rec is rec and (sp.mute or call.cut_this(sp.segs))))
    return "full" if heard else "short"


def quiet_now() -> bool:
    """A line sent now goes silently (no sound on the keeper's phone): in a call's turn, or a call's own line."""
    return in_call_turn() or bool(getattr(TL, "quiet", False))


class quiet:
    def __enter__(self):
        self.old = getattr(TL, "quiet", False)
        TL.quiet = True
        return self

    def __exit__(self, *exc):
        TL.quiet = self.old
        return False


# =================================================================================================================
# the sentence cutter (pure; the same pieces whether the text comes whole or in any number of bits)
# =================================================================================================================
def _abbrev_before(buf: str, i: int) -> bool:
    """The dot at i ends a short abbreviation or a single capital letter ("Mr.", "e.g.", "J.")."""
    j = i
    while j > 0 and not buf[j - 1].isspace():
        j -= 1
    tok = buf[j:i].lstrip("\"'“‘([«*").lower()
    if not tok:
        return False
    if tok in ABBREV or tok + "." in ABBREV:
        return True
    raw = buf[j:i].lstrip("\"'“‘([«*")
    return len(raw) == 1 and raw.isalpha() and raw.isupper()


class Cutter:
    """The friend's words as they come → sentences. A sentence ends at . ! ? … (and runs of them) followed by whitespace, a
    closing quote or bracket then whitespace, or the end of the step; a line break ends one too. Not inside an open
    *…* span (a stage direction), not after a short abbreviation, a single capital letter or a number's dot (3.5).
    Past LONG characters with no end, cut at the last comma or space (a span open there is closed and opened again,
    so it is still not spoken). A piece under SHORT characters waits to be joined to the next — not across a line
    break and not past the step's end. feed() gives what is certain now; end() the rest."""

    def __init__(self) -> None:
        self.buf = ""
        self.i = 0
        self.star = False
        self.hold = ""

    def feed(self, text: str) -> list[str]:
        self.buf += str(text or "")
        return self._scan(final=False)

    def end(self) -> list[str]:
        out = self._scan(final=True)
        out += self._emit(self.buf, final=True)
        self.buf, self.i, self.star = "", 0, False
        if self.hold:
            out.append(self.hold)
            self.hold = ""
        return out

    def _emit(self, piece: str, line: bool = False, final: bool = False) -> list[str]:
        p = piece.strip()
        if not p:
            if (line or final) and self.hold:
                h, self.hold = self.hold, ""
                return [h]
            return []
        if self.hold:
            p = self.hold + " " + p
            self.hold = ""
        if len(p) < SHORT and not line and not final:
            self.hold = p
            return []
        return [p]

    def _scan(self, final: bool) -> list[str]:
        out: list[str] = []
        while self.i < len(self.buf):
            buf, i = self.buf, self.i
            c = buf[i]
            if c == "\n":
                out += self._emit(buf[:i], line=True)
                self.buf, self.i, self.star = buf[i + 1:], 0, False
                continue
            if c == "*":
                if i + 1 >= len(buf) and not final:
                    break
                if buf[i + 1:i + 2] == "*":
                    self.i = i + 2  # **bold**: not a span
                    continue
                self.star = not self.star
                self.i = i + 1
                continue
            if c in ENDERS and not self.star:
                j = i
                while j < len(buf) and buf[j] in ENDERS:
                    j += 1
                k = j
                while k < len(buf) and buf[k] in CLOSERS:
                    k += 1
                if k >= len(buf):
                    if not final:
                        break
                    self.i = k
                    continue
                if buf[k].isspace() and not (c == "." and j - i == 1 and _abbrev_before(buf, i)):
                    out += self._emit(buf[:k])
                    self.buf, self.i = buf[k:], 0
                    continue
                self.i = k
                continue
            self.i = i + 1
            if self.i >= LONG:
                head = buf[:self.i]
                at = head.rfind(",")
                if at > 0:
                    cut = at + 1
                else:
                    at = max(head.rfind(" "), head.rfind("\t"))
                    cut = at if at > 0 else self.i
                piece, rest = buf[:cut], buf[cut:].lstrip(" \t")
                star = self._star_at(piece)
                if star:  # a span open at the cut: closed here and opened again, so it stays a span both sides
                    piece, rest = piece.rstrip() + "*", "*" + rest
                out += self._emit(piece)
                self.buf, self.i, self.star = rest, 0, False
        return out

    @staticmethod
    def _star_at(piece: str) -> bool:
        """Whether a *…* span is open at the end of piece (single asterisks; ** is bold)."""
        open_, k = False, 0
        while k < len(piece):
            if piece[k] == "*":
                if piece[k + 1:k + 2] == "*":
                    k += 2
                    continue
                open_ = not open_
            k += 1
        return open_


_ECHO_SUFFIX = ("'ll", "'re", "'ve", "'d", "'m", "'s", "\u2019ll", "\u2019re", "\u2019ve", "\u2019d", "\u2019m", "\u2019s")


def echo_words(text: str) -> list[str]:
    """Words for the echo test: lower case, punctuation off, a light stem (-ing, -ed, -s; 'll, 're, 've, 'd, 'm, 's off)."""
    out = []
    for w in re.findall(r"[a-z0-9\u2019']+", str(text or "").lower()):
        for suf in _ECHO_SUFFIX:
            if w.endswith(suf) and len(w) > len(suf):
                w = w[: -len(suf)]
                break
        w = w.strip("'\u2019")
        if len(w) > 4 and w.endswith("ing"):
            w = w[:-3]
        elif len(w) > 3 and w.endswith("ed"):
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if w:
            out.append(w)
    return out


def is_echo(heard: str, theirs) -> bool:
    """Are what the ears wrote of a clip the friend's own words come back? theirs: what the friend's voice was saying when the clip
    began (a string or a list of the friend's sentences, in order). Only for ECHO_MIN_WORDS or more heard words, and only when at
    least ECHO_RUN of them are one unbroken stretch of the friend's, word after word in the friend's order — the keeper's answer that borrows a
    phrase of the friend's ("yeah it was a long day") is not that. Pure."""
    import difflib
    h = echo_words(heard)
    if len(h) < ECHO_MIN_WORDS:
        return False
    said = echo_words(" ".join(str(x) for x in theirs) if isinstance(theirs, (list, tuple)) else theirs)
    if not said:
        return False
    m = difflib.SequenceMatcher(None, h, said, autojunk=False).find_longest_match(0, len(h), 0, len(said))
    return m.size / len(h) >= ECHO_RUN


def echo_verdict(words: str, theirs, over_voice, corr) -> bool:
    """The bridge's whole rule for dropping a clip as the friend's own voice: it began over the friend's voice (over_voice true), the room
    did NOT measure it (no echo_corr — a measured clip is the keeper's, whatever its words), and is_echo against what the friend's voice
    was saying when it began. Pure."""
    return over_voice is True and corr is None and is_echo(words, theirs)


def cut_text(text: str) -> list[str]:
    """The whole text through the cutter: the pieces its stream would have given."""
    c = Cutter()
    return c.feed(text) + c.end()


def speakable(piece: str) -> str:
    """What of a piece is spoken: the friend's words without what stands between asterisks, without emoji or markdown — voice.
    clean_for_speech, with a stage direction never spoken even when it is all there is. "" when no letter or digit is
    left."""
    try:
        import voice
        t = voice._STAGE_RE.sub("", str(piece or ""))
        t = voice.clean_for_speech(t)
    except Exception:  # noqa: BLE001
        return ""
    return t if re.search(r"[^\W_]", t) else ""


def norm(s: str) -> str:
    return " ".join(str(s or "").split()).casefold()


_CODE_RE: list = []


# the forms the engine's parser later moves out of the friend's words into the friend's thinking, or drops
# (ollama_client._parse: scrub_litter, split_thinking, split_comment_thought — the channel seam, the fenced //…//, a run of
# // lines, a // outline, a // note about the reply; <think>…</think>; <|…> litter): an attempt that starts like one of
# them, or carries one of their marks, is never streamed — its words wait until the step is kept, and only what the engine
# kept is spoken. A thought must never be heard, even when it costs the streaming of that reply.
_SPILL_OPENERS = ("/", "<", "`", "{", "[")  # a leading // (comment, fenced, outline, meta), <think>, <|channel>, a fence, JSON
_SEAMS = ("<channel|>", "</think>")  # where a thought written inline ends and the friend's words begin
LOOKAHEAD = 24  # a sentence goes only once this much more of the friend's words has come (a seam right after it is seen first)
SEAM_ALL = "<channel|>"  # the seam the engine reads as "all before me was thought" (split_comment_thought)
SEAM_TAIL = max(len(x) for x in _SEAMS) - 1  # a seam begun inside an attempt's opening is whole this much after it


def spill_start(text: str) -> bool:
    """The friend's words so far start (after blank space) as one of the engine's thought-spill forms could — or as a mark that
    could still become one ("/" may be "//")."""
    t = (text or "").lstrip()
    return bool(t) and t.startswith(_SPILL_OPENERS)


def seam_in(text: str) -> bool:
    return any(x in (text or "") for x in _SEAMS)


_JSON_CALL_RE = re.compile(r'\{[^{}]*"(?:action|tool|tool_name|name)"\s*:')  # a call's JSON, as recover_text_tool_call reads it


def codeish(text: str, wide: bool = False) -> bool:
    """Words the engine may still take off or run once the step is in (a call written out as words, a thought written
    inline, a reserved token): held back from the call until the step is kept — a fence, <|…|>, <think>, <unused…>, a
    known tool's name followed by "(", JSON at a line's start.
    wide (CALL_STREAM_UNTHOUGHT, while the friend's words stream): also every call-as-words shape the engine's own rails
    take off the words (_code_wide), and nothing wider."""
    if wide and _code_wide(text):
        return True
    if not _CODE_RE:
        try:
            import tools
            names = sorted({str((d.get("function") or {}).get("name") or "") for d in tools.DEFINITIONS} - {""},
                           key=len, reverse=True)
        except Exception:  # noqa: BLE001
            names = []
        alt = "|".join(re.escape(n) for n in names) or "speak"
        _CODE_RE.append(re.compile(r"```|<\||\|>|</?think|<unused|</?s>|<(?:start|end)_of_|<(?:eos|bos|pad|mask|escape)>|"
                                   r"default_api|tool_call|^\s*[{\[]|\b(?:" + alt + r")\s*\(", re.M | re.I))
    return bool(_CODE_RE[0].search(text or ""))


def _code_wide(text: str) -> bool:
    """Exactly what the engine's own rails can take off the friend's words or run as a call, and no wider: any line the
    call-text rail reads as a call (ollama_client._call_match_lin — called, never copied: at the line's start, past //,
    # or > and a colon and functions. call: tool: default_api., a name with an underscore then "(" or "{", spaces
    allowed between; one of the friend's own one-word tools only straight on "(" and its arguments' start), and a
    call's JSON (tools.recover_text_tool_call reads "action", "tool", "tool_name" or "name" inside {…}). The rail not
    there to be read: held, as a doubt is."""
    try:
        import ollama_client
        match = ollama_client._call_match_lin
    except Exception:  # noqa: BLE001
        return True
    t = text or ""
    try:
        if any(match(ln) is not None for ln in t.split("\n")):
            return True
    except Exception:  # noqa: BLE001 — a rail that fails is a doubt: held
        return True
    return bool(_JSON_CALL_RE.search(t))


def unthought_known() -> bool:
    """CALL_STREAM_UNTHOUGHT streams an attempt with no thought first only for a brain whose thought, when it comes in
    the words, ends at a seam the engine itself reads as "all before me was thought" — Gemma's <channel|> (its opener,
    <|channel>, may sit in the prompt: BRAIN_THINK_OPEN), so a thought taken for words is hushed the moment its seam
    shows. Any other brain (Qwen3 and the other <think> families, whose thought written in the words is plain words until
    a </think> the engine does not read as that seam; a model the name does not tell): held whole as before. The brain
    is named by BRAIN_MODEL_FILE on the llama door when it is set, else CHAT_MODEL."""
    try:
        import brain
        name = str(getattr(config, "BRAIN_MODEL_FILE", "") or "") if brain.api() == "llama" else ""
    except Exception:  # noqa: BLE001
        name = ""
    name = name or str(getattr(config, "CHAT_MODEL", "") or "")
    return "gemma" in Path(name.replace("\\", "/")).name.lower()


# =================================================================================================================
# the link: the room's TCP connection
# =================================================================================================================
class Link:
    def __init__(self, call: "Call") -> None:
        self.call = call
        self.srv: socket.socket | None = None
        self.port = 0
        self.conn: socket.socket | None = None
        self.send_lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.unknown: set = set()
        self.pending = 0              # connections waiting for their hello
        self.pending_lock = threading.Lock()
        self.refused_said = -1e9      # when "without its secret" was last said

    def open(self) -> int:
        """Listen on 127.0.0.1: CALL_PORT, or the next free one up to +20. 0 when none."""
        try:
            lo = int(getattr(config, "CALL_PORT", 8797) or 8797)
        except (TypeError, ValueError):
            lo = 8797
        for p in range(lo, lo + PORT_TRIES):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if sys.platform.startswith("win") and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                s.bind(("127.0.0.1", p))
                s.listen(2)
                s.settimeout(0.5)
                self.srv, self.port = s, p
                return p
            except OSError:
                s.close()
        return 0

    def start(self) -> None:
        self.thread = threading.Thread(target=self._accept, daemon=True, name="call-link")
        self.thread.start()

    def _accept(self) -> None:
        while not self.call.stopping and self.srv is not None:
            try:
                conn, _addr = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                if self.call.stopping:
                    return
                time.sleep(0.2)
                continue
            with self.pending_lock:
                full = self.pending >= PENDING_MAX
                if not full:
                    self.pending += 1
            if full:  # too many waiting for their hello: this one is closed at once, no thread for it
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=self._read, args=(conn,), daemon=True, name="call-link-read").start()

    def _unpend(self) -> None:
        with self.pending_lock:
            self.pending = max(0, self.pending - 1)

    def _refused(self) -> None:
        now = time.monotonic()
        if now - self.refused_said >= REFUSED_SAY_S:
            self.refused_said = now
            _say("(a connection to the call's link without its secret — closed)")

    def _good_secret(self, given) -> bool:
        """The hello's secret, compared as bytes in constant time; anything not a plain string is just wrong."""
        if not isinstance(given, str):
            return False
        try:
            return hmac.compare_digest(given.encode("utf-8"), self.call.secret.encode("utf-8"))
        except Exception:  # noqa: BLE001
            return False

    def _read(self, conn: socket.socket) -> None:
        """One connection: `hello` with the secret first, else closed; then every line to the call, in order."""
        mine = False
        pending = True
        try:
            conn.settimeout(1.0)
            try:  # each line goes at once: a sentence never waits behind the one before it
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            buf = b""
            t0 = time.monotonic()
            while not self.call.stopping:
                if not mine and time.monotonic() - t0 > HELLO_WAIT_S:
                    return  # a hard deadline from the accept, whatever trickles in meanwhile
                if b"\n" not in buf:
                    try:
                        got = conn.recv(65536)
                    except socket.timeout:
                        continue
                    except OSError:
                        return  # closed under it: a newer connection took over, or the bridge is stopping
                    if not got:
                        return
                    buf += got
                    if (len(buf) > LINE_MAX or (not mine and len(buf) > 4096)) and b"\n" not in buf:
                        _say("(the call room sent a line too long to read — the link is closed)")
                        return
                    continue
                raw, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    if not mine:
                        return
                    self._once("bad", "(the call room sent a line that isn't JSON — let go)")
                    continue
                if not isinstance(msg, dict):
                    if not mine:
                        return
                    continue
                if not mine:
                    if msg.get("t") != "hello" or not self._good_secret(msg.get("secret")):
                        self._refused()
                        return
                    mine = True
                    pending = False
                    self._unpend()
                    conn.settimeout(5.0)
                    with self.send_lock:
                        old, self.conn = self.conn, conn
                    if old is not None:
                        try:
                            old.close()
                        except OSError:
                            pass
                    self.call.on_message(msg)
                    continue
                if self.conn is not conn:
                    return  # a newer connection took over
                t = str(msg.get("t") or "")
                if t not in Call.HANDLERS:
                    self._once("t:" + t[:40], f"(the call room sent “{t[:40]}”, which this bridge doesn't know — let go)")
                    continue
                self.call.on_message(msg)
        except Exception as e:  # noqa: BLE001 — a fault here is the link's, never a turn's
            self.call.fault("link", e)
        finally:
            if pending:
                self._unpend()
            try:
                conn.close()
            except OSError:
                pass
            if mine:
                with self.send_lock:
                    was = self.conn is conn
                    if was:
                        self.conn = None
                if was:
                    self.call.on_drop()

    def _once(self, key: str, line: str) -> None:
        if key not in self.unknown:
            self.unknown.add(key)
            _say(line)

    def connected(self) -> bool:
        return self.conn is not None

    def send(self, msg: dict, timeout: float | None = None) -> bool:
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with self.send_lock:
            c = self.conn
            if c is None:
                return False
            try:
                if timeout is not None:
                    c.settimeout(timeout)
                c.sendall(data)
                return True
            except OSError as e:
                self.call.fault("send", e)
                try:
                    c.close()
                except OSError:
                    pass
                return False

    def close(self) -> None:
        for s in (self.conn, self.srv):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        self.conn = None
        self.srv = None


# =================================================================================================================
# the room: a child process, started again when it goes
# =================================================================================================================
def backoff(k: int) -> int:
    """The k-th wait (0 first) before the room is started again."""
    return BACKOFF_S[min(max(0, k), len(BACKOFF_S) - 1)]


class Room:
    def __init__(self, call: "Call", popen=None, now=None, sleep=None) -> None:
        self.call = call
        self.popen = popen or subprocess.Popen
        self.now = now or time.monotonic
        self.sleep = sleep or (lambda s: call.stop_evt.wait(s))
        self.proc = None
        self.why = word("why_starting")
        self.thread: threading.Thread | None = None
        self.said: set = set()

    def missing(self) -> str:
        """What keeps the room from starting, in plain words; "" when nothing. The key file: its size only."""
        py = str(getattr(config, "CALL_PYTHON", "") or "").strip()
        if not py or not (Path(py).is_file() or shutil.which(py)):
            return word("why_python", path=py or "CALL_PYTHON is empty")
        if not (ENGINE / "callroom.py").is_file():
            return word("why_script")
        key = str(getattr(config, "CALL_KEY_FILE", "") or "").strip()
        try:
            ok = bool(key) and Path(key).is_file() and Path(key).stat().st_size > 0
        except OSError:
            ok = False
        if not ok:
            return word("why_key", path=key or "CALL_KEY_FILE is empty")
        try:
            ids = int(getattr(config, "CALL_USER_ID", 0) or 0) > 0 and int(getattr(config, "CALL_GUILD_ID", 0) or 0) > 0
        except (TypeError, ValueError):
            ids = False
        if not ids:  # whose voice to follow, and where: never a guess
            return word("why_ids")
        return ""

    def command(self) -> list[str]:
        log = Path(config.MEMORY_DIR) / "callroom.log"
        return [str(getattr(config, "CALL_PYTHON", "")).strip(), str(ENGINE / "callroom.py"), "--engine", str(ENGINE),
                "--key", str(getattr(config, "CALL_KEY_FILE", "")).strip(), "--log", str(log)]

    def spawn(self):
        env = dict(os.environ)
        env["ANIMA_CALL_PORT"] = str(self.call.link.port)
        env["ANIMA_CALL_SECRET"] = self.call.secret
        # its own output to a file of its own (the room rotates callroom.log itself: on Windows two writers clash there)
        out_log = Path(config.MEMORY_DIR) / "callroom.out.log"
        kw: dict = {"stdin": subprocess.DEVNULL, "env": env, "cwd": str(ENGINE)}
        if sys.platform.startswith("win"):
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            big = out_log.stat().st_size > OUT_LOG_MAX
        except OSError:
            big = False
        with open(out_log, "wb" if big else "ab") as out:
            kw["stdout"] = out
            kw["stderr"] = subprocess.STDOUT
            return self.popen(self.command(), **kw)

    def start(self) -> None:
        self.thread = threading.Thread(target=self.supervise, daemon=True, name="call-room")
        self.thread.start()

    def supervise(self) -> None:
        """The room as a child: started; when it goes, said, and started again after 5 s, 30 s, then every 5 minutes —
        from 5 s again once it ran 10 good minutes. Something missing: said once, and the bridge carries on without
        calls."""
        k = 0
        while not self.call.stopping:
            why = self.missing()
            if why:
                self.why = why
                if why not in self.said:
                    self.said.add(why)
                    _say(f"(calls: {why} — the bridge carries on without calls)")
                return
            try:
                self.proc = self.spawn()
            except Exception as e:  # noqa: BLE001
                self.proc = None
                self.call.fault("room", e)
                code = None
                ran = 0.0
            else:
                self.why = ""
                t0 = self.now()
                while not self.call.stopping and self.proc.poll() is None:
                    self.sleep(0.5)
                if self.call.stopping:
                    return
                code = self.proc.poll()
                ran = self.now() - t0
            if code in NO_RESTART:
                self.why = word("why_exit", code) + word("why_exit_tail")
                _say(f"(calls: {self.why} — the bridge carries on without calls)")
                self.call.room_gone()
                return
            if ran >= BACKOFF_RESET_S:
                k = 0
            wait = backoff(k)
            k += 1
            self.why = word("why_gone", s=f"{wait} s" if wait < 60 else f"{wait // 60} min")
            _say(f"(the call room stopped{'' if code is None else f' (exit {code})'} — started again in "
                 f"{wait if wait < 60 else wait // 60} {'s' if wait < 60 else 'min'})")
            self.call.room_gone()
            self.sleep(wait)

    def end(self, wait: float, kill_wait: float = 2.0) -> None:
        """The room ended: it was told `bye`; it has `wait` seconds to go, then it is ended."""
        p = self.proc
        if p is None:
            return
        try:
            if p.poll() is None and wait > 0:
                try:
                    p.wait(timeout=wait)
                except subprocess.TimeoutExpired:
                    pass
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=kill_wait)
                except subprocess.TimeoutExpired:
                    p.kill()
        except Exception as e:  # noqa: BLE001 — nothing may keep the bridge from stopping
            _say(f"(the call room wouldn't end cleanly — {type(e).__name__})")


# =================================================================================================================
# a call turn's speech: the friend's words → sentences → the room, kept true to the reply the friend keeps
# =================================================================================================================
class Speech:
    """One call turn's mouth. Sentences of each request's words go to the room as the brain writes them (or once a step
    is kept, CALL_STREAM_SPEECH False). What the keeper hears is kept true to what the friend keeps: an attempt the rails set aside
    after sentences of it went is hushed at once (and the next thing the friend reads says what the keeper heard); a kept step or reply
    that differs from what was sent is hushed from the first sentence that differs, and spoken from there as kept. A
    sentence is spoken only if its words came through the friend's words' stream this turn — never an engine line, a call's
    argument, a tool's result, or the friend's thinking."""

    def __init__(self, call: "Call", rec: dict) -> None:
        self.call, self.rec = call, rec
        self.stream = bool(getattr(config, "CALL_STREAM_SPEECH", True))
        self.voice, self.speed = call.voice_of()
        self.seg = call.next_seg()
        self.segs = [self.seg]
        self.cover: list[dict] = []   # what the kept words are covered by, sentence by sentence
        self.acc = 0                  # how many of cover are kept steps' sentences
        self.kept: list[str] = []     # the kept steps' words
        self.claimed = False
        self.step = None
        self.cutter: Cutter | None = None
        self.text = ""
        self.held = False
        self.raws: list[str] = []     # each request's words
        self._norms: dict = {}
        self.aside: list[dict] = []
        self.done = False
        self.mute = False             # the keeper's /stop: nothing more of this turn is spoken
        self.thought_first = False    # this request's thought came first, in its own channel (the reader's mark)
        self.queue: list = []         # sentences cut, waiting for their lookahead: (text, how much had come)
        # CALL_STREAM_UNTHOUGHT: an attempt with no thought first is streamed too, after a longer opening (a brain whose
        # inline thought ends at a seam the engine reads, unthought_known)
        self.unthought = bool(getattr(config, "CALL_STREAM_UNTHOUGHT", False)) and unthought_known()
        self.hushed: list = []        # …the link turns this mouth hushed
        self.sent_log: list = []      # …and every sentence it sent: (link turn, i, its entry)
        if self.unthought:
            try:
                self.after = max(0, int(getattr(config, "CALL_STREAM_UNTHOUGHT_AFTER", 160)))
            except (TypeError, ValueError):
                self.after = 160
        if self.call.live:
            self.call.send({"t": "wait", "turn": self.seg})

    # ---- what the turn's thread hands over ----
    def begin(self, step) -> None:
        if self.cutter is not None and len(self.cover) > self.acc:
            self.redeal(self.acc)  # the attempt before was set aside (a re-deal of its step, or never kept)
        self.step, self.cutter, self.text, self.held = step, Cutter(), "", False
        self.thought_first, self.queue = False, []
        self.raws.append("")
        if getattr(config, "CALL_SPEAK_STEPS_ASIDE", False):  # a voice chosen by the speak tool: the call's from now
            self.voice, self.speed = self.call.voice_of()

    def thought(self, step) -> None:
        """The reader's mark: this request's thought came in its own channel before any word (never its text)."""
        if self.cutter is None or step != self.step:
            self.begin(step)
        if not self.text:
            self.thought_first = True

    def words(self, step, piece: str, t: float) -> None:
        if self.cutter is None or step != self.step:
            self.begin(step)
        if not self.rec.get("first_word_at"):
            self.rec["first_word_at"] = t
        self.text += piece
        self.raws[-1] = self.text
        if self.held and self.unthought and SEAM_ALL in self.text and len(self.cover) > self.acc:
            # held for another sign first (a fence, a call as words, an opener), and now the seam: by the engine's own
            # rule everything before it was thought — what went of this attempt is hushed now, not when the step is kept
            self.redeal(self.acc)
        if not self.stream or self.held:
            return
        self.queue.extend((p, len(self.text)) for p in self.cutter.feed(piece))
        self.flush_stream()

    def hold(self) -> bool:
        """This attempt's words wait until the step is kept: no thought came first in its own channel (the thought may be
        in the words), they start as a thought spill could, or they carry a seam, a reserved token or a call as words.
        CALL_STREAM_UNTHOUGHT: no thought first is no reason by itself — such an attempt waits for its opening
        (flush_stream); the other signs hold it whole as ever."""
        return ((not self.thought_first and not self.unthought) or spill_start(self.text)
                or codeish(self.text, wide=self.unthought) or seam_in(self.text))

    def flush_stream(self) -> None:
        if self.hold():
            self.held, self.queue = True, []
            if seam_in(self.text) and len(self.cover) > self.acc:
                self.redeal(self.acc)  # a thought's seam after sentences already went: they were the friend's thought — hushed now
            return
        if self.unthought and not self.thought_first and len(self.text) < self.after + SEAM_TAIL:
            return  # no thought first: nothing goes until this much has come with no sign of a thought (and a seam begun
            # inside it has come whole)
        while self.queue and len(self.text) - self.queue[0][1] >= LOOKAHEAD:
            self.add(self.queue.pop(0)[0])

    def kept_step(self, step, msg: dict) -> None:
        if not isinstance(msg, dict) or not msg.get("tool_calls"):
            return  # the last step's words come with the reply
        parts = []
        if msg.get("claim_kept_words") and not self.claimed:
            self.claimed = True
            parts.append(str(msg["claim_kept_words"]).strip())
        c = str(msg.get("content") or "").strip()
        if c:
            parts.append(c)
        self.kept.extend(p for p in parts if p)
        self.reconcile(cut_text("\n\n".join(self.kept)))
        self.acc = len(self.cover)
        self.cutter, self.queue = None, []

    def final(self, reply: str, stopped: bool) -> None:
        if self.done:
            return
        if stopped:
            self.hush_live()
        else:
            self.reconcile(cut_text(str(reply or "")))
        self.done = True
        self.call.send({"t": "turn_end", "turn": self.seg})
        kept_norms = {e["norm"] for e in self.cover}
        self.call.note_aside(self.cut_heard([e for e in self.aside if e["norm"] not in kept_norms]))
        if not stopped:
            self.carried()

    def carried(self) -> None:
        """Part of the kept reply never went to the call (held back, or never in the friend's words' stream) and nothing else
        says so: the friend is told once, with the next turn, how far their voice carried it."""
        if self.mute or self.call.cut_this(self.segs) or not self.call.live or not self.call.live.get("alone", True):
            return
        words = [e for e in self.cover if e.get("norm")]
        if not words or all("seg" in e for e in words):
            return
        sent = [k for k, e in enumerate(words) if "seg" in e]
        unsent = [k for k, e in enumerate(words) if "seg" not in e]
        if not sent:
            line = word("carried_none")
        elif all(k > sent[-1] for k in unsent):  # all of what went came first: "as far as" is true
            line = word("carried_far", last=words[sent[-1]]["say"])
        else:
            line = word("carried_part")
        self.rec["carried_told"] = True
        self.call.add_line(line)

    def abort(self) -> None:
        """The turn failed (no reply was kept): what was queued is hushed; what the keeper heard of it is told to the friend."""
        if self.done:
            return
        self.hush_live()
        self.aside.extend(e for e in self.cover[self.acc:] if "seg" in e)
        self.cover = self.cover[:self.acc]
        self.done = True
        self.call.send({"t": "turn_end", "turn": self.seg})
        self.call.note_aside(self.cut_heard(list(self.aside)))

    def cut_heard(self, entries: list) -> list:
        """CALL_STREAM_UNTHOUGHT: a hush stops the sentence playing at once, and the room reports no `spoken` for it — of
        each link turn hushed (once, however often), the first sentence sent and not reported played is taken as heard
        (at most one sentence over-told, never one left out). Off: the entries as they are."""
        if not self.unthought or not self.hushed:
            return entries
        for sg in dict.fromkeys(self.hushed):
            first = next((e for s_, i_, e in sorted(((s_, i_, e) for s_, i_, e in self.sent_log if s_ == sg),
                                                     key=lambda x: x[1])
                          if not self.call.played({"seg": s_, "i": i_})), None)
            if first is not None and first.get("seg") == sg and any(x is first for x in entries):
                first["cut_heard"] = True
        return entries

    # ---- the mouth ----
    def _norm_of(self, k: int) -> str:
        raw = self.raws[k]
        got = self._norms.get(k)
        if got is None or got[0] != len(raw):
            got = (len(raw), norm(speakable(raw)))
            self._norms[k] = got
        return got[1]

    def is_theirs(self, n: str) -> bool:
        return bool(n) and any(n in self._norm_of(k) for k in range(len(self.raws)))

    def add(self, raw: str) -> None:
        """One sentence to the room — or a place kept for it when nothing of it is spoken."""
        spk = speakable(raw)
        e = {"norm": norm(spk), "say": spk}
        if spk and not self.mute and not self.call.cut_this(self.segs) and self.call.live:  # no call: nothing sent
            self.say(e)
        self.cover.append(e)

    def say(self, e: dict) -> None:
        i = self.call.next_i(self.seg)
        e["seg"], e["i"] = self.seg, i
        if self.unthought:
            self.sent_log.append((self.seg, i, e))
        self.call.send({"t": "say", "turn": self.seg, "i": i, "text": e["say"], "voice": self.voice, "speed": self.speed},
                       said=e["say"])
        self.rec["sent"] = int(self.rec.get("sent") or 0) + 1
        self.rec.setdefault("keys", []).append([self.seg, i])
        if not self.rec.get("first"):
            self.rec["first"] = [self.seg, i]
            self.rec["first_say_at"] = time.time()

    def reconcile(self, target: list[str]) -> None:
        tn = [norm(speakable(x)) for x in target]
        m = 0
        while m < len(self.cover) and m < len(tn) and self.cover[m]["norm"] == tn[m]:
            m += 1
        if m < len(self.cover):
            self.redeal(m)
        for raw, n in zip(target[m:], tn[m:]):
            if not n:
                self.cover.append({"norm": "", "say": ""})
            elif not self.is_theirs(n) or codeish(raw) or seam_in(raw):  # never a call written as words, even kept
                self.cover.append({"norm": n, "say": "", "not_hers": True})
                self.rec["held_back"] = int(self.rec.get("held_back") or 0) + 1
            else:
                self.add(raw)

    def hush_live(self) -> bool:
        if any(e.get("seg") == self.seg and not self.call.played(e) for e in self.cover) and not self.call.cut_this(self.segs):
            self.call.send({"t": "hush", "turn": self.seg})
            if self.unthought:
                self.hushed.append(self.seg)
            self.rec["hushed"] = int(self.rec.get("hushed") or 0) + 1
            return True
        return False

    def redeal(self, m: int) -> None:
        """cover from m on is not kept: hushed if any of it is the room's still, set aside; what the hush dropped of the
        kept part before it is said again, in a new turn of the link."""
        gone, keep = self.cover[m:], self.cover[:m]
        live_gone = [e for e in gone if e.get("seg") == self.seg]
        if live_gone and not self.mute and not self.call.cut_this(self.segs) and self.call.live:
            old = self.seg
            self.call.send({"t": "hush", "turn": old})
            if self.unthought:
                self.hushed.append(old)
            self.rec["hushed"] = int(self.rec.get("hushed") or 0) + 1
            self.seg = self.call.next_seg()
            self.segs.append(self.seg)
            self.call.send({"t": "wait", "turn": self.seg})
            for e in keep:
                if e.get("seg") == old and not self.call.played(e):
                    self.say(e)  # dropped by the hush, but kept: said again
        self.aside.extend(e for e in gone if "seg" in e)
        self.cover = keep


# =================================================================================================================
# the call
# =================================================================================================================
class Call:
    HANDLERS = ("hello", "ready", "may_join", "joined", "others", "speech", "heard", "spoken", "cut", "left", "note", "echo")

    def __init__(self, bridge, popen=None, now=None, sleep=None) -> None:
        self.b = bridge
        self.lock = threading.RLock()
        self.stop_evt = threading.Event()
        self.stopping = False
        self.secret = secrets.token_hex(32)
        self.link = Link(self)
        self.room = Room(self, popen=popen, now=now, sleep=sleep)
        self.live: dict | None = None
        self.bot = ""
        self.seg_n = 0
        self.i_n: dict = {}
        self.said_text: dict = {}
        self.spoken: dict = {}
        self.failed: dict = {}     # (link turn, i) → why the room couldn't play it
        self.voice_bad: set = set()  # …of those, the friend's voice's own faults while a call was on
        self.lost_live: set = set()  # …and the others while a call was on (a voice-connection hiccup, not alone)
        self.cut_segs: set = set()
        self.pending_cut = None
        self.clips: queue.Queue = queue.Queue()
        self.cv = threading.Condition()
        self.utter: list[dict] = []
        self.pickup = False
        self.speechq: queue.Queue = queue.Queue()
        self.speech: Speech | None = None
        self.misses = 0
        self.start_due = False
        self.finishing: list[dict] = []
        self.faults: set = set()
        self.threads: list[threading.Thread] = []
        self.started = False
        self.phone_q: queue.Queue = queue.Queue()
        self.phone_cv = threading.Condition()
        self.phone_n = 0  # lines queued and not yet sent
        self.turns_run = 0  # call turns run by this call (and their runs returned)
        self.tg_busy = False  # a turn answering the keeper's Telegram message is spoken now (no call turn starts meanwhile)
        self.tg_turns_run = 0  # …and how many such turns have run
        self.closing = False  # the bridge is stopping: no new call turn is taken up
        self.busy = False  # a call turn is in flight (from its drain to its run's end)
        self.claimed = 0  # /new, /fold deciding and doing: no call turn starts meanwhile
        self.hearing = 0  # clips at the friend's ears right now
        self.unheard = 0  # clips the close found not heard yet
        self.hung_told: set = set()  # the hang-up lines told the keeper this call (once each)
        self.cut_told = False  # the close's "the friend's reply … was cut off" said
        self.cut_hold: dict | None = None  # a barge `cut` whose line waits for the clip that follows it
        self.echo_n = 0  # echoes (the room's and the bridge's) since the last seconds line
        self.echo_told = False  # the keeper's phone told about the echo this call
        self.echo_room_told = False  # the keeper's phone told about the room's echoes (the keeper's loudspeaker) this call
        self.cut_lapsed: dict | None = None  # a held barge cut's line set without its clip weighed (it may yet be the friend's)
        self.said_order: list = []  # (turn, i) of the friend's sentences in the order sent
        self.cut_at: dict = {}  # turn → the room's time of its cut
        self.voice_segs: list = []  # the latest link turns the friend's voice spoke in (what the friend's voice was saying)
        self.flight: dict | None = None  # …its record
        self.busy_thread = None
        self.ears_lock = threading.Lock()  # one hearing at a time: the load at the call's start, then the keeper's clips

    # ---- the house's record (memory/call_state.json): a call on, and the friend's lines still to ride — written whole ----
    @staticmethod
    def state_file() -> Path:
        return Path(config.MEMORY_DIR) / "call_state.json"

    def load(self) -> dict:
        f = self.state_file()
        try:
            with self.lock:  # never open while another thread replaces it: Windows refuses that, and the line written is lost
                d = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            # set aside and said, never written over
            try:
                aside = f.with_name(f"call_state.unreadable-{int(time.time())}.json")
                os.replace(f, aside)
                _say(f"(the call's record couldn't be read — {type(e).__name__}; set aside as {aside.name})")
            except OSError:
                pass
            return {}
        return d

    def save(self, d: dict) -> None:
        f = self.state_file()
        tmp = f.with_name(f".call_state.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
        except OSError as e:
            self.fault("record", e)
            try:
                tmp.unlink()
            except OSError:
                pass

    def change(self, fn) -> None:
        with self.lock:
            d = self.load()
            fn(d)
            self.save(d)

    # ---- start and stop ----
    def start(self) -> None:
        """The link opened, the room started (both in their threads); a call the last bridge left open is over."""
        self.started = True
        t = threading.Thread(target=self._phone, daemon=True, name="call-phone")
        t.start()
        self.threads.append(t)
        left = self.load().get("live")
        if isinstance(left, dict) and left.get("since"):  # the last bridge died mid-call: over, its recording named if kept
            self.end_call({"why": "lost", "seconds": 0, "sound": self.found_sound(left)},
                          at=float(left.get("seen") or left.get("since")), was=left)
        if not self.link.open():
            lo = int(getattr(config, "CALL_PORT", 8797) or 8797)
            self.room.why = word("why_link", lo=lo, hi=lo + PORT_TRIES - 1)
            _say(f"(calls: {self.room.why} — the bridge carries on without calls)")
            return
        self.link.start()
        for name, fn in (("call-ears", self._ears), ("call-turns", self._turns), ("call-speech", self._speech)):
            t = threading.Thread(target=fn, daemon=True, name=name)
            t.start()
            self.threads.append(t)
        self.room.start()
        _say(f"(calls: the link is open on 127.0.0.1:{self.link.port})")

    def stop(self, wait: float = STOP_WAIT_S, x: bool = False) -> None:
        """The bridge is stopping. First no new call turn is taken up and the one in flight is let finish (bounded; then
        asked to stop as /stop asks) — so nothing is stashed or saved half, and no afterglow talks to the brain beside it.
        Then `bye`; the room's `left` (with its recording) is waited for a moment; a call still on is over; the room has
        `wait` seconds to go, then it is ended. x: the window's X — the short budget. Never raises."""
        if self.stopping or self.closing:
            return
        self.closing = True
        with self.cv:
            self.cv.notify_all()
        try:
            self.wait_turn(*(X_TURN_WAIT_S if x else (TURN_WAIT_S, TURN_STOP_WAIT_S)))
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        try:
            self.left_behind(x)
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        try:
            if self.link.send({"t": "bye"}, timeout=0.5 if x else 1.0) and self.live:
                end = time.monotonic() + (0.3 if x else LEFT_WAIT_S)
                while self.live and time.monotonic() < end:
                    self.stop_evt.wait(0.05)  # (a real wait: a test's fake clock never stands for it)
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        try:
            if self.live:
                self.end_call({"why": "lost", "seconds": 0, "sound": self.found_sound(self.live)}, tell=False)
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        self.stopping = True
        self.stop_evt.set()
        try:
            self.room.end(0.3 if x else wait, kill_wait=0.4 if x else 2.0)
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        try:
            self.link.close()
        except Exception:  # noqa: BLE001
            pass
        with self.cv:
            self.cv.notify_all()
        self.speechq.put(("stop",))
        self.clips.put(None)
        self.phone_q.put(None)

    def kept_visit(self, x: bool = False):
        """The bridge closes with a call turn still in flight (its stop waited out — the turn, or the fold after it, still
        writing the visit): (history, transcript, reflected_upto) as they stood before that turn — copied under the visit's
        lock when the turn began — so nothing half is kept; the keeper is told once. None when no turn is in flight."""
        if not self.turn_running():
            return None
        before = (self.flight or {}).get("before")
        if not before:
            return None
        if not self.cut_told:
            self.cut_told = True
            _say("(calls: the friend's reply on the call was not finished when the bridge closed — that turn is not kept)")
            self.tell_now(word("tg_cut_by_stop"), patience=0.5 if x else 2.0)
        return before

    def left_behind(self, x: bool = False) -> None:
        """At the close: what the keeper said on the call that was not taken up as a turn — never dropped unsaid. Words heard: the keeper's
        line with them, and that they were not given to the friend; clips not heard yet: not heard now (the close doesn't wait on
        the friend's ears), and that the last thing the keeper said was not heard. One message, not silent, sent now (short patience)."""
        if not x:
            got = self.ears_lock.acquire(timeout=1.0)  # a hearing under way may finish first (never on the X)
            if got:
                self.ears_lock.release()
        with self.cv:
            items, self.utter = list(self.utter), []
            unheard, self.unheard = self.unheard, 0
        while True:
            try:
                c = self.clips.get_nowait()
            except queue.Empty:
                break
            if c is not None:
                unheard += 1
                self.remove(c["wav"])
        with self.cv:
            unheard += self.hearing  # one at the friend's ears right now (the X doesn't wait for it): its words are not waited for
        lines = []
        words = " ".join(u["words"] for u in items if u.get("words"))
        if words:
            lines += [word("tg_you", words=words), word("tg_not_given")]
        if unheard:
            lines.append(word("tg_not_heard"))
        if lines:
            _say("(calls: what the keeper said last on the call was not taken up — the bridge is closing; the keeper is told)")
            self.tell_now("\n".join(lines), patience=0.6 if x else 2.0)

    def tell_now(self, text: str, patience: float = 2.0) -> bool:
        """One line to the keeper's phone, sent now with short patience, not silent (the bridge is closing: no queue waits)."""
        try:
            if getattr(self.b, "chat_id", 0):
                self.b.api("sendMessage", patience=patience, chat_id=self.b.chat_id, text=text)
                return True
        except Exception as e:  # noqa: BLE001
            self.fault("phone", e)
        return False

    def claim(self) -> bool:
        """/new, /fold: one decision under one lock — a call turn in flight: False (the keeper is told once); otherwise no call
        turn starts until release()."""
        with self.cv:
            if self.busy:
                ok = False
            else:
                self.claimed += 1
                ok = True
        if not ok:
            self.tell_loud(word("tg_mid_reply"))
        return ok

    def release(self) -> None:
        with self.cv:
            self.claimed = max(0, self.claimed - 1)
            self.cv.notify_all()

    def tell_loud(self, text: str) -> None:
        try:
            self.b._try_send(text, markdown=False)
        except Exception as e:  # noqa: BLE001
            self.fault("phone", e)

    def turn_running(self) -> bool:
        """A call turn is in flight on the call's own thread (and this is not that thread)."""
        return bool(self.busy) and self.busy_thread is not threading.current_thread()

    def wait_turn(self, first: float, then: float) -> None:
        """The call turn in flight let finish: `first` seconds; then the turn-stop flag (as the keeper's /stop writes it) and `then`
        seconds more; a flag no turn took is let go."""
        def wait(secs):
            end = time.monotonic() + secs
            with self.cv:
                while self.turn_running() and time.monotonic() < end:
                    self.cv.wait(min(0.1, max(0.0, end - time.monotonic())))
        if not self.turn_running():
            return
        _say("(calls: the friend's reply on the call is still being written — it is let finish before the bridge closes)")
        wait(first)
        if not self.turn_running():
            return
        asked = None
        try:
            import doors
            if getattr(config, "TURN_STOP", False):
                asked = doors.ask_turn_stop(by="call-stop")
        except Exception as e:  # noqa: BLE001
            self.fault("stop", e)
        wait(then)
        if asked is not None:
            try:
                import doors
                doors.lapse_turn_stop("call-stop")
            except Exception:  # noqa: BLE001
                pass
        if self.turn_running():
            _say("(calls: the friend's reply on the call didn't finish in time — the bridge closes around it)")

    def fault(self, where: str, e: Exception) -> None:
        """A fault in the call's code: said once (each kind), never raised into a turn."""
        key = f"{where}:{type(e).__name__}"
        if key not in self.faults:
            self.faults.add(key)
            _say(f"(calls, {where}: {type(e).__name__}: {e})")

    def room_gone(self) -> None:
        if self.live:
            self.end_call({"why": "lost", "seconds": 0})

    def on_drop(self) -> None:
        """The link dropped: the room leaves the channel without it, so a call on is over."""
        if self.live and not self.stopping:
            self.end_call({"why": "lost", "seconds": 0})

    # ---- the link's sends ----
    def send(self, msg: dict, said: str = "") -> bool:
        if said:
            self.said_text[(msg.get("turn"), msg.get("i"))] = said
            with self.lock:
                self.said_order = (self.said_order + [(msg.get("turn"), msg.get("i"))])[-400:]
        return self.link.send(msg)

    def next_seg(self) -> int:
        with self.lock:
            self.seg_n += 1
            self.voice_segs = (self.voice_segs + [self.seg_n])[-ECHO_SEGS:]
            return self.seg_n

    @staticmethod
    def echo_on() -> bool:
        return bool(getattr(config, "CALL_ECHO_GUARD", True))

    def voice_at(self, start) -> list[str]:
        """What the friend's voice was saying when a clip began (start: the room's clock; None: not known): the sentence playing
        then and the one before it; for a clip that began after the friend's last sentence ended (the tail), that last one. By the
        room's `spoken` times and the order sent — never the friend's whole turn."""
        def f(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        t = float("inf") if start is None else float(start)
        tol = ECHO_AT_TOL_S
        with self.lock:
            segs = set(self.voice_segs)
            order = [k for k in self.said_order if k[0] in segs and self.said_text.get(k)]
            rep = {k: (f(self.spoken[k].get("started_at")), f(self.spoken[k].get("ended_at"))) for k in order if k in self.spoken}
            texts = {k: self.said_text[k] for k in order}
            cuts = dict(getattr(self, "cut_at", {}))
        # never played: failed, or in a turn cut before the clip began
        dead = {k for k in order if k in self.failed or (k[0] in cuts and cuts[k[0]] is not None and cuts[k[0]] < t - tol)}
        if not order:
            return []
        playing = [j for j, k in enumerate(order) if k in rep and rep[k][0] is not None and rep[k][1] is not None
                   and rep[k][0] - tol <= t <= rep[k][1] + tol]
        if playing:
            j = playing[-1]
            pick = order[max(0, j - 1): j + 1]
        else:
            done = [j for j, k in enumerate(order) if k in rep and (rep[k][1] is None or rep[k][1] <= t + tol)]
            j = done[-1] if done else -1
            pick = [order[j]] if j >= 0 else []
            # sent after it and not reported yet: the one playing (or about to) — the first such, and the first such of
            # the friend's newest turn (an older turn's unreported sentence may never play)
            wait = [k for k in order[j + 1:] if k not in dead and (k not in rep or (rep[k][0] or 0) > t - tol)]
            for k in (wait[:1] + [x for x in wait if x[0] == order[-1][0]][:1]):
                if k not in pick:
                    pick.append(k)
            if not pick and j + 1 < len(order):
                pick.append(order[j + 1])
        return [texts[k] for k in pick]

    @staticmethod
    def clip_start(c: dict):
        try:
            end, secs = float(c.get("speech_end_at") or 0), float(c.get("seconds") or 0)
        except (TypeError, ValueError):
            return None
        return end - secs if end > 0 and secs > 0 else None

    def next_i(self, seg: int) -> int:
        with self.lock:
            n = self.i_n.get(seg, 0)
            self.i_n[seg] = n + 1
            return n

    def played(self, e: dict) -> bool:
        """The room played this sentence to its end (a `spoken` that failed was not played)."""
        return (e.get("seg"), e.get("i")) in self.spoken

    def cut_this(self, segs) -> bool:
        return any(s in self.cut_segs for s in segs)

    @staticmethod
    def voice_of() -> tuple[str, float]:
        try:
            import voice
            return voice._resolve(None, None)
        except Exception:  # noqa: BLE001
            return str(getattr(config, "VOICE_NAME", "af_heart") or "af_heart"), float(getattr(config, "VOICE_SPEED", 1.0) or 1.0)

    def tell(self, text: str) -> None:
        """One silent line to the keeper's phone — sent by the call's own thread, in order, so the link never waits on Telegram.
        (Not started — a test's Call — it goes at once.)"""
        if not self.started:
            self._tell_now(text)
            return
        with self.phone_cv:
            self.phone_n += 1
        self.phone_q.put(text)

    def _tell_now(self, text: str) -> None:
        try:
            if getattr(self.b, "chat_id", 0):
                with quiet():
                    self.b._try_send(text, markdown=False)
        except Exception as e:  # noqa: BLE001
            self.fault("phone", e)

    def _phone(self) -> None:
        while True:
            text = self.phone_q.get()
            if text is None:
                return
            try:
                self._tell_now(text)
            finally:
                with self.phone_cv:
                    self.phone_n -= 1
                    self.phone_cv.notify_all()

    def phone_settled(self, timeout: float = 5.0) -> None:
        """The call's own lines that were queued are on the keeper's phone (before the keeper's words of a turn go), or timeout."""
        end = time.monotonic() + timeout
        with self.phone_cv:
            while self.phone_n > 0 and not self.stopping:
                left = end - time.monotonic()
                if left <= 0:
                    return
                self.phone_cv.wait(left)

    # ---- what the room says ----
    def on_message(self, msg: dict) -> None:
        t = str(msg.get("t") or "")
        try:
            getattr(self, "_on_" + t)(msg)
        except Exception as e:  # noqa: BLE001 — a fault in one message is that message's
            self.fault(t or "message", e)

    def _on_hello(self, msg: dict) -> None:
        v = msg.get("versions") if isinstance(msg.get("versions"), dict) else {}
        _say("(the call room is here — " + ", ".join(f"{k} {v[k]}" for k in sorted(v))[:200] + ")")
        if msg.get("v") not in (None, LINK_V):
            _say(f"(the call room speaks link version {msg.get('v')!r}, this bridge {LINK_V} — going on)")
        self.send({"t": "welcome", "v": LINK_V, "config": self.welcome()})

    def welcome(self) -> dict:
        tmp = Path(config.MEMORY_DIR) / "call_tmp"
        sound = Path(getattr(config, "TELEGRAM_INBOX", config.SHARED_DIR / "telegram"))
        for d in (tmp, sound):
            try:
                d.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        g = lambda k, d: getattr(config, k, d)  # noqa: E731
        return {"user_id": int(g("CALL_USER_ID", 0) or 0), "guild_id": int(g("CALL_GUILD_ID", 0) or 0),
                "end_silence_s": float(g("CALL_END_SILENCE_S", 1.0)), "min_speech_s": MIN_SPEECH_S,
                "max_utterance_s": MAX_UTTERANCE_S, "barge_in": bool(g("CALL_BARGE_IN", True)), "barge_min_s": BARGE_MIN_S,
                "think_sound": bool(g("CALL_THINK_SOUND", False)),
                "think_sound_after_s": float(g("CALL_THINK_SOUND_AFTER_S", 1.5)),
                "quiet_end_min": float(g("CALL_QUIET_END_MIN", 30)), "tmp_dir": str(tmp), "sound_dir": str(sound),
                "keep_sound": bool(g("CALL_KEEP_SOUND", True)), "voice": self.voice_of()[0], "speed": self.voice_of()[1],
                "echo_guard": bool(g("CALL_ECHO_GUARD", True)),  # echo_corr_min, echo_tail_s: CALL_ROOM_EXTRA's
                **self.room_extra()}

    @staticmethod
    def room_extra() -> dict:
        """CALL_ROOM_EXTRA: the room's own tuning (voice_floor, pre_roll_s…) — plain numbers, true/false and words only,
        never over a value the bridge sets itself. Empty, absent or not a dict: nothing."""
        raw = getattr(config, "CALL_ROOM_EXTRA", {})
        if not isinstance(raw, dict):
            return {}
        own = {"user_id", "guild_id", "end_silence_s", "min_speech_s", "max_utterance_s", "barge_in", "barge_min_s",
               "think_sound", "think_sound_after_s", "quiet_end_min", "tmp_dir", "sound_dir", "keep_sound", "voice", "speed",
               "echo_guard"}
        return {str(k): v for k, v in raw.items()
                if isinstance(k, str) and k not in own and isinstance(v, (bool, int, float, str)) and v == v}

    def _on_ready(self, msg: dict) -> None:
        self.bot = str(msg.get("bot") or "")[:80]
        _say(f"(the call room is in Discord as {self.bot or 'its bot'} — waiting for {config.USER_NAME} to join)")

    def refusal(self, gate: bool = False) -> str:
        """Why the keeper can't be taken on a call now ("" — the keeper can): a guest, a game, a trip, the bridge closing. gate: a call turn
        already taken up, asked under the visit's lock — closing is no reason then (the turn in flight is let finish)."""
        if (self.stopping or self.closing) and not gate:
            return "closing"
        try:
            if self.b.guest_label() or self.b._alert_guest():
                return "guest"
        except Exception:  # noqa: BLE001
            return "guest"
        try:
            if self.b._trip_live():
                return "trip"
        except Exception:  # noqa: BLE001
            return "trip"
        try:
            if getattr(config, "ADVENTURES_ON", False):
                import adventure
                st = adventure.open_state()
                if st and not st.get("paused"):
                    return "game"
        except Exception:  # noqa: BLE001
            return "game"
        return ""

    def _on_may_join(self, msg: dict) -> None:
        why = self.refusal()
        if why:
            self.send({"t": "join", "ok": False, "why": why, "channel": msg.get("channel")})
            _say(f"({config.USER_NAME} called — not taken: {why})")
            self.tell(word("tg_refused", why if why in WORDS["tg_refused"] else "closing"))
            return
        self.send({"t": "join", "ok": True, "channel": msg.get("channel")})

    def _on_joined(self, msg: dict) -> None:
        now = time.time()
        with self.lock:
            was = bool(self.live)
            again = was or bool(msg.get("again"))
            self.live = {"since": (self.live or {}).get("since") or now, "channel": str(msg.get("channel") or "")[:80],
                         "alone": bool(msg.get("alone", True)), "seen": now,
                         **({"voice_failed_told": True} if (self.live or {}).get("voice_failed_told") else {})}
            live = dict(self.live)
        self.change(lambda d: d.__setitem__("live", live))
        if again:  # the room's line to Discord dropped and came back while the keeper stayed: the same call, its clock running
            if was and not msg.get("again"):
                _say("(the call room said joined while a call was on — taken as its line coming back)")
            else:
                _say("(the call's line dropped for a moment and is back)")
            self.tell(word("tg_line_back"))
            return
        _say(f"(a call: {config.USER_NAME} joined {live['channel'] or 'the voice channel'}"
             + ("" if msg.get("dave", True) else " — the link is not end-to-end encrypted") + ")")
        self.hung_told = set()
        self.echo_told = False
        self.echo_room_told = False
        self.tell(word("tg_started", hm=_hm(now)))
        threading.Thread(target=self._ears_ready, daemon=True, name="call-ears-load").start()
        self.misses = 0
        if getattr(config, "CALL_PICKS_UP", False):
            with self.cv:
                self.pickup = True
                self.cv.notify_all()
        else:
            self.start_due = True

    def _on_others(self, msg: dict) -> None:
        alone = bool(msg.get("alone", True))
        with self.lock:
            if not self.live or self.live.get("alone") == alone:
                if self.live:
                    self.live["alone"] = alone
                return
            self.live["alone"] = alone
        self.tell(word("tg_alone") if alone else word("tg_others"))

    def _on_speech(self, msg: dict) -> None:
        with self.lock:
            if self.live:
                self.live["speech_at"] = float(msg.get("at") or time.time())

    def _on_heard(self, msg: dict) -> None:
        wav = self.wav_of(msg.get("wav"))
        if wav is None:
            _say("(the call room handed over a clip from outside its folder — not read)")
            return
        if not self.live or not self.live.get("alone", True):
            self.remove(wav)
            return
        self.clips.put({"wav": wav, "seconds": float(msg.get("seconds") or 0), "speech_end_at": float(msg.get("speech_end_at") or 0),
                        "closed_at": float(msg.get("closed_at") or 0), "recv_at": time.time(), "id": msg.get("id"),
                        "written_at": float(msg.get("written_at") or 0),
                        **({"over_voice": msg.get("over_voice") is True, "echo_corr": msg.get("echo_corr")}
                           if self.echo_on() else {})})
        with self.lock:
            if self.cut_hold is not None:
                self.cut_hold["clip"] = True  # the clip after the cut is here: its words decide the friend's line

    def wav_of(self, raw) -> Path | None:
        """A clip's path, only inside memory/call_tmp: the bridge reads and removes nothing else."""
        try:
            tmp = (Path(config.MEMORY_DIR) / "call_tmp").resolve()
            p = Path(str(raw or "")).resolve()
            if p.parent != tmp or p.suffix.lower() != ".wav":
                return None
            return p
        except (OSError, ValueError):
            return None

    @staticmethod
    def remove(p: Path) -> None:
        try:
            p.unlink()
        except OSError:
            pass

    def _on_spoken(self, msg: dict) -> None:
        key = (msg.get("turn"), msg.get("i"))
        if msg.get("failed"):  # not played: the friend's voice couldn't be made, or the keeper wasn't alone, or the room not connected
            why = " ".join(str(msg.get("failed")).split())[:200]
            self.failed[key] = why
            if self.live and not any(x in why.lower() for x in NOT_VOICE):
                self.voice_bad.add(key)
            elif self.live:
                self.lost_live.add(key)  # not played though the call was on (the connection, not alone): not the friend's voice
        else:
            self.spoken[key] = {"tts_ms": msg.get("tts_ms"), "started_at": msg.get("started_at"),
                                "ended_at": msg.get("ended_at")}
        self.finish_ready()

    def last_played(self, seg, upto: int) -> str:
        """The last sentence of a link turn, at or before i = upto, the room played to its end — "" when none."""
        for i in range(upto, -1, -1):
            if (seg, i) in self.spoken and (seg, i) in self.said_text:
                return self.said_text[(seg, i)]
        return ""

    def add_line(self, line: str, before_end: bool = False) -> None:
        """One line of the friend's to ride with the friend's next turn, written down; before_end: ahead of an end line already waiting
        (what the keeper heard last, then that the call is over)."""
        def fn(d):
            lines = d.setdefault("lines", [])
            if line in lines:
                return
            at = next((k for k, x in enumerate(lines) if str(x).startswith(END_PREFIX)), None) if before_end else None
            lines.insert(at, line) if at is not None else lines.append(line)
        self.change(fn)

    def _on_cut(self, msg: dict) -> None:
        seg = msg.get("turn")
        if seg in self.cut_segs:
            return  # a second `cut` for the same turn: counted once, said once
        self.cut_segs.add(seg)
        try:
            self.cut_at[seg] = float(msg.get("at"))
        except (TypeError, ValueError):
            self.cut_at[seg] = None
        try:
            last = int(msg.get("last_i"))
        except (TypeError, ValueError):
            last = -1
        text = self.last_played(seg, last) if last >= 0 else ""  # a sentence that failed was not heard
        why = str(msg.get("why") or "barge")
        sp = self.speech
        mine = sp is not None and seg in sp.segs
        if mine or (self.finishing and seg in self.finishing[-1].get("segs", [])):
            if why in WORDS["stopped_whys"]:  # not the keeper's voice over the friend's: told with the friend's next turn, whatever it is
                w = word("stopped_whys", why)
                self.add_line(word("stopped_why", last=text, why=w) if text
                              else word("stopped_why_none", why=w), before_end=True)
            elif self.echo_on() and msg.get("echo_corr") is None:
                # the room did not measure this cut: which line waits for the clip that follows — the keeper's voice, or
                # the friend's voice come back. A cut the room measured (echo_corr) is the keeper's: the spoke-over line at once, as before.
                hold = {"text": text, "clip": False, "call": (self.live or {}).get("since")}
                with self.lock:
                    old, self.cut_hold = self.cut_hold, hold
                if old is not None:  # a second barge cut meanwhile: the first one's line is the ordinary one
                    self.spoke_over_to(old, weighed=True)
                t = threading.Timer(CUT_HOLD_S, self.cut_hold_lapse, args=(hold,))
                t.daemon = True
                t.start()
            else:  # "barge", or no why: the keeper spoke over the friend — the next call turn's first line
                self.pending_cut = text
            for r in ([sp.rec] if mine else []) + [r for r in self.finishing if seg in r.get("segs", [])]:
                r["cut"] = True
        self.finish_ready()

    def spoke_over_to(self, hold: dict, weighed: bool) -> None:
        """A held cut's ordinary line: the next call turn's first line while that call is on; once it is over, a line of
        the friend's riding with their next turn (never a stale first line in a later call). weighed False: its clip not weighed
        yet — if that clip turns out to be the friend's, the line is replaced while it has not ridden (cut_lapsed)."""
        line = None
        with self.lock:
            here = self.live is not None and self.live.get("since") == hold.get("call")
            if here:
                self.pending_cut = hold["text"]
            else:
                line = (word("spoke_over_line", last=hold["text"]) if hold["text"]
                        else word("spoke_over_line_none"))
            self.cut_lapsed = None if weighed else {"text": hold["text"], "line": line, "call": hold.get("call")}
        if line is not None:
            self.add_line(line, before_end=True)

    def cut_hold_lapse(self, hold: dict, force: bool = False) -> None:
        """No clip came after the barge cut in time (or the call ended before one came): the ordinary spoke-over line."""
        with self.lock:
            if self.cut_hold is not hold or (hold.get("clip") and not force):
                return
            self.cut_hold = None
        self.spoke_over_to(hold, weighed=False)

    def cut_hold_resolve(self, echo: bool) -> None:
        """The clip after a barge cut was weighed. The keeper's voice (or no words) → the spoke-over line, as before. The friend's own voice
        (echo_verdict) → the echo line with the friend's next turn, whatever it is, and the keeper's phone told once a call — also when the
        hold had lapsed and its spoke-over line has not ridden yet (it is taken back)."""
        with self.lock:
            hold, self.cut_hold = self.cut_hold, None
            lap, self.cut_lapsed = self.cut_lapsed, None
        if hold is not None and not echo:
            self.spoke_over_to(hold, weighed=True)
            return
        if not echo:
            return
        if hold is None:
            if lap is None:
                return
            taken = False
            if lap["line"] is None:
                with self.lock:
                    if self.pending_cut is not None and self.pending_cut == lap["text"]:
                        self.pending_cut, taken = None, True
            else:
                got = []

                def fn(d):
                    lines = d.get("lines") or []
                    if lap["line"] in lines:
                        lines.remove(lap["line"])
                        got.append(1)
                self.change(fn)
                taken = bool(got)
            if not taken:
                return  # the spoke-over line has ridden already: left as it was
            hold = lap
        self.add_line(word("stopped_echo", last=hold["text"]) if hold["text"] else word("stopped_echo_none"),
                      before_end=True)
        with self.lock:
            told, self.echo_told = self.echo_told, True
        if not told:
            self.tell(word("tg_echo"))

    def _on_echo(self, msg: dict) -> None:
        """Sound the room itself took for the friend's voice come back and ignored: counted; nothing for the friend; the keeper's phone told
        once a call, silently, that short words of the keeper's over the friend's voice may be missed (the keeper's loudspeaker)."""
        if self.echo_on():
            with self.lock:
                self.echo_n += 1
                told, self.echo_room_told = self.echo_room_told, True
            if not told and self.live:
                self.tell(word("tg_echo_room"))

    def _on_left(self, msg: dict) -> None:
        if self.live:
            self.end_call(msg)

    def _on_note(self, msg: dict) -> None:
        _say(f"(the call room: {' '.join(str(msg.get('msg') or '').split())[:300]})")

    # ---- the call's edges ----
    def end_call(self, msg: dict, at: float | None = None, was: dict | None = None, tell: bool = True) -> None:
        """The call is over: the keeper's phone told, the friend's line kept to ride with the next turn of this bridge (written down, so a
        restart doesn't lose it)."""
        with self.lock:
            live = was or self.live
            self.live = None
            self.start_due = False
            self.pickup = False
        if not live:
            return
        end = float(at or time.time())
        secs = float(msg.get("seconds") or 0) or max(0.0, end - float(live.get("since") or end))
        why = str(msg.get("why") or "lost")
        if self.closing and why == "asked" and not live.get("asked"):
            why = "lost"  # the room's answer to the bridge's own `bye`: the bridge stopped, not the keeper
        hm = _hm(end)
        dur = _dur(secs)
        rel = self.sound_rel(msg.get("sound")) or self.sound_rel(self.found_sound(live))
        sound = word("end_sound", rel=rel) if rel else ""
        if why == "keeper left":
            line = word("end_keeper_left", dur=dur, hm=hm, sound=sound)
        elif why == "quiet":
            line = word("end_quiet", dur=dur, hm=hm, sound=sound,
                                             quiet=int(float(getattr(config, "CALL_QUIET_END_MIN", 30) or 30)))
        elif why == "others":
            line = word("end_others", dur=dur, hm=hm, sound=sound)
        elif why == "asked":
            who = word("asked_by", str(live.get("asked") or "hangup")) if str(live.get("asked") or "hangup") in WORDS["asked_by"] else "the engine"
            line = word("end_asked", dur=dur, hm=hm, who=who, sound=sound)
        else:
            line = word("end_lost", dur=dur, hm=hm, sound=sound)

        if self.echo_on():  # before the end line, so the friend's come in the order things happened
            hold = self.cut_hold
            if hold is not None:  # a barge cut still waiting: its clip is weighed if it came, else the ordinary line now
                if hold.get("clip"):
                    t = threading.Timer(CUT_HOLD_S, self.cut_hold_lapse, args=(hold, True))
                    t.daemon = True
                    t.start()
                else:
                    self.cut_hold_lapse(hold, force=True)
            with self.lock:  # a spoke-over line still waiting rides as a line of the friend's, never into a later call
                pc, self.pending_cut = self.pending_cut, None
                lap = self.cut_lapsed
            if pc is not None:
                line = word("spoke_over_line", last=pc) if pc else word("spoke_over_line_none")
                if lap is not None and lap["line"] is None and lap["text"] == pc:
                    lap["line"] = line
                self.add_line(line, before_end=True)

        def fn(d):
            d["live"] = None
            d.setdefault("lines", []).append(line)
        self.change(fn)
        _say(f"(the call is over — {dur}, {why})")
        if tell:
            self.tell(word("tg_ended", dur=_dur(secs, tg=True)))
        with self.cv:  # what the keeper said before it ended is still the keeper's: it becomes a turn after the call (text only)
            self.cv.notify_all()
        self.finish_all()

    @staticmethod
    def found_sound(live: dict | None) -> str:
        """The room's recording of a call it could not report (the link dropped, the bridge died): call-YYYYMMDD-HHMMSS
        (.ogg, else .wav) in the sound folder, begun within two minutes of the call's start. "" when none."""
        try:
            since = float((live or {}).get("since") or 0)
            if not since or not getattr(config, "CALL_KEEP_SOUND", True):
                return ""
            folder = Path(getattr(config, "TELEGRAM_INBOX", config.SHARED_DIR / "telegram"))
            best = None
            for f in folder.glob("call-*"):
                m = re.fullmatch(r"call-(\d{8}-\d{6})(?:-\d+)?\.(ogg|wav)", f.name)
                if not m:
                    continue
                t = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").timestamp()
                if abs(t - since) <= 120 and (best is None or (abs(t - since), m.group(2) != "ogg") < best[0]):
                    best = ((abs(t - since), m.group(2) != "ogg"), f)
            return str(best[1]) if best else ""
        except Exception:  # noqa: BLE001
            return ""

    def sound_rel(self, raw) -> str:
        """The recording of the keeper's side, as a path listen_to takes (under the house), or ""."""
        if not raw:
            return ""
        try:
            p = Path(str(raw)).resolve()
            if not p.is_file():
                return ""
            return str(p.relative_to(Path(config.ROOT).resolve())).replace("\\", "/")
        except (OSError, ValueError):
            return ""

    def tell_hung(self, key: str) -> None:
        """A hang-up line ("tg_hung_guest", "tg_hung_game"): once a call, whoever hangs up first (the guest's seat, the gate)."""
        with self.lock:
            if key in self.hung_told:
                return
            self.hung_told.add(key)
        self.tell(word(key))

    def hangup(self, who: str) -> bool:
        """The engine ends the call ("hangup" from /call, "guest", "game"); the room answers `left`."""
        with self.lock:
            if not self.live:
                return False
            self.live["asked"] = who
        if not self.send({"t": "hangup"}):
            self.end_call({"why": "asked", "seconds": 0})
        return True

    def is_live(self) -> bool:
        return bool(self.live)

    def status(self) -> str:
        if self.live:
            return word("status_live", hm=_hm(self.live.get("since") or time.time()),
                                               alone="" if self.live.get("alone", True) else ", not alone")
        if self.link.connected():
            return word("status_ready", bot=f" ({self.bot})" if self.bot else "")
        return word("status_down", why=self.room.why or word("why_starting"))

    # ---- the moment: the friend's lines, once ----
    def moment(self, call_turn: bool) -> list[str]:
        """The friend's lines for this turn's moment: what is waiting first (an old call's end, what the keeper heard), then this call's
        start line (a call turn's only). An after-call turn carries them in its body instead."""
        rec = getattr(TL, "turn", None) or {}
        body = set(rec.get("body_lines") or [])
        out = [str(x) for x in (self.load().get("lines") or []) if x and str(x) not in body]
        if call_turn and self.start_due:
            out.append(word("start_moment"))
        return out

    def told(self, lines: list[str]) -> None:
        if word("start_moment") in lines:
            self.start_due = False
        rest = [x for x in lines if x != word("start_moment")]
        if rest:
            def fn(d):
                d["lines"] = [x for x in (d.get("lines") or []) if x not in rest]
            self.change(fn)

    def note_aside(self, entries: list[dict]) -> None:
        """What the keeper heard of an attempt set aside (the sentences the room played to their end) — for the friend's next turn."""
        heard = [e["say"] for e in entries if (self.played(e) or e.get("cut_heard")) and e.get("say")]
        if heard:
            line = word("aside", heard=" ".join(heard))
            self.change(lambda d: d.setdefault("lines", []).append(line))

    # ---- the keeper's voice → the friend's ears ----
    def _ears_ready(self) -> None:
        """The friend's ears loaded at the call's start, in the background, so the keeper's first sentence doesn't pay for it."""
        try:
            import ears
            with self.ears_lock:
                ears.transcribe(_silence_wav(), ".wav")
        except Exception as e:  # noqa: BLE001
            self.fault("ears", e)

    def _ears(self) -> None:
        while not self.stopping:
            c = self.clips.get()
            if c is None:
                continue
            try:
                self.hear(c)
            except Exception as e:  # noqa: BLE001
                self.fault("ears", e)

    def hear(self, c: dict) -> None:
        wav = c["wav"]
        counted = False
        try:
            if self.stopping or self.closing:  # handed over while the call was on, but the bridge is closing: not heard now
                if self.echo_on():
                    self.cut_hold_resolve(False)
                with self.cv:
                    self.unheard += 1  # the close tells the keeper (left_behind)
                return
            with self.cv:
                self.hearing += 1
                counted = True
            t0 = time.time()
            data = self.clip_bytes(wav)
            if data is None:
                return
            try:
                import ears
                with self.ears_lock:
                    words = ears.transcribe(data, ".wav")
            except Exception as e:  # noqa: BLE001
                words = f"(word-hearing failed: {e})"
            ms = int((time.time() - t0) * 1000)
            ok = isinstance(words, str) and words.strip() and not words.startswith("(word-hearing failed")
            if not ok:
                if self.echo_on():
                    self.cut_hold_resolve(False)  # no words to judge: the ordinary line
                self.misses += 1
                _say("(call: the ears caught no words in that" + (" — the ears' words aren't installed" if words is None
                                                                   else "") + ")")
                if self.misses == EARS_MISSES_SAID and self.live:
                    self.tell(word("tg_ears", n=EARS_MISSES_SAID))
                return
            self.misses = 0
            if self.echo_on():
                measured = c.get("echo_corr") is not None  # the room measured it: the keeper's, whatever its words
                over = c.get("over_voice") is True
                echo = echo_verdict(words, self.voice_at(self.clip_start(c)) if over and not measured else [],
                                    over, c.get("echo_corr"))
                self.cut_hold_resolve(echo)
                if echo:  # the friend's own voice come back: no turn, the clip removed (finally), counted — and never silently
                    with self.lock:
                        self.echo_n += 1
                    _say("(call: the friend's own voice came back through the keeper's microphone — not taken as the keeper's words)")
                    self.tell(word("tg_echo_dropped", words=" ".join(words.split())))
                    return
            u = dict(c, words=" ".join(words.split()), ears_ms=ms, ready_at=time.time())
            u.pop("wav", None)
            with self.cv:
                self.utter.append(u)  # a call ended meanwhile: still the keeper's — a turn after the call (the close: told the keeper)
                if self.live:
                    self.live["seen"] = time.time()
                self.cv.notify_all()
        finally:
            if counted:
                with self.cv:
                    self.hearing -= 1
            self.remove(wav)

    def clip_bytes(self, wav: Path) -> bytes | None:
        """A clip's bytes — only a readable 16 kHz mono 16-bit wav no longer than MAX_UTTERANCE_S (and its header); None,
        said, for anything else."""
        import io
        import wave
        try:
            if wav.stat().st_size > CLIP_MAX:
                raise ValueError("longer than a clip can be")
            data = wav.read_bytes()
            if len(data) > CLIP_MAX:
                raise ValueError("longer than a clip can be")
            with wave.open(io.BytesIO(data)) as w:
                if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
                    raise ValueError("not 16 kHz mono 16-bit")
                if w.getnframes() > 16000 * MAX_UTTERANCE_S:
                    raise ValueError("longer than a clip can be")
            return data
        except Exception as e:  # noqa: BLE001
            _say(f"(call: a clip from the room was not read — {e if isinstance(e, ValueError) else 'not a readable wav'})")
            return None

    # ---- the turns ----
    def _turns(self) -> None:
        while not self.stopping:
            with self.cv:
                while not self.stopping and not self.closing and not self.utter and not self.pickup:
                    self.cv.wait(0.5)
                if self.stopping or self.closing:
                    return
            try:
                self.one_turn()
            except Exception as e:  # noqa: BLE001
                self.fault("turn", e)

    def one_turn(self) -> None:
        """Waits for the visit's turn (the bridge's lock, as the keeper's messages do), then takes everything the keeper said meanwhile as
        ONE turn, in the order spoken. What the keeper said before the call ended is still a turn after it (text only)."""
        b = self.b
        while True:
            with b.lock:  # the running turn ends first; what piled up meanwhile is joined
                with self.cv:
                    if self.closing:
                        return
                    if not self.claimed and not self.tg_busy:
                        break
            with self.cv:  # /new or /fold is deciding and doing: after it
                self.cv.wait(0.2)
        with b.lock:
            with self.cv:
                if self.closing or self.claimed or self.tg_busy:
                    return
                items, self.utter = list(self.utter), []
                pickup, self.pickup = self.pickup, False
                self.busy, self.busy_thread = bool(items or pickup), threading.current_thread()
            start = time.time()
        try:
            self.one_turn_run(items, pickup, start)
        finally:
            with self.cv:
                self.busy, self.busy_thread = False, None
                self.cv.notify_all()

    def one_turn_run(self, items: list, pickup: bool, start: float) -> None:
        if pickup and not items:
            if self.live:
                self.run(word("start_turn"), "", {"kind": "pickup", "start_at": start}, engine=True)
            return
        if not items:
            return
        if pickup:
            self.start_due = True  # the keeper spoke before the friend could pick up: the start line rides with the keeper's words
        after = not self.live  # the call ended before these could be a turn: the friend's reply goes as text only
        secs = sum(float(u.get("seconds") or 0) for u in items)
        words = " ".join(u["words"] for u in items)
        n = max(1, int(round(secs)))  # never "0s" for words the friend's ears heard
        if after:
            lines = [str(x) for x in (self.load().get("lines") or []) if x]
            body = "\n".join([word("heard_after", secs=n, words=words)] + lines)
            rec = {"kind": "after", "after": True, "start_at": start, "body_lines": lines}
            self.run(body, words, rec)
            return
        body = word("heard", secs=n, words=words)
        with self.lock:
            cut, self.pending_cut = self.pending_cut, None
            if cut is not None:
                self.cut_lapsed = None  # it has ridden
        if cut is not None:
            body = (word("spoke_over", last=cut) if cut else word("spoke_over_none")) + "\n" + body
        last = items[-1]
        rec = {"kind": "turn", "start_at": start, "spoke_s": round(secs, 1), "n": len(items),
               "clip_ms": int(max(0.0, float(last.get("written_at") or last.get("recv_at") or 0)  # the room's own stamp
                                  - float(last.get("speech_end_at") or 0)) * 1000)
               if last.get("speech_end_at") else None,
               "words_ms": sum(int(u.get("ears_ms") or 0) for u in items),
               "wait_ms": int(max(0.0, start - float(items[0].get("ready_at") or start)) * 1000),
               "speech_end_at": float(last.get("speech_end_at") or 0) or None}
        self.run(body, words, rec)

    def run(self, body: str, heard: str, rec: dict, engine: bool = False) -> None:
        rec["heard"] = heard
        rec["body"] = body
        try:
            self.voiced(rec, lambda: self.b._call_turn(body, heard, engine=engine))
        finally:
            self.turns_run += 1

    def voiced(self, rec: dict, fn) -> None:
        """Runs fn (a turn of the friend's) with this thread marked as the call's turn `rec`: the friend's words to the call as the friend writes
        them (unless rec is a turn after the call), every line of the turn silent on the keeper's phone; the marks cleared after,
        whatever happens."""
        import ollama_client
        self.finish_ready(force=True)
        self.phone_settled()
        self.flight = rec
        speaking = not rec.get("after")
        if speaking:
            self.speechq.put(("start", rec))
        TL.turn = rec
        TL.call = self  # the call this turn is on: the speak tool asks it (speak_aside_now)

        def words_in(step, x):  # the brain's reader, a step's request: handed on, never slowing it
            self.speechq.put(("w", step, x, time.time()))
        ollama_client._TL.call_words = words_in if speaking else None
        rec["reply_done"] = False
        try:
            fn()
        finally:
            ollama_client._TL.call_words = None
            TL.turn = None
            TL.call = None
            if speaking and not rec["reply_done"]:
                self.speechq.put(("abort",))
            rec["end_at"] = time.time()

    # ---- the friend's answer to the keeper's own Telegram message, spoken on the call ----
    @staticmethod
    def speaks_telegram_on() -> bool:
        return bool(getattr(config, "CALL_SPEAKS_TELEGRAM", True))

    def tg_turn(self, fn) -> None:
        """The keeper's own message on Telegram (a text, a photo, a file, a voice note…) while a call is on: the friend's turn is spoken on
        the call as a call turn's reply is, every line of it silent on the keeper's phone. What the friend reads is not changed. Not when
        the call couldn't take the keeper now (a guest, a game, a trip, the bridge closing) or this thread already runs a turn
        of the call's: then fn as ever. A call turn in flight finishes first; no call turn starts until this one ends."""
        if not (self.speaks_telegram_on() and self.live and not self.closing and not self.stopping
                and getattr(TL, "turn", None) is None and not self.refusal(gate=True)):
            fn()
            return
        t0 = time.time()
        with self.cv:
            while self.busy and not self.closing and not self.stopping:
                self.cv.wait(0.2)
            go = bool(self.live) and not self.closing and not self.stopping and not self.claimed
            if go:
                self.busy, self.busy_thread, self.tg_busy = True, threading.current_thread(), True
        if not go:
            fn()
            return
        start = time.time()
        rec = {"kind": "telegram", "start_at": start, "wait_ms": int(max(0.0, start - t0) * 1000), "heard": "", "body": ""}
        try:
            self.voiced(rec, fn)
        finally:
            self.tg_turns_run += 1
            with self.cv:
                self.busy, self.busy_thread, self.tg_busy = False, None, False
                self.cv.notify_all()

    def tg_gate(self, rec: dict) -> bool:
        """Under the visit's lock, right before the friend's Telegram-answering turn is put in the visit: asked again (a guest at
        another door meanwhile: the turn goes on unspoken and loud, as without the call); else the visit as it stands
        before this turn, kept for a close that can't wait it out."""
        if self.refusal(gate=True):
            import ollama_client
            ollama_client._TL.call_words = None
            TL.turn = None
            self.speechq.put(("abort",))
            rec["reply_done"] = True
            return False
        rec["before"] = ([dict(t) for t in self.b.history], self.b.file, int(self.b.reflected_upto or 0))
        return True

    def tg_hush(self) -> None:
        """The keeper's /stop seen by the turn's watcher while the friend's Telegram-answering turn is spoken: the friend's voice stops now too."""
        if self.tg_busy and (self.flight or {}).get("kind") == "telegram":
            self.hush_stop()

    def gate(self, rec: dict) -> bool:
        """Under the visit's lock, right before a call's turn is put in the visit (Bridge.turn): a guest seated (here or at
        another door, or a guest's turn in flight), a game or a trip open — then nothing of the keeper's words reaches the visit,
        the guest or the screen: the call is hung up and the keeper is told. Otherwise the keeper's words go to the phone (silent) now."""
        why = self.refusal(gate=True)
        if not why and rec.get("heard"):
            with quiet():
                self.b._try_send(word("tg_you", words=rec["heard"]), markdown=False)
            why = self.refusal(gate=True)  # asked again after the send (Telegram can take seconds): a guest seated meanwhile
        if not why:  # the visit as it stands before this turn: what a close keeps if this turn (or its fold) can't finish
            rec["before"] = ([dict(t) for t in self.b.history], self.b.file, int(self.b.reflected_upto or 0))
        if why:
            rec["refused"] = why
            if rec.get("after"):
                self.tell(word("tg_after_refused"))
            else:
                self.hangup("guest" if why == "guest" else "game")
                self.tell_hung("tg_hung_guest" if why == "guest" else "tg_hung_game")
            _say(f"(a call turn not taken — {why})")
            return False
        return True

    def replied(self, reply: str, stopped: bool) -> None:
        """The turn's reply, right after it is written (Bridge.turn): the rest of the friend's words to the call, then its end."""
        import ollama_client
        ollama_client._TL.call_words = None
        rec = getattr(TL, "turn", None)
        if rec is None:
            return
        rec["reply_done"] = True
        rec["reply_at"] = time.time()
        if not rec.get("after"):
            self.speechq.put(("final", str(reply or ""), bool(stopped)))

    def hush_stop(self) -> None:
        """The keeper's /stop while a call turn runs: the friend's voice stops now too."""
        self.speechq.put(("stopnow",))

    # ---- the speech thread ----
    def _speech(self) -> None:
        while True:
            ev = self.speechq.get()
            if ev[0] == "stop":
                return
            try:
                self.speech_event(ev)
            except Exception as e:  # noqa: BLE001
                self.fault("speech", e)
                if ev[0] in ("final", "abort") and self.speech is not None:
                    try:  # the turn is over all the same: the room's queue let go, no quiet sound left on
                        self.speech.done = True
                        self.send({"t": "hush", "turn": self.speech.seg})
                        self.send({"t": "turn_end", "turn": self.speech.seg})
                    except Exception:  # noqa: BLE001
                        pass

    def speech_event(self, ev: tuple) -> None:
        k = ev[0]
        if k == "start":
            self.speech = Speech(self, ev[1])
            return
        sp = self.speech
        if sp is None or sp.done:
            return
        if k == "w":
            _, step, x, t = ev
            if x is None:
                sp.begin(step)
            elif x is True:
                sp.thought(step)
            elif isinstance(x, dict):
                sp.kept_step(step, x.get("kept") or {})
            else:
                sp.words(step, str(x), t)
        elif k == "final":
            sp.final(ev[1], ev[2])
            self.finished(sp)
        elif k == "abort":
            sp.abort()
            self.finished(sp)
        elif k == "stopnow":
            sp.hush_live()
            sp.mute = True

    # ---- the seconds: one line a call turn (calls.log), one on the console ----
    def finished(self, sp: Speech) -> None:
        rec = sp.rec
        rec["segs"] = list(sp.segs)
        rec["done_at"] = time.time()
        rec["done_mono"] = _real_now()
        with self.lock:
            self.finishing.append(rec)
        self.finish_ready()

    def finish_all(self) -> None:
        self.finish_ready(force=True)

    def finish_ready(self, force: bool = False) -> None:
        with self.lock:
            keep = []
            for rec in self.finishing:
                # every sentence it sent reported played — or the turn cut or hushed (some never will be), or waited long
                played = all(tuple(k) in self.spoken or tuple(k) in self.failed for k in rec.get("keys") or [])
                ready = (force or played or rec.get("cut") or rec.get("hushed")
                         or _real_now() - float(rec.get("done_mono") or 0) > FINISH_WAIT_S)
                if ready:
                    self.write_seconds(rec)
                    try:
                        self.voice_failed(rec)
                    except Exception as e:  # noqa: BLE001
                        self.fault("voice", e)
                else:
                    keep.append(rec)
            self.finishing = keep

    def voice_failed(self, rec: dict) -> None:
        """Sentences of this turn the friend's voice couldn't be made for (not "not alone"): the keeper's phone told once a call, and the friend
        reads it once with the friend's next turn — up to the last sentence the keeper did hear, or that the keeper heard none of it."""
        keys = [tuple(k) for k in rec.get("keys") or []]
        bad = [k for k in keys if k in self.voice_bad]
        lost = [k for k in keys if k in self.lost_live]
        if not bad and lost and not rec.get("cut") and not rec.get("carried_told") \
                and not any(sg in self.cut_segs for sg in rec.get("segs") or []):
            # sentences not played though the call was on, and no `cut` says so (a voice-connection
            # hiccup): the friend learns how far their voice carried that reply — not "your voice failed", no line on the keeper's phone
            heard = [k for k in keys if k in self.spoken]
            if not heard:
                line = word("carried_none")
            elif all(keys.index(k) > keys.index(heard[-1]) for k in lost):
                line = word("carried_far", last=self.said_text.get(heard[-1], ""))
            else:
                line = word("carried_part")
            rec["carried_told"] = True
            self.add_line(line)
            return
        if not bad:
            return
        heard = [k for k in keys if k in self.spoken]
        if not heard:
            line = word("voice_failed_none")
        elif all(keys.index(k) > keys.index(heard[-1]) for k in bad):  # all the keeper missed came after what the keeper heard
            line = word("voice_failed", last=self.said_text.get(heard[-1], ""))
        else:
            line = word("voice_failed_part")  # a sentence in the middle: no "last the keeper heard" that isn't true
        self.add_line(line)
        with self.lock:
            told = bool((self.live or {}).get("voice_failed_told"))
            if self.live is not None:
                self.live["voice_failed_told"] = True
        if not told:
            self.tell(word("tg_voice_failed"))

    def write_seconds(self, rec: dict) -> None:
        """One line a call turn in calls.log — numbers and fixed words only, never the keeper's words or the friend's — and the three
        figures that matter on the console."""
        try:
            start = float(rec.get("start_at") or 0)

            def ms(a, b):
                return int(max(0.0, float(a) - float(b)) * 1000) if a and b else None
            first = tuple(rec["first"]) if rec.get("first") else None
            rep = (self.spoken.get(first) or {}) if first else {}
            spoken = sum(1 for k in list(self.spoken) if k[0] in rec.get("segs", []))
            vals = {"spoke_s": rec.get("spoke_s"), "clip_ms": rec.get("clip_ms"), "words_ms": rec.get("words_ms"),
                    "wait_ms": rec.get("wait_ms"), "first_word_ms": ms(rec.get("first_word_at"), start),
                    "first_say_ms": ms(rec.get("first_say_at"), start), "tts_ms": rep.get("tts_ms"),
                    "first_sound_ms": ms(rep.get("started_at"), rec.get("speech_end_at") or start),
                    "sent": int(rec.get("sent") or 0), "spoken": spoken,
                    "failed": sum(1 for k in rec.get("keys") or [] if tuple(k) in self.failed), "cut": bool(rec.get("cut")),
                    "hushed": int(rec.get("hushed") or 0), "held_back": int(rec.get("held_back") or 0),
                    "reply_s": round(max(0.0, float(rec.get("reply_at") or rec.get("end_at") or start) - start), 1)}
            line = {"call": "pickup" if rec.get("kind") == "pickup" else "telegram" if rec.get("kind") == "telegram"
                    else "turn"}
            line.update({k: v for k, v in vals.items() if isinstance(v, (bool, int, float))})
            if self.echo_on():  # the friend's own voice come back since the last line: the room's and the bridge's
                with self.lock:
                    line["echo"], self.echo_n = self.echo_n, 0
            import tools
            if tools.call_log_on():
                r = tools._cl_head()
                r.update(line)
                tools._cl_write(r)
            fs = line.get("first_sound_ms")
            if rec.get("kind") == "telegram":  # the friend's answer to the keeper's Telegram message: no clip, no ears
                _say("call: telegram · first sound after " + (f"{fs / 1000:.1f}s" if isinstance(fs, int)
                                                                   else "none (text only)"))
            else:
                _say(f"call: heard {float(rec.get('spoke_s') or 0):.1f}s · words {int(rec.get('words_ms') or 0) / 1000:.1f}s"
                     f" · first sound after " + (f"{fs / 1000:.1f}s" if isinstance(fs, int) else "none (text only)"))
        except Exception as e:  # noqa: BLE001
            self.fault("seconds", e)


def _real_now() -> float:
    return time.monotonic()


def _silence_wav(seconds: float = 0.2) -> bytes:
    """A short silent 16 kHz mono wav: the friend's ears loaded with nothing to hear."""
    import io
    import wave
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return out.getvalue()
