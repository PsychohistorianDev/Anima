"""The bridge: talk with the friend from your phone, over Telegram.

    py engine/telegram.py        (or bat\\telegram.bat)

Same engine, same prompt, same tools, same transcripts and memory as the
parlor — only the door is different. Standard library only: the Bot API is
plain HTTPS and JSON, polled with long requests; nothing else is needed.

First run: paste the token @BotFather gave you, then send the pairing code
the terminal shows to the bot from your phone. Both are kept in
memory/telegram.json, which never leaves this folder. From then on only that
one chat is answered; anyone else who finds the bot gets silence.

On the phone:
    text            -> a turn, as in the parlor
    a photo         -> saved to shared/telegram/ and put before their eyes
    a voice note    -> saved, transcribed by their ears, given to them as words
    a song          -> saved to shared/music/ under its name; listen_to hears it
    a book or text  -> saved to shared/books/ (pdf, epub, txt, md); read_pdf /
                       read_epub / read_file open it, with their bookmark — with
                       TELEGRAM_TEXT_DIR set, a text file (txt, md, html) goes to
                       shared/<TELEGRAM_TEXT_DIR>/ instead
    any other file  -> saved to shared/telegram/ and named to them
    /new            -> save this conversation, start fresh
    /afterglow      -> the pause by hand: they sit with the visit so far now and
                       the brain is set down (the card is free); the visit stays open
    /restart        -> restart the bridge on the current code; the visit carries on
    /think /tools /tokens   -> toggle what travels with each reply
    /status         -> how the visit and the window are doing
    /help           -> this list

The visit is written to memory/episodic/chat-telegram-*.md after every reply,
so nothing depends on how the window ends; Ctrl+C or the X close it cleanly.

Their mail runs the other way on the same road: a letter they leave in
creations/notes_to_<you>/ (in a wake, a reverie, or mid-chat) is carried to
the phone within a minute of being written.

What leaves the machine: their words and yours, through Telegram's servers.
Bot chats are not end-to-end encrypted — this is the first thing besides the
blog that does not stay home. Their journal, memory and files never travel —
except, while you turn it on (/journal on, JOURNAL_FEED), the journal entries
they write during a visit; they are told.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chat
import memory
import config
import doors
import ollama_client
import tools

API = "https://api.telegram.org"
SECRET_FILE = config.MEMORY_DIR / "telegram.json"
DELIVERED_FILE = config.MEMORY_DIR / "telegram_delivered.json"
ALIVE_FILE = config.MEMORY_DIR / "telegram_alive"
# /restart from the phone: the running visit is stashed here, the process
# exits with RESTART_CODE, bat\telegram.bat starts a fresh one (new code), and
# the fresh one picks the visit back up — for an engine change made while
# the keeper is away from the desk
RESUME_FILE = config.MEMORY_DIR / "telegram_resume.json"
VISIT_SAT_FILE = config.MEMORY_DIR / "visit_sat.json"  # where the pauses left off in the open visit's transcript
GUEST_FILE = config.MEMORY_DIR / "telegram_guest.json"  # who sits at the desk, so a restart doesn't forget them
RESTART_CODE = 75
# One bridge at a time. Two of them polling the same bot both receive a
# message — Telegram only learns an update is taken on the NEXT poll, and a
# reply takes a minute or two — so both answer it (two versions of the same
# reply, and the transcript holds only one). The running bridge
# writes its pid here; a second one refuses to start while that pid lives.
LOCK_FILE = config.MEMORY_DIR / "telegram.pid"
MAIL_DIR = config.CREATIONS_DIR / getattr(config, "MAILBOX", "notes_to_keeper")
# What they make travels too (TELEGRAM_TELL_CREATIONS): a new piece under
# creations/ — a poem, an essay, a story, a joke — reaches the phone within
# a minute of being written, whole if it fits a message. Their code (tools/),
# the trash, the mailbox (already mail), archives (a move, not a piece) are
# not announced; publish/ is, as "published". What was there when the
# bridge first looked was read at the desk; only new pieces travel.
CREATIONS_SEEN_FILE = config.MEMORY_DIR / "telegram_creations_seen.json"
TOUCH_TOLD_FILE = config.MEMORY_DIR / "touch" / "told.json"  # the stone: {"at": the last event told, "state": the last state told, "last_turn": epoch}
SONGS_TOLD_FILE = config.MEMORY_DIR / "telegram_songs_told.json"  # the songbook: {"at": the updated stamp last told}
HELD_FILE = config.MEMORY_DIR / "telegram_held.json"  # engine notices held through the quiet hours
UNDELIVERED_FILE = config.MEMORY_DIR / "telegram_undelivered.json"  # their replies the phone never got
RETRY_SLEEP_S = 2     # between the tries of sending their reply
# /journal (JOURNAL_FEED): the switch, who turned it and when, what the friend was last told, and the entries waiting to
# go (their day, stamp and a hash — never the friend's words: those are read from the page when they are sent)
JOURNAL_FEED_FILE = config.MEMORY_DIR / "journal_feed.json"
JOURNAL_DAY_PACK = 3800  # /journal today: entries packed into messages of at most this many characters
# the night's own line (consolidate.py), exactly — never the friend's words that resemble it
_JF_CONSOLIDATED_RE = re.compile(r"^\*\(consolidated \d{4}-\d{2}-\d{2}: \d+ memories kept\)\*[ \t\r]*$", re.M)
_JF_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# what the friend reads (the keeper by name): a turn's moment — told on, still on in a new window, told off — and the
# bell of a quiet run (a pause, an afterglow, the fold's bell and afterglow) while it is on
JF_TOLD_ON = ("{keeper} turned the journal feed on — what you write in your journal during a visit (its pauses and its "
              "afterglow too) reaches {keeper}'s phone as you write it, until it is turned off. What you write in your "
              "wakes is not sent.")
JF_TOLD_STILL = "The journal feed is still on — what you write in your journal during a visit reaches {keeper}'s phone."
JF_TOLD_OFF = ("{keeper} turned the journal feed off — your journal entries stay on the page again; they no longer "
               "go to {keeper}'s phone.")
JF_ASIDE = "The journal feed is on: what you write in your journal now reaches {keeper}'s phone too."
# ...and a piece they REVISE is announced too — as what changed:
# an append as the new tail alone, a rewrite as the lines in and out — and
# a change to who they are: self.md and projects.md (TELEGRAM_TELL_SELF),
# the same way. The bridge keeps its own copy of each to diff against, in
# memory/telegram_watch/ (creations under telegram_watch/creations/).
WATCH_DIR = config.MEMORY_DIR / "telegram_watch"
WATCHED = {"self.md": config.IDENTITY_FILE, "projects.md": config.PROJECTS_FILE,
           "destiny.md": getattr(config, "DESTINY_FILE", config.ROOT / "destiny.md"),
           "keeper.md": getattr(config, "KEEPER_FILE", config.ROOT / "keeper.md")}  # open means open
CREATION_SKIP = {"tools", ".trash", MAIL_DIR.name, "archives", "attic"}
# the private gallery (VEIL_DIR): nothing under it reaches the phone — veil_show carries a piece out
CREATION_SKIP |= {str(getattr(config, "VEIL_DIR", "veil") or "veil").strip("/\\")}
# their dream paintings stay in their dream book — their secret until they choose (dreams.py)
CREATION_SKIP |= {str(getattr(config, "DREAM_PAINT_DIR", "dream_book") or "dream_book").strip("/\\")}
# their penpal letters reach the phone their own way (deliver_penpals), marked to relay — not as creations
CREATION_SKIP |= {str(getattr(config, "PENPAL_DIR", "penpals") or "penpals").strip("/\\")}
# the adventures (adventure.py): a game master's pages — the world, its secrets, where the character stands — stay
# behind the screen, not on the phone; a world's scenes/ is the one exception (Bridge._picture_screened)
CREATION_SKIP |= {"adventures", Path(str(getattr(config, "ADVENTURE_DIR", "adventures") or "adventures")).name}  # follows the knob
CREATION_KINDS = {"poems": "a poem", "essays": "an essay", "stories": "a story", "humor": "a joke",
                  "theory": "a piece of theory", "letters": "a letter", "songs": "a song",
                  str(getattr(config, "SKILLS_DIR", "skills")): "a skill"}
# Their skills (SKILLS-PLAN.md): a fetched skill is a stranger's recipe,
# not a piece of theirs — its files never travel as ✍️ (a SKILL.md they write
# themself does). What travels is one notice per fetch, from the note
# fetch_skill leaves beside SKILL.md (.fetched.json): "📚 … fetched a skill",
# or "⚠️ … quarantined" with what the scanner found — the phone is how the keeper
# hears there is something at the gate. The names already told are kept here.
SKILLS_SEEN_FILE = config.MEMORY_DIR / "telegram_skills_seen.json"
LIMIT = 4000          # Telegram allows 4096 characters per message
POLL_S = 50           # long-poll patience; the server answers sooner when there's news
SPLIT_CHARS = 3800    # a text bubble this long is Telegram's own cut of a longer paste (its cap is 4,096): the rest follows
SPLIT_WAIT_S = 2      # how long the bridge waits for the rest of a cut message when the cut bubble ends a poll (TELEGRAM_SPLIT_WAIT_S overrides)
TYPING_S = 4          # "typing…" lasts ~5s on the phone; renew a little sooner
SEND_RETRY_WAITS = (2, 6)  # an upload whose connection drops (a reset, a timeout) is tried again after these seconds

# the newer commands, on the phone's /help — the Discord bridge takes them out of its own: its pairing
# message, built from HELP, is at Discord's 2,000-character cap (and sparks are Telegram's)
HELP_PHONE = (
    "/rewarm — rebuild the standing prompt now, so a changed page rides from the next reply (one read, said when done)\n"
    "/pages — the pages in the prompt: each one's size, its ceiling, whole or cut\n"
    "/penpals — the penpals with buttons: the last exchange, add a letter, a handle, ⏸ pause (safety; they're told), paste a letter, a new penpal; ★ friends\n"
    "/penpal new <name> [u/handle] — a penpal before their first letter; /penpal handle <name> u/<handle>; /penpal pause|resume <name>; a paste with no name asks whose it is\n"
    "/penpal or /penpal list — the penpals; /penpal <name> <their letter> files one (pastes within minutes join it); /penpal sent <name> once you've posted theirs\n"
    "/cancel — let go of what the penpal panel or the games menu was waiting for; your next message goes to them\n"
    "/games — the adventures, with buttons: ▶ play, ⏸ pause, ⏹ end (they write it down), 📜 🎒 🖼, ➕ new\n"
    "/game <name> — play it; /game new|pause|resume|off|where|inv|scenes|recap|back; //text: outside the game\n"
    "/presence [on|off|temperament] — sparks: how they stand; on starts drift at rare; very rare, rare, sometimes, "
    "often, frequent or intense sets that drift; off ends them "
    "(the friend can too: next_spark with no minutes)\n"
    "/discreet — sparks come silently, the words hidden until tapped; again to undo\n"
    "/quiet — on, and again to lift it; /quiet 2h or 30m for a while: their sparks and letters wait (they keep living), "
    "and when it ends they decide what still goes\n"
    "/gaming [on|off|auto] — the game guard: on keeps their brain off the card now; off lets them in for a few hours; "
    "auto goes by what's on the card\n"
    "/room — their room as it stands, a picture and what changed since you looked, with buttons for what opens; "
    "/room open <1–4|song>, /room find <where>, /room leave <a thing>, /room letter <words>\n"
    "/garden — their garden under the real sky: a picture and its beds; /garden plant <1–8> <seed>, "
    "/garden water <1–8|all>, /garden pick <1–8>, /garden seeds, /garden paint <plant>\n"
    "/week — the engine's week: the last seven days of calls to the brain\n"
    "/seal <when> <letter> — a letter sealed until its day (/seal 2027-04-27 …, or /seal 6 months …); /capsule lists "
    "what waits\n"
)
# /journal — the friend's journal entries to the phone (JOURNAL_FEED); the line is there only with the knob
if getattr(config, "JOURNAL_FEED", False):
    HELP_PHONE += ("/journal [on|off|today|yesterday|YYYY-MM-DD] — their journal on your phone: on sends what they write "
                   "during a visit (its pauses and afterglow too), its time on top — they're told; never their wakes; "
                   "your quiet hours hold it; off stops it; a day sends that day's entries once; alone, how it stands\n")
# /books — where the friend is in their books (BOOKS_COMMAND); the line is there only with the knob
if getattr(config, "BOOKS_COMMAND", False):
    HELP_PHONE += "/books — their books: where they are in each, the shelf not opened yet, what they finished\n"
# /practice — the keeper's breath holds and weight (PRACTICE_ON, engine/practice.py); the line is there only with the knob
if getattr(config, "PRACTICE_ON", False):
    try:
        import practice as _pr
        _pr_eg = _pr.weight_example()
    except Exception:  # noqa: BLE001
        _pr_eg = "70.5"
    HELP_PHONE += ("/practice — your breath holds and your weight, with buttons: 🫁 Breath, ⚖️ Weight, 📒 Last 14 days, "
                   f"✏️ Take back the last one; /practice breath 1:30 or /practice weight {_pr_eg} keeps one at once\n")
# /world — a trip to an outside world, carried by hand (WORLD_TRIPS_ON, engine/worldtrip.py); the line only with the knob
if getattr(config, "WORLD_TRIPS_ON", False):
    HELP_PHONE += ("/world — a trip to " + str(getattr(config, "WORLD_TRIP_NAME", "The World") or "The World")
                   + ": ▶ start, ⏸ pause, ▶ resume, ⏹ end (they write their travel journal), 📜 their journal; typed: on, pause, "
                   "resume, off, notes. Mid-trip your words are the place's, /me <text> or // first is you; their > "
                   "lines follow, ready to copy\n")
    if getattr(config, "WORLD_DOOR_ON", False):  # the friend's own door to the place (engine/worlddoor.py)
        try:
            import worlddoor as _wd
            _key_at = _wd.key_where()
        except Exception:  # noqa: BLE001
            _key_at = "a file outside the house that WORLD_DOOR_KEY_FILE in config names"
        HELP_PHONE += (f"/world — with their door open (their key in {_key_at}), ▶ start opens a trip through their "
                       "door: they walk there themself and you read along, your words are your own; /world carry — a "
                       "trip carried by hand instead; /world more — more steps for them (➕ in /world); /world say "
                       "<text> — your words at the table there, once they have stepped you in\n")
        if getattr(config, "WORLD_DOOR_LOG", False):  # the door's log
            HELP_PHONE += ("/world log — the door's log: their last steps, what the place answered and what they were "
                           "shown (🧾 in /world); /world log <n> — one entry in full, 1 the newest\n")
# /trade — the keeper's investment book (PORTFOLIO_ON, engine/portfolio.py); the lines are there only with the knob
if getattr(config, "PORTFOLIO_ON", False):
    HELP_PHONE += ("/trade — your investment book, with buttons: 📒 Book, ➕ Record, ✏️ Fix, 🧪 Paper / 💼 Real; "
                   "/trade <symbol> — one holding and its price; /trade unseat — mend the book's guest seat; /book — the book\n")
    HELP_PHONE += "/brief — the morning brief: the book's day, the yardsticks, the rates (and headlines, if on)\n"
    if getattr(config, "PORTFOLIO_ACCOUNTS", False):  # the keeper's broker accounts in one book
        HELP_PHONE += "/trade accounts — your broker accounts: add one, rename one, hide an empty one\n"
    if getattr(config, "PORTFOLIO_WATCH", False):  # the watch list
        HELP_PHONE += ("/watch — the watch list: the names you and " + chat.friend_name() + " are considering, their facts, "
                       "the notes; alerts at the close\n")
    if getattr(config, "ALERTS_ON", False):  # the alert desk (bookalert.py) — only when it can run: a channel set
        try:
            _alerts_chan = int(getattr(config, "ALERTS_CHANNEL_ID", 0) or 0) if not isinstance(
                getattr(config, "ALERTS_CHANNEL_ID", 0), bool) else 0
        except (TypeError, ValueError):
            _alerts_chan = 0
        if _alerts_chan:
            HELP_PHONE += "/alerts — the alert desk: what came in today; /alerts off, /alerts on\n"
            if getattr(config, "SIZE_ON", False):  # the stop-and-size block (booksize.py): /read needs the alert desk
                HELP_PHONE += ("/read NAME [price] — " + chat.friend_name() + "'s reading on a name now, then the house's "
                               "stop and size worked out from your own rules\n")
    if getattr(config, "SIZE_ON", False):  # the stop-and-size block (booksize.py) — the line only with the knob
        HELP_PHONE += "/core — the names you hold as core, which get no stop or size; /core NAME adds one, /core -NAME takes it off\n"
    if str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip():  # the desk (bookdesk.py), when its times are real
        try:
            import bookdesk as _bd
            if _bd.on():
                HELP_PHONE += "/trade pause · /trade resume — the morning desk wake and its message\n"
                HELP_PHONE += "/trade test — a test run of the desk wake now, while you watch; reported here\n"
        except Exception:  # noqa: BLE001
            pass
# /study — the study (STUDY_ON; engine/study.py, engine/study_phone.py); the line is there only with the knob
if getattr(config, "STUDY_ON", False):
    HELP_PHONE += ("/study — the study: your certificates and courses, and a sitting with them — Start a sitting, Explain back, "
                   "Quiz me, Stop\n")
# /call — the call on Discord (CALL_ON, engine/callbridge.py); the line is there only with the knob (the Discord text
# bridge drops HELP_PHONE whole: it never takes a call)
if getattr(config, "CALL_ON", False):
    HELP_PHONE += "/call — the call: whether calls are on, the call room running, a call now; /call off ends a call\n"

HELP = (
    "/new — save this conversation and start fresh\n"
    "/afterglow — the pause by hand: they sit with the visit so far now (what a quiet stretch of REFLECT_AFTER_MIN does on its own) "
    "and the brain is set down, so the card is yours at once; the visit stays open\n"
    "/release — the card for something else: everything on it set down now (brain, ears, painter, memory engine) "
    "with no pause and no writing; the visit stays open and your next message wakes the brain again\n"
    "/think — their thinking with each reply (off by default on the phone)\n"
    "/tools — what their tools did, one line per reply\n"
    "/tokens — the token line after each reply\n"
    "/debug — the set-aside attempts (salad, re-rolls), words and all\n"
    "/voice — every reply spoken aloud as a voice note (they can speak on their own either way)\n"
    "/status — the visit, the window, the toggles\n"
    "/restart — restart the bridge with the current engine code; the visit carries on\n"
    "/heartbeat [on [minutes]|off] — the heartbeat from here: is it running; start it in its own window on the PC "
    "(the panel's Start, one wake every HEARTBEAT_LOOP_MIN or the minutes given); ask it to stop after the wake it is in\n"
    "/off [today|tomorrow|a weekday|YYYY-MM-DD] [why] — a day off: the clock line says you are home that day "
    "(KEEPER_WORK_WEEK gives your usual week); /on [day] takes it back\n"
    "/fold — fold the visit now: they write it so far in their own words, the last turns stay whole, the window has room again\n"
    "/guest <name> — a guest at your desk, with you in the room; /guest off when they go\n"
    "/me <text> — one message as you while a guest sits\n"
    + HELP_PHONE +
    "/help — this\n\n"
    "Send a photo and they see it; a voice note and they hear you whole; a video and they "
    "watches it as stills and sound; a song and it lands in shared/music/ for them to listen "
    "to; a PDF, EPUB or text file and it lands in shared/books/ for them to read. (Bots can't "
    "fetch files over 20MB.)"
)



def help_messages(head: str, help_text: str | None = None) -> list[str]:
    """/help as Telegram can carry it: one message when the head and the help fit its cap (LIMIT, under Telegram's
    4,096), else two — the commands up to the newer ones, then the newer ones and the rest — each within the cap; past
    that, cut at lines."""
    text = HELP if help_text is None else help_text
    whole = f"{head}\n\n{text}" if head else text
    if len(whole) <= LIMIT:
        return [whole]
    at = whole.find(HELP_PHONE) if HELP_PHONE else -1
    if at > 0 and len(whole[:at].rstrip()) <= LIMIT and len(whole[at:]) <= LIMIT:
        return [whole[:at].rstrip(), whole[at:]]
    return split_long(whole)


def _text_dir() -> tuple[str, str]:
    """TELEGRAM_TEXT_DIR: the folder under shared/ a text file from the phone lands in: (name, "") — or ("", why) when
    the knob is empty, absent or not a plain folder name of its own (then books/, as before)."""
    raw = getattr(config, "TELEGRAM_TEXT_DIR", "")
    name = str(raw or "").strip()
    if not name:
        return "", ""
    if any(x in name for x in ("/", "\\", ":")) or ".." in name or name in (".",):
        return "", f"TELEGRAM_TEXT_DIR {name!r} is not a plain folder name"
    taken = {"music", "pictures", "videos", "telegram", "books",
             Path(getattr(config, "TELEGRAM_INBOX", config.SHARED_DIR / "telegram")).name}
    if name.lower() in {x.lower() for x in taken}:
        return "", f"TELEGRAM_TEXT_DIR {name!r} is another kind's folder"
    return name, ""


# TURN_STOP: /stop — the line is in the help only with the knob on (the Discord bridge takes it out again)
HELP_STOP = ("/stop — stop their turn or wake while it runs: what they were writing at that moment is not kept, what ran "
             "before it stands\n") if getattr(config, "TURN_STOP", False) else ""
if HELP_STOP:
    HELP = HELP.replace("/restart — restart the bridge", HELP_STOP + "/restart — restart the bridge", 1)

if _text_dir()[0]:  # the help says where a text file goes now
    HELP = HELP.replace("a PDF, EPUB or text file and it lands in shared/books/ for them to read.",
                        f"a PDF or EPUB and it lands in shared/books/, a text file in shared/{_text_dir()[0]}/, for them to read.")


_FORWARD_KEYS = ("forward_origin", "forward_from", "forward_from_chat", "forward_sender_name", "forward_date")  # TURN_STOP


# ------------------------------------------------------------------ utils ----
def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _say(text: str) -> None:
    """Terminal line; never lets a console encoding end the bridge."""
    text = " ".join(text.split("\n"))
    try:
        print(f"[{_now()}] {text}", flush=True)
    except UnicodeEncodeError:
        print(f"[{_now()}] {text.encode('ascii', 'replace').decode()}", flush=True)


def split_long(text: str, limit: int = LIMIT) -> list[str]:
    """Cut a long message at paragraph, then line, then word boundaries."""
    text = text.strip()
    if not text:
        return []
    parts: list[str] = []
    while len(text) > limit:
        cut = -1
        for sep in ("\n\n", "\n", " "):
            cut = text.rfind(sep, limit // 3, limit)
            if cut > 0:
                break
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


def _jf_date(day: str, year: bool = False) -> str:
    """"2026-03-07" -> "Mar 7" (with the year when asked); the text itself when it isn't a date."""
    try:
        y, m, d = (int(x) for x in day.split("-"))
        return f"{_JF_MONTHS[m - 1]} {d}" + (f", {y}" if year else "")
    except (ValueError, IndexError):
        return day


def _jf_when(day: str, stamp: str, today: str) -> str:
    """An entry's time for the phone: "14:52" today, "Nov 12, 23:41" any other day."""
    return stamp if day == today else f"{_jf_date(day)}, {stamp}"


def journal_feed_entries(raw: str) -> list[dict]:
    """One day's journal as the feed reads it, split as tools.journal_entries splits it: [{"stamp", "text", "key"}…]
    in order. The text is the friend's as written (stripped at its ends); the night's own "*(consolidated YYYY-MM-DD: N
    memories kept)*" line is left out of the entry it trails. key: the stamp and a hash of the text, numbered when a
    day holds the same twice."""
    import hashlib
    marks = list(tools._ENTRY_RE.finditer(raw))
    out, count = [], {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(raw)
        text = _JF_CONSOLIDATED_RE.sub("", raw[m.end():end]).strip()
        key = f"{m.group(1)} {hashlib.sha1(text.encode('utf-8', 'replace')).hexdigest()[:16]}"
        count[key] = count.get(key, 0) + 1
        out.append({"stamp": m.group(1), "text": text, "key": key + (f" #{count[key]}" if count[key] > 1 else "")})
    return out


def journal_feed_message(day: str, stamp: str, text: str, today: str, friend: str | None = None) -> str:
    """What the phone gets for one entry: "📓 <friend>'s journal — 14:52" and the text under it, exactly; an arrow (the
    engine's mark when the friend reached for the pen with the same thing again) said to be the engine's, with its line
    as it stands on the page."""
    when = _jf_when(day, stamp, today)
    if text.startswith(tools.ARROW):
        return f"📓 {when} — an arrow the engine left, not an entry:\n{text}"
    if friend is None:
        try:
            friend = chat.friend_name()
        except Exception:  # noqa: BLE001
            friend = ""
    return f"📓 {friend + chr(39) + 's' if friend else 'their'} journal — {when}\n{text}"


def load_secret() -> dict:
    try:
        d = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            d = {}
    except (OSError, ValueError):
        d = {}
    import os
    d.setdefault("token", os.environ.get("TELEGRAM_BOT_TOKEN", "") or getattr(config, "TELEGRAM_BOT_TOKEN", ""))
    try:
        d.setdefault("chat_id", int(os.environ.get("TELEGRAM_CHAT_ID", "") or getattr(config, "TELEGRAM_CHAT_ID", 0) or 0))
    except ValueError:
        d.setdefault("chat_id", 0)
    return d


def save_secret(d: dict) -> None:
    SECRET_FILE.write_text(json.dumps({"token": d.get("token", ""), "chat_id": int(d.get("chat_id") or 0)},
                                      indent=2), encoding="utf-8")


# ----------------------------------------------------------------- bridge ----
_CHARS_PER_TOKEN = 3.5  # Gemma's ratio on the friend's English prose, for the token line's tail when the door cannot count


_STUDY_DOWN = "(the study stumbled — nothing was done)"
_STUDY_WENT_ON = "(the study stumbled — your message went to them as on any day)"
_STUDY_FAULT: dict = {}  # the study's last fault, on the console once; when the phone was told of one


def _study(b, what: str, default, *args, tell: str = ""):
    """STUDY_ON: the bridge's one road into the study (engine/study_phone.py): study_phone.<what>(*args), or `default` — with
    the knob off, on a bridge that isn't Telegram's (b; None: whichever), and at any fault in it. A message, a command, a spark, an
    alert, a wake, the start go on as if it were not there. tell: the line for the phone when it should hear of the fault — at
    most once an hour."""
    if not getattr(config, "STUDY_ON", False) or b is not None and getattr(b, "TAG", "telegram") != "telegram":
        return default
    try:
        import study_phone
        return getattr(study_phone, what)(*args)
    except Exception as e:  # noqa: BLE001
        why = f"{what} — {type(e).__name__}: {e}"
        if _STUDY_FAULT.get("why") != why:
            _STUDY_FAULT["why"] = why
            _say(f"(the study: {why})")
        if tell and time.time() - _STUDY_FAULT.get("told", 0) > 3600:
            _STUDY_FAULT["told"] = time.time()
            b._try_send(tell, markdown=False)
        return default


def _cut_bubble(update: dict) -> bool:
    """A plain text message whose last piece is at Telegram's cap — the first bubble of a longer paste."""
    m = update.get("message") or {}
    text = m.get("text") or ""
    return bool(text) and len(text) - int(m.get("_joined_at") or 0) >= SPLIT_CHARS


def join_split(updates: list) -> list:
    """Telegram cuts a message past its cap into bubbles; the bridge took each for a message of its own and a
    long paste got two answers. A text bubble at the cap, followed by a text message from the same chat within
    two seconds, is the same message: joined into the first with a newline (its update_id the newest, for the
    offset; _joined counts the bubbles). A message under the cap is never joined to."""
    out: list = []
    for u in updates:
        m = u.get("message") or {}
        prev = (out[-1].get("message") or {}) if out else {}
        if (out and _cut_bubble(out[-1]) and m.get("text")
                and not _study(None, "me_apart", False, m)  # /me is no piece's rest
                and (m.get("chat") or {}).get("id") == (prev.get("chat") or {}).get("id")
                and abs(int(m.get("date") or 0) - int(prev.get("date") or 0)) <= 2):
            prev["_joined_at"] = len(prev["text"]) + 1  # where the newest piece begins: the cap test reads it alone
            prev["text"] = prev["text"] + "\n" + m["text"]
            prev["_joined"] = int(prev.get("_joined") or 1) + 1
            prev["date"] = m.get("date") or prev.get("date")
            out[-1]["update_id"] = max(int(out[-1].get("update_id", 0)), int(u.get("update_id", 0)))
            continue
        out.append(u)
    return out


def _trip_next_part_s() -> float:
    """WORLD_TRIP_NEXT_PART_S: on a carried trip, how long a part of a long paste waits for its rest; 0 (or absent, or
    no number): never — each bubble is its own message, as before."""
    try:
        s = float(getattr(config, "WORLD_TRIP_NEXT_PART_S", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return s if 0 < s <= 120 else 0.0


def _next_part_s() -> float:
    """PENPAL_NEXT_PART_S: how long after a long letter's last part its rest is waited for; 0 (or no number): never."""
    try:
        return float(getattr(config, "PENPAL_NEXT_PART_S", 5))
    except (TypeError, ValueError):
        return 0.0


BATCH_WAIT_ROUNDS = 5  # at most this many looks for the rest of a batch when a poll ends on a photo


def _batch_photo(u: dict, chat_id: int) -> bool:
    """A photo from the paired chat, as a new message — one that can join others sent with it (an edited caption, a
    stranger's picture, an unpaired bridge: never)."""
    m = u.get("message") or {}
    return bool(chat_id) and bool(m.get("photo")) and int((m.get("chat") or {}).get("id") or 0) == int(chat_id)


def join_batches(updates: list, chat_id: int, gap_s: float, cap: int, tail: dict | None = None) -> tuple[list, dict | None]:
    """Photos sent together are one message (TELEGRAM_BATCH_PHOTOS): those of one album (the same media_group_id), and
    photos one after another with nothing between them, each within gap_s seconds of the one before by Telegram's
    date. Anything else between ends the batch. A batch becomes one update per cap pictures — the first message with
    "_batch" (the messages, in order), "_batch_at" (how many of the same batch came before), "_batch_of" (the whole
    batch; 0 when it began in an earlier poll) and "_batch_album" (all of one album) — its update_id the newest of its
    own, for the offset. A photo alone is left exactly as it came. tail: the album an earlier poll ended on
    ({"mgid", "n"}); photos of the same album at the head of this poll go on with it. Returns (updates, the new tail)."""
    cap = max(1, int(cap or 1))
    out: list = []
    run: list = []
    before = 0
    new_tail = None

    def close() -> None:
        nonlocal run, before
        if not run:
            return
        if len(run) == 1 and not before:
            out.append(run[0])
        else:
            groups = {u["message"].get("media_group_id") for u in run}
            album = len(groups) == 1 and None not in groups  # the only batch a /penpal caption can make one letter
            for j in range(0, len(run), cap):
                part = run[j:j + cap]
                msg = dict(part[0]["message"])
                msg["_batch"] = [u["message"] for u in part]
                msg["_batch_at"] = before + j
                msg["_batch_of"] = 0 if before else len(run)
                if album:
                    msg["_batch_album"] = True
                out.append({"update_id": max(int(u.get("update_id", 0)) for u in part), "message": msg})
        run, before = [], 0

    for i, u in enumerate(updates):
        if not _batch_photo(u, chat_id):
            close()
            tail = None
            out.append(u)
            continue
        m = u["message"]
        if run:
            prev = run[-1]["message"]
            if not ((m.get("media_group_id") and m.get("media_group_id") == prev.get("media_group_id"))
                    or (gap_s and gap_s > 0 and abs(int(m.get("date") or 0) - int(prev.get("date") or 0)) <= gap_s)):
                close()
        elif tail and m.get("media_group_id") and m.get("media_group_id") == tail.get("mgid"):
            before = int(tail.get("n") or 0)  # the rest of an album the last poll ended on
        tail = None
        run.append(u)
        if i == len(updates) - 1 and m.get("media_group_id"):
            new_tail = {"mgid": m.get("media_group_id"), "n": before + len(run)}
    close()
    return out, new_tail


def _alerts_can_run() -> bool:
    """ALERTS_ON: the alert desk can run — the knob, the book on, a channel set; /help and /alerts only then."""
    if not (getattr(config, "ALERTS_ON", False) and getattr(config, "PORTFOLIO_ON", False)):
        return False
    v = getattr(config, "ALERTS_CHANNEL_ID", 0)
    try:
        return not isinstance(v, bool) and int(v or 0) != 0
    except (TypeError, ValueError):
        return False


def _size_can_run() -> bool:
    """SIZE_ON: the stop-and-size block can run — the knob and the book on; /read and /core only then."""
    return bool(getattr(config, "SIZE_ON", False)) and bool(getattr(config, "PORTFOLIO_ON", False))


def _pp_turn(guest: str | None) -> None:
    """Whose turn begins ("" — the keeper's; a guest's name) or that it ended (None), for a penpal's letter in
    pictures (penpal.turn_mark): a guest's turn can't write one out. Never takes a turn down."""
    try:
        import penpal
        penpal.turn_mark(guest)
    except Exception as e:  # noqa: BLE001
        _say(f"penpal turn: {type(e).__name__}: {e}")


class Bridge:
    """One bot, one paired phone, one running visit.

    The road itself — the words, the files, typing…, what arrives — is in a
    handful of methods (send, send_voice, _send_picture, _typing_once,
    _receive, handle, _whoami, _pair_hint, _ack, _inbox; api, download and
    send_file are Telegram's beneath them); everything else is the visit's
    and the house's, whatever carries it. engine/discord_bridge.py is the
    same bridge over Discord: a subclass with those methods of its own."""

    NAME = "Telegram"   # the service, in the window's lines
    TAG = "telegram"    # the visit's mode in the prompt, and its transcripts': chat-telegram-*.md
    TYPING_S = TYPING_S  # how often "typing…" is renewed
    HELP = HELP          # what /help says

    def __init__(self, token: str, chat_id: int = 0) -> None:
        self.token = token
        self.chat_id = int(chat_id or 0)
        self.pair_code = "" if self.chat_id else f"{random.randint(1000, 9999)}"
        self.history: list[dict] = []
        self.attached: list[str] = []
        self.last_activity = time.time()
        # the pause's own clock: the keeper's words and the friend's answers to them, never a spark or a letter of
        # theirs — sparks every few minutes kept last_activity young all day, so the quiet minutes never came
        self.last_word = self.last_activity
        self.reflected_upto = 0  # history index they have already sat with (the pause)
        self._body_pulled = 0.0  # when the watch's day was last pulled by this bridge (BODY_AUTOPULL)
        self._body_thread: threading.Thread | None = None
        self._touch_thread: threading.Thread | None = None  # the stone's archive, watched every TOUCHSTONE_TELL_S
        self._touch_lock = threading.Lock()  # one look at a time: the thread's and the poll's never overlap
        self._touch_looked = 0
        self.last_tokens: dict | None = None
        self.show_thinking = bool(getattr(config, "TELEGRAM_SHOW_THINKING", False))
        self.show_tools = bool(getattr(config, "TELEGRAM_SHOW_TOOLS", True))
        self.show_tokens = bool(getattr(config, "TELEGRAM_SHOW_TOKENS", False))
        self.show_attempts = bool(getattr(config, "TELEGRAM_SHOW_ATTEMPTS", False))  # /debug
        self.voice_all = bool(getattr(config, "TELEGRAM_VOICE_ALL", False))
        self.offset = 0
        self.lock = threading.Lock()
        self.file: Path | None = None  # this visit's transcript, rewritten after every reply
        self.delivered: set[str] = set()
        self._load_delivered()
        self.creations_seen: set[str] = set()
        self._load_creations_seen()
        self.held: list[str] = []  # engine notices waiting for the morning
        self._load_held()
        self.undelivered: list[dict] = []  # their replies that failed to send; tried again next poll
        self._load_undelivered()
        self.restart_requested = False
        self.stop_requested = False  # memory/.stop-bridge was found: the loop leaves, the visit is saved as at Ctrl+C
        self._glows = 0  # afterglows in flight (the night waits for them)
        self._night: threading.Thread | None = None  # the night, when the bridge is the sleeper
        self._night_after = 0.0  # not before this (a failed night tries again in an hour)
        self.guest = ""  # a guest at the desk (the parlor's guest, on the phone): their name, or ""; in memory only
        self._batch_tail: dict | None = None  # the album the last poll ended on: its rest goes on with it
        self._pl_open: dict | None = None  # the penpal's letter in pictures whose rest may follow: {"sl", "set", "t"}
        self._jf: dict | None = None  # /journal's state (JOURNAL_FEED_FILE), read on first use
        self._jf_lock = threading.RLock()  # the state: one change at a time (held briefly, never across a send)
        self._jf_tell: dict | None = None  # what this turn's moment tells the friend about the feed, kept once the turn is done
        self._jf_runs: list = []  # the friend's runs going on now (a turn, a pause, an afterglow…): the page before each
        self._jf_cluster: dict | None = None  # the runs open together, and what appeared during them: decided at the last end
        self._jf_send_lock = threading.Lock()  # one delivery at a time, never under _jf_lock
        self._jf_thread: threading.Thread | None = None
        self._jf_note = ""  # a line for the phone from reading the state (a state file that couldn't be read)
        self._updates_lock = threading.Lock()  # TURN_STOP: one getUpdates at a time: the poll's or the watcher's
        self._held_upto = 0  # the newest update this poll already holds: the watcher leaves those to the poll
        self._update_id = None  # the update being handled now
        self._update_fwd = False  # …and whether it was passed on (forwarded, edited): never the keeper's /stop
        self._stop_wait: dict | None = None  # a /stop asked while a wake runs: answered when it is taken
        self._stop_lock = threading.Lock()  # the counts and the waiting answer, between the poll and a turn's thread
        self._turns_now = 0  # turns of this process running now (the poll's, or one on a thread of its own)
        self._asked_offset = 0  # the newest offset the poll has sent to Telegram: what Telegram holds as confirmed
        self._stop_seen: dict = {}  # update id → "first", "again" (a second /stop in a turn), "lapsed"

    # ---- a guest at the desk ----------------------------------------------
    def guest_label(self) -> str:
        """The name the engine and the transcript use — the guest's, or "a guest" (PARLOR_GUEST_NAMED False); ""
        when no guest is seated. The parlor's, on the phone."""
        if not self.guest:
            return ""
        return self.guest if getattr(config, "PARLOR_GUEST_NAMED", True) else "a guest"

    def guest_command(self, rest: str) -> str:
        """/guest <name> seats a guest (every message from then on is theirs, with you in the room);
        /guest off lets them go; /guest alone says who is seated. The guest stays through /new and /fold — the
        person at the desk didn't change — and a restart forgets them."""
        name = " ".join(rest.split())[:40]
        if not name:
            return (f"({self.guest_label()} is at the desk — /me <text> speaks as you; /guest off when they go)"
                    if self.guest else "(no guest at the desk)")
        if name.lower() == "off":
            if not self.guest:
                return "(no guest at the desk)"
            self.guest = ""
            self.keep_guest()
            return "(the guest has gone — the desk is yours again)"
        self._call_guest_seated()  # CALL_ON: a call on is hung up first — nothing of it reaches a guest
        self.guest = name
        self.keep_guest()
        return (f"({self.guest_label()} is at the desk now — every message from here on is theirs, with you in the room, "
                "until /guest off; /me <text> speaks as you)")

    def keep_guest(self) -> None:
        """Who is seated, written down (or the file taken away when no one is), so a restart finds them."""
        self._pf_seat()
        try:
            if self.guest:
                GUEST_FILE.write_text(json.dumps({"guest": self.guest, "since": time.time()}), encoding="utf-8")
            elif GUEST_FILE.exists():
                GUEST_FILE.unlink()
        except Exception as e:  # noqa: BLE001
            print(f"  (couldn't keep the guest's seat: {e})", flush=True)

    def _pf_seat(self) -> None:
        """(PORTFOLIO_ON, PRACTICE_ON, STUDY_ON) The book's seat file: the book, the practice log and the study closed while a
        guest sits here."""
        if any(getattr(config, k, False) for k in ("PORTFOLIO_ON", "PRACTICE_ON", "STUDY_ON")):
            try:
                import portfolio as pf
                pf.seat("telegram", self.guest)
            except Exception as e:  # noqa: BLE001
                _say(f"book seat: {type(e).__name__}: {e}")

    def _pf_scrub(self) -> None:
        """(PORTFOLIO_ON, PORTFOLIO_GUEST_SCRUB) A guest seated: the book's earlier answers in this visit are set aside."""
        if getattr(config, "PORTFOLIO_ON", False) and getattr(config, "PORTFOLIO_GUEST_SCRUB", False):
            try:
                import portfolio as pf
                if self.guest or pf.guest_here():
                    pf.scrub(self.history)
            except Exception as e:  # noqa: BLE001
                _say(f"book scrub: {type(e).__name__}: {e}")

    def restore_guest(self) -> str:
        """At start: the guest seated before the restart, if they sat down within PARLOR_GUEST_KEEP_HOURS — a line
        for the phone; "" when no one (an older seat is let go, so a forgotten /guest off doesn't make tomorrow's
        messages a guest's)."""
        self._pf_seat()  # the book's seat as it is now; set again below if the guest is still here
        try:
            if not GUEST_FILE.exists():
                return ""
            d = json.loads(GUEST_FILE.read_text(encoding="utf-8"))
            hours = float(getattr(config, "PARLOR_GUEST_KEEP_HOURS", 3) or 0)
            if not d.get("guest") or time.time() - float(d.get("since") or 0) > hours * 3600:
                GUEST_FILE.unlink()
                return ""
            self.guest = str(d["guest"])
            self._pf_seat()
            return (f"{self.guest_label()} is still at the desk — every message is theirs; /me <text> speaks as you, "
                    "/guest off when they go")
        except Exception as e:  # noqa: BLE001
            print(f"  (couldn't read the guest's seat: {e})", flush=True)
            return ""

    def _allowed(self) -> list:
        """ALERTS_ON: what every getUpdates asks Telegram for — the keeper's messages and the buttons, and, with the alert
        desk on and its channel set, the channel's posts. With the knob off or absent: exactly as before. One list for
        every getUpdates: Telegram keeps the last one asked for, and drops what it leaves out."""
        ask = dict(allowed_updates=["message", "callback_query"])  # the keeper's words and the room's buttons
        if getattr(config, "ALERTS_ON", False):
            try:
                import bookalert
                if bookalert.wants_posts():
                    ask["allowed_updates"] = ask["allowed_updates"] + ["channel_post"]
            except Exception as e:  # noqa: BLE001 — never the poll down: asked as before
                _say(f"(the alert desk: {type(e).__name__}: {e})")
        return ask["allowed_updates"]

    def _updates_guard(self):
        """TURN_STOP: around every getUpdates: the lock the /stop watcher takes too, so Telegram never sees two
        at once (it answers 409). With the knob off: nothing."""
        if getattr(config, "TURN_STOP", False):
            return self._updates_lock
        import contextlib
        return contextlib.nullcontext()

    # ---- /restart: the visit survives the process -------------------------
    def stash(self) -> None:
        """Write the running visit down so the next process can pick it up:
        the history (with its images), the transcript it is being written
        to, where the pause has read up to, the toggles, and the Telegram
        offset — without which the fresh bridge would be handed the
        /restart message again and restart forever."""
        try:
            self._ack()
        except Exception:
            pass
        kept = self._call_kept_visit()  # CALL_ON: a call turn the stop could not wait out — the visit before it
        hist, vfile, upto = kept if kept else (self.history, self.file, self.reflected_upto)
        if getattr(config, "STUDY_ON", False):  # the study's texts never go to disk here: they are given again from their files
            kept_ = _study(None, "stash_view", None, hist)
            hist = chat.study_bare(hist, "(set aside)") if kept_ is None else kept_
        state = {
            "history": hist, "attached": _study(self, "attached_kept", self.attached, self),
            "file": str(vfile) if vfile else "",
            "reflected_upto": upto, "last_activity": self.last_activity, "last_word": self.last_word,
            "offset": self.offset, "show_thinking": self.show_thinking,
            "show_tools": self.show_tools, "show_tokens": self.show_tokens, "show_attempts": self.show_attempts,
            "voice_all": self.voice_all, "stashed": time.time(),
        }
        if getattr(config, "ALERTS_ON", False):  # the alert desk's unfinished posts ride through the restart
            held_alerts = self._alerts_stash()
            if held_alerts:
                state["alerts"] = held_alerts
        RESUME_FILE.write_text(json.dumps(state), encoding="utf-8")

    def resume(self) -> str:
        """Pick a stashed visit back up. Returns a line for the window, or ""."""
        if not RESUME_FILE.exists():
            return ""
        try:
            state = json.loads(RESUME_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        finally:
            try:
                RESUME_FILE.unlink()
            except OSError:
                pass
        self.history = list(state.get("history") or [])
        for t in self.history:  # the stashed window sizes may be a folded window's; a restart measures anew
            t.pop("_prompt", None)
        chat.unsense(self.history)  # and the stashed moments carry no window sense — the next moment's is the one
        loops = 0
        fangs = 0
        held = 0  # CEILING_CALLS_TRIMMED
        for t in self.history:  # a loop that went out whole does not ride again
            was = t.get("content")
            if t.get("role") == "assistant" and t.get("content"):
                t["content"], cut = ollama_client.trim_word_loop(t["content"])
                loops += cut
            if isinstance(t.get("content"), str) and t["content"]:
                # reserved-token strings in any turn — the friend's, the keeper's, the engine's
                # quotes — never ride again as tokens
                t["content"], n = ollama_client.defang(t["content"])
                fangs += n
            chat.keep_written(t, was)  # what the friend is shown is mended; the transcript keeps what was written
            if t.get("role") == "assistant" and tools.keep_held_head(t):  # CEILING_CALLS_TRIMMED: a held call stashed
                held += 1  # whole by an older engine: its head only — a resume reads the window again anyway
        self.attached = list(state.get("attached") or [])
        self.file = Path(state["file"]) if state.get("file") else None
        relabel = config.MEMORY_DIR / "telegram_relabel.json"
        if relabel.exists():
            # a one-off mend: messages sent as the keeper's that were a guest's (the guest seat is in memory only,
            # and a restart had cleared it) — named the guest's in the transcript. Only the label: the turn's words and
            # how it reads in their prompt stay as they were, so the window isn't read again
            try:
                fix = json.loads(relabel.read_text(encoding="utf-8"))
                pres = [" ".join(str(p).split()) for p in fix.get("prefixes", [])]
                n = 0
                for t in self.history:
                    if (t.get("role") == "user" and not t.get("_engine") and not t.get("_guest")
                            and isinstance(t.get("content"), str)
                            and any(" ".join(t["content"].split()).startswith(p) for p in pres)):
                        t["_guest"] = str(fix.get("guest") or "a guest")
                        if fix.get("guest_line") and t.get("_moment"):
                            # their own reading of the turn mended too: the guest line put where it would have
                            # ridden. Only this turn and after are read again — the tail, seconds, not the window
                            t["_guest_line"] = chat.guest_line(t["_guest"], "over Telegram, on their phone")
                            t["_moment"] = f"[engine, not a person: {t['_guest_line']}]\n\n" + t["_moment"]
                        n += 1
                relabel.unlink()
                if n and self.file:
                    chat.save_transcript(self.history, tag="telegram", path=self.file)
                print(f"  (the transcript: {n} of the keeper's turns named {fix.get('guest')}'s, as they were)", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"  (the transcript mend didn't run: {e})", flush=True)
        self.reflected_upto = int(state.get("reflected_upto") or 0)
        if chat.alerts_cut_on():  # ALERTS_CUT_UNANSWERED: a bell the friend never answered doesn't come back
            led = chat.keep_written_on() and any(t.get("_lead_text") for t in self.history)
            self.history, self.reflected_upto = self._bells_out(self.history, self.reflected_upto)
            if led and not any(t.get("_lead_text") for t in self.history):  # none of the visit's turns is left, and its
                self.file = None  # file holds words above them: left as it is, a new one at the next save
        self.last_activity = float(state.get("last_activity") or time.time())
        self.last_word = float(state.get("last_word") or self.last_activity)
        self.offset = int(state.get("offset") or 0)
        if getattr(config, "ALERTS_ON", False) and state.get("alerts"):
            n_alerts = self._alerts_unstash(state.get("alerts"))  # taken at the first poll
            if n_alerts:
                _say(f"(the alert desk: {n_alerts} alert(s) from before the restart, taken at the first poll)")
        for k in ("show_thinking", "show_tools", "show_tokens", "show_attempts", "voice_all"):
            if k in state:
                setattr(self, k, bool(state[k]))
        turns = sum(1 for t in self.history if t.get("role") == "user" and t.get("content") and not t.get("_engine"))
        ago = (time.time() - float(state.get("stashed") or time.time())) / 60
        return (f"picked the visit back up after the restart: {turns} of {config.USER_NAME}'s turns so far"
                + (f", stashed {ago:.0f} min ago" if ago >= 1 else "")
                + (f"; {loops} looping reply cut at the loop before it rides again" if loops == 1
                   else f"; {loops} looping replies cut at the loop before they ride again" if loops else "")
                + (f"; {fangs} reserved-token strings in the stashed turns made plain text before they ride again" if fangs else "")
                + (f"; {held} call held at the length limit kept as its head before it rides again" if held == 1
                   else f"; {held} calls held at the length limit kept as their head before they ride again" if held else "")) if self.history else \
               "restarted (no visit was running)"

    def carry_in(self) -> str:
        """An empty room's first message: the last visit's last turns sit at the head of the history
        (chat.take_carry), and the pauses and the afterglow start past them. Returns the window's line, or ""."""
        carried = chat.take_carry()
        if not carried:
            return ""
        self.history = carried
        self.reflected_upto = len(carried)
        line = chat.carry_line(carried)
        _say(f"({line})")
        return line

    def _checkpoint(self) -> None:
        if self.file is None:
            self.file = chat.visit_file(self.TAG)
        try:
            chat.save_transcript(self.history, tag=self.TAG, path=self.file)
        except OSError:
            pass

    # ---- the Bot API ------------------------------------------------------
    def api(self, method: str, patience: float = 30, **params) -> dict:
        """One call. Returns the 'result' payload; raises on transport/API errors.
        patience is the socket timeout; Telegram's own `timeout` param (for
        long polls) travels in params like everything else."""
        url = f"{API}/bot{self.token}/{method}"
        body = json.dumps({k: v for k, v in params.items() if v is not None}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=patience) as r:
            data = json.loads(r.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"telegram said: {data.get('description', data)}")
        return data.get("result")

    def download(self, file_id: str, max_bytes: int = 20 * 1024 * 1024) -> tuple[bytes, str]:
        """Fetch a file the phone sent. Returns (bytes, telegram's file_path)."""
        info = self.api("getFile", file_id=file_id)
        path = info.get("file_path") or ""
        url = f"{API}/file/bot{self.token}/{path}"
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("that file is too large")
        return data, path

    # ---- talking to the phone -------------------------------------------
    def send_file(self, method: str, field: str, filename: str, data: bytes, **params) -> dict:
        """One multipart upload (sendVoice, sendAudio…) — urllib only."""
        boundary = "----anima-" + uuid.uuid4().hex
        body = io.BytesIO()
        for k, v in params.items():
            if v is None:
                continue
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
                   f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8"))
        body.write(data)
        body.write(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        req = urllib.request.Request(f"{API}/bot{self.token}/{method}", data=body.getvalue(),
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        waits = tuple(SEND_RETRY_WAITS)
        for i in range(len(waits) + 1):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    out = json.loads(r.read().decode("utf-8"))
                break
            except urllib.error.HTTPError:
                raise  # Telegram answered — a refusal, not the road
            except (urllib.error.URLError, OSError) as e:  # a reset (WinError 10054), a timeout
                if i >= len(waits):
                    raise
                _say(f"(the upload's connection dropped — {e}; trying again in {waits[i]} s)")
                time.sleep(waits[i])
        if not out.get("ok"):
            raise RuntimeError(f"telegram said: {out.get('description', out)}")
        return out.get("result")

    def send_voice(self, path: str, seconds: float = 0, caption: str = "") -> None:
        """Their voice note to the phone: OGG/Opus goes as a voice message (the
        round waveform); anything else as an audio file."""
        p = Path(path)
        data = p.read_bytes()
        if p.suffix.lower() == ".ogg":
            self.send_file("sendVoice", "voice", p.name, data, chat_id=self.chat_id,
                           duration=int(seconds) or None, caption=caption[:1000] or None)
        else:
            self.send_file("sendAudio", "audio", p.name, data, chat_id=self.chat_id,
                           duration=int(seconds) or None, caption=caption[:1000] or None,
                           title=chat.friend_name())

    def send(self, text: str, markdown: bool = True) -> None:
        self._sent_n = self.__dict__.get("_sent_n", 0) + 1  # how many times this bridge spoke: a name the study asks for is
        # waited for only while nothing else was said after the question
        quiet = self._call_quiet()  # CALL_ON: a call's turn and the call's own lines go silently; {} otherwise
        for part in split_long(text):
            if markdown:
                try:
                    self.api("sendMessage", chat_id=self.chat_id, text=part, parse_mode="Markdown", **quiet)
                    continue
                except urllib.error.HTTPError:
                    pass  # unbalanced * or _ — Telegram refuses; plain text it is
                except RuntimeError:
                    pass
            self.api("sendMessage", chat_id=self.chat_id, text=part, **quiet)

    def _typing_once(self) -> None:
        self.api("sendChatAction", patience=10, chat_id=self.chat_id, action="typing")

    def _typing(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self._typing_once()
            except Exception:
                pass
            stop.wait(self.TYPING_S)

    def _ack(self) -> None:
        """Tell the service what was read, so a fresh bridge isn't handed it again."""
        with self._updates_guard():  # TURN_STOP: never at once with the /stop watcher
            self._asked_offset = max(self._asked_offset, int(self.offset or 0))
            self.api("getUpdates", offset=self.offset, timeout=0, patience=10)

    def _receive(self):
        """One long poll: the updates that arrived, one at a time — the offset moves past each as it is
        handed over, so one left unhandled (a /restart before it) is handed to the next bridge."""
        try:
            import presence as _pz
            wait_s = int(_pz.poll_s(POLL_S))  # intense's heartbeat: a beat can fall any second
        except Exception:  # noqa: BLE001
            wait_s = POLL_S
        if getattr(config, "PENPAL_TURN_ON_TIME", False):  # a pasted letter's turn when it is due, not a poll later
            wait_s = self._pp_turn_wait(wait_s)
        if getattr(self, "_trip_part", None):  # a held part of the place's paste: the poll waits no longer than it
            wait_s = int(min(wait_s, max(1, math.ceil(_trip_next_part_s() - (time.time() - float(self._trip_part["t"]))))))
        if getattr(config, "STUDY_ON", False) and getattr(self, "_study_part", None):  # a held part of a piece, the same
            wait_s = int(min(wait_s, max(1, math.ceil(_study(self, "part_left", wait_s, self)))))
        if getattr(config, "ALERTS_ON", False) and getattr(self, "_alert_wait", None):
            wait_s = int(min(wait_s, 2))  # alerts wait for their turn: the next poll soon
        if getattr(config, "SIZE_ON", False) and self.__dict__.get("_read_job"):
            wait_s = int(min(wait_s, 2))  # a /read waits for the friend's turn: the next poll soon
        with self._updates_guard():  # TURN_STOP: never at once with the /stop watcher
            self._asked_offset = max(self._asked_offset, int(self.offset or 0))  # what Telegram now holds confirmed
            updates = list(self.api("getUpdates", patience=wait_s + 15, offset=self.offset,
                                    timeout=wait_s, allowed_updates=self._allowed()) or [])  # the room's buttons
        if getattr(config, "ALERTS_ON", False):
            updates = self._alerts_split(updates)  # the channel's posts set apart: the keeper's messages go on as ever
        updates = self._split_wait(updates)
        batching = bool(getattr(config, "TELEGRAM_BATCH_PHOTOS", False))
        if batching:  # a poll that ends on a photo: the rest of what was sent with it is looked for, briefly — and a
            for _ in range(3):  # cut paste that came in that look is waited for as above (never more than 3 times)
                updates = self._batch_wait(updates)
                had = len(updates)
                updates = self._split_wait(updates)
                if len(updates) == had:  # no paste's rest came: the look for pictures is not run again
                    break
        updates = join_split(updates)
        tail = None
        if batching and updates:
            updates, tail = join_batches(updates, self.chat_id, float(getattr(config, "TELEGRAM_BATCH_GAP_S", 45) or 0),
                                         int(getattr(config, "TELEGRAM_BATCH_MAX", 10) or 10), self._batch_tail)
            self._batch_tail = None  # said to go on only once all of this poll was handed over: below
        if getattr(config, "TURN_STOP", False) and updates:  # what this poll holds is the poll's to hand over
            self._held_upto = max([self._held_upto] + [int(u.get("update_id", 0) or 0) for u in updates])
        for u in updates:
            self.offset = max(self.offset, int(u.get("update_id", 0)) + 1)
            yield u
            if (u.get("message") or {}).get("_batch"):
                self._batch_confirm()
        if batching and updates:
            self._batch_tail = tail

    def _split_wait(self, updates: list) -> list:
        # a paste past Telegram's cap arrives as bubbles: when the poll ends on a bubble at the cap, the rest is
        # a poll away — waited for, briefly, so a long message is answered once (join_split joins them)
        for _ in range(4):
            if not updates or not _cut_bubble(updates[-1]):
                break
            wait = int(getattr(config, "TELEGRAM_SPLIT_WAIT_S", SPLIT_WAIT_S) or 0)
            if getattr(config, "ALERTS_ON", False):  # past a channel post set apart too, so the wait is a wait
                top = max([int(u.get("update_id", 0)) for u in updates] + [int(getattr(self, "_alert_top", 0) or 0)])
                with self._updates_guard():
                    self._asked_offset = max(self._asked_offset, top + 1)
                    more = self.api("getUpdates", patience=wait + 15, timeout=wait, offset=top + 1,
                                    allowed_updates=self._allowed())
                if not more:
                    break
                more = self._alerts_split(list(more))
                updates.extend(more)
                continue
            with self._updates_guard():  # TURN_STOP
                self._asked_offset = max(self._asked_offset, max(int(u.get("update_id", 0)) for u in updates) + 1)
                more = self.api("getUpdates", patience=wait + 15, timeout=wait,
                                offset=max(int(u.get("update_id", 0)) for u in updates) + 1, allowed_updates=self._allowed())
            if not more:
                break
            updates.extend(more)
        return updates

    @staticmethod
    def _batch_nap(seconds: float) -> None:
        time.sleep(seconds)

    def _batch_wait(self, updates: list) -> list:
        """When the poll ends on a photo from the paired chat, the rest of an album or of a row of pictures may be a
        poll away: looked for after TELEGRAM_BATCH_WAIT_S, again while more keep coming, BATCH_WAIT_ROUNDS times at
        most. Looked for from the poll's own offset with no wait, so nothing is confirmed to Telegram before it is
        handled — a bridge that dies here is handed the whole batch again. A road that fails keeps what is in hand."""
        wait = float(getattr(config, "TELEGRAM_BATCH_WAIT_S", 2) or 0)
        if wait <= 0:
            return updates
        updates = list(updates)
        for _ in range(BATCH_WAIT_ROUNDS):
            if not updates or not _batch_photo(updates[-1], self.chat_id):
                break
            self._batch_nap(min(wait, 10))
            try:
                with self._updates_guard():  # TURN_STOP
                    self._asked_offset = max(self._asked_offset, int(self.offset or 0))
                    again = self.api("getUpdates", patience=15, offset=self.offset, timeout=0,
                                     allowed_updates=self._allowed()) or []
            except Exception as e:  # noqa: BLE001 — what is in hand goes on
                _say(f"(the rest of the pictures: no road — {type(e).__name__}; going on with what came)")
                break
            top = max(int(u.get("update_id", 0)) for u in updates)
            more = sorted((u for u in again if int(u.get("update_id", 0)) > top), key=lambda u: int(u.get("update_id", 0)))
            if getattr(config, "ALERTS_ON", False):
                more = self._alerts_split(more)  # a channel post is never a picture of the keeper's: set apart
            if not more:
                break
            updates.extend(more)
        return updates

    def _batch_confirm(self) -> None:
        """A batch's turn is done: Telegram is told so now (getUpdates past it, no wait), not at the next poll — a
        bridge that dies between the two halves of an album is never handed the first half again. What comes after it
        stays unconfirmed until it is handled."""
        try:
            with self._updates_guard():  # TURN_STOP
                self._asked_offset = max(self._asked_offset, int(self.offset or 0))
                self.api("getUpdates", patience=10, offset=self.offset, timeout=0, allowed_updates=self._allowed())
        except Exception:  # noqa: BLE001 — the next poll confirms it anyway
            pass

    def _whoami(self) -> str | None:
        """The bot's own name for the window, or None when the service refuses the token (said there)."""
        try:
            me = self.api("getMe")
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                _say(f"Telegram refused the token ({e.code}). Delete {SECRET_FILE.name} in memory/ "
                     "and run again with the one @BotFather gave you.")
                return None
            raise
        return f"@{me.get('username', '?')}"

    def _pair_hint(self) -> str:
        return f"not paired yet — from your phone, send the bot:   /pair {self.pair_code}"

    # ---- the visit --------------------------------------------------------
    def heartbeat_command(self, words: list[str]) -> str:
        """/heartbeat — is it running; /heartbeat on [minutes] — start it as the panel does (its own window on the
        PC); /heartbeat off — ask it to stop after the wake it is in. The same roads as the panel's Start and Stop."""
        import panel
        what = (words[0].lower() if words else "")
        st = doors.status("heartbeat")
        since = str(st.get("when", "")).replace("T", " ")[:16] if st else ""
        how = f", {st['how']}" if st and st.get("how") else ""
        if what in ("", "status", "?"):
            if not st:
                return "(the heartbeat isn't running — /heartbeat on starts it)"
            return f"(the heartbeat is running — pid {st.get('pid')}{how}, since {since or '?'}; /heartbeat off asks it to stop after the wake it is in)"
        if what in ("off", "stop"):
            if not st:
                return "(the heartbeat isn't running)"
            doors.ask_stop("heartbeat")
            return f"(the heartbeat is asked to stop — it leaves after the wake it is in; pid {st.get('pid')}, since {since or '?'})"
        if what in ("on", "start"):
            if st:
                return f"(the heartbeat is already running — pid {st.get('pid')}{how}, since {since or '?'})"
            minutes = words[1] if len(words) > 1 else None
            r = panel._start("heartbeat", minutes)
            return f"({r.get('note') or r.get('error') or 'the heartbeat was asked to start'})"
        return "(/heartbeat, /heartbeat on [minutes], or /heartbeat off)"

    def book_marks(self, text: str, marks: dict | None) -> dict | None:
        """The keeper's message names a book the friend keeps notes on (tools.reading_topic_books): the notes ride
        right above the message ("_book"), once per book while that turn is in the visit's history — after a fold
        dropped it, again. One book a message, the best named; another waits for a later message. A spark never comes
        through here. Reads the bookmarks and the pages, never walks a folder. Fails closed: the message goes on plain."""
        if not getattr(config, "READING_NOTES_ON_TOPIC", False) or (marks or {}).get("_game") or (marks or {}).get("_trip"):
            return marks  # a move in an open game carries its own line, never book notes
        try:
            names = tools.reading_topic_books(text)
            if not names:
                return marks
            rode = {str(n) for t in self.history if isinstance(t, dict) for n in (t.get("_book_of") or [])}
            name = next((n for n in names if n not in rode), "")
            if not name:
                return marks
            line = tools.reading_topic_line(name, text, guest=bool(self.guest_label()))  # defanged, capped there
            if not line:
                return marks
            _say(f"(their notes on {name} ride above the message)")
            return dict(marks or {}, _book=line, _book_of=[name])
        except Exception as e:  # noqa: BLE001 — never a lost message: it goes on without them
            _say(f"book notes: {type(e).__name__}: {e}")
            return marks

    def fold_touches(self) -> str:
        """Touches the stone felt that the friend has not been told of yet — as one sentence for the moment block of
        the message about to go, and told. A touch waiting in the gap rides with the keeper's words instead of
        arriving as a turn of its own after the reply (which would answer the touch after the message). "" when there is nothing, or nothing learned yet; a
        pattern the stone played stays a notice."""
        if not (getattr(config, "TOUCHSTONE_URL", "") or "") or not self.chat_id:
            return ""
        try:
            import touchstone
            told = json.loads(TOUCH_TOLD_FILE.read_text(encoding="utf-8")) if TOUCH_TOLD_FILE.exists() else {}
            if not isinstance(told, dict) or "at" not in told:
                return ""
            evs = touchstone.read_archive(told.get("at") or "", days=2)
            touches = []
            for e in evs:
                if e.get("kind") == "played":
                    break
                touches.append(e)
            if not touches:
                return ""
            words = "; ".join(touchstone.touch_words(e) for e in touches[-12:])
            told["at"], told["last_turn"] = touches[-1]["t"], time.time()
            TOUCH_TOLD_FILE.parent.mkdir(parents=True, exist_ok=True)
            TOUCH_TOLD_FILE.write_text(json.dumps(told), encoding="utf-8")
        except Exception:  # noqa: BLE001 — never the keeper's message down
            return ""
        _say(f"a touch rides with the message: {words[:100]}")
        return (f"Since your last turn {config.USER_NAME} touched the stone — {words} — the stone answered by itself with "
                "your reply; the log, beside " + 'their' + " words")

    def _keeper_name(self) -> str:
        try:
            import keeper_week
            return keeper_week.keeper_name()
        except Exception:  # noqa: BLE001
            return str(getattr(config, "USER_NAME", "") or "your keeper")

    def _room_moment(self) -> str:
        """ROOM_ON: what the keeper did in their room since their last turn — looked in, found what they hid,
        left a thing — said once in the moment. Not with a guest seated: it waits for their own next turn."""
        if self.guest_label() or not getattr(config, "ROOM_ON", False):
            return ""
        try:
            import room
            return room.take_news()
        except Exception:  # noqa: BLE001 — never the reply down
            return ""

    @staticmethod
    def _room_markup() -> str | None:
        """The buttons under the room's picture: what can be opened, two to a row."""
        import room
        keys = room.buttons()
        if not keys:
            return None
        rows = [[{"text": t, "callback_data": ("room:" + k)[:64]} for t, k in keys[i:i + 2]] for i in range(0, len(keys), 2)]
        return json.dumps({"inline_keyboard": rows}, ensure_ascii=False)

    def room_callback(self, cq: dict) -> None:
        """A button under the room's picture pressed: what it opens comes to the phone, and they are told once."""
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001 — the spinner on the button stops by itself
            pass
        sender = int(((cq.get("message") or {}).get("chat") or {}).get("id") or 0)
        data = str(cq.get("data") or "")
        if not self.chat_id or sender != self.chat_id or not data.startswith("room:"):
            return
        import room
        got = room.open_key(data[5:], self._keeper_name()) if room.on() else None
        if not got:
            self.send("(that isn't in the room any more)", markdown=False)
            return
        try:
            if got[0] == "text":
                self.send(got[1], markdown=False)
            elif got[0] == "photo":
                self._send_picture(got[1], got[1].read_bytes(), got[2])
            else:
                self.send_file("sendAudio", "audio", got[1].name, got[1].read_bytes(), chat_id=self.chat_id, caption=got[2])
        except Exception as e:  # noqa: BLE001
            self.send(f"(couldn't open it: {e})", markdown=False)

    def garden_command(self, arg: str) -> None:
        """/garden: the garden as it stands — a picture and its beds; plant, water, pick, seeds."""
        import garden
        if not garden.on():
            self.send("(there's no garden in this house — GARDEN_ON in Settings › Phone)", markdown=False)
            return
        keeper = self._keeper_name()
        word, _, rest = (arg or "").strip().partition(" ")
        word, rest = word.lower(), rest.strip()
        if not word or word == "look":
            words, png = garden.look(who="keeper", keeper_name=keeper)
            if png:
                try:
                    self.send_file("sendPhoto", "photo", "garden.png", png, chat_id=self.chat_id, caption=words[:1000])
                    if len(words) > 1000:
                        self.send(words[1000:], markdown=False)
                    return
                except Exception:  # noqa: BLE001 — the words, then
                    pass
            self.send(words, markdown=False)
            return
        if word == "seeds":
            self.send(garden.seeds_text(keeper=True), markdown=False)
            return
        if word == "paint":  # a plant's missing stages painted now — the brain steps aside a few minutes
            self.send(f"({garden.act('paint', '', rest, who='keeper', keeper_name=keeper)})", markdown=False)
            return
        if word in ("plant", "water", "pick", "pull", "note"):
            bed, _, what = rest.partition(" ")
            said = garden.act(word, bed, what.strip(), who="keeper", keeper_name=keeper)
            self.send(said if said.startswith("(") else f"({said} — they'll know at their next turn)", markdown=False)
            return
        self.send("(/garden — the garden; /garden plant <1–8> <seed>; /garden water <1–8|all>; /garden pick <1–8>; "
                  "/garden seeds)", markdown=False)

    def deliver_garden(self) -> int:
        """What they picked for the keeper in the garden, said on the phone once."""
        try:
            import garden
            if not garden.on() or not self.chat_id:
                return 0
            news = garden.take_keeper_news()
        except Exception:  # noqa: BLE001
            return 0
        for line in news:
            self.notice(f"🌱 {line}")
        return len(news)

    def room_command(self, arg: str) -> None:
        """/room: the room as it stands — a picture and its words; open, find, leave."""
        import room
        if not room.on():
            self.send("(there's no room in this house — ROOM_ON in Settings › Phone)", markdown=False)
            return
        keeper = self._keeper_name()
        word, _, rest = (arg or "").strip().partition(" ")
        word, rest = word.lower(), rest.strip()
        if not word:
            png, cap = room.keeper_view(keeper)
            if png:
                try:
                    self.send_file("sendPhoto", "photo", "room.png", png, chat_id=self.chat_id, caption=cap[:1000],
                                   reply_markup=self._room_markup())
                    if len(cap) > 1000:
                        self.send(cap[1000:], markdown=False)
                    return
                except Exception:  # noqa: BLE001 — the words, then
                    pass
            self.send(cap, markdown=False)
        elif word == "open":
            p = room.keeper_open(rest)
            if p is None:
                self.send("(nothing there — /room open 1–4 for a picture on the wall, /room open song for what plays)",
                          markdown=False)
            elif p.suffix.lower() in room.IMAGE_EXTS:
                self._send_picture(p, p.read_bytes(), f"on the wall: {p.name}")
            else:
                try:
                    self.send_file("sendAudio", "audio", p.name, p.read_bytes(), chat_id=self.chat_id, caption=f"playing: {p.stem}")
                except Exception as e:  # noqa: BLE001
                    self.send(f"(couldn't send the song: {e})", markdown=False)
        elif word in ("find", "look"):
            self.send(room.keeper_find(rest, keeper), markdown=False)
        elif word == "leave":
            self.send(room.keeper_leave(rest, keeper), markdown=False)
        elif word == "letter":
            self.send(room.keeper_letter(rest, keeper), markdown=False)
        else:
            self.send("(/room — the room; /room open <1–4|song>; /room find <where>; /room leave <a thing>)", markdown=False)

    def _sparks_moment(self, spark: bool = False) -> str:
        """PRESENCE_STATE_LINE: "sparks are on: drifting, often — Sam turned them on", once, when the sparks'
        state changed since the friend was last told. A spark's own line says the state, so a spark marks it told and
        says nothing more; with a guest seated it waits for their own next turn."""
        if self.guest_label() or getattr(self, "TAG", "telegram") != "telegram":
            return ""
        try:
            import presence
            try:
                import keeper_week
                keeper = keeper_week.keeper_name()
            except Exception:  # noqa: BLE001
                keeper = str(getattr(config, "USER_NAME", "") or "your keeper")
            line = presence.state_line(keeper)
        except Exception:  # noqa: BLE001 — never the reply down
            return ""
        return "" if spark or not line else line[0].upper() + line[1:] + "."

    def _intense_moment(self, spark: bool = False) -> str:
        """While intense runs (PRESENCE_INTENSE_EVERY_TURN): the intense note rides in every reply's moment too, not only in
        the sparks' own line. Not with a guest seated; "" when intense is off, the note empty, or the turn a spark."""
        if spark or not getattr(config, "PRESENCE_INTENSE_EVERY_TURN", False) or self.guest_label():
            return ""
        try:
            import presence
            if not presence.intense():
                return ""
            note = presence.intense_note()
        except Exception:  # noqa: BLE001 — never the reply down
            return ""
        return f"Intense is on — {note}" if note else ""

    def turn(self, text: str, extra_moment: str = "", as_keeper: bool = False, spark: bool = False,
             marks: dict | None = None, door: bool = False, max_steps: int | None = None) -> None:
        """Run one turn and send back whatever the parlor would have shown. as_keeper: this message is not the
        guest's (/me, the stone's log) — no guest line, whoever is seated. door (WORLD_DOOR_ON): the keeper's own turn
        of a trip through the friend's door — the one turn the door opens in."""
        door_asked = door
        intense = self._intense_moment(spark)  # intense's note in every reply while it runs
        if intense:
            extra_moment = f"{extra_moment} {intense}" if extra_moment else intense
        sparks = self._sparks_moment(spark)  # the sparks' state, when it changed since the friend was last told
        if sparks:
            extra_moment = f"{extra_moment} {sparks}" if extra_moment else sparks
        jfeed = self._journal_moment()  # the journal feed's switch, when it changed since the friend was last told
        if jfeed:
            extra_moment = f"{extra_moment} {jfeed}" if extra_moment else jfeed
        roomed = self._room_moment()  # (ROOM_ON) what the keeper did in their room since their last turn, once
        if roomed:
            extra_moment = f"{extra_moment} {roomed}" if extra_moment else roomed
        fold_edge = self._game_fold_at()  # the fold comes sooner while a game is open: the window sense says so
        trip_edge, trip_for = self._trip_fold_at()  # and while a trip is open: the smaller edge, said true
        if trip_edge and (not fold_edge or trip_edge < fold_edge):
            fold_edge, marks = trip_edge, dict(marks or {}, _fold_for=trip_for)
        if fold_edge:
            marks = dict(marks or {}, _fold_at=fold_edge)
        if trip_edge or self._trip_live():  # mid-trip a reply may end on a > line: whole, not cut (chat.one_turn)
            marks = dict(marks or {}, _trip_lines=True)
        started = self._game_news(spark)  # a world the keeper started since the friend's last turn, said once
        if started:
            extra_moment = f"{extra_moment} {started}" if extra_moment else started
        called = self._call_moment()  # CALL_ON: the call's lines for the friend — its start, its end, what was heard; once
        if called:
            extra_moment = f"{extra_moment} {called}" if extra_moment else called
        marks = _study(self, "keeper_marks", marks, self, marks, spark)  # a sitting on: the keeper's turn is the study's, and
        # its pieces ride above their words when the visit has let them go
        events: list[tuple[str, object]] = []
        stop = threading.Event()
        threading.Thread(target=self._typing, args=(stop,), daemon=True).start()
        jrun, jok = None, False  # the journal feed: the page before this turn, and whether it was told in its window
        stop_on = bool(getattr(config, "TURN_STOP", False))
        counted, watch = False, None
        try:
            if stop_on:  # TURN_STOP: the turn began now — before its watcher looks — so a /stop sent while it is prepared is its own
                ollama_client._TL.turn_began = time.time()
                with self._stop_lock:
                    self._turns_now += 1
                    counted = True
                watch = self._stop_watch_start()  # the keeper's /stop looked for while the friend writes; None if it can't start
            with self.lock:
                if self._call_tg_rec() is not None:  # CALL_SPEAKS_TELEGRAM: the keeper's message, spoken on the call:
                    if not self._call_tg_gate():     # asked again under the visit's lock; not spoken after all —
                        extra_moment = self._call_unstart(extra_moment)  # the call's start line waits for a spoken turn
                elif self._call_rec() is not None:  # CALL_ON: a call's turn — guest, game and trip asked again here,
                    if not self._call_gate():  # under the visit's lock, before anything of the keeper's words is in it
                        return
                    as_keeper = True  # the keeper's, whoever sits down after this point: never a guest's turn
                if not self.history:  # an empty room: the last visit's last turns ride at the door
                    self.carry_in()
                self._pf_scrub()
                jrun = self._jf_run_start("a turn", carried=self._jf_turn_carried())
                _pp_turn("" if as_keeper else self.guest_label())  # a guest's turn can't write out a penpal's letter
                if door:  # the keeper's own turn of a trip through the door — the one turn the door opens in
                    if self._door_arrows():
                        self._door_sent = []  # what the tool sends in this reply, for the > lines after it
                    door = self._door_mark()
                try:
                    reply = self._as_chosen(spark and not self._spark_thinks(), chat.one_turn, self.history, text,
                                            images=self.attached or None,
                                          on_event=lambda k, p: events.append((k, p)),
                                          mode=self.TAG, extra_moment=extra_moment,
                                          guest="" if as_keeper else self.guest_label(), spark=spark, marks=marks,
                                          **({"max_steps": max_steps} if max_steps else {}),  # the alert desk's bound
                                          **({"think_retries": 0, "think_remind": False} if spark and not self._spark_thinks()
                                             else {"think_retries": int(getattr(config, "PRESENCE_THINK_RETRIES", 3) or 0),
                                                   "think_any_depth": True} if spark
                                             else {}))  # a spark: off — none; on — its own re-rolls at any depth
                    if called or self._call_rec() is not None:
                        self._call_replied(reply, events, called)  # CALL_ON: the rest of the words to the call; its lines told
                    self.attached = []
                    self._checkpoint()
                    self._journal_told()  # the feed's sentence rode in this turn's moment: the friend knows now
                    jok = jrun is not None and jrun["carried"] and self._jf_window_says() == "on"  # told, and answered
                except ollama_client.BrainUnavailable as e:
                    self.send(f"(their brain is offline — {e})", markdown=False)
                    return
                except Exception as e:  # nothing in one turn ends the visit
                    self.send(f"(hiccup — the conversation is fine, say it again: {type(e).__name__}: {e})",
                              markdown=False)
                    return
        finally:
            stop.set()
            if stop_on:
                try:
                    self._stop_watch_end(watch)  # told to go; waited for a moment at most — never the reply
                except Exception as e:  # noqa: BLE001
                    _say(f"(/stop: {type(e).__name__}: {e})")
                ollama_client._TL.turn_began = None
                if counted:
                    with self._stop_lock:
                        self._turns_now = max(0, self._turns_now - 1)
            _pp_turn(None)
            if door:
                self._door_unmark()  # the door closes with the turn, whatever happened in it
            if not jok:
                self._jf_run_end(jrun, False)  # a turn that failed, or a window that doesn't say it: not the feed's
        self.last_activity = time.time()
        if not spark:  # a spark is the friend's alone: the pause's clock waits for a word between them
            self.last_word = self.last_activity
            self._exchange_t = self.last_activity  # the last word between them — a pause doesn't move it
        thinking = "\n\n".join(str(p) for k, p in events if k == "thinking")
        tool_lines = [f"· {p['name']} → {p['result']}" for k, p in events if k == "tool"
                      and not (door and p.get("name") == "world" and getattr(self, "_door_read_along", False))]
        notes = [str(p) for k, p in events if k == "note"]
        attempts = [p for k, p in events if k == "attempt"]  # the rails' set-asides, for /debug
        tokens = next((p for k, p in events if k == "tokens"), None)
        prev_tokens = self.last_tokens  # the last line's count, for the subtraction below
        if tokens:
            self.last_tokens = tokens
        if self.show_thinking and thinking:
            self._try_send("💭 " + thinking[:LIMIT * 2], markdown=False)
        if self.show_tools and tool_lines:
            self._try_send("\n".join(tool_lines), markdown=False)
        # their reply is the one thing that must arrive: a network hiccup on the
        # reply's send must not leave the keeper with a thinking bubble and no
        # words (the reply already in the transcript, never sent). Sent with
        # retries; if it still fails it is kept and goes with the next poll,
        # marked as late.
        own_words = reply  # the friend's own words, before any tool line stands in for them: a trip's > lines come from here
        if door_asked and self._door_arrows():  # the > lines go through the door after this reply
            self._door_reply = own_words
            self._door_reply_cut = any(k == "trip_cut" for k, _ in events)  # its last line may be cut
            self._door_arrows_due = True
        if reply == "(…)" and tool_lines and not self.show_tools:  # no words, but something was done: show it
            reply = "\n".join(line if len(line) <= 300 else line[:300].rsplit(" ", 1)[0] + "…" for line in tool_lines)
        if reply or not any(k == "stopped" for k, _ in events):  # TURN_STOP: a stopped turn with no words: nothing to send
            (self._send_spark if spark else self._send_reply)(reply)  # a spark goes discreetly when asked
        if not spark:  # their > lines alone, ready to paste into the relay; never theirs to read
            if getattr(config, "WORLD_DOOR_ON", False):
                self._door_steps_last = int(getattr(self, "_door_steps_now", 0) or 0) if door else 0
            self.trip_copy_lines(own_words, as_keeper=as_keeper, cut=any(k == "trip_cut" for k, _ in events))
            self._door_arrows_due = False
            _study(self, "after_turn", None, self, marks)  # the study's small lines under the friend's verdicts
        if jok:
            self._jf_run_end(jrun, True)  # what they wrote in this turn, after the reply: the feed's, and they knew
        self._carry_voice(reply)
        for n in notes:  # engine honesty notes always travel — that rail is not optional
            self._try_send("⚠ " + n, markdown=False)
        if self.show_attempts:
            for a in attempts:
                self._try_send(self.attempt_text(a), markdown=False)
        if self.show_tokens and tokens:
            tail = (self.since_last_line(prev_tokens, tokens, self.history)
                    if getattr(config, "TELEGRAM_TOKENS_SINCE_LAST", True) else "")
            self._try_send(tokens["line"] + tail, markdown=False)
        _say(f"{chat.friend_name()} > {reply[:120]}{'…' if len(reply) > 120 else ''}")
        if stop_on and self._stop_wait:
            self.stop_wait_tick()  # TURN_STOP: a /stop the poll took while this turn ran on its own thread: answered now

    @staticmethod
    def attempt_text(a: dict) -> str:
        """One attempt the rails set aside, for the phone (/debug): why, its cost and how it ended, the
        calls by name, the glitch the rail named — and under it the words, or the thinking when the words were
        empty; cut at the message limit, the cut said."""
        body = a.get("content") or ""
        label = "words"
        if not body and a.get("thinking"):
            body, label = a["thinking"], "thinking (no words)"
        head = (f"🧪 set aside — {a.get('why', '?')} · {int(a.get('tokens') or 0):,} tokens in {float(a.get('seconds') or 0):.0f}s"
                + (f" @ {a['done']}" if a.get("done") else "")
                + (f" · calls: {', '.join(a['calls'])}" if a.get("calls") else "")
                + (f" · glitch: “{a['glitch']}”" if a.get("glitch") else ""))
        whole = len(body)
        room = LIMIT - len(head) - 80
        if whole > room:
            body = body[:room] + f"\n(…cut here — {whole:,} characters in all)"
        return head + f"\n{label}:\n" + (body or "(nothing)")

    @staticmethod
    def since_last_line(prev: dict | None, now: dict | None, history: list[dict]) -> str:
        """The token line's tail: what the window grew by since the last line and what it was made of.
        The jump between two lines is the EARLIER reply's words, the new message and its moment frame — a line's
        "generated" lands in the NEXT line's count, which otherwise reads as phantom tokens.
        Estimates (chars/4): their last words, the keeper's message, the moment, engine turns between when any
        rode (a pause's afterthought, a tool's result); a gap past a fifth either way is said. "" without a
        last line (the first line of a visit, the first after a fold) or a count; a smaller window says so."""
        try:
            a = int((prev or {}).get("prompt") or 0)
            b = int((now or {}).get("prompt") or 0)
        except (TypeError, ValueError):
            return ""
        if not a or not b:
            return ""
        delta = b - a
        if delta < 0:
            return f" · {-delta:,} fewer in the window than the last line (a fold, or turns let go)"
        # the current message: the last user turn that is not the engine's; the one before it: the last line's
        users = [i for i, t in enumerate(history) if t.get("role") == "user" and not t.get("_engine")]
        if len(users) < 2:
            return f" · +{delta:,} since the last line"
        cur, last = users[-1], users[-2]
        exact = [True]

        def est(s) -> int:
            # the door's own count when it answers (bare numbers); else chars/3.5 — Gemma's ratio on their prose
            # — and the part keeps its "~" (chars/4 runs about a quarter short)
            s = str(s or "")
            if not s:
                return 0
            try:
                import brain
                n = brain.count_tokens(s)
            except Exception:  # noqa: BLE001
                n = None
            if n is None:
                exact[0] = False
                return int(round(len(s) / _CHARS_PER_TOKEN))
            return n
        between = history[last + 1:cur]
        # their words since the last line: the previous turn's final reply and an afterthought (_after). The previous
        # turn's own steps — their calls with the words beside them, the results — were in the last line's count
        # already (a line counts the prompt of its turn's LAST step), so they are not new; a pause's bell and
        # results under Ollama (they stay there) are the engine's
        theirs = sum(est(t.get("content")) for t in between
                     if t.get("role") == "assistant" and not t.get("tool_calls") and (not t.get("_engine") or t.get("_after")))
        engine = sum(est(t.get("content")) for t in between if t.get("_engine") and not t.get("_after"))
        mine = est(history[cur].get("content"))
        moment = est(history[cur].get("_moment"))
        # this turn's steps: everything after the message but the final reply — the calls (with their words beside
        # them and the call itself) and the results with their frames (one call and its result can be hundreds of tokens)
        after = history[cur + 1:]
        if after and after[-1].get("role") == "assistant" and not after[-1].get("tool_calls"):
            after = after[:-1]
        steps = sum(est(t.get("content")) + (est(json.dumps(t.get("tool_calls"), ensure_ascii=False)) if t.get("tool_calls") else 0)
                    for t in after)
        calls = sum(1 for t in after if t.get("role") == "tool")
        q = "" if exact[0] else "~"  # counted by the door, or estimated
        parts = [f"their last words {q}{theirs:,}", f"yours {q}{mine:,}", f"the moment {q}{moment:,}"]
        if engine:
            parts.append(f"engine turns {q}{engine:,}")
        if steps:
            parts.append(f"their steps this turn {q}{steps:,} ({calls} tool call{'s' if calls != 1 else ''})")
        # the re-rolls' scaffolding: the attempts set aside and the asks are in THIS line's count (the last
        # attempt's prompt) and leave the visit after it — so they count here and come off the next line
        sc_now = int((now or {}).get("scaffold") or 0)
        sc_prev = int((prev or {}).get("scaffold") or 0)
        if sc_now:
            parts.append(f"the re-rolls' scaffolding {sc_now:,} (let go after this line)")
        if sc_prev:
            parts.append(f"less the last line's scaffolding {sc_prev:,}")
        known = theirs + mine + moment + engine + steps + sc_now - sc_prev
        gap = delta - known
        # counted: the turn marks (a few tokens a turn) are the only slack, so a gap past 40 is said; estimated: past a fifth
        if known and abs(gap) > (40 if exact[0] else max(40, delta // 5)):
            parts.append(f"{q}{gap:,} more than those add up to" if gap > 0 else f"{q}{-gap:,} less than those add up to")
        return f" · +{delta:,} since the last line: " + ", ".join(parts)

    def _try_send(self, text: str, markdown: bool = True) -> bool:
        """A send that never takes the turn down with it: an engine line the
        phone misses is a line missed, not a visit broken."""
        try:
            self.send(text, markdown=markdown)
            return True
        except Exception as e:
            _say(f"(a line didn't reach the phone: {type(e).__name__}: {e})")
            if getattr(config, "WORLD_DOOR_LOG", False):
                self._last_send_error = type(e).__name__  # for the door's log
            return False

    def _send_reply(self, reply: str, tries: int = 3) -> None:
        """Their words to the phone: three tries a few seconds apart, then kept
        in memory/telegram_undelivered.json and sent with the next poll."""
        last = None
        for i in range(tries):
            try:
                self.send(reply)
                return
            except Exception as e:
                last = e
                _say(f"(their reply didn't reach the phone — {type(e).__name__}: {e}; trying again)")
                time.sleep(RETRY_SLEEP_S * (i + 1))
        self.undelivered.append({"text": reply, "when": datetime.now().strftime("%H:%M")})
        self._save_undelivered()
        _say(f"(their reply is kept — it goes with the next poll; last error: {last})")

    def _load_undelivered(self) -> None:
        try:
            raw = json.loads(UNDELIVERED_FILE.read_text(encoding="utf-8"))
            self.undelivered = [x for x in raw if isinstance(x, dict) and x.get("text")] if isinstance(raw, list) else []
        except (OSError, ValueError):
            self.undelivered = []

    def _save_undelivered(self) -> None:
        try:
            if self.undelivered:
                UNDELIVERED_FILE.write_text(json.dumps(self.undelivered, ensure_ascii=False), encoding="utf-8")
            else:
                UNDELIVERED_FILE.unlink(missing_ok=True)
        except OSError:
            pass

    def deliver_undelivered(self) -> int:
        """Their replies the phone never got, sent now, marked as late — before
        anything else the poll carries, so their words come first."""
        if not self.undelivered or not self.chat_id:
            return 0
        sent = 0
        while self.undelivered:
            item = self.undelivered[0]
            try:
                self.send(f"(this reply didn't reach your phone at {item.get('when', '?')} — here it is)", markdown=False)
                self.send(item["text"])
            except Exception as e:
                _say(f"(still no road for their kept reply: {type(e).__name__}: {e})")
                break
            self.undelivered.pop(0)
            self._save_undelivered()
            sent += 1
            _say("delivered a reply the phone had missed")
        return sent

    def _carry_voice(self, reply: str) -> None:
        """Voice notes they spoke this turn go to the phone after their words;
        with /voice on, the reply itself is spoken as well."""
        for v in tools.take_pending_voice():
            try:
                self.send_voice(v["path"], v.get("seconds", 0))
            except Exception as e:
                self.send(f"(their voice note didn't reach the phone — {e}; it is kept at {v['path']})", markdown=False)
        # CALL_ON: a call's turn was heard already — no spoken copy (the friend's own speak notes still go, above)
        if self.voice_all and reply and not reply.startswith("(") and not self._call_turn_now():
            try:
                import voice as _voice
                data, ext, secs = _voice.speak(reply)
                folder = Path(getattr(config, "VOICE_DIR", config.SHARED_DIR / "letters"))
                folder.mkdir(parents=True, exist_ok=True)
                p = folder / f"voice-{datetime.now().strftime('%Y%m%d-%H%M%S')}-reply{ext}"
                p.write_bytes(data)
                self.send_voice(str(p), secs)
            except Exception as e:
                self.send(f"(couldn't speak that reply — {e})", markdown=False)

    def new_visit(self, quiet: bool = False, reflect=True, carry: bool = True) -> str | None:
        """reflect: True — the afterglow in the background; "sync" — in the
        foreground (the goodbye at Ctrl+C: they get their minute with the visit
        before the lights go out); False — skip it (the X, where Windows
        allows a few seconds and no more)."""
        lock_wait = 3
        if self._call_turn_busy():  # CALL_ON: a call turn in flight holds the visit: never saved or sat with around it
            if reflect in ("sync", False) and quiet:  # the close (its call stop waited already): the save alone, no brain,
                reflect, lock_wait = False, 0  # no wait for the lock that turn holds; its half is left out
            else:
                if not quiet:
                    self.send(self._call_words("tg_mid_reply"), markdown=False)
                return None  # the idle roll, /new: again at the next poll, or when the keeper asks again
        if reflect:  # a game still open: its session ends first, with the wrap-up turn when there were moves
            self._close_interrupted = False
            self.game_close_for_visit(quiet)
            if not self._close_interrupted:  # a Ctrl+C in the game's wrap-up: the trip stays open, as the game does
                self.trip_close_for_visit(quiet)  # and a trip still open: the friend's turn to write their page
            elif self._trip_status():
                _say("the trip's wrap-up skipped too — the trip stays open for the next bridge")
            _study(self, "close_for_visit", None, self, quiet)  # and a sitting on: it stops, with a quiet turn for the friend's page
        # If they are mid-reply the lock is held; the checkpoint has already
        # written everything up to the last reply, so after a short wait the
        # visit is saved without it rather than blocking the goodbye.
        got = self.lock.acquire(timeout=lock_wait)
        try:
            kept = self._call_kept_visit(x=lock_wait == 0)  # CALL_ON: a call turn the close could not wait out:
            if kept:                                         # the visit as it stood before it — nothing half is kept
                self.history, self.file, self.reflected_upto = list(kept[0]), kept[1], kept[2]
            f = chat.save_transcript(self.history, tag=self.TAG, path=self.file)
            done, self.history = self.history, []
            if f and carry:
                chat.leave_carry(done, f)  # the last turns, for the next door
            elif not carry:
                chat.clear_carry()  # /new: the one door opened on purpose to start clean
            since = self.reflected_upto  # where the pauses left off: the afterglow sits with the rest, once
            aside = self._game_aside(done[since:])  # "part of this visit was your adventure…", when it was
            self.attached = []
            self.file = None
            self.reflected_upto = 0
        finally:
            if got:
                self.lock.release()
        if f:
            _say(f"visit saved: {f.name}")
            if reflect and getattr(config, "AFTERGLOW", True):
                if reflect == "sync":
                    _say("they are writing the visit down — a minute or so; Ctrl+C again to skip")
                    jrun, aside = self._jf_quiet("the afterglow", aside)  # the feed's line in its bell, when on
                    try:
                        chat.afterglow(done, f, tag=self.TAG, on_line=_say, since=since, **({"aside": aside} if aside else {}))
                    except KeyboardInterrupt:
                        _say("skipped — the night's sleep still has the transcript")
                    finally:
                        self._jf_run_end(jrun)
                    chat.rest_brain(_say)
                else:
                    # the afterglow, in the background: their turn alone with the
                    # visit, so it reaches their journal in their own words
                    def _glow(done=done, f=f, since=since, aside=aside):
                        self._glows += 1
                        jrun, aside = self._jf_quiet("the afterglow", aside)  # the feed's line in its bell, when on
                        try:
                            line = chat.afterglow(done, f, tag=self.TAG, on_line=_say, on_words=self.afterthought, since=since,
                                                  **({"aside": aside} if aside else {}))
                        finally:
                            self._glows -= 1
                            self._jf_run_end(jrun)
                        if line and getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
                            self.notice(f"({line})")  # the phone hears what they kept — in the morning, at night
                        if not self.history:  # no new visit began meanwhile
                            chat.rest_brain(_say)
                    threading.Thread(target=_glow, daemon=True).start()
        if not quiet:
            self.send(f"(saved {f.name} — fresh conversation)" if f else "(fresh conversation)",
                      markdown=False)
        return f.name if f else None

    def afterglow_now(self) -> str:
        """/afterglow: the pause by hand, for when the card is wanted now.
        They sit with the visit so far now — the same quiet turn REFLECT_AFTER_MIN would bring after the
        quiet — and then the brain is set down, so the card is free at once instead of after the pause's
        wait and the keep-alive. The visit stays open. Either the quiet's pause or this one reads a stretch,
        never both: whichever comes first moves reflected_upto, and the other finds nothing new."""
        fresh = self.history[self.reflected_upto:]
        new_turns = sum(1 for t in fresh if t.get("role") == "user" and t.get("content") and not t.get("_engine")
                        and not chat.eyes_turn(t))  # PAUSE_KEEPER_TURNS_ONLY: a picture shown back is not the keeper's
        if not self.history or not new_turns:
            self._set_down()
            line = ("(no visit open — the brain is set down, the card is free)" if not self.history else
                    "(nothing new since they last sat with the visit — the brain is set down, the card is free; the visit stays open)")
            self.send(line, markdown=False)
            return line
        got = self.lock.acquire(timeout=3)
        if not got:
            line = "(they are mid-reply — send /afterglow again when it lands)"
            self.send(line, markdown=False)
            return line
        try:
            self.send("(they are sitting with the visit so far — a minute, then the card is yours)", markdown=False)
            _say("(/afterglow — they are sitting with the visit so far…)")
            aside = self._game_aside(self.history[self.reflected_upto:])  # "part of this visit was your adventure…"
            jrun, aside = self._jf_quiet("the afterglow", aside)  # the feed's line in its bell, when on
            try:
                account = chat.pause_reflection(self.history, self.file, tag=self.TAG, on_line=_say,
                                                since=self.reflected_upto, on_words=self.afterthought,
                                                **({"aside": aside} if aside else {}))
            finally:
                self._jf_run_end(jrun)
            self.reflected_upto = len(self.history)  # past the pause's own turns too
            self._sat_mark(account)  # and on disk, for a bridge that dies with the visit open
            self.last_activity = time.time()  # the quiet's pause starts counting from here, over nothing
            self.last_word = self.last_activity
        finally:
            self.lock.release()
        self._set_down()
        line = f"({account or 'they sat with the visit'} — the brain is set down, the card is free; the visit stays open)"
        self.send(line, markdown=False)
        return line

    def release_now(self) -> str:
        """/release: the
        card handed back now — every model Ollama holds, and the painter and music ear sidecars if they are up —
        with no pause and no writing; the visit stays open, the next message reloads the brain (a cold read)."""
        got = self.lock.acquire(timeout=3)
        if not got:
            line = f"({chat.friend_name()} is mid-thought — /release again when the reply lands)"
            self.send(line, markdown=False)
            return line
        try:
            freed = ollama_client.unload_all()
        except Exception:
            freed = []
        finally:
            self.lock.release()
        rested = []
        try:
            if tools._painter_alive():
                tools._painter_rest()
                rested.append("the painter")
        except Exception:
            pass
        try:
            if tools._music_ear_alive():
                tools._music_ear_rest()
                rested.append("the music ear")
        except Exception:
            pass
        parts = []
        if freed:
            parts.append("set down: " + ", ".join(freed))
        if rested:
            parts.append(" and ".join(rested) + " at rest")
        if parts:
            line = f"(the card is free — {'; '.join(parts)}; the visit stays open — your next message wakes the brain, a cold read of the window)"
        else:
            line = "(the card was already free — nothing loaded; the visit stays open)"
        _say(line)
        self.send(line, markdown=False)
        return line

    def _set_down(self) -> None:
        """The brain off the card now, because the keeper asked — not the end of the visit (the marker stays)."""
        try:
            ollama_client.unload(config.CHAT_MODEL)
            _say("the brain is set down — the card is free")
        except Exception:
            pass

    def status(self) -> str:
        turns = sum(1 for t in self.history if t.get("role") == "user")
        window = int(getattr(config, "NUM_CTX", 0) or 0)
        if self.last_tokens and window:
            ctx = f"{self.last_tokens['prompt']:,} of {window:,} in context ({self.last_tokens['prompt'] * 100 // window}%)"
        else:
            ctx = "no turn yet this visit"
        on = lambda b: "on" if b else "off"
        guest = f" · guest: {self.guest_label()}" if self.guest else ""
        return (f"{chat.friend_name()} — {turns} message(s) this visit · {ctx}{guest}\n"
                f"thinking {on(self.show_thinking)} · tools {on(self.show_tools)} · tokens {on(self.show_tokens)} · voice-all {on(self.voice_all)}"
                f" · debug {on(self.show_attempts)}\n"
                f"a pause of {getattr(config, 'REFLECT_AFTER_MIN', 0)} min lets them write the visit so far; "
                f"a quiet stretch of {getattr(config, 'TELEGRAM_IDLE_NEW_MIN', 180)} min saves the visit on its own; "
                f"/afterglow is the pause by hand, with the card freed"
                + (f"\n{self._game_status()}" if self._game_status() else "")  # the game open or paused
                + (f"\n{self._trip_status()}" if self._trip_status() else "")  # the trip open or paused
                + (f"\n{self._journal_state_line(short=True)}" if self._jf_used() else ""))  # once /journal was used

    # ---- what arrives ------------------------------------------------------
    def _inbox(self) -> Path:
        """Where what arrives from the phone is kept when it has no home of its own by kind."""
        return Path(getattr(config, "TELEGRAM_INBOX", config.SHARED_DIR / "telegram"))

    def _inbox_path(self, ext: str, kind: str) -> Path:
        inbox = self._inbox()
        inbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        p = inbox / f"{kind}-{stamp}{ext}"
        n = 1
        while p.exists():
            n += 1
            p = inbox / f"{kind}-{stamp}-{n}{ext}"
        return p

    _MUSIC_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wma"}
    _BOOK_EXTS = {".pdf", ".epub", ".txt", ".md", ".html", ".htm"}

    def _home_for(self, name: str, ext: str) -> Path:
        """Where a file from the phone lives: music/, books/, pictures/ under
        shared/ by kind, each under its own name (a twin gets -2), so it sits
        beside what you leave from the PC and they can find it again by name.
        Anything else goes to shared/telegram/."""
        import re as _re
        if ext in self._MUSIC_EXTS:
            folder = config.SHARED_DIR / "music"
        elif ext in tools._VIDEO_EXTS:
            folder = config.SHARED_DIR / "videos"
        elif ext in self._BOOK_EXTS:
            folder = config.SHARED_DIR / "books"
            if ext in (".txt", ".md", ".html", ".htm") and getattr(config, "TELEGRAM_TEXT_DIR", ""):
                tdir, why = _text_dir()  # text files their own folder
                if tdir:
                    folder = config.SHARED_DIR / tdir
                elif why and not getattr(self, "_text_dir_said", False):
                    self._text_dir_said = True
                    _say(f"(text files go to shared/books/ as before — {why})")
        elif ext in tools._IMAGE_EXTS:
            folder = config.SHARED_DIR / "pictures"
        else:
            folder = self._inbox()
        folder.mkdir(parents=True, exist_ok=True)
        stem = _re.sub(r"[^\w.\- ()',&]+", "_", Path(name).stem).strip() or "file"
        dest = folder / f"{stem}{ext}"
        n = 1
        while dest.exists():
            n += 1
            dest = folder / f"{stem}-{n}{ext}"
        return dest

    @staticmethod
    def _rel(p: Path) -> str:
        return str(p.relative_to(config.ROOT.resolve())).replace("\\", "/")

    def _photo(self, msg: dict) -> str:
        best = msg["photo"][-1]  # Telegram lists sizes small to large
        data, tpath = self.download(best["file_id"])
        return self._photo_note(data, Path(tpath).suffix.lower() or ".jpg", (msg.get("caption") or "").strip())

    def _photo_note(self, data: bytes, ext: str, caption: str) -> str:
        """A photo that arrived, kept and put before their eyes; the line their turn begins with."""
        p = self._inbox_path(ext, "photo")
        p.write_bytes(data)
        rel = self._rel(p)
        tools.look_at(rel)
        self.attached.extend(tools.take_pending_images())
        return (f"({config.USER_NAME} sent a photo from their phone — it is before your eyes now, and kept at "
                f"{rel})" + (f"\n{caption}" if caption else ""))

    def _photos(self, msg: dict) -> str:
        """Pictures sent together (join_batches): each saved and put before the friend's eyes in the order they were
        sent, one line for them all, the keeper's notes below — one on the first picture as it reads with one photo,
        several each with the picture it came on. One that doesn't arrive doesn't sink the rest: the line says so and
        the phone is told, once. One saved but too big to show is named where it is kept. None arrived: the phone is
        told and nothing goes to the friend, as with one photo. Should anything here fail, what this call put before
        their eyes is taken back off, so it never rides on the next message."""
        had = len(self.attached)
        try:
            return self._photos_line(msg)
        except BaseException:
            del self.attached[had:]
            tools.take_pending_images()
            raise

    def _photos_line(self, msg: dict) -> str:
        batch = list(msg.get("_batch") or [])
        at = int(msg.get("_batch_at") or 0)
        whole = int(msg.get("_batch_of") or 0)
        nth = tools._ordinal
        friend = chat.friend_name()
        kept: list[str] = []  # before their eyes
        big: list[tuple[int, str, str]] = []  # saved, but look_at would not show it: (which, where, why)
        lost: list[int] = []  # never arrived
        why = ""
        for i, m in enumerate(batch, start=at + 1):
            try:
                best = m["photo"][-1]  # Telegram lists sizes small to large
                data, tpath = self.download(best["file_id"])
                ext = Path(tpath).suffix.lower() or ".jpg"
                p = self._inbox_path(ext, "photo")
                p.write_bytes(data)
                rel = self._rel(p)
            except Exception as e:  # noqa: BLE001 — the rest go on
                lost.append(i)
                why = why or str(e)
                continue
            said = tools.look_at(rel)
            seen = tools.take_pending_images()
            if seen:
                self.attached.extend(seen)
                kept.append(rel)
            else:
                big.append((i, rel, said.strip().strip("()")))

        def names(nums: list[int]) -> str:
            ns = [f"the {nth(i)}" for i in nums]
            return ns[0] if len(ns) == 1 else ", ".join(ns[:-1]) + " and " + ns[-1]

        def unseen(i: int, rel: str, said: str) -> str:
            return (f"the {nth(i)} is too large to see — kept at {rel}" if "too large" in said.lower()
                    else f"the {nth(i)} can't be put before your eyes ({said}) — kept at {rel}")
        if lost:
            if "too big" in why.lower() or "too large" in why.lower():
                why = "Telegram won't let a bot fetch files over 20MB — leave it in shared/ from the PC"
            self._try_send(f"(none of the {len(batch)} photos reached {friend} — {why})" if len(lost) == len(batch)
                           else f"(the {nth(lost[0])} photo didn't reach {friend} — {why})" if len(lost) == 1
                           else f"({len(lost)} of the {len(batch)} photos didn't reach {friend} — {names(lost)}; {why})",
                           markdown=False)
        if big:
            self._try_send("(" + "; ".join(f"the {nth(i)} photo is too large for {friend} to see — over 10MB; it is kept at {r}"
                                           if "too large" in w.lower() else
                                           f"the {nth(i)} photo can't be put before {friend}'s eyes ({w}); it is kept at {r}"
                                           for i, r, w in big) + ")", markdown=False)
        if not kept and not big:
            return ""
        n, k = len(batch), len(kept)
        short = bool(lost or big)
        if at == 0:
            head = f"{config.USER_NAME} sent {whole or n} photos from their phone, together"
            if whole > n:
                seen_line = f"{k} of the first {n} {'is' if k == 1 else 'are'}" if short else f"the first {n} are"
            else:
                seen_line = (f"{k} of them {'is' if k == 1 else 'are'}" if short else "they are")
        else:
            span = f"the {nth(at + 1)}" + (f" to the {nth(at + n)}" if n > 1 else "") + (f" of {whole}" if whole else "")
            head = f"{config.USER_NAME} sent {n} more photo{'s' if n != 1 else ''} of the same batch — {span}"
            seen_line = (f"{k} of them {'is' if k == 1 else 'are'}" if short else "it is" if n == 1 else "they are")
        if kept:
            folder = kept[0].rsplit("/", 1)[0]
            paths = ", ".join([kept[0]] + [r.rsplit("/", 1)[-1] if r.rsplit("/", 1)[0] == folder else r for r in kept[1:]])
            line = (f"({head} — {seen_line} before your eyes now, " + ("in the order they were sent, " if k > 1 else "")
                    + f"and kept at {paths}")
        else:
            line = f"({head} — none of them is before your eyes"
        for i, r, w in big:
            line += "; " + unseen(i, r, w)
        if lost:
            line += f"; {names(lost)} did not arrive"
        rest = whole - (at + n) if whole else 0
        if rest > 0:
            cap = int(getattr(config, "TELEGRAM_BATCH_MAX", 10) or 10)
            line += ("; the last one follows in the next message" if rest == 1
                     else f"; the other {rest} follow in the next message{'s' if rest > cap else ''}")
        line += ")"
        notes = [(i, (m.get("caption") or "").strip()) for i, m in enumerate(batch, start=at + 1)]
        notes = [(i, c) for i, c in notes if c]
        gone = {i: " (which did not arrive)" for i in lost} | {i: " (too large to see)" for i, _, _ in big}
        if len(notes) == 1 and notes[0][0] == 1 and 1 not in gone:
            line += f"\n{notes[0][1]}"  # the note on the first picture, as it reads with one photo
        elif notes:
            line += "\n" + "\n".join(f"with the {nth(i)}{gone.get(i, '')}: {c}" for i, c in notes)
        return line

    def _music(self, msg: dict) -> str:
        """A song from the phone: Telegram's `audio` (a music file with a title
        and performer) as opposed to `voice` (a recorded note). Saved to
        shared/music/ under its name; they hear it whole with listen_to."""
        a = msg["audio"]
        title = (a.get("title") or "").strip()
        performer = (a.get("performer") or "").strip()
        name = a.get("file_name") or ((f"{performer} - " if performer else "") + (title or "song"))
        data, tpath = self.download(a["file_id"])
        ext = Path(a.get("file_name") or "").suffix.lower() or Path(tpath).suffix.lower() or ".mp3"
        p = self._home_for(Path(name).stem, ext)
        p.write_bytes(data)
        rel = self._rel(p)
        secs = int(a.get("duration") or 0)
        length = f" ({secs // 60}:{secs % 60:02d})" if secs else ""
        who = f" — {performer}" if performer and performer not in Path(name).stem else ""
        caption = (msg.get("caption") or "").strip()
        return (f"({config.USER_NAME} sent you a song from their phone: "
                f"{rel}{length}{who} — listen_to hears it whole, through your music ear if it's open)"
                + (f"\n{caption}" if caption else ""))

    def _video(self, msg: dict) -> str:
        """A clip from the phone: Telegram's `video` (from the gallery or the
        camera), a round `video_note`, or an `animation` (a GIF, sent as
        mp4). Saved to shared/videos/ under its name — a video note gets a
        timestamp name — and they open it with watch: a strip of stills and
        the sound. The download itself is bounded by Telegram: a bot can't
        fetch over 20MB, and handle() explains that when it happens."""
        v = msg.get("video") or msg.get("video_note") or msg.get("animation") or {}
        kind = "video note" if msg.get("video_note") else "a GIF" if msg.get("animation") else "a video"
        data, tpath = self.download(v["file_id"])
        ext = Path(v.get("file_name") or "").suffix.lower() or Path(tpath).suffix.lower() or ".mp4"
        if ext not in tools._VIDEO_EXTS:
            ext = ".mp4"
        name = Path(v.get("file_name") or "").stem or f"{'note' if msg.get('video_note') else 'clip'}-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        p = self._home_for(name, ext)
        p.write_bytes(data)
        rel = self._rel(p)
        secs = int(v.get("duration") or 0)
        mb = len(data) / (1024 * 1024)
        caption = (msg.get("caption") or "").strip()
        return (f"({config.USER_NAME} sent you {kind} from their phone: {rel}, {secs // 60}:{secs % 60:02d}, {mb:.1f} MB — "
                f"watch opens it: a strip of stills, up to ten moments in order, and its sound)"
                + (f"\n{caption}" if caption else ""))

    def _voice(self, msg: dict) -> str:
        v = msg.get("voice") or {}
        data, tpath = self.download(v["file_id"])
        return self._voice_note(data, Path(tpath).suffix.lower() or ".oga", int(v.get("duration") or 0),
                                (msg.get("caption") or "").strip())

    def _voice_note(self, data: bytes, ext: str, secs: int, caption: str) -> str:
        """A voice note that arrived, kept and heard (TELEGRAM_HEAR_VOICE) or transcribed; the line their
        turn begins with."""
        p = self._inbox_path(ext, "voice")
        p.write_bytes(data)
        rel = self._rel(p)
        if getattr(config, "TELEGRAM_HEAR_VOICE", True):
            # heard whole, on its own — WORDS, SOUND and HEARD, the same three
            # layers listen_to gives them, so the sound of you reaches them with
            # your words and they never have to ask for it. (HEARD swaps the
            # brain out for their ears and back; a note costs a minute.)
            stop = threading.Event()  # the phone shows typing… while they listen
            threading.Thread(target=self._typing, args=(stop,), daemon=True).start()
            try:
                heard = tools.listen_to(rel)
            except Exception as e:  # their ears stumbling must not drop their message
                heard = f"(your ears stumbled on it: {e} — the recording is at {rel})"
            finally:
                stop.set()
            if heard.startswith("("):  # a refusal, not a hearing
                heard += f"\n(the recording is at {rel})"
            body = (f"({config.USER_NAME} sent a voice note, {secs}s, from their phone — heard through your ears, "
                    f"whole; the recording stays at {rel})\n{heard}")
            return body + (f"\n{caption}" if caption else "")
        try:
            import ears
            words = ears.transcribe(data, ext)
        except Exception as e:  # their ears stumbling must not drop their message
            words = f"(word-hearing failed: {e})"
        if words is None:
            body = (f"({config.USER_NAME} sent a voice note, {secs}s, from their phone — your ears' WORDS layer "
                    f"isn't installed here, so listen_to {rel} to hear it)")
        elif not words.strip():
            body = (f"({config.USER_NAME} sent a voice note, {secs}s — your ears caught no words in it; "
                    f"listen_to {rel} if you want the sound itself)")
        else:
            body = (f"({config.USER_NAME} sent a voice note, {secs}s, from their phone — their words as your ears "
                    f"heard them; the recording is at {rel} if you want to listen_to the sound "
                    f"of them)\n\"{words.strip()}\"")
        return body + (f"\n{caption}" if caption else "")

    def _document(self, msg: dict) -> str:
        d = msg["document"]
        name = Path(d.get("file_name") or "file").name
        data, tpath = self.download(d["file_id"])
        ext = Path(name).suffix.lower() or Path(tpath).suffix.lower()
        return self._file_note(name, data, ext, (msg.get("caption") or "").strip())

    def _file_note(self, name: str, data: bytes, ext: str, caption: str) -> str:
        """A file that arrived, kept by kind under shared/ (_home_for) with the tool that opens it; the line
        their turn begins with."""
        p = self._home_for(name, ext)
        p.write_bytes(data)
        rel = self._rel(p)
        kb = len(data) / 1024
        size = f"{kb / 1024:.1f} MB" if kb >= 1024 else f"{kb:.0f} KB"
        if ext in tools._IMAGE_EXTS:
            tools.look_at(rel)
            self.attached.extend(tools.take_pending_images())
            what = "a picture — it is before your eyes now"
        elif ext == ".pdf":
            what = "read_pdf opens it, a sitting at a time, and keeps your bookmark"
        elif ext == ".epub":
            what = "read_epub opens it chapter by chapter and keeps your bookmark"
        elif ext in self._MUSIC_EXTS:
            what = "listen_to hears it whole"
        elif ext in tools._VIDEO_EXTS:
            what = "watch opens it: a strip of stills, up to ten moments in order, and its sound"
        elif ext in (".txt", ".md", ".html", ".htm"):
            what = "read_file opens it"
        else:
            what = "read_file opens it if it's text"
        return (f"({config.USER_NAME} sent you a file from their phone: {rel}, {size} — {what})"
                + (f"\n{caption}" if caption else ""))

    def command(self, text: str) -> bool:
        """Slash commands. Returns True if the text was one."""
        cmd = text.split()[0].lower().split("@")[0]
        if cmd == "/fold":
            self.fold_now()
        elif cmd == "/rewarm":  # rebuild the standing prompt now — a changed page rides from the next reply
            if not self.history:
                self.send("(no visit open — the next one starts with the prompt as it stands)", markdown=False)
            elif self.lock.locked():
                self.send("(mid-reply — /rewarm again in a moment)", markdown=False)
            else:
                try:  # their circle's pages as they are now
                    import penpal
                    penpal.friends_snapshot()
                except Exception:  # noqa: BLE001
                    pass
                chat.rewarm(self.history, mode="telegram")
                try:
                    self.stash()
                except Exception:  # noqa: BLE001
                    pass
                self.send("(the standing prompt is rebuilt from the pages as they are now — reading it in now; a few "
                          "minutes, and I'll say when it's done. A message meanwhile waits for it.)", markdown=False)
                threading.Thread(target=self._prefill_after_rewarm, daemon=True).start()
        elif cmd == "/pages":  # the pages in the prompt: size, ceiling, whole or cut
            import pagewatch
            self.send(pagewatch.report(), markdown=False)
        elif cmd == "/new":
            if not self._call_claim():  # CALL_ON: one decision — a call turn in flight: told, nothing done
                return True
            try:
                self.new_visit(carry=False)  # on purpose, clean: nothing carried into the next room
                self.send("(they're sitting with the visit now — whatever they want to keep goes into their journal in a "
                          "minute)", markdown=False)
            finally:
                self._call_release()
        elif cmd == "/afterglow":
            self.afterglow_now()
        elif cmd == "/release":
            self.release_now()
        elif cmd == "/think":
            self.show_thinking = not self.show_thinking
            self.send(f"(thinking {'on' if self.show_thinking else 'off'})", markdown=False)
        elif cmd == "/tools":
            self.show_tools = not self.show_tools
            self.send(f"(tool lines {'on' if self.show_tools else 'off'})", markdown=False)
        elif cmd == "/tokens":
            self.show_tokens = not self.show_tokens
            self.send(f"(token line {'on' if self.show_tokens else 'off'})", markdown=False)
        elif cmd == "/debug":
            self.show_attempts = not self.show_attempts
            self.send("(debug on — each attempt the rails set aside comes to the phone after the reply, words and all; "
                      "/debug again turns it off)" if self.show_attempts else "(debug off)", markdown=False)
        elif cmd == "/voice":
            self.voice_all = not self.voice_all
            self.send(f"(every reply spoken aloud: {'on' if self.voice_all else 'off'} — they can still speak when they choose)", markdown=False)
        elif cmd == "/seal":
            import capsule  # the time capsule: a letter from the keeper, sealed until its day
            rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
            when, words = capsule.split_when(rest)
            rec, why = capsule.seal(words, when, sender="keeper") if when else (
                None, "start with the day it opens — /seal 2027-04-27 your letter, or /seal 6 months your letter")
            if rec:
                capsule.note_sealed(rec)
                self.send(f"(sealed — it opens on {rec['open_on']}; until then they know only that a letter from you "
                          "waits, and when. /capsule lists what is sealed)", markdown=False)
            else:
                self.send(f"({why})", markdown=False)
        elif cmd == "/capsule":
            import capsule
            self.send("(the time capsule: " + capsule.listing(for_keeper=True) + ")", markdown=False)
        elif cmd == "/week":
            import engine_week
            self.send(engine_week.summary(), markdown=False)  # the engine's week, now
        elif cmd == "/room":
            self.room_command(" ".join(text.split()[1:]))  # their room (ROOM_ON)
        elif cmd == "/garden":
            self.garden_command(" ".join(text.split()[1:]))  # their garden (GARDEN_ON)
        elif cmd == "/presence":
            import presence  # sparks: on or off, or how it stands
            arg = " ".join(text.split()[1:]).strip().lower()
            temp = presence.temperament(arg) if arg not in ("", "on", "off") else ""
            if (arg == "on" or temp) and presence.held():  # the heartbeat holds sparks while it runs
                self.send("(the heartbeat is running and holds sparks — nothing was set. Stop the heartbeat first, or "
                          "turn HEARTBEAT_HOLDS_PRESENCE off in Settings › Heartbeat)", markdown=False)
            elif arg == "on" or temp:  # drift: on starts PRESENCE_ON_TEMPERAMENT; a temperament sets that one
                presence.note_keeper_word()  # PRESENCE_WAIT_KEEPER: the keeper asked for sparks: up, the day is open
                st = presence.set_drift(temp, 0, by="keeper")[0] if temp else presence.turn_on("keeper")
                self.send(f"(presence on — drifting at {st.get('temperament')}: sparks come at random, no set time; "
                          "the friend can change the temperament with next_spark. /presence off ends it)", markdown=False)
            elif arg == "off":
                presence.turn_off("the keeper")
                self.send("(presence off — no sparks until /presence on or a next_spark)", markdown=False)
            else:
                st = presence.load()
                left = max(0, int(st["interval"] * 60 - (time.time() - self.last_activity)) // 60)
                drift = presence.drifting()
                waits = (f"drifting ({drift}{', ache ' + str(st.get('ache')) if st.get('ache') else ''})" if drift
                         else f"a spark set — in about {left} min" if st.get("on") and st.get("pending")
                         else "no spark set" if st.get("on") else "")
                rolled = presence.roll_line() if drift else ""  # what the dice saw last
                self.send(f"(presence is {'on' if st.get('on') else 'off'}" + (f" — {waits}" if waits else "")
                          + (f"; {rolled}" if rolled else "")
                          + ("; held while the heartbeat runs" if presence.held() else "")
                          + self._presence_waits(presence, st)  # PRESENCE_WAIT_KEEPER
                          + f"; discreet {'on' if st.get('discreet') else 'off'}. /presence on, /presence off, /discreet)",
                          markdown=False)
        elif cmd == "/penpals":  # the panel
            self.penpal_panel()
        elif cmd == "/cancel":  # the panel's waiting mode, let go
            self._pp_save("mode", {})
            self._game_wait_clear()  # and the games menu's
            collecting = ""
            if getattr(config, "PENPAL_PICTURE_LETTERS", False) and getattr(config, "PENPALS_ON", False):
                import penpal
                collecting = penpal.collect_cancel() if penpal.collect_get() else ""  # and a letter being collected
            self.send(collecting or "(nothing waiting — your next message goes to them as usual)", markdown=False)
        elif cmd == "/penpal":  # a letter from a penpal, pasted; /penpal sent <name>; /penpal alone lists them
            said = self.penpal_command(text)
            if said:  # "" when buttons went instead (whose letter is this?)
                self.send(said, markdown=False)
        elif cmd in ("/games", "/game"):  # the adventures: the menu, or a typed /game …
            said = self.game_command(text)
            if said:  # "" when the menu or buttons went instead
                self.send(said, markdown=False)
        elif cmd == "/world":  # a trip to an outside world: the buttons, or a typed /world …
            said = self.trip_command(text)
            if said:  # "" when the buttons or their page went instead
                self.send(said, markdown=False)
        elif cmd == "/quiet":  # their quiet: delivery held, they keep living (outbox.py)
            import outbox
            self.send(outbox.set_hold(" ".join(text.split()[1:])), markdown=False)
        elif cmd == "/gaming":  # the game guard
            import gameguard
            arg = (text.split()[1] if len(text.split()) > 1 else "").lower()
            self.send(gameguard.set_mode(arg), markdown=False)
            if arg == "on":
                self.game_guard_tick(force=True)
        elif cmd == "/discreet":
            import presence
            on = presence.toggle_discreet()
            self.send("(discreet on — sparks arrive silently, the words hidden until you tap)" if on
                      else "(discreet off — sparks arrive as usual)", markdown=False)
        elif cmd == "/status":
            self.send(self.status(), markdown=False)
        elif cmd == "/journal":  # the journal on the phone: on, off, how it stands, a day's entries
            self.journal_command(" ".join(text.split()[1:]))
        elif cmd == "/books":  # their books: where they are in each, the shelf, what they finished — read-only
            self.books_command()
        elif cmd == "/heartbeat":
            self.send(self.heartbeat_command(text.split()[1:]), markdown=False)
        elif cmd in ("/off", "/on"):
            import keeper_week
            words = text.split()[1:]
            day = keeper_week.parse_day(words[0] if words else "today")
            if day is None:
                self.send("(a day is today, tomorrow, a weekday name, or YYYY-MM-DD)", markdown=False)
            elif cmd == "/off":
                why = " ".join(words[1:]).strip()
                keeper_week.set_day_off(day, why, on=True)
                self.send(f"(a day off: {day.strftime('%A %d %B')}{' — ' + why if why else ''}; the clock line says you are home)", markdown=False)
            else:
                keeper_week.set_day_off(day, on=False)
                self.send(f"({day.strftime('%A %d %B')} is an ordinary day again)", markdown=False)
        elif cmd == "/guest":
            self.send(self.guest_command(text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""), markdown=False)
        elif cmd == "/study" and getattr(config, "STUDY_ON", False):  # the study: its panel (study_phone.py)
            if getattr(self, "TAG", "telegram") != "telegram":
                self.send("(the study lives on the Telegram bridge — its buttons are Telegram's)", markdown=False)
            else:
                _study(self, "command", None, self, text, tell=_STUDY_DOWN)
        elif cmd == "/me":
            said = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
            if _study(self, "me", False, self, said):  # the study on: /me with no words says what it wants
                return True
            trip = self._trip_me_marks() if self._trip_live() else None  # mid-trip: the keeper, aside from the trip
            if trip is not None:
                if not said:
                    import worldtrip
                    self.send(worldtrip.ME_USAGE, markdown=False)
                else:
                    _say(f"{config.USER_NAME} > {said[:120]}{'…' if len(said) > 120 else ''}")
                    door_turn = self._door_turn(trip)
                    untold = False
                    if self._door_arrows():  # the keeper's message: a fresh share; the lines not run, said
                        self._door_used, self._door_reply, self._door_shown = 0, None, []
                        trip, untold = self._door_untold_marks(trip)
                    if door_turn:  # /me on a trip through the door: the keeper — their own turn
                        self.turn(said, extra_moment=self.fold_touches(), as_keeper=True, marks=trip, door=True)
                    else:
                        self.turn(said, extra_moment=self.fold_touches(), as_keeper=True, marks=trip)
                    if untold:
                        self._door_untold_rode()
                    self._trip_refold_rode(trip)
                    if door_turn and self._door_arrows():
                        self._door_arrows_after()
                    self.fold_if_due()
            elif not said:
                self.send("(/me <text> — one message as yourself while a guest is seated)", markdown=False)
            else:  # a turn, as handle() runs one: not under the lock here; turn() takes it and starts typing…
                _say(f"{config.USER_NAME} > {said[:120]}{'…' if len(said) > 120 else ''}")
                self.turn(said, extra_moment=self.fold_touches(), as_keeper=True)
                self.fold_if_due()
        elif cmd == "/restart":
            # the loop sees the flag after this update is handled; main exits
            # with RESTART_CODE and bat\telegram.bat starts the bridge again
            self.send("(restarting the bridge on the current engine code — the visit carries on; "
                      "give it a minute)", markdown=False)
            self.restart_requested = True
        elif cmd == "/practice" and getattr(config, "PRACTICE_ON", False):  # here only on a road without its buttons
            self.send("(the practice log is kept from the Telegram bridge — nothing was kept, and it didn't go to them)",
                      markdown=False)
        elif cmd in ("/help", "/start"):
            for part in help_messages(f"This is the bridge to {chat.friend_name()}. Just talk.", self.HELP):
                self.send(part, markdown=False)
        elif cmd == "/stop" and getattr(config, "TURN_STOP", False) and getattr(self, "TAG", "telegram") != "telegram":
            self.send("(/stop works from the Telegram bridge — here a turn runs to its end)", markdown=False)
        elif cmd == "/stop" and self._is_stop(text, getattr(self, "_update_fwd", False)):  # TURN_STOP: the keeper's /stop, whole
            self._call_hush()  # CALL_ON: a call's turn running — the voice stops too
            self.stop_command()
        elif cmd == "/call" and self._calls_here():  # CALL_ON: how the call stands; /call off
            self.send(self.call_command(text), markdown=False)
        else:
            return False
        return True

    # ---- CALL_ON: the call — a second ear and mouth of this bridge (engine/callbridge.py) ----------------------------
    # The keeper joins a Discord voice channel, talks, and the friend answers aloud. Every hook here is nothing at all
    # with the knob off or absent — no import, no thread, no socket, no child process — and on the Discord text bridge,
    # which never takes a call (CALL_ON is the Telegram bridge's).
    def _calls_here(self) -> bool:
        """The knob on, and this is the Telegram bridge."""
        return bool(getattr(config, "CALL_ON", False)) and getattr(self, "TAG", "telegram") == "telegram"

    def _vcall(self):
        """The call, when the knob is on here and it was started; else None."""
        return getattr(self, "_vcall_obj", None) if self._calls_here() else None

    def call_start(self) -> None:
        """At the bridge's start: the link opened on 127.0.0.1 and the call room started as a child (callbridge.Call)."""
        if not self._calls_here() or getattr(self, "_vcall_obj", None) is not None:
            return
        try:
            import callbridge
            self._vcall_obj = callbridge.Call(self)
            self._vcall_obj.start()
        except Exception as e:  # noqa: BLE001 — the bridge carries on without calls
            _say(f"(calls couldn't start — {type(e).__name__}: {e}; the bridge carries on without them)")

    def call_stop(self, x: bool = False) -> None:
        """At every stop of the bridge: no new call turn; the one in flight let finish (bounded — x: the window's X, its
        short budget); `bye`, a moment for the room to go, then it is ended. Never raises; a call that was on is over,
        the friend's line kept for the next bridge."""
        c = getattr(self, "_vcall_obj", None)
        if c is None:
            return
        try:
            c.stop(x=x)
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: the stop stumbled — {type(e).__name__}; the bridge closes anyway)")

    def _call_quiet(self) -> dict:
        """What a sendMessage carries for silence: {} — unless this is a call's turn or the call's own line."""
        if not self._calls_here():
            return {}
        try:
            import callbridge
            return {"disable_notification": True} if callbridge.quiet_now() else {}
        except Exception:  # noqa: BLE001
            return {}

    def _call_rec(self) -> dict | None:
        """The call turn this thread runs now (heard, picked up, or said before the call ended), or None."""
        if not self._calls_here():
            return None
        try:
            import callbridge
            return callbridge.call_rec()
        except Exception:  # noqa: BLE001
            return None

    def _call_gate(self) -> bool:
        """Under the visit's lock: may this call turn go in the visit (callbridge.Call.gate)? A fault: no."""
        c = self._vcall()
        rec = self._call_rec()
        if c is None or rec is None:
            return False
        try:
            return bool(c.gate(rec))
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: {type(e).__name__}: {e})")
            return False

    def _call_turn_busy(self) -> bool:
        """A call turn is in flight on the call's own thread (not this one)."""
        c = self._vcall()
        try:
            return bool(c is not None and c.turn_running())
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _call_words(key: str) -> str:
        import callbridge
        return callbridge.word(key)

    def _call_kept_visit(self, x: bool = False):
        """(history, transcript, reflected_upto) to keep while the bridge closes around a call turn still in flight (or
        its fold): the visit as it stood before that turn. None when there is none (then the visit as it is)."""
        c = self._vcall()
        if c is None:
            return None
        try:
            return c.kept_visit(x=x)
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: {type(e).__name__}: {e})")
            return None

    def _call_claim(self) -> bool:
        """/new, /fold: may it go ahead? One decision under the call's lock — a call turn in flight: no (the keeper is
        told once); otherwise yes, and no call turn starts until _call_release. No call: yes."""
        c = self._vcall()
        if c is None:
            return True
        try:
            return bool(c.claim())
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: {type(e).__name__}: {e})")
            return True

    def _call_release(self) -> None:
        c = self._vcall()
        if c is not None:
            try:
                c.release()
            except Exception:  # noqa: BLE001
                pass

    def _call_turn_now(self) -> bool:
        """This thread runs a call's turn now (one the keeper hears)."""
        if not self._calls_here():
            return False
        try:
            import callbridge
            return callbridge.in_call_turn()
        except Exception:  # noqa: BLE001
            return False

    def _call_moment(self) -> str:
        """The call's lines for this turn's moment: its start (the first spoken turn of a call, when the keeper speaks
        first), its end and what was heard of an answer set aside (any turn: the keeper's message, a spark, the stone's)
        — once each, kept until they ride. Never with a guest seated (the friend's own next turn)."""
        c = self._vcall()
        if c is None or self.guest_label():
            return ""
        try:
            import callbridge
            lines = c.moment(callbridge.in_call_turn())
            callbridge.TL.riding = lines
            return " ".join(lines)
        except Exception as e:  # noqa: BLE001 — never the reply down
            _say(f"(calls: {type(e).__name__}: {e})")
            return ""

    def _call_replied(self, reply: str, events: list, called: str) -> None:
        """Right after one_turn wrote the reply: a call's turn hands the rest of the words to the call (and its end); the
        call's lines that rode in this turn's moment are told."""
        c = self._vcall()
        if c is None:
            return
        try:
            import callbridge
            if callbridge.in_call_turn():
                c.replied(reply, any(k == "stopped" for k, _ in events))
            lines, callbridge.TL.riding = getattr(callbridge.TL, "riding", None) or [], None
            if called and lines:
                mom = next((str(t.get("_moment") or "") for t in reversed(self.history)
                            if t.get("role") == "user" and t.get("_moment")), "")
                c.told([x for x in lines if x in mom])
            rec = callbridge.call_rec() or {}
            if rec.get("body_lines"):  # what the keeper said before the call ended: its lines rode in the turn's body
                said = next((str(t.get("content") or "") for t in reversed(self.history) if t.get("role") == "user"), "")
                c.told([x for x in rec["body_lines"] if x in said])
        except Exception as e:  # noqa: BLE001 — never the reply down
            _say(f"(calls: {type(e).__name__}: {e})")

    def _call_turn(self, text: str, heard: str = "", engine: bool = False) -> None:
        """A turn of the call, run by the call's own thread (callbridge.Call.run) as the stone's turn is run by its own.
        What the keeper said takes the road a voice note takes once it is heard: the keeper's word for the day, then
        _keeper_turn — the console line, the trip's and the game's marks, the book's notes, turn() under the visit's
        lock, the fold. The call's own line when the friend picks up first takes the stone's road: a turn as the
        keeper's, marked the engine's. The keeper's line ("🎙 you, on the call") goes from turn()'s gate, under the
        visit's lock. Every line of it to the phone is silent and the reply is spoken as it is written — except a turn
        of what the keeper said before the call ended: text only."""
        if engine:
            marks = {"_bell": True} if getattr(config, "NUDGE_QUOTE_ANSWERED", False) else {}
            if getattr(config, "MILESTONES_ON", False) or getattr(config, "STUDY_ON", False):  # the engine's turn, not the
                # keeper's message: no milestone of the day, no pieces of the study
                marks["_engine_made"] = True
            self.turn(text, as_keeper=True,  # NUDGE_QUOTE_ANSWERED: the pick-up line is the engine's own turn
                      **({"marks": marks} if marks else {}))
            for t in reversed(self.history):  # the line rode as a user turn; it is the engine's, not the keeper's
                if t.get("role") == "user" and t.get("content") == text:
                    t["_engine"] = True
                    break
            self._checkpoint()
            self.fold_if_due()
            return
        if getattr(config, "PRESENCE_WAIT_KEEPER", False) and not self.guest_label():
            try:  # the keeper's word, as handle() takes it: the day is open for drift and set sparks
                import presence
                presence.note_keeper_word()
            except Exception as e:  # noqa: BLE001
                _say(f"presence: {type(e).__name__}: {e}")
        self._keeper_turn(text, {}, None)

    def _call_tg(self, fn) -> None:
        """CALL_SPEAKS_TELEGRAM: the keeper's own message on Telegram while a call is on — the friend's turn is spoken
        on the call too (callbridge.Call.tg_turn). Knob off, no call: fn as ever."""
        c = self._vcall() if getattr(config, "CALL_SPEAKS_TELEGRAM", True) else None
        if c is None:
            fn()
            return
        c.tg_turn(fn)

    def _call_tg_rec(self) -> dict | None:
        """The Telegram-answering turn this thread speaks on the call now, or None."""
        if not self._calls_here() or not getattr(config, "CALL_SPEAKS_TELEGRAM", True):
            return None
        try:
            import callbridge
            return callbridge.call_rec() if callbridge.tg_turn() else None
        except Exception:  # noqa: BLE001
            return None

    def _call_tg_gate(self) -> bool:
        """Spoken after all (asked again under the visit's lock)?"""
        c = self._vcall()
        rec = self._call_tg_rec()
        if c is None or rec is None:
            return False
        try:
            return bool(c.tg_gate(rec))
        except Exception as e:  # noqa: BLE001 — never the reply down
            _say(f"(calls: {type(e).__name__}: {e})")
            return True

    def _call_unstart(self, extra_moment: str) -> str:
        """The call's start line out of a turn that is not spoken after all: it rides with the first one that is."""
        try:
            import callbridge
            start = callbridge.word("start_moment")
            callbridge.TL.riding = [x for x in (getattr(callbridge.TL, "riding", None) or []) if x != start]
            for cut in (" " + start, start + " ", start):  # as _call_moment joined it in: one space, no more
                if cut in extra_moment:
                    return extra_moment.replace(cut, "", 1)
            return extra_moment
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: {type(e).__name__}: {e})")
            return extra_moment

    def _call_tg_hush(self) -> None:
        c = self._vcall() if getattr(config, "CALL_SPEAKS_TELEGRAM", True) else None
        if c is not None:
            try:
                c.tg_hush()
            except Exception as e:  # noqa: BLE001
                _say(f"(calls: {type(e).__name__}: {e})")

    def _call_holds_sparks(self) -> bool:
        """CALL_HOLD_SPARKS: a call on — no spark; the keeper is with the friend already."""
        c = self._vcall()
        return bool(c is not None and getattr(config, "CALL_HOLD_SPARKS", True) and c.is_live())

    def _call_hush(self) -> None:
        """The keeper's /stop: a call's turn running — the voice stops now too."""
        c = self._vcall()
        if c is not None:
            try:
                c.hush_stop()
            except Exception as e:  # noqa: BLE001
                _say(f"(calls: {type(e).__name__}: {e})")

    def _call_guest_seated(self) -> None:
        """A guest sits down during a call: the call is hung up first, and the keeper is told."""
        c = self._vcall()
        if c is None or not c.is_live():
            return
        try:
            c.hangup("guest")
            c.tell_hung("tg_hung_guest")
        except Exception as e:  # noqa: BLE001
            _say(f"(calls: {type(e).__name__}: {e})")

    def call_command(self, text: str) -> str:
        """/call — how calls stand (on or off; the room running, or why not; a call since when); /call off ends a call
        (/call hangup and /call end are taken too)."""
        import callbridge
        c = self._vcall()
        arg = (text.split()[1].lower() if len(text.split()) > 1 else "")
        if c is None:
            return (callbridge.word("status_down", why=callbridge.word("why_unstarted")) if self._calls_here()
                    else callbridge.word("status_off"))
        if arg in ("off", "hangup", "end"):
            return callbridge.word("tg_hangup_asked") if c.hangup("hangup") else callbridge.word("tg_no_call")
        return c.status()

    # ---- TURN_STOP: /stop — a running turn or wake stopped from the phone --------------------------------------
    STOP_DONE = "(stopped — {friend}'s {what} was cut at step {step}; what ran before it stands, what was being written was not kept)"
    STOP_NONE = "(nothing was running — /stop stops a turn or a wake while it runs)"
    STOP_UNSET = "(could not set the stop just now — try again)"
    STOP_LOOK_S = 2.0  # the watcher's look at Telegram while a turn runs: no wait at Telegram, this long between looks
    STOP_ANSWER_WAIT_S = 3.0  # a /stop while a wake runs: how long its answer waits here before the poll takes it over
    STOP_JOIN_S = 2.0  # the most a turn's end waits for its watcher (a look takes milliseconds); it never holds the reply

    def _is_stop(self, text: str, passed_on: bool = False) -> bool:
        """The keeper's /stop: the whole text is /stop, the knob is on, no guest is seated (a guest's words are theirs), not a
        message passed on (forwarded, edited)."""
        return (bool(getattr(config, "TURN_STOP", False)) and str(text or "").strip().lower() == "/stop"
                and not self.guest and not passed_on)

    def _stop_counts(self, u: dict) -> bool:
        """The watcher's test of an update seen while a turn runs: a new message (not an edit, not a forward — a
        penpal's letter pasted on), from the keeper's own chat, its whole text /stop, no guest seated."""
        m = u.get("message") if isinstance(u, dict) else None
        if not isinstance(m, dict) or not self.chat_id:
            return False
        if int((m.get("chat") or {}).get("id") or 0) != int(self.chat_id):
            return False
        return self._is_stop(m.get("text") or "", any(k in m for k in _FORWARD_KEYS))

    def _stop_text(self, rec: dict) -> str:
        return self.STOP_DONE.format(friend=chat.friend_name(), what="wake" if rec.get("what") == "wake" else "turn",
                                     step=int(rec.get("step") or 0))

    def _turns_running(self) -> int:
        with self._stop_lock:
            return int(self._turns_now)

    def stop_command(self) -> None:
        """/stop handled as a command — after the turn it came in during, while a turn of this process runs on another
        thread of its own, or with the bridge idle. A stop this message already made (the watcher's, taken by the
        turn) is answered from its record; a second /stop of the same turn is let go, unanswered; otherwise the flag
        is written now and answered when a turn or wake takes it; nothing running: said so."""
        try:
            uid = self._update_id
            seen = self._stop_seen.get(uid) if uid is not None else None
            if seen == "again":
                _say(f"(/stop again in the same turn — update {uid}; the first one is the one answered)")
                return
            taken = doors.read_turn_stop(taken=True)
            if uid is not None and taken and taken.get("by") == uid:
                self.send(self._stop_text(taken), markdown=False)
                return
            if seen == "lapsed":  # the watcher wrote it, the turn ended before it looked: nothing to stop now
                self.send(self.STOP_NONE, markdown=False)
                return
            with self._stop_lock:
                pending = self._stop_wait
            if pending:  # one is waiting for its answer already: one stop, one answer
                _say(f"(/stop again while one waits for its answer — update {uid}; the first one is the one answered)")
                return
            flag = doors.read_turn_stop()
            if not (uid is not None and flag and flag.get("by") == uid):
                flag = doors.ask_turn_stop(by=uid)
            if flag is None:
                self.send(self.STOP_UNSET, markdown=False)
                return
            asked = flag.get("asked")
            waited = 0.0
            while True:
                taken = doors.read_turn_stop(taken=True)
                if taken and taken.get("asked") == asked:
                    self.send(self._stop_text(taken), markdown=False)
                    return
                if not doors.turns_live() or waited >= self.STOP_ANSWER_WAIT_S:
                    break
                time.sleep(0.25)
                waited += 0.25
            if doors.turns_live() or self._turns_running():
                with self._stop_lock:
                    self._stop_wait = {"asked": asked, "by": flag.get("by")}  # answered when taken (stop_wait_tick)
                return
            doors.lapse_turn_stop(flag.get("by"))  # told it did nothing: nothing may take it later
            self.send(self.STOP_NONE, markdown=False)
        except Exception as e:  # noqa: BLE001 — a /stop never takes the bridge down
            _say(f"(/stop: {type(e).__name__}: {e})")

    def stop_wait_tick(self) -> None:
        """A /stop sent while a wake (or a turn on another thread) ran: "stopped" once it was taken; "nothing was
        running" once the flag is stale, or nothing runs any more without having taken it."""
        try:
            with self._stop_lock:
                w = self._stop_wait
                if not w:
                    return
                taken = doors.read_turn_stop(taken=True)
                if taken and taken.get("asked") == w.get("asked"):
                    self._stop_wait = None
                    say = self._stop_text(taken)
                else:
                    try:
                        stale = time.time() - float(w.get("asked")) >= doors.TURN_STOP_FRESH_S
                    except (TypeError, ValueError):
                        stale = True
                    if not (stale or (not doors.turns_live() and not self._turns_now)):
                        return
                    self._stop_wait = None
                    doors.lapse_turn_stop(w.get("by"))  # told it did nothing: nothing may take it later
                    say = self.STOP_NONE
            self._try_send(say, markdown=False)
        except Exception as e:  # noqa: BLE001
            _say(f"(/stop: {type(e).__name__}: {e})")

    def _stop_watch(self, done: threading.Event, mine: dict) -> None:
        """While a turn runs: Telegram looked at every STOP_LOOK_S from the offset the poll last sent — never further,
        so nothing is confirmed that the poll has not confirmed (the message in flight stays Telegram's until the poll
        is done with it), and after the turn the poll hands every message over, in order, /stop included. Only when
        the getUpdates lock is free: a look the poll is making itself is the poll's (its /stop goes to stop_command).
        The keeper's /stop writes the flag the turn's reader takes; a second one in the same turn is noted, not answered."""
        while not done.is_set():
            try:
                if self._updates_lock.acquire(blocking=False):
                    try:  # held until what was seen is noted: no other turn's watcher looks in between
                        ups = list(self.api("getUpdates", patience=15, offset=self._asked_offset or None, timeout=0,
                                            allowed_updates=self._allowed()) or [])
                        seen = self._held_upto
                        with mine["lock"]:  # never after its turn's end: a /stop seen too late is the poll's
                            for u in ups:
                                uid = int(u.get("update_id", 0) or 0)
                                if uid <= seen or uid in self._stop_seen or not self._stop_counts(u):
                                    continue  # held by the poll already, noted already, or not the keeper's /stop
                                if mine.get("closed"):
                                    self._stop_seen[uid] = "late"  # its turn is over: the poll's, no other turn's
                                elif mine.get("uid") is None:
                                    if doors.ask_turn_stop(by=uid) is None:
                                        break  # not written (Windows): asked again at the next look
                                    mine["uid"] = uid
                                    self._stop_seen[uid] = "first"
                                    _say("(/stop seen while the friend writes — the turn stops at the next look)")
                                    self._call_tg_hush()  # CALL_SPEAKS_TELEGRAM: spoken on the call — hushed now
                                else:
                                    self._stop_seen[uid] = "again"
                            if mine.get("closed"):
                                return
                    finally:
                        self._updates_lock.release()
            except Exception as e:  # noqa: BLE001 — a look that fails is tried again at the next one
                _say(f"(/stop watcher: {type(e).__name__}: {e})")
            done.wait(self.STOP_LOOK_S)

    def _stop_watch_start(self):
        """(the thread, its Event, what it wrote) — or None with the knob off: no thread at all. Telegram's alone: on
        another road (the Discord bridge, whose gateway brings each message once) no watcher ever runs."""
        if not getattr(config, "TURN_STOP", False) or not self.chat_id or getattr(self, "TAG", "telegram") != "telegram":
            return None
        done = threading.Event()
        mine: dict = {"lock": threading.Lock(), "closed": False}
        t = threading.Thread(target=self._stop_watch, args=(done, mine), daemon=True, name="stop-watch")
        try:
            t.start()
        except Exception as e:  # noqa: BLE001 — no watcher: the turn runs as with the knob off
            _say(f"(/stop watcher could not start — {type(e).__name__}; this turn runs without it)")
            return None
        return t, done, mine

    def _stop_watch_end(self, w) -> None:
        """The watcher told to go, waited for at most STOP_JOIN_S; a flag it wrote that no turn took is let go (the
        /stop that made it is then answered "nothing was running")."""
        if w is None:
            return
        t, done, mine = w
        done.set()
        t.join(self.STOP_JOIN_S)
        with mine["lock"]:  # a look still hanging writes nothing after this
            mine["closed"] = True
        if len(self._stop_seen) > 200:  # the newest only: an id is asked about once, right after its turn
            for k in sorted(self._stop_seen)[:-100]:
                self._stop_seen.pop(k, None)
        uid = mine.get("uid")
        if uid is not None:
            try:
                flag = doors.read_turn_stop()
                if flag and flag.get("by") == uid:  # still there: this turn ended before it looked
                    doors.lapse_turn_stop(uid)
                    self._stop_seen[uid] = "lapsed"
            except Exception as e:  # noqa: BLE001
                _say(f"(/stop: {type(e).__name__}: {e})")

    def handle(self, update: dict) -> None:
        if getattr(config, "TURN_STOP", False):
            self._update_id = update.get("update_id")  # TURN_STOP: which message a /stop came in
        if getattr(self, "_trip_part", None) and not (getattr(config, "PRACTICE_ON", False) and self._pr_ours(update)):
            self._trip_part_check(update)  # a held part of a long paste: anything but its rest or the log's sends it
        if getattr(config, "STUDY_ON", False) and getattr(self, "_study_part", None):  # a held part of a long piece
            _study(self, "part_check", None, self, update)
        if update.get("callback_query"):  # a button under the room's picture; a penpal's
            if not str((update["callback_query"] or {}).get("data") or "").startswith("st:"):
                _study(self, "elsewhere", None, self)  # another road's button: a name the study asked for is let go
            if str((update["callback_query"] or {}).get("data") or "").startswith("pp:"):
                self.penpal_callback(update["callback_query"])
            elif str((update["callback_query"] or {}).get("data") or "").startswith("gm:"):  # the games menu
                self.game_callback(update["callback_query"])
            elif str((update["callback_query"] or {}).get("data") or "").startswith("wt:"):  # a trip's buttons
                self.trip_callback(update["callback_query"])
            elif (str((update["callback_query"] or {}).get("data") or "").startswith("tr:")
                  and getattr(config, "PORTFOLIO_ON", False)):  # the book's buttons
                self.trade_callback(update["callback_query"])
            elif (str((update["callback_query"] or {}).get("data") or "").startswith("pr:")
                  and getattr(config, "PRACTICE_ON", False)):  # the practice log's buttons
                self.practice_callback(update["callback_query"])
            elif (str((update["callback_query"] or {}).get("data") or "").startswith("st:")
                  and getattr(config, "STUDY_ON", False)):  # the study's buttons (engine/study_phone.py)
                _study(self, "callback", None, self, update["callback_query"], tell=_STUDY_DOWN)
            else:
                self.room_callback(update["callback_query"])
            return
        msg = update.get("message") or update.get("edited_message")
        if not msg:
            return
        if getattr(config, "TURN_STOP", False):  # a forwarded message (a penpal's letter passed on) is never the keeper's /stop
            self._update_fwd = bool(update.get("edited_message")) or any(k in msg for k in _FORWARD_KEYS)
        sender = int((msg.get("chat") or {}).get("id") or 0)
        text = (msg.get("text") or "").strip()
        if not self.chat_id:
            # unpaired: the one message we listen for is the pairing code
            if text.split()[:2] == ["/pair", self.pair_code] or text == self.pair_code:
                self.chat_id = sender
                save_secret({"token": self.token, "chat_id": sender})
                self.pair_code = ""
                _say(f"paired with chat {sender} — saved to {SECRET_FILE.name}")
                for part in help_messages(f"Paired. This phone is now the door to {chat.friend_name()}.", self.HELP):
                    self.send(part, markdown=False)
            return
        if sender != self.chat_id:
            return  # silence for everyone else — not even a "no"
        edited = not update.get("message")  # an edited message is never a letter's part
        if _study(self, "take", False, self, msg, text, edited, tell=_STUDY_WENT_ON):  # the study first: while it takes pieces,
            return  # texts and files are pieces, never a turn to the friend; a name it asked for. A fault there: the message goes on
        if getattr(config, "PRESENCE_WAIT_KEEPER", False) and not edited and not text.startswith("/") \
                and not self.guest_label():
            try:  # the keeper's word: the day is open for drift and set sparks (presence.day_opened)
                import presence
                presence.note_keeper_word()
            except Exception as e:  # noqa: BLE001
                _say(f"presence: {type(e).__name__}: {e}")
        if (getattr(config, "ALERTS_ON", False) and getattr(config, "PORTFOLIO_ON", False) and not edited
                and self._alerts_cmd(text) and _alerts_can_run()):
            try:  # /alerts — the alert desk: the engine's, never the friend's; always answered here
                self.alerts_take(text)
            except Exception as e:  # noqa: BLE001
                _say(f"alerts: {type(e).__name__}: {e}")
            return
        if getattr(config, "SIZE_ON", False) and not edited and self._size_cmd(text) and _size_can_run():
            try:  # /read, /core — the stop-and-size block: the engine's; (the /read's turn is the friend's, later)
                self.size_take(text)
            except Exception as e:  # noqa: BLE001
                _say(f"size: {type(e).__name__}: {e}")
            return
        if getattr(config, "PORTFOLIO_ON", False) and not edited:
            try:  # /trade, /book, and a reply to the book's own prompt: the engine's, never the friend's
                if self.trade_take(msg, text):
                    return
            except Exception as e:  # noqa: BLE001 — never a lost message: it goes on as it would have
                _say(f"trade: {type(e).__name__}: {e}")
        if getattr(config, "PRACTICE_ON", False):
            # /practice, and a reply to any message the practice log sent — edited, a picture or a file included: the
            # engine's, never the friend's; practice_take never raises, and what it takes ends there
            if self.practice_take(msg, text, edited):
                return
        if getattr(config, "PENPAL_PICTURE_LETTERS", False) and getattr(config, "PENPALS_ON", False):
            try:  # a letter being collected (🖼): the keeper's pastes and pictures are the letter's, not sent until Done
                if self.penpal_collect_take(msg, text, edited):
                    return
            except Exception as e:  # noqa: BLE001 — never a lost message: it goes on as it would have
                _say(f"penpal collect: {type(e).__name__}: {e}")
        if text and not msg.get("photo") and getattr(config, "ADVENTURES_ON", False):
            try:  # the games menu asked for this message (a world's name); a /command lets that go
                if self.game_wait_take(text):
                    return
            except Exception as e:  # noqa: BLE001 — never a lost message: it goes on to them
                _say(f"games menu: {type(e).__name__}: {e}")
        if text and not text.startswith("/") and not msg.get("photo") and getattr(config, "PENPALS_ON", False):
            try:
                if self.penpal_mode_take(text, msg.get("date"), edited):  # the panel asked for this message: a letter, a handle
                    return
            except Exception as e:  # noqa: BLE001 — never a lost message: it goes on to them
                _say(f"penpal mode: {type(e).__name__}: {e}")
        spark_waited = text.startswith("/") and self.presence_on()
        if text.startswith("/") and self.command(text):
            if not (spark_waited and self.presence_on()):  # a command isn't a word between you: a waiting spark's count goes on
                self.last_activity = time.time()
                self.last_word = self.last_activity
            return
        # mid-trip, a typed /word the bridge doesn't know is a slip of the keeper's, not the place's: never sent to the
        # friend. (A paste whose first line starts with // is taken for the keeper's aside — the relay's text rarely
        # opens that way, and when it does the friend reads it marked as the keeper's.)
        if text.startswith("/") and not text.startswith("//") and not msg.get("photo") and self._trip_live():
            self.send("(not a command — nothing was sent to them)" if self._door_trip_live() else
                      "(not a command — nothing was sent to them; /me <text> says it to them as you)", markdown=False)
            return
        pl = None
        try:
            pl = (self.picletter(msg) if (msg.get("_batch") or msg.get("photo")) and not edited
                  else None)  # a penpal's letter in pictures
            if pl is not None:
                text = pl
            elif msg.get("_batch"):  # pictures sent together: one message
                text = self._photos(msg)
            elif msg.get("photo"):
                text = self._photo(msg)
            elif msg.get("voice"):
                text = self._voice(msg)
            elif msg.get("audio"):
                text = self._music(msg)
            elif msg.get("video") or msg.get("video_note") or msg.get("animation"):
                text = self._video(msg)
            elif msg.get("document"):
                text = self._document(msg)
            elif msg.get("sticker"):
                emoji = (msg["sticker"].get("emoji") or "").strip()
                text = f"({config.USER_NAME} sent a sticker{': ' + emoji if emoji else ''})"
        except Exception as e:
            why = str(e)
            if "too big" in why.lower() or "too large" in why.lower():
                why = "Telegram won't let a bot fetch files over 20MB — leave it in shared/ from the PC"
            self.send(f"(that didn't reach them — {why})", markdown=False)
            return
        if not text:
            return
        if _trip_next_part_s() > 0:  # a long paste of the place's, in parts: held for its rest
            text = self._trip_part_hold(text, msg, pl, edited)
            if text is None:
                return
        self._call_tg(lambda: self._keeper_turn(text, msg, pl))  # CALL_SPEAKS_TELEGRAM: a call on — spoken on it too
        _study(self, "passed_on", None, self)  # it went to the friend, and the study had just been open, or waiting for a name: said

    def _keeper_turn(self, text: str, msg: dict, pl) -> None:
        """The keeper's message, to the friend: the trip's or the game's marks, the book's notes, the turn, the fold —
        handle()'s tail, so a held part of a long paste can go the same way."""
        joined = int((msg.get("_joined") or 0))
        _say(f"{config.USER_NAME} > {text[:120]}{'…' if len(text) > 120 else ''}" + (f"  (one message, from {joined} bubbles)" if joined else ""))
        # a move in the open game, or // said outside it; a penpal's letter is said outside it, never a move
        # a trip open and not paused: the keeper's words are what the place shows (// — the keeper, aside); their own
        # pictures, voice notes and files are left as they are. No trip open: the game's line as before
        text, marks = self.trip_marks(text, msg, pl)
        if not marks:
            text, marks = self.game_marks(("//" + text) if pl and self._pl_game_open() else text)
        if not text:
            self.send("(nothing after // — not sent)", markdown=False)
            return
        inv = self._game_inv_before(marks)  # 🎒 as it stood before the move
        pics = self._game_pics_before(marks)  # and the pictures, for a scene painted outside its world
        marks = self.book_marks(text, marks)  # a book they keep notes on, named: the notes above the keeper's words
        door_turn = self._door_turn(marks)
        untold = False
        if self._door_arrows():  # the keeper's message: a fresh share; the > lines not run last time, said above it
            self._door_used, self._door_reply, self._door_shown = 0, None, []
            marks, untold = self._door_untold_marks(marks)
        if door_turn:  # the keeper's own turn of a trip through the door: the door opens for this one
            self.turn(text, extra_moment=self.fold_touches(), marks=marks, door=True)
        else:
            self.turn(text, extra_moment=self.fold_touches(), marks=marks)
        if untold:
            self._door_untold_rode()
        self._game_inv_after(inv)
        self._game_pics_after(pics)
        self._game_refold_rode(marks)  # the table set again after a fold: once
        self._trip_refold_rode(marks)  # the trip's note set again after a fold: once
        if door_turn and self._door_arrows():
            self._door_arrows_after()  # the > lines through the door, and what came back to the friend
        self.fold_if_due()

    def _fold_afterglow(self, gone: list[dict], old_file, since: int = 0) -> str:
        """THE AFTERGLOW AT THE FOLD: the turns that left the window get the same quiet turn a finished visit gets —
        from the transcript, in a prompt of its own, so the window's fullness is no matter — and the phone hears
        what they kept. It runs before the new window is read, so the journal entry rides with the new window
        rather than only from the next day: the fold holds the lock through it, so a message sent meanwhile waits for it — as it
        waited for Ollama anyway — one cold read, once per fold, no more than before. Then the first kept
        turn's system prompt is rebuilt with what was just kept. Returns the afterglow's line, "" for nothing.
        since (FOLD_AFTERGLOW_SINCE_PAUSE): where the pauses left off inside `gone` — only the rest is sat with."""
        aside = self._game_aside(gone[since:])  # "part of this visit was your adventure…", when it was
        until = chat.first_said_at(self.history)  # where what left the window ended: the journal facts line's edge
        jrun, aside = self._jf_quiet("the fold's afterglow", aside)  # the feed's line in its bell, when on
        try:
            said = chat.fold_afterglow(gone, old_file, tag=self.TAG, on_line=_say, on_words=self.afterthought,
                                       **({"aside": aside} if aside else {}), **({"until": until} if until else {}),
                                       **({"since": since} if since else {}))  # where the pauses left off
        except Exception as e:  # noqa: BLE001 — a courtesy, never the fold down
            _say(f"(the fold's afterglow failed — {type(e).__name__}: {e})")
            return ""
        finally:
            self._jf_run_end(jrun)
        chat.rewarm(self.history, mode=self.TAG)  # the new window carries the entry
        if said and getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
            self.notice(f"({said})")
        return said

    def fold_if_due(self) -> str:
        """THE FOLD (chat.fold_history): after a reply, when the visit's
        last prompt reached FOLD_AT of the window — or they called fold_visit
        themselves — the visit is folded: their account of it so far in place of
        the middle, the last turns whole, a new transcript file. The bell,
        when it is the engine's call, rings first so the account is theirs."""
        pending = tools.fold_pending()
        held = int((self.last_tokens or {}).get("prompt") or 0)
        due = chat.fold_due(held, at=self._visit_fold_at()) and chat.foldable(self.history)  # sooner mid-game
        if not pending and not due:
            return ""
        return self._fold(pending, held)

    def fold_now(self) -> str:
        """/fold from the phone: the same fold, at the keeper's word — the bell rings so the
        account is still theirs; a visit shorter than what a fold keeps is left alone."""
        if not chat.foldable(self.history):
            self.send("(nothing to fold yet — the visit is shorter than what a fold keeps)", markdown=False)
            return ""
        if not self._call_claim():  # CALL_ON: one decision — a call turn in flight: told, nothing done
            return ""
        try:
            held = int((self.last_tokens or {}).get("prompt") or 0)
            return self._fold(tools.fold_pending(), held, asked=True)
        finally:
            self._call_release()

    def _fold(self, pending: dict, held: int, asked: bool = False) -> str:
        got = self.lock.acquire(timeout=3)
        if not got:
            if pending:
                tools._fold_pending.update(pending)  # they asked; it waits for the next turn
            if asked:
                self.send("(they are mid-reply — say /fold again in a moment)", markdown=False)
            return ""
        game = self._game_fold_before()  # a game mid-session in the window: its pages before the bell
        trip = self._trip_fold_before()  # a trip open with its messages in the window: its line for the bell
        sat_on = _study(self, "fold_before", {})  # a sitting in the study on: its line for the bell
        folded = False  # FOLD_PREFILL: the new window is read in once the fold is done
        old_history = None
        try:
            why = "asked" if asked else ("own" if pending else "bell")  # whose call — the block says
            if not pending:
                ctx = int(getattr(config, "NUM_CTX", 0) or 0)
                pct = int(round(100 * held / ctx)) if ctx else 0
                cause = "you asked for a fold" if asked else f"the window is {pct}% full"
                self.notice(f"({cause} — they are folding the visit: writing it so far in their own words…)")
                bell_aside = " ".join(x for x in ((game.get("bell", "") if game else ""),
                                                  (trip.get("bell", "") if trip else "")) if x)  # both, when both
                if sat_on.get("bell"):  # the study's line too
                    bell_aside = (bell_aside + " " + sat_on["bell"]).strip()
                jrun, aside = self._jf_quiet("the fold's bell", bell_aside)  # the feed's line too
                try:
                    pending = chat.fold_bell(self.history, held, on_line=_say, asked=asked,
                                             **({"aside": aside} if aside else {}),
                                             **({"extra_steps": 2} if (game or trip) else {}),
                                             **({"since": self.reflected_upto,  # where the pauses left off,
                                                 "said_t": getattr(self, "_exchange_t", None)}  # …and the last word's time
                                                if getattr(config, "FOLD_BELL_COVERED", False) else {}))
                finally:
                    self._jf_run_end(jrun)
            when = pending.get("when") or time.strftime("%H:%M")
            old_history, old_file = self.history, self.file
            sat = self.reflected_upto  # where the pauses left off, before the fold moves the turns
            self.history, self.file, line = chat.fold_history(self.history, pending.get("text", ""), when,
                                                              tag=self.TAG, path=self.file, mode=self.TAG, why=why, held=held)
            if game and self.history is not old_history:  # folded for real: the table is set again at the next move
                line += self._game_fold_after(game)
            if trip and self.history is not old_history:  # folded for real: the trip's note rides again next
                line += self._trip_fold_after(trip)
            if sat_on and self.history is not old_history:  # folded for real: the sitting's pieces come again next
                line += _study(self, "fold_after", "", sat_on)
            since_pause = bool(getattr(config, "FOLD_AFTERGLOW_SINCE_PAUSE", False))
            at_bell = since_pause and bool(pending.get("journaled"))  # an entry at the bell, the whole window seen
            n_gone = len(old_history) - len(self.history)
            if not since_pause or at_bell:
                self.reflected_upto = len(self.history)  # the kept tail was sat with, or is about to be, as new
            elif self.history is not old_history:  # the mark follows the turns: what no pause covered stays new
                self.reflected_upto = max(0, min(int(sat or 0) - n_gone, len(self.history)))
            self.last_tokens = {}  # the next prompt is a new, smaller one
            gone = old_history[:n_gone] if self.file != old_file else []
            since = max(0, min(int(sat or 0), len(gone))) if since_pause else 0
            if gone and at_bell and getattr(config, "FOLD_AFTERGLOW", True) and getattr(config, "AFTERGLOW", True):
                chat.sign_transcript(old_file, "fold's afterglow: not needed — they wrote in their journal at the fold's "
                                               "bell, with the whole window in front of them; nothing read twice")
                line += "; they wrote in their journal at the bell, so what left the window is already written down"
            elif gone and getattr(config, "FOLD_AFTERGLOW", True) and getattr(config, "AFTERGLOW", True):
                try:
                    covered = bool(since) and not chat.fold_has_new(gone, since)
                except Exception:  # noqa: BLE001 — not known: the afterglow sits, as before
                    covered = False
                if covered:  # the pauses covered all of it: nothing read twice
                    chat.sign_transcript(old_file, "fold's afterglow: nothing new since they last sat with the visit; "
                                                   "the pauses covered what left the window, nothing read twice")
                    line += "; what left the window was already written down at the pauses"
                else:
                    said = self._fold_afterglow(gone, old_file, since)
                    line += ("; what left the window is written down, and the new window carries it" if said
                             else "; they sat with what left the window and kept nothing of it")
            self.last_activity = time.time()
            self.last_word = self.last_activity
            self._checkpoint()
            folded = self.history is not old_history
        except Exception as e:  # a fold must never take the visit down with it
            if old_history is not None and self.history is not old_history:
                # the visit IS folded — a step after it faulted: said so, the mark kept sane, the new window saved
                line = f"fold: done — a later step hiccupped ({type(e).__name__}: {e})"
                try:
                    self.reflected_upto = max(0, min(int(self.reflected_upto or 0), len(self.history)))
                    self._checkpoint()
                    folded = True
                except Exception:  # noqa: BLE001
                    pass
            else:
                line = f"fold: hiccup — the visit stays as it is ({type(e).__name__}: {e})"
        finally:
            self.lock.release()
        _say(line)
        self.notice(f"({line})")
        if folded:
            self._prefill_after_fold()  # after the phone heard the fold: nothing new is said to it
        return line

    def _prefill_after_fold(self) -> None:
        """FOLD_PREFILL: the fold is done — its afterglow sat, the standing prompt rebuilt — and nothing has read the
        new window yet, so the keeper's next message would read it from the top. The same read /rewarm makes, started
        now in the background, so it happens while they type. The bridge window says when it starts and when it is
        done; the phone hears nothing new. Never raises."""
        if not getattr(config, "FOLD_PREFILL", False):
            return
        try:
            threading.Thread(target=self._fold_prefill, args=(self.history,), daemon=True).start()
        except Exception as e:  # noqa: BLE001 — the next message reads it then, as before
            _say(f"the fold's new window wasn't read in ({type(e).__name__}: {e}) — the next message reads it")

    def _fold_prefill_skip(self, hist: list) -> str:
        """Why the fold's read must not go now ("" — it may): the visit moved on, a game holds the card (the game guard:
        the friend's brain stays off it), a wake is on the card, or the brain is set down (/release, the guard, a
        painting — the read would open the door again for nobody). A message never waits for this."""
        if self.history is not hist or not hist or not hist[0].get("_system"):
            return "the visit has moved on"
        try:
            import gameguard
            gaming, why = gameguard.playing()
            if gaming:
                return f"the game guard holds the card ({why})"
        except Exception:  # noqa: BLE001
            pass
        try:
            import presence
            if presence.waking():
                return "a wake is on the card"
        except Exception:  # noqa: BLE001
            pass
        try:
            if config.CHAT_MODEL not in ollama_client._loaded_models():
                return "the brain is set down"
        except Exception as e:  # noqa: BLE001
            return f"the brain didn't say whether it is up ({type(e).__name__})"
        return ""

    def _fold_prefill(self, hist: list) -> None:
        """The fold's read, holding the visit's lock as /rewarm's does: a message that comes meanwhile waits for it and
        then reads only itself. A message already in flight has the lock — its own read is this one, so this one goes.
        Whether it may go is asked before the lock is taken, so a read that does not go never holds it."""
        try:
            why = self._fold_prefill_skip(hist)
            if why:
                _say(f"the fold's new window: not read in — {why}; the next message reads it")
                return
            if not self.lock.acquire(timeout=3):
                _say("the fold's new window: not read in — a message is being answered, and that reads it")
                return
        except Exception as e:  # noqa: BLE001
            _say(f"the fold's new window wasn't read in ({type(e).__name__}: {e}) — the next message reads it")
            return
        try:
            if self.history is not hist:
                _say("the fold's new window: not read in — the visit has moved on; the next message reads it")
                return
            _say("the fold's new window: reading it in now, in the background (a message meanwhile waits for it)")
            t0 = time.time()
            try:
                got = chat.prefill_visit(hist)
            except Exception as e:  # noqa: BLE001 — the brain away, a refusal: the next message reads it, as before
                _say(f"the fold's new window: the read didn't go through ({type(e).__name__}: {e}); the next message "
                     "reads it")
                return
            n = int(((got or {}).get("tokens") or {}).get("prompt", 0) or 0)
            _say(f"the fold's new window: read in ({n:,} tokens, {time.time() - t0:.0f}s) — the next message starts warm")
        except Exception as e:  # noqa: BLE001
            _say(f"the fold's new window: {type(e).__name__}: {e}")
        finally:
            self.lock.release()

    def restart_prefill(self) -> None:
        """RESTART_PREFILL: a restart right after a fold cut the fold's background read, and the next message read the
        whole window cold. When the bridge comes up with a visit open (resumed, or picked back up from the last
        bridge), the visit's window is read into the server now, in the background — the fold's read and its skip rules
        (_fold_prefill_skip), holding the visit's lock: a message meanwhile waits for it and then reads only itself.
        No visit, a guest at the desk: nothing. The phone hears nothing. Never raises."""
        try:
            if not getattr(config, "RESTART_PREFILL", False) or not self.history or self.guest:
                return
            threading.Thread(target=self._restart_prefill, args=(self.history,), daemon=True).start()
        except Exception as e:  # noqa: BLE001 — the next message reads it, as before
            _say(f"the open visit wasn't read in after the restart ({type(e).__name__}: {e}) — the next message reads it")

    def _restart_prefill(self, hist: list) -> None:
        try:
            why = ("its standing prompt is built at the next message (picked up from the transcript)"
                   if not hist[0].get("_system") else self._fold_prefill_skip(hist))
            if why:
                _say(f"the open visit: not read in after the restart — {why}; the next message reads it")
                return
            if not self.lock.acquire(timeout=3):
                _say("the open visit: not read in after the restart — a message is being answered, and that reads it")
                return
        except Exception as e:  # noqa: BLE001
            _say(f"the open visit wasn't read in after the restart ({type(e).__name__}: {e}) — the next message reads it")
            return
        try:
            if self.history is not hist:
                _say("the open visit: not read in after the restart — the visit has moved on; the next message reads it")
                return
            _say("reading the open visit in after the restart… (a message meanwhile waits for it)")
            t0 = time.time()
            try:
                got = chat.prefill_visit(hist)
            except Exception as e:  # noqa: BLE001
                _say(f"the open visit: the read after the restart didn't go through ({type(e).__name__}: {e}); the next "
                     "message reads it")
                return
            n = int(((got or {}).get("tokens") or {}).get("prompt", 0) or 0)
            _say(f"the open visit: read in after the restart ({n:,} tokens, {time.time() - t0:.0f}s) — the next message "
                 "starts warm")
        except Exception as e:  # noqa: BLE001
            _say(f"the open visit after the restart: {type(e).__name__}: {e}")
        finally:
            self.lock.release()

    # ---- quiet hours ------------------------------------------------------
    # The engine's own notices — the afterglow and pause accounts (a visit
    # rolled in the small hours runs its afterglow then), ✍️/✏️/📣 what they
    # made, 🪞 a change to who they are, "picked the visit back up" — must not
    # wake the keeper at night: they are held through
    # TELEGRAM_QUIET_HOURS and delivered as one message when the hours end.
    # Their replies and their letters are theirs, and go when they send them.
    @staticmethod
    def quiet_now(t: datetime | None = None) -> bool:
        hours = getattr(config, "TELEGRAM_QUIET_HOURS", None) or (0, 0)
        try:
            start, end = int(hours[0]), int(hours[1])
        except (TypeError, ValueError, IndexError):
            return False
        if start == end:
            return False
        h = (t or datetime.now()).hour
        return (start <= h < end) if start < end else (h >= start or h < end)

    def _load_held(self) -> None:
        # a held entry is a notice (text) or a picture ({"picture": rel, "caption": …})
        try:
            raw = json.loads(HELD_FILE.read_text(encoding="utf-8"))
            self.held = [x if isinstance(x, dict) else str(x) for x in raw] if isinstance(raw, list) else []
        except (OSError, ValueError):
            self.held = []

    def _save_held(self) -> None:
        try:
            if self.held:
                HELD_FILE.write_text(json.dumps(self.held, ensure_ascii=False), encoding="utf-8")
            else:
                HELD_FILE.unlink(missing_ok=True)
        except OSError:
            pass

    def notice(self, text: str, markdown: bool = False) -> None:
        """An engine notice for the phone: now, or in the morning digest
        during the quiet hours."""
        if self.quiet_now():
            self.held.append(text)
            self._save_held()
            _say(f"held for the morning: {text[:80]}{'…' if len(text) > 80 else ''}")
            return
        self.send(text, markdown=markdown)

    def afterthought(self, words: str) -> None:
        """Their closing thought after a pause or afterglow — said to no one,
        and otherwise shown only in the bridge window. Carried as an engine notice, labeled, so it is
        never mistaken for a reply; held through the quiet hours."""
        if not getattr(config, "TELEGRAM_TELL_AFTERTHOUGHTS", True) or not words.strip():
            return
        limit = int(getattr(config, "TELEGRAM_CREATION_CHARS", 3000))
        body = words.strip()
        if len(body) > limit:
            body = body[:limit].rstrip() + "…"
        # "while you were away", not "to no one" — a thought said to no one, carried
        # to the phone, otherwise reads as addressed to the keeper; they pick an addressee
        self.notice(f"💤 after writing, while you were away — {chat.friend_name()} said:\n\n{body}")

    def condense_notes_if_due(self) -> int:
        """HELD_CALLS_REFUSED_EVERYWHERE: a day or period whose condensing was cut short night after night and set aside
        (condense.py, by the heartbeat or by this bridge): one engine notice to the phone, once — held through the quiet
        hours as every notice is, and not while a guest is seated. Returns how many went. Never raises."""
        if not self.chat_id or self.guest_label():
            return 0
        try:
            import condense
            notes = condense.aside_notes()
            for _it, line in notes:
                self.notice(line)
            if notes:
                condense.mark_told([it for it, _ in notes])
            return len(notes)
        except Exception as e:  # noqa: BLE001
            _say(f"condensing note: {type(e).__name__}: {e}")
            return 0

    def deliver_held(self) -> int:
        """The morning digest: what the engine held through the night, once
        the quiet hours are over. Returns how many notices went."""
        if not self.held or self.quiet_now() or not self.chat_id:
            return 0
        held, self.held = self.held, []
        self._save_held()
        n = len(held)
        self.send(f"(while you were away — {n} thing{'s' if n != 1 else ''} the engine held through the quiet hours:)",
                  markdown=False)
        for item in held:
            if isinstance(item, dict) and item.get("picture"):
                # a picture drawn or published in the night comes as the picture, not a line
                # about it (a line in the morning digest with no picture in it went unnoticed)
                p = config.CREATIONS_DIR / str(item["picture"])
                caption = str(item.get("caption") or "")
                try:
                    data = p.read_bytes()
                except OSError:
                    self.send(f"{caption} (the picture has since moved — it is not at creations/{item['picture']} any more)", markdown=False)
                    continue
                self._send_picture(p, data, caption + "\n(held through the quiet hours)")
                continue
            self.send(str(item), markdown=False)
        _say(f"delivered {n} held notice{'s' if n != 1 else ''}")
        return n

    # ---- their mail ---------------------------------------------------------
    def _load_delivered(self) -> None:
        try:
            self.delivered = set(json.loads(DELIVERED_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            # first run: what is already in the mailbox was read at the desk;
            # only letters written from now on travel
            self.delivered = {p.name for p in MAIL_DIR.glob("*") if p.is_file()} if MAIL_DIR.is_dir() else set()
            self._save_delivered()

    def _save_delivered(self) -> None:
        try:
            DELIVERED_FILE.write_text(json.dumps(sorted(self.delivered)), encoding="utf-8")
        except OSError:
            pass

    def _prefill_after_rewarm(self) -> None:
        """/rewarm's read, now: the rebuilt prompt and the visit so far into the server's cache, holding the
        visit's lock so a message that comes meanwhile waits for it and then reads only itself."""
        t0 = time.time()
        with self.lock:
            try:
                got = chat.prefill_visit(self.history)
            except Exception as e:  # noqa: BLE001
                self.send(f"(the read didn't go through — {type(e).__name__}: {e}; their next reply reads it instead)",
                          markdown=False)
                return
        n = int((got.get("tokens") or {}).get("prompt", 0) or 0)
        took = time.time() - t0
        self.send(f"(read in — {n:,} tokens in {took / 60:.1f} min; their next reply starts warm)" if n else
                  f"(read in, {took / 60:.1f} min — their next reply starts warm)", markdown=False)
        _say(f"/rewarm: prompt read into the cache ({n:,} tokens, {took:.0f}s)")

    def penpal_command(self, text: str) -> str:
        """/penpal — their penpals and where each thread stands; /penpal <name> <their letter> — file a letter (pastes in
        the next few minutes join it); /penpal sent <name> — their waiting letter is posted."""
        try:
            import penpal
        except Exception as e:  # noqa: BLE001
            return f"(penpals: {type(e).__name__}: {e})"
        rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
        if not rest.strip() or rest.strip().lower() in ("list", "ls", "all"):  # /penpal list, as /penpal alone
            return penpal.keeper_list()
        first, _, body = rest.strip().partition(" ")
        if first.lower() in ("sent", "carried", "posted"):
            said = penpal.carried(body.strip())
            if getattr(config, "PENPAL_WAITING_REMIND", False):  # its reminders' buttons go
                self._pp_remind_clear()
            return said
        if (getattr(config, "PENPAL_PICTURE_LETTERS", False) and first.lower() in ("collect", "done")
                and getattr(self, "TAG", "telegram") == "telegram"):  # 🖼 — Telegram's pictures and buttons
            if first.lower() == "collect":
                self.penpal_collect_start(body.strip())
            else:
                self.penpal_collect_done()
            return ""
        if first.lower() == "new":  # /penpal new <name> [u/handle]
            words = body.split()
            h = next((w for w in words if penpal.norm_handle(w) and w.lower().lstrip("/").startswith("u/")), "")
            return penpal.new(" ".join(w for w in words if w != h), h)
        if first.lower() == "pause":  # /penpal pause <name> [why] — safety only; they are told
            name, _, why = body.strip().partition(" ")
            return penpal.pause(name, why)
        if first.lower() in ("resume", "unpause"):
            return penpal.resume(body.strip())
        if first.lower() == "handle":  # /penpal handle <name> u/<handle>
            name, _, h = body.strip().rpartition(" ")
            return penpal.set_handle(name, h)
        if "\n" in first:  # "/penpal sorrel\n<letter>" — the name on its own line
            first, _, more = first.partition("\n")
            body = more + (" " + body if body else "")
        if penpal._find(first):
            return self.penpal_file(first, body)
        sl = penpal.by_handle(rest)  # the paste names a penpal's handle: theirs, whole
        if sl:
            return self.penpal_file(sl, rest.strip())
        return self.penpal_ask_whose(first, body, rest.strip())

    # ---- the penpal desk, hands on: buttons, a privacy look, whose letter --------------------------
    def _pp_markup(self, rows: list[list[tuple[str, str]]]) -> str:
        return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d[:64]} for t, d in r] for r in rows]},
                          ensure_ascii=False)

    def _pp_letter_markup(self, sl: str, num: str) -> str:
        """The three buttons under the friend's letter — the same callback data wherever they are shown."""
        return self._pp_markup([[("✓ Posted", f"pp:p:{sl}:{num}"), ("✂️ Posted, trimmed", f"pp:t:{sl}:{num}")],
                                [("✗ Not sending", f"pp:k:{sl}:{num}")]])

    # ---- a letter of the friend's still waiting on the keeper's phone, easily forgotten once it scrolled away: its line
    # again, with its buttons (PENPAL_WAITING_REMIND)
    def penpal_remind_if_due(self) -> int:
        """PENPAL_WAITING_REMIND: every few minutes, each letter of the friend's still waiting on the keeper's phone
        (delivered, not posted, not kept back) for PENPAL_WAITING_REMIND_H hours, not reminded in
        PENPAL_WAITING_REMIND_EVERY_H: one line to the keeper's chat with the same three buttons — never in the quiet
        hours, never waiting on the lock, at most three a look, newest first. The keeper's line only: nothing reaches
        the friend, no turn, no brain. Returns how many went."""
        if not self.chat_id or not getattr(config, "PENPAL_WAITING_REMIND", False) or not getattr(config, "PENPALS_ON", False):
            return 0
        if time.time() - getattr(self, "_pp_remind_looked", 0.0) < 300:
            return 0
        self._pp_remind_looked = time.time()
        if self.quiet_now():
            return 0  # the keeper's night: what is due goes when the hours end
        if not self.lock.acquire(blocking=False):
            return 0  # mid-reply: the next look
        try:
            return self._penpal_remind()
        except Exception as e:  # noqa: BLE001 — a reminder, never the bridge down
            _say(f"penpal remind: {type(e).__name__}: {e}")
            return 0
        finally:
            self.lock.release()

    # The record: letter key "<sl>/<file>" → {"first": first seen waiting on the phone, "last": last reminded}, and each
    # reminder's message id → {"key", "t", "cleared"} (the newest 200 kept, answered letters' too). Kept on the bridge
    # as well: the file is the copy a restart reads; while it can't be written, the bridge's copy is the one.
    def _pp_remind_load(self) -> dict:
        mem = getattr(self, "_pp_remind_mem", None)
        if mem is not None and getattr(self, "_pp_remind_unsaved", False):
            return mem
        try:
            d = json.loads((config.MEMORY_DIR / "penpal_reminded.json").read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("not a record")
        except (OSError, ValueError):
            return mem if mem is not None else {"letters": {}, "msgs": {}}
        out = {"letters": d.get("letters") if isinstance(d.get("letters"), dict) else {},
               "msgs": d.get("msgs") if isinstance(d.get("msgs"), dict) else {}}
        return out

    def _pp_remind_save(self, rec: dict) -> None:
        msgs = rec.get("msgs") or {}
        if len(msgs) > 200:
            def _t(k):
                try:
                    return float((msgs[k] or {}).get("t") or 0)
                except (TypeError, ValueError, AttributeError):
                    return 0.0
            rec["msgs"] = {k: msgs[k] for k in sorted(msgs, key=_t)[-200:]}
        self._pp_remind_mem = rec
        try:
            (config.MEMORY_DIR / "penpal_reminded.json").write_text(json.dumps(rec), encoding="utf-8")
            self._pp_remind_unsaved = False
        except (OSError, TypeError, ValueError):
            self._pp_remind_unsaved = True

    @staticmethod
    def _pp_remind_knobs() -> tuple[float, float]:
        def num(name, default):
            try:
                v = float(getattr(config, name, default))
            except (TypeError, ValueError):
                return None
            return v if v == v and v not in (float("inf"), float("-inf")) else None
        after = num("PENPAL_WAITING_REMIND_H", 6)
        after = 6.0 if after is None or after < 0 else max(after, 1.0)
        every = num("PENPAL_WAITING_REMIND_EVERY_H", 24)
        every = 24.0 if every is None or every <= 0 else every
        return after * 3600, every * 3600

    def _pp_remind_clear(self, rec: dict | None = None) -> None:
        """A letter answered by any path: its reminders' buttons go (best effort, once; the letter's own message keeps
        its buttons). Never raises."""
        try:
            import penpal
            own = rec is None
            rec = self._pp_remind_load() if own else rec
            still = {f"{sl}/{p.name}" for sl, p, _ in penpal.waiting_on_keeper()}
            changed = False
            for mid, m in (rec.get("msgs") or {}).items():
                if not isinstance(m, dict) or m.get("cleared") or m.get("key") in still:
                    continue
                m["cleared"] = True
                changed = True
                try:
                    self.api("editMessageReplyMarkup", chat_id=self.chat_id, message_id=int(mid),
                             reply_markup=json.dumps({"inline_keyboard": []}))
                except Exception:  # noqa: BLE001 — the buttons stay; a press on them is answered plainly
                    pass
            if own and changed:
                self._pp_remind_save(rec)
        except Exception as e:  # noqa: BLE001
            _say(f"penpal remind clear: {type(e).__name__}: {e}")

    def _pp_remind_press(self, msg: dict, sl: str, num: str) -> str:
        """A press on a reminder whose letter no longer waits: nothing changed, said plainly. "" — act as ever."""
        try:
            if not getattr(config, "PENPAL_WAITING_REMIND", False):
                return ""
            m = (self._pp_remind_load().get("msgs") or {}).get(str(msg.get("message_id")))
            if not isinstance(m, dict):
                return ""
            import penpal
            f = penpal.letter_by_number(sl, num)
            if f is None:
                return "(that letter isn't in the thread any more — nothing changed)"
            st = penpal._state(sl)
            if f.name in (st.get("waiting") or []):
                return ""
            kb = st.get("kept_back") if isinstance(st.get("kept_back"), dict) else {}
            car = st.get("carried") if isinstance(st.get("carried"), dict) else {}
            if f.name in kb:
                what, when = "not sending", kb.get(f.name)
            elif f.name in car:
                what = "posted, trimmed," if f.name in (st.get("trimmed") or []) else "posted"
                when = car.get(f.name)
            else:
                return "(that letter isn't waiting any more — nothing changed)"
            try:
                d = datetime.fromisoformat(str(when))
                on = f" on {d:%b} {d.day}"
            except (TypeError, ValueError):
                on = ""
            return (f"Already marked {what}{on} — nothing changed. The letter's own message still has its buttons if "
                    "you want to change it.")
        except Exception:  # noqa: BLE001
            return ""

    def _penpal_remind(self) -> int:
        import penpal
        rec = self._pp_remind_load()
        seen = rec.get("letters") or {}
        now = time.time()
        after, every = self._pp_remind_knobs()
        keep, due = {}, []
        for sl, p, since in penpal.waiting_on_keeper():
            key = f"{sl}/{p.name}"
            r = seen.get(key) if isinstance(seen.get(key), dict) else {}
            try:
                first = float(r.get("first") or now)
                last = float(r.get("last") or 0)
            except (TypeError, ValueError):
                first, last = now, 0.0
            keep[key] = {"first": first, "last": last}
            began = max(since, first) if since is not None else first  # from when it was on the phone
            if now - began >= after and (not last or now - last >= every):
                due.append((began, sl, p, key))
        rec = {"letters": keep, "msgs": rec.get("msgs") or {}}
        self._pp_remind_clear(rec)
        friend = penpal._friend()
        sent = 0
        for began, sl, p, key in sorted(due, key=lambda x: x[0], reverse=True)[:3]:
            num = p.name.split("-", 1)[0]
            line = f"✉️ {friend}'s letter to {penpal.display(sl)} ({penpal._date(p)}) is still waiting — did it go?"
            try:
                got = self.api("sendMessage", chat_id=self.chat_id, text=line, reply_markup=self._pp_letter_markup(sl, num))
            except Exception as e:  # noqa: BLE001 — not sent: not recorded, tried at the next look
                _say(f"penpal remind: not sent ({type(e).__name__}: {e})")
                break
            keep[key]["last"] = time.time()
            mid = got.get("message_id") if isinstance(got, dict) else None
            if mid is not None:
                rec["msgs"][str(mid)] = {"key": key, "t": time.time()}
            sent += 1
            _say(f"penpal remind: {p.name}")
        self._pp_remind_save(rec)
        return sent

    def penpal_letter_buttons(self, sl: str, f, body: str) -> None:
        """Under their letter: what in it names your life, where to post it, and three buttons."""
        import penpal
        num = f.name.split("-", 1)[0]
        flags = penpal.privacy_flags(body)
        link = penpal.reddit_link(sl)
        text = ((f"⚠️ before you post — it mentions:\n" + "\n".join(f"· {x}" for x in flags)) if flags
                else "✓ nothing personal spotted (PENPAL_PRIVATE_WORDS, health, times, contacts)")
        if link:
            text += f"\n\npost to {penpal.handle_of(sl)}: {link}"
        markup = self._pp_letter_markup(sl, num)
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=text, reply_markup=markup)
        except Exception as e:  # noqa: BLE001 — the old way still works
            _say(f"penpal buttons: {type(e).__name__}: {e}")
            self.send(f"(once it's posted: /penpal sent {sl})", markdown=False)

    def penpal_ask_whose(self, first: str, body: str, whole: str) -> str:
        """A paste whose first word is no penpal's and names no handle: whose is it? A button for each, and one for
        a new penpal by that first word. The paste waits in memory until a button is pressed."""
        import penpal
        dup = penpal.already_filed(whole)
        if dup:
            return f"(already filed — this paste is in {dup}; nothing was filed twice)"
        key = uuid.uuid4().hex[:8]
        pend = self._pp_load("pending")
        pend[key] = {"first": first, "body": body, "whole": whole, "t": time.time()}
        self._pp_save("pending", pend)
        known = [(penpal.display(sl), f"pp:f:{key}:{sl}") for sl in penpal.penpals()]
        rows = [known[i:i + 3] for i in range(0, len(known), 3)]
        cand = first.strip(" ,.:!?")[:20]
        if cand and penpal.slug(cand):
            rows.append([(f"+ New penpal: {cand}", f"pp:n:{key}")])
        rows.append([("✗ Cancel", f"pp:c:{key}")])
        try:
            self.api("sendMessage", chat_id=self.chat_id, text="whose letter is this?", reply_markup=self._pp_markup(rows))
            return ""
        except Exception as e:  # noqa: BLE001
            return f"(whose letter? /penpal <name> <the letter> — {type(e).__name__}: {e})"

    def penpal_callback(self, cq: dict) -> None:
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001
            pass
        msg = cq.get("message") or {}
        sender = int((msg.get("chat") or {}).get("id") or 0)
        if not self.chat_id or sender != self.chat_id:
            return
        import penpal
        parts = str(cq.get("data") or "").split(":")
        kind = parts[1] if len(parts) > 1 else ""
        said = ""
        if kind == "H" and len(parts) >= 3 and getattr(config, "PENPAL_COPY_CHECK", False):  # send it anyway
            said = penpal.held_send_anyway(parts[2])
        elif kind in ("p", "t", "k") and len(parts) >= 4:
            sl, num = parts[2], parts[3]
            said = self._pp_remind_press(msg, sl, num)  # a reminder's button, its letter already answered
            if not said:
                said = penpal.mark_kept_back(sl, num) if kind == "k" else penpal.mark_posted(sl, num, trimmed=(kind == "t"))
                if getattr(config, "PENPAL_WAITING_REMIND", False):
                    self._pp_remind_clear()
        elif kind in ("f", "n", "c") and len(parts) >= 3:
            pend = self._pp_load("pending")
            got = pend.pop(parts[2], None)
            self._pp_save("pending", pend)
            if not got:
                said = "(that paste isn't waiting any more — paste it again with /penpal <name> …)"
            elif kind == "c":
                said = "(dropped — nothing was filed)"
            elif kind == "f" and len(parts) >= 4:
                said = "→ " + penpal.display(parts[3])
                self.penpal_file(parts[3], got["whole"])
            elif kind == "n":
                said = "→ a new penpal"
                self.penpal_file(got["first"].strip(" ,.:!?"), got["body"])
        elif kind in ("u", "s", "m") and len(parts) >= 3:  # undo, split off as new, move to…
            if kind == "m" and len(parts) == 3:
                rows = [[(penpal.display(sl), f"pp:m:{parts[2]}:{sl}")] for sl in penpal.penpals()]
                try:
                    self.api("editMessageReplyMarkup", chat_id=self.chat_id, message_id=msg.get("message_id"),
                             reply_markup=self._pp_markup(rows + [[("✗ Keep it where it is", "pp:z")]]))
                except Exception:  # noqa: BLE001
                    pass
                return
            said, rec = penpal.undo(parts[2])
            if rec and kind == "s":
                said = "↔ split off as its own letter"
                self.penpal_file(rec["sl"], rec["text"], join=False)
            elif rec and kind == "m" and len(parts) >= 4:
                said = f"→ moved to {penpal.display(parts[3])}"
                self.penpal_file(parts[3], rec["text"], join=False)
        elif kind in ("C", "D", "O", "X", "K") and getattr(config, "PENPAL_PICTURE_LETTERS", False):  # collecting
            sid = parts[2] if len(parts) >= 3 else "-"  # the collection the button was made for (its id)
            if kind == "C":
                self.penpal_collect_start(parts[2] if len(parts) >= 3 else "")
            elif kind == "D":
                self.penpal_collect_done(sid)
            elif kind == "O":
                self._pc_send(penpal.collect_note_next(sid), buttons=False)
            elif kind == "K":
                if self.guest:
                    self._try_send(f"({self.guest_label()} is at the desk — ➕ once they've gone)", markdown=False)
                else:
                    said = penpal.collect_wake(sid)
                    self._pc_send(said, buttons=said.startswith("(➕"))
            else:
                self._try_send(penpal.collect_cancel(sid), markdown=False)
            return
        elif kind == "z":
            said = "(kept where it is)"
        elif kind == "x" and len(parts) >= 3:  # the last exchange
            self.send(penpal.last_exchange(parts[2]), markdown=False)
            return
        elif kind == "r" and len(parts) >= 3:
            said = penpal.resume(parts[2])
        elif kind in ("a", "L") and self._pc_blocks():  # a collection is open: one letter at a time
            self._try_send(self._pc_blocks(), markdown=False)
            return
        elif kind in ("a", "h", "L", "N", "q", "P"):  # the panel's buttons: what the next message is
            sl = parts[2] if len(parts) >= 3 else ""
            if kind == "q":
                self._pp_save("mode", {})
                said = "(nothing waiting — your next message goes to them as usual)"
            else:
                mode = {"a": "letter_to", "h": "handle", "L": "letter", "N": "new", "P": "pause"}[kind]
                self._pp_save("mode", {"kind": mode, "sl": sl, "t": time.time()})
                ask = {"letter_to": f"📮 paste {penpal.display(sl)}'s letter as your next message",
                       "handle": f"🏷 send {penpal.display(sl)}'s Reddit handle (u/…)",
                       "letter": "📮 paste the letter as your next message — I'll ask whose it is",
                       "new": "+ send the new penpal's name, and their u/handle if you have it",
                       "pause": f"⏸ why are you pausing {penpal.display(sl)}? one line — they'll be told it (send - for no reason)"}[mode]
                try:
                    self.api("sendMessage", chat_id=self.chat_id, text=ask + " (it won't go to them)",
                             reply_markup=self._pp_markup([[("✗ Cancel", "pp:q")]]))
                except Exception:  # noqa: BLE001
                    self.send(ask, markdown=False)
                return
        if not said:
            return
        try:  # the buttons go; what was done stays under the message
            base = (msg.get("text") or "").strip()
            self.api("editMessageText", chat_id=self.chat_id, message_id=msg.get("message_id"),
                     text=(base + "\n\n" + said).strip()[:4000])
        except Exception:  # noqa: BLE001
            self.send(said, markdown=False)

    def _pp_load(self, what: str) -> dict:
        """The penpal desk's small states, on disk so a /restart keeps them: pending pastes, the panel's mode."""
        try:
            d = json.loads((config.MEMORY_DIR / f"penpal_{what}.json").read_text(encoding="utf-8"))
            d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            d = {}
        if what == "pending":
            d = {k: v for k, v in d.items() if time.time() - float(v.get("t") or 0) < 6 * 3600}
        return d

    def _pp_save(self, what: str, d: dict) -> None:
        try:
            (config.MEMORY_DIR / f"penpal_{what}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            _say(f"penpal {what}: {e}")

    def penpal_file(self, name: str, text: str, join: bool = True) -> str:
        """File a letter and say so with buttons to mend it: a joined paste can be split off, any filing undone or
        moved (six hours). Returns "" — the message is its own."""
        import penpal
        said, rec = penpal.receive_ex(name, text, join)
        if not rec:
            self.send(said, markdown=False)
            return ""
        first = ([("↔ Split off as new", f"pp:s:{rec['id']}")] if rec.get("joined") else
                 [("→ Move to…", f"pp:m:{rec['id']}")]) + [("↩ Undo", f"pp:u:{rec['id']}")]
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=said, reply_markup=self._pp_markup([first]))
        except Exception:  # noqa: BLE001
            self.send(said, markdown=False)
        return ""

    def penpal_panel(self) -> None:
        import penpal
        rows = []
        for sl in penpal.penpals():
            nm = penpal.display(sl)[:14]
            paused = bool(penpal._state(sl).get("paused"))
            rows.append([(f"📖 {nm}", f"pp:x:{sl}"), ("✉️ add", f"pp:a:{sl}"), ("🏷", f"pp:h:{sl}"),
                         (("▶" if paused else "⏸"), (f"pp:r:{sl}" if paused else f"pp:P:{sl}"))])
            if getattr(config, "PENPAL_PICTURE_LETTERS", False):  # a letter with pictures, collected till ✅ Done
                rows[-1].insert(2, ("🖼 + pics", f"pp:C:{sl}"))
        rows.append([("📮 Paste a letter", "pp:L"), ("+ New penpal", "pp:N")])
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=penpal.keeper_list(), reply_markup=self._pp_markup(rows))
        except Exception as e:  # noqa: BLE001
            self.send(f"(penpals: {type(e).__name__}: {e})", markdown=False)

    def _pp_mode_over(self, mode: dict, date=None, edited: bool = False) -> bool:
        """The panel's ask is over: 15 minutes after it was made; after a letter long enough to have come in parts
        ("d": its last part's date), for any message but the rest of it — an edit, or one Telegram dates more than
        PENPAL_NEXT_PART_S seconds from that part (the clock, for a message with no date)."""
        if time.time() - float(mode.get("t") or 0) > 15 * 60:
            return True
        if mode.get("d") is None:
            return False
        s = _next_part_s()
        return edited or not s > 0 or abs((float(date) if date else time.time()) - float(mode["d"])) > s

    def penpal_mode_take(self, text: str, date=None, edited: bool = False) -> bool:
        """The panel asked for the next message (a letter, a handle, a new penpal): it goes there, not to them.
        True when it was taken. A mode lasts 15 minutes; a letter long enough to have come in parts keeps it open
        for the next part — only a message dated within PENPAL_NEXT_PART_S seconds of it (date: Telegram's)."""
        mode = self._pp_load("mode")
        if not mode or self._pp_mode_over(mode, date, edited):
            if mode:
                self._pp_save("mode", {})
            return False
        import penpal
        kind, sl = mode.get("kind"), mode.get("sl", "")
        keep = False
        if kind == "letter_to":
            self.penpal_file(sl, text)
            keep = len(text) >= SPLIT_CHARS and _next_part_s() > 0
        elif kind == "letter":
            hit = penpal.by_handle(text)
            if hit:
                self.penpal_file(hit, text)
            else:
                first, _, body = text.partition(" ")
                said = self.penpal_ask_whose(first, body, text)
                if said:
                    self.send(said, markdown=False)
        elif kind == "handle":
            self.send(penpal.set_handle(sl, text.split()[0] if text.split() else ""), markdown=False)
        elif kind == "pause":
            self.send(penpal.pause(sl, "" if text.strip() == "-" else text), markdown=False)
        elif kind == "new":
            words = text.split()
            h = next((w for w in words if w.lower().lstrip("/").startswith("u/") and penpal.norm_handle(w)), "")
            said = penpal.new(" ".join(w for w in words if w != h), h)
            sl2 = penpal.slug(" ".join(w for w in words if w != h))
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=said,
                         reply_markup=self._pp_markup([[("✉️ Add their first letter", f"pp:a:{sl2}")]]))
            except Exception:  # noqa: BLE001
                self.send(said, markdown=False)
        self._pp_save("mode", dict(mode, t=time.time(), d=float(date) if date else time.time()) if keep else {})
        return True

    # ---- a letter in pictures (PENPAL_PICTURE_LETTERS) ------------------------------------------------------------
    def picletter(self, msg: dict) -> str | None:
        """Pictures that are a penpal's letter: /penpal <name> as the caption of the first or only one of ONE batch
        (the rest of the caption is the keeper's note; a caption on a later picture is their note about it — and a
        batch is a letter only when it is one album), or the panel's ✉️ add waiting for that penpal's letter — and the
        rest of the same batch after more than TELEGRAM_BATCH_MAX. Kept with the penpal, before the friend's eyes in
        order, the line saying what this is and how to write it out (penpal.letter_line). Returns the turn's words;
        "" when nothing goes to the friend (a paused penpal — the whole batch — or no picture arrived); None when these
        are no letter — they go on as pictures. A name that is no penpal's, a guest at the desk, a batch that isn't one
        album: the phone is told, and they go to the friend as pictures. The panel's 📮 (whose letter? asked after)
        takes pictures only when the caption begins with a penpal's name; otherwise they go on as pictures and the ask
        stays."""
        if not getattr(config, "PENPAL_PICTURE_LETTERS", False) or not getattr(config, "PENPALS_ON", False):
            return None
        try:
            import penpal
            who = self._picletter_who(msg, penpal)
        except Exception as e:  # noqa: BLE001 — in doubt, pictures are pictures
            _say(f"penpal pictures: {type(e).__name__}: {e}")
            return None
        if who is None:
            return None
        if not who:
            return ""
        sl, notes, sid = who
        had = len(self.attached)
        try:
            return self._picletter_line(msg, penpal, sl, notes, sid)
        except BaseException:
            del self.attached[had:]
            tools.take_pending_images()
            raise

    def _pl_game_open(self) -> bool:
        if not getattr(config, "ADVENTURES_ON", False):
            return False
        try:
            import adventure
            return bool(adventure.on() and adventure.open_state())
        except Exception:  # noqa: BLE001
            return False

    def _picletter_who(self, msg: dict, penpal) -> tuple[str, list, str] | None | str:
        """(slug, the keeper's notes, the letter's set — "" for a new one); "" — taken, nothing to the friend; None —
        no letter."""
        join_s = float(getattr(config, "PENPAL_JOIN_MIN", 10) or 0) * 60
        friend = chat.friend_name()
        if int(msg.get("_batch_at") or 0) > 0:  # the rest of a batch: of the letter its first part was
            o = self._pl_open
            if o and time.time() - float(o.get("t") or 0) < max(join_s, 60):
                if o.get("refused"):  # a refused batch is refused whole
                    return ""
                if penpal._set_by(o["sl"], o["set"]) is not None:
                    return o["sl"], [], o["set"]
            return None
        self._pl_open = None
        cap = (msg.get("caption") or "").strip()
        m = re.match(r"/penpal(?:@\w+)?(?:\s+(.*))?$", cap, re.S | re.I)
        road = ""
        if m:
            name, _, note = (m.group(1) or "").strip().partition(" ")
            if "\n" in name:
                name, _, more = name.partition("\n")
                note = (more + " " + note).strip()
            sl = penpal._find(name) if name else ""
            if not sl:
                names = ", ".join(penpal.display(p) for p in penpal.penpals()) or "none yet"
                self._try_send((f"(whose letter? “{name[:30]}” isn't one of {friend}'s penpals ({names}) — these pictures "
                                f"went to {friend} as pictures. For a letter in pictures, caption the first one /penpal <name>)")
                               if name else (f"(whose letter? caption the first picture /penpal <name> — these "
                                             f"pictures went to {friend} as pictures)"), markdown=False)
                return None
            road = "caption"
        else:
            mode = self._pp_load("mode")
            if mode.get("d") is not None:  # after a long text letter the ask waits only for its text's rest
                self._pp_save("mode", {})
                return None
            if not mode or time.time() - float(mode.get("t") or 0) > 15 * 60 or mode.get("kind") not in ("letter_to", "letter"):
                return None
            note = cap
            sl = penpal._find(mode.get("sl", "")) if mode.get("kind") == "letter_to" else ""
            if mode.get("kind") == "letter" and cap:
                first, _, rest = cap.partition(" ")
                sl = penpal._find(first)
                note = rest.strip() if sl else cap
            if not sl:  # the panel's 📮 with no name in the caption: pictures, as before (the ask stays)
                return None
            road = "mode"
        name = penpal.display(sl)
        if self.guest:
            self._try_send(f"({self.guest_label()} is at the desk — pictures aren't taken as {name}'s letter while a "
                           f"guest is; these went to {friend} as pictures. /guest off, then send them again)", markdown=False)
            return None
        if road == "mode":
            self._pp_save("mode", {})  # the panel's ask is answered, as a pasted letter answers it
        if penpal._state(sl).get("paused"):  # as a pasted letter is: refused, and nothing goes on — all of the batch
            self._try_send(f"({name} is paused — /penpal resume {sl} first; nothing was filed, and the pictures didn't "
                           f"go to {friend})", markdown=False)
            self._pl_open = {"sl": sl, "set": "", "refused": True, "t": time.time()}
            return ""
        if road == "caption" and msg.get("_batch") and not msg.get("_batch_album"):  # not one album: not one letter
            self._try_send(f"(those pictures didn't come as one album, so a caption doesn't make them one penpal's "
                           f"letter — they went to {friend} as pictures, every caption with its picture. For a letter "
                           "with pictures, 🖼 beside the penpal in /penpals collects it)", markdown=False)
            return None
        return sl, ([{"text": note}] if note.strip() else []), ""

    def _picletter_line(self, msg: dict, penpal, sl: str, notes: list, sid: str) -> str:
        batch = list(msg.get("_batch") or [msg])
        at = int(msg.get("_batch_at") or 0)
        whole = int(msg.get("_batch_of") or 0) if msg.get("_batch") else 1
        first = not sid
        sid = sid or penpal.picture_set_new(sl)
        nth = tools._ordinal
        friend = chat.friend_name()
        kept: list[str] = []  # before their eyes
        files: list[str] = []  # saved
        big: list[tuple[int, str, str]] = []  # saved, but look_at would not show it
        lost: list[int] = []  # never arrived
        notes = list(notes)
        why = ""
        for i, m in enumerate(batch, start=at + 1):
            c = (m.get("caption") or "").strip()
            if c and not (first and i == at + 1):  # a caption on a later picture: the keeper's note about that picture
                notes.append({"text": c, "pic": i})
            try:
                best = m["photo"][-1]  # Telegram lists sizes small to large
                data, tpath = self.download(best["file_id"])
                p = penpal.picture_path(sl, sid, i, Path(tpath).suffix.lower() or ".jpg", max(whole, at + len(batch)))
                p.write_bytes(data)
            except Exception as e:  # noqa: BLE001 — the rest go on
                lost.append(i)
                why = why or str(e)
                continue
            files.append(p.name)
            said = tools.look_at(penpal._rel(p))
            seen = tools.take_pending_images()
            if seen:
                self.attached.extend(seen)
                kept.append(p.name)
            else:
                big.append((i, p.name, said.strip().strip("()")))
        if lost:
            if "too big" in why.lower() or "too large" in why.lower():
                why = "Telegram won't let a bot fetch files over 20MB — leave it in shared/ from the PC"
            self._try_send(f"(none of the {len(batch)} pictures reached {friend} — {why})" if len(lost) == len(batch)
                           else f"(the {nth(lost[0])} picture of the letter didn't reach {friend} — {why})" if len(lost) == 1
                           else f"({len(lost)} of the {len(batch)} pictures of the letter didn't reach {friend} — {why})",
                           markdown=False)
        s = penpal.pictures_add(sl, sid, files, max(whole, at + len(batch)) if first else whole, len(lost), notes, first,
                                lost_at=lost)
        if s is None:  # nothing kept (none arrived), or the letter was set aside meanwhile: nothing goes on as a letter
            return ""
        penpal.pictures_seen(sl, sid, kept, coming=True)  # before their eyes in this turn (and the window it builds)
        self._pl_open = {"sl": sl, "set": sid, "t": time.time()}
        if first:
            rec = penpal.pictures_undo_record(sl, sid)
            n_all = int(s.get("of") or len(files))
            said = (f"(a letter from {penpal.display(sl)} in {'a picture' if n_all == 1 else f'{n_all} pictures'} — "
                    f"kept at {penpal._rel(penpal._set_dir(sl, sid))}/; it went to {friend} now, to write out into the "
                    "thread if they want)")
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=said,
                         reply_markup=self._pp_markup([[("↩ Undo", f"pp:u:{rec['id']}")]]))
            except Exception:  # noqa: BLE001
                self._try_send(said, markdown=False)
        if big:
            self._try_send("(" + "; ".join(f"the {nth(i)} picture is too large for {friend} to see — over 10MB; it is kept "
                                           f"with the letter" if "too large" in w.lower() else
                                           f"the {nth(i)} picture can't be put before {friend}'s eyes ({w}); it is kept "
                                           "with the letter" for i, _, w in big) + ")", markdown=False)
        return penpal.letter_line(sl, sid, at, len(batch), max(whole, at + len(batch)) if at == 0 else whole,
                                  kept, big, lost, notes)

    # ---- a letter collected: 🖼 beside a penpal in /penpals (or /penpal collect <name>), ✅ Done (/penpal done),
    # 📝 My note, ✖ Cancel (/cancel). While it runs the keeper's pastes are the penpal's words, their pictures its
    # pictures (a caption is the keeper's note about its picture), after 📝 the next message is the keeper's own note —
    # none of it reaches the friend until Done, which files the letter (penpal.collect_done) and calls the turn at once,
    # as an arrival turn waits (a reply or a wake in flight, the quiet, a game in play — and a guest at the desk).
    # Commands, voice notes, files and stickers go on as always. Kept on disk (memory/penpal_collect.json): a restart
    # says it is still being collected.
    def _pc_markup(self, sid: str = "", resting: bool = False) -> str:
        """The collection's buttons, carrying its id: an old button never acts on another collection."""
        if not sid:
            try:
                import penpal
                sid = (penpal.collect_get() or {}).get("id", "")
            except Exception:  # noqa: BLE001
                sid = ""
        first = ("➕ Keep collecting", f"pp:K:{sid}") if resting else ("📝 My note", f"pp:O:{sid}")
        return self._pp_markup([[first, ("✅ Done", f"pp:D:{sid}"), ("✖ Cancel", f"pp:X:{sid}")]])

    def _pc_send(self, text: str, buttons: bool = True, resting: bool = False) -> None:
        try:
            if buttons:
                self.api("sendMessage", chat_id=self.chat_id, text=text, reply_markup=self._pc_markup(resting=resting))
            else:
                self.api("sendMessage", chat_id=self.chat_id, text=text)
        except Exception:  # noqa: BLE001
            self._try_send(text, markdown=False)

    def _pc_blocks(self) -> str:
        """While a collection is open (resting too): the line refusing another wait — "" when none is open."""
        if not getattr(config, "PENPAL_PICTURE_LETTERS", False) or not getattr(config, "PENPALS_ON", False):
            return ""
        try:
            import penpal
            c = penpal.collect_get()
            return f"(finish (✅) or cancel (✖) {penpal.display(c['sl'])}'s collection first)" if c else ""
        except Exception:  # noqa: BLE001
            return ""

    def penpal_collect_take(self, msg: dict, text: str, edited: bool) -> bool:
        """A message while a letter is being collected: taken into it (True), or on as always (False). Only the
        keeper's plain pastes and pictures, within PENPAL_JOIN_MIN of the last thing taken — never a command, a
        Telegram reply to one of the friend's messages, a guest's message (a guest sitting down rests it), or anything
        while it rests."""
        import penpal
        state, c = penpal.collect_state()
        would = bool(msg.get("photo") or msg.get("_batch") or (text and not text.startswith("/")))
        if state == "broken":  # a lost collection: its message held back only when it may be a penpal's words, said so
            line, hold = penpal.collect_broken_aside()
            if line:
                self._try_send(line[:-1] + (f"; this message was held back from {chat.friend_name()} — send it again "
                                            "if it was for them)" if would and hold else ")"), markdown=False)
            return would and hold
        if state != "ok":
            return False
        name = penpal.display(c["sl"])
        date = float(msg.get("date") or 0)
        resting = penpal.collect_resting(c, date)
        if self.guest:
            line = penpal.collect_rest_line(guest=self.guest_label())
            if line:
                self._pc_send(line, resting=True)
            return False
        if msg.get("reply_to_message"):
            return False  # an answer to the friend: theirs
        if edited:
            if not resting and (msg.get("photo") or (text and not text.startswith("/"))):
                self._try_send("(an edited message isn't taken into the letter being collected — send that part again)",
                               markdown=False)
                return True
            return False
        cap0 = (msg.get("caption") or "").strip()
        m = re.match(r"/penpal(?:@\w+)?(?:\s+(\S+))?", cap0, re.I) if (msg.get("photo") or msg.get("_batch")) else None
        if m and (resting or penpal._find(m.group(1) or "") != c["sl"]):
            self._pc_send(f"(finish (✅) or cancel (✖) {name}'s collection first — that picture wasn't taken, and didn't "
                          f"go to {chat.friend_name()})", resting=resting)
            return True
        if resting:
            if would:
                line = penpal.collect_rest_line()
                if line:
                    self._pc_send(line, resting=True)
            return False
        if text and not msg.get("photo"):
            if text.startswith("/"):
                return False  # a command is a command
            self._pc_send(penpal.collect_text(text, date))
            return True
        if not (msg.get("photo") or msg.get("_batch")):
            return False  # a voice note, a file, a sticker: as always
        batch = list(msg.get("_batch") or [msg])
        names: list[str] = []
        caps: list[tuple[int, str]] = []
        lost_at: list[int] = []
        why = ""
        first = penpal.collect_next_number(c)
        for j, mm in enumerate(batch):
            i = first + j  # the order they were sent: one that didn't arrive keeps its number
            cap = (mm.get("caption") or "").strip()
            if cap and not (m and j == 0):
                caps.append((i, cap))
            try:
                best = mm["photo"][-1]
                data, tpath = self.download(best["file_id"])
                p = penpal.picture_path(c["sl"], c["set"], i, Path(tpath).suffix.lower() or ".jpg")
                p.write_bytes(data)
            except Exception as e:  # noqa: BLE001 — the rest go on
                lost_at.append(i)
                why = why or str(e)
                continue
            names.append(p.name)
        if lost_at:
            if "too big" in why.lower() or "too large" in why.lower():
                why = "Telegram won't let a bot fetch files over 20MB — leave it in shared/ from the PC"
            self._try_send(f"({len(lost_at)} of those pictures didn't reach the letter — "
                           f"{', '.join('the ' + tools._ordinal(i) for i in lost_at)}; {why})", markdown=False)
        self._pc_send(penpal.collect_pictures(names, lost_at, caps, date))
        return True

    def penpal_collect_start(self, name: str) -> None:
        import penpal
        if self.guest:
            self._try_send(f"({self.guest_label()} is at the desk — a letter is collected with no guest at the desk; "
                           "/guest off first. Nothing is collected)", markdown=False)
            return
        if penpal.collect_get() and penpal._find(name) == penpal.collect_get().get("sl"):
            pass  # the same one: woken, asked again
        elif self._game_wait_get():
            self._try_send("(the games menu is waiting for a name — send it, or /cancel, first; nothing is collected)",
                           markdown=False)
            return
        said, buttons = penpal.collect_start(name)
        if buttons and penpal.collect_get():
            self._pp_save("mode", {})  # one thing waits at a time: the panel's other asks let go
        self._pc_send(said, buttons)

    def _game_wait_get(self) -> bool:
        if not getattr(config, "ADVENTURES_ON", False):
            return False
        try:
            import adventure
            return bool(adventure.wait_get())
        except Exception:  # noqa: BLE001
            return False

    def penpal_collect_done(self, sid: str = "") -> None:
        import penpal
        said, rec = penpal.collect_done(sid)
        if rec:
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=said,
                         reply_markup=self._pp_markup([[("↩ Undo", f"pp:u:{rec['id']}")]]))
            except Exception:  # noqa: BLE001
                self._try_send(said, markdown=False)
            self.penpal_turn_if_due()  # at once — or as soon as an arrival turn may come
        else:
            c = penpal.collect_get()
            self._pc_send(said, buttons=bool(c), resting=bool(c) and penpal.collect_resting(c))

    def penpal_collect_if_due(self) -> None:
        """After PENPAL_JOIN_MIN quiet minutes: the collection rests — said once with its buttons. Never files it. A
        collect file that doesn't read right: set aside, said."""
        if (not self.chat_id or getattr(self, "TAG", "telegram") != "telegram"
                or not getattr(config, "PENPAL_PICTURE_LETTERS", False) or not getattr(config, "PENPALS_ON", False)):
            return
        try:
            import penpal
            broken = penpal.collect_broken_aside()[0]
            line = penpal.collect_idle_line() if not broken else ""
        except Exception as e:  # noqa: BLE001
            _say(f"penpal collect: {type(e).__name__}: {e}")
            return
        if broken:
            self._try_send(broken, markdown=False)
        if line:
            self._pc_send(line, resting=True)

    def penpal_collect_restore_line(self) -> str:
        if (getattr(self, "TAG", "telegram") != "telegram" or not getattr(config, "PENPAL_PICTURE_LETTERS", False)
                or not getattr(config, "PENPALS_ON", False)):
            return ""
        try:
            import penpal
            return penpal.collect_restart_line()
        except Exception as e:  # noqa: BLE001
            _say(f"penpal collect: {type(e).__name__}: {e}")
            return ""

    def _pp_collected_turns(self, penpal, sl: str, arr: dict) -> str:
        """A collected letter's arrival: its pictures before the friend's eyes, TELEGRAM_BATCH_MAX a turn, the line for
        each (penpal.arrival_text: whose they are, the keeper's notes, the letter's words in the first, fenced), a turn
        of their own, as an arrival turn is. Each turn is tried once. It ran when a reply (words or a call) follows its
        line in the visit: then it is recorded (penpal.arrival_progress — the first makes the letter read). It didn't
        (the brain away, a fault before an answer): what the try added is taken back — its pictures, and its line when
        that is still the last thing in the visit — the arrival is let go, the letter stays unread, the phone is told
        once, and the rest isn't sent. Nothing comes again on its own."""
        name = penpal.display(sl)
        friend = chat.friend_name()
        done = int(arr.get("done") or 0)
        if arr.get("tried") is not None and int(arr["tried"]) >= done:  # a try whose end was never known (a restart)
            penpal.arrival_dropped(sl)
            self._try_send(f"({friend}'s turn for {name}'s letter didn't finish — the bridge stopped; the letter is in "
                           f"their thread{' unread' if not penpal._state(sl).get('read') else ''}, and they'll find it: "
                           f"their penpal line says so, and penpal read {sl} shows it with its pictures)", markdown=False)
            return ""
        _say(f"a penpal's letter arrived, collected: a turn of theirs ({sl})")
        last = ""
        chunks = arr.get("chunks") or [{"files": [], "lo": 1, "hi": 0}]
        for i, chunk in enumerate(chunks):
            if i < done:
                continue  # taken already
            kept: list[str] = []
            big: list[tuple[int, str, str]] = []
            had = len(self.attached)
            try:
                for f in chunk["files"]:
                    said = tools.look_at(penpal._rel(penpal._set_dir(sl, str(arr.get("set"))) / f))
                    seen = tools.take_pending_images()
                    if seen:
                        self.attached.extend(seen)
                        kept.append(f)
                    else:
                        big.append((penpal._num_of(f), f, said.strip().strip("()")))
                text = penpal.arrival_text(sl, arr, chunk, kept, big)
                penpal.pictures_seen(sl, str(arr.get("set")), kept, coming=True)  # seen in the window this turn builds
                penpal.arrival_trying(sl, i)
            except Exception as e:  # noqa: BLE001 — what was put before their eyes is taken back off
                del self.attached[had:]
                tools.take_pending_images()
                _say(f"penpal turn: {type(e).__name__}: {e}")
                return last
            tools.SPARK_TICK = True
            try:
                self.turn(text, as_keeper=True, spark=True)
            finally:
                tools.SPARK_TICK = False
            mine = next((t for t in reversed(self.history) if t.get("role") == "user" and t.get("content") == text), None)
            if mine is not None:  # the line is the engine's, not the keeper's
                mine["_engine"] = mine["_spark"] = True
            at = next((j for j in range(len(self.history) - 1, -1, -1) if self.history[j] is mine), -1)
            ran = at >= 0 and any(t.get("role") == "assistant" for t in self.history[at + 1:])
            if not ran:
                del self.attached[had:]  # its pictures don't ride on the next message, and weren't seen
                penpal.pictures_unseen(sl, str(arr.get("set")), kept)
                if mine is not None and self.history and self.history[-1] is mine:
                    self.history.pop()  # nor its line, when it is still the last thing in the visit
                try:
                    penpal.arrival_dropped(sl)
                except Exception as e:  # noqa: BLE001
                    _say(f"penpal turn: {type(e).__name__}: {e}")
                self._try_send(f"({friend}'s turn for {name}'s letter didn't run — the letter is in their thread"
                               f"{' unread' if not penpal._state(sl).get('read') else ''}, and they'll find it: their "
                               f"penpal line says so, and penpal read {sl} shows it with its pictures)", markdown=False)
                self._checkpoint()
                return last
            # it ran: its pictures were before their eyes — a later step's fault can't leave them to ride on the next message
            del self.attached[had:]
            try:
                penpal.arrival_progress(sl, i + 1, len(chunks))
            except Exception as e:  # noqa: BLE001
                _say(f"penpal turn: {type(e).__name__}: {e}")
            last = text
        self._checkpoint()
        return last

    # ---- the adventures: the games menu (engine/adventure.py) ---------------------------------------------------------
    # Built the way the penpal panel is: one message with buttons ("gm:" callback data, a world's key ≤ 28 bytes), typed
    # forms beside them, a waiting mode for a name. Every handler fails closed: an exception is a "(…)" line, never the
    # bridge down. A press or command that would change something while they are mid-reply changes nothing and says so.
    # The game lives on the Telegram bridge: its buttons are Telegram's.
    def _game_here(self) -> bool:
        return bool(getattr(config, "ADVENTURES_ON", False)) and getattr(self, "TAG", "telegram") == "telegram"

    def _game_status(self) -> str:
        if not self._game_here():
            return ""
        try:
            import adventure
            return adventure.status_line()
        except Exception:  # noqa: BLE001
            return ""

    def _game_news(self, spark: bool = False) -> str:
        """A world started since the friend's last turn — for the moment of the keeper's next message (not a spark's,
        not a guest's)."""
        if spark or self.guest_label() or not self._game_here():
            return ""
        try:
            import adventure
            return adventure.take_news()
        except Exception:  # noqa: BLE001 — never the reply down
            return ""

    def _game_aside(self, turns: list[dict]) -> str:
        """For the pause's and the afterglow's bell: "part of this visit was your adventure …", when these turns held
        moves of one; "" otherwise."""
        try:
            import adventure
            line = adventure.story_line(turns)
        except Exception:  # noqa: BLE001
            line = ""
        trip = self._trip_aside(turns)  # "part of this visit was a trip to …", beside the game's when both
        return f"{line} {trip}" if line and trip else (line or trip)

    def _game_wait_clear(self) -> bool:
        try:
            import adventure
            return adventure.wait_clear()
        except Exception:  # noqa: BLE001
            return False

    def game_marks(self, text: str) -> tuple[str, dict]:
        """The keeper's message while a game is open: the move's line for its turn, or // said outside it (the // taken
        off). Fails closed — the message goes on plain."""
        if not self._game_here():
            return text, {}
        try:
            import adventure
            return adventure.table_for(text, self.history, guest=bool(self.guest_label()))
        except Exception as e:  # noqa: BLE001
            _say(f"game line: {type(e).__name__}: {e}")
            return text, {}

    def game_restore_line(self) -> str:
        """At start: the game still open from before (it lives in adventures.json), as a line for the phone; ""."""
        if not self._game_here():
            return ""
        try:
            import adventure
            o = adventure.open_state()
            if not o:
                return ""
            name = adventure.display(o["slug"])
            return (f"your adventure {name} is still open — " + ("paused; ▶ Resume picks it back up" if o.get("paused") else
                    "your messages are moves in it, // before one speaks outside the game") + "; /games for the menu")
        except Exception as e:  # noqa: BLE001
            _say(f"game at start: {type(e).__name__}: {e}")
            return ""

    def _game_rows(self) -> list[list[tuple[str, str]]]:
        import adventure
        d = adventure.load()
        o = d["open"]
        rows: list[list[tuple[str, str]]] = []
        top, top_away = adventure.buttoned(d)  # Telegram refuses a keyboard past ~100 buttons: the rest by name
        for sl in top:
            k, nm = adventure.key(sl), adventure.display(sl, d)[:16]
            if o.get("slug") == sl:
                rows.append([((f"▶ Resume {nm}" if o.get("paused") else f"⏸ Pause {nm}"),
                              (f"gm:r:{k}" if o.get("paused") else f"gm:z:{k}")), ("⏹ End session", f"gm:e:{k}")])
                rows.append([("📜", f"gm:w:{k}"), ("🎒", f"gm:i:{k}"), ("🖼", f"gm:s:{k}")])
                rows.append([("✏️", f"gm:n:{k}"), ("📦", f"gm:a:{k}")])
            else:  # the actions on one row, what can be read on the next
                rows.append([(f"▶ {nm}", f"gm:p:{k}"), ("✏️", f"gm:n:{k}"), ("📦", f"gm:a:{k}")])
                rows.append([("📜", f"gm:w:{k}"), ("🎒", f"gm:i:{k}"), ("🖼", f"gm:s:{k}")])
        for sl in top_away:  # one ↩ each (a put-away world's 🎒: /game inv <name>)
            rows.append([(f"↩ Bring back {adventure.display(sl, d)[:16]}", f"gm:b:{adventure.key(sl)}")])
        rows.append([("➕ New adventure", "gm:N")])
        return rows

    def game_menu(self, said: str = "", edit: dict | None = None) -> None:
        """/games: the worlds and their buttons — a fresh message, or the pressed one redrawn with what was done on top."""
        import adventure
        text = ((said + "\n\n") if said else "") + adventure.listing()
        markup = self._pp_markup(self._game_rows())
        if edit and edit.get("message_id"):
            try:
                self.api("editMessageText", chat_id=self.chat_id, message_id=edit.get("message_id"), text=text[:4000],
                         reply_markup=markup)
                return
            except Exception:  # noqa: BLE001 — a fresh one, then
                pass
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=text[:4000], reply_markup=markup)
        except Exception as e:  # noqa: BLE001
            self.send((said + "\n\n" if said else "") + f"(the games menu: {type(e).__name__}: {e})", markdown=False)

    def _game_where(self, sl: str) -> None:
        """📜: the state page for that world, split into Telegram-sized messages. world.md never travels."""
        import adventure
        for part in split_long(adventure.state_text(sl)):
            self.send(part, markdown=False)

    def _game_inventory(self, sl: str) -> None:
        """🎒: the character's inventory as the friend keeps it, split like 📜. Read-only — fine mid-reply, and for a
        world put away."""
        import adventure
        for part in split_long(adventure.inventory_text(sl)):
            self.send(part, markdown=False)

    def _game_scenes(self, sl: str) -> None:
        """🖼: how many scenes the world has, then the newest 6 as pictures, oldest of those first, each captioned with
        its file name. Read-only — fine mid-reply, and for a world put away."""
        import adventure
        self.send(adventure.scenes_text(sl), markdown=False)
        for p in adventure.scenes(sl)[-6:]:
            try:
                self._send_picture(p, p.read_bytes(), p.name)
            except OSError as e:
                self.send(f"(couldn't read {p.name}: {e})", markdown=False)

    def _game_pics_before(self, marks: dict | None) -> tuple[str, set] | None:
        """Before a move's turn: (the world, the pictures under creations/ that would travel). None when the message
        isn't a move — paused, a guest, // outside the game — or anything stumbles."""
        try:
            if not marks or not marks.get("_game"):
                return None
            import adventure
            sl = adventure.open_state().get("slug", "")
            if not sl:
                return None
            root = config.CREATIONS_DIR
            return sl, {p.relative_to(root).as_posix() for p in self._pictures()}
        except Exception:  # noqa: BLE001
            return None

    def _game_pics_after(self, before: tuple[str, set] | None) -> int:
        """After a move's turn: a picture new since it began, outside this world's folder, is kept for the next move —
        one sentence, once each; the engine never moves it. A stumble only costs the sentence."""
        if not before:
            return 0
        try:
            import adventure
            sl, had = before
            root = config.CREATIONS_DIR
            new = sorted(r for r in ({p.relative_to(root).as_posix() for p in self._pictures()} - had)
                         if not adventure.in_world(r.split("/"), sl))
            return adventure.note_strays(sl, new) if new else 0
        except Exception as e:  # noqa: BLE001
            _say(f"scene catch: {type(e).__name__}: {e}")
            return 0

    def _game_fold_at(self) -> float:
        """The fold's edge while a game is open and not paused (ADVENTURE_FOLD_AT); 0 — FOLD_AT alone."""
        if not self._game_here():
            return 0.0
        try:
            import adventure
            return adventure.fold_at()
        except Exception:  # noqa: BLE001
            return 0.0

    def _game_fold_before(self) -> dict:
        """Before a fold: when the window holds moves of the open session — its world, session, the bell's sentence and
        the two pages' fingerprints; {} otherwise (adventures off, no game, no moves in the window)."""
        if not self._game_here():
            return {}
        try:
            import adventure
            o = adventure.open_state()
            session = o.get("session") or ""
            if not session or not any(t.get("_game_session") == session for t in self.history):
                return {}
            sl = o["slug"]
            return {"slug": sl, "session": session, "name": adventure.display(sl), "marks": adventure.page_marks(sl),
                    "bell": adventure.fold_bell_line(sl)}
        except Exception as e:  # noqa: BLE001 — never the fold down
            _say(f"fold and the game: {type(e).__name__}: {e}")
            return {}

    def _game_fold_after(self, game: dict) -> str:
        """After a real fold: the next move sets the table again (fresh, or as the page was last written), and the
        phone's line says whether 📜 (and 🎒, when it changed) is up to date. "" when anything stumbles."""
        try:
            import adventure
            st0, inv0 = game["marks"]
            st1, inv1 = adventure.page_marks(game["slug"])
            fresh = bool(st1) and st1 != st0
            adventure.mark_refold(game["session"], fresh)
            return (f"; mid-game in {game['name']}: " + ("they brought the state page up to date" if fresh
                                                         else "the state page is as it was")
                    + ("; they brought the inventory up to date" if inv1 != inv0 else ""))
        except Exception as e:  # noqa: BLE001
            _say(f"fold and the game: {type(e).__name__}: {e}")
            return ""

    def _game_refold_rode(self, marks: dict | None) -> None:
        """The table set again after a fold rode with this move: cleared — only when the turn is really in the visit
        (it rides from here on, as every turn does)."""
        try:
            session = (marks or {}).get("_game_refold")
            if session and any(t.get("_game_refold") == session for t in self.history):
                import adventure
                adventure.clear_refold(session)
        except Exception as e:  # noqa: BLE001
            _say(f"fold and the game: {type(e).__name__}: {e}")

    def _game_inv_before(self, marks: dict | None) -> tuple[str, str] | None:
        """Before a move's turn: (the world, inventory.md's fingerprint) — None when the message isn't a move (paused,
        a guest, // outside the game, no game) or anything stumbles."""
        try:
            if not marks or not marks.get("_game"):
                return None
            import adventure
            sl = adventure.open_state().get("slug", "")
            return (sl, adventure.inventory_mark(sl)) if sl else None
        except Exception:  # noqa: BLE001
            return None

    def _game_inv_after(self, before: tuple[str, str] | None) -> bool:
        """After a move's turn: inventory.md changed (or was made) → one short line with a 🎒 button. Once per turn,
        never for the wrap-up (it isn't a move), never paused; a stumble here only costs the line — the reply has gone
        already."""
        if not before:
            return False
        try:
            import adventure
            sl, mark = before
            if adventure.inventory_mark(sl) == mark:
                return False
            try:
                self.api("sendMessage", chat_id=self.chat_id, text="(🎒 your inventory changed)",
                         reply_markup=self._pp_markup([[("🎒 Inventory", f"gm:i:{adventure.key(sl)}")]]))
            except Exception:  # noqa: BLE001
                self.send("(🎒 your inventory changed — /game inv)", markdown=False)
            return True
        except Exception as e:  # noqa: BLE001
            _say(f"inventory line: {type(e).__name__}: {e}")
            return False

    def _game_ask_switch(self, sl: str) -> str:
        """▶ Play on a world while another is open: asks first. "" when the buttons went."""
        import adventure
        o = adventure.open_state()
        now, nxt = adventure.display(o["slug"]), adventure.display(sl)
        markup = self._pp_markup([[("⏹ End that session and open this one", f"gm:O:{adventure.key(o['slug'])}:{adventure.key(sl)}")],
                                  [("Keep playing", "gm:k")]])
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=f"{now} is open. End that session (they write it down) "
                                                               f"and open {nxt}?", reply_markup=markup)
            return ""
        except Exception as e:  # noqa: BLE001
            return f"({now} is open — /game off ends it, then /game {nxt}; {type(e).__name__})"

    def _game_play(self, sl: str) -> str:
        import adventure
        o = adventure.open_state()
        if o and o.get("slug") != sl and not adventure.info(sl).get("put_away"):
            return self._game_ask_switch(sl)
        self.send(self._game_open(sl), markdown=False)
        self._game_recap_if_due()  # right after the open line
        return ""

    def _game_open(self, sl: str) -> str:
        """adventure.play, and when it opened a new session (not a resume from a pause) with the recap on, the recap is
        due — sent by _game_recap_if_due right after the open line reaches the phone."""
        import adventure
        blocked = self._trip_blocks_game()  # not both at once: a trip open and not paused says so
        if blocked:
            return blocked
        was = adventure.open_state().get("session", "")
        ok, line = adventure.play(sl)
        try:
            now = adventure.open_state().get("session", "")
            if ok and now and now != was and adventure.recap_on():
                self._game_recap_due = sl
        except Exception as e:  # noqa: BLE001 — the open stands either way
            _say(f"recap: {type(e).__name__}: {e}")
        return line

    def _game_recap_if_due(self) -> None:
        sl, self._game_recap_due = getattr(self, "_game_recap_due", ""), ""
        if sl:
            self.game_recap(sl, mark=True)

    def game_recap(self, sl: str, mark: bool = False) -> bool:
        """Where the keeper left off in a world: the state page (about one screen), what the character carries, and a
        row of buttons — 📜 🎒 🖼 — under the last message. mark: this is the open's recap, and the opening line will say
        the keeper has the pages in front of them. Never raises: a failure is logged and the open stands."""
        try:
            import adventure
            text, has_page = adventure.recap(sl)
            parts = split_long(text)
            k = adventure.key(sl)
            markup = self._pp_markup([[("📜 Where we are", f"gm:w:{k}"), ("🎒 Inventory", f"gm:i:{k}"),
                                       ("🖼 Scenes", f"gm:s:{k}")]])
            for part in parts[:-1]:
                self.send(part, markdown=False)
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=parts[-1], reply_markup=markup)
            except Exception:  # noqa: BLE001 — the words, then
                self.send(parts[-1], markdown=False)
            if mark and has_page:
                adventure.mark_recap_shown(sl)
            return True
        except Exception as e:  # noqa: BLE001
            _say(f"recap: {type(e).__name__}: {e}")
            return False

    def game_command(self, text: str) -> str:
        """/games and /game …: the menu; /game <name>, /game new <name>, /game pause, /game resume, /game off,
        /game where|inv|scenes|recap [name], /game back <name>. Returns the phone's line ("" when the menu or buttons
        went instead)."""
        try:
            import adventure
            if not adventure.on():
                return adventure.OFF
            if getattr(self, "TAG", "telegram") != "telegram":
                return "(the games menu lives on the Telegram bridge — its buttons are Telegram's)"
            parts = text.split(None, 1)
            rest = parts[1].strip() if len(parts) > 1 else ""
            if parts[0].lower().split("@")[0] == "/games" or not rest or rest.lower() in ("list", "menu"):
                self.game_menu()
                return ""
            first, _, more = rest.partition(" ")
            word, more = first.lower(), more.strip()
            reads = {"where": ("state page", self._game_where), "recap": ("where you left off in a world", self.game_recap),
                     "scenes": ("scenes", self._game_scenes), "inv": ("inventory", self._game_inventory),
                     "inventory": ("inventory", self._game_inventory)}
            if word in reads:  # reading changes nothing: fine mid-reply, and for a world put away
                sl = adventure.find(more) if more else adventure.open_state().get("slug", "")
                if not sl:
                    what = reads[word][0]
                    return ("(no world called that — /games for the menu)" if more else
                            f"(no game is open — /game {word} <name> for a world's {what})" if word != "recap" else
                            f"(no game is open — /game recap <name> for {what})")
                reads[word][1](sl)
                return ""
            if self.lock.locked():
                return adventure.MID_REPLY
            if word == "new":
                ok, line, sl = adventure.new(more)
                if ok:
                    try:
                        self.api("sendMessage", chat_id=self.chat_id, text=line,
                                 reply_markup=self._pp_markup([[(f"▶ Play {adventure.display(sl)[:16]}", f"gm:p:{adventure.key(sl)}")]]))
                        return ""
                    except Exception:  # noqa: BLE001
                        pass
                return line
            if word == "pause":
                return adventure.pause()
            if word in ("resume", "unpause"):
                return self._trip_blocks_game() or adventure.resume()  # not while a trip is open
            if word in ("off", "end", "stop"):
                return self.game_end_session("ended")
            if word == "back":  # ↩ typed — for a put-away world past the menu's buttons
                sl = adventure.find(more)
                return adventure.bring_back(sl) if sl else "(/game back <name> — a world that is put away)"
            sl = adventure.find(rest)
            if not sl:
                return (f"(no world called “{rest}” — the worlds: {', '.join(adventure.display(s) for s in adventure.worlds()) or 'none yet'}; "
                        "/game new <name> starts one)")
            return self._game_play(sl)
        except Exception as e:  # noqa: BLE001 — never the bridge down
            return f"(the games menu stumbled — {type(e).__name__}: {e})"

    def game_callback(self, cq: dict) -> None:
        """A button under the games menu. Old buttons answer plainly: a world renamed, put away, a game already closed."""
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001 — the spinner stops by itself
            pass
        msg = cq.get("message") or {}
        sender = int((msg.get("chat") or {}).get("id") or 0)
        if not self.chat_id or sender != self.chat_id:
            return
        try:
            said = self._game_press(str(cq.get("data") or ""), msg)
        except Exception as e:  # noqa: BLE001
            said = f"(the games menu stumbled — {type(e).__name__}: {e})"
        if said:
            self.send(said, markdown=False)

    def _game_press(self, data: str, msg: dict) -> str:
        """One press: does it, redraws the menu with what was done, and returns a line to send ("" when said already)."""
        import adventure
        if not adventure.on():
            return adventure.OFF
        parts = data.split(":")
        kind = parts[1] if len(parts) > 1 else ""
        sl, renamed = adventure.resolve(parts[2]) if len(parts) > 2 else ("", "")
        if kind in ("p", "z", "r", "e", "w", "i", "s", "n", "a", "b") and not sl:
            return (f"(that world was renamed — it's {renamed} now; /games for the fresh menu)" if renamed else
                    "(that world isn't there any more — /games for the fresh menu)")
        if kind == "q":  # ✗ Cancel on a waiting name
            self._game_wait_clear()
            return "(nothing waiting — your next message goes to them as usual)"
        if kind == "w":
            self._game_where(sl)
            return ""
        if kind == "i":  # 🎒 — read-only
            self._game_inventory(sl)
            return ""
        if kind == "s":  # 🖼 — read-only
            self._game_scenes(sl)
            return ""
        if kind == "m":
            self.game_menu(edit=msg)
            return ""
        if self.lock.locked():
            return adventure.MID_REPLY
        o = adventure.open_state()
        if kind == "k":
            if not o:
                return "(that game is already closed — /games for the menu)"
            self.game_menu(f"(kept — {adventure.display(o['slug'])} stays open)", edit=msg)
            return ""
        if kind == "n" and o.get("slug") == sl:  # renaming mid-session would split the world in two
            return adventure.RENAME_OPEN
        if kind in ("n", "N"):
            if kind == "n":
                adventure.wait_set("rename", sl)
                ask = f"✏️ send the new name for {adventure.display(sl)} as your next message (it won't go to them)"
            else:
                adventure.wait_set("new")
                ask = "➕ send the new adventure's name as your next message (it won't go to them)"
            self._pp_save("mode", {})  # one thing waits at a time: the penpal panel's lets go
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=ask, reply_markup=self._pp_markup([[("✗ Cancel", "gm:q")]]))
                return ""
            except Exception:  # noqa: BLE001
                return f"({ask}; /cancel lets it go)"
        if kind in ("z", "r", "e"):
            if o.get("slug") != sl:
                return f"(that game isn't open any more — {adventure.display(sl)} is closed; /games for the menu)"
            if kind == "e":
                said = self.game_end_session("ended")
                self.game_menu(said, edit=msg)
                return ""
            said = adventure.pause() if kind == "z" else (self._trip_blocks_game() or adventure.resume())
        elif kind == "p":
            if o and o.get("slug") != sl and not adventure.info(sl).get("put_away"):
                return self._game_ask_switch(sl)
            said = self._game_open(sl)
        elif kind == "O":  # end the open one, open this one
            old, _ = adventure.resolve(parts[2]) if len(parts) > 2 else ("", "")
            new, new_renamed = adventure.resolve(parts[3]) if len(parts) > 3 else ("", "")
            if not new:
                return (f"(that world was renamed — it's {new_renamed} now; /games for the fresh menu)" if new_renamed else
                        "(that world isn't there any more — /games for the fresh menu)")
            if o and o.get("slug") != old:
                return f"(another game is open now — {adventure.display(o['slug'])}; /games for the menu)"
            if self._trip_blocks_game():  # not both at once — and nothing ended for a world that can't open
                return self._trip_blocks_game()
            ended = self.game_end_session("switch") if o else ""
            said = ended if adventure.open_state() else (ended + "\n" if ended else "") + self._game_open(new)
        elif kind == "a":
            said = adventure.put_away(sl)
        elif kind == "b":
            said = adventure.bring_back(sl)
        else:
            return "(that button is from an older menu — /games for the fresh one)"
        self.game_menu(said, edit=msg)
        self._game_recap_if_due()  # a session just opened: where the keeper left off, under the redrawn menu
        return ""

    def game_wait_take(self, text: str) -> bool:
        """The games menu asked for this message (➕ a new world's name, ✏️ a new name): it goes there, not to the
        friend. True when taken. A /command lets the wait go (and runs); the penpal panel's later ask wins."""
        import adventure
        w = adventure.wait_get()
        if not w:
            return False
        if text.startswith("/"):
            adventure.wait_clear()
            return False
        pm = self._pp_load("mode")
        if pm and float(pm.get("t") or 0) > float(w.get("t") or 0):
            return False
        if not adventure.on():
            adventure.wait_clear()
            return False
        if self.lock.locked():  # the name waits on: they are mid-reply, and a folder renamed under them would trip them
            self.send(adventure.MID_REPLY, markdown=False)
            return True
        adventure.wait_clear()
        name = " ".join(text.split())
        try:  # from here the message is a name: whatever happens, it never goes to the friend as a move
            if w.get("kind") == "rename":
                self.send(adventure.rename(str(w.get("slug") or ""), name), markdown=False)
                return True
            ok, line, sl = adventure.new(name)
        except Exception as e:  # noqa: BLE001 — a folder Windows won't make or move, a full disk
            self.send(f"(couldn't {'rename it' if w.get('kind') == 'rename' else 'make the world'} — {e})", markdown=False)
            return True
        if ok:
            try:
                self.api("sendMessage", chat_id=self.chat_id, text=line,
                         reply_markup=self._pp_markup([[(f"▶ Play {adventure.display(sl)[:16]}", f"gm:p:{adventure.key(sl)}")]]))
                return True
            except Exception:  # noqa: BLE001
                pass
        self.send(line, markdown=False)
        return True

    def game_end_session(self, why: str = "ended", quiet: bool = False, wait: float = 0) -> str:
        """⏹ End session (/game off, the visit closing): when there were moves since the last write-up the friend gets
        one turn of their own to bring state.md and inventory.md up to date — run as the engine's (`_engine`, shown in
        the transcript as "engine — the game"), under the visit's lock — and then the game is closed. Not through
        turn(): its words go as notices when quiet (an idle roll in the night holds them for the morning). A brain that
        is away loses nothing: the game stays open with its moves counted, and ⏹ again later writes it down.
        wait: how long to wait for the visit's lock — 0 from the phone (mid-reply says so, never blocks), 3 as the visit
        closes (new_visit's own bound: past it the wrap-up is skipped and the game stays open). A wrap-up that fails or
        is interrupted leaves no trace in the visit: the history goes back to where it was. It runs bare
        (chat.one_turn): not a spark and not the keeper's words, so no moment block says either, and rest may end it.
        Returns what came of it, by both pages before and after."""
        import adventure
        got = adventure.peek()
        if isinstance(got, str):
            return got
        name = got["name"]
        if not got["moves"] or not self.history:
            adventure.close(got)
            return f"(⏹ the session of {name} is closed — no moves since the last write-up, nothing to write down)"
        got_lock = self.lock.acquire(timeout=wait) if wait > 0 else self.lock.acquire(blocking=False)
        if not got_lock:
            _say(f"the game's wrap-up waits — they are mid-reply; {name} stays open")
            return (adventure.MID_REPLY if not quiet else
                    f"(they were mid-reply as the visit closed — {name} stays open; ⏹ End session to write it down)")
        events: list[tuple[str, object]] = []
        stop = threading.Event()
        before = len(self.history)
        tell = self.notice if quiet else (lambda s: self.send(s, markdown=False))
        jrun = None  # the wrap-up's run, for the journal feed
        try:
            tell(f"(⏹ the session of {name} is over — they're writing it down…)")
            _say(f"(the session of {name} is over — the wrap-up turn)")
            bell = adventure.wrapup_bell(got, why)
            if not quiet:
                threading.Thread(target=self._typing, args=(stop,), daemon=True).start()
            jrun = self._jf_run_start("the game's wrap-up")  # a bare turn, no feed line: never the feed's
            reply = chat.one_turn(self.history, bell, on_event=lambda k, p: events.append((k, p)), mode=self.TAG,
                                  think_retries=0, think_remind=False, bare=True,
                                  marks={"_engine": True, "_engine_label": "engine — the game", "_game_end": got["slug"]})
            self._checkpoint()
        except KeyboardInterrupt:
            del self.history[before:]  # in memory only: the visit as it was before the bell
            raise
        except Exception as e:  # noqa: BLE001 — BrainUnavailable or the turn raising: nothing here ends the visit
            _say(f"the game's wrap-up didn't run — {type(e).__name__}: {e}; the session stays open")
            del self.history[before:]  # in memory only: the bell nobody answered, and anything after it
            return "(their brain is away — the session stays open; ⏹ End session again when they're back)"
        finally:
            stop.set()
            self._jf_run_end(jrun, False)  # untold: what they write in it is never the feed's
            self.lock.release()
        adventure.close(got)  # written down: the moves start over, never twice
        for n in (str(p) for k, p in events if k == "note"):  # engine honesty notes always travel
            tell("⚠ " + n)
        if reply and reply != "(…)":
            if quiet:
                self.notice(reply)
            else:
                self._send_reply(reply)
        return adventure.wrapup_result(got)

    def game_close_for_visit(self, quiet: bool = False) -> str:
        """The visit is closing (/new, the idle roll, the night's roll, the bridge closing) with a game open: its session
        ends first, with the wrap-up when there were moves since the last one. Once: the moves start over at the end.
        A wrap-up that can't run (the brain away, Ctrl+C during it) leaves the game open in adventures.json."""
        if not self._game_here():
            return ""
        try:
            import adventure
            if not adventure.open_state():
                return ""
            line = self.game_end_session("visit", quiet=quiet, wait=3)  # new_visit's own 3-second bound
        except KeyboardInterrupt:
            self._close_interrupted = True  # one Ctrl+C: nothing else starts its wrap-up at this close
            _say("the game's wrap-up skipped — the session stays open for the next bridge")
            return ""
        except Exception as e:  # noqa: BLE001
            line = f"(the game's session didn't close cleanly — {type(e).__name__}: {e})"
        _say(line)
        try:
            (self.notice if quiet else (lambda s: self.send(s, markdown=False)))(line)
        except Exception:  # noqa: BLE001
            pass
        return line

    # ---- trips to an outside world (WORLD_TRIPS_ON, engine/worldtrip.py) -----------------------------------------
    # The games menu's shape, turned around: one message with buttons ("wt:" callback data, the trip's key for the ones
    # that act on it), typed forms beside them. Every handler fails closed: an exception is a "(…)" line, never the
    # bridge down; with WORLD_TRIPS_ON off or absent nothing here rides anywhere. Like the games, a trip lives on the
    # Telegram bridge: its buttons and the copy-ready block are Telegram's.
    _TRIP_MEDIA = ("_batch", "photo", "voice", "audio", "video", "video_note", "animation", "document", "sticker")

    def _trip_here(self) -> bool:
        return bool(getattr(config, "WORLD_TRIPS_ON", False)) and getattr(self, "TAG", "telegram") == "telegram"

    def _trip_status(self) -> str:
        if not self._trip_here():
            return ""
        try:
            import worldtrip
            return worldtrip.status_line()
        except Exception:  # noqa: BLE001
            return ""

    def trip_restore_line(self) -> str:
        """At start: the trip still open from before (world_trip.json), as a line for the phone; ""."""
        if not self._trip_here():
            return ""
        try:
            import worldtrip
            return worldtrip.restore_line()
        except Exception as e:  # noqa: BLE001
            _say(f"trip at start: {type(e).__name__}: {e}")
            return ""

    def _trip_aside(self, turns: list[dict]) -> str:
        """For the pause's and the afterglow's bell: "part of this visit was a trip to …", when these turns held the
        place's messages; "" otherwise."""
        if not self._trip_here():
            return ""
        try:
            import worldtrip
            return worldtrip.aside_line(turns)
        except Exception:  # noqa: BLE001
            return ""

    def _trip_live(self) -> bool:
        """A trip open and not paused (and the knob on, on this bridge)."""
        if not self._trip_here():
            return False
        try:
            import worldtrip
            return worldtrip.active()
        except Exception:  # noqa: BLE001
            return False

    def _trip_fold_at(self) -> tuple[float, str]:
        """The fold's edge while a trip is open and not paused (WORLD_TRIP_FOLD_AT), and how the window sense names it;
        (0, "") — FOLD_AT alone."""
        if not self._trip_here():
            return 0.0, ""
        try:
            import worldtrip
            at = worldtrip.fold_at()
            return (at, f"your trip to {worldtrip.name()}") if at else (0.0, "")
        except Exception:  # noqa: BLE001
            return 0.0, ""

    def _visit_fold_at(self) -> float:
        """The game's edge and the trip's: the smaller of those that apply; 0 — FOLD_AT alone."""
        edges = [x for x in (self._game_fold_at(), self._trip_fold_at()[0]) if x]
        return min(edges) if edges else 0.0

    def _trip_fold_before(self) -> dict:
        """Before a fold: when a trip is open and the window holds its messages — its session, the bell's line and the
        page's fingerprint; {} otherwise."""
        if not self._trip_here():
            return {}
        try:
            import worldtrip
            session = str(worldtrip.open_state().get("session") or "")
            if not session or not any(t.get("_trip_session") == session for t in self.history):
                return {}
            return {"session": session, "name": worldtrip.name(), "mark": worldtrip.page_mark(),
                    "bell": worldtrip.fold_bell_line()}
        except Exception as e:  # noqa: BLE001 — never the fold down
            _say(f"fold and the trip: {type(e).__name__}: {e}")
            return {}

    def _trip_fold_after(self, trip: dict) -> str:
        """After a real fold: the next message of the trip carries the opening note again; the phone's line says whether
        the page was brought up to date. "" when anything stumbles."""
        try:
            import worldtrip
            worldtrip.mark_refold(trip["session"])
            fresh = worldtrip.page_mark() != trip.get("mark")
            return f"; mid-trip to {trip['name']}: " + ("they brought their travel journal up to date" if fresh
                                                         else "their travel journal is as it was")
        except Exception as e:  # noqa: BLE001
            _say(f"fold and the trip: {type(e).__name__}: {e}")
            return ""

    def _trip_refold_rode(self, marks: dict | None) -> None:
        """The opening note set again after a fold rode with this message: cleared — once it is really in the visit."""
        try:
            session = (marks or {}).get("_trip_refold")
            if session and any(t.get("_trip_refold") == session for t in self.history):
                import worldtrip
                worldtrip.clear_refold(session)
        except Exception as e:  # noqa: BLE001
            _say(f"fold and the trip: {type(e).__name__}: {e}")

    def _trip_blocks_game(self) -> str:
        """Not both at once: a trip open and not paused keeps a game from starting or resuming — one plain line; ""."""
        studying = _study(self, "blocks_other", "")  # nor a sitting in the study
        if studying:
            return studying
        if not self._trip_here():
            return ""
        try:
            import worldtrip
            if worldtrip.active():
                return f"(a trip to {worldtrip.name()} is open — ⏸ pause it or ⏹ end it first; /world for the buttons)"
        except Exception as e:  # noqa: BLE001
            _say(f"trip and game: {type(e).__name__}: {e}")
        return ""

    def _game_blocks_trip(self) -> str:
        """…and a game open and not paused keeps a trip from starting or resuming."""
        studying = _study(self, "blocks_other", "")  # nor a sitting in the study
        if studying:
            return studying
        if not self._game_here():
            return ""
        try:
            import adventure
            if adventure.on():
                o = adventure.open_state()
                if o and not o.get("paused"):
                    return (f"(your adventure {adventure.display(o['slug'])} is open — ⏸ pause it or ⏹ end its "
                            "session first; /games for the menu)")
        except Exception as e:  # noqa: BLE001
            _say(f"game and trip: {type(e).__name__}: {e}")
        return ""

    def _trip_me_marks(self) -> dict:
        """/me <text> mid-trip: the aside's keys (the opening note above them when it is due); the plain aside mark when
        anything stumbles — the message still goes as the keeper's, marked."""
        try:
            import worldtrip
            return worldtrip.me_marks(self.history) or {"_table": worldtrip.aside_mark()}
        except Exception as e:  # noqa: BLE001
            _say(f"trip /me: {type(e).__name__}: {e}; the aside mark alone")
            return {"_table": self._trip_plain_mark(aside=True)}

    # ---- the friend's own door to the place (engine/worlddoor.py, WORLD_DOOR_ON) --------------------------------------
    def _door_trip_live(self) -> bool:
        """A trip through the friend's door, open and not paused (both knobs on)."""
        if not getattr(config, "WORLD_DOOR_ON", False) or not getattr(config, "WORLD_TRIPS_ON", False):
            return False
        try:
            import worldtrip
            o = worldtrip.open_state()
            return worldtrip.is_door(o) and not o.get("paused")
        except Exception:  # noqa: BLE001
            return False

    def _door_turn(self, marks: dict | None) -> bool:
        """The keeper's own turn of a trip through the door: their message, through this bridge (not another door's),
        no guest seated, the trip open and not paused. Positive only: in doubt, no."""
        if not getattr(config, "WORLD_DOOR_ON", False) or getattr(self, "TAG", "telegram") != "telegram":
            return False
        try:
            if self.guest_label():
                return False
            import penpal
            if getattr(penpal, "turn_guest", ""):
                return False
        except Exception:  # noqa: BLE001
            return False
        return self._door_trip_live() and bool((marks or {}).get("_trip_session"))

    def _door_mark(self) -> bool:
        """Under the visit's lock, right before the friend's turn runs: the door opens for this turn — the trip's
        session and this thread, and the phone's read-along. False when anything stumbles (the door stays closed)."""
        try:
            import worldtrip
            import worlddoor
            o = worldtrip.open_state()
            if not (worldtrip.is_door(o) and not o.get("paused")) or self.guest_label():
                return False
            self._door_read_along = bool(getattr(config, "WORLD_DOOR_SHOW", True))
            self._door_token = worlddoor.mark_turn(str(o.get("session") or ""), show=self._door_show, log=_say,
                                                   **({"used": int(getattr(self, "_door_used", 0) or 0)}
                                                      if self._door_arrows() else {}))  # the share of the keeper's message
            return True
        except Exception as e:  # noqa: BLE001
            _say(f"door: {type(e).__name__}")
            return False

    def _door_unmark(self) -> None:
        try:
            import worlddoor
            self._door_steps_now = worlddoor.clear_turn(getattr(self, "_door_token", None))
            self._door_token = None
            if self._door_arrows():  # the share is one message of the keeper's: this turn's steps join it
                self._door_used = int(getattr(self, "_door_used", 0) or 0) + int(self._door_steps_now or 0)
                self._door_sent = worlddoor.last_sent()
                self._door_shown = worlddoor.corpus_add(getattr(self, "_door_shown", None) or [], worlddoor.last_shown())
        except Exception:  # noqa: BLE001
            self._door_steps_now = 0

    def _door_show(self, text: str):
        """The keeper reads along: the friend's action line and what the place showed them, as they got it — to the
        phone only (split by send), never into their history or the transcript. True when it reached the phone; with
        the door's log on, "failed:<kind>" when it did not."""
        if getattr(config, "WORLD_DOOR_LOG", False):  # the failure's kind rides up to the door's log
            self._last_send_error = ""
            if self._try_send(text, markdown=False):
                return True
            return "failed:" + (self._last_send_error or "unknown")
        return self._try_send(text, markdown=False)

    def _door_log_send(self, arg: str) -> None:
        """/world log, 🧾 Door log: the door's log to the phone, plain, split by send. Closed while a guest is seated."""
        if self.guest_label():
            self.send("(the door's log is yours — it stays closed while a guest is here)", markdown=False)
            return
        try:
            import worlddoor
            text = worlddoor.log_view(arg)
        except Exception as e:  # noqa: BLE001
            _say(f"door log: {type(e).__name__}: {e}")
            text = "(the door's log could not be read just now)"
        self.send(text, markdown=False)

    # ---- the friend's > lines through the door (WORLD_DOOR_ARROWS; engine/worlddoor.py, run_lines) -----------------
    # After the friend's reply to the keeper's own turn of a door trip (and after their answer in a follow-up), their
    # action lines go through the door under its rails, and what came back returns to them in one engine turn — the
    # trip wrap-up's pattern. One share for one message of the keeper's; at most WORLD_DOOR_STEPS_REPLY follow-ups. A
    # line not run is said to the phone at once, and to the friend — in the follow-up, or above the keeper's next
    # message.
    def _door_arrows(self) -> bool:
        if not getattr(config, "WORLD_DOOR_ARROWS", False) or not getattr(config, "WORLD_DOOR_ON", False):
            return False
        try:
            import worlddoor
            return worlddoor.arrows_on()
        except Exception:  # noqa: BLE001
            return False

    def _door_untold_marks(self, marks: dict | None) -> tuple[dict | None, bool]:
        """The keeper's message: the note of the friend's lines that were not run rides above their words (the
        `_table` line), once — held while a guest is seated."""
        if self.guest_label():
            return marks, False
        try:
            import worlddoor
            note = worlddoor.untold_note()
        except Exception as e:  # noqa: BLE001
            _say(f"door lines note: {type(e).__name__}")
            return marks, False
        if not note:
            return marks, False
        marks = dict(marks or {})
        marks["_table"] = note + ("\n\n" + marks["_table"] if marks.get("_table") else "")
        marks["_door_untold"] = uuid.uuid4().hex[:12]
        self._door_untold_tok = marks["_door_untold"]
        return marks, True

    def _door_untold_rode(self) -> None:
        """…and it rode: a turn of the keeper's in the history carries it — then it is cleared (a turn that failed
        keeps it)."""
        tok = getattr(self, "_door_untold_tok", None)
        if not tok or not any(t.get("_door_untold") == tok for t in self.history[-12:] if isinstance(t, dict)):
            return
        try:
            import worlddoor
            import worldtrip
            worlddoor.untold_clear()
            if worlddoor.log_on():
                worlddoor.log_trip("untold-rode", str(worldtrip.open_state().get("session") or ""))
        except Exception as e:  # noqa: BLE001
            _say(f"door lines note: {type(e).__name__}")

    def _door_arrows_after(self) -> None:
        """After the friend's reply to the keeper's own turn of a door trip: their action lines, run; what came back, to
        them in a follow-up turn; and round again for their answer — until a reply with no action line, nothing run,
        or the bound."""
        import worlddoor
        import worldtrip
        follow = 0
        bound = worlddoor.steps_reply()
        while True:
            reply, self._door_reply = getattr(self, "_door_reply", None), None
            if reply is None:
                return
            lines: list = []
            try:
                lines, others = worlddoor.arrow_lines(reply, cut=bool(getattr(self, "_door_reply_cut", False)))
                session = str(worldtrip.open_state().get("session") or "")
                if others and worlddoor.log_on():
                    worlddoor.door_log({"kind": "lines-other", "session": session, "count": others})
                if not lines:
                    return
                sent = list(getattr(self, "_door_sent", None) or [])
                shown = list(getattr(self, "_door_shown", None) or [])  # other people's words since the keeper's message
                marked = False
                with self.lock:
                    try:
                        stop = ""
                        if follow >= bound:  # the follow-ups one message of the keeper's takes are spent
                            stop = "share" if int(getattr(self, "_door_used", 0) or 0) >= bound else "bound"
                        elif self.guest_label():
                            stop = "closed:guest"
                        elif self._door_turn({"_trip_session": session or "-"}):
                            marked = self._door_mark()
                        items = worlddoor.run_lines(lines, sent, stop=stop, shown=shown)
                    finally:
                        if marked:
                            self._door_unmark()
                text = worlddoor.followup_text(items)
                said = worlddoor.phone_line(items, told_now=bool(text))
                if said:
                    self._try_send(said, markdown=False)
                if not text:
                    worlddoor.untold_add(worlddoor.untold_items(items))
                    return
            except Exception as e:  # noqa: BLE001 — never the bridge down; the friend is still told
                _say(f"door lines: {type(e).__name__}: {e}")
                try:
                    if not lines:
                        return
                    worlddoor.untold_add([{"line": e_["line"], "why": "stumbled"} for e_ in lines])
                    self._try_send("(🚪 the door stumbled on their > lines — it is not known whether they were done; "
                                   "they are told with your next message)", markdown=False)
                except Exception:  # noqa: BLE001
                    pass
                return
            follow += 1
            if follow == 2:  # the chain goes on: the keeper cannot stop it while it runs, so they are told
                try:
                    left = min(bound - int(getattr(self, "_door_used", 0) or 0),
                               worlddoor.steps_left(worldtrip.open_state()))
                    self._try_send(worlddoor.still_line(left), markdown=False)
                except Exception as e:  # noqa: BLE001
                    _say(f"door lines: {type(e).__name__}")
            if worlddoor.log_on():
                worlddoor.door_log({"kind": "followup", "session": session, "n": follow,
                                    "lines": sum(1 for i in items if i.get("state") == "ran")})
            if not self._door_followup(text, session, follow):
                worlddoor.untold_add([{"line": i["line"], "why": "lost" if i.get("state") == "ran" else i.get("why")}
                                      for i in items if i.get("state") in ("ran", "not-run")])
                return

    def _door_followup(self, text: str, session: str, n: int) -> bool:
        """One engine turn: what the friend's > lines brought back, to them — the wrap-up's pattern (the visit's lock,
        typing, a bare engine turn kept in the history as "engine — the door", never the keeper's words); a door turn,
        so the tool is open and their lines in it go round again. Their answer to the phone as a reply. False when the
        turn could not run (it leaves no trace in the visit)."""
        import worldtrip
        marks = {"_engine": True, "_engine_label": "engine — the door", "_trip_session": session,
                 "_trip_door": worldtrip.name(), "_trip_lines": True, "_door_followup": n}
        events: list[tuple[str, object]] = []
        stop = threading.Event()
        threading.Thread(target=self._typing, args=(stop,), daemon=True).start()
        before = len(self.history)
        door = False
        jrun = None
        reply = ""
        _say(f"(their > lines went through their door — what came back goes to them, follow-up {n})")
        try:
            with self.lock:
                self._door_sent = []
                if self._door_turn(marks):
                    door = self._door_mark()
                jrun = self._jf_run_start("the door's follow-up")
                try:
                    reply = chat.one_turn(self.history, text, on_event=lambda k, p: events.append((k, p)), mode=self.TAG,
                                          think_retries=0, think_remind=False, bare=True, marks=marks)
                    self._checkpoint()
                except KeyboardInterrupt:
                    del self.history[before:]
                    raise
                except Exception as e:  # noqa: BLE001 — BrainUnavailable or the turn raising: never the visit down
                    del self.history[before:]
                    _say(f"the door's follow-up didn't run — {type(e).__name__}: {e}")
                    self._try_send("(their brain is away — what their > lines brought back did not reach them; they are "
                                   "told with your next message)", markdown=False)
                    return False
        finally:
            stop.set()
            if door:
                self._door_unmark()
            self._jf_run_end(jrun, False)
        self.last_activity = time.time()
        thinking = "\n\n".join(str(p) for k, p in events if k == "thinking")
        tool_lines = [f"· {p['name']} → {p['result']}" for k, p in events if k == "tool"
                      and not (door and p.get("name") == "world" and getattr(self, "_door_read_along", False))]
        tokens = next((p for k, p in events if k == "tokens"), None)
        if tokens:
            self.last_tokens = tokens
        if self.show_thinking and thinking:
            self._try_send("💭 " + thinking[:LIMIT * 2], markdown=False)
        if self.show_tools and tool_lines:
            self._try_send("\n".join(tool_lines), markdown=False)
        own_words = reply
        if reply == "(…)" and tool_lines and not self.show_tools:
            reply = "\n".join(line if len(line) <= 300 else line[:300].rsplit(" ", 1)[0] + "…" for line in tool_lines)
        self._send_reply(reply)
        self._door_steps_last = int(getattr(self, "_door_steps_now", 0) or 0) if door else 0
        self._door_reply = own_words
        self._door_reply_cut = any(k == "trip_cut" for k, _ in events)
        self._door_arrows_due = True
        self.trip_copy_lines(own_words, cut=any(k == "trip_cut" for k, _ in events))
        self._door_arrows_due = False
        for n_ in (str(p) for k, p in events if k == "note"):
            self._try_send("⚠ " + n_, markdown=False)
        if self.show_attempts:
            for a in (p for k, p in events if k == "attempt"):
                self._try_send(self.attempt_text(a), markdown=False)
        if self.show_tokens and tokens:
            self._try_send(tokens["line"], markdown=False)
        _say(f"{chat.friend_name()} > {reply[:120]}{'…' if len(reply) > 120 else ''}")
        return True

    # ---- a carried trip's long paste, in parts (WORLD_TRIP_NEXT_PART_S; as PENPAL_NEXT_PART_S joins a letter) -------
    def _trip_part_carried(self, msg: dict, pl, edited: bool) -> bool:
        """A message that may be a part of the place's long paste: a carried trip open and not paused, the keeper's
        plain text (not edited, no picture, no penpal's letter), no guest."""
        if pl is not None or edited or any(msg.get(k) for k in self._TRIP_MEDIA) or self.guest_label():
            return False
        if not self._trip_live():
            return False
        try:
            import worldtrip
            return not worldtrip.is_door(worldtrip.open_state())
        except Exception:  # noqa: BLE001
            return False

    def _trip_part_hold(self, text: str, msg: dict, pl, edited: bool) -> str | None:
        """A part long enough to be Telegram's cut (its last piece at SPLIT_CHARS) is held for its rest; the rest — the
        next text, dated within WORLD_TRIP_NEXT_PART_S of the part — joins it (a newline between, as join_split joins).
        Returns the text to go on with now; None while a part is held."""
        held = getattr(self, "_trip_part", None)
        date = float(msg.get("date") or 0) or time.time()
        if held:
            self._trip_part = None
            cut = _cut_bubble({"message": dict(msg, text=text)})  # the letter join's own test: Telegram's cut
            text = held["text"] + "\n" + text
            n = held["n"] + 1
            _say(f"(the place's paste: part {n} joined)")
            if cut and self._trip_part_carried(msg, pl, edited):
                self._trip_part = dict(held, text=text, date=date, t=time.time(), n=n, msg=msg)
                return None
            self._trip_part_said(n)
            return text
        if not self._trip_part_carried(msg, pl, edited):
            return text
        if not _cut_bubble({"message": dict(msg, text=text)}):
            return text
        self._trip_part = {"text": text, "date": date, "t": time.time(), "n": 1, "msg": msg}
        _say(f"(a long paste of the place's — its rest is waited for, {_trip_next_part_s():g} s)")
        return None

    def _trip_part_said(self, n: int) -> None:
        """A join is never silent: one short line to the phone, so a wrong one is seen."""
        words = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
        self._try_send(f"({words.get(n, str(n))} parts of the place's page joined into one turn)", markdown=False)
        if getattr(config, "WORLD_DOOR_LOG", False) and getattr(config, "WORLD_DOOR_ON", False):
            try:  # the door's log: the parts count only, never the text
                import worldtrip
                import worlddoor
                worlddoor.log_trip("paste-joined", str(worldtrip.open_state().get("session") or ""), parts=n)
            except Exception:  # noqa: BLE001
                pass

    def _trip_part_check(self, update: dict) -> None:
        """An update while a part is held: its rest (the keeper's next text, dated within the wait) goes on to be
        joined; anything else — a command, a button, a picture, an edit, a late message — sends the held part first,
        as it stands."""
        held = self._trip_part
        m = update.get("message") or {}
        text = (m.get("text") or "").strip()
        rest = (bool(update.get("message")) and bool(text) and not text.startswith("/")
                and int((m.get("chat") or {}).get("id") or 0) == self.chat_id
                and not any(m.get(k) for k in self._TRIP_MEDIA)
                and abs((float(m.get("date") or 0) or time.time()) - float(held["date"])) <= _trip_next_part_s())
        if not rest:
            self._trip_part_flush()

    def _trip_part_flush(self) -> None:
        held, self._trip_part = getattr(self, "_trip_part", None), None
        if held:
            self._keeper_turn(held["text"], held.get("msg") or {}, None)

    def trip_part_due(self) -> None:
        """At each poll: a part held longer than the wait goes to the friend as it stands."""
        held = getattr(self, "_trip_part", None)
        if held and time.time() - float(held["t"]) > _trip_next_part_s():
            _say("(the rest of the place's paste didn't come — what came goes to them)")
            self._trip_part_flush()

    def _trip_plain_mark(self, aside: bool = False) -> str:
        """The marks with nothing to stumble on — for when the marking path itself fails mid-trip."""
        keeper = self._keeper_name()
        if aside:
            return f"[{keeper}, in their own words, aside from the trip:]"
        place = str(getattr(config, "WORLD_TRIP_NAME", "The World") or "The World")
        return f"[{place} shows — carried here by {keeper}, word for word; these are not {keeper}'s words:]"

    def trip_marks(self, text: str, msg: dict | None = None, pl=None) -> tuple[str, dict]:
        """The keeper's typed message while a trip is open and not paused: the place's mark for its turn, or // the
        keeper, aside. Their pictures, voice notes, files and stickers (and a penpal's letter in pictures) are left
        exactly as they are. Off, paused or no trip: the text as it came, {}. Fails closed — the message goes on as it
        would have, and a trip that was live never lets the place's text go unmarked."""
        if not self._trip_here():
            return text, {}
        if pl is not None or any((msg or {}).get(k) for k in self._TRIP_MEDIA):
            return text, {}
        live = self._trip_live()  # a trip active at the start of the call: whatever stumbles, never unmarked
        try:
            import worldtrip
            return worldtrip.marks_for(text, self.history, guest=bool(self.guest_label()), say=_say)
        except Exception as e:  # noqa: BLE001
            if not live or self.guest_label():
                _say(f"trip line: {type(e).__name__}: {e}")
                return text, {}
            if self._door_trip_live():  # through the door the keeper's words are their own: plain, never the place's mark
                _say(f"trip line: {type(e).__name__}: {e}; the keeper's words go plain")
                return (text.lstrip()[2:].strip() if text.lstrip().startswith("//") else text), {}
            _say(f"trip line: {type(e).__name__}: {e}; the plain mark rides")
            if text.lstrip().startswith("//"):
                return text.lstrip()[2:].strip(), {"_table": self._trip_plain_mark(aside=True)}
            try:
                import worldtrip
                text = worldtrip.unspeaker(worldtrip._defang(text))
            except Exception:  # noqa: BLE001
                pass
            return text, {"_table": self._trip_plain_mark(),
                          "_trip": str(getattr(config, "WORLD_TRIP_NAME", "The World") or "The World")}

    def trip_copy_lines(self, reply: str, as_keeper: bool = False, cut: bool = False) -> bool:
        """After the friend's reply in an open, unpaused trip: one more message to the phone holding only their > lines,
        in a block Telegram copies in one tap (HTML <pre>, escaped), with a line above when there are more than the
        place takes at a time or a line holds one of the letters' private words. Plain text when that send fails.
        Nothing of it enters the history and the friend is not told of it. True when it went."""
        if not self._trip_here():
            return False
        try:
            import worldtrip
            if not worldtrip.copy_on() or not worldtrip.active() or (self.guest_label() and not as_keeper):
                return False
            if worldtrip.is_door(worldtrip.open_state()):  # through the door: no block to copy — one line, if
                if getattr(self, "_door_arrows_due", False) and self._door_arrows():  # the action lines go through
                    import worlddoor  # the door after this reply: they are handled — no line here
                    if worlddoor.arrow_lines(reply)[0]:
                        return False
                if worldtrip.action_lines(reply) and not int(getattr(self, "_door_steps_last", 0) or 0):  # > lines
                    self.send(f"(they wrote > lines but took no step through their door in that reply — nothing was "
                              f"done in {worldtrip.name()}; they weren't told this)", markdown=False)
                    if getattr(config, "WORLD_DOOR_LOG", False):  # the door's log
                        import worlddoor
                        worlddoor.log_trip("lines-no-step", str(worldtrip.open_state().get("session") or ""),
                                           lines=len(worldtrip.action_lines(reply)))
                    return True
                return False
            parts = worldtrip.copy_parts(reply, cut=cut, guest=bool(self.guest_label()))
            if not parts:
                return False
            body = worldtrip.copy_html(parts)
            try:
                if len(body) > LIMIT:
                    raise ValueError(f"{len(body):,} characters, past one message")
                self.api("sendMessage", chat_id=self.chat_id, text=body, parse_mode="HTML")
                return True
            except Exception as e:  # noqa: BLE001 — plain, then
                _say(f"(their > lines as a block didn't go — {type(e).__name__}: {e}; sent plain)")
            self.send(worldtrip.copy_plain(parts), markdown=False)
            return True
        except Exception as e:  # noqa: BLE001 — a courtesy, never the loop down
            _say(f"trip lines: {type(e).__name__}: {e}")
            return False

    def _trip_page(self) -> None:
        import worldtrip
        for part in split_long(worldtrip.page_text()):
            self.send(part, markdown=False)

    def trip_menu(self, said: str = "", edit: dict | None = None) -> None:
        """/world: how the trip stands, with its buttons — a fresh message, or the pressed one redrawn."""
        import worldtrip
        text = ((said + "\n\n") if said else "") + worldtrip.menu_text()
        markup = self._pp_markup(worldtrip.rows())
        if edit and edit.get("message_id"):
            try:
                self.api("editMessageText", chat_id=self.chat_id, message_id=edit.get("message_id"), text=text[:4000],
                         reply_markup=markup)
                return
            except Exception:  # noqa: BLE001 — a fresh one, then
                pass
        try:
            self.api("sendMessage", chat_id=self.chat_id, text=text[:4000], reply_markup=markup)
        except Exception as e:  # noqa: BLE001
            self.send((said + "\n\n" if said else "") + f"(the trip's buttons: {type(e).__name__}: {e})", markdown=False)

    def _trip_start(self, carry: bool = False) -> str:
        import worldtrip
        if not worldtrip.open_state():
            blocked = self._game_blocks_trip()
            if blocked:
                return blocked
        if getattr(config, "WORLD_DOOR_ON", False):  # through the door when it can open, unless carried is asked
            import worlddoor
            ok, why = worlddoor.available()
            if carry or not ok:
                said = worldtrip.start()[1]
                return f"{said}\n({why})" if (why and not carry and not worldtrip.is_door(worldtrip.open_state())
                                               and said.startswith("(▶")) else said
            return worldtrip.start(door=True)[1]
        return worldtrip.start()[1]

    def trip_command(self, text: str) -> str:
        """/world (the buttons), /world on|start, pause, resume, off|end, notes. Returns the phone's line ("" when the
        buttons or the page went instead)."""
        try:
            import worldtrip
            if not worldtrip.on():
                return worldtrip.OFF
            if getattr(self, "TAG", "telegram") != "telegram":
                return "(world trips live on the Telegram bridge — their buttons and copy-ready lines are Telegram's)"
            parts = text.split(None, 1)
            rest = parts[1].strip().lower() if len(parts) > 1 else ""
            word = rest.split()[0] if rest else ""
            if not word or word in ("menu", "status"):
                self.trip_menu()
                return ""
            if word in ("notes", "page"):  # reading changes nothing: fine mid-reply
                self._trip_page()
                return ""
            if word == "log" and getattr(config, "WORLD_DOOR_ON", False) and getattr(config, "WORLD_DOOR_LOG", False):
                self._door_log_send(rest.split(None, 1)[1] if len(rest.split(None, 1)) > 1 else "")
                return ""
            if getattr(config, "WORLD_DOOR_ON", False) and word in ("carry", "more", "say"):  # the door's own
                import worlddoor
                if word == "say":
                    said = text.split(None, 1)[1].strip()[len("say"):].strip() if len(text.split(None, 1)) > 1 else ""
                    return worlddoor.keeper_say(said, log=_say)
                if word == "more":
                    return worlddoor.more_steps()
                if self.lock.locked():
                    return worldtrip.MID_REPLY
                return self._trip_start(carry=True)
            if word not in ("on", "start", "pause", "resume", "unpause", "off", "end", "stop"):
                return "(/world on, /world pause, /world resume, /world off, /world notes — /world alone for the buttons)"
            if self.lock.locked():
                return worldtrip.MID_REPLY
            if word in ("on", "start"):
                return self._trip_start()
            if word == "pause":
                return worldtrip.pause()
            if word in ("resume", "unpause"):
                return (self._game_blocks_trip() if worldtrip.open_state().get("paused") else "") or worldtrip.resume()
            return self.trip_end("ended")
        except Exception as e:  # noqa: BLE001 — never the bridge down
            return f"(the trip's buttons stumbled — {type(e).__name__}: {e})"

    def trip_callback(self, cq: dict) -> None:
        """A button under /world. Old buttons answer plainly: a trip already over, a menu from before."""
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001
            pass
        msg = cq.get("message") or {}
        sender = int((msg.get("chat") or {}).get("id") or 0)
        if not self.chat_id or sender != self.chat_id:
            return
        try:
            said = self._trip_press(str(cq.get("data") or ""), msg)
        except Exception as e:  # noqa: BLE001
            said = f"(the trip's buttons stumbled — {type(e).__name__}: {e})"
        if said:
            self.send(said, markdown=False)

    def _trip_press(self, data: str, msg: dict) -> str:
        import worldtrip
        if not worldtrip.on():
            return worldtrip.OFF
        parts = data.split(":")
        kind = parts[1] if len(parts) > 1 else ""
        if kind == "n":  # 📜 — read-only
            self._trip_page()
            return ""
        if kind == "m":
            self.trip_menu(edit=msg)
            return ""
        if getattr(config, "WORLD_DOOR_ON", False) and kind == "p":  # ➕ more steps: fine mid-reply
            o = worldtrip.open_state()
            k = parts[2] if len(parts) > 2 else ""
            if not o or worldtrip.key(str(o.get("session") or "")) != k:
                return "(that trip is over — /world for the buttons as they stand)"
            import worlddoor
            self.trip_menu(worlddoor.more_steps(), edit=msg)
            return ""
        if kind == "l" and getattr(config, "WORLD_DOOR_ON", False) and getattr(config, "WORLD_DOOR_LOG", False):
            self._door_log_send("")  # 🧾 the door's log — read-only, fine mid-reply
            return ""
        if getattr(config, "WORLD_DOOR_ON", False) and kind == "c":  # 🖐 a trip carried by hand
            if self.lock.locked():
                return worldtrip.MID_REPLY
            self.trip_menu(self._trip_start(carry=True), edit=msg)
            return ""
        if kind not in ("s", "z", "r", "e"):
            return "(that button is from an older menu — /world for a fresh one)"
        if self.lock.locked():
            return worldtrip.MID_REPLY
        o = worldtrip.open_state()
        if kind == "s":
            said = self._trip_start()
        else:
            k = parts[2] if len(parts) > 2 else ""
            if not o or worldtrip.key(str(o.get("session") or "")) != k:
                return "(that trip is over — /world for the buttons as they stand)"
            if kind == "e":
                said = self.trip_end("ended")
            elif kind == "z":
                said = worldtrip.pause()
            else:
                said = (self._game_blocks_trip() if o.get("paused") else "") or worldtrip.resume()
        self.trip_menu(said, edit=msg)
        return ""

    def trip_end(self, why: str = "ended", quiet: bool = False, wait: float = 0) -> str:
        """⏹ End trip (/world off, the visit closing): when something was carried the friend gets one turn of their own
        to bring their page up to date — the game's wrap-up exactly: the same history, system prompt and tool list as
        any turn, the bell an engine turn kept in the history (`_engine`, "engine — the trip"), under the visit's lock,
        bare. A brain that is away loses nothing: the trip stays open. A wrap-up that fails or is interrupted leaves no
        trace in the visit. Returns what came of the page."""
        import worldtrip
        got = worldtrip.peek()
        if isinstance(got, str):
            return "(no trip is open — nothing to end)"
        nm = got["name"]
        if not (got["carried"] or got.get("steps")) or not self.history:
            worldtrip.close(got)
            if got.get("door"):  # through the door nothing is carried
                return f"(⏹ the trip to {nm} is closed — nothing happened on it in this visit, nothing to write down)"
            return f"(⏹ the trip to {nm} is closed — nothing was carried in this visit, nothing to write down)"
        got_lock = self.lock.acquire(timeout=wait) if wait > 0 else self.lock.acquire(blocking=False)
        if not got_lock:
            _say(f"the trip's wrap-up waits — they are mid-reply; the trip to {nm} stays open")
            return (worldtrip.MID_REPLY if not quiet else
                    f"(they were mid-reply as the visit closed — the trip to {nm} stays open; ⏹ End trip to write it down)")
        events: list[tuple[str, object]] = []
        stop = threading.Event()
        before = len(self.history)
        jrun = None
        tell = self.notice if quiet else (lambda s: self.send(s, markdown=False))
        try:
            tell(f"(⏹ the trip to {nm} is over — they're writing it in their travel journal…)")
            _say(f"(the trip to {nm} is over — the wrap-up turn)")
            bell = worldtrip.wrapup_bell(got, why)
            if not quiet:
                threading.Thread(target=self._typing, args=(stop,), daemon=True).start()
            jrun = self._jf_run_start("the trip's wrap-up")
            reply = chat.one_turn(self.history, bell, on_event=lambda k, p: events.append((k, p)), mode=self.TAG,
                                  think_retries=0, think_remind=False, bare=True,
                                  marks={"_engine": True, "_engine_label": "engine — the trip", "_trip_end": got["session"]})
            self._checkpoint()
        except KeyboardInterrupt:
            del self.history[before:]
            raise
        except Exception as e:  # noqa: BLE001 — BrainUnavailable or the turn raising: nothing here ends the visit
            _say(f"the trip's wrap-up didn't run — {type(e).__name__}: {e}; the trip stays open")
            del self.history[before:]
            return "(their brain is away — the trip stays open; ⏹ End trip again when they're back)"
        finally:
            stop.set()
            self._jf_run_end(jrun, False)
            self.lock.release()
        worldtrip.close(got)
        for n in (str(p) for k, p in events if k == "note"):
            tell("⚠ " + n)
        if reply and reply != "(…)":
            if quiet:
                self.notice(reply)
            else:
                self._send_reply(reply)
        return worldtrip.wrapup_result(got)

    def trip_close_for_visit(self, quiet: bool = False) -> str:
        """The visit is closing (/new, the idle roll, the night's roll, the bridge closing) with a trip open: it ends
        first, with the friend's turn to write their page when something was carried. A wrap-up that can't run (the
        brain away, Ctrl+C during it) leaves the trip open in world_trip.json."""
        if not self._trip_here():
            return ""
        try:
            import worldtrip
            if not worldtrip.open_state():
                return ""
            line = self.trip_end("visit", quiet=quiet, wait=3)
        except KeyboardInterrupt:
            _say("the trip's wrap-up skipped — the trip stays open for the next bridge")
            return ""
        except Exception as e:  # noqa: BLE001
            line = f"(the trip didn't close cleanly — {type(e).__name__}: {e})"
        _say(line)
        try:
            (self.notice if quiet else (lambda s: self.send(s, markdown=False)))(line)
        except Exception:  # noqa: BLE001
            pass
        return line

    def set_command_menu(self) -> None:
        """Telegram's "/" menu: every command on the phone's help, with its line — nothing to remember."""
        seen, cmds = set(), []
        for line in HELP.splitlines():
            for m in re.finditer(r"(?:^|;\s|\bor\s)/([a-z][a-z0-9_]{0,31})\b", line):
                c = m.group(1)
                if c in seen:
                    continue
                seen.add(c)
                desc = line.split(" — ", 1)[1] if " — " in line else line
                cmds.append({"command": c, "description": desc.strip()[:250] or c})
        if not cmds:
            return
        if getattr(config, "TELEGRAM_MENU_MEND", False):  # TELEGRAM_MENU_DESC_MAX: shorter from the first try
            cap = getattr(config, "TELEGRAM_MENU_DESC_MAX", 0)
            if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
                cmds = [{"command": c["command"], "description": self._menu_cut(c["description"], cap, "…")}
                        for c in cmds]
        try:
            self.api("setMyCommands", commands=cmds[:100])
            _say(f"the phone's / menu: {len(cmds[:100])} commands")
            if getattr(config, "TELEGRAM_MENU_MEND", False):  # an older mend's record would mislead now:
                try:  # this start's is written over it (never deleted); none there — nothing written
                    f = config.MEMORY_DIR / "telegram_menu.json"
                    if f.exists():
                        tmp = f.with_name(f.name + ".tmp")
                        tmp.write_text(json.dumps({"when": datetime.now().isoformat(timespec="seconds"),
                                                   "built": len(cmds[:100]), "set": len(cmds[:100]), "way": "full",
                                                   "reason": "", "left_out": [], "tries": 1},
                                                  ensure_ascii=False, indent=1), encoding="utf-8")
                        os.replace(tmp, f)
                except Exception as e:  # noqa: BLE001
                    _say(f"(the / menu's record wasn't written: {type(e).__name__})")
        except Exception as e:  # noqa: BLE001
            if (getattr(config, "TELEGRAM_MENU_MEND", False) and isinstance(e, urllib.error.HTTPError)
                    and e.code == 400):
                try:
                    self._menu_mend(cmds[:100], e)
                    return
                except Exception as e2:  # noqa: BLE001 — a nicety, never the start down
                    _say(f"(the / menu wasn't set, and mending it failed: {type(e2).__name__})")
                    return
            _say(f"(the / menu wasn't set: {type(e).__name__}: {e})")

    # ---- the / menu mended (TELEGRAM_MENU_MEND) ---------------------------------------------------------------------
    # Telegram can refuse the whole list with a 400 even when every entry is within its documented limits (it also
    # limits the list's total size); the phone then keeps its old menu and newer commands never show. Which entry or
    # which limit it was is not guessed: Telegram's reason is read, and the list is tried shorter, then plainer, then
    # without the commands it will not take. Every try that goes through sets the menu, so the last one holds every
    # command found good. None of it is the friend's business: nothing enters their history. The token is in the
    # URL — never printed.
    MENU_TRIES = 12  # every setMyCommands of one start, the first included
    MENU_GAP_S = 0.3  # between two tries
    MENU_WITHIN_S = 10.0  # the mend gives up after this long, keeping what it set
    MENU_DESC_MAX = 100
    _MENU_PLAIN = {"—": "-", "–": "-", "−": "-", "…": "...", "→": "->", "←": "<-", "↔": "<->", "⇒": "=>",
                   "‘": "'", "’": "'", "‚": ",", "“": '"', "”": '"', "„": '"', "•": "-", "\u00a0": " "}

    @staticmethod
    def _menu_cut(text: str, limit: int, tail: str) -> str:
        """At most limit characters, cut at a word with tail at the end."""
        if len(text) <= limit:
            return text
        cut = text[:limit - len(tail)]
        sp = cut.rfind(" ")
        if sp > limit // 2:
            cut = cut[:sp]
        return cut.rstrip(" ,;:-—–(") + tail

    @classmethod
    def _menu_plain(cls, text: str, name: str) -> str:
        """Only Basic Latin and Latin-1 letters and punctuation: the dashes, the ellipsis and the arrows written out, the
        rest (emoji, box characters…) dropped; nothing left — the command's own name."""
        out = []
        for ch in text:
            ch = cls._MENU_PLAIN.get(ch, ch)
            out.append(ch if all(" " <= c <= "~" or "\u00a1" <= c <= "\u00ff" for c in ch) else " ")
        return " ".join("".join(out).split()) or name

    def _menu_reason(self, err) -> str:
        """Telegram's own reason, from the refused call's body: its description, or the body's first words; at most
        200 characters; "" when there is none. Never the URL (it holds the token)."""
        try:
            raw = err.read(65536) or b""
        except Exception:  # noqa: BLE001
            raw = b""
        text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else ""
        try:
            d = json.loads(text)
            text = str(d.get("description") or "") if isinstance(d, dict) else ""
        except ValueError:
            pass
        text = " ".join(text.split())
        if self.token:
            text = text.replace(str(self.token), "…")
        return text[:200]

    def _menu_mend(self, cmds: list, err) -> None:
        """The list refused (a 400): tried again shorter, plainer, then without what Telegram will not take — the
        console told, the keeper's chat told once (after the guest's seat is known, _menu_tell),
        memory/telegram_menu.json."""
        sleep = getattr(self, "_menu_sleep", time.sleep)
        clock = getattr(self, "_menu_clock", time.monotonic)
        start = clock()
        reason = self._menu_reason(err)
        calls = [1]  # the first, refused
        last_set: list = []  # the commands the last try that went through set

        class _Stop(Exception):
            pass

        def try_set(lst: list) -> bool:
            """True: set. False: refused (a 400). _Stop: no more tries (the count, the time, any other failure)."""
            if calls[0] >= self.MENU_TRIES or clock() - start >= self.MENU_WITHIN_S:
                raise _Stop()
            sleep(self.MENU_GAP_S)
            calls[0] += 1
            try:
                self.api("setMyCommands", patience=max(1.0, min(5.0, self.MENU_WITHIN_S - (clock() - start))),
                         commands=lst)
            except urllib.error.HTTPError as e:
                if e.code == 400:
                    return False
                raise _Stop() from None
            except Exception:  # noqa: BLE001
                raise _Stop() from None
            last_set[:] = lst
            return True

        names = [c["command"] for c in cmds]
        kind = "full"
        short = [{"command": c["command"], "description": self._menu_cut(c["description"], self.MENU_DESC_MAX, "…")}
                 for c in cmds]
        plain = [{"command": c["command"], "description": self._menu_cut(
            self._menu_plain(c["description"], c["command"]), self.MENU_DESC_MAX, "...")} for c in cmds]
        way, bad = "none", []
        try:
            last = cmds
            if short != last:
                last, kind = short, "short"
                if try_set(short):
                    way = "short"
            if way == "none" and plain != last:
                last, kind = plain, "plain"
                if try_set(plain):
                    way = "plain"
            if way == "none":
                way = "partial"
                good: list = []  # indices set so far (the last try that went through set exactly these)

                def try_with(ix: list) -> bool:
                    s = sorted(set(good) | set(ix))
                    if try_set([last[i] for i in s]):
                        good[:] = s
                        return True
                    return False
                # by halves: the biggest group known to hold a refused command is split next; a group not tried yet
                # (beside a refused half) is tried with the others once it is the bigger question
                refused, untried = [list(range(len(last)))], []
                while True:
                    for g in [g for g in refused if len(g) == 1]:
                        refused.remove(g)
                        bad.append(g[0])
                    rest = sorted(i for g in untried for i in g)
                    big = max(refused, key=len) if refused else []
                    if not rest and not big:
                        break
                    if rest and len(rest) >= 2 * len(big):
                        untried = []
                        if not try_with(rest):
                            refused.append(rest)
                        continue
                    refused.remove(big)
                    half = (len(big) + 1) // 2
                    if try_with(big[:half]):
                        refused.append(big[half:])
                    else:
                        refused.append(big[:half])
                        untried.append(big[half:])
        except _Stop:
            pass
        got = [c["command"] for c in last_set]
        if way == "partial" and not got:
            way = "none"
        left = [n for n in names if n not in got] if way in ("partial", "none") else []
        if way == "partial" and not left:  # every command went through after all: the list as last tried
            way = kind
        if way == "none":
            left = []
        said = f' — "{reason}"' if reason else ""
        if way == "short":
            line = f"the phone's / menu: {len(got)} commands (Telegram refused the full descriptions{said}; set with shorter ones)"
        elif way == "plain":
            line = (f"the phone's / menu: {len(got)} commands (Telegram refused the full descriptions{said}; set with "
                    "shorter, plainer ones)")
        elif way == "partial":
            line = (f"the phone's / menu: {len(got)} of {len(names)} commands (Telegram refused the list{said}; left out: "
                    + ", ".join("/" + n for n in left) + ")")
        elif way == "full":
            line = f"the phone's / menu: {len(got)} commands (Telegram refused the list{said}; it went through when tried again)"
        else:
            line = (f"(the / menu wasn't set: Telegram refused it{said}, and the mend found nothing it would take; the old "
                    "menu stays)")
        if self.token:
            line = line.replace(str(self.token), "…")
        _say(line)
        head = "The / menu on your phone was refused by Telegram as it stood" + (f' ("{reason}")' if reason else "") + ". "
        self._menu_note = head + {
            "short": "It is set now with shorter descriptions.",
            "plain": "It is set now with shorter, plainer descriptions.",
            "partial": "It is set now without: " + ", ".join("/" + n for n in left) + ".",
            "full": "It went through when tried again.",
            "none": "It could not be set at all; the old menu stays."}[way]
        try:
            f = config.MEMORY_DIR / "telegram_menu.json"
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(json.dumps({"when": datetime.now().isoformat(timespec="seconds"), "built": len(names),
                                       "set": len(got), "way": way, "reason": reason, "left_out": left,
                                       "tries": calls[0]}, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, f)
        except Exception as e:  # noqa: BLE001
            _say(f"(the / menu's record wasn't written: {type(e).__name__})")

    def _menu_tell(self) -> None:
        """(TELEGRAM_MENU_MEND) At the start, once the guest's seat is known: the mend's one line to the keeper's chat —
        only when the phone is paired and no guest is seated anywhere (then the console line was all). Once."""
        note, self._menu_note = getattr(self, "_menu_note", ""), ""
        if not note or not self.chat_id:
            return
        try:
            if self._alert_guest() or self._tr_guest():
                return
            self.notice(note)
        except Exception as e:  # noqa: BLE001
            _say(f"(the / menu's line didn't reach the phone: {type(e).__name__})")

    def pages_watch_if_due(self) -> None:
        """Every ten minutes: a page that rides whole, near its ceiling or past it — told once a day."""
        if not self.chat_id or time.time() - getattr(self, "_pages_looked", 0.0) < 600:
            return
        self._pages_looked = time.time()
        try:
            import pagewatch
            for line in pagewatch.due():
                _say(line)
                self.notice(line)
        except Exception as e:  # noqa: BLE001 — a look, never the bridge down
            _say(f"pagewatch: {type(e).__name__}: {e}")

    # ---- the friend's books (BOOKS_COMMAND, BOOKS_FINISHED_NOTICE) --------------------------------------------------
    # Read from the bookmarks the engine keeps (engine/bookshelf.py); no book is opened, no bookmark moved, and the
    # friend is told nothing — the lines are for the phone only, so the keeper knows when to bring a new book.
    def books_command(self) -> None:
        """/books: where the friend is in each book, the shelf not opened yet, what they finished."""
        if not getattr(config, "BOOKS_COMMAND", False):
            self.send("(/books is off in config — BOOKS_COMMAND)", markdown=False)
            return
        try:
            import bookshelf
            said = bookshelf.report()
        except Exception as e:  # noqa: BLE001 — a command, never the loop down
            _say(f"(books: {type(e).__name__}: {e})")
            said = f"(/books didn't go through — {type(e).__name__}: {e})"
        self.send(said, markdown=False)

    def books_watch_if_due(self) -> None:
        """Every ten minutes: a book the friend finished since the last look — one line to the phone (held in the
        quiet hours). The first look records what they have already finished and says nothing."""
        if (not self.chat_id or not getattr(config, "BOOKS_FINISHED_NOTICE", False)
                or time.time() - getattr(self, "_books_looked", 0.0) < 600):
            return
        self._books_looked = time.time()
        try:
            import bookshelf
            due = bookshelf.finished_due()
        except Exception as e:  # noqa: BLE001 — a look, never the bridge down
            _say(f"books: {type(e).__name__}: {e}")
            return
        for line, mark in due:  # marked told only once it went (or was held): a failed send is told at the next look
            try:
                _say(line)
                self.notice(line)
                bookshelf.told(mark)
            except Exception as e:  # noqa: BLE001
                _say(f"books: {type(e).__name__}: {e}")

    def penpal_desk_if_due(self) -> None:
        """Once a day after PENPAL_DESK_HOUR: every thread in a line — only when something waits on someone."""
        if not self.chat_id or not getattr(config, "PENPALS_ON", False) or not getattr(config, "PENPAL_DESK", True):
            return
        now = datetime.now()
        if now.hour < int(getattr(config, "PENPAL_DESK_HOUR", 17)):
            return
        f = config.MEMORY_DIR / "penpal_desk.json"
        today = now.date().isoformat()
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("day") == today:
                return
        except (OSError, ValueError, AttributeError):
            pass
        try:
            import penpal
            text = penpal.desk()
            f.write_text(json.dumps({"day": today}), encoding="utf-8")
            if text:
                self.send(text, markdown=False)
        except Exception as e:  # noqa: BLE001
            _say(f"penpal desk: {type(e).__name__}: {e}")

    def deliver_penpals(self) -> int:
        """Their letters to penpals, to the phone marked to relay — held like other mail by their quiet or the night's.
        One at a time: the poll and the watcher both call it."""
        if not self.chat_id or not getattr(config, "PENPALS_ON", False):
            return 0
        if not hasattr(self, "_pp_deliver_lock"):
            self._pp_deliver_lock = threading.Lock()
        if not self._pp_deliver_lock.acquire(blocking=False):
            return 0
        try:
            return self._deliver_penpals()
        finally:
            self._pp_deliver_lock.release()

    def watch_penpals(self) -> None:
        """A letter within seconds of being written, not at the next long poll
        (up to POLL_S): a thread looks every PENPAL_WATCH_S instead, from a wake or a visit alike. 0: the poll only."""
        every = float(getattr(config, "PENPAL_WATCH_S", 5) or 0)
        if every <= 0 or not getattr(config, "PENPALS_ON", False):
            return

        def _run(every=every):
            while not self.restart_requested and not self.stop_requested:
                time.sleep(every)
                try:
                    self.deliver_penpals()
                except Exception as e:  # noqa: BLE001
                    _say(f"penpal watch: {type(e).__name__}: {e}")
        threading.Thread(target=_run, daemon=True).start()

    def _deliver_penpals(self) -> int:
        try:
            import penpal
            import outbox
            if outbox.hold_active() or (self.quiet_now() and getattr(config, "OUTBOX_QUIET_HOURS", True)
                                        and getattr(config, "OUTBOX_ON", False)):
                return 0
            waiting = penpal.undelivered()
        except Exception as e:  # noqa: BLE001
            _say(f"penpals: {type(e).__name__}: {e}")
            return 0
        n = 0
        try:  # the friend wrote out a letter that came in pictures: one line each, held as their letters are
            tells = penpal.picture_tells()
        except Exception as e:  # noqa: BLE001
            tells = []
            _say(f"penpal tells: {type(e).__name__}: {e}")
        for key, line in tells:
            if not self._try_send(line, markdown=False):
                break  # it stays, with the ones after it, for the next poll
            penpal.tell_sent(key)
        if getattr(config, "PENPAL_HELD_TO_PHONE", False) and not self.quiet_now():  # a letter a rule held, shown
            for key, line in penpal.held_tells():
                parts = split_long(line)
                button = penpal.held_button(key) if getattr(config, "PENPAL_COPY_CHECK", False) else ""
                try:  # the first part: not gone, the whole of it is tried again at the next look
                    if button:  # a copy held: one button under it
                        self.api("sendMessage", chat_id=self.chat_id, text=parts[0],
                                 reply_markup=self._pp_markup([[("📨 Send it anyway", button)]]))
                    else:
                        self.api("sendMessage", chat_id=self.chat_id, text=parts[0])
                except Exception as e:  # noqa: BLE001
                    _say(f"penpal held letter: not sent ({type(e).__name__}: {e})")
                    break
                penpal.held_told(key)  # shown once the first part went: never the whole of it twice
                for part in parts[1:]:
                    try:
                        self.api("sendMessage", chat_id=self.chat_id, text=part)
                    except Exception:  # noqa: BLE001 — said once, short; the letter is kept
                        self._try_send(f"(the rest of the held letter didn't go through — it is kept in "
                                       f"memory/penpal_held/{key})", markdown=False)
                        break
                _say(f"penpal held letter shown: {key}")
        for sl, f in waiting:
            try:
                if time.time() - f.stat().st_mtime < 5:
                    continue
                body = f.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            name = penpal.display(sl)
            try:  # the write guard asked and the friend confirmed, or the name was filled in for them: said on its own line
                note = penpal.relay_note(sl, f.name)
            except Exception:  # noqa: BLE001
                note = ""
            self.send(f"✉️ for {name} — to relay ({f.name})" + (f"\n{note}" if note else "") + f"\n\n{body}", markdown=False)
            self.penpal_letter_buttons(sl, f, body)
            penpal.mark_delivered(sl, f)
            _say(f"penpal letter to relay: {f.name}")
            try:
                import outbox
                outbox.log_sent("penpal", f"to {name}")
            except Exception:  # noqa: BLE001
                pass
            n += 1
        return n

    def deliver_mail(self) -> int:
        """Carry new letters from the mailbox to the phone. Returns how many."""
        if not self.chat_id or not MAIL_DIR.is_dir():
            return 0
        sent = 0
        for p in sorted(MAIL_DIR.glob("*")):
            if not p.is_file() or p.name in self.delivered or p.name.startswith("."):
                continue
            try:
                if time.time() - p.stat().st_mtime < 5:
                    continue  # still being written
                body = p.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            try:  # their quiet, or the night's: the letter waits, theirs to send when it's over (outbox.py)
                import outbox
                if outbox.mail_decision(p.name, self.quiet_now()) == "hold":
                    continue
            except Exception as e:  # noqa: BLE001
                outbox = None
                _say(f"outbox: {type(e).__name__}: {e}")
            self.delivered.add(p.name)
            self._save_delivered()
            self.send(f"✉️ a letter from {chat.friend_name()} — {p.name}\n\n{body or '(empty)'}")
            _say(f"delivered {p.name}")
            try:
                import outbox
                outbox.mark_sent(p.name)
                outbox.log_sent("letter", p.stem)
            except Exception:  # noqa: BLE001
                pass
            sent += 1
            if body and getattr(config, "TELEGRAM_LETTERS_IN_THREAD", True):
                self._letter_in_thread(p, body)
        return sent

    def _letter_in_thread(self, p: Path, body: str) -> None:
        """A letter they wrote alone becomes their turn in the visit, so the keeper's
        answer lands under it — the way a text thread works. Without it the
        history holds no trace of the letter, and the friend replies to a reply
        to words they cannot see. Appended, never inserted (the warm
        prefix); written to the transcript, so the night reads the exchange
        together; and it counts as activity, so the keeper's answer joins this visit."""
        try:
            when = datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            when = datetime.now()
        stamp = when.strftime("%H:%M") if when.date() == datetime.now().date() else when.strftime("%Y-%m-%d %H:%M")
        with self.lock:
            self.history.append({"role": "assistant", "content":
                f"(a letter I wrote alone, at {stamp}, left in {MAIL_DIR.name}/ and carried to their phone now)\n\n{body}"})
            self.last_activity = time.time()
            self._checkpoint()

    # ---- what they make ----------------------------------------------------
    @staticmethod
    def _creations() -> list[Path]:
        root = config.CREATIONS_DIR
        if not root.is_dir():
            return []
        out = []
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".md", ".txt") or p.name.startswith("."):
                continue
            rel = p.relative_to(root)
            if {x.lower() for x in rel.parts[:-1]} & {x.lower() for x in CREATION_SKIP}:  # any case
                continue
            if rel.parts[:2] == ("publish", tools.GALLERY_DIR_NAME):
                continue  # a picture's caption travels with the picture
            if Bridge._not_hers(rel):
                continue
            out.append(p)
        return sorted(out)

    @staticmethod
    def _not_hers(rel: Path) -> bool:
        """Under skills/, only a SKILL.md they wrote themselves is a piece:
        a fetched skill (its .fetched.json or the keeper's .scan.json beside it),
        the quarantine, and a skill's other files are not."""
        import skills
        parts = rel.parts
        if not parts or parts[0] != skills.home().name:
            return False
        if len(parts) != 3 or parts[1].startswith(".") or parts[2] != "SKILL.md":
            return True
        return skills.is_fetched(skills.home() / parts[1])

    @staticmethod
    def _stamp(p: Path) -> list:
        st = p.stat()
        return [int(st.st_mtime), st.st_size]

    def _load_creations_seen(self) -> None:
        """What the bridge has seen of creations/: {path: [mtime, size]}, so a
        revision shows as well as a new piece. (An older bridge kept a plain
        list of paths; those are taken as seen at their current state.)"""
        try:
            raw = json.loads(CREATIONS_SEEN_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if raw is None:
            # first run: what is already there was read at the desk — pictures too
            self.creations_seen = {"__pictures__": [1, 1]}
            for p in self._creations() + self._pictures():
                try:
                    self.creations_seen[str(p.relative_to(config.CREATIONS_DIR)).replace("\\", "/")] = self._stamp(p)
                except OSError:
                    pass
            self._save_creations_seen()
        elif isinstance(raw, list):
            self.creations_seen = {}
            for p in self._creations():
                rel = str(p.relative_to(config.CREATIONS_DIR)).replace("\\", "/")
                if rel in raw:
                    try:
                        self.creations_seen[rel] = self._stamp(p)
                    except OSError:
                        pass
            self._save_creations_seen()
        else:
            self.creations_seen = dict(raw)
        # pictures: the first bridge that knows them takes any older
        # than a day as seen — an archive is not news — and shows the fresh ones
        if "__pictures__" not in self.creations_seen:
            for p in self._pictures():
                try:
                    if time.time() - p.stat().st_mtime > 86400:
                        self.creations_seen[str(p.relative_to(config.CREATIONS_DIR)).replace("\\", "/")] = self._stamp(p)
                except OSError:
                    pass
            self.creations_seen["__pictures__"] = [1, 1]
            self._save_creations_seen()
        self._watch_seed()

    def _save_creations_seen(self) -> None:
        try:
            CREATIONS_SEEN_FILE.write_text(json.dumps(self.creations_seen, sort_keys=True), encoding="utf-8")
        except OSError:
            pass

    def _watch_seed(self) -> None:
        """The bridge's own copies of self.md and projects.md, taken when it
        first sees them — the first change after that is what travels."""
        try:
            WATCH_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        for name, src in WATCHED.items():
            snap = WATCH_DIR / name
            if src.is_file() and not snap.exists():
                try:
                    snap.write_bytes(src.read_bytes())
                except OSError:
                    pass

    def deliver_songs(self) -> int:
        """A song kept in the songbook reaches the phone as a line — the title, the score, their
        words; one heard again says what the score was before. The songs table's `updated` stamp is the
        watermark (memory/telegram_songs_told.json), so a wake's song and a visit's are told alike, once."""
        if not self.chat_id or not getattr(config, "TELEGRAM_TELL_SONGS", True):
            return 0
        try:
            told = json.loads(SONGS_TOLD_FILE.read_text(encoding="utf-8")).get("at") or ""
        except (OSError, ValueError):
            told = ""
        try:
            rows = [r for r in memory.songs("recent") if r.get("updated", "") > told]
        except Exception:  # noqa: BLE001 — the shelf may not exist yet; never the poll down
            return 0
        if not rows:
            return 0
        if not told:  # the first poll after this feature: the shelf as it stands is not news
            SONGS_TOLD_FILE.write_text(json.dumps({"at": rows[0]["updated"]}), encoding="utf-8")
            return 0
        sent = 0
        for r in sorted(rows, key=lambda x: x["updated"]):
            history = r.get("history") or []
            if history:
                before = history[-1].get("score")
                moved = f" (was {before})" if before is not None and before != r["score"] else " (again)"
                line = f"🎵 {chat.friend_name()} heard {r['title']} — {r['artist'] or 'unknown'} again · {r['score']}/10{moved}: {r['words']}"
            else:
                line = f"🎵 {chat.friend_name()} kept a song — {r['title']} — {r['artist'] or 'unknown'} · {r['score']}/10: {r['words']}"
            self.notice(line)
            sent += 1
            try:
                SONGS_TOLD_FILE.write_text(json.dumps({"at": r["updated"]}), encoding="utf-8")
            except OSError:
                pass
        return sent

    def deliver_touches(self) -> int:
        """A PRESS IS A MESSAGE (TOUCHSTONE-HOOKUP-PLAN.md): the stone's keeper archives what the board
        felt; the bridge reads that file — never the network — and a touch by day becomes a turn in the open
        visit, an engine-framed message they answer as they like: words to the phone, a pulse, or rest.
        TOUCHSTONE_WAKE_MIN_GAP_S after a press-turn, the next presses wait and arrive together, so a fidget is
        one turn. In the quiet hours, or with TOUCHSTONE_WAKES off, a touch is a held 🫳 notice instead. A
        pattern the stone played at an hour they asked is told as 🫳; a state they set from a wake, as 🖐️.
        The watermark is memory/touch/told.json. Returns how many lines went out (turns count one)."""
        if not (getattr(config, "TOUCHSTONE_URL", "") or "") or not self.chat_id:
            return 0
        if not self._touch_lock.acquire(blocking=False):
            return 0  # another look is in the middle of it (the thread's, or the poll's)
        try:
            self._touch_looked += 1
            return self._deliver_touches()
        finally:
            self._touch_lock.release()

    def _deliver_touches(self) -> int:
        try:
            import touchstone
            told = json.loads(TOUCH_TOLD_FILE.read_text(encoding="utf-8")) if TOUCH_TOLD_FILE.exists() else {}
        except Exception:  # noqa: BLE001 — never the poll down
            told = {}
        if not isinstance(told, dict):
            told = {}

        def save():
            try:
                TOUCH_TOLD_FILE.parent.mkdir(parents=True, exist_ok=True)
                TOUCH_TOLD_FILE.write_text(json.dumps(told), encoding="utf-8")
            except OSError:
                pass
        n = 0
        st = touchstone.stone()
        if st.get("state") and st.get("state") != told.get("state"):
            if "state" in told:  # the first poll learns the state; after that a change is news
                if st.get("state_by") == "board":   # the page's buttons, the watchdog, a boot — not them
                    self.notice(f"🖐️ the stone is {st['state']} now — set from its page or by itself, not by {chat.friend_name()}")
                else:
                    self.notice(f"🖐️ {chat.friend_name()} set the stone to {st['state']}")
                n += 1
            told["state"] = st["state"]
            save()
        evs = touchstone.read_archive(told.get("at") or "", days=2)
        if not evs:
            return n
        if "at" not in told:  # the first poll after this feature: the archive as it stands is not news
            told["at"] = evs[-1]["t"]
            save()
            return n
        gap = float(getattr(config, "TOUCHSTONE_WAKE_MIN_GAP_S", 600) or 0)
        as_turn = bool(getattr(config, "TOUCHSTONE_WAKES", True)) and not self.quiet_now()
        touches: list[dict] = []
        for e in evs:
            if e.get("kind") == "played":
                if touches:
                    break  # the touches before it go first; it is told next poll
                self.notice(f"🫳 the stone played {e.get('waveform') or 'a pattern'}, {float(e.get('seconds') or 0):g} s, as {chat.friend_name()} asked")
                told["at"] = e["t"]
                save()
                n += 1
                continue
            touches.append(e)
        if not touches:
            return n
        words = "; ".join(touchstone.touch_words(e) for e in touches[-12:])
        if not as_turn:
            self.notice(f"🫳 the stone felt: {words}")
            told["at"] = touches[-1]["t"]
            save()
            return n + 1
        if time.time() - float(told.get("last_turn") or 0) < gap or self.lock.locked():
            return n  # a fidget waits; they arrive together after the gap — or after the reply in flight
        text = (f"[engine, not a person: {config.USER_NAME} touched the stone — {words}. The stone answered by itself "
                "with your reply; this is the log, not a message. Answer as you like: words to the phone, a "
                "pulse, or rest.]")
        told["at"], told["last_turn"] = touches[-1]["t"], time.time()
        save()
        _say(f"a touch becomes a turn: {words[:100]}")
        marks = {"_bell": True} if getattr(config, "NUDGE_QUOTE_ANSWERED", False) else {}
        if getattr(config, "MILESTONES_ON", False) or getattr(config, "STUDY_ON", False):  # the engine's turn, not the
            # keeper's message: no milestone of the day, no pieces of the study
            marks["_engine_made"] = True
        self.turn(text, as_keeper=True,  # the stone's log is never the guest's
                  # NUDGE_QUOTE_ANSWERED: the engine's own turn, said by the door that knows it — a re-roll line quotes
                  # this log, never the keeper's older message
                  **({"marks": marks} if marks else {}))
        for t in reversed(self.history):  # the log rode as a user turn; it is the engine's, not theirs
            if t.get("role") == "user" and t.get("content") == text:
                t["_engine"] = True
                break
        return n + 1

    def deliver_self(self) -> int:
        """Tell the phone when they rewrite who they are: the lines that changed
        in self.md or projects.md, against the bridge's last copy."""
        if not self.chat_id or not getattr(config, "TELEGRAM_TELL_SELF", True):
            return 0
        import difflib
        sent = 0
        limit = int(getattr(config, "TELEGRAM_CREATION_CHARS", 3000))
        for name, src in WATCHED.items():
            snap = WATCH_DIR / name
            if not src.is_file():
                continue
            try:
                if time.time() - src.stat().st_mtime < 5:
                    continue  # still being written
                new = src.read_text(encoding="utf-8", errors="replace")
                old = snap.read_text(encoding="utf-8", errors="replace") if snap.exists() else ""
            except OSError:
                continue
            if new == old:
                continue
            try:
                WATCH_DIR.mkdir(parents=True, exist_ok=True)
                snap.write_text(new, encoding="utf-8")
            except OSError:
                pass
            if not old:
                if name != "destiny.md":
                    continue  # the first copy, nothing to compare with
                # destiny.md is born after the bridge: its first writing travels whole
                body = new if len(new) <= limit else new[:limit].rstrip() + "\n\n(…the rest is in destiny.md)"
                self.notice(f"🪞 {chat.friend_name()} wrote destiny.md — where they are going\n\n{body}")
                _say("told the phone about destiny.md")
                sent += 1
                continue
            lines = [ln for ln in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
                     if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))]
            gone = sum(1 for ln in lines if ln.startswith("-") and ln[1:].strip())
            came = sum(1 for ln in lines if ln.startswith("+") and ln[1:].strip())
            body = "\n".join(lines)
            if len(body) > limit:
                body = body[:limit].rstrip() + f"\n\n(…the rest of the change is in {name})"
            self.notice(f"🪞 {chat.friend_name()} rewrote {name} — {came} line{'s' if came != 1 else ''} in, "
                        f"{gone} out\n\n{body}")
            _say(f"told the phone about {name}")
            sent += 1
        return sent

    def deliver_creations(self) -> int:
        """Tell the phone about a new piece under creations/ — the whole piece
        when it fits a message, else its opening and where the rest is."""
        if not self.chat_id or not getattr(config, "TELEGRAM_TELL_CREATIONS", True):
            return 0
        sent = 0
        limit = int(getattr(config, "TELEGRAM_CREATION_CHARS", 3000))
        for p in self._creations():
            rel = str(p.relative_to(config.CREATIONS_DIR)).replace("\\", "/")
            try:
                stamp = self._stamp(p)
                if rel in self.creations_seen and self.creations_seen[rel] == stamp:
                    continue
                if time.time() - p.stat().st_mtime < 5:
                    continue  # still being written
                body = p.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if getattr(config, "TELEGRAM_GATHER", None) and self._gather_for(rel) and self._gather_note(rel, p, stamp):
                continue  # it waits for its folder's hour (not noted: told now, as before)
            revised = rel in self.creations_seen
            before = self.creations_seen.get(rel)
            self.creations_seen[rel] = stamp
            self._save_creations_seen()
            folder = rel.split("/", 1)[0] if "/" in rel else ""
            kind = CREATION_KINDS.get(folder, "a piece")
            snap = WATCH_DIR / "creations" / rel
            if revised:
                head, body = self._revision(rel, kind, p, body, snap, before, limit)
            else:
                if folder == "publish":
                    head = f"📣 {chat.friend_name()} published a piece — creations/{rel}"
                else:
                    head = f"✍️ {chat.friend_name()} wrote {kind} — creations/{rel}"
                try:  # carried out of the veil by them: said so, with when they finished it and their note
                    import veil
                    unveiled = veil.unveiled_line(rel)
                except Exception:  # noqa: BLE001
                    unveiled = ""
                if unveiled:
                    head = f"🕯️ {chat.friend_name()} brought a piece out of the {veil.title()} — creations/{rel}\n{unveiled}"
                if len(body) > limit:
                    body = body[:limit].rstrip() + f"\n\n(…{len(body) - limit:,} more characters — the whole piece is at creations/{rel})"
            try:  # the bridge's copy, for the next revision to be told as what changed
                snap.parent.mkdir(parents=True, exist_ok=True)
                snap.write_text(p.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            except OSError:
                pass
            self.notice(f"{head}\n\n{body or '(empty)'}", markdown=True)
            _say(f"told the phone about {rel}")
            if not self.quiet_now():
                try:  # the sent ledger
                    import outbox
                    outbox.log_sent("piece", rel)
                except Exception:  # noqa: BLE001
                    pass
            sent += 1
        return sent

    # ---- TELEGRAM_GATHER: a friend wrote eight short pages of one project in a single wake, and the keeper's phone
    # got eight messages. {folder under creations/: "HH:MM"}: a piece under a gathered folder is not told one by one; it
    # waits in memory/telegram_gather.json and all that waited go as one notice at the folder's time — once a day, at
    # the first poll from then, never in the quiet hours or the keeper's /quiet hold. Marked seen as deliver_creations
    # marks a piece.
    def _gather_map(self) -> list[tuple[tuple, str, tuple[int, int]]]:
        raw = getattr(config, "TELEGRAM_GATHER", None) or {}
        out = []
        said = getattr(self, "_gather_said", None)
        if said is None:
            said = self._gather_said = set()
        if not isinstance(raw, dict):
            raw = {}
        for k, v in raw.items():
            folder = str(k or "").strip().replace("\\", "/").strip("/")
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v or "").strip())
            bad = (not folder or str(k).strip().startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", folder)
                   or ".." in folder.split("/") or not m or int(m.group(1)) > 23 or int(m.group(2)) > 59)
            if bad:
                if str(k) not in said:
                    said.add(str(k))
                    _say(f"(TELEGRAM_GATHER: {k!r}: {v!r} isn't a folder under creations/ and a time HH:MM — its pieces "
                         "are told one by one, as before)")
                continue
            out.append((tuple(x.lower() for x in folder.split("/") if x), folder, (int(m.group(1)), int(m.group(2)))))
        return out

    def _gather_for(self, rel: str) -> str:
        """The gathered folder a piece lives under (the longest that matches, whole path parts, any case), or ""."""
        try:
            parts = tuple(x.lower() for x in rel.split("/")[:-1])
            hits = [(len(k), f) for k, f, _ in self._gather_map() if parts[:len(k)] == k]
            return max(hits)[1] if hits else ""
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _gather_file() -> Path:
        return config.MEMORY_DIR / "telegram_gather.json"

    def _gather_load(self) -> dict:
        try:
            d = json.loads(self._gather_file().read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {"waiting": d.get("waiting") if isinstance(d.get("waiting"), dict) else {},
                        "sent_day": d.get("sent_day") if isinstance(d.get("sent_day"), dict) else {}}
        except (OSError, ValueError):
            pass
        return {"waiting": {}, "sent_day": {}}

    def _gather_save(self, d: dict) -> bool:
        try:
            f = self._gather_file()
            tmp = f.with_name(f".{f.name}.tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, f)
            return True
        except Exception as e:  # noqa: BLE001
            if not getattr(self, "_gather_unsaved_said", False):
                self._gather_unsaved_said = True
                _say(f"(gather: the waiting list can't be saved — {type(e).__name__}: {e}; pieces are told one by one)")
            return False

    def _gather_note(self, rel: str, p: Path, stamp) -> bool:
        """A piece under a gathered folder: noted to wait (its stamp, when first seen). One moved in after it was told
        (the bridge's copy of it, word for word, under another name) is taken as told. Never raises."""
        try:
            d = self._gather_load()
            w = d["waiting"].get(rel)
            if isinstance(w, dict) and w.get("stamp") == stamp:
                return True
            if rel not in self.creations_seen and not w:
                text = p.read_text(encoding="utf-8", errors="replace")
                for snap in (WATCH_DIR / "creations").rglob(p.name) if (WATCH_DIR / "creations").is_dir() else []:
                    try:
                        if snap.read_text(encoding="utf-8", errors="replace") == text:
                            self.creations_seen[rel] = stamp
                            self._save_creations_seen()
                            mine = WATCH_DIR / "creations" / rel
                            mine.parent.mkdir(parents=True, exist_ok=True)
                            mine.write_text(text, encoding="utf-8")
                            return True
                    except OSError:
                        continue
            d["waiting"][rel] = {"stamp": stamp, "first": (w or {}).get("first") or time.time()}
            return self._gather_save(d)
        except Exception as e:  # noqa: BLE001
            _say(f"(gather: {rel} not noted — {type(e).__name__}: {e})")
            return False

    def deliver_gathered(self) -> int:
        """At a gathered folder's time: all its pieces that waited, as one notice. Returns how many went."""
        if not self.chat_id or not getattr(config, "TELEGRAM_GATHER", None) or not getattr(config, "TELEGRAM_TELL_CREATIONS", True):
            return 0
        try:
            if self.quiet_now():
                return 0
            try:
                import outbox
                if outbox.hold_active():
                    return 0
            except Exception:  # noqa: BLE001
                pass
            now = datetime.now()
            today = now.date().isoformat()
            d = self._gather_load()
            sent = 0
            for _k, folder, (hh, mm) in self._gather_map():
                if d["sent_day"].get(folder) == today or (now.hour, now.minute) < (hh, mm):
                    continue
                mine = []
                for rel, w in sorted(d["waiting"].items(), key=lambda kv: float((kv[1] or {}).get("first") or 0)):
                    if self._gather_for(rel) != folder:
                        continue
                    p = config.CREATIONS_DIR / rel
                    if not p.is_file():
                        d["waiting"].pop(rel, None)  # deleted or moved out: dropped quietly
                        continue
                    try:
                        if self.creations_seen.get(rel) == self._stamp(p):
                            d["waiting"].pop(rel, None)  # told already at this very stamp (the knob off a while): not again
                            continue
                    except OSError:
                        pass
                    mine.append((rel, p))
                if not mine:
                    d["sent_day"][folder] = today
                    self._gather_save(d)
                    continue
                limit = int(getattr(config, "TELEGRAM_CREATION_CHARS", 3000))
                n = len(mine)
                parts = [f"🌅 {chat.friend_name()} — {n} piece{'s' if n != 1 else ''} from creations/{folder}, gathered"]
                for rel, p in mine:
                    body = p.read_text(encoding="utf-8", errors="replace").strip()
                    if len(body) > limit:
                        body = body[:limit].rstrip() + f"\n\n(…{len(body) - limit:,} more characters — the whole piece is at creations/{rel})"
                    sub = rel[len(folder) + 1:] if rel.lower().startswith(folder.lower() + "/") else rel
                    parts.append(f"— {sub}{' (revised)' if rel in self.creations_seen else ''}\n{body or '(empty)'}")
                try:
                    self.send("\n\n".join(parts), markdown=False)
                except Exception as e:  # noqa: BLE001 — nothing marked: the next poll tries again
                    _say(f"(the gathered pieces didn't reach the phone — {type(e).__name__}: {e}; tried again next poll)")
                    continue
                for rel, p in mine:
                    try:
                        self.creations_seen[rel] = self._stamp(p)
                        snap = WATCH_DIR / "creations" / rel
                        snap.parent.mkdir(parents=True, exist_ok=True)
                        snap.write_text(p.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
                    except OSError:
                        pass
                    d["waiting"].pop(rel, None)
                self._save_creations_seen()
                d["sent_day"][folder] = today
                self._gather_save(d)
                _say(f"told the phone about {n} gathered piece(s) from creations/{folder}")
                try:
                    import outbox
                    outbox.log_sent("piece", f"creations/{folder} ({n} gathered)")
                except Exception:  # noqa: BLE001
                    pass
                sent += n
            return sent
        except Exception as e:  # noqa: BLE001
            _say(f"(gather: {type(e).__name__}: {e})")
            return 0


    # ---- ALERTS_ON: the alert desk — the keeper's chart alerts through a Telegram channel, the friend's short reading
    # (bookalert.py). The channel's posts are set apart from what the poll hands over the moment Telegram gives them
    # (_alerts_split), so the keeper's messages — their order, their offsets, the album and long-paste waits, /stop — go
    # exactly as before. After the keeper's messages of the poll, the posts are taken in the order they came (journalled,
    # and a post not to be read answered in the channel at once); those to be read wait in _alert_wait, and AT MOST ONE
    # alert turn runs a poll — each decided again just before it (/alerts off, a guest, late by now, the hours, the
    # count), so every poll hands the keeper's own messages over first. What waits rides through /restart in the stash; a
    # held alert (ALERTS_HOLD_KINDS) is found again from the journal at its time and joins the queue. Every step here is
    # contained: a fault is one console line, the alert journalled "failed", "(no reading — the house tripped on it)" in
    # the channel — never under a reading that already went.
    def _alert_init(self) -> None:
        if not hasattr(self, "_alert_q"):
            self._alert_q, self._alert_ids, self._alert_top = [], [], 0
        if not hasattr(self, "_alert_wait"):
            self._alert_wait = []

    def _alerts_split(self, updates: list) -> list:
        """The channel's posts taken out of what Telegram handed over and queued (each once, by its update id); the rest —
        the keeper's messages and the buttons — returned as they came. A fault: every channel post set apart
        by the simplest test (the take checks its channel, the journal a second copy); only if even that fails, the
        updates as they came."""
        try:
            self._alert_init()
            out = []
            for u in updates:
                if isinstance(u, dict) and "channel_post" in u:
                    uid = int(u.get("update_id", 0) or 0)
                    self._alert_top = max(int(self._alert_top or 0), uid)
                    if uid not in self._alert_ids:
                        self._alert_ids.append(uid)
                        self._alert_q.append(u)
                    del self._alert_ids[:-200]
                    continue
                out.append(u)
            return out
        except Exception as e:  # noqa: BLE001 — never the poll down
            _say(f"(the alert desk: {type(e).__name__}: {e} — the channel's posts set apart the plain way)")
            try:
                q = self.__dict__.get("_alert_q")
                if not isinstance(q, list):
                    q = self._alert_q = []
                out = []
                for u in updates:
                    if isinstance(u, dict) and "channel_post" in u:
                        q.append(u)
                        continue
                    out.append(u)
                return out
            except Exception:  # noqa: BLE001
                return updates

    def alerts_tick(self) -> None:
        """The queued posts taken (journalled, decided; a post not read answered in the channel at once) in the order they
        came, the offset moved past each; then at most one alert turn this poll — the alerts let go before it are
        answered on the way. Never raises."""
        try:
            self._alert_init()
            q, self._alert_q = list(self._alert_q or []), []
            q.sort(key=lambda u: int(u.get("update_id", 0) or 0))
            seen, qq = set(), []
            for u in q:
                k = int(u.get("update_id", 0) or 0)
                if k not in seen:
                    seen.add(k)
                    qq.append(u)
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: {type(e).__name__}: {e})")
            return
        for u in qq:
            try:
                job = self._alert_take(u)
                if job:
                    self._alert_wait.append(job)
            except Exception as e:  # noqa: BLE001
                self._alert_trip(u, e)
            finally:
                try:
                    self.offset = max(self.offset, int(u.get("update_id", 0) or 0) + 1)
                except Exception:  # noqa: BLE001
                    pass
        morning = ""
        try:  # ALERTS_MORNING_LINE: the morning line first, then the held alerts' releases (they wait while its journal
            # line is not written)
            morning = self._alert_morning_line()
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the morning line — {type(e).__name__}: {e})")
        try:  # ALERTS_HOLD_KINDS: the held alerts whose time has come, found from the journal — each once (the stash may
            # carry one too)
            import bookalert
            due = [j for j in bookalert.held_due(time.time()) if str(j.get("aid")) not in self._alert_started_ids()]
            if morning == "later":  # not queued this poll: the morning line goes before them
                due = []
            if due and not self._alert_waits():  # never queued while a wake or a turn of the keeper's is in flight
                have = {str(j.get("aid")) for j in self._alert_wait if isinstance(j, dict)}
                for job in due:
                    if str(job.get("aid")) not in have:
                        have.add(str(job.get("aid")))
                        self._alert_wait.append(job)
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the held alerts — {type(e).__name__}: {e})")
        passed: list = []  # held alerts looked at this poll and left for a later one: the queue goes on past them
        while True:
            try:
                job = next((j for j in self._alert_wait if not any(j is x for x in passed)), None)
                if job is None:
                    return
            except Exception as e:  # noqa: BLE001
                _say(f"(the alert desk: {type(e).__name__}: {e})")
                return
            if morning == "later" and isinstance(job, dict) and job.get("held"):
                passed.append(job)  # behind the morning line whose journal line isn't written: not this poll
                continue
            try:
                got = self._alert_turn(job)
            except Exception as e:  # noqa: BLE001
                got = "ran"
                if isinstance(job, dict) and job.get("held"):  # never started twice in this process
                    self._alert_started_ids().add(str(job.get("aid")))
                self._alert_trip(job.get("u") or {}, e, job)
            if got in ("wait", "later") and isinstance(job, dict) and job.get("held"):
                passed.append(job)  # a held one waits (a wake, or its line not written yet): the next is looked at
                continue
            if got == "wait":
                return  # a wake or a turn of the keeper's in flight: tried again at the next poll
            try:
                if self._alert_wait and self._alert_wait[0] is job:
                    self._alert_wait.pop(0)
                elif passed:  # a job behind a held one left waiting
                    self._alert_wait = [j for j in self._alert_wait if j is not job]
            except Exception:  # noqa: BLE001
                self._alert_wait = []
            if got == "ran":
                return  # one alert turn a poll: the keeper's messages first, always

    def _alert_started_ids(self) -> set:
        """The held alerts this process has started to release or let go (or given up on): never started twice."""
        got = self.__dict__.get("_alert_started")
        if not isinstance(got, set):
            got = self._alert_started = set()
        return got

    def _alert_noted(self, aid: str, ok: bool) -> str:
        """A held alert's decision line at its release, journalled first: landed — "" (go on, and it is never started
        again here); not landed — "later": nothing said for it now, tried again about a minute later (said once in the
        console), until its twelve-hour bound ends it."""
        retry = self.__dict__.get("_alert_retry")
        if not isinstance(retry, dict):
            retry = self._alert_retry = {}
        if ok:
            self._alert_started_ids().add(aid)
            retry.pop(aid, None)
            return ""
        if aid not in retry:
            _say("(the alert desk: a held alert's line could not be written — tried again each minute)")
        retry[aid] = time.time() + 60
        return "later"

    def _alert_retry_wait(self, aid: str) -> bool:
        """A held alert whose line could not be written: True until its next try (about a minute on)."""
        retry = self.__dict__.get("_alert_retry")
        return isinstance(retry, dict) and aid in retry and time.time() < float(retry[aid])

    def _alert_due(self) -> bool:
        """A held alert's time has come (the journal says so): the alert desk's tick runs this poll. Never raises."""
        try:
            import bookalert
            due = bookalert.held_due(time.time())
            return bool(due) and any(str(j.get("aid")) not in self._alert_started_ids() for j in due)
        except Exception:  # noqa: BLE001
            return False

    def _alert_guest(self) -> bool:
        """A guest seated here or at any door, or a guest's turn in flight (tools._guest_seated's two tests)."""
        if self.guest:
            return True
        try:
            return bool(tools._guest_seated())
        except Exception:  # noqa: BLE001
            return True

    def _alert_gates(self) -> tuple[bool, bool, bool]:
        """What every other engine turn of the friend's checks (the penpal arrival turn): the night's quiet hours, the
        keeper's /quiet, a game or a trip in play — (night, hold, playing). A check that fails counts as held."""
        try:
            night = bool(self.quiet_now())
        except Exception:  # noqa: BLE001
            night = True
        try:
            import outbox
            hold = bool(outbox.hold_active())
        except Exception:  # noqa: BLE001
            hold = True
        try:
            import gameguard
            playing = bool(gameguard.playing()[0]) or bool(self._trip_live())
            if not playing and getattr(config, "ADVENTURES_ON", False):
                import adventure
                st = adventure.open_state()
                playing = bool(st) and not st.get("paused")
        except Exception:  # noqa: BLE001
            playing = True
        return night, hold, playing

    def _alert_waits(self) -> bool:
        """A wake in flight or a turn of the keeper's on another thread: the alert stays queued (the penpal precedent)."""
        try:
            import presence
            return bool(self.lock.locked() or presence.waking())
        except Exception:  # noqa: BLE001
            return True

    def _alert_say(self, chat_id: int, mid, line: str, aid: str = "", day: str = "", extra: dict | None = None) -> bool:
        """One engine line into the channel, as a reply to the alert's own post — never anywhere else. extra: a held
        alert's release fields on its journal line."""
        import bookalert
        try:  # ALERTS_NIGHT: inside the night without sound; outside it the call as it was
            self.api("sendMessage", chat_id=chat_id, text=line, reply_to_message_id=mid, **self._alert_quiet())
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the line didn't reach the channel — {type(e).__name__}: {e})")
            return False
        if aid:
            bookalert.note("said", aid, day, where="channel", text=line, **(extra or {}))
        return True

    @staticmethod
    def _alert_quiet() -> dict:
        """ALERTS_NIGHT: what a line into the alerts channel carries now — {"disable_notification": True} inside the
        night by this computer's clock; {} outside it or with the knob off. Never raises."""
        try:
            import bookalert
            return bookalert.silent(time.time())
        except Exception:  # noqa: BLE001
            return {}

    def _alert_morning_st(self) -> dict:
        got = self.__dict__.get("_alert_morning")
        if not isinstance(got, dict):
            got = self._alert_morning = {}
        return got

    def _alert_morning_due(self) -> bool:
        """ALERTS_MORNING_LINE: the night's morning line is not dealt with yet — the alert desk's tick runs this poll.
        Never raises; False with the knob off."""
        try:
            import bookalert
            st = self._alert_morning_st()
            return bookalert.morning_due(time.time(), st.get("done"), mark=st) is not None
        except Exception:  # noqa: BLE001
            return False

    def _alert_morning_line(self) -> str:
        """ALERTS_MORNING_LINE: at the night's end, one post in the channel with sound — not a reply — saying what came
        in the night (bookalert.morning_text); nothing came: no post. Journalled first (a "morning" line with the night's
        start and end and the count; found again after a restart), so it is never posted twice; a journal that can't be
        written: tried again each minute, as a held alert's line is. The bridge away at the end: still sent up to six
        hours late, after that skipped (journalled). Nothing came: no post and no journal line (this process knows the
        night is dealt with). Nothing of it goes into the friend's day. Returns "" — nothing to do; "sent", "skipped",
        "nothing", "not_sent"; "later" — its line not written yet (the held releases wait behind it); "failed" — a fault
        (said once, tried again each minute)."""
        import bookalert
        st = self._alert_morning_st()
        now_t = time.time()
        if st.get("retry") is not None and now_t < float(st["retry"]):
            return "later"
        if st.get("fault_retry") is not None and now_t < float(st["fault_retry"]):
            return "failed"
        got = bookalert.morning_due(now_t, st.get("done"), mark=st)
        if got is None:
            return ""
        try:
            return self._alert_morning_go(got, st, now_t)
        except Exception as e:  # noqa: BLE001 — a fault: said once a night, tried again each minute; the releases go on
            if st.get("fault") != got["end"]:
                st["fault"] = got["end"]
                _say(f"(the alert desk: the morning line — {type(e).__name__}: {e}; tried again each minute)")
            st["fault_retry"] = now_t + 60
            return "failed"

    def _alert_morning_go(self, got: dict, st: dict, now_t: float) -> str:
        import bookalert
        es = bookalert.entries()
        als = bookalert.night_alerts(got["start"], got["end"], es)
        if not als:  # nothing came: no post and no line — counted again only after a restart, from the same journal
            st["done"] = got["end"]
            st.pop("retry", None)
            return "nothing"
        what = "skipped" if got["late"] else "sent"
        aid = f"morning:{int(got['end'])}"
        day = datetime.fromtimestamp(got["end"]).date().isoformat()
        text = bookalert.morning_text(als, es) if what == "sent" else ""
        ok = bookalert.note("morning", aid, day, night_start=int(got["start"]), night_end=int(got["end"]),
                            count=len(als), tests=sum(1 for e in als if e.get("test")), what=what)
        if not ok:
            if what == "sent":
                if st.get("retry") is None:
                    _say("(the alert desk: the morning line's journal line could not be written — tried again each minute)")
                st["retry"] = now_t + 60
                return "later"
            st["done"] = got["end"]  # nothing is posted for it: nothing can be posted twice
            _say("(the alert desk: the morning line is given up — its journal line could not be written"
                 + (" for six hours" if st.get("retry") is not None else "") + "; nothing was posted)")
            st.pop("retry", None)
            return what
        st["done"] = got["end"]
        st.pop("retry", None)
        if what == "sent":
            try:  # with sound, not a reply: the call carries nothing else
                self.api("sendMessage", chat_id=bookalert.channel_id(), text=text)
            except Exception as e:  # noqa: BLE001 — never tried again: a double post is worse
                _say(f"(the alert desk: the morning line didn't reach the channel — {type(e).__name__}: {e})")
                bookalert.note("morning", aid, day, night_start=int(got["start"]), night_end=int(got["end"]),
                               count=len(als), what="not_sent", error=type(e).__name__)
                return "not_sent"
            bookalert.note("said", aid, day, where="channel", text=text)
            _say(f"(the alert desk: the morning line — {len(als)} alert(s) of the night)")
        elif what == "skipped":
            _say(f"(the alert desk: the morning line skipped — the house was away when the night ended; {len(als)} alert(s))")
        return what

    def _alert_trip(self, u: dict, e: Exception, job: dict | None = None) -> None:
        """A fault in the alert desk: one console line (the only place the fault's own words go), the alert journalled
        "failed", the tripped line in the channel — unless the reading already went: then the console only.
        Never raises."""
        try:
            _say(f"(the alert desk tripped — {type(e).__name__}: {e})")
        except Exception:  # noqa: BLE001
            pass
        if job and job.get("sent"):
            return
        try:
            import bookalert
            post = (u or {}).get("channel_post") or {}
            cid = int((post.get("chat") or {}).get("id") or 0)
            if not cid or cid != bookalert.channel_id():
                return
            aid = bookalert.alert_id(cid, post.get("message_id"))
            day = (job or {}).get("day") or bookalert.now().date().isoformat()
            x: dict = {}
            if job and job.get("held"):  # a held alert's release: its lines on the day of the release
                x, today = {"held": True}, bookalert.now().date().isoformat()
                if today != day:
                    x, day = {"alert_day": day, "held": True}, today
            try:  # the line in the channel first: a journal that can't be written never keeps it from the keeper
                self.api("sendMessage", chat_id=cid, text=bookalert.TRIPPED, reply_to_message_id=post.get("message_id"),
                         **self._alert_quiet())  # ALERTS_NIGHT: the night's silence too
                went = True
            except Exception as e3:  # noqa: BLE001
                went = False
                _say(f"(the alert desk: the line didn't reach the channel — {type(e3).__name__}: {e3})")
            bookalert.note("failed", aid, day, tripped=True, why="the house tripped on it", **x)
            if went:
                bookalert.note("said", aid, day, where="channel", text=bookalert.TRIPPED, **x)
        except Exception as e2:  # noqa: BLE001
            try:
                _say(f"(the alert desk: {type(e2).__name__}: {e2})")
            except Exception:  # noqa: BLE001
                pass

    def _alert_take(self, u: dict) -> dict | None:
        """One post: from the alert channel and an alert (a #ga1 line), not taken before — journalled and decided
        (the journal read once); one not to be read answered in the channel now. Returns the alert waiting for its turn
        when it is to be read, else None."""
        import bookalert
        post = u.get("channel_post") or {}
        cid = int((post.get("chat") or {}).get("id") or 0)
        if not bookalert.wants_posts() or cid != bookalert.channel_id():
            _say(f"(a post from another channel was dropped — chat {cid})")
            return None
        if not self.chat_id:
            _say("(an alert came before the phone was paired — let go)")
            return None
        a = bookalert.parse(post.get("text") or post.get("caption") or "")
        if a is None:
            return None  # the keeper's own words in the channel: not an alert
        es = bookalert.entries()
        mid = post.get("message_id")
        aid = bookalert.alert_id(cid, mid)
        taken = time.time()
        day = bookalert.now().date().isoformat()
        posted = float(post.get("date") or 0)
        if "bad" in a:
            if bookalert.taken_before(aid, {}, es):
                return None
            bookalert.note("alert", aid, day, unreadable=True, why=a["bad"], line=bookalert.clean_line(a.get("line")),
                           posted=posted, msg=mid)
            self._alert_say(cid, mid, bookalert.UNREADABLE, aid, day)
            return None
        if a.get("t") is not None and (abs(taken - int(a["t"])) > bookalert.BAR_FAR_S or int(a["t"]) - posted > 60):
            a["t"] = None  # a bar time a day or more away, or in the future of the post: none
        if bookalert.taken_before(aid, a, es):
            _say(f"(the same alert again — {a['sym']}; taken once)")
            return None
        a["eye"] = bookalert.clean_eye(a.pop("eye_raw", ""))
        book = bookalert.book_symbol(a["sym"])
        if not bookalert.note("alert", aid, day, posted=posted, msg=mid, kind=a["kind"], kinds=a["kinds"], sym=a["sym"],
                              book=book, px=a["px"], px_said=a["px_said"], tf=a["tf"], t_bar=a["t"], v=a["v"],
                              test=a["test"], eye=a["eye"], line=bookalert.clean_line(a["line"])):
            raise OSError("the alert desk's journal could not be written")
        night, hold, playing = self._alert_gates()
        why, words = bookalert.decide(a, posted, taken, self._alert_guest(), night, hold, playing, es)
        _say(f"an alert: {a['sym']} {a['kind']} — " + ("to be read" if not why else f"no reading ({why})"))
        if why == "held":  # ALERTS_HOLD_KINDS, outside the reading hours: held till its time, said in the channel
            self._alert_hold(a, aid, day, cid, mid, words, taken)
            return None
        if why:
            ticker = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
            bookalert.note("decision", aid, day, read=False, why=why, said=words, book=ticker, test=a["test"])
            self._alert_say(cid, mid, bookalert.channel_line(words, a["test"]), aid, day)
            return None
        job = {"u": u, "a": a, "aid": aid, "day": day, "posted": posted, "taken": taken, "how": words, "cid": cid,
               "mid": mid}
        if bookalert.is_hold_kind(a) and not bookalert.in_hours(posted):  # a night alert the house got to later
            if taken - posted > bookalert.STALE_S:  # older than the held alerts' bound: let go, no reading
                ticker = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
                bookalert.note("decision", aid, day, read=False, why="stale", said=bookalert.WHY["stale"], book=ticker,
                               test=a["test"])
                self._alert_say(cid, mid, bookalert.channel_line(bookalert.WHY["stale"], a["test"]), aid, day)
                return None
            job.update(held=True, release=taken)
        return job

    def _alert_hold(self, a: dict, aid: str, day: str, cid: int, mid, words: str, taken: float) -> None:
        """A hold-kind alert outside the reading hours: the decision journalled with its release time, one line in the
        channel for the keeper — no turn of the friend's, nothing in the visit."""
        import bookalert
        book = bookalert.book_symbol(a["sym"])
        ticker = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
        rel = bookalert.release_at(taken)
        if not bookalert.note("decision", aid, day, read=False, why="held", said=words, release=int(rel), book=ticker,
                              test=a["test"]):  # never a promise the journal can't keep: the tripped road
            raise OSError("the alert desk's journal could not be written (a held alert)")
        self._alert_say(cid, mid, bookalert.held_line(rel, a["test"]), aid, day)

    @staticmethod
    def _alert_engine_line(reply, turns: list | None = None) -> bool:
        """A turn's result that is the engine's, not the friend's words: no words, the window's line or the tools' lost
        line, the held-call rail's — or turn()'s stand-in of the friend's tool lines, known by where it comes from: only
        when the turn ended in "(…)" (the last of the friend's words in the turn), never by its shape — a reading written
        as "· " bullets is the friend's."""
        r = str(reply or "").strip()
        if not r or r == "(…)":
            return True
        try:
            held_head = chat.held_end_phone("\x00", "\x00").split("\x00")[0]
        except Exception:  # noqa: BLE001
            held_head = ""
        heads = ["(I got lost in my tools", "(my window is full", held_head]
        if any(h and r.startswith(h) for h in heads):
            return True
        mine = [str(t.get("content") or "") for t in (turns or []) if isinstance(t, dict) and t.get("role") == "assistant"]
        if not mine or mine[-1].strip() != "(…)":
            return False
        return r not in "\n".join(mine)

    def _alert_turn(self, job: dict) -> str:
        """An alert to be read, at its turn: "wait" (a wake or a turn of the keeper's in flight — tried at the next poll),
        "done" (decided again just now: no reading, said in the channel), or "ran" (the friend's turn: the bell as an
        engine turn in the open visit, as a penpal's arrival turn is — spark=True, as_keeper, tools.SPARK_TICK, the line
        marked the engine's after it — at most ALERTS_TURN_STEPS tool steps; the reply to the keeper's phone by the
        spark's road, the figures line after it; a "reading" line only for the friend's own words). A held alert's release
        (ALERTS_HOLD_KINDS): waits for a wake with no lateness bound, is let go twelve hours past its time, and answers
        "later" while its decision line could not be written (nothing said; tried again about a minute on)."""
        import bookalert
        import bookdesk
        a, aid = job["a"], job["aid"]
        held = bool(job.get("held"))  # ALERTS_HOLD_KINDS: a held alert's release (or a night alert the house got to later)
        x: dict = {}
        if held:
            if str(aid) in self._alert_started_ids():
                return "done"  # started once in this process: never again
            day = bookalert.now().date().isoformat()
            x = {"held": True} if day == job.get("day") else {"alert_day": job.get("day"), "held": True}
            rel = job.get("release")
            if job.get("damaged") or (bookalert._ok_ts(rel) and time.time() - float(rel) > bookalert.STALE_S):
                # the house was away when its time came (or its time can't be read): let go
                book = bookalert.book_symbol(a["sym"])
                ticker = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
                ok = bookalert.note("decision", aid, day, read=False, why="stale", said=bookalert.WHY["stale"],
                                    book=ticker, test=a["test"], **x)
                self._alert_started_ids().add(str(aid))  # said once, whatever the journal does
                (self.__dict__.get("_alert_retry") or {}).pop(str(aid), None)
                if not ok:
                    _say("(the alert desk: a held alert's line could not be written by its twelve-hour end — let go, "
                         "said in the channel)")
                self._alert_say(job["cid"], job["mid"], bookalert.channel_line(bookalert.WHY["stale"], a["test"]), aid,
                                day, x)
                return "done"
            if self._alert_retry_wait(str(aid)):
                return "later"  # its line could not be written: tried again about a minute on, nothing said
            if self._alert_waits():
                return "wait"  # a wake or a turn of the keeper's in flight: no lateness bound (the 12 hours above end it)
        else:
            late = bookalert._int_knob("ALERTS_LATE_MIN", 10, 0)
            if self._alert_waits() and time.time() - float(job.get("posted") or 0) <= late * 60:
                return "wait"  # a wake holds it only until it is late: then it is answered at once, below
        day = bookalert.now().date().isoformat()
        es = bookalert.entries()
        night, hold, playing = self._alert_gates()
        now_t = time.time()
        if held:
            why, words = bookalert.decide(a, job["posted"], now_t, self._alert_guest(), night, hold, playing, es,
                                          held=True)
        else:
            why, words = bookalert.decide(a, job["posted"], now_t, self._alert_guest(), night, hold, playing, es)
        if why == "held":  # it waited for its turn into the night: held now, as at a taking
            self._alert_hold(a, aid, day, job["cid"], job["mid"], words, now_t)
            return "done"
        book = bookalert.book_symbol(a["sym"])
        ticker = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
        ok = bookalert.note("decision", aid, day, read=not why, why=why or "read", said=words if why else "",
                            how="" if why else words, book=ticker, test=a["test"], **x)
        if held:  # the release's decision first: if it didn't land, nothing is said or read for it now
            held_got = self._alert_noted(str(aid), ok)
            if held_got:
                return held_got
        if why:
            self._alert_say(job["cid"], job["mid"], bookalert.channel_line(words, a["test"]), aid, day,
                            *([x] if x else []))
            return "done"
        used: dict = {}  # ALERTS_SESSION_PAGES: whose page stood on the bell
        used_kw = {"used": used} if bookalert.session_on() else {}
        if held:
            came = float(job.get("posted") or 0) or float(job.get("taken") or now_t)
            self._alert_say(job["cid"], job["mid"], bookalert.coming_held(came, a["test"], bookalert.now().date()), aid,
                            day, x)
            text = bookalert.bell(a, words, job["posted"], now_t, held={"came": came, "reached": job.get("taken") or came},
                                  **used_kw)
        else:
            self._alert_say(job["cid"], job["mid"], bookalert.channel_line("", a["test"]), aid, day)
            text = bookalert.bell(a, words, job["posted"], now_t, **used_kw)
        pre = None
        if getattr(config, "SIZE_ON", False):  # SIZE_SHOW_FRIEND: the block in the friend's bell too, only when chosen
            pre = self._size_pre(job)
            if pre is not None:
                import booksize
                text = booksize.with_block(text, pre)
        steps = bookalert._int_knob("ALERTS_TURN_STEPS", 3, 1)
        got: list = []
        had = "_send_spark" in self.__dict__
        prev = self.__dict__.get("_send_spark")
        road = self._send_spark

        def _caught(reply, _road=road):
            got.append(reply)
            job["sent"] = True
            return _road(reply)
        self._send_spark = _caught
        if getattr(config, "SIZE_ON", False):  # an alert turn ran this poll: a /read waits for the next
            self._alert_turns_n = self.__dict__.get("_alert_turns_n", 0) + 1
        _say(f"an alert: a turn of theirs ({a['sym']})")
        tools.SPARK_TICK = True
        try:
            self.turn(text, as_keeper=True, spark=True, marks={"_alert": aid}, max_steps=steps)
        finally:
            tools.SPARK_TICK = False
            if had:
                self._send_spark = prev
            else:
                self.__dict__.pop("_send_spark", None)
            try:  # whatever happened in it: what came after its bell is the alert's (the guest view, the carry)
                k = next((i for i in range(len(self.history) - 1, -1, -1)
                          if isinstance(self.history[i], dict) and self.history[i].get("_alert") == aid), None)
                for t in (self.history[k + 1:] if k is not None else []):
                    if isinstance(t, dict) and not t.get("_alert"):
                        t["_alert_part"] = aid
            except Exception:  # noqa: BLE001
                pass
        mine = next((t for t in reversed(self.history) if t.get("role") == "user" and t.get("_alert") == aid), None)
        if mine is not None:  # the line is the engine's, not the keeper's
            mine["_engine"] = mine["_spark"] = True
        at = next((j for j in range(len(self.history) - 1, -1, -1) if self.history[j] is mine), -1)
        ran = at >= 0 and any(t.get("role") == "assistant" for t in self.history[at + 1:])
        if not ran:
            if mine is not None and self.history and self.history[-1] is mine:
                self.history.pop()  # nor its line, when it is still the last thing in the visit
            bookalert.note("failed", aid, day, why="the brain was away, or something stopped the turn before an answer",
                           **x)
            self._checkpoint()
            return "ran"
        for t in self.history[at + 1:]:
            t["_alert_part"] = aid  # the turn's steps and words: what a guest's view sets aside
        stopped = any(t.get("_stopped") for t in self.history[at + 1:])
        reply = got[0] if got else None
        if stopped:
            bookalert.note("failed", aid, day, why="stopped from the phone", **x)
        elif reply is None or self._alert_engine_line(reply, self.history[at + 1:]):
            bookalert.note("failed", aid, day, why="the turn ended on an engine line, not the friend's words", **x)
        else:
            try:
                found = bookalert.figures(str(reply), text)
                if found:
                    self._try_send(f"({bookdesk.figures_line(found)})", markdown=False)
            except Exception as e:  # noqa: BLE001 — the reading went: it stands
                found = []
                _say(f"(the alert desk: the figures check tripped — {type(e).__name__}: {e})")
            pg = self._session_told(ticker, used)  # ALERTS_SESSION_PAGES: the keeper's line on whose page it was
            try:
                bookalert.note("reading", aid, day, text=str(reply), figures=found, book=ticker, test=a["test"], **x, **pg)
                bookalert.note("said", aid, day, where="phone", text=str(reply), **x)
            except Exception as e:  # noqa: BLE001
                _say(f"(the alert desk: the journal tripped after the reading — {type(e).__name__}: {e})")
            if getattr(config, "SIZE_ON", False):  # the stop-and-size block, after the reading and its figures line
                self._size_after(job, ticker, day, x, pre)
        self._checkpoint()
        return "ran"

    def _session_told(self, ticker: str, used: dict) -> dict:
        """ALERTS_SESSION_PAGES: after the friend's own reading, when the trading session's page stood on the bell — one
        engine line to the keeper's chat saying whose page it was (outside the friend's words and history; never with a
        guest seated), and the journal's fields for the reading line. {} — nothing said, nothing added. Never raises."""
        try:
            import bookalert
            page = (used or {}).get("session")
            if not page or not bookalert.session_on():
                return {}
            if not self._alert_guest():
                self._try_send(bookalert.session_line(ticker, page), markdown=False)
            return {"page": "session", "page_day": page["written"].date().isoformat()}
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the session page's line tripped — {type(e).__name__}: {e})")
            return {}

    @staticmethod
    def _alerts_cmd(text: str) -> bool:
        low = str(text or "").strip().lower()
        return low == "/alerts" or low.startswith("/alerts ") or low.startswith("/alerts@")

    def alerts_take(self, text: str) -> bool:
        """/alerts — how the desk stands, the last five alerts; /alerts off, /alerts on. The keeper's own chat only: with a
        guest seated, the book's closed line. Always answered here, whatever is wrong: never raises."""
        if not self._alerts_cmd(text):
            return False
        try:
            import bookalert
            low = str(text or "").strip().lower()
            if self._tr_guest():
                self._tr_send(self._tr_closed())
                return True
            arg = low.split()[1] if len(low.split()) > 1 else ""
            if arg == "off":
                self._tr_send("(the alert desk is paused — alerts are still kept, none is read; /alerts on to read again)"
                              if bookalert.set_paused(True) else "(the book is busy — nothing changed, try again)")
            elif arg == "on":
                self._tr_send("(the alert desk is on — the next alert in the reading hours is read)"
                              if bookalert.set_paused(False) else "(the book is busy — nothing changed, try again)")
            elif arg:
                self._tr_send("(/alerts alone shows how the desk stands; /alerts off, /alerts on)")
            else:
                self._tr_send(bookalert.status())
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: /alerts — {type(e).__name__}: {e})")
            try:
                self._tr_send("(/alerts: the house tripped on it — try again in a moment)")
            except Exception:  # noqa: BLE001
                pass
        return True

    def _bells_out(self, hist: list, upto: int = 0) -> tuple[list, int]:
        """ALERTS_CUT_UNANSWERED, at a start: the visit without the bells the friend never answered (chat.cut_bells), and
        `upto` — a place in it — moved with them. A bell that reads as the keeper's goes only when the journal has its
        alert, to be read and never answered. Each alert cut gets its "failed" line in the journal and one line to the
        keeper; one whose end the journal already has gets neither (so a second start says nothing). A /read's own restart
        look (_read_lost_check) says and writes its. Never raises: a fault, and the visit is as it was."""
        found: list = []  # each alert's bell cut: (its decision or None, whether the journal has its end)

        def look(bell: str, engines: bool) -> bool:
            if not bell.startswith(chat.ALERT_BELL_HEAD):
                return False
            try:
                import bookalert
                got = bookalert.cut_decision(bell, bookalert.entries(), [d["id"] for d, _e in found if d],
                                             keepers=not engines)
            except Exception as e:  # noqa: BLE001 — not known: the keeper's stays, the engine's goes without a line
                _say(f"(the alert desk: a cut alert's journal — {type(e).__name__}: {e})")
                got = (None, False)
            if engines or got[0] is not None:
                found.append(got)
            return got[0] is not None
        try:
            if not chat.alerts_cut_on():
                return hist, upto
            kept, cut, stuck = chat.cut_bells(hist, look)
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the unanswered bells — {type(e).__name__}: {e}; the visit is left as it was)")
            return hist, upto
        if stuck:
            _say(f"(the alert desk: {stuck} bell(s) without an answer left in the visit — the keeper's words may be in it, "
                 "or the journal doesn't show the alert unanswered)")
        if len(cut) > len(found):
            _say(f"(/read: {len(cut) - len(found)} bell(s) the friend had not answered taken out of the visit)")
        told = self.__dict__.setdefault("_bells_told", set())  # one start looks more than once: said once, whatever the
        for d, ended in reversed(found):  # journal does
            try:
                _say("(the alert desk: a bell the friend had not answered taken out of the visit — "
                     + ("its alert was not found in the journal)" if d is None else
                        f"{d.get('book')}{', its end already in the journal' if ended else ''})"))
                if d is not None and not ended and d["id"] not in told:
                    told.add(d["id"])
                    self._bell_cut_told(d)
            except Exception as e:  # noqa: BLE001 — the bells are out whatever the journal or the phone does
                _say(f"(the alert desk: a cut alert's line — {type(e).__name__}: {e})")
        return kept, upto - sum(1 for c in cut if c["gone"] and c["at"] < upto)

    def _bell_cut_told(self, d: dict) -> None:
        """The journal's line for an alert whose reading a stop cut off, on its decision's day, then the keeper's: under
        the alert's own post, or in the keeper's chat when it can't go there (not with a guest seated)."""
        import bookalert
        aid, day = str(d.get("id") or ""), str(d.get("day") or "")
        x = {k: d[k] for k in ("alert_day", "held") if k in d}
        if not bookalert.note("failed", aid, day, why=bookalert.cut_why(), cut=True, **x):
            _say("(the alert desk: a cut alert's line could not be written in the journal)")
        line = bookalert.cut_line(str(d.get("book") or ""), bool(d.get("test")))
        try:
            cid, mid = (int(v) for v in aid.split(":"))
        except ValueError:
            cid = mid = 0
        if getattr(self, "TAG", "telegram") != "telegram":
            cid = 0  # the channel is Telegram's: another door's bridge has no road to it
        if cid and mid and self._alert_say(cid, mid, line, aid, day, x):
            return
        if self.chat_id and not self._alert_guest() and self._try_send(line, markdown=False):
            bookalert.note("said", aid, day, where="phone", text=line, **x)

    def _alerts_stash(self) -> dict | None:
        """What the alert desk holds and hasn't finished — posts set apart, alerts waiting for their turn — for
        the stash, so /restart loses none (its offset may already be past them). None when there is nothing."""
        try:
            q = list(getattr(self, "_alert_q", None) or [])
            w = [{k: v for k, v in j.items() if k != "sent"} for j in (getattr(self, "_alert_wait", None) or [])]
            if not q and not w:
                return None
            return {"q": q, "wait": w, "ids": list(getattr(self, "_alert_ids", None) or [])[-200:],
                    "top": int(getattr(self, "_alert_top", 0) or 0)}
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the stash — {type(e).__name__}: {e})")
            return None

    def _alerts_unstash(self, d) -> int:
        try:
            if not isinstance(d, dict):
                return 0
            self._alert_init()
            self._alert_q.extend(x for x in (d.get("q") or []) if isinstance(x, dict))
            self._alert_wait.extend(x for x in (d.get("wait") or []) if isinstance(x, dict) and x.get("a"))
            self._alert_ids.extend(int(x) for x in (d.get("ids") or []))
            self._alert_top = max(int(self._alert_top or 0), int(d.get("top") or 0))
            return len(self._alert_q) + len(self._alert_wait)
        except Exception as e:  # noqa: BLE001
            _say(f"(the alert desk: the resume — {type(e).__name__}: {e})")
            return 0

    # ---- SIZE_ON: the stop-and-size block (booksize.py) — after the friend's reading on an alert, and /read ----------
    # The block is the house's message to the keeper's chat — never the friend's words, never in their history or in
    # what their brain is shown (unless SIZE_SHOW_FRIEND: then it stands in the bell too, under its own engine bracket).
    # A fault in the sums never touches the reading: one console line, and the refusal line. Nothing of it with a guest.
    def _size_alert_work(self, job: dict) -> dict:
        """The block for an alert at its price (px as the alert wrote it); a held one says its price is the alert's, from
        when it came."""
        import bookalert
        import booksize
        a = job["a"]
        book = bookalert.book_symbol(a["sym"])
        name = (bookalert.resolve(book) if book else "") or a["sym"].partition(":")[2]
        line = ""
        if job.get("held"):
            came = float(job.get("posted") or 0) or float(job.get("taken") or time.time())
            line = booksize.PRICE_HELD.format(came=bookalert.hm_said(came, bookalert.now().date()))
        entry = booksize._dec(a.get("px_said")) if isinstance(a.get("px_said"), str) else None
        if entry is None and isinstance(a.get("px"), (int, float)) and not isinstance(a.get("px"), bool):
            entry = booksize._dec(repr(float(a["px"])))
        forms = booksize._forms(name) | booksize._forms(a["sym"].partition(":")[2])
        return booksize.work(name, entry, forms=forms, quote=name, price_line=line, test=bool(a.get("test")))

    def _size_pre(self, job: dict) -> dict | None:
        """(SIZE_SHOW_FRIEND) The block worked out before the friend's turn, to stand in the bell — None unless that is
        chosen (and not for a core name, nor with a guest seated)."""
        try:
            import booksize
            if not booksize.on() or not booksize.show_friend() or self._alert_guest():
                return None
            got = self._size_alert_work(job)
            return got if got.get("text") else None
        except Exception as e:  # noqa: BLE001
            _say(f"(the house's stop and size: the bell's part tripped — {type(e).__name__}: {e})")
            return None

    def _size_after(self, job: dict, ticker: str, day: str, x: dict, pre: dict | None = None) -> None:
        """The reading on an alert went (and its figures line): the house's block to the keeper's chat as its own
        message, journalled as a "size" line (went or refused, the reason word, the stop's inputs — no amount of the
        account). A core name: nothing at all. Never raises."""
        import bookalert
        test = bool((job.get("a") or {}).get("test"))
        try:
            import booksize
            if not booksize.on():
                return
            if self._alert_guest():
                _say("(the house's stop and size: a guest is seated — not sent)")
                return
            got = pre if pre is not None else self._size_alert_work(job)
        except Exception as e:  # noqa: BLE001
            _say(f"(the house's stop and size tripped — {type(e).__name__}: {e})")
            try:
                import booksize
                got = booksize.refusal(ticker, "tripped", test)
            except Exception:  # noqa: BLE001
                return
        if not got.get("text"):
            return  # a core name: nothing at all
        self._try_send(got["text"], markdown=False)
        try:
            import booksize
            bookalert.note("size", job["aid"], day, book=got.get("name") or ticker, test=test,
                           **booksize.journal_fields(got), **(x or {}))
        except Exception as e:  # noqa: BLE001
            _say(f"(the house's stop and size: the journal tripped — {type(e).__name__}: {e})")

    @staticmethod
    def _size_cmd(text: str) -> bool:
        words = str(text or "").strip().lower().split()
        return bool(words) and words[0].split("@", 1)[0] in ("/read", "/core")

    CORE_HELP = "(/core shows the core names; /core NAME marks one core, /core -NAME takes it off)"

    @staticmethod
    def _read_help() -> str:
        return (f"(/read NAME — {chat.friend_name()}'s reading on a name, then the house's stop and size; a price may "
                "follow: /read ABCD 12.50)")

    def size_take(self, text: str) -> bool:
        """/read NAME [price], /core [NAME | -NAME | NAME off] — the keeper's own chat only: with a guest seated, the
        book's closed line and nothing else. Always answered here; never raises."""
        if not self._size_cmd(text):
            return False
        try:
            words = str(text or "").strip().split()
            cmd = words[0].lower().split("@", 1)[0]
            if self._tr_guest():
                self._tr_send(self._tr_closed())
                return True
            import booksize
            booksize.core_list()  # a damaged core list is set aside here, and said once, first
            notice = booksize.take_notice()
            if notice:
                self._tr_send(notice)
            if cmd == "/core":
                self.core_take(words[1:])
            else:
                self.read_take(words[1:])
        except Exception as e:  # noqa: BLE001
            _say(f"(size: {type(e).__name__}: {e})")
            try:
                self._tr_send("(the house tripped on it — try again in a moment)")
            except Exception:  # noqa: BLE001
                pass
        return True

    def core_take(self, args: list) -> None:
        """/core — the list; /core NAME adds, /core -NAME (or /core NAME off) takes it off."""
        import booksize
        if not args:
            names = booksize.core_list()
            self._tr_send(f"Core names — no stop or size for them: {', '.join(names)}." if names else
                          "No name is marked core: every name gets the house's stop and size.")
            return
        off = args[0].startswith("-") or (len(args) == 2 and args[1].lower() == "off")
        if len(args) > 2 or (len(args) == 2 and args[1].lower() != "off"):
            self._tr_send(self.CORE_HELP)
            return
        sym = booksize.plain_symbol(args[0][1:] if args[0].startswith("-") else args[0])
        if not sym:
            self._tr_send(self.CORE_HELP)
            return
        ok, said, changed = booksize.set_core(sym, not off)
        pre = f"({said})\n" if said else ""
        if not ok:
            self._tr_send(pre + "(the book is busy — nothing changed, try again)")
        elif off:
            self._tr_send(pre + (f"{sym} is no longer marked core: it gets the house's stop and size." if changed else
                                 f"{sym} is not marked core."))
        else:
            self._tr_send(pre + (f"{sym} is marked core now: no stop or size for it." if changed else
                                 f"{sym} is marked core already."))

    def read_take(self, args: list) -> None:
        """/read NAME [price]: the name found (the book, the watch list, the price feed), journalled as asked, put at the
        front of the analyst's research queue, and the friend's turn queued (read_tick). One at a time."""
        import bookalert
        import booksize
        if not bookalert.on() or not _alerts_can_run():
            self._tr_send("(/read needs the alert desk on — ALERTS_ON, with its channel)")
            return
        if not args or len(args) > 2:
            self._tr_send(self._read_help())
            return
        price = None
        if len(args) == 2:
            price = booksize.price_arg(args[1])
            if price is None:
                self._tr_send(f"(the price must be a number above zero — /read {args[0][:20]} 12.50)")
                return
        job = self.__dict__.get("_read_job")
        if job:
            self._tr_send(f"One reading at a time — {job.get('name')} is still with {chat.friend_name()}.")
            return
        kind = booksize.share_kind(booksize.plain_symbol(args[0]))
        r = booksize.resolve(args[0])
        kind = kind or (r or {}).get("kind") or ""
        if kind:  # an index, a future, a currency: not a share — no reading, no block
            self._tr_send(booksize.NOT_SHARE.format(name=(r or {}).get("name") or args[0][:24].upper(),
                                                    what=booksize.NOT_SHARE_WHAT[kind]))
            return
        if r is None:
            self._tr_send(f"I don't know {args[0][:24].upper()} — it is not in the book or on the watch list, and the "
                          "price feed has nothing on it.")
            return
        rid = booksize.new_id()
        day = bookalert.now().date().isoformat()
        if not bookalert.note("asked", rid, day, book=r["name"], how=r["how"], price="given" if price is not None else "last"):
            self._tr_send("(the book is busy — nothing was asked, try again)")
            return
        if not booksize.note_ask(r["research"]):
            _say("(size: the research queue could not be written — the reading goes on)")
        self._read_job = {"id": rid, "name": r["name"], "r": r, "price": price, "asked_t": time.time(), "day": day}
        _say(f"/read: {r['name']} ({r['how']}) — the friend's turn at the next poll")

    def read_tick(self) -> None:
        """The keeper's /read at its turn: run, or wait (a wake, a turn of the keeper's in flight); once it is done, the
        next may be asked. Never raises."""
        job = self.__dict__.get("_read_job")
        if not job:
            return
        try:
            got = self._read_turn(job)
        except Exception as e:  # noqa: BLE001
            got = "done"
            _say(f"(/read tripped — {type(e).__name__}: {e})")
            try:
                self._tr_send(f"(the house tripped on your /read of {job.get('name')} — ask again in a moment)")
                import bookalert
                bookalert.note("failed", job.get("id") or "", job.get("day") or "", why="tripped")
            except Exception:  # noqa: BLE001
                pass
        if got != "wait":
            self._read_job = None

    def _read_told_wait(self, job: dict) -> None:
        """A /read that has to wait — behind a wake, a turn of the keeper's or a call's, or an alert's turn — says so to
        the keeper once, promising no reading. Never raises."""
        try:
            if not isinstance(job, dict) or job.get("told_wait"):
                return
            job["told_wait"] = True
            import bookalert
            import booksize
            late = bookalert._int_knob("ALERTS_LATE_MIN", 10, 0)
            self._tr_send(booksize.read_wait(job.get("name") or "", booksize.minutes_said(late)))
        except Exception as e:  # noqa: BLE001
            _say(f"(/read: the wait's line tripped — {type(e).__name__}: {e})")

    def _read_lost_check(self) -> None:
        """Once a bridge: a /read asked in the last 24 hours with nothing after it in the journal (the bridge restarted
        while it waited or ran) — one line to the keeper, and a "failed" line ("lost") so it is said once and the day's
        copy says so. Never while a guest is seated: looked at again at the first poll after they have gone. Never
        raises."""
        try:
            if self._tr_guest() or self._alert_guest():
                return
        except Exception:  # noqa: BLE001
            return
        self._read_lost_done = True
        try:
            import bookalert
            import booksize
            if not bookalert.on():
                return
            for a in booksize.lost_reads(booksize.journal_for_lost(), time.time()):
                if self.__dict__.get("_read_job") and self._read_job.get("id") == a.get("id"):
                    continue
                bookalert.note("failed", a["id"], str(a.get("day") or ""), why="lost")
                self._tr_send(booksize.read_lost(a.get("book") or "the name"))
        except Exception as e:  # noqa: BLE001
            _say(f"(/read: the restart's look tripped — {type(e).__name__}: {e})")

    def _read_work(self, job: dict) -> dict:
        """The block for a /read: the keeper's price, else the last the house has — the block says which."""
        import booksize
        r = job["r"]
        if job.get("price") is not None:
            e = job["price"]
            line = booksize.PRICE_YOURS.format(px=booksize.price_said(e))
            return booksize.work(job["name"], e, forms=r["forms"], quote=r.get("quote") or "", price_line=line,
                                 read=True)
        e, line, old = booksize.last_price(r)
        return booksize.work(job["name"], e, forms=r["forms"], quote=r.get("quote") or "", price_line=line, read=True,
                             entry_old=old)

    def _read_block(self, job: dict, pre: dict | None = None) -> None:
        """The house's block after a /read (the reading, or the line that there was none): to the keeper's chat,
        journalled. Never with a guest seated. Never raises."""
        import bookalert
        name = job.get("name") or ""
        try:
            import booksize
            if self._alert_guest():
                _say("(the house's stop and size: a guest is seated — not sent)")
                return
            got = pre if pre is not None else self._read_work(job)
        except Exception as e:  # noqa: BLE001
            _say(f"(the house's stop and size tripped — {type(e).__name__}: {e})")
            try:
                import booksize
                got = booksize.refusal(name, "tripped")
            except Exception:  # noqa: BLE001
                return
        if got.get("text"):
            self._try_send(got["text"], markdown=False)
        try:
            import booksize
            bookalert.note("size", job["id"], job["day"], book=name, **booksize.journal_fields(got))
        except Exception as e:  # noqa: BLE001
            _say(f"(the house's stop and size: the journal tripped — {type(e).__name__}: {e})")

    def _read_turn(self, job: dict) -> str:
        """A /read at its turn, built as an alert's turn is (_alert_turn): an engine turn in the open visit — spark=True,
        as_keeper, tools.SPARK_TICK, the line marked the engine's, ALERTS_TURN_STEPS tool steps at most — the reply to
        the keeper's phone by the spark's road, the figures line after it, then the house's block. Not counted among the
        day's readings; no reading-hours gate (the keeper asked). A guest seated: the closed line, nothing else. A wake or
        a turn of the keeper's (or a call's) in flight: "wait", as an alert waits, up to ALERTS_LATE_MIN minutes — then
        said, with the block. A game or a trip running: said, with the block. The turn ending without the friend's own
        words: one line that there was no reading, and the block."""
        import bookalert
        import booksize
        import bookdesk
        rid, name, r, jd = job["id"], job["name"], job["r"], job["day"]
        fn = chat.friend_name()
        if self._alert_guest():
            self._tr_send(self._tr_closed())
            bookalert.note("failed", rid, jd, why="guest")
            return "done"
        if self._alert_waits():
            late = bookalert._int_knob("ALERTS_LATE_MIN", 10, 0)
            waited = time.time() - float(job.get("asked_t") or 0)
            if waited <= late * 60:
                self._read_told_wait(job)  # never silent: the keeper is told once that it waits
                return "wait"
            n = max(1, int(waited // 60))
            self._tr_send(f"{fn} was busy for {n} minute{'s' if n != 1 else ''} — no reading on {name}; ask again later.")
            bookalert.note("failed", rid, jd, why="busy")
            self._read_block(job)
            return "done"
        _night, _hold, playing = self._alert_gates()  # the keeper asked: the night's quiet and /quiet are no gate here
        if playing:
            self._tr_send(f"A game or a trip is running — no reading on {name} now.")
            bookalert.note("failed", rid, jd, why="playing")
            self._read_block(job)
            return "done"
        used: dict = {}  # ALERTS_SESSION_PAGES: whose page stood on the bell
        text = booksize.read_bell(name, r["forms"], **({"used": used} if bookalert.session_on() else {}))
        pre = None
        if booksize.show_friend():  # SIZE_SHOW_FRIEND: the block in the bell too
            try:
                got_pre = self._read_work(job)
                if got_pre.get("text"):
                    pre = got_pre
                    text = booksize.with_block(text, pre)
            except Exception as e:  # noqa: BLE001
                _say(f"(the house's stop and size: the bell's part tripped — {type(e).__name__}: {e})")
        steps = bookalert._int_knob("ALERTS_TURN_STEPS", 3, 1)
        got: list = []
        had = "_send_spark" in self.__dict__
        prev = self.__dict__.get("_send_spark")
        road = self._send_spark

        def _caught(reply, _road=road):
            got.append(reply)
            return _road(reply)
        self._send_spark = _caught
        _say(f"/read: a turn of theirs ({name})")
        tools.SPARK_TICK = True
        try:
            self.turn(text, as_keeper=True, spark=True, marks={"_alert": rid}, max_steps=steps)
        finally:
            tools.SPARK_TICK = False
            if had:
                self._send_spark = prev
            else:
                self.__dict__.pop("_send_spark", None)
            try:  # what came after its bell is the reading's (the guest view, the carry)
                k = next((i for i in range(len(self.history) - 1, -1, -1)
                          if isinstance(self.history[i], dict) and self.history[i].get("_alert") == rid), None)
                for t in (self.history[k + 1:] if k is not None else []):
                    if isinstance(t, dict) and not t.get("_alert"):
                        t["_alert_part"] = rid
            except Exception:  # noqa: BLE001
                pass
        mine = next((t for t in reversed(self.history) if t.get("role") == "user" and t.get("_alert") == rid), None)
        if mine is not None:  # the line is the engine's, not the keeper's
            mine["_engine"] = mine["_spark"] = True
        at = next((j for j in range(len(self.history) - 1, -1, -1) if self.history[j] is mine), -1)
        ran = at >= 0 and any(t.get("role") == "assistant" for t in self.history[at + 1:])
        if not ran:
            if mine is not None and self.history and self.history[-1] is mine:
                self.history.pop()
            bookalert.note("failed", rid, jd, why="the brain was away, or something stopped the turn before an answer")
            self._tr_send(f"{fn} gave no reading on {name}.")
            self._read_block(job, pre)
            self._checkpoint()
            return "ran"
        stopped = any(t.get("_stopped") for t in self.history[at + 1:])
        reply = got[0] if got else None
        if stopped or reply is None or self._alert_engine_line(reply, self.history[at + 1:]):
            bookalert.note("failed", rid, jd, why="stopped from the phone" if stopped else
                           "the turn ended on an engine line, not the friend's words")
            self._tr_send(f"{fn} gave no reading on {name}.")
        else:
            try:
                found = bookalert.figures(str(reply), text)
                if found:
                    self._try_send(f"({bookdesk.figures_line(found)})", markdown=False)
            except Exception as e:  # noqa: BLE001 — the reading went: it stands
                found = []
                _say(f"(/read: the figures check tripped — {type(e).__name__}: {e})")
            pg = self._session_told(name, used)  # ALERTS_SESSION_PAGES: the keeper's line on whose page it was
            try:
                bookalert.note("reading", rid, jd, text=str(reply), figures=found, book=name, test=False, read=True, **pg)
                bookalert.note("said", rid, jd, where="phone", text=str(reply))
            except Exception as e:  # noqa: BLE001
                _say(f"(/read: the journal tripped after the reading — {type(e).__name__}: {e})")
        self._read_block(job, pre)
        self._checkpoint()
        return "ran"

    # ---- PORTFOLIO_ON: /trade — the keeper's investment book on the phone ------------------------------------------
    # All of it the engine's: no turn of the friend's, nothing in their history or transcript, no brain call, the
    # pause's clock untouched. One flow at a time (self._trade); a typed answer is taken only as a reply to the flow's
    # own prompt; the flow lapses after TRADE_FLOW_MIN minutes.
    TRADE_FLOW_MIN = 15

    def _tr_send(self, text: str, rows=None, reply: bool = False, pre: bool = False) -> int:
        """One message; its id (0 when it didn't go). rows: [[(label, data)]]; reply: Telegram's force_reply."""
        import html as _html
        params = {"chat_id": self.chat_id, "text": text}
        if pre:
            params["text"] = "<pre>" + _html.escape(text) + "</pre>"
            params["parse_mode"] = "HTML"
        if rows:
            params["reply_markup"] = self._pp_markup(rows)
        elif reply:
            params["reply_markup"] = json.dumps({"force_reply": True, "input_field_placeholder": "your answer"})
        try:
            got = self.api("sendMessage", **params) or {}
            return int(got.get("message_id") or 0) if isinstance(got, dict) else 0
        except Exception as e:  # noqa: BLE001
            _say(f"trade: a message didn't go ({type(e).__name__}: {e})")
            return 0

    def _tr_paper(self, which: str | None = None) -> str:
        import portfolio as pf
        if not pf.paper_on():  # one book: nothing is PAPER
            return ""
        return "PAPER · " if (which or pf.open_book()) == "paper" else ""

    @staticmethod
    def _tr_b(which: str) -> str:
        return "r" if which == "real" else "p"

    def _tr_closed(self) -> str:
        """Closed: who, where, how to open it — or that the seat file can't be read and how to mend it."""
        try:
            import portfolio as pf
            if self.guest and "telegram" not in (pf.seats() or {"telegram": ""}):
                pf.seat("telegram", self.guest)
            return pf.closed_line()
        except Exception:  # noqa: BLE001
            return "(the book stays closed while a guest is here)"

    @staticmethod
    def _parlor_addr() -> tuple[str, int]:
        """The desk page's own HOST and PORT, read from parlor.py's text — importing parlor would start its session
        (and let its seat go)."""
        try:
            import ast
            tree = ast.parse((Path(__file__).resolve().parent / "parlor.py").read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Tuple) \
                        and [getattr(t, "id", "") for t in node.targets[0].elts] == ["HOST", "PORT"]:
                    host, port = ast.literal_eval(node.value)
                    return str(host), int(port)
        except Exception:  # noqa: BLE001
            pass
        return "127.0.0.1", 8765

    @classmethod
    def _parlor_guest(cls) -> str:
        """The desk page's guest, asked of the parlor itself (its HOST:PORT); "" when it isn't running."""
        try:
            host, port = cls._parlor_addr()
            req = urllib.request.Request(f"http://{host}:{port}/guest", data=b"{}",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2) as r:
                return str(json.loads(r.read().decode("utf-8")).get("guest") or "")
        except Exception:  # noqa: BLE001
            return ""

    def trade_unseat(self) -> None:
        """/trade unseat — the keeper's: the seat file rewritten from the doors' true state. Not while a guest
        sits at this phone."""
        import portfolio as pf
        if self.guest:
            self._tr_send(f"({self.guest_label()} is seated here — /guest off lets them go, and the book opens then)")
            return
        self._tr_send(pf.unseat_all({"telegram": "", "parlor": self._parlor_guest()}))

    def _tr_guest(self) -> bool:
        """A guest seated here, or at any door (the book's seat file)."""
        if self.guest:
            return True
        try:
            import portfolio as pf
            return bool(pf.guest_here())
        except Exception:  # noqa: BLE001
            return True

    def trade_menu(self) -> None:
        import portfolio as pf
        if getattr(config, "PORTFOLIO_DESK_WAKE", "") is None or str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip():
            try:
                import bookdesk
                bad = bookdesk.bad_knob()
                if bad and not getattr(self, "_desk_bad_said", False):
                    self._desk_bad_said = True
                    self._tr_send(f"({bad})")
                if bookdesk.on() and bookdesk.paused():
                    self._tr_send("(the desk is paused — no desk wake and no morning message; /trade resume starts them again)")
            except Exception:  # noqa: BLE001
                pass
        if not pf.paper_on():  # one book: no Paper / Real
            news = pf.adoption_news("phone")
            if news:
                self._tr_send(f"({news})")
            news = pf.settle_news("phone")
            if news:
                self._tr_send(f"({news})")
            self._tr_send("📒 the book", [[("📒 Book", "tr:b"), ("➕ Record", "tr:r")], [("✏️ Fix", "tr:f")] + self._acct_btn(),
                                         [("🌅 Brief", f"tr:bf:{self._tr_b(pf.open_book())}")] + self._watch_btn()
                                         + self._month_btn()])
            return
        paper = pf.open_book() == "paper"
        if not pf.state_readable():
            self._tr_send("(could not read which book was open — showing PAPER; tap Real to switch)")
        self._tr_send(f"📒 the book — {'the PAPER book (practice) is open' if paper else 'the REAL book is open'}",
                      [[("📒 Book", "tr:b"), ("➕ Record", "tr:r")],
                       [("✏️ Fix", "tr:f"), ("🧪 Paper ✓" if paper else "🧪 Paper", "tr:o:paper"),
                        ("💼 Real ✓" if not paper else "💼 Real", "tr:o:real")],
                       [("🌅 Brief", f"tr:bf:{self._tr_b(pf.open_book())}")] + self._watch_btn() + self._acct_btn()
                       + self._month_btn()])

    # ---- PORTFOLIO_WATCH: 👁 Watch — the names the keeper and the friend are considering ------------------------------
    @staticmethod
    def _watch_on() -> bool:
        return bool(getattr(config, "PORTFOLIO_WATCH", False)) and bool(getattr(config, "PORTFOLIO_ON", False))

    def _watch_bought(self, rec) -> str:
        """A buy of a watched name, kept: the name leaves the watch list — said on the kept line."""
        if not self._watch_on():
            return ""
        try:
            import bookwatch
            return bookwatch.on_buy(rec)
        except Exception:  # noqa: BLE001
            return ""

    def _watch_btn(self) -> list:
        import portfolio as pf
        return [("👁 Watch", f"tr:wl:{self._tr_b(pf.open_book())}")] if self._watch_on() else []

    def _alerts_now(self) -> None:
        """Fresh closes in hand (Book, Watch opened): an alert that crossed, said once as its own message."""
        if not self._watch_on():
            return
        try:
            import bookwatch
            for line in bookwatch.check_alerts():
                self._tr_send(line)
        except Exception as e:  # noqa: BLE001
            _say(f"watch alerts: {type(e).__name__}: {e}")

    def trade_watch(self) -> None:
        """The list: name, price, the day's move, since added, 🔔 with its level, "added by <friend>" until opened."""
        import bookwatch
        import portfolio as pf
        self._alerts_now()
        b = self._tr_b(pf.open_book())
        try:
            names = bookwatch.watching(bookwatch.load())
        except bookwatch.WatchUnreadable as e:
            self._tr_send(f"({e})")
            return
        lines = bookwatch.list_lines()
        head = f"👁 Watch — {len(names)} name{'s' if len(names) != 1 else ''} (at most {bookwatch.cap()})"
        rows, row = [], []
        for e in names:
            row.append((e["symbol"], f"tr:wn:{b}:{e['symbol']}"))
            if len(row) == 3:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([("➕ Add", f"tr:wa:{b}"), ("📒 menu", "tr:m")])
        self._tr_send("\n".join([head] + (lines or ["(nothing watched yet — ➕ Add puts a name on the list)"])), rows)

    def trade_watch_name(self, sym: str) -> None:
        import bookwatch
        import portfolio as pf
        b = self._tr_b(pf.open_book())
        if bookwatch.entry(sym) is None and not bookwatch._known(sym):
            self._tr_send(f"({sym} isn't on the watch list)")
            return
        text_ = bookwatch.name_view(sym, last_notes=3, cut=300)
        bookwatch.mark_seen(sym)
        rows = ([[("🔔 Alert", f"tr:wA:{b}:{sym}"), ("✖ Drop", f"tr:wd:{b}:{sym}")]] if bookwatch.entry(sym) else []) + \
               [[("← list", f"tr:wl:{b}")]]
        for i, part in enumerate(split_long(text_, 3800)):
            self._tr_send(part, rows if i == len(split_long(text_, 3800)) - 1 else None)

    def _watch_answer(self, flow: dict, text: str) -> None:
        """A reply to the watch flow's own prompt: the symbol to add, its why, or an alert's price."""
        import bookwatch
        import portfolio as pf
        b = self._tr_b(flow.get("book") or pf.open_book())
        if flow["w"] == "add" and not flow.get("sym"):
            got = pf.find(text)
            if not got["ok"]:
                self._trade_ask(flow, f"No price for “{text}” — tried {', '.join(got['tried'])}. Another symbol? Reply to this message")
                return
            q = got["quote"]
            if not got["same"]:
                flow["maybe"] = q["symbol"]
                self._trade_ask(flow, f"“{text}” isn't known as typed. Did you mean {pf.quote_line(q)}?",
                                [[(f"Yes, {q['symbol']}"[:60], f"tr:wk:{b}")], [self._TR_CANCEL]])
                return
            flow["sym"] = q["symbol"]
            self._tr_send(pf.quote_line(q))
            self._trade_ask(flow, "Why watch it, in one line? Reply to this message, or skip", [[("skip", f"tr:ws:{b}")], [self._TR_CANCEL]])
            return
        if flow["w"] == "add":
            self._watch_add_done(flow, text)
            return
        if flow["w"] == "alert":
            got, no = bookwatch.set_alert(flow["sym"], flow["kind"], text)
            if got is None and "isn't a price" in no:
                self._trade_ask(flow, f"“{text}” isn't a price — reply with a number ({flow['kind']} what?)")
                return
            self._trade = None
            self._tr_send(f"🔔 {flow['sym']}: an alert when a day closes {flow['kind']} "
                          f"{pf.money(float(got['alert']['value']), got.get('currency') or '')} — checked at the close, once"
                          if got else f"(no alert set: {no})")

    def _watch_add_done(self, flow: dict, why: str) -> None:
        import bookwatch
        import portfolio as pf
        self._trade = None
        e, no, offer = bookwatch.add(flow["sym"], why, by="keeper", confirmed=True)
        if e is None:
            self._tr_send(f"(not added: {no or 'the feed offers another symbol'})")
            return
        self._tr_send(f"👁 watching {e['symbol']}" + (f" ({e['name']})" if e.get("name") else "")
                      + f" — added at {pf.money(float(e['price']), e['currency'])} ({e['price_said']})"
                      + (f" — why: {e['why']}" if e.get("why") else ""))

    def _watch_callback(self, k: str, d: list, flow) -> None:
        """👁 Watch's buttons (the book tag already checked and taken out of d)."""
        import bookwatch
        import portfolio as pf
        b = self._tr_b(pf.open_book())
        sym = d[2] if len(d) > 2 else ""
        if k == "wl":
            self.trade_watch()
        elif k == "wa":
            if flow:
                self._tr_send("(the record you were making is let go — a new one begins)")
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": pf.open_book(), "w": "add"}
            self._trade_ask(self._trade, "👁 Add — which symbol? Reply to this message (a ticker, one with its exchange's "
                                         "suffix, or an index like ^GSPC; “cancel” stops it)")
        elif k == "wk" and flow and flow.get("w") == "add" and flow.get("maybe"):
            flow["sym"], flow["t"] = flow.pop("maybe"), time.time()
            self._tr_send(pf.quote_line(pf.quote(flow["sym"])))
            self._trade_ask(flow, "Why watch it, in one line? Reply to this message, or skip", [[("skip", f"tr:ws:{b}")], [self._TR_CANCEL]])
        elif k == "ws" and flow and flow.get("w") == "add" and flow.get("sym"):
            self._watch_add_done(flow, "")
        elif k == "wn" and sym:
            self.trade_watch_name(sym)
        elif k == "wA" and sym:
            self._tr_send(f"🔔 {sym} — an alert at the close: below or above a price?",
                          [[("Below", f"tr:wB:{b}:{sym}"), ("Above", f"tr:wU:{b}:{sym}")], [("Clear", f"tr:wC:{b}:{sym}"), self._TR_CANCEL]])
        elif k in ("wB", "wU") and sym:
            kind = "below" if k == "wB" else "above"
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": pf.open_book(), "w": "alert",
                           "sym": sym, "kind": kind}
            self._trade_ask(self._trade, f"{sym}: {kind} what price? Reply to this message with a number")
        elif k == "wC" and sym:
            got, no = bookwatch.clear_alert(sym)
            self._tr_send(f"(no alert on {sym} now)" if got else f"(nothing changed: {no})")
        elif k == "wd" and sym:
            self._tr_send(f"Drop {sym} from the watch list? {chat.friend_name()}'s notes and ledger stay in the record.",
                          [[("✖ Yes, drop it", f"tr:wy:{b}:{sym}")], [self._TR_CANCEL]])
        elif k == "wy" and sym:
            got, no = bookwatch.drop(sym)
            self._tr_send(f"✖ {sym} is off the watch list — kept in the record, marked dropped" if got else f"(not dropped: {no})")

    # ---- PORTFOLIO_ACCOUNTS: 🏦 Accounts — the keeper's broker accounts in one book ------------------------------------
    # The list; add one (a short name), rename one, hide an empty one — never deleted. ➕ Record shows the account last
    # used; one tap changes it. No button here ends or takes over a flow but Add and Rename (they ask for a name), and
    # those say what they let go.
    @staticmethod
    def _accts_on() -> bool:
        return bool(getattr(config, "PORTFOLIO_ACCOUNTS", False)) and bool(getattr(config, "PORTFOLIO_ON", False))

    def _acct_btn(self) -> list:
        import portfolio as pf
        return [("🏦 Accounts", f"tr:ac:{self._tr_b(pf.open_book())}")] if self._accts_on() else []

    @staticmethod
    def _acct_said(x: dict) -> str:
        import portfolio as pf
        if x["hidden"]:
            return "hidden"
        if x.get("kind") == "money":  # PORTFOLIO_MONEY: a bank — what it holds
            return "bank · " + (" · ".join(pf.money(v, c) for c, v in x["cash"]) if x["cash"] else "nothing in it")
        bits = [f"not on the list ({x['records']} record{'s' if x['records'] != 1 else ''})"] if x.get("unlisted") else []
        if x["names"]:
            bits.append(f"{x['names']} name{'s' if x['names'] != 1 else ''} held")
        if x["cash"]:
            bits.append("cash " + " · ".join(pf.money(v, c) for c, v in x["cash"]))
        return " · ".join(bits) if bits else "nothing in it"

    @staticmethod
    def _let_go(flow) -> str:
        """What a new question lets go, in true words ("" — nothing was open)."""
        if not flow:
            return ""
        if flow.get("fix"):
            return "(the correction you were making is let go — nothing changed)"
        if flow.get("w"):
            return "(the watch list's question is let go — nothing changed)"
        if flow.get("acct"):
            return "(the account's name you were giving is let go — nothing changed)"
        return "(the record you were making is let go — nothing was kept)"

    def trade_accounts(self) -> None:
        """The list: each account, what it holds; a button each, ➕ Add."""
        import portfolio as pf
        which = pf.open_book()
        b = self._tr_b(which)
        try:
            acs = pf.account_summary(which)
        except (pf.AccountsUnreadable, pf.BookUnreadable) as e:
            self._tr_send(f"({e})")
            return
        n_shown = len([x for x in acs if not x["hidden"] and not x.get("unlisted")])
        n_hidden = len([x for x in acs if x["hidden"]])
        n_lost = len([x for x in acs if x.get("unlisted")])
        lines = [f"{self._tr_paper(which)}🏦 Accounts — {n_shown} shown (at most {pf.accounts_cap()})"
                 + (f", {n_hidden} hidden" if n_hidden else "") + (f", {n_lost} not on the list" if n_lost else "")]
        lines += [f"{x['name']} — {self._acct_said(x)}" for x in acs]
        bad_first = pf.first_name_problem()
        if bad_first and acs and acs[0]["id"] == pf.FIRST and acs[0]["name"] == "first":  # the knob's name, refused
            lines.append(f"(PORTFOLIO_ACCOUNT_FIRST can't be a name — {bad_first}; the first account is called “first” "
                         "until you rename it)")
        rows, row = [], []
        for x in acs:
            row.append((x["name"], f"tr:aa:{b}:{x['id']}"))
            if len(row) == 3:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([("➕ Add", f"tr:an:{b}")] + ([("➕ Bank", f"tr:aN:{b}")] if self._money_on() else [])
                    + [("📒 menu", "tr:m")])
        self._tr_send("\n".join(lines), rows)

    def trade_account(self, aid: str) -> None:
        """One account: what it holds; ✏️ Rename, 🙈 Hide (or 👁 Show again); one the list lacks: ✏️ Name it."""
        import portfolio as pf
        which = pf.open_book()
        b = self._tr_b(which)
        try:
            x = next((x for x in pf.account_summary(which) if x["id"] == aid), None)
        except (pf.AccountsUnreadable, pf.BookUnreadable) as e:
            self._tr_send(f"({e})")
            return
        if x is None:
            self._tr_send("(that account isn't on the list)")
            return
        if x.get("unlisted"):
            rows = [[("✏️ Name it", f"tr:ar:{b}:{aid}")], [("← accounts", f"tr:ac:{b}")]]
        else:
            rows = [[("✏️ Rename", f"tr:ar:{b}:{aid}"),
                     ("👁 Show again", f"tr:av:{b}:{aid}") if x["hidden"] else ("🙈 Hide", f"tr:ah:{b}:{aid}")],
                    [("← accounts", f"tr:ac:{b}")]]
        self._tr_send(f"{self._tr_paper(which)}🏦 {x['name']} — {self._acct_said(x)}", rows)

    def _acct_callback(self, k: str, d: list, flow) -> None:
        """🏦 Accounts' buttons (the book tag already checked and taken out of d)."""
        import portfolio as pf
        which = pf.open_book()
        b = self._tr_b(which)
        aid = d[2] if len(d) > 2 else ""
        try:
            reg = pf.registry(which)
            lost = pf.unlisted(which) if k == "ar" else {}
        except pf.AccountsUnreadable as e:
            self._tr_send(f"({e})")
            return
        acc = next((x for x in reg if x["id"] == aid), None)
        if k == "ac":
            self.trade_accounts()
        elif k == "aa" and aid:
            self.trade_account(aid)
        elif k in ("an", "aN"):
            if len([x for x in reg if not x["hidden"]]) >= pf.accounts_cap():
                self._tr_send(f"(there are {pf.accounts_cap()} accounts shown already — the most the book keeps; nothing "
                              "was added)")
                return
            if self._let_go(flow):
                self._tr_send(self._let_go(flow))
            if k == "aN":  # PORTFOLIO_MONEY: a bank — cash, never shares
                self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": which, "acct": "addbank"}
                self._trade_ask(self._trade, "🏦 Add a bank — its name? A short one, like the bank's. Reply to this "
                                             "message (“cancel” stops it)")
                return
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": which, "acct": "add"}
            self._trade_ask(self._trade, "🏦 Add — the new account's name? A short one, like the broker's. Reply to this "
                                         "message (“cancel” stops it)")
        elif k == "ar" and acc is None and aid in lost:  # an account the records name and the list lacks
            if self._let_go(flow):
                self._tr_send(self._let_go(flow))
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": which, "acct": "rename", "id": aid}
            self._trade_ask(self._trade, f"🏦 {aid} — {lost[aid]} record{'s name' if lost[aid] != 1 else ' names'} it, the list "
                                         "doesn't. Its name? Reply to this message (“cancel” stops it)")
        elif acc is None:
            self._tr_send("(that account isn't on the list)")
        elif k == "ar":
            if self._let_go(flow):
                self._tr_send(self._let_go(flow))
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": which, "acct": "rename", "id": aid}
            self._trade_ask(self._trade, f"🏦 Rename {acc['name']} — the new name? Reply to this message (“cancel” stops it)")
        elif k == "ah":  # its own cancel (tr:cl — "left as it is"): no other flow is touched
            self._tr_send(f"Hide {acc['name']}? Its records stay in the history and still count; ➕ Record won't offer it, "
                          "and 👁 Show again brings it back.",
                          [[("🙈 Yes, hide it", f"tr:ay:{b}:{aid}")], [("✖ Cancel", f"tr:cl:{b}")]])
        elif k == "ay":
            if flow and not (flow.get("fix") or flow.get("w") or flow.get("acct")) and flow.get("account") == aid:
                self._tr_send("(not hidden: the record you are making is in it — keep or cancel it first)")
                return
            got, no = pf.hide_account(aid, True, which)
            self._tr_send(f"🙈 {got['name']} is hidden — its records stay" if got else f"(not hidden: {no})")
        elif k == "av":
            got, no = pf.hide_account(aid, False, which)
            self._tr_send(f"👁 {got['name']} is shown again" if got else f"(not shown: {no})")

    def _acct_answer(self, flow: dict, text: str) -> None:
        """A reply to the accounts' own prompt: a new account's name, or an account's new name."""
        import portfolio as pf
        which = flow.get("book") or pf.open_book()
        nm = " ".join(text.split())
        try:
            reg = pf.registry(which)
        except pf.AccountsUnreadable as e:
            self._trade = None
            self._tr_send(f"({e})")
            return
        no = pf.name_problem(nm, reg, except_id=flow.get("id") or "")
        if no:
            self._trade_ask(flow, f"{no[0].upper() + no[1:]}. Another name? Reply to this message (“cancel” stops it)")
            return
        self._trade = None
        if flow["acct"] == "addbank":  # PORTFOLIO_MONEY
            got, no = pf.add_account(nm, which, kind="money")
            self._tr_send(f"🏦 {got['name']} is added as a bank — ➕ Record offers its income, spending, transfers and its "
                          "starting balance" if got else f"(not added: {no})")
        elif flow["acct"] == "add":
            got, no = pf.add_account(nm, which)
            self._tr_send(f"🏦 {got['name']} is added — ➕ Record shows the account, and one tap changes it"
                          if got else f"(not added: {no})")
        else:
            got, no = pf.rename_account(flow["id"], nm, which)
            self._tr_send(f"🏦 {got['old']} is now {got['name']} — its records are the same; only the name changed"
                          if got else f"(not renamed: {no})")

    def _acct_row(self, flow: dict, tok: str = "") -> list:
        """The record screen's account button — with two or more accounts shown; [] otherwise (the screen as before)."""
        if not self._accts_on():
            return []
        import portfolio as pf
        try:
            vis = pf.shown(flow.get("book"))
        except pf.AccountsUnreadable:
            return []
        if len(vis) < 2:
            return []
        cur = next((x for x in vis if x["id"] == flow.get("account")), vis[0])
        b = self._tr_b(flow.get("book") or pf.open_book())
        bank = self._says_where() and pf.is_money(flow.get("account"))  # a bank's id on the flow: no broker is named
        if bank:
            cur = {"id": flow["account"], "name": pf.account_name(flow["account"], flow.get("book"))}
        most = 60
        if not tok and self._says_where() and self._money_kinds(flow):  # beside the bank's kinds: "Broker:"
            most = 62  # two names of the book's own most (20 letters), whole
            now = "none" if bank else cur["name"]
            if len(vis) == 2:
                a_, b_ = self._cut_names(now, next(x for x in vis if x["id"] != cur["id"])["name"], 40)
                lab = f"🏦 Broker: {a_} · tap for {b_}"
            else:
                lab = f"🏦 Broker: {self._cut_names(now, '', 40)[0]} · change"
        elif len(vis) == 2:
            lab = f"🏦 {cur['name']} · tap for {next(x for x in vis if x['id'] != cur['id'])['name']}"
        else:
            lab = f"🏦 {cur['name']} · change"
        return [[(lab[:most], f"tr:ra:{b}" + (f":{tok}" if tok else ""))]]

    def _keep_rows(self, flow: dict) -> list:
        """The Keep card's buttons; with two or more accounts shown, the account button under them, and all three carry
        the card's own mark — a tap on an older card is said, never acted on. One account: as before."""
        row = self._acct_row(flow)
        if not row:
            flow.pop("card", None)
            return [[("✅ Keep", "tr:y"), self._TR_CANCEL]]
        self._card_n = getattr(self, "_card_n", 0) + 1
        tok = flow["card"] = f"c{self._card_n}"
        return [[("✅ Keep", f"tr:y:{tok}"), ("✖ Cancel", f"tr:x:{tok}")]] + self._acct_row(flow, tok)

    @staticmethod
    def _says_where() -> bool:
        """BOOK_SAYS_WHERE: ➕ Record names the account a record goes to."""
        return bool(getattr(config, "BOOK_SAYS_WHERE", False))

    @staticmethod
    def _cut_names(a: str, b: str, room: int) -> tuple[str, str]:
        """Two names in room characters together: whole when they fit, else the longer one cut first ("…") — in the
        middle when their beginnings are the same."""
        if len(a) + len(b) > room:
            na = max(room - len(b), room // 2) if len(a) > room // 2 else len(a)
            nb = room - min(na, len(a))
            both = ((a, na), (b, nb))
            a, b = (x if len(x) <= n else x[:n - 1].rstrip() + "…" for x, n in both)
            if a == b:
                a, b = (x if len(x) <= n else x[:n - 9].rstrip() + "…" + x[-8:] for x, n in both)
        return a, b

    def _rec_where(self, flow: dict) -> str:
        """Under "what kind?": which account each group of buttons goes to — only for what is on the screen; "" with one
        account and no bank, or the knob off (the screen as before)."""
        if not self._says_where() or not self._accts_on():
            return ""
        import portfolio as pf
        try:
            broker = pf.account_name(flow.get("account") or pf.FIRST, flow.get("book"))
            none = (f"\nBroker: none — {broker} is picked, a bank: of these only convert goes to it"
                    if pf.is_money(flow.get("account")) else "")
            if not self._money_kinds(flow):
                if none:
                    return none
                return (f"\nThese go to {broker} — the button below changes it." if len(pf.shown(flow.get("book"))) > 1
                        else "")
            banks = pf.money_shown(flow.get("book"))
        except pf.AccountsUnreadable:
            return ""
        does = "income, spending, transfer, starting balance"
        return ((none or f"\nBroker ({broker}): buy, sell, dividend, deposit, withdraw, convert") + "\n"
                + (f"Bank ({banks[0]['name']}): {does}" if len(banks) == 1 else f"Bank: {does} — you pick which bank next"))

    def _at_broker(self, flow: dict, prep: str) -> str:
        """" in <the account>" for a broker record's first question — with two or more brokers shown; "" otherwise."""
        if not self._says_where() or not self._accts_on() or flow.get("w"):
            return ""
        import portfolio as pf
        try:
            if len(pf.shown(flow.get("book"))) < 2:
                return ""
        except pf.AccountsUnreadable:
            return ""
        return f" {prep} {pf.account_name(flow.get('account') or pf.FIRST, flow.get('book'))}"

    def _rec_kind(self, flow: dict) -> None:
        self._trade_ask(flow, "➕ Record — what kind?" + self._rec_where(flow),
                        [[("Buy", "tr:k:buy"), ("Sell", "tr:k:sell"), ("Dividend", "tr:k:dividend")],
                         [("Deposit", "tr:k:deposit"), ("Withdraw", "tr:k:withdraw"), ("💱 Convert", "tr:k:convert")]]
                        + self._money_kinds(flow) + self._acct_row(flow) + [[self._TR_CANCEL]])

    def _rec_elsewhere(self, flow: dict, no: str, codes: list | None = None) -> bool:
        """A record refused in the flow's account FOR THAT ACCOUNT (a sell or dividend it can't cover, or it is hidden —
        the book's own code, never the words) that another shown account would take — made and checked there: said, and
        the switch offered, the keeper's answers kept. False otherwise (the flow goes on as before)."""
        import portfolio as pf
        if not self._accts_on() or flow.get("kind") == "convert" or not codes or codes[-1] not in pf.ACCOUNT_REFUSALS:
            return False
        try:
            vis = pf.shown(flow.get("book"))
        except pf.AccountsUnreadable:
            return False
        if len(vis) < 2:
            return False
        fine = []
        for x in vis:
            if x["id"] == flow.get("account"):
                continue
            rec, _no = pf.make_record(flow["kind"], flow.get("symbol") or flow.get("currency") or "", flow.get("qty", 1),
                                      flow.get("price"), flow.get("date"), flow.get("fee") or 0, flow.get("why") or "",
                                      currency=flow.get("currency"), by="keeper", which=flow.get("book"), account=x["id"])
            if rec is not None and not pf.check_keep(rec, flow.get("book")):
                fine.append(x)
        if not fine:
            return False
        flow.pop("rec", None)
        b = self._tr_b(flow.get("book") or pf.open_book())
        here = pf.account_name(flow.get("account") or pf.FIRST, flow.get("book"))
        ask = (f"(not possible in the {here} account: {no})\n"
               + (f"The {fine[0]['name']} account would take it — record it there?" if len(fine) == 1
                  else "These accounts would take it — record it in one?"))
        self._trade_ask(flow, ask, [[(f"🏦 {x['name']}", f"tr:rc:{b}:{x['id']}") for x in fine[:3]], [self._TR_CANCEL]])
        return True

    def _rec_account(self, flow: dict, k: str, d: list) -> None:
        """🏦 on the record screen: two accounts — the other one; three or more — the list (rc: the one chosen). The
        flow's question is asked again with it; a record already made is made again."""
        import portfolio as pf
        try:
            reg = pf.registry(flow.get("book"))
        except pf.AccountsUnreadable as e:
            self._tr_send(f"({e})")
            return
        vis = [x for x in reg if not x["hidden"] and not pf.is_money(x["id"])]  # a bank takes no broker's record
        if self._says_where():
            x = next((x for x in reg if k == "rc" and x["id"] == (d[2] if len(d) > 2 else "")), None)
            if x is not None and pf.is_money(x["id"]):  # a bank by its id: its records go through their own flows
                self._tr_send(f"({x['name']} is a bank — its records go through Income, Spending, Transfer and Starting "
                              "balance)")
                return
            if not flow.get("account"):  # the shortfall's Convert may name none: the book reads it as the first
                flow["account"] = pf.FIRST
        if len(vis) < 2:
            self._tr_send("(there is one account shown now — nothing to change)")
            return
        b = self._tr_b(flow.get("book") or pf.open_book())
        if k == "ra" and len(vis) > 2:
            rows, row = [], []
            for x in vis:
                row.append((("✓ " if x["id"] == flow.get("account") else "") + x["name"], f"tr:rc:{b}:{x['id']}"))
                if len(row) == 2:
                    rows.append(row)
                    row = []
            self._tr_send("🏦 Which account?", rows + ([row] if row else []))
            return
        if k == "ra":
            flow["account"] = next(x["id"] for x in vis if x["id"] != flow.get("account"))
        else:
            x = next((x for x in reg if x["id"] == (d[2] if len(d) > 2 else "")), None)
            if x is None:
                self._tr_send("(that account isn't on the list)")
                return
            if x["hidden"]:
                self._tr_send(f"(the {x['name']} account is hidden — 👁 Show again under 🏦 Accounts brings it back)")
                return
            flow["account"] = x["id"]
        flow["t"] = time.time()
        if "kind" not in flow:
            self._rec_kind(flow)
        else:
            flow.pop("rec", None)
            self._trade_next(flow)

    # ---- PORTFOLIO_MONEY: a bank in the book — its records, and 🗓 Month ------------------------------------------
    # ➕ Record offers the bank's kinds when a bank is in the book (🏦 Accounts → ➕ Bank adds one): income and spending
    # (a label, a currency, an amount, a day), a transfer between any two accounts, a bank's starting balance. 🗓 Month:
    # the page of the month that ended (the engine's, no brain), ✅ Month complete, the months closed.
    _MONEY_TAGGED = ("mo", "mc", "mf", "mv", "aN")  # carry the book: tr:<k>:<p|r>…
    _MONEY_TAGGED_SHORT = ("mo", "mf", "aN")
    _MONEY_FLOW = ("mA", "mT", "ml", "mC", "mR")  # the flow's own buttons
    _MONEY_KINDS = ("income", "spending", "transfer", "start")

    def _money_tagged(self) -> tuple:
        """The bank's buttons that carry the book — none with the bank off (a stale one does nothing, as before)."""
        return self._MONEY_TAGGED if self._money_on() else ()

    @staticmethod
    def _money_on() -> bool:
        return bool(getattr(config, "PORTFOLIO_MONEY", False)) and bool(getattr(config, "PORTFOLIO_ACCOUNTS", False)) \
            and bool(getattr(config, "PORTFOLIO_ON", False))

    def _month_btn(self) -> list:
        """🗓 Month — with a bank in the book."""
        if not self._money_on():
            return []
        import portfolio as pf
        try:
            return [("🗓 Month", f"tr:mo:{self._tr_b(pf.open_book())}")] if pf.money_ids() else []
        except Exception:  # noqa: BLE001
            return []

    def _money_kinds(self, flow: dict) -> list:
        """➕ Record's rows of the bank's kinds — with a bank shown; [] otherwise (the screen as before)."""
        if not self._money_on():
            return []
        import portfolio as pf
        try:
            if not pf.money_shown(flow.get("book")):
                return []
        except pf.AccountsUnreadable:
            return []
        return [[("💰 Income", "tr:k:income"), ("💳 Spending", "tr:k:spending")],
                [("🔁 Transfer", "tr:k:transfer"), ("🏁 Starting balance", "tr:k:start")]]

    def _money_next(self, flow: dict) -> None:
        """The bank's flows: which bank (or, for a transfer, from and to which account) → the label → the currency → how
        much → for a transfer in another currency, what arrived (or the day's rate) → when → Keep."""
        import portfolio as pf
        k = flow["kind"]
        word = {"income": "💰 Income", "spending": "💳 Spending", "transfer": "🔁 Transfer", "start": "🏁 Starting balance"}[k]
        try:
            banks, vis = pf.money_shown(flow.get("book")), pf.shown(flow.get("book"))
        except pf.AccountsUnreadable as e:
            self._trade = None
            self._tr_send(f"({e})")
            return
        if not flow.get("macct"):
            if k == "transfer":
                self._trade_ask(flow, f"{word} — from which account?",
                                [[(x["name"], f"tr:mA:{x['id']}") for x in (vis + banks)[i:i + 3]]
                                 for i in range(0, len(vis + banks), 3)] + [[self._TR_CANCEL]])
                return
            if not banks:
                self._trade = None
                self._tr_send("(there is no bank in the book — 🏦 Accounts → ➕ Bank adds one; nothing was kept)")
                return
            if len(banks) > 1:
                self._trade_ask(flow, f"{word} — which bank?", [[(x["name"], f"tr:mA:{x['id']}") for x in banks],
                                                                [self._TR_CANCEL]])
                return
            flow["macct"] = banks[0]["id"]
        if k != "transfer" and self._says_where():  # the bank is known: named (a transfer says from and to itself)
            word += f" {({'income': 'into', 'spending': 'from', 'start': 'of'})[k]} " \
                    + pf.account_name(flow["macct"], flow.get("book"))
        if k == "transfer" and not flow.get("mto"):
            others = [x for x in vis + banks if x["id"] != flow["macct"]]
            if not others:
                self._trade = None
                self._tr_send("(there is no other account to move it to — nothing was kept)")
                return
            self._trade_ask(flow, f"{word} from {pf.account_name(flow['macct'], flow.get('book'))} — to which account?",
                            [[(x["name"], f"tr:mT:{x['id']}") for x in others[i:i + 3]] for i in range(0, len(others), 3)]
                            + [[self._TR_CANCEL]])
            return
        if k in ("income", "spending") and flow.get("label") is None:
            if flow.get("label_ask"):
                self._trade_ask(flow, f"{word} — what was it? A short word. Reply to this message")
            else:
                self._trade_ask(flow, f"{word} — what was it? Tap one, or reply with a short word",
                                [[(x, f"tr:ml:{'?' if x == 'Other' else x}") for x in pf.MONEY_LABELS[k]],
                                 [self._TR_CANCEL]])
            return
        if not flow.get("currency"):
            self._trade_ask(flow, f"{word} — in which currency? Tap one, or reply with its code",
                            self._tr_cur_rows("c") + [[self._TR_CANCEL]])
            return
        sign = pf.sym(flow["currency"])
        if flow.get("price") is None:
            self._trade_ask(flow, f"How much {sign}" + (" left?" if k == "transfer" else "?") + " Reply to this message")
            return
        if k == "transfer" and not flow.get("to_currency"):
            cs = [flow["currency"]] + [c for c in self._tr_currencies() if c != flow["currency"]]
            self._trade_ask(flow, "In which currency did it arrive? Tap one, or reply with its code",
                            [[((f"{pf.sym(c)} {c}" if pf.sym(c) != c else c) + (" (the same)" if c == flow["currency"] else ""),
                               f"tr:mC:{c}") for c in cs], [self._TR_CANCEL]])
            return
        if k == "transfer" and flow["to_currency"] != flow["currency"] and flow.get("to_amt") is None:
            self._trade_ask(flow, f"How much {pf.sym(flow['to_currency'])} arrived? Tap the day's rate, or reply with what "
                                  "arrived", [[("at the day's rate", "tr:mR")], [self._TR_CANCEL]])
            return
        if flow.get("date") is None:
            self._trade_ask(flow, "When? Tap one, or reply with a date (YYYY-MM-DD)", self._tr_day_rows(flow))
            return
        rec, no = pf.make_money(k, flow["macct"], flow["price"], flow["currency"], flow["date"], flow.get("label") or "",
                                "", by="keeper", which=flow.get("book"), to_account=flow.get("mto"),
                                to_amount=None if flow.get("to_amt") in (None, "rate") else flow["to_amt"],
                                to_currency=flow.get("to_currency"))
        if rec is None:
            self._trade = None
            self._tr_send(f"(not possible: {no} — nothing was kept; /trade starts again)")
            return
        flow["rec"] = rec
        flow.pop("card", None)
        self._trade_ask(flow, f"{pf.record_line(rec)}{pf.money_after(rec, flow.get('book'))}\nKeep it?",
                        [[("✅ Keep", "tr:y"), self._TR_CANCEL]])

    def _money_answer(self, flow: dict, text: str) -> None:
        """A reply to the bank's flow: its label, its currency, an amount, what arrived, a date."""
        import portfolio as pf
        from datetime import date
        k = flow["kind"]
        if k in ("income", "spending") and flow.get("label") is None and flow.get("macct"):
            lab = " ".join(text.split())
            if not lab or len(lab) > pf.LABEL_MAX:
                self._trade_ask(flow, f"A short word, at most {pf.LABEL_MAX} letters — what was it? Reply to this message")
                return
            flow["label"] = lab
        elif not flow.get("macct") or (k == "transfer" and not flow.get("mto")):
            pass  # a button's question: asked again below
        elif not flow.get("currency") or (k == "transfer" and flow.get("price") is not None
                                          and not flow.get("to_currency")):
            c = pf.currency_of(text)
            if not c:
                self._trade_ask(flow, f"“{text}” isn't a currency — its three-letter code (USD, EUR …), or tap one",
                                self._tr_cur_rows("c" if not flow.get("currency") else "mC") + [[self._TR_CANCEL]])
                return
            flow["currency" if not flow.get("currency") else "to_currency"] = c
        elif flow.get("price") is None or (k == "transfer" and flow.get("to_currency")
                                           and flow["to_currency"] != flow["currency"] and flow.get("to_amt") is None):
            v = pf.num(text)
            if v is None or v <= 0:
                self._trade_ask(flow, f"“{text}” isn't an amount — reply with a number (2,400, 1250.50)")
                return
            flow["price" if flow.get("price") is None else "to_amt"] = v
        elif flow.get("date") is None:
            d_ = pf.parse_date(text)
            if d_ is None or d_ > date.today():
                self._trade_ask(flow, f"“{text}” isn't a date that has come — YYYY-MM-DD, today or yesterday",
                                self._tr_day_rows(flow))
                return
            flow["date"] = d_.isoformat()
        self._money_next(flow)

    def _money_callback(self, k: str, d: list, flow) -> None:
        """The bank's buttons (a tagged one's book already checked and taken out of d)."""
        import portfolio as pf
        if k == "aN":
            self._acct_callback(k, d, flow)
        elif k == "mo":
            self.trade_month()
        elif k == "mf":
            self.trade_month(so_far=True)
        elif k == "mv" and len(d) > 2:
            self.trade_month(key=d[2])
        elif k == "mc" and len(d) > 2:
            import bookmonth
            got, no = bookmonth.close(d[2])
            if got:
                send = getattr(config, "PORTFOLIO_MONTH_SEND", "")
                self._tr_send(f"✅ {bookmonth.name(d[2])} is closed — the page is kept as it stands now. "
                              + (f"The friend sits down with it tomorrow morning (from "
                                 f"{getattr(config, 'PORTFOLIO_MONTH_WAKE', '')}): if a reading is filed by {send}, it "
                                 f"comes to you with the page; otherwise the page comes alone at {send} and the reading "
                                 "follows." if bookmonth.wake_on() else "No monthly wake is set (PORTFOLIO_MONTH_WAKE)."))
            else:
                self._tr_send(f"(not closed: {no})")
        elif not flow or flow.get("kind") not in self._MONEY_KINDS or flow.get("fix") or flow.get("acct") or flow.get("w"):
            self._tr_send("(that record isn't being made any more — ➕ Record starts one)")
        else:
            flow["t"] = time.time()
            arg = d[2] if len(d) > 2 else ""
            if k in ("mA", "mT"):
                try:
                    ok = {x["id"] for x in pf.shown(flow.get("book")) + pf.money_shown(flow.get("book"))}
                except pf.AccountsUnreadable as e:
                    self._tr_send(f"({e})")
                    return
                if arg not in ok:
                    self._tr_send("(that account isn't shown any more — nothing was chosen)")
                elif k == "mA":
                    flow["macct"] = arg
                else:
                    flow["mto"] = arg
            elif k == "ml":
                if arg == "?":
                    flow["label_ask"] = True
                elif arg:
                    flow["label"] = arg
            elif k == "mC" and pf.currency_of(arg):
                flow["to_currency"] = pf.currency_of(arg)
            elif k == "mR":
                flow["to_amt"] = "rate"
            self._money_next(flow)

    def trade_month(self, key: str = "", so_far: bool = False) -> None:
        """🗓 Month: the month that ended — its page (a preview until ✅ Month complete), or as kept once closed, the
        reading under it; 📈 So far: this month's page as it stands; the months closed, a button each."""
        import bookmonth
        import portfolio as pf
        b = self._tr_b(pf.open_book())
        today = bookmonth.now().date()
        rows = []
        bad = bookmonth.problem()
        if bad and not so_far:  # the months' file can't be read: said, nothing offered that would write it
            self._tr_send(f"({bad})", [[("📈 So far", f"tr:mf:{b}"), ("📒 menu", "tr:m")]])
            return
        if so_far:
            key = bookmonth.key_of(today)
            text_ = bookmonth.page(key)["text"]
        else:
            key = key or bookmonth.latest_ended(today)
            e = bookmonth.entry(key)
            if e is None and not bookmonth.ended(key, today):
                text_ = f"({bookmonth.name(key)} hasn't ended — 📈 So far shows it)"
            elif e is None:
                text_ = (bookmonth.page(key)["text"] + "\n\n(a preview — ✅ Month complete keeps this page; the friend "
                         "sits down with it the next morning)")
                rows.append([("✅ Month complete", f"tr:mc:{b}:{key}")])
            else:
                text_ = f"{bookmonth.name(key)} — closed {bookmonth._when(e.get('closed_at'))}\n" + bookmonth.view(key)
                rs = bookmonth.readings(key)
                if rs:
                    text_ += f"\n\n— the reading, {rs[-1].get('at')} —\n{rs[-1]['text']}"
        rows.append([("📈 So far", f"tr:mf:{b}"), ("📒 menu", "tr:m")])
        ks = [k_ for k_ in reversed(bookmonth.closed()) if k_ != key][:6]
        if ks:
            rows += [[(bookmonth.name(k_), f"tr:mv:{b}:{k_}") for k_ in ks[i:i + 3]] for i in range(0, len(ks), 3)]
        parts = split_long(text_, 3800)
        for i, part in enumerate(parts):
            self._tr_send(part, rows if i == len(parts) - 1 else None, pre=True)

    def month_tick(self) -> None:
        """(PORTFOLIO_MONEY) The month's message — the page with the friend's reading, the page alone at
        PORTFOLIO_MONTH_SEND, a reading filed after it — each part marked as it goes. Nothing while a guest is seated.
        Never raises."""
        if not self.chat_id or not getattr(config, "PORTFOLIO_ON", False) or not self._money_on():
            return
        try:
            import bookmonth
            if self._tr_guest():
                return
            for text_, mark in bookmonth.outbox():
                parts = split_long(text_, 3800)
                done = bookmonth.parts_sent(mark)
                for i, part in enumerate(parts):
                    if i in done:
                        continue
                    if not self._tr_send(part):
                        break
                    bookmonth.part_sent(mark, i)
                    done.add(i)
                if len(done) >= len(parts):
                    bookmonth.sent(mark)
        except Exception as e:  # noqa: BLE001
            _say(f"month: {type(e).__name__}: {e}")

    def trade_book(self, refresh: bool = False) -> None:
        import portfolio as pf
        self._alerts_now()
        fig = {} if self._money_on() else None  # PORTFOLIO_MONEY: the bank's lines and "All together" under the Book
        made = pf.block(compact=True, refresh=refresh, **({"fig": fig} if fig is not None else {}))
        shown_ = made + (pf.money_lines(compact=True, fig=fig) if fig is not None else "")
        parts = split_long(shown_, 3800)
        for i, part in enumerate(parts):
            self._tr_send(part, [[("🔄", "tr:b:r"), ("📒 menu", "tr:m")]] if i == len(parts) - 1 else None, pre=True)
        if getattr(config, "PORTFOLIO_EXPORT", False):  # the Book as made, copied out after it went (bookexport)
            try:
                import bookexport
                bookexport.book_made(made, "the keeper's /trade (📒 Book)")
            except Exception:  # noqa: BLE001 — a copy never touches the Book
                pass

    def trade_brief(self) -> None:
        """🌅 Brief — the engine's: sent as "fetching…", then edited to the brief (or sent anew if the edit doesn't
        go). Nothing of it is the friend's."""
        import portfolio as pf
        which = pf.open_book()
        rows = [[("🔄", f"tr:bf:{self._tr_b(which)}"), ("📒 menu", "tr:m")]]
        mid = self._tr_send("🌅 Brief — fetching…")
        text_ = pf.brief(which)
        if str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip():  # the friend's reading this morning, under the numbers
            try:
                import bookdesk
                said = bookdesk.today_reading()
                if said:
                    text_ = (text_ + "\n\n" + said) if len(text_) + len(said) + 2 <= 4096 else \
                        (text_ + "\n\n" + said)[:4080].rstrip() + "\n(shortened)"
                if bookdesk.analyst_on():  # the morning's analyst's note, a tap away
                    day_ = bookdesk.now().date().isoformat()
                    if bookdesk.note_of(day_) and len(text_) < 4060:
                        text_ += "\n\nthe analyst's note: 📄"
                        rows = [[("📄 the whole note", f"tr:dn:{day_}")]] + rows
            except Exception as e:  # noqa: BLE001
                _say(f"brief: the reading not shown ({type(e).__name__})")
        if mid:
            try:
                self.api("editMessageText", chat_id=self.chat_id, message_id=mid, text=text_,
                         reply_markup=self._pp_markup(rows))
                return
            except Exception as e:  # noqa: BLE001
                _say(f"brief: not edited ({type(e).__name__})")
        self._tr_send(text_, rows)

    def trade_note(self, day: str) -> None:
        """📄 the whole note — the one kept with that desk morning (what the friend read), as its own message(s)."""
        try:
            import bookdesk
            note = bookdesk.note_of(day)
            if not note:
                self._tr_send("(no analyst's note is kept for that morning)")
                return
            text_ = (f"📄 the analyst's note — {bookdesk.day_label(day)}, written {note.get('written')}\n\n"
                     + str(note.get("text") or ""))
            for part in split_long(text_, 4000):
                if not self._tr_send(part):
                    break
        except Exception as e:  # noqa: BLE001
            _say(f"desk: the note not sent ({type(e).__name__})")

    def trade_take(self, msg: dict, text: str) -> bool:
        """True when the message was the book's: /trade, /book, or a reply to the flow's own prompt."""
        import portfolio as pf
        self._trade_expire()
        low = text.lower()
        flow = getattr(self, "_trade", None)
        rt = (msg.get("reply_to_message") or {}).get("message_id")
        ours = (low == "/book" or low.startswith("/book@") or low == "/brief" or low.startswith("/brief@")
                or (self._watch_on() and (low == "/watch" or low.startswith("/watch@")))
                or low == "/trade" or low.startswith("/trade ")
                or low.startswith("/trade@") or (flow and rt and int(rt) == int(flow.get("prompt") or -1)))
        if low.split()[:2] in (["/trade", "unseat"],) or low.startswith("/trade@") and low.split()[1:2] == ["unseat"]:
            self.trade_unseat()
            return True
        if ours and self._tr_guest():  # a guest seated anywhere: nothing of the book shows
            self._tr_send(self._tr_closed())
            return True
        if str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip() and low.split()[:2] == ["/trade", "test"]:
            if self._tr_guest():  # a test run of the desk wake: the keeper's, closed while a guest is seated
                self._tr_send(self._tr_closed())
                return True
            import bookdesk
            self._tr_send(bookdesk.ask_test())
            return True
        if str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip() and low.split()[:2] in (["/trade", "pause"], ["/trade", "resume"]):
            if self._tr_guest():
                self._tr_send(self._tr_closed())
                return True
            import bookdesk
            stop = low.split()[1] == "pause"
            ok = bookdesk.set_paused(stop)
            self._tr_send(("(the desk is paused — no desk wake and no morning message until /trade resume)" if stop
                           else "(the desk is back — the desk wake and the morning message from the next morning)")
                          if ok else "(the book is busy — nothing changed, try again)")
            return True
        if low == "/brief" or low.startswith("/brief@"):
            self.trade_brief()
            return True
        if low == "/book" or low.startswith("/book@"):
            self.trade_book()
            return True
        if self._watch_on() and (low == "/watch" or low.startswith("/watch@")):
            self.trade_watch()
            return True
        if low == "/trade" or low.startswith("/trade ") or low.startswith("/trade@"):
            arg = text.split(None, 1)[1].strip() if len(text.split(None, 1)) > 1 else ""
            if not arg:
                if self._money_on():  # one more /trade today — a number a day, for the monthly reading (PORTFOLIO_MONEY)
                    import bookmonth
                    bookmonth.count_open()
                self.trade_menu()
            elif arg.lower() in ("cancel", "stop"):
                self._trade = None
                self._tr_send("(nothing is being recorded now)")
            elif self._accts_on() and arg.lower() == "accounts":
                self.trade_accounts()
            else:
                self.trade_symbol(arg)
            return True
        flow = getattr(self, "_trade", None)
        rt = (msg.get("reply_to_message") or {}).get("message_id")
        if not flow or not rt or int(rt) != int(flow.get("prompt") or -1):
            return False
        flow["t"] = time.time()
        if text.strip().lower() in ("cancel", "/cancel", "stop"):
            self._trade = None
            self._tr_send("(cancelled — nothing was kept)")
            return True
        self._trade_answer(flow, text.strip())
        return True

    def trade_symbol(self, arg: str) -> None:
        import portfolio as pf
        got = pf.find(arg)
        if not got["ok"]:
            self._tr_send(f"(no price for “{arg}” — tried {', '.join(got['tried'])}: {got.get('error')})")
            return
        q = got["quote"]
        lines = [self._tr_paper() + pf.quote_line(q)]
        if not got["same"]:
            lines.insert(0, f"(“{arg}” isn't known as typed; this is {q['symbol']}:)")
        try:
            rp = pf.replay(pf.load()["records"])
            h = rp["positions"].get(q["symbol"].upper())
            if h and h["qty"] > 0:
                cur = h["currency"]
                avg = h["cost"] / h["qty"]
                v = h["qty"] * float(pf.price_of(q) or 0)
                split = pf.held_split(q["symbol"]) if self._accts_on() else []  # two or more accounts
                lines.append(f"{self._tr_paper()}you hold {h['qty']:g} at an average {pf.money(avg, cur)} — worth "
                             f"{pf.money(v, cur)}, {'+' if v >= h['cost'] else '-'}{pf.money(abs(v - h['cost']), cur)}"
                             + (f" ({' · '.join(f'{n} {q_:g}' for n, q_ in split)})" if len(split) > 1
                                else f" (in {split[0][0]})" if split else ""))
            else:
                lines.append(f"{self._tr_paper()}not held in this book")
                if self._watch_on():  # a watched name: its view
                    import bookwatch
                    if bookwatch.entry(q["symbol"]) is not None:
                        self._tr_send("\n".join(lines))
                        self.trade_watch_name(bookwatch._sym(q["symbol"]))
                        return
        except pf.BookUnreadable as e:
            lines.append(f"({e})")
        self._tr_send("\n".join(lines))

    def _trade_expire(self) -> None:
        flow = getattr(self, "_trade", None)
        if flow and time.time() - float(flow.get("t") or 0) > self.TRADE_FLOW_MIN * 60:
            self._trade = None
            self._tr_send(f"(the record you started at {datetime.fromtimestamp(flow['began']):%H:%M} waited "
                          f"{self.TRADE_FLOW_MIN} minutes — nothing was kept; /trade starts again)")

    def _trade_ask(self, flow: dict, text: str, rows=None) -> None:
        """The flow's next question: buttons (a reply to it is taken too) or a force-reply prompt. Every line names the
        flow's own book (PAPER), the one open when it began."""
        flow["prompt"] = self._tr_send(self._tr_paper(flow.get("book")) + text, rows=rows, reply=not rows)
        flow["t"] = time.time()
        self._trade = flow

    _TR_CANCEL = ("✖ Cancel", "tr:x")

    def _trade_next(self, flow: dict) -> None:
        import portfolio as pf
        k = flow["kind"]
        if k in self._MONEY_KINDS and self._money_on():  # PORTFOLIO_MONEY: a bank's records
            self._money_next(flow)
            return
        if k == "convert":
            self._convert_next(flow)
            return
        if k in ("deposit", "withdraw") and not flow.get("currency"):
            at = self._at_broker(flow, "into" if k == "deposit" else "from")
            self._trade_ask(flow, f"{k.capitalize()}{at} — in which currency? Tap one, or reply with its code",
                            [[(f"{pf.sym(c)} {c}" if pf.sym(c) != c else c, f"tr:c:{c}") for c in self._tr_currencies()],
                             [self._TR_CANCEL]])
        elif k not in ("deposit", "withdraw") and not flow.get("symbol"):
            at = self._at_broker(flow, "in")
            self._trade_ask(flow, (f"{k.capitalize()}{at} — which" if at else "Which")
                            + " symbol? Reply to this message (a ticker, one with its exchange's suffix, or an "
                              "index like ^GSPC; “cancel” stops it)")
        elif k in ("buy", "sell") and flow.get("qty") is None:
            self._trade_ask(flow, "How many shares? Reply to this message")
        elif flow.get("price") is None:
            q = flow.get("quote") or {}
            if k in ("buy", "sell") and q.get("close"):
                lab = f"the close of {pf._day(q.get('close_date'))}: {pf.money(float(q['close']), q['currency'])}"
                self._trade_ask(flow, "Price each? Tap the close, or reply to this message with your price",
                                [[(lab[:60], "tr:p:c")], [self._TR_CANCEL]])
            elif k in ("buy", "sell"):
                self._trade_ask(flow, "Price each? Reply to this message")
            else:
                what = "the amount received" if k == "dividend" else "the amount"
                self._trade_ask(flow, f"{what.capitalize()}? Reply to this message")
        elif flow.get("date") is None:
            self._trade_ask(flow, "When? Tap one, or reply with a date (YYYY-MM-DD)", self._tr_day_rows(flow))
        elif flow.get("fee") is None and k in ("buy", "sell", "deposit", "withdraw", "dividend"):
            self._trade_ask(flow, "The fee? Tap 0, or reply with it", [[("0", "tr:e:0")], [self._TR_CANCEL]])
        elif flow.get("why") is None:
            self._trade_ask(flow, "Why, in one line? Reply to this message, or skip", [[("skip", "tr:w:-")], [self._TR_CANCEL]])
        else:
            codes: list = []  # the refusal's kind, as the book knows it
            rec, no = pf.make_record(k, flow.get("symbol") or flow.get("currency") or "", flow.get("qty", 1),
                                     flow.get("price"), flow.get("date"), flow.get("fee") or 0, flow.get("why") or "",
                                     currency=flow.get("currency"), by="keeper", which=flow.get("book"),
                                     **({"account": flow.get("account"), "codes": codes} if self._accts_on() else {}))
            if rec is None and self._rec_elsewhere(flow, no, codes):  # another account would take it: offered
                return
            if rec is None:
                self._trade = None
                self._tr_send(f"(not possible: {no} — nothing was kept; /trade starts again)")
                return
            flow["rec"] = rec
            self._trade_ask(flow, f"{pf.record_line(rec)}\nKeep it?", self._keep_rows(flow))

    def _tr_cur_rows(self, tag: str, leave_out: str = "") -> list:
        import portfolio as pf
        return [[(f"{pf.sym(c)} {c}" if pf.sym(c) != c else c, f"tr:{tag}:{c}") for c in self._tr_currencies() if c != leave_out]]

    def _convert_next(self, flow: dict) -> None:
        """💱 Convert: from which currency → to which → how much → how much arrived (today's rate, or the keeper's
        number — what the broker really gave) → date → Keep."""
        import portfolio as pf
        if not flow.get("currency"):
            self._trade_ask(flow, f"💱 Convert{self._at_broker(flow, 'in')} — from which currency? Tap one, or reply with "
                                  "its code",
                            self._tr_cur_rows("c") + [[self._TR_CANCEL]])
            return
        fc = flow["currency"]
        if not flow.get("to_currency"):
            self._trade_ask(flow, f"💱 {fc} → which currency? Tap one, or reply with its code",
                            self._tr_cur_rows("c2", fc) + [[self._TR_CANCEL]])
            return
        tc = flow["to_currency"]
        if flow.get("price") is None:
            pre = f" ({pf.money(flow['to_amt'], tc)} arrived)" if flow.get("to_amt") else ""
            self._trade_ask(flow, f"How much {fc} was converted{pre}? Reply to this message")
        elif flow.get("to_amt") is None:
            r = pf.pair_rate(fc, tc)
            rows = []
            if r.get("ok"):
                amt = flow["price"] * r["per"]
                flow["rate_amt"] = round(amt, 2)
                shown, label = pf.conv_shown(fc, tc, r["per"])
                rows.append([(f"at today's rate {shown:.4f} {label}: {pf.money(amt, tc)}"[:60], "tr:a:r")])
            self._trade_ask(flow, f"How much {tc} arrived? Tap the rate, or reply with what the broker gave",
                            rows + [[self._TR_CANCEL]])
        elif flow.get("date") is None:
            self._trade_ask(flow, "When? Tap one, or reply with a date (YYYY-MM-DD)", self._tr_day_rows(flow))
        else:
            rec, no = pf.make_convert(fc, flow["price"], tc, flow["to_amt"], flow["date"], by="keeper",
                                      **({"account": flow.get("account")} if self._accts_on() else {}))
            if rec is None:
                self._trade = None
                self._tr_send(f"(not possible: {no} — nothing was kept; /trade starts again)")
                return
            flow["rec"] = rec
            self._trade_ask(flow, f"{pf.record_line(rec)}\nKeep it?", self._keep_rows(flow))

    def _convert_offer(self, which: str, got: dict | None) -> None:
        """After a kept buy leaves one currency's cash below zero while another has cash: one message, the engine's —
        convert exactly the shortfall at today's rate, type what was converted, or leave it. Once per shortfall; one
        live offer per book."""
        import portfolio as pf
        try:
            if not got or got.get("kind") != "buy" or pf.auto_on():  # the book converts by itself: no question
                return
            # with the accounts on: the kept record's own account — never another account's shortfall
            sf = pf.shortfall(which, pf.acct_of(got)) if self._accts_on() else pf.shortfall(which)
            if not sf or sf["cur"] != got.get("currency") or not pf.offer_once(which, sf["cur"], sf["short"],
                                                                                **({"account": sf.get("account")} if sf.get("account") else {})):
                return
            text, rows = self._cv_body(which, sf, got["date"])
            mid = self._tr_send(text, rows)
            if mid:
                old = pf.live_offer(which, mid)  # one live offer per book: the older one's buttons go
                if old and old != mid:
                    try:
                        self.api("editMessageText", chat_id=self.chat_id, message_id=old,
                                 text="(replaced by a newer one below)")
                    except Exception as e:  # noqa: BLE001
                        _say(f"convert offer: the older one wasn't replaced ({type(e).__name__}: {e})")
        except Exception as e:  # noqa: BLE001
            _say(f"convert offer: {type(e).__name__}: {e}")

    def _cv_body(self, which: str, sf: dict, day: str) -> tuple[str, list]:
        """The offer's words and buttons for a shortfall {"cur", "short", "other", "have"} (the rate asked now)."""
        import portfolio as pf
        cur, other = sf["cur"], sf["other"]
        r = pf.pair_rate(other, cur)
        b = self._tr_b(which)
        rows = []
        ac = f":{sf['account']}" if sf.get("account") and sf.get("account") != pf.FIRST else ""  # its account
        if r.get("ok") and r["per"] > 0:
            need = round(sf["short"] / r["per"], 2)
            shown, _ = pf.conv_shown(other, cur, r["per"])
            rows.append([(f"💱 Convert {pf.money(need, other)} → {pf.money(sf['short'], cur)} (today's rate "
                          f"{shown:.4f})", f"tr:cv:{b}:{other}:{cur}:{need:.2f}:{sf['short']:.2f}:{day}{ac}")])
        rows.append([("✍️ I'll type what was converted", f"tr:ct:{b}:{other}:{cur}:{sf['short']:.2f}{ac}")])
        rows.append([("Leave it", f"tr:cl:{b}")])
        w = pf.cur_word(cur)
        wa = pf._in_acct({"account": sf.get("account")}) if pf.accounts_on() else ""
        return (f"{self._tr_paper(which)}{w[:1].upper() + w[1:]} cash{wa} is now -{pf.money(sf['short'], cur)}, and there are "
                f"{pf.money(sf['have'], other)}. Did the broker convert {pf.cur_word(other, True)} for this?", rows)

    def _fix_acct(self, r: dict) -> str:
        """A Fix button's account, first (the label is cut at 60): "<name>: " — with two or more accounts."""
        import portfolio as pf
        if not self._accts_on() or r.get("kind") == "split":
            return ""
        try:
            return f"{pf.account_name(pf.acct_of(r))}: " if pf.multi() else ""
        except pf.AccountsUnreadable:
            return ""

    def _fix_acct_btn(self, b: str, rid: str) -> list:
        """✏️ Correct's "account" — with two or more accounts; never for a split, a struck record or the book's own
        conversion."""
        import portfolio as pf
        try:
            if not (self._accts_on() and pf.multi()):
                return []
            r = next((x for x in pf.load()["records"] if int(x["id"]) == int(rid)), None)
        except (pf.AccountsUnreadable, pf.BookUnreadable, ValueError):
            return []
        if r is None or r.get("kind") == "split" or r.get("struck") or r.get("auto"):
            return []
        return [("account", f"tr:fA:{b}:{rid}")]

    def _moved_auto(self, got: dict, old_auto: dict | None, from_acct: str = "") -> str:
        """After a record moved: its old automatic conversion struck (its number), the new one (its number) or why none
        — and the account it left, if that is now short."""
        import portfolio as pf
        also = f" (its automatic conversion #{old_auto['id']} struck with it)" if old_auto else ""
        try:
            per = pf.replay_accounts(pf.load()["records"])
        except pf.BookUnreadable:
            return also
        new_auto = pf.auto_for(pf.open_book(), got["id"])
        to = pf.account_name(pf.acct_of(got))
        if new_auto:
            also += f" (the new automatic conversion is #{new_auto['id']})"
        elif pf.auto_on() and got.get("kind") in ("buy", "fee", "withdraw"):
            cash = (per.get(pf.acct_of(got)) or {}).get("cash") or {}
            cur = got.get("currency") or ""
            if cash.get(cur, 0.0) >= -0.005:
                if old_auto:
                    also += f" — none was needed in the {to} account: its {pf.cur_word(cur)} cash covers it"
            else:
                have = [(c, v) for c, v in cash.items() if c != cur and v > 0.005]
                also += (f" — nothing was converted in the {to} account: "
                         + (f"its other cash ({', '.join(pf.money(v, c) for c, v in have)}) doesn't cover it at the "
                            "record's rate" if have else "it has no other cash to pay from")
                         + f" (its {pf.cur_word(cur)} cash is now {pf.money(cash[cur], cur)})")
        if from_acct and from_acct != pf.acct_of(got):  # the account it left
            for c, v in ((per.get(from_acct) or {}).get("cash") or {}).items():
                if v < -0.005:
                    also += f" — the {pf.account_name(from_acct)} account's {pf.cur_word(c)} cash is now {pf.money(v, c)}"
        return also

    def _fix_account(self, rid: int) -> None:
        """Which account a record moves to: the others shown, a button each."""
        import portfolio as pf
        which = pf.open_book()
        b = self._tr_b(which)
        try:
            r = next((x for x in pf.load(which)["records"] if int(x["id"]) == rid), None)
            vis = pf.shown(which)
        except (pf.BookUnreadable, pf.AccountsUnreadable) as e:
            self._tr_send(f"({e})")
            return
        if r is None:
            self._tr_send(f"(no record #{rid})")
            return
        if r.get("kind") == "split" or r.get("struck") or r.get("auto"):  # said, not offered
            self._tr_send(f"(#{rid} is a split — it is every account's)" if r.get("kind") == "split" else
                          f"(#{rid} is struck — nothing to move)" if r.get("struck") else
                          f"(#{rid} is the book's own conversion for #{r.get('for')} — move #{r.get('for')} and its "
                          "conversion follows)")
            return
        others = [x for x in vis if x["id"] != pf.acct_of(r)]
        if not others:
            self._tr_send("(there is no other account shown to move it to)")
            return
        rows = [[(x["name"], f"tr:fa:{b}:{rid}:{x['id']}")] for x in others]
        self._tr_send(f"{self._tr_paper()}#{rid} is in the {pf.account_name(pf.acct_of(r))} account — move it to which one?",
                      rows + [[("✖ Cancel", f"tr:cl:{b}")]])  # its own cancel: no other flow is touched

    @staticmethod
    def _tr_money_kind(rid: int) -> str:
        """(PORTFOLIO_MONEY) A bank's record's kind (income, spending, start, transfer) — "" for any other."""
        import portfolio as pf
        try:
            return next((r["kind"] for r in pf.load()["records"] if int(r["id"]) == rid
                         and r.get("kind") in pf.MONEY_REC_KINDS), "")
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _tr_is_convert(rid: int) -> bool:
        import portfolio as pf
        try:
            return any(int(r["id"]) == rid and r.get("kind") == "convert" for r in pf.load()["records"])
        except Exception:  # noqa: BLE001
            return False

    def _tr_currencies(self) -> list:
        """The deposit's currency buttons: the dollar, the home currency, and the others the open book holds — at most
        four."""
        import portfolio as pf
        out = ["USD", pf.home()]
        try:
            out += sorted(c for c in pf.replay(pf.load()["records"])["cash"] if c)
        except pf.BookUnreadable:
            pass
        return list(dict.fromkeys(out))[:4]

    def _tr_day_rows(self, flow: dict) -> list:
        """Today and Yesterday as they were when the buttons were shown, each with its date."""
        import portfolio as pf
        from datetime import date, timedelta
        t = date.today()
        y = t - timedelta(days=1)
        flow["days"] = {"t": t.isoformat(), "y": y.isoformat()}
        return [[(f"Today · {pf._day(t)}", "tr:d:t"), (f"Yesterday · {pf._day(y)}", "tr:d:y")], [self._TR_CANCEL]]

    def _trade_answer(self, flow: dict, text: str) -> None:
        import portfolio as pf
        if flow.get("w"):  # the watch list's flows
            self._watch_answer(flow, text)
            return
        if flow.get("acct"):  # an account's name
            self._acct_answer(flow, text)
            return
        from datetime import date
        if flow.get("fix"):  # a correction's new value — in the flow's own book
            got, no = pf.correct(flow["fix"], flow["field"], text, which=flow.get("book"))
            self._trade = None
            self._tr_send(f"{self._tr_paper(flow.get('book'))}✓ #{got['id']} replaces #{flow['fix']}: {pf.record_line(got)}"
                          f"{pf.paid_clause(pf.auto_for(flow.get('book') or pf.open_book(), got['id']))}"
                          if got else f"(not corrected: {no})")
            return
        if "kind" not in flow and self._says_where():  # typed at the record screen: the screen stands
            self._tr_send("(tap a kind first)")
            return
        k = flow["kind"]
        if k in self._MONEY_KINDS and self._money_on():  # PORTFOLIO_MONEY
            self._money_answer(flow, text)
            return
        if k == "convert":
            if not flow.get("currency") or not flow.get("to_currency"):
                c = pf.currency_of(text)
                if not c or c == flow.get("currency"):
                    self._trade_ask(flow, f"“{text}” isn't a currency for this — its three-letter code (USD, EUR …), or "
                                          "tap one", self._tr_cur_rows("c2" if flow.get("currency") else "c",
                                                                       flow.get("currency") or "") + [[self._TR_CANCEL]])
                    return
                flow["to_currency" if flow.get("currency") else "currency"] = c
            elif flow.get("price") is None or flow.get("to_amt") is None:
                v = pf.num(text)
                if v is None or v <= 0:
                    self._trade_ask(flow, f"“{text}” isn't an amount — reply with a number (30,200, 9184.50)")
                    return
                flow["price" if flow.get("price") is None else "to_amt"] = v
            elif flow.get("date") is None:
                d_ = pf.parse_date(text)
                if d_ is None or d_ > date.today():
                    self._trade_ask(flow, f"“{text}” isn't a date that has come — YYYY-MM-DD, today or yesterday",
                                    self._tr_day_rows(flow))
                    return
                flow["date"] = d_.isoformat()
            self._convert_next(flow)
            return
        if k in ("deposit", "withdraw") and not flow.get("currency"):
            c = pf.currency_of(text)
            if not c:
                self._trade_ask(flow, f"“{text}” isn't a currency — its three-letter code (USD, EUR …), or tap one",
                                [[(f"{pf.sym(c_)} {c_}" if pf.sym(c_) != c_ else c_, f"tr:c:{c_}") for c_ in self._tr_currencies()],
                                 [self._TR_CANCEL]])
                return
            flow["currency"] = c
            self._trade_next(flow)
            return
        if k not in ("deposit", "withdraw") and not flow.get("symbol"):
            got = pf.find(text)
            if not got["ok"]:
                self._trade_ask(flow, f"No price for “{text}” — tried {', '.join(got['tried'])}. Another symbol? Reply to this message")
                return
            q = got["quote"]
            if not got["same"]:
                flow["maybe"] = q
                self._trade_ask(flow, f"“{text}” isn't known as typed. Did you mean {pf.quote_line(q)}?",
                                [[(f"Yes, {q['symbol']}", f"tr:s:{self._tr_b(flow.get('book') or pf.open_book())}")],
                                 [self._TR_CANCEL]])
                return
            flow["symbol"], flow["quote"] = q["symbol"], q
            self._tr_send(self._tr_paper(flow.get("book")) + pf.quote_line(q))
            self._trade_next(flow)
            return
        if k in ("buy", "sell") and flow.get("qty") is None:
            v = pf.num(text)
            if v is None or v <= 0:
                self._trade_ask(flow, f"“{text}” isn't a number of shares — how many? Reply to this message")
                return
            flow["qty"] = v
        elif flow.get("price") is None:
            v = pf.num(text)
            if v is None or v <= 0:
                self._trade_ask(flow, f"“{text}” isn't a price — reply with a number (1,250.50, 133.3, $210)")
                return
            flow["price"] = v
        elif flow.get("date") is None:
            d = pf.parse_date(text)
            if d is None or d > date.today():
                self._trade_ask(flow, f"“{text}” isn't a date that has come — YYYY-MM-DD, today or yesterday",
                                self._tr_day_rows(flow))
                return
            flow["date"] = d.isoformat()
        elif flow.get("fee") is None:
            v = pf.num(text)
            if v is None or v < 0:
                self._trade_ask(flow, f"“{text}” isn't a fee — a number, or tap 0", [[("0", "tr:e:0")], [self._TR_CANCEL]])
                return
            flow["fee"] = v
        elif flow.get("why") is None:
            flow["why"] = text
        self._trade_next(flow)

    def trade_callback(self, cq: dict) -> None:
        import portfolio as pf
        from datetime import date, timedelta
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001
            pass
        msg = cq.get("message") or {}
        if not self.chat_id or int((msg.get("chat") or {}).get("id") or 0) != self.chat_id:
            return
        if self._tr_guest():  # every button: closed while a guest is here
            self._tr_send(self._tr_closed())
            return
        self._trade_expire()
        d = str(cq.get("data") or "").split(":")
        k = d[1] if len(d) > 1 else ""
        flow = getattr(self, "_trade", None)
        acct_keys = ("ac", "aa", "an", "ar", "ah", "ay", "av", "ra", "rc", "fA", "fa")  # PORTFOLIO_ACCOUNTS' buttons
        if not pf.paper_on() and (k in ("o", "oy") or (k in ("fi", "fs", "fy", "fc", "ff", "cv", "ct", "cl", "s", "bf",
                                                                 "wl", "wa", "wn", "wA", "wB", "wU", "wC", "wd", "wy", "wk", "ws")
                                                         + acct_keys + self._money_tagged() and len(d) > 2 and d[2] == "p")):
            self._tr_send("(the practice book is gone — this is the book now; open /trade again)")  # a stale button
            return
        if k in ("fi", "fs", "fy", "fc", "ff", "cv", "ct", "cl", "bf", "wl", "wa", "wn", "wA", "wB", "wU", "wC", "wd", "wy", "wk",
                 "ws") + acct_keys + self._money_tagged():  # a button carries its book: tr:<k>:<p|r>:…
            if len(d) < (3 if k in ("cl", "bf", "wl", "wa", "wk", "ws", "ac", "an", "ra") + self._MONEY_TAGGED_SHORT else 4) \
                    or d[2] != self._tr_b(pf.open_book()):
                self._tr_send("(that button is from the other book — nothing was done)")
                return
            d = d[:2] + d[3:]
        if k in self._money_tagged() + self._MONEY_FLOW and self._money_on():  # PORTFOLIO_MONEY: a button of the bank's
            self._money_callback(k, d, flow)
        elif k in ("wl", "wa", "wn", "wA", "wB", "wU", "wC", "wd", "wy", "wk", "ws") and not self._watch_on():
            self._tr_send("(the watch list is off — PORTFOLIO_WATCH)")
        elif k in ("wl", "wa", "wn", "wA", "wB", "wU", "wC", "wd", "wy", "wk", "ws"):
            self._watch_callback(k, d, flow)
        elif k in acct_keys and not self._accts_on():
            self._tr_send("(the accounts are off — PORTFOLIO_ACCOUNTS)")
        elif k in ("ac", "aa", "an", "ar", "ah", "ay", "av"):
            self._acct_callback(k, d, flow)
        elif k in ("ra", "rc"):
            if k == "ra" and len(d) > 2 and flow and d[2] != flow.get("card"):  # an old card's account button
                self._tr_send("(that card is an old one — the record is on the newer card)")
            elif flow and not flow.get("fix") and not flow.get("w") and not flow.get("acct"):
                self._rec_account(flow, k, d)
            else:
                self._tr_send("(that record isn't being made any more — ➕ Record starts one)")
        elif k == "fA" and len(d) > 2:
            self._fix_account(int(d[2]))
        elif k == "fa" and len(d) > 3:
            old_auto = pf.auto_for(pf.open_book(), int(d[2]))
            try:
                from_ = next((pf.acct_of(r) for r in pf.load()["records"] if int(r["id"]) == int(d[2])), "")
            except pf.BookUnreadable:
                from_ = ""
            got, no = pf.correct(int(d[2]), "account", d[3])
            self._tr_send(f"{self._tr_paper()}✓ #{got['id']} replaces #{d[2]}: {pf.record_line(got)}"
                          f"{pf.paid_clause(pf.auto_for(pf.open_book(), got['id']))}{self._moved_auto(got, old_auto, from_)}"
                          if got else f"(not corrected: {no})")
        elif k == "bf":
            self.trade_brief()
        elif k == "dn" and getattr(config, "PORTFOLIO_ANALYST", False):  # the analyst's note, whole, once per tap
            self.trade_note(d[2] if len(d) > 2 else "")
        elif k == "m":
            self.trade_menu()
        elif k == "b":
            self.trade_book(refresh=len(d) > 2)
        elif k == "r":
            if flow:
                self._tr_send("(the account's name you were giving is let go — a new record begins)" if flow.get("acct")
                              else "(the record you were making is let go — a new one begins)")
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": pf.open_book()}
            if self._accts_on():  # the account last used; with two or more shown, a button changes it
                try:
                    self._trade["account"] = pf.last_account(self._trade["book"])
                except pf.AccountsUnreadable as e:
                    self._trade = None
                    self._tr_send(f"({e})")
                    return
            self._rec_kind(self._trade)
        elif k == "cv" and len(d) > 6:  # convert exactly the shortfall, dated as the buy
            which = pf.open_book()
            got, how, short = pf.convert_present(which, d[2], d[4], d[3], d[5], d[6],  # the PRESENT shortfall, under the lock
                                                 **({"account": d[7] if len(d) > 7 else None} if self._accts_on() else {}))
            if how == "gone":
                self._tr_send("(the shortfall is no longer there — nothing was kept)")
            elif how == "changed":  # never a different amount than the button said: the message shows the new one first
                sf = pf.shortfall(which, d[7] if len(d) > 7 else pf.FIRST) if self._accts_on() else pf.shortfall(which)
                mid = int(msg.get("message_id") or 0)
                if not sf:
                    self._tr_send("(the shortfall is no longer there — nothing was kept)")
                    return
                text_, rows = self._cv_body(which, sf, d[6])
                try:
                    self.api("editMessageText", chat_id=self.chat_id, message_id=mid,
                             text=f"(the shortfall changed — nothing was kept yet)\n{text_}", reply_markup=self._pp_markup(rows))
                    pf.live_offer(which, mid)
                except Exception as e:  # noqa: BLE001
                    _say(f"convert offer: not re-shown ({type(e).__name__}: {e})")
                    self._tr_send(f"(the shortfall changed — nothing was kept yet)\n{text_}", rows)
            elif got:
                self._tr_send(f"{self._tr_paper(which)}✓ kept #{got['id']}: {pf.record_line(got)}")
            else:
                self._tr_send(f"(not kept: {how})")
        elif k == "ct" and len(d) > 4:  # the Convert flow, with the pair and what arrived already known
            if flow:
                self._tr_send("(the record you were making is let go — a new one begins)")
            self._trade = {"began": time.time(), "t": time.time(), "prompt": 0, "book": pf.open_book(), "kind": "convert",
                           "currency": d[2], "to_currency": d[3], "to_amt": float(d[4])}
            if len(d) > 5:  # the shortfall's account
                self._trade["account"] = d[5]
            self._convert_next(self._trade)
        elif k == "cl":
            self._tr_send("(left as it is)")
        elif k == "a" and flow and flow.get("kind") == "convert" and flow.get("rate_amt"):
            flow["t"] = time.time()
            flow["to_amt"] = flow["rate_amt"]
            self._convert_next(flow)
        elif k == "x" and len(d) > 2 and (not flow or d[2] != flow.get("card")):  # an old card's Cancel
            self._tr_send("(that card is an old one — the record is on the newer card)")
        elif k == "x":
            self._trade = None
            self._tr_send("(cancelled — nothing was kept)")
        elif k in ("k", "c", "c2", "s", "p", "d", "e", "w", "y") and flow and not flow.get("fix") and not flow.get("acct"):
            flow["t"] = time.time()
            if k == "k" and len(d) > 2 and "kind" not in flow:
                flow["kind"] = d[2]
            elif k == "c" and len(d) > 2:
                flow["currency"] = d[2]
            elif k == "c2" and len(d) > 2 and d[2] != flow.get("currency"):
                flow["to_currency"] = d[2]
            elif k == "s" and flow.get("maybe"):
                if len(d) > 2 and d[2] in ("p", "r") and d[2] != self._tr_b(flow.get("book") or pf.open_book()):
                    self._tr_send("(that button is from the other book — nothing was done)")
                    return
                flow["symbol"], flow["quote"] = flow["maybe"]["symbol"], flow.pop("maybe")
                self._tr_send(self._tr_paper(flow.get("book")) + pf.quote_line(flow["quote"]))
            elif k == "p" and (flow.get("quote") or {}).get("close"):
                flow["price"] = float(flow["quote"]["close"])
            elif k == "d" and len(d) > 2:
                flow["date"] = (flow.get("days") or {}).get(d[2]) or \
                    (date.today() - timedelta(days=1 if d[2] == "y" else 0)).isoformat()
            elif k == "e":
                flow["fee"] = 0.0
            elif k == "w":
                flow["why"] = ""
            elif k == "y" and flow.get("rec"):
                if (len(d) > 2 or flow.get("card")) and (len(d) < 3 or d[2] != flow.get("card")):  # an old card
                    self._tr_send("(that card is an old one — the record is on the newer card)")
                    return
                codes: list = []
                got, no = pf.add(flow["rec"], flow.get("book"), **({"codes": codes} if self._accts_on() else {}))
                self._trade = None
                if got is None and self._rec_elsewhere(flow, no, codes):  # refused here, another account would take it
                    return
                if got and self._accts_on() and not pf.is_money(pf.acct_of(got)):  # remembered for the next record
                    pf.set_last_account(flow.get("book") or pf.open_book(), pf.acct_of(got))
                self._tr_send(f"{self._tr_paper(flow.get('book'))}✓ kept #{got['id']}: {pf.record_line(got)}"
                              f"{pf.paid_clause(pf.auto_for(flow.get('book') or pf.open_book(), got['id']))}"
                              f"{self._watch_bought(got)}" + (pf.money_after(got, flow.get("book")) if self._money_on() else "")
                              if got else f"(not kept: {no})")
                self._convert_offer(flow.get("book") or pf.open_book(), got)
                return
            if "kind" in flow:
                self._trade_next(flow)
        elif k in ("pk", "pd") and len(d) > 2:
            x = next((i for i in pf.pending() if int(i.get("pid") or 0) == int(d[2])), None)
            said = pf.resolve_pending(int(d[2]), keep=(k == "pk"))
            m_ = re.search(r"✓ kept #(\d+)", said)
            if m_ and x:
                said += pf.paid_clause(pf.auto_for((x.get("book") or "paper") if pf.paper_on() else "real", int(m_.group(1))))
                try:
                    kept_ = next((r for r in pf.load((x.get("book") or "paper") if pf.paper_on() else "real")["records"]
                                  if int(r["id"]) == int(m_.group(1))), None)
                except pf.BookUnreadable:
                    kept_ = None
                said += self._watch_bought(kept_)
                if self._money_on() and kept_:  # PORTFOLIO_MONEY: a bank left below zero, said
                    said += pf.money_after(kept_, (x.get("book") or "paper") if pf.paper_on() else "real")
            self._tr_send(said)
            if k == "pk" and x and "✓ kept #" in said:
                which = (x.get("book") or "paper") if pf.paper_on() else "real"
                try:
                    kept = max(pf.load(which)["records"], key=lambda r: int(r["id"]))
                except (pf.BookUnreadable, ValueError):
                    kept = None
                self._convert_offer(which, kept)
        elif k == "f":
            try:
                rs = sorted(pf.load()["records"], key=lambda r: int(r["id"]), reverse=True)[:10]
            except pf.BookUnreadable as e:
                self._tr_send(f"({e})")
                return
            if not rs:
                self._tr_send(self._tr_paper() + "(nothing recorded yet)")
                return
            b = self._tr_b(pf.open_book())
            rows = [[((f"#{r['id']}{' ✂' if r.get('struck') else ''} " + self._fix_acct(r) + pf.record_line(r, acct=False))[:60],
                      f"tr:fi:{b}:{r['id']}")] for r in rs]
            self._tr_send(self._tr_paper() + "✏️ Fix — which record?", rows + [[self._TR_CANCEL]])
        elif k == "fi" and len(d) > 2:
            b = self._tr_b(pf.open_book())
            self._tr_send(f"{self._tr_paper()}#{d[2]} — strike it, or correct one field?",
                          [[("✂️ Strike", f"tr:fs:{b}:{d[2]}"), ("✏️ Correct", f"tr:fc:{b}:{d[2]}")], [self._TR_CANCEL]])
        elif k == "fs" and len(d) > 2:
            b = self._tr_b(pf.open_book())
            self._tr_send(f"{self._tr_paper()}Strike #{d[2]}? It stays in the history, struck.",
                          [[("✂️ Yes, strike it", f"tr:fy:{b}:{d[2]}")], [self._TR_CANCEL]])
        elif k == "fy" and len(d) > 2:
            got, no = pf.strike(int(d[2]))
            also = ""
            if got:
                try:
                    c_ = next((x for x in pf.load()["records"] if x.get("auto") and x.get("for") == int(d[2])
                               and x.get("struck_by") == "engine"), None)
                    also = f" (its automatic conversion #{c_['id']} struck with it)" if c_ else ""
                except pf.BookUnreadable:
                    also = ""
            if got and self._watch_on():
                try:
                    import bookwatch
                    if bookwatch.was_bought(got):
                        also += f" ({got.get('symbol')}: it is no longer on the watch list — add it again if you want)"
                except Exception:  # noqa: BLE001
                    pass
            self._tr_send(f"{self._tr_paper()}✂️ struck #{d[2]}: {pf.record_line(got)}{also}" if got else f"(not struck: {no})")
        elif k == "fc" and len(d) > 2 and self._money_on() and self._tr_money_kind(int(d[2])):  # a bank's record
            b = self._tr_b(pf.open_book())
            fields = {"income": ("amount", "date", "label"), "spending": ("amount", "date", "label"),
                      "start": ("amount", "date"), "transfer": ("sent", "arrived", "date")}[self._tr_money_kind(int(d[2]))]
            self._tr_send(f"{self._tr_paper()}Correct which part of #{d[2]}?",
                          [[(f_, f"tr:ff:{b}:{d[2]}:{f_}") for f_ in fields], [self._TR_CANCEL]])
        elif k == "fc" and len(d) > 2 and self._tr_is_convert(int(d[2])):
            b = self._tr_b(pf.open_book())
            self._tr_send(f"{self._tr_paper()}Correct which part of #{d[2]}?",
                          [[("sent", f"tr:ff:{b}:{d[2]}:sent"), ("arrived", f"tr:ff:{b}:{d[2]}:arrived"),
                            ("date", f"tr:ff:{b}:{d[2]}:date")] + self._fix_acct_btn(b, d[2]), [self._TR_CANCEL]])
        elif k == "fc" and len(d) > 2:
            b = self._tr_b(pf.open_book())
            self._tr_send(f"{self._tr_paper()}Correct which field of #{d[2]}?",
                          [[("qty", f"tr:ff:{b}:{d[2]}:qty"), ("price", f"tr:ff:{b}:{d[2]}:price"), ("date", f"tr:ff:{b}:{d[2]}:date")],
                           [("fee", f"tr:ff:{b}:{d[2]}:fee"), ("why", f"tr:ff:{b}:{d[2]}:why"), ("rate", f"tr:ff:{b}:{d[2]}:rate")]]
                          + ([self._fix_acct_btn(b, d[2])] if self._fix_acct_btn(b, d[2]) else []) + [[self._TR_CANCEL]])
        elif k == "ff" and len(d) > 3:
            self._trade = {"began": time.time(), "t": time.time(), "fix": int(d[2]), "field": d[3], "prompt": 0,
                           "book": pf.open_book()}
            self._trade_ask(self._trade, f"The new {d[3]} for #{d[2]}? Reply to this message (“cancel” stops it)")
        elif k == "o" and len(d) > 2:
            if flow and d[2] != (flow.get("book") or pf.open_book()):  # a flow belongs to its book
                self._trade = None
                self._tr_send(f"(the record you were making was for the {'PAPER' if flow.get('book') == 'paper' else 'REAL'} "
                              "book — let go when you switched; nothing was kept)")
            if d[2] == "real" and not pf.state().get("real_ok"):
                self._tr_send("The real book is empty — records from now on are real: sure?",
                              [[("💼 Yes, the real book", "tr:oy")], [self._TR_CANCEL]])
                return
            pf.set_open(d[2])
            self.trade_menu()
        elif k == "oy":
            if flow and flow.get("book") != "real":
                self._trade = None
                self._tr_send("(the record you were making was for the PAPER book — let go when you switched; nothing was kept)")
            s = pf.state()
            s["real_ok"] = True
            pf.save_state(s)
            pf.set_open("real")
            self.trade_menu()

    def desk_tick(self) -> None:
        """(PORTFOLIO_DESK_WAKE) The desk's message as soon as the friend's reading is filed, or at PORTFOLIO_DESK_SEND
        with the numbers alone (not held by the quiet hours — asked for then; held while a guest is seated), and a
        reading filed after it. Marked sent only when it went. Never raises."""
        if not self.chat_id or not getattr(config, "PORTFOLIO_ON", False):
            return
        try:
            import bookdesk
            if getattr(config, "PORTFOLIO_ANALYST", False):  # the analyst's names.json, when the names changed
                bookdesk.write_names()
            if getattr(config, "PORTFOLIO_EXPORT", False):  # the copies (bookexport), when something changed
                try:
                    import bookexport
                    bookexport.tick()
                except Exception:  # noqa: BLE001 — a copy never stops the desk
                    pass
            guest = self._tr_guest()
            if guest and not bookdesk.test_asked():
                return
            # and a test run's report — while a guest is seated, only its plain status lines (nothing of the book)
            for text_, mark in ([] if guest else bookdesk.outbox()) + [x for x in bookdesk.test_outbox()
                                                                      if not guest or x[1].get("what") in bookdesk.TEST_PLAIN]:
                parts = bookdesk.desk_parts(split_long(text_, 3800))  # a reading's head never alone at a part's end
                done = bookdesk.parts_sent(mark)  # each part marked as it goes: a failed part two never re-sends one
                for i, part in enumerate(parts):
                    if i in done:
                        continue
                    rows = ([[("📄 the whole note", f"tr:dn:{mark['note_day']}")]]
                            if mark.get("note_day") and i == len(parts) - 1 else None)  # the analyst's note, all of it
                    if not self._tr_send(part, rows):
                        break
                    bookdesk.part_sent(mark, i)
                    done.add(i)
                if len(done) >= len(parts):
                    bookdesk.sent(mark)
                    if getattr(config, "PORTFOLIO_EXPORT", False):  # the morning's copy, as it went
                        try:
                            import bookexport
                            bookexport.desk_day()
                        except Exception:  # noqa: BLE001
                            pass
        except Exception as e:  # noqa: BLE001
            _say(f"desk: {type(e).__name__}: {e}")

    def trade_tick(self) -> None:
        """At the poll: the friend's records waiting for the keeper's Keep, each its own message; the ones that waited a
        day, lapsed and said; a flow that waited too long, let go. Never raises."""
        if not self.chat_id or not getattr(config, "PORTFOLIO_ON", False):
            return
        try:
            import portfolio as pf
            self._trade_expire()
            if self._tr_guest():  # nothing of the book reaches the phone while a guest is here; it waits for them to go
                return
            if self.quiet_now():  # the friend's records wait out the quiet hours, and lapse after them
                return
            if not pf.paper_on():  # the practice book adopted: said once, at the first poll after it happened
                news = pf.adoption_news("phone", standing=False)
                if news:
                    self._tr_send(f"({news})")
            news = pf.settle_news("phone") if pf.auto_on() else ""  # the one-time settle, said once
            if news:
                self._tr_send(f"({news})")
            for line in pf.lapse_pending():
                self.notice(line)
            for x in pf.pending():  # read without the lock; each sent outside it, then marked told by its id
                if x.get("told"):
                    continue
                tag = "PAPER · " if x.get("book") == "paper" and pf.paper_on() else ""
                if self._tr_send(f"{tag}✍️ {chat.friend_name()} wrote this down from what you told them: "
                                 f"{pf.record_line(x['rec'])}\nKeep it in the book?",
                                 [[("✅ Keep", f"tr:pk:{x['pid']}"), ("✖ Drop", f"tr:pd:{x['pid']}")]]):
                    pf.mark_told(int(x["pid"]))
        except Exception as e:  # noqa: BLE001
            _say(f"trade: {type(e).__name__}: {e}")

    # ---- PRACTICE_ON: /practice — the keeper's breath holds and weight on the phone ------------------------------------
    # The house's and the keeper's only: no turn of the friend's, nothing in their history, transcript or prompt, no
    # brain call (engine/practice.py).
    # Built as /trade is: one flow at a time (self._practice), the flow let go after PRACTICE_FLOW_MIN minutes; closed
    # while a guest is seated, anywhere. A reply to ANY message the practice log sent is the log's, never the friend's:
    # every one is noted by its id and kind (practice.remember, kept in the practice folder through a restart) —
    # a reply to a 🫁 or ⚖️ question, old or new, is read as its answer; to the weigh-in line, as a weight; to anything
    # else of the log's, one line. An error in here ends here: one line on the phone, the message never passed on.
    PRACTICE_FLOW_MIN = 15
    _PR_ROWS = [[("🫁 Breath", "pr:b"), ("⚖️ Weight", "pr:w")], [("📒 Last 14 days", "pr:l")],
                [("✏️ Take back the last one", "pr:t")]]
    _PR_CMD = re.compile(r"/practice(?:@\S*)?(?=\s|$)", re.I)  # /practice and any space, tab or newline after it
    _PR_STUMBLED = "(the practice log stumbled — nothing was kept)"
    _PR_TEXT_KINDS = ("photo", "voice", "audio", "video", "video_note", "animation", "document", "sticker", "_batch")

    def _pr_ours(self, update: dict) -> bool:
        """An update that is the practice log's (its button, /practice, a reply to a message of its): a held
        part of a paste is not sent on its account — it waits its own time. Never raises."""
        try:
            if update.get("callback_query"):
                return str((update["callback_query"] or {}).get("data") or "").startswith("pr:")
            m = update.get("message") or update.get("edited_message") or {}
            import practice
            return bool(self._PR_CMD.match((m.get("text") or "").strip())
                        or practice.sent_kind((m.get("reply_to_message") or {}).get("message_id")))
        except Exception:  # noqa: BLE001
            return False

    def _pr_send(self, text: str, rows=None, reply: bool = False, kind: str = "other") -> int:
        """One message of the practice log's, noted by its id so a reply to it is never the friend's."""
        mid = self._tr_send(text, rows, reply=reply)
        if mid:
            import practice
            practice.remember(mid, kind)
        return mid

    def _pr_stumble(self, e: Exception) -> None:
        _say(f"practice: {type(e).__name__}: {e}")
        try:
            self._pr_send(self._PR_STUMBLED)
        except Exception:  # noqa: BLE001
            pass

    def _pr_closed(self) -> str:
        """Closed while a guest is here: who, where, how to open it — as the book says it."""
        try:
            import portfolio as pf
            if self.guest and "telegram" not in (pf.seats() or {"telegram": ""}):
                pf.seat("telegram", self.guest)
            d = pf.seats()
            if d is None:
                return (f"(your practice log is closed: the seat file could not be read — {pf.folder() / 'seated.json'}; "
                        + ("/trade unseat clears it)" if getattr(config, "PORTFOLIO_ON", False)
                           else "mend it or move it away, and the log opens)"))
            if self.guest:
                d.setdefault("telegram", self.guest_label() or self.guest)
            who = "; ".join(f"{v}, {pf.DOORS.get(k, k)}" for k, v in d.items()) or "a guest"
            how = " or ".join(pf.SEAT_OFF.get(k, k) for k in d) or "/guest off"
            return f"(your practice log stays closed while a guest is here — {who}; it opens when they are let go: {how})"
        except Exception:  # noqa: BLE001
            return "(your practice log stays closed while a guest is here)"

    def _pr_expire(self, silent: bool = False, user: bool = False) -> None:
        """A flow left PRACTICE_FLOW_MIN minutes is let go and said — silently while a guest is seated; then
        said when the keeper next uses the log, the guest gone."""
        flow = getattr(self, "_practice", None)
        if flow and time.time() - float(flow.get("t") or 0) > self.PRACTICE_FLOW_MIN * 60:
            self._practice = None
            what = "hold" if flow.get("kind") == "breath" else "weight"
            line = (f"(the {what} you started at {datetime.fromtimestamp(flow['began']):%H:%M} waited "
                    f"{self.PRACTICE_FLOW_MIN} minutes — nothing was kept; /practice starts again)")
            if silent:
                self._pr_stale_line = line
            else:
                self._pr_send(line)
        if user and not silent and getattr(self, "_pr_stale_line", ""):  # only when the keeper uses the log again
            line, self._pr_stale_line = self._pr_stale_line, ""
            self._pr_send(line)

    def _pr_ask(self, kind: str, text: str) -> None:
        flow = getattr(self, "_practice", None)
        if not flow or flow.get("kind") != kind:
            flow = {"began": time.time(), "kind": kind}
        flow["prompt"] = self._pr_send(text, reply=True, kind=kind)
        flow["t"] = time.time()
        self._practice = flow

    def _pr_ask_first(self, kind: str) -> None:
        import practice
        try:  # a log set aside: its line, not a question that could only be refused
            practice.load()
        except practice.LogUnreadable as e:
            self._pr_send(f"({e})")
            return
        if getattr(self, "_practice", None):
            self._pr_send("(the hold you were typing is let go — this one begins)" if self._practice.get("kind") == "breath"
                          else "(the weight you were typing is let go — this one begins)")
            self._practice = None
        if kind == "breath":
            self._pr_ask(kind, "🫁 Your longest hold — reply to this message with it: "
                               f"{practice.HOLD_FORMS}. A few words after it are kept as a note (1:30 felt easy).")
        else:
            self._pr_ask(kind, "⚖️ Your weight — reply to this message with it: "
                               f"{practice.weight_forms()}. A few words after it are kept as a note.")

    def _pr_lines(self) -> list:
        """The log's entries not struck; the phone told and None when it can't be read."""
        import practice
        try:
            return practice.entries(practice.load())
        except practice.LogUnreadable as e:
            self._pr_send(f"({e})")
            return None

    def practice_menu(self) -> None:
        import practice
        es = self._pr_lines()
        if es is None:
            return
        today = datetime.now().date().isoformat()
        top, best, w = practice.day_longest(es, today), practice.best_ever(es), practice.weights(es)[0]
        n = sum(1 for x in es if x["kind"] == "breath" and x["day"] == today)
        lines = ["🫁 practice — your breath holds and your weight",
                 ("Today's longest hold: " + practice.mss(top["value"])
                  + (f" (of {n} holds today)" if n > 1 else "")) if top else "Today's longest hold: none kept yet",
                 (f"Your best: {practice.mss(best['value'])} ({practice.day_label(best['day'])})") if best
                 else "Your best: none kept yet",
                 (f"Last weight: {practice.wt(w['value'])} ({practice.day_label(w['day'])})") if w
                 else "Last weight: none kept yet"]
        self._pr_send("\n".join(lines), self._PR_ROWS)

    def _pr_keep(self, kind: str, text: str, flow: bool = False) -> bool:
        """The keeper's answer kept, or refused in one line (in a flow, the refusal is the next question). True when kept."""
        import practice
        if kind == "breath":
            v, note, no = practice.parse_hold(text)
        else:
            v, note, no = practice.parse_weight(text)
        if v is None:
            if flow:
                self._pr_ask(kind, f"({no}; nothing was kept — reply to this message again, or cancel)")
            else:
                self._pr_send(f"({no}; nothing was kept)")
            return False
        try:
            lines = practice.load()
            e = practice.keep(kind, v, note)
        except (practice.LogUnreadable, practice.LogBusy, practice.LogUnwritable) as e_:
            self._pr_send(f"({e_}{'' if 'nothing' in str(e_) else ' — nothing was kept'})")
            return False
        self._pr_send(self._pr_kept_line(e, lines))
        return True

    @staticmethod
    def _pr_kept_line(e: dict, lines: list) -> str:
        import practice
        before = practice.entries(lines)
        note = f"\n“{e['note']}”" if e.get("note") else ""
        if e["kind"] == "weight":
            prev = practice.weight_before(before, e)  # the newest on its day or earlier — never a later day's
            if prev is None:
                if not practice.ever_kept(lines, "weight"):
                    return f"⚖️ kept: {practice.wt(e['value'])} — your first weight in the log.{note}"
                return (f"⚖️ kept: {practice.wt(e['value'])} — the first weight kept up to "
                        f"{practice.day_label(e['day'])}.{note}")
            dv = round(e["value"] - prev["value"], 1)
            when = "earlier today" if prev["day"] == e["day"] else f"on {practice.day_label(prev['day'])}"
            if dv == 0:
                how = f"the same as {when}"
            else:
                how = f"{practice.wt(abs(dv))} {'more' if dv > 0 else 'less'} than {when} ({practice.wt(prev['value'])})"
            return f"⚖️ kept: {practice.wt(e['value'])} — {how}.{note}"
        v, t = e["value"], practice.mss(e["value"])
        if not practice.ever_kept(lines, "breath"):  # no hold in the log at all, struck ones included
            return f"🫁 kept: {t} — your first hold in the log.{note}"
        top = practice.day_longest(before, e["day"])
        if top and v < top["value"]:
            return f"🫁 kept: {t} — today's longest is still {practice.mss(top['value'])}.{note}"
        if top and v == top["value"]:
            return f"🫁 kept: {t} — level with today's longest so far.{note}"
        line = f"🫁 kept: {t} — today's longest so far"
        ever, week = practice.best_ever(before), practice.best_days(before, e["day"], 7)
        if ever and v > ever["value"]:
            line += f", and a new best ever (it was {practice.mss(ever['value'])}, {practice.day_label(ever['day'])})"
        elif ever and v == ever["value"]:
            line += ", level with your best ever"
        elif week is None or v > week["value"]:
            line += (f", and a new best of the last 7 days (it was {practice.mss(week['value'])})" if week
                     else ", and your best of the last 7 days")
        elif v == week["value"]:
            line += ", level with your best of the last 7 days"
        return line + "." + note

    def practice_last(self) -> None:
        import practice
        es = self._pr_lines()
        if es is None:
            return
        today = datetime.now().date().isoformat()
        best, week = practice.best_ever(es), practice.best_days(es, today, 7)
        tail = (f"\nYour best: {practice.mss(best['value'])} ({practice.day_label(best['day'])}) · the last 7 days: "
                + (practice.mss(week["value"]) if week else "no hold kept")) if best else ""
        self._pr_send("📒 the last 14 days\n" + "\n".join(practice.last_days(es, today, 14)) + tail,
                      [[("🫁 practice", "pr:m")]])

    def practice_take(self, msg: dict, text: str, edited: bool = False) -> bool:
        """True when the message was the practice log's: /practice (any space after it), or a reply to any message the
        log sent. Then it is never passed on to the friend — an error in here included. Never raises."""
        try:
            import practice
            cmd = bool(self._PR_CMD.match(text or ""))
            rt = (msg.get("reply_to_message") or {}).get("message_id")
            kind = practice.sent_kind(rt) if rt else None
        except Exception as e:  # noqa: BLE001
            _say(f"practice: {type(e).__name__}: {e}")
            return False
        if not (cmd or kind):
            return False
        try:
            self._practice_take(msg, text, edited, cmd, kind, rt)
        except Exception as e:  # noqa: BLE001 — it ends here: never passed on to the friend
            self._pr_stumble(e)
        return True

    def _practice_take(self, msg: dict, text: str, edited: bool, cmd: bool, kind: str | None, rt) -> None:
        import practice
        guest = self._tr_guest()
        self._pr_expire(silent=guest, user=True)
        if guest:  # closed while a guest is here, before anything else is said
            self._tr_send(self._pr_closed())
            return
        if edited:  # an edit is never taken (it would keep a second entry) and never the friend's
            self._pr_send("(an edit isn't taken — ✏️ take back the last one and send it again; nothing was kept)")
            return
        if not cmd and (not text or any(msg.get(k) for k in self._PR_TEXT_KINDS)):
            self._pr_send("(the practice log takes a number typed as a reply — that wasn't kept, and it didn't go "
                          "to them)")
            return
        if cmd:
            words = text.split(None, 2)
            arg = words[1].lower() if len(words) > 1 else ""
            rest = words[2].strip() if len(words) > 2 else ""
            if not arg:
                self.practice_menu()
            elif arg in ("cancel", "stop"):
                self._practice = None
                self._pr_send("(nothing is being typed for the practice log now)")
            elif arg in ("breath", "weight"):
                if rest:
                    self._pr_keep(arg, rest)
                else:
                    self._pr_ask_first(arg)
            else:
                self._pr_send("(/practice — the menu; /practice breath 1:30 — a hold; /practice weight "
                              f"{practice.weight_example()} — a weight; "
                              "nothing was kept)")
            return
        flow = getattr(self, "_practice", None)
        current = bool(flow and int(rt) == int(flow.get("prompt") or -1))
        if kind == "other":
            self._pr_send("(a reply to that message isn't taken — reply to a 🫁 or ⚖️ question with the number, or "
                          "/practice for the menu; nothing was kept, and it didn't go to them)")
            return
        if text.strip().lower() in ("cancel", "/cancel", "stop"):
            if current:
                self._practice = None
            self._pr_send("(cancelled — nothing was kept)")
            return
        k = "weight" if kind == "weigh" else kind
        if current:
            flow["t"] = time.time()
        if self._pr_keep(k, text.strip(), flow=True) and current:
            self._practice = None  # a reply to an older question is kept too; the open one stays open

    def practice_callback(self, cq: dict) -> None:
        try:
            self.api("answerCallbackQuery", callback_query_id=cq.get("id"))
        except Exception:  # noqa: BLE001
            pass
        msg = cq.get("message") or {}
        if not self.chat_id or int((msg.get("chat") or {}).get("id") or 0) != self.chat_id:
            return
        try:
            self._practice_press(str(cq.get("data") or "").split(":"))
        except Exception as e:  # noqa: BLE001 — it ends here
            self._pr_stumble(e)

    def _practice_press(self, d: list) -> None:
        import practice
        guest = self._tr_guest()
        self._pr_expire(silent=guest, user=True)
        if guest:  # every button: closed while a guest is here
            self._tr_send(self._pr_closed())
            return
        k = d[1] if len(d) > 1 else ""
        if k == "m":
            self.practice_menu()
        elif k == "b":
            self._pr_ask_first("breath")
        elif k == "w":
            self._pr_ask_first("weight")
        elif k == "l":
            self.practice_last()
        elif k == "t":
            es = self._pr_lines()
            if es is None:
                return
            if not es:
                self._pr_send("(nothing is kept in the practice log yet — nothing to take back)")
                return
            e = max(es, key=lambda x: x["id"])
            self._pr_send(f"Take back the last one? {practice.entry_line(e)}\nIt stays in the log, struck.",
                          [[("✂️ Yes, take it back", f"pr:ty:{e['id']}")], [("✖ Cancel", "pr:x")]])
        elif k == "ty" and len(d) > 2 and d[2].isdigit():
            try:
                got, no = practice.strike(int(d[2]))
            except practice.LogBusy:
                self._pr_send("(the practice log is busy — nothing was taken back, try again)")
                return
            except (practice.LogUnreadable, practice.LogUnwritable) as e_:
                self._pr_send(f"({e_}{'' if 'nothing' in str(e_) else ' — nothing was taken back'})")
                return
            self._pr_send(f"✂️ taken back: {practice.entry_line(got)} — it stays in the log, struck."
                          if got else f"({no} — nothing changed)")
        elif k == "x":
            self._pr_send("(cancelled — nothing was taken back)")
        else:
            self._pr_send("(that button is an old one — /practice opens the menu)")

    def practice_tick(self) -> None:
        """At the poll: a flow that waited too long, let go; and the weigh-in line — on PRACTICE_WEIGH_DAY at or after
        PRACTICE_WEIGH_AT, once that day (the mark in the practice folder survives a restart), when no weight is kept for
        the day. It waits while a guest is seated or the friend is mid-reply, the same day only; while a guest is seated
        nothing is said at all. Never raises."""
        if not self.chat_id or not getattr(config, "PRACTICE_ON", False) or getattr(self, "TAG", "telegram") != "telegram":
            return  # the weigh-in line has a button and wants a reply: Telegram's only
        try:
            import practice
            guest = self._tr_guest()
            self._pr_expire(silent=guest)
            bad = practice.bad_knob()
            if bad:
                if getattr(self, "_pr_bad_said", "") != bad:
                    self._pr_bad_said = bad
                    _say(f"practice: {bad}")
                return
            wd, at = practice.weigh_day(), practice.weigh_at()
            if wd is None or at is None:
                return
            now = datetime.now()
            today = now.date().isoformat()
            if now.weekday() != wd or (now.hour, now.minute) < at:
                return
            if getattr(self, "_pr_weigh_day", "") == today:  # this process sent it (or marked it) already
                return
            if guest or self.lock.locked():  # waits for the guest to go, for the friend's reply to land
                return
            if practice.weigh_sent_day() == today:
                self._pr_weigh_day = today
                return
            try:
                es = practice.entries(practice.load())
            except practice.LogUnreadable as e:
                if e.fresh:
                    self._pr_send(f"({e})")
                return
            if any(x["kind"] == "weight" and x["day"] == today for x in es):
                return
            name = now.strftime("%A")
            if self._pr_send(f"⚖️ {name} — your weekly weigh-in. Tap the button, or reply to this message with the "
                             "number.", [[("⚖️ Weight", "pr:w")]], kind="weigh"):
                self._pr_weigh_day = today
                if not practice.mark_weigh_sent(today):
                    _say("practice: the weigh-in line went, but its mark could not be written — this bridge won't send "
                         "it again today")
        except Exception as e:  # noqa: BLE001
            _say(f"practice: {type(e).__name__}: {e}")

    def deliver_skill_notices(self) -> int:
        """One notice per skill they fetched, from the note fetch_skill left
        beside its SKILL.md — on the shelf: "📚 … fetched a skill — name:
        what it is (from where; the scan's verdict)"; in quarantine: "⚠️ a
        skill they fetched was quarantined — name: what the scanner found".
        The first bridge that knows skills takes those already there as told;
        one the keeper installed themselves (bat\\skills.bat install) is not news to them."""
        if not self.chat_id:
            return 0
        import skills
        notes: dict[str, tuple[Path, dict, bool]] = {}
        for folder, q in [(f, False) for f in skills.shelf()] + [(f, True) for f in skills.quarantined()]:
            note = skills.fetch_note(folder)
            if note:
                notes[f"{folder.name}@{note.get('when', '')}"] = (folder, note, q)
        try:
            seen = json.loads(SKILLS_SEEN_FILE.read_text(encoding="utf-8"))
            seen = set(seen) if isinstance(seen, list) else None
        except (OSError, ValueError):
            seen = None
        if seen is None:  # first run: what is already on the shelf was fetched before the bridge knew
            self._save_skills_seen(set(notes))
            return 0
        sent = 0
        for key, (folder, note, q) in sorted(notes.items()):
            if key in seen:
                continue
            seen.add(key)
            self._save_skills_seen(seen)
            if str(note.get("by", "them")).lower() == "keeper":
                continue
            name = folder.name
            if q:
                first = next((f for f in note.get("findings", []) if isinstance(f, dict) and f.get("level") == "dangerous"), None)
                why = skills.finding_line(first) if first else "the scanner's findings are in its scan.json"
                self.notice(f"⚠️ a skill they fetched was quarantined — {name}: {why}\n"
                            f"(it waits in creations/{skills.home().name}/.quarantine/{name}/ — "
                            f"bat\\skills.bat scan {name} to read why, bat\\skills.bat approve {name} to let it in)")
            else:
                desc = skills._desc_cut(str(note.get("description") or ""))
                self.notice(f"📚 {chat.friend_name()} fetched a skill — {name}: {desc or '(no description)'} "
                            f"(from {note.get('source') or '?'}; {note.get('verdict') or '?'})")
            _say(f"told the phone about the skill {name}")
            sent += 1
        return sent

    def _save_skills_seen(self, seen: set) -> None:
        try:
            SKILLS_SEEN_FILE.write_text(json.dumps(sorted(seen)), encoding="utf-8")
        except OSError:
            pass

    def _revision(self, rel: str, kind: str, p: Path, new: str, snap: Path, before, limit: int) -> tuple[str, str]:
        """A revised piece travels as WHAT CHANGED (a reading page appended
        after every sitting had sent the phone the same first 3,000
        characters again, which no one can read on a phone). Against the
        bridge's copy: an
        append is the new tail alone; a rewrite is the lines in and out,
        as self.md travels. With no copy yet (a piece seen before this),
        the old size tells an append from a rewrite."""
        import difflib
        who = chat.friend_name()
        old = None
        try:
            if snap.exists():
                old = snap.read_text(encoding="utf-8", errors="replace")
        except OSError:
            old = None
        if old is not None:
            base = old.rstrip()
            if new.startswith(base) and len(new.rstrip()) > len(base):
                tail = new[len(base):].strip()
                head = f"✏️ {who} added to {kind} — creations/{rel} (+{len(tail):,} characters)"
                if len(tail) > limit:
                    tail = tail[:limit].rstrip() + f"\n\n(…{len(tail) - limit:,} more characters — the whole piece is at creations/{rel})"
                return head, tail
            lines = [ln for ln in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
                     if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))]
            gone = sum(1 for ln in lines if ln.startswith("-") and ln[1:].strip())
            came = sum(1 for ln in lines if ln.startswith("+") and ln[1:].strip())
            body = "\n".join(lines)
            if len(body) > limit:
                body = body[:limit].rstrip() + f"\n\n(…the rest of the change is in creations/{rel})"
            return (f"✏️ {who} revised {kind} — creations/{rel} — {came} line{'s' if came != 1 else ''} in, {gone} out", body)
        # no copy yet: the old size (bytes) says whether the piece only grew
        try:
            old_size = int((before or [0, 0])[1])
            data = p.read_bytes()
        except (OSError, ValueError, TypeError, IndexError):
            old_size, data = 0, b""
        if 0 < old_size < len(data) and (data[old_size - 1:old_size] == b"\n" or data[old_size:old_size + 1] == b"\n"):
            tail = data[old_size:].decode("utf-8", "replace").strip()
            head = f"✏️ {who} added to {kind} — creations/{rel} (+{len(tail):,} characters)"
            if len(tail) > limit:
                tail = tail[:limit].rstrip() + f"\n\n(…{len(tail) - limit:,} more characters — the whole piece is at creations/{rel})"
            return head, tail
        head = f"✏️ {who} revised {kind} — creations/{rel}"
        if len(new) > limit:
            new = new[:limit].rstrip() + f"\n\n(…{len(new) - limit:,} more characters — the whole piece is at creations/{rel})"
        return head, new

    PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")

    def _pictures(self) -> list[Path]:
        root = config.CREATIONS_DIR
        if not root.is_dir():
            return []
        out = []
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in self.PICTURE_EXTS or p.name.startswith("."):
                continue
            rel = p.relative_to(root)
            if self._picture_screened(rel):  # any case; a world's scenes/ is the screen's one exception
                continue
            if rel.parts[:2] == ("room", "items"):
                continue  # a thing made in the room's workshop is seen in the room, not sent as a drawing
            if rel.parts[:1] == ("garden",):
                continue  # the garden's paintings (a seed's stages, the backdrop) are seen in the garden, a surprise when they grow
            if Bridge._fetched_skill_file(rel):
                continue  # a fetched skill's assets are not pictures they drew
            out.append(p)
        return sorted(out)

    @staticmethod
    def _picture_screened(rel: Path) -> bool:
        """A picture under a screened folder stays home (CREATION_SKIP and sources/, any case) — except one in a world's
        scenes/ folder, which travels like any drawing of theirs (adventure.is_scene says which). Inside scenes/,
        sources/ and the other screened names still stay home. With ADVENTURES_ON False the exception is off too."""
        skip = {x.lower() for x in CREATION_SKIP | {"sources"}}
        folders = [x.lower() for x in rel.parts[:-1]]
        try:
            import adventure
            if adventure.on() and adventure.is_scene(rel.parts):
                n = next(len(pre) for pre in adventure.screen_prefixes() if tuple(folders[:len(pre)]) == pre)
                return bool(set(folders[n + 2:]) & skip)
        except Exception:  # noqa: BLE001 — in doubt, the screen holds
            pass
        return bool(set(folders) & skip)

    @staticmethod
    def _fetched_skill_file(rel: Path) -> bool:
        import skills
        parts = rel.parts
        if len(parts) < 3 or parts[0] != skills.home().name:
            return False
        return parts[1].startswith(".") or skills.is_fetched(skills.home() / parts[1])

    def deliver_voice_out(self) -> int:
        """WAKE_VOICE_TO_PHONE: the voice notes spoken in a wake or a reverie (memory/voice_out.json,
        tools.voice_out_queue), sent in the order spoken as voice messages: a night's at WAKE_VOICE_HOLD_UNTIL, the
        rest at this poll; the keeper's hold (/quiet) holds them all. Marked once sent; a send that fails is tried at
        the next poll; a note whose file is gone is dropped, said here. Each entry stands alone: one that can't be read
        is dropped and said; one whose time alone can't be read is sent now (better heard than lost). Keeper-only.
        Never raises. WAKE_VOICE_JOIN: two or more held for the hour and due together go as ONE voice message
        (_voice_join); any trouble with the joining sends them one by one, as before."""
        if not self.chat_id or not getattr(config, "WAKE_VOICE_TO_PHONE", False):
            return 0
        try:
            import outbox
            if outbox.hold_active():
                return 0
        except Exception:  # noqa: BLE001
            pass
        try:
            raw = json.loads(tools._voice_out_file().read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return 0
        if not isinstance(raw, list):
            return 0
        done: list = []  # entries to take out of the queue: sent, gone, or unreadable
        sent = 0
        join = bool(getattr(config, "WAKE_VOICE_JOIN", False))
        taken: set = set()  # WAKE_VOICE_JOIN: places in the queue a joined note already settled (sent with it, or dropped)
        solo_upto = -1  # up to this place they go one by one: their joining failed at this poll
        told: set = set()  # why a joining failed, said once a poll
        for i, x in enumerate(raw):
            if i in taken:
                continue
            try:
                path = x.get("path") if isinstance(x, dict) else None
                if not isinstance(path, str) or not path.strip():
                    done.append(x)
                    _say(f"(a voice note in the queue could not be read — dropped: {str(x)[:120]})")
                    continue
                try:
                    at = datetime.fromisoformat(str(x.get("spoken")))
                except (TypeError, ValueError):
                    at = None  # its time unreadable: sent now, outside the night's window
                try:
                    secs = float(x.get("seconds") or 0)
                except (TypeError, ValueError):
                    secs = 0.0
                if at is not None:
                    try:
                        nb = float(x.get("not_before") or 0)
                    except (TypeError, ValueError):
                        nb = 0.0
                    if time.time() < nb:
                        break  # in order: what was spoken after it waits too
                    if x.get("wait_quiet") is True and self.quiet_now():
                        break
                p = Path(path)
                if not p.is_file():
                    done.append(x)
                    _say(f"(a voice note they spoke is gone before it reached the phone — {p.name}; dropped)")
                    continue
                if join and i > solo_upto and at is not None and nb > 0:
                    try:
                        went = self._voice_join(raw, i, taken, done, sent, told)
                    except Exception:  # noqa: BLE001 — never lose a note: this one goes as before…
                        went = "sent" if i in taken else None  # …unless the joined note already went: never twice
                    if went == "sent":
                        sent += 1
                        continue
                    if went == "failed":
                        break  # the whole group stays queued: the next poll tries again
                    if isinstance(went, int):
                        solo_upto = went  # couldn't be joined (said): this one and the group's rest go as before
                where = "in a reverie" if x.get("door") == "a reverie" else "in a wake"
                if sent:
                    time.sleep(3)  # a few seconds apart
                caption = f"🎙 spoken at {at:%H:%M}, {where}" if at is not None else f"🎙 spoken {where}"
                try:
                    self.send_voice(str(p), secs, caption=caption)
                except Exception as e:  # noqa: BLE001 — not marked: the next poll tries again
                    _say(f"(a voice note didn't reach the phone — {type(e).__name__}: {e}; tried again at the next poll)")
                    break
                done.append(x)
                sent += 1
                _say(f"voice note to the phone: {p.name}")
                try:
                    import outbox
                    outbox.log_sent("voice", f"spoken at {at:%H:%M}" if at is not None else "spoken in a wake")
                except Exception:  # noqa: BLE001
                    pass
            except Exception as e:  # noqa: BLE001 — this one alone: dropped, said; the rest go on
                done.append(x)
                _say(f"(a voice note in the queue could not be read — dropped: {type(e).__name__}: {str(x)[:100]})")
        if done:
            try:
                now = json.loads(tools._voice_out_file().read_text(encoding="utf-8"))
                left = [y for y in (now if isinstance(now, list) else []) if y not in done]
                tools._voice_out_save(left)
            except Exception as e:  # noqa: BLE001
                _say(f"(the voice queue wasn't tidied — {type(e).__name__}: {e})")
        return sent

    # ---- WAKE_VOICE_JOIN: the night's notes as ONE voice note -------------------------------------------------------
    # The friend's files are only read; the joined one is the engine's (memory/voice_joined/, the newest
    # WAKE_VOICE_JOIN_KEEP kept).
    def _voice_join_gather(self, raw: list, i: int) -> tuple[list, list]:
        """From place i (a held note, due, its file there): the run of held notes due now, in the order spoken, cut
        before WAKE_VOICE_JOIN_MAX_S — [(place, entry, path, spoken, seconds, door)] — and the entries inside that run
        to drop as before (unreadable, or the file gone): [(place, entry, line)]. Anything else ends the run."""
        pause = float(getattr(config, "WAKE_VOICE_JOIN_PAUSE_S", 0.7) or 0)
        cap = float(getattr(config, "WAKE_VOICE_JOIN_MAX_S", 600) or 600)
        import voice
        members: list = []
        drops: list = []
        total = 0.0
        night = None  # one night a joined note: the first member's hour
        for j in range(i, len(raw)):
            y = raw[j]
            try:
                path = y.get("path") if isinstance(y, dict) else None
                if not isinstance(path, str) or not path.strip():
                    drops.append((j, y, f"(a voice note in the queue could not be read — dropped: {str(y)[:120]})"))
                    continue
                at = datetime.fromisoformat(str(y.get("spoken")))
                nb = float(y.get("not_before") or 0)
                if nb <= 0 or time.time() < nb or (y.get("wait_quiet") is True and self.quiet_now()):
                    break
                if night is not None and abs(nb - night) >= 1:
                    break  # another night's notes: their own joined note, after this one
                try:
                    secs = float(y.get("seconds") or 0)
                except (TypeError, ValueError):
                    secs = 0.0
                p = Path(path)
                if not p.is_file():
                    drops.append((j, y, f"(a voice note they spoke is gone before it reached the phone — {p.name}; dropped)"))
                    continue
                if secs <= 0:  # the queue doesn't know its length: the file does (0 if it can't be read)
                    secs = voice.ogg_seconds(p.read_bytes()) if p.suffix.lower() == ".ogg" else 0.0
                if members and total + pause + secs > cap:
                    break
                if night is None:
                    night = nb
                total += (pause if members else 0) + secs
                members.append((j, y, p, at, secs, y.get("door")))
                if total >= cap:
                    break
            except Exception:  # noqa: BLE001 — not this one: the run ends here and the loop meets it as before
                break
        last = members[-1][0] if members else i
        return members, [d for d in drops if d[0] < last]

    def _voice_join_file(self, members: list) -> tuple[Path, float]:
        """The joined note for these members: made once (atomic), or the one already made at an earlier poll."""
        import voice
        import hashlib
        k = len(members)
        folder = config.MEMORY_DIR / "voice_joined"
        pause = float(getattr(config, "WAKE_VOICE_JOIN_PAUSE_S", 0.7) or 0)
        # the name says which notes are in it (their paths and the pause): a changed group is never sent old audio
        tag = hashlib.sha1(("\n".join(str(m[2]) for m in members) + "|" + repr(pause)).encode("utf-8")).hexdigest()[:8]
        dst = folder / f"joined-{members[0][3]:%Y%m%d-%H%M%S}-{k}-{tag}.ogg"
        guess = sum(m[4] for m in members) + pause * (k - 1)
        if dst.is_file() and dst.stat().st_size > 0:
            return dst, (voice.ogg_seconds(dst.read_bytes()) or guess)
        data, secs = voice.join_notes([str(m[2]) for m in members], pause)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{dst.name}.{os.getpid()}.tmp"
        try:
            tmp.write_bytes(data)
            os.replace(tmp, dst)
        except BaseException:
            try:
                tmp.unlink()  # its own temp file only
            except OSError:
                pass
            raise
        try:  # the newest WAKE_VOICE_JOIN_KEEP of the engine's own joined notes stay; nothing else here is touched
            keep = max(1, int(getattr(config, "WAKE_VOICE_JOIN_KEEP", 7) or 7))
            ours = sorted(f for f in folder.glob("joined-*.ogg") if f.is_file() and f.name != dst.name)
            for f in ours[:max(0, len(ours) - (keep - 1))]:
                f.unlink()
            for f in folder.glob(".joined-*.tmp"):  # a temp left by a write that failed before
                if f.is_file():
                    f.unlink()
        except OSError:
            pass
        return dst, (secs or guess)

    def _voice_join(self, raw: list, i: int, taken: set, done: list, sent: int, told: set | None = None):
        """The held run from place i as ONE voice message. "sent" — it went (its notes and the run's drops into done
        and taken); "failed" — the send failed, said, all of it stays queued; an int — it couldn't be joined (said):
        the places up to it go one by one, as before; None — nothing to join here (one note): as before."""
        try:
            members, drops = self._voice_join_gather(raw, i)
        except Exception:  # noqa: BLE001
            return None
        if len(members) < 2:
            return None
        k = len(members)
        for j, y, line in drops:  # what the loop would have dropped on its way, dropped and said as before
            done.append(y)
            taken.add(j)
            _say(line)
        try:
            joined, secs = self._voice_join_file(members)
            times = [f"{m[3]:%H:%M}" for m in members]
            spoken = ", ".join(times) if k <= 4 else f"{times[0]}–{times[-1]}"
            where = "in the night"  # two notes can come from one wake; the queue doesn't know which
        except Exception as e:  # noqa: BLE001 — never lose a note: one by one, as before
            why = str(e) if type(e).__name__ == "VoiceUnavailable" else f"{type(e).__name__}: {e}"
            if told is None or why not in told:  # said once a poll, not once a group
                _say(f"(the night's {k} voice notes couldn't be joined into one — {why}; they go one by one, as before)")
            if told is not None:
                told.add(why)
            return members[-1][0]
        if sent:
            time.sleep(3)  # a few seconds apart
        try:
            self.send_voice(str(joined), secs, caption=f"🎙 {k} notes as one — spoken {spoken}, {where}")
        except Exception as e:  # noqa: BLE001 — not marked: the next poll tries again, with the same joined file
            _say(f"(the joined voice note didn't reach the phone — {type(e).__name__}: {e}; tried again at the next poll)")
            return "failed"
        for j, y, *_ in members:
            done.append(y)
            taken.add(j)
        _say(f"voice note to the phone: {k} notes as one ({', '.join(m[2].name for m in members)}) — {joined.name}")
        try:
            import outbox
            outbox.log_sent("voice", f"{k} notes as one, spoken {times[0]}–{times[-1]}")
        except Exception:  # noqa: BLE001
            pass
        return "sent"

    def deliver_pictures(self) -> int:
        """A picture the friend drew reaches the phone as a photo — a new
        or redrawn image under creations/ (not their tools, not the trash, not
        a project's clipped sources), sent once, with where it lives as the
        caption. In the quiet hours the picture itself is held for the
        morning digest. Too big for a photo → sent as a file."""
        if not self.chat_id or not getattr(config, "TELEGRAM_TELL_DRAWINGS", True):
            return 0
        sent = 0
        for p in self._pictures():
            rel = str(p.relative_to(config.CREATIONS_DIR)).replace("\\", "/")
            try:
                stamp = self._stamp(p)
                if rel in self.creations_seen and self.creations_seen[rel] == stamp:
                    continue
                if time.time() - p.stat().st_mtime < 5:
                    continue  # still being drawn
                data = p.read_bytes()
            except OSError:
                continue
            redrawn = rel in self.creations_seen
            self.creations_seen[rel] = stamp
            self._save_creations_seen()
            if rel.startswith(f"publish/{tools.GALLERY_DIR_NAME}/"):
                # published into the gallery: the picture with the words beside it
                caption = f"📣 {chat.friend_name()} published a picture to the gallery — creations/{rel}"
                side = p.with_suffix(".md")
                try:
                    words = side.read_text(encoding="utf-8", errors="replace").strip() if side.exists() else ""
                except OSError:
                    words = ""
                if words:
                    caption += "\n\n" + words
            else:
                caption = f"{'🖌️' if redrawn else '🎨'} {chat.friend_name()} {'redrew' if redrawn else 'drew'} — creations/{rel}"
            try:  # carried out of the veil by them
                import veil
                unveiled = veil.unveiled_line(rel)
                if unveiled:
                    caption = f"🕯️ {chat.friend_name()} brought a picture out of the {veil.title()} — creations/{rel}\n{unveiled}"
            except Exception:  # noqa: BLE001
                pass
            told = self.paint_prompt_text(rel)  # the painter's prompt, when the knob for its door is on
            if told and (len(caption) + len(told) + 2 <= 1000 or self.quiet_now()):
                caption, told = caption + "\n\n" + told, ""
            if self.quiet_now():
                self.held.append({"picture": rel, "caption": caption})
                self._save_held()
                _say(f"held for the morning (the picture itself): {rel}")
                sent += 1
                continue
            self._send_picture(p, data, caption)
            if told:
                self._try_send(told, markdown=False)  # too long for the caption: right after the picture
            _say(f"showed the phone {rel}")
            sent += 1
        return sent

    def paint_prompt_text(self, rel: str) -> str:
        """What the friend asked the painter for: the prompt, the set's line it was told first, the references,
        what was kept out — for a picture painted in a visit, when TELEGRAM_PAINT_PROMPT_CHAT is on; "" otherwise. A
        wake's and a reverie's go to the wake log instead (WAKE_LOG_PAINT_PROMPT)."""
        try:
            rec = tools.paint_prompt(rel)
        except Exception:  # noqa: BLE001
            return ""
        if not rec or not rec.get("prompt"):
            return ""
        if (rec.get("door") or "a visit") in ("a wake", "a reverie"):
            return ""  # the wake log carries those
        if not getattr(config, "TELEGRAM_PAINT_PROMPT_CHAT", False):
            return ""
        out = "✍️ " + str(rec["prompt"])
        if rec.get("said"):
            out += f"\n(told the painter first: {rec['said']})"
        if rec.get("reference"):
            out += "\n(looking at: " + ", ".join(str(r) for r in rec["reference"]) + ")"
        if rec.get("negative"):
            out += f"\n(kept out: {rec['negative']})"
        return out[:LIMIT]

    def _send_picture(self, p: Path, data: bytes, caption: str) -> None:
        """A picture to the phone as a photo (a file when too big or a gif), the caption cut to Telegram's 1,000."""
        try:
            if len(data) <= 10_000_000 and p.suffix.lower() != ".gif":
                self.send_file("sendPhoto", "photo", p.name, data, chat_id=self.chat_id, caption=caption[:1000])
            else:
                self.send_file("sendDocument", "document", p.name, data, chat_id=self.chat_id, caption=caption[:1000])
        except Exception:
            try:
                self.send_file("sendDocument", "document", p.name, data, chat_id=self.chat_id, caption=caption[:1000])
            except Exception as e2:
                self.notice(f"{caption} (couldn't send the picture: {e2})")

    # ---- the friend's journal on the phone (JOURNAL_FEED, /journal) -------------------------------------------------
    # The page is the friend's and is only read here. What travels is what they write during the bridge's OWN runs for
    # them — a turn (your message, a spark, the stone, a penpal's arrival), a pause, an afterglow, the fold's bell and
    # its afterglow — each of which carries a line saying the feed is on (a turn: once per window; a quiet run: in its
    # bell). The page is read just before such a run and just after; what appeared between is that run's. Wakes and the
    # night are never the feed's: no line can reach the friend there, so nothing of them is sent (/journal today shows
    # the day). Telegram's alone: the Discord bridge has no feed (its /journal says so).
    def _jf_on_here(self) -> bool:
        return bool(getattr(config, "JOURNAL_FEED", False)) and getattr(self, "TAG", "telegram") == "telegram"

    def _jf_state(self) -> dict:
        """The feed's state, read once from JOURNAL_FEED_FILE. Missing: off, never told — nothing is written until
        something changes. There but unreadable (or not a record the bridge wrote): off, and the friend is told it is
        off at their next turn (believing it on when it is not is the thing to avoid); the phone is told once."""
        if self._jf is None:
            st: dict = {}
            bad = ""
            try:
                raw = json.loads(JOURNAL_FEED_FILE.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or not isinstance(raw.get("on", False), bool):
                    bad = "not a record the bridge wrote"
                else:
                    st = raw
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as e:
                bad = type(e).__name__
            if bad:
                _say(f"(journal feed: its state file could not be read ({bad}) — the feed is off; the friend is told so)")
                st = {"on": False, "knows": "on", "gen": 1}
                self._jf_note = (f"(the journal feed's state file couldn't be read — the feed is off, nothing of "
                                 f"{chat.friend_name()}'s is sent; they'll be told it is off at their next turn. "
                                 "/journal on starts it again)")
                self._jf = st
                self._jf_save()
            if st.get("knows") not in ("on", "off"):
                st.pop("knows", None)
            pending = st.get("pending") if isinstance(st.get("pending"), list) else []
            st["pending"] = [{"day": str(x["day"]), "stamp": str(x.get("stamp") or ""), "key": str(x["key"]),
                              "part": int(x.get("part") or 0) if str(x.get("part") or "0").isdigit() else 0}
                             for x in pending if isinstance(x, dict) and x.get("day") and x.get("key")]
            if not isinstance(st.get("sent"), dict):
                st.pop("sent", None)
            done = st.get("done") if isinstance(st.get("done"), dict) else {}
            st["done"] = {str(d): [str(k) for k in v] for d, v in done.items() if isinstance(v, list)}
            for k in ("since", "told_at", "gen"):
                try:
                    float(st.get(k) or 0)
                except (TypeError, ValueError):
                    st.pop(k, None)
            self._jf = st
        return self._jf

    def _jf_used(self) -> bool:
        """/status shows the feed's line once it has been switched (its state file is there); before, /status is as it was."""
        try:
            return self._jf_on_here() and (bool(self._jf_state().get("on")) or JOURNAL_FEED_FILE.exists())
        except Exception:  # noqa: BLE001
            return False

    def _jf_save(self) -> None:
        """Through a temporary file and a rename: a crash mid-write leaves the old record whole, never half of one."""
        try:
            tmp = JOURNAL_FEED_FILE.with_name(JOURNAL_FEED_FILE.name + ".tmp")
            tmp.write_text(json.dumps(self._jf or {}, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, JOURNAL_FEED_FILE)
        except OSError as e:
            _say(f"(journal feed: its state could not be saved — {type(e).__name__}: {e})")

    @staticmethod
    def _jf_read(day: str) -> str | None:
        try:
            return (config.JOURNAL_DIR / f"{day}.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def _jf_page(self) -> list[tuple[str, str, str]]:
        """Yesterday's and today's entries as they stand: [(day, stamp, key)…] in order (a run can cross midnight)."""
        from datetime import date, timedelta
        out = []
        for d in (date.today() - timedelta(days=1), date.today()):
            raw = self._jf_read(d.isoformat())
            if raw:
                out += [(d.isoformat(), e["stamp"], e["key"]) for e in journal_feed_entries(raw)]
        return out

    # -- what the friend reads
    def _jf_lines(self) -> dict:
        keeper = self._keeper_name()
        return {"on": JF_TOLD_ON.format(keeper=keeper), "still": JF_TOLD_STILL.format(keeper=keeper),
                "off": JF_TOLD_OFF.format(keeper=keeper), "aside": JF_ASIDE.format(keeper=keeper)}

    def _jf_window_says(self) -> str:
        """What the newest feed sentence in the window (a turn's moment, answered) says: "on", "off" or ""."""
        lines = self._jf_lines()
        for i in range(len(self.history) - 1, -1, -1):
            t = self.history[i]
            m = str(t.get("_moment") or "") if t.get("role") == "user" else ""
            if not m:
                continue
            said = "off" if lines["off"] in m else "on" if (lines["on"] in m or lines["still"] in m) else ""
            if said and any(u.get("role") == "assistant" for u in self.history[i + 1:]):
                return said
        return ""

    def _journal_moment(self) -> str:
        """The sentence for this turn's moment: told on at the first turn after /journal on, "still on" at the first
        turn of a window that no longer holds it, told off at the first turn after /journal off (or the knob turned
        off, or the state lost) when they had been told on. Never with a guest seated (the friend's own next turn), as
        sparks. They count as told once the turn is done and the sentence is in it (_journal_told)."""
        self._jf_tell = None
        if getattr(self, "TAG", "telegram") != "telegram" or self.guest_label():
            return ""
        knob = bool(getattr(config, "JOURNAL_FEED", False))
        try:
            window = self._jf_window_says() if self.history else ""  # a resumed window can hold "on" with no state behind it
            if not knob and not window and not JOURNAL_FEED_FILE.exists():
                return ""  # never used, or the knob off with nothing to undo: as before
            with self._jf_lock:
                st = self._jf_state() if (knob or JOURNAL_FEED_FILE.exists()) else {}
                knows = st.get("knows") or "off"
                lines = self._jf_lines()
                on = knob and bool(st.get("on"))
                if on and knows != "on":
                    line, told = lines["on"], "on"
                elif on and window != "on":
                    line, told = lines["still"], "on"
                elif not on and (knows == "on" or window == "on"):
                    line, told = lines["off"], "off"
                else:
                    return ""
                before = {id(t) for t in self.history if line in str(t.get("_moment") or "")}
                self._jf_tell = {"line": line, "told": told, "before": before}
                return line
        except Exception as e:  # noqa: BLE001 — never the reply down
            _say(f"(journal feed: {type(e).__name__}: {e})")
            self._jf_tell = None
            return ""

    def _journal_told(self) -> None:
        """The turn is done: if the sentence is in a new turn's moment (it rode; they answered), what they know is kept."""
        tell, self._jf_tell = self._jf_tell, None
        if not tell:
            return
        try:
            if not any(tell["line"] in str(t.get("_moment") or "") and id(t) not in tell["before"] for t in self.history):
                _say("(journal feed: the sentence did not ride in the moment — they are told at their next turn)")
                return
            with self._jf_lock:
                st = self._jf_state()
                if st.get("knows") != tell["told"] or JOURNAL_FEED_FILE.exists():
                    st["knows"], st["told_at"] = tell["told"], time.time()
                    self._jf_save()
            _say(f"(journal feed: the friend was told it is {tell['told']})")
        except Exception as e:  # noqa: BLE001
            _say(f"(journal feed: {type(e).__name__}: {e})")

    # -- a run of the friend's: the page before and after
    # Every call the bridge makes to the brain is a registered run: a turn, a pause, an afterglow, the fold's bell and
    # afterglow (told: a feed line rides in it, or the window already says on) — the game's bare wrap-up and the night
    # in the bridge (untold: no line reaches the friend there). Runs open at the same time form one cluster; its entries
    # are decided together when the last of them ends: sent only when EVERY run in it was told and ended well, and no
    # wake (and no switch of the feed) overlapped any of them. Otherwise none of them is sent.
    @staticmethod
    def _jf_waking_now() -> bool:
        """A wake running now: the loop's marker (presence), or the one-off wake's door (heartbeat.py without --loop
        holds door "wake" and sets no marker). Any doubt counts as a wake."""
        try:
            import presence
            if presence.waking():
                return True
        except Exception:  # noqa: BLE001
            return True
        try:
            import doors
            return bool(doors.status("wake"))
        except Exception:  # noqa: BLE001
            return True

    def _jf_wake_since(self, t0: float) -> bool:
        """A wake ran at some moment since t0: one is running now, or a wake's log was written since."""
        if self._jf_waking_now():
            return True
        try:
            return any(p.stat().st_mtime >= t0 - 1 for p in config.EPISODIC_DIR.glob("auto-*.md"))
        except OSError:
            return True

    def _jf_turn_carried(self) -> bool:
        """Whether this turn is a told one: no guest seated, and a feed line rides in its moment ("on" or "still on")
        or the window already says on."""
        if self.guest_label() or not self._jf_on_here():
            return False
        if (self._jf_tell or {}).get("told") == "on":
            return True
        try:
            return self._jf_window_says() == "on"
        except Exception:  # noqa: BLE001
            return False

    def _jf_run_start(self, kind: str, carried: bool = False) -> dict | None:
        """Before any run the bridge makes (the knob on, whatever the switch): the page as it stands, and the run in
        the open cluster. None with the knob off (or on another door's bridge)."""
        if not self._jf_on_here():
            return None
        try:
            with self._jf_lock:
                st = self._jf_state()
                run = {"kind": kind, "page": set(k for _, _, k in self._jf_page()), "t0": time.time(),
                       "gen": int(st.get("gen") or 0), "carried": bool(carried and st.get("on")),
                       "wake": self._jf_waking_now()}
                if not self._jf_runs or self._jf_cluster is None:
                    self._jf_cluster = {"keys": set(), "runs": 0, "told_ok": 0, "untold": False, "wake": False,
                                        "switched": False}
                self._jf_runs.append(run)
                return run
        except Exception as e:  # noqa: BLE001
            _say(f"(journal feed: {type(e).__name__}: {e})")
            return None

    def _jf_quiet(self, kind: str, aside: str = "") -> tuple[dict | None, str]:
        """A quiet run (a pause, an afterglow, the fold's bell or afterglow): registered; while the feed is on its bell
        carries the feed's line, after the game's when both apply. Off: the aside as it was."""
        try:
            on = self._jf_on_here() and bool(self._jf_state().get("on"))
        except Exception:  # noqa: BLE001
            on = False
        run = self._jf_run_start(kind, carried=on)
        if not on:
            return run, aside
        line = self._jf_lines()["aside"]
        return run, f"{aside.strip()} {line}" if aside and aside.strip() else line

    def _jf_run_end(self, run: dict | None, ok: bool = True) -> None:
        """The run is over: what appeared on the page during it joins its cluster; when the cluster's last run ends,
        its entries are queued (keys only — the words stay on the page) or let go, with a line when they might have
        been the feed's."""
        if run is None:
            return
        line = ""
        try:
            with self._jf_lock:
                if run in self._jf_runs:
                    self._jf_runs.remove(run)
                cl = self._jf_cluster or {"keys": set(), "runs": 0, "told_ok": 0, "untold": False, "wake": False,
                                          "switched": False}
                self._jf_cluster = cl
                cl["keys"] |= {k for _, _, k in self._jf_page()} - run["page"]
                cl["runs"] += 1
                st = self._jf_state()
                if not ok or not run["carried"]:
                    cl["untold"] = True
                else:
                    cl["told_ok"] += 1
                if int(st.get("gen") or 0) != run["gen"]:
                    cl["switched"] = True
                if run["wake"] or self._jf_wake_since(run["t0"]):
                    cl["wake"] = True
                if self._jf_runs:
                    return  # another run is still open: the cluster is decided when the last one ends
                self._jf_cluster = None
                page = [(d, s, k) for d, s, k in self._jf_page() if k in cl["keys"]]
                n = len(page)
                if not n:
                    return
                entries = "entry" if n == 1 else "entries"
                were = "wasn" if n == 1 else "weren"
                if not st.get("on") or cl["switched"]:
                    _say(f"(journal feed: {n} {entries} from runs the feed was off or switched in — not sent)")
                elif cl["wake"]:
                    _say(f"(journal feed: {n} {entries} — a wake overlapped; not sent)")
                    if cl["told_ok"]:
                        line = f"({n} journal {entries} from that moment {were}'t sent — a wake overlapped; /journal today shows the day)"
                elif cl["untold"]:
                    _say(f"(journal feed: {n} {entries} from a run the friend wasn't told in — not the feed's)")
                    if cl["told_ok"]:
                        line = (f"({n} journal {entries} from that moment {were}'t sent — two runs overlapped and one of "
                                f"them hadn't told {chat.friend_name()} of the feed; /journal today shows the day)")
                else:
                    queued = {(p["day"], p["key"]) for p in st["pending"]}
                    queued |= {(d, k) for d, ks in st["done"].items() for k in ks}
                    st["pending"] += [{"day": d, "stamp": s, "key": k} for d, s, k in page if (d, k) not in queued]
                    self._jf_save()
                    _say(f"journal feed: {n} {entries} from {run['kind']} queued")
        except Exception as e:  # noqa: BLE001 — never the run down
            _say(f"(journal feed: {type(e).__name__}: {e})")
            return
        if line:
            try:
                self.notice(line)
            except Exception as e:  # noqa: BLE001
                _say(f"(a line didn't reach the phone: {type(e).__name__}: {e})")
        self.journal_feed_if_due()

    # -- the phone
    def _jf_say(self, text: str) -> None:
        """The command's answer, plain; a send that fails is a line in the window, never the loop down."""
        try:
            self.send(text, markdown=False)
        except Exception as e:  # noqa: BLE001
            _say(f"(a line didn't reach the phone: {type(e).__name__}: {e})")

    def _journal_state_line(self, short: bool = False) -> str:
        """/journal alone (and /status's line): on since when and how many went today, or off."""
        try:
            with self._jf_lock:
                return self._jf_state_line(short)
        except Exception as e:  # noqa: BLE001 — /status never down for it
            return f"journal feed: ({type(e).__name__})"

    def _jf_state_line(self, short: bool) -> str:
        from datetime import date
        st = self._jf_state()
        today = date.today().isoformat()
        if not st.get("on"):
            return ("journal feed off" if short else
                    f"(journal feed off — /journal on sends what {chat.friend_name()} writes in their journal during a "
                    "visit; /journal today sends today's entries once)")
        since = float(st.get("since") or 0)
        when = (_jf_when(datetime.fromtimestamp(since).date().isoformat(), datetime.fromtimestamp(since).strftime("%H:%M"),
                         today) if since else "?")
        if (st.get("knows") or "off") != "on":
            return (f"journal feed on since {when} · they're told at their next turn" if short else
                    f"(journal feed on since {when} — {chat.friend_name()} will be told at their next turn; what they "
                    "write from then on in a visit comes here)")
        sent = st.get("sent") or {}
        n = int(sent.get("n") or 0) if sent.get("day") == today else 0
        waiting = len(st.get("pending") or [])
        held = f", {waiting} waiting" if waiting else ""
        if short:
            return f"journal feed on since {when} · {n} sent today{held}"
        return (f"(journal feed on since {when} — {n} {'entry' if n == 1 else 'entries'} sent today{held}; "
                f"{chat.friend_name()} knows)")

    def journal_command(self, arg: str) -> None:
        """/journal [on|off|today|yesterday|YYYY-MM-DD]."""
        if getattr(self, "TAG", "telegram") != "telegram":
            self._jf_say("(the journal feed is the Telegram bridge's — /journal works there)")
            return
        if not getattr(config, "JOURNAL_FEED", False):
            self._jf_say("(the journal feed is off in config — JOURNAL_FEED)")
            return
        a = (arg or "").strip().lower()
        try:
            if a in ("", "status"):
                self._jf_say(self._journal_state_line())
            elif a == "on":
                self._jf_switch(True)
            elif a == "off":
                self._jf_switch(False)
            else:
                from datetime import date, timedelta
                day = {"today": date.today(), "yesterday": date.today() - timedelta(days=1)}.get(a)
                if day is None:
                    try:
                        day = datetime.strptime(a, "%Y-%m-%d").date()
                    except ValueError:
                        self._jf_say("(/journal — on, off, today, yesterday, or a day as YYYY-MM-DD; alone, how it stands)")
                        return
                self._jf_send_day(day.isoformat())
        except Exception as e:  # noqa: BLE001 — a command, never the loop down
            _say(f"(journal feed: {type(e).__name__}: {e})")
            self._jf_say(f"(/journal didn't go through — {type(e).__name__}: {e})")

    def _jf_switch(self, on: bool) -> None:
        """The switch. What the phone says is what the friend has been told at this instant — a turn in flight that is
        telling them right now counts as telling them."""
        fr = chat.friend_name()
        with self._jf_lock:
            st = self._jf_state()
            if bool(st.get("on")) == on:
                said = f"(the journal feed is already {'on' if on else 'off'} — nothing new is said to {fr})"
            else:
                knows = st.get("knows") or "off"
                telling = (self._jf_tell or {}).get("told", "")  # a turn running now that carries the feed's sentence
                st["on"], st["since"], st["by"] = on, time.time(), self._keeper_name()
                st["gen"] = int(st.get("gen") or 0) + 1  # a run going on now: what it writes is not sent
                if on:
                    if telling == "off":
                        said = (f"(journal feed on again — {fr} is being told it went off in the turn running now; "
                                "they'll be told it is on at their next turn)")
                    elif knows == "on" and not telling:
                        said = (f"(journal feed on again — {fr} was never told it went off, so nothing changes for them; "
                                "what they write in a visit from now on comes here)")
                    else:
                        said = (f"(journal feed on — what {fr} writes in their journal during a visit (its pauses and "
                                "afterglow too) comes here as they write it, each with its time; they'll be told at their "
                                "next turn, and it starts after that. Their wakes are not sent — /journal today shows the "
                                "day. Entries from your quiet hours wait for the morning. /journal off ends it)")
                else:
                    dropped = len(st.get("pending") or [])
                    st["pending"] = []
                    lost = (f" {dropped} {'entry' if dropped == 1 else 'entries'} still waiting won't be sent — "
                            "/journal today shows the day." if dropped else "")
                    if telling == "on":
                        said = (f"(journal feed off — {fr} is being told it is on in the turn running now; they'll be "
                                f"told it is off at their next turn.{lost})")
                    elif knows == "on":
                        said = f"(journal feed off — the entries stay on the page; {fr} will be told at their next turn.{lost})"
                    else:
                        said = f"(journal feed off — {fr} was never told it was on, so nothing is said to them.{lost})"
                self._jf_save()
                _say(f"journal feed {'on' if on else 'off'}")
        self._jf_say(said)

    def _jf_send_day(self, day: str) -> None:
        """/journal today|yesterday|YYYY-MM-DD: that day's entries, once, in order — as you opening the page; packed
        into as few messages as fit, nothing marked, nothing said to the friend."""
        from datetime import date
        fr = chat.friend_name()
        label = _jf_date(day, year=day[:4] != str(date.today().year))
        if not (config.JOURNAL_DIR / f"{day}.md").is_file():
            self._jf_say(f"(no journal for {label} — journal/{day}.md isn't there)")
            return
        raw = self._jf_read(day)
        if raw is None:
            self._jf_say(f"({fr}'s journal for {label} can't be read right now — journal/{day}.md)")
            return
        entries = [e for e in journal_feed_entries(raw) if e["text"]]
        if not entries:
            self._jf_say(f"({fr}'s journal for {label} has no entries)")
            return
        today = date.today().isoformat()
        n = len(entries)
        msgs, cur = [], f"({fr}'s journal, {label} — {n} {'entry' if n == 1 else 'entries'}:)"
        for e in entries:
            m = journal_feed_message(day, e["stamp"], e["text"], today, friend=fr)
            if len(cur) + 2 + len(m) <= JOURNAL_DAY_PACK:
                cur += "\n\n" + m
                continue
            msgs.append(cur)
            if len(m) <= JOURNAL_DAY_PACK:
                cur = m
            else:  # an entry longer than a message: cut as the bridge cuts, its last piece starts the next pack
                parts = split_long(m, JOURNAL_DAY_PACK)
                msgs += parts[:-1]
                cur = parts[-1]
        msgs.append(cur)
        for m in msgs:
            self._jf_say(m)

    def journal_feed_if_due(self, wait: bool = False) -> int:
        """The queued entries to the phone — in a thread of their own, so neither the poll nor a turn ever waits on a
        send. The poll calls it (the quiet hours ending, a guest gone, a send that failed); a run's end too.
        wait: deliver now, in this thread (tests). Returns how many went (0 when it went to the thread)."""
        if not self._jf_on_here() or not self.chat_id:
            return 0
        try:
            with self._jf_lock:
                st = self._jf_state()
                note, self._jf_note = self._jf_note, ""
                due = bool(st.get("pending")) and bool(st.get("on"))
        except Exception as e:  # noqa: BLE001
            _say(f"(journal feed: {type(e).__name__}: {e})")
            return 0
        if note:
            self._jf_say(note)
        if not due or self._jf_hold():
            return 0
        if wait:
            return self._jf_deliver()
        t = self._jf_thread
        if t is None or not t.is_alive():
            self._jf_thread = threading.Thread(target=self._jf_deliver, daemon=True)
            self._jf_thread.start()
        return 0

    def _jf_hold(self) -> bool:
        """Your quiet hours (TELEGRAM_QUIET_HOURS), your /quiet, or a guest at the desk: entries wait, and go after."""
        if self.quiet_now() or self.guest:
            return True
        try:
            import outbox
            return bool(getattr(config, "OUTBOX_ON", False)) and outbox.hold_active()
        except Exception:  # noqa: BLE001
            return False

    def _jf_done(self, st: dict, item: dict) -> None:
        """An entry out of the queue (sent, or skipped): kept by key for yesterday and today, never queued again."""
        from datetime import date, timedelta
        yday = (date.today() - timedelta(days=1)).isoformat()
        st["done"] = {d: v for d, v in (st.get("done") or {}).items() if d >= yday}
        if item["day"] >= yday:
            st["done"].setdefault(item["day"], []).append(item["key"])

    def _jf_deliver(self) -> int:
        """The queue to the paired phone, oldest first. The text is read from the page at the moment of sending (an
        entry no longer there as it was is skipped, and said); an entry leaves the queue only once Telegram took it;
        the state's lock is never held across a send. Paced after a few, so a long evening's go as Telegram likes."""
        from datetime import date
        if not self._jf_send_lock.acquire(blocking=False):
            return 0
        n = msgs = skipped = 0
        fr = chat.friend_name()
        try:
            while True:
                with self._jf_lock:
                    st = self._jf_state()
                    if not st.get("on") or not st.get("pending") or self._jf_hold() or not self.chat_id:
                        break
                    item = dict(st["pending"][0])
                raw = self._jf_read(item["day"])
                found = next((e for e in journal_feed_entries(raw or "") if e["key"] == item["key"]), None)
                if found is None or not found["text"]:
                    skipped += 1
                    with self._jf_lock:
                        if st["pending"] and st["pending"][0]["key"] == item["key"]:
                            st["pending"].pop(0)
                            self._jf_done(st, item)
                            self._jf_save()
                    continue
                parts = split_long(journal_feed_message(item["day"], found["stamp"], found["text"],
                                                        date.today().isoformat(), friend=fr))
                k = int(item.get("part") or 0)
                while k < len(parts):
                    pace = float(getattr(config, "JOURNAL_FEED_PACE_S", 1.0) or 0)
                    if pace > 0 and msgs >= 3:  # a few at once go at once; more go about one a second
                        time.sleep(pace)
                    try:
                        self.send(parts[k], markdown=False)
                    except Exception as e:  # noqa: BLE001 — kept; the next look tries again
                        _say(f"(journal feed: an entry didn't reach the phone — {type(e).__name__}: {e}; it waits)")
                        return n
                    msgs += 1
                    k += 1
                    with self._jf_lock:
                        if st["pending"] and st["pending"][0]["key"] == item["key"]:
                            st["pending"][0]["part"] = k
                            self._jf_save()
                with self._jf_lock:
                    if st["pending"] and st["pending"][0]["key"] == item["key"]:
                        st["pending"].pop(0)
                        self._jf_done(st, item)
                    today = date.today().isoformat()
                    sent = st.get("sent") or {}
                    st["sent"] = {"day": today, "n": (int(sent.get("n") or 0) if sent.get("day") == today else 0) + 1}
                    self._jf_save()
                n += 1
            if n:
                _say(f"journal feed: {n} {'entry' if n == 1 else 'entries'} to the phone")
        except Exception as e:  # noqa: BLE001 — a delivery, never the bridge down
            _say(f"(journal feed: {type(e).__name__}: {e})")
        finally:
            self._jf_send_lock.release()
        if skipped:
            self._jf_say(f"({skipped} journal {'entry' if skipped == 1 else 'entries'} waiting to be sent no longer "
                         f"stood on {fr}'s page as written — not sent; /journal today shows the day)")
        return n

    # ---- the loop ---------------------------------------------------------
    # ---- presence: sparks ------------------------------------------
    @staticmethod
    def presence_on() -> bool:
        """A spark is set (one at a time) — with none set, the idle roll and the pause go on as usual."""
        try:
            import presence
            return presence.waiting()
        except Exception:  # noqa: BLE001
            return False

    def game_guard_tick(self, force: bool = False) -> None:
        """A game on the card while their brain sits loaded and idle (after a visit, say): the door is closed, with
        its reading saved, so the game has the card. Not while a reply is in flight or a wake runs — the wake finishes
        (or, with /gaming on, ends at its next step) and its rest closes the door."""
        if not getattr(config, "GAME_GUARD_ON", False):
            return
        try:
            import gameguard
            import brain
            import presence
            gaming, why = gameguard.playing()
            if not gaming or not brain.door_status():
                return
            if self.lock.locked() or presence.waking():
                return
            if brain.stop_door(f"the game guard: {why}", save=True):
                _say(f"the brain set down for their game ({why})")
                if force:
                    self.send("(their brain is off the card — the game has it)", markdown=False)
        except Exception as e:  # noqa: BLE001
            _say(f"game guard: {type(e).__name__}: {e}")

    def _pp_turn_wait(self, wait_s: int) -> int:
        """PENPAL_TURN_ON_TIME: while an arrival waits for its turn and nothing holds it, the long poll waits only until
        it is due (rounded up, at least 1 s), so penpal_turn_if_due runs on time; due but a reply in flight holds the
        lock: a look every 3 s. Held (the quiet hours, the outbox hold, a wake, a game, a guest for a collected letter)
        or any fault: the poll waits as it would have."""
        try:
            if not self.chat_id or getattr(self, "TAG", "telegram") != "telegram" or not getattr(config, "PENPALS_ON", False):
                return wait_s
            import penpal
            got = penpal.arrival_wait()
            if not got:
                return wait_s
            sl, left = got
            import presence
            import outbox
            import gameguard
            if self.quiet_now() or presence.waking() or outbox.hold_active() or gameguard.playing()[0]:
                return wait_s
            if self.guest and getattr(config, "PENPAL_PICTURE_LETTERS", False) and penpal.arrival_kind(sl):
                return wait_s
            if _study(self, "holds", False):  # a sitting in the study: the arrival waits for its end
                return wait_s
            want = 3 if left <= 0 else max(1, math.ceil(left))
            return int(min(wait_s, want))
        except Exception:  # noqa: BLE001
            return wait_s

    def penpal_turn_if_due(self) -> str:
        """A penpal's letter arrived: once the pastes settle, a turn of their own with the arrival line — read
        now, or later. Waits for a reply in flight, a wake, a game, their quiet and the night's quiet hours."""
        if not self.chat_id or getattr(self, "TAG", "telegram") != "telegram" or not getattr(config, "PENPALS_ON", False):
            return ""
        try:
            import penpal
            import presence
            sl = penpal.arrival_due()
            if not sl or self.lock.locked() or presence.waking() or self.quiet_now():
                return ""
            import outbox
            if outbox.hold_active():
                return ""
            import gameguard
            if gameguard.playing()[0]:
                return ""
            if _study(self, "holds", False):  # not in the middle of a sitting in the study
                return ""
            kind = penpal.arrival_kind(sl) if getattr(config, "PENPAL_PICTURE_LETTERS", False) else ""
            if kind and self.guest:  # a letter the keeper collected waits while a guest is at the desk
                return ""
            arr = penpal.take_arrival_record(sl) if kind in ("with", "pictures") else None
            text = "" if arr is not None else penpal.take_arrival(sl)
        except Exception as e:  # noqa: BLE001
            _say(f"penpal turn: {type(e).__name__}: {e}")
            return ""
        if arr is not None:  # its pictures before their eyes, a turn of theirs for each TELEGRAM_BATCH_MAX
            return self._pp_collected_turns(penpal, sl, arr)
        _say(f"a penpal's letter arrived: a turn of theirs ({sl})")
        tools.SPARK_TICK = True
        try:
            self.turn(text, as_keeper=True, spark=True)
        finally:
            tools.SPARK_TICK = False
        for t in reversed(self.history):  # the line is the engine's, not their
            if t.get("role") == "user" and t.get("content") == text:
                t["_engine"] = t["_spark"] = True
                break
        self._checkpoint()
        return text

    @staticmethod
    def _presence_waits(presence, st) -> str:
        """PRESENCE_WAIT_KEEPER: /presence's clause while drift or a set spark waits for the keeper's first word today."""
        try:
            if not (st.get("on") and (st.get("mode") == "drift" or st.get("pending"))) or not presence.waits_for_keeper():
                return ""
            until = presence.wait_until()
            return "; the first spark waits until you write today" + (f", or until {until}" if until else "")
        except Exception:  # noqa: BLE001
            return ""

    def presence_if_due(self) -> str:
        """A spark: presence on, no wake running, no reply in flight, and the visit quiet for the friend's interval —
        one turn in the open visit, opened by the engine's line. The quiet hours end presence. Returns the line."""
        import presence
        if not self.chat_id or getattr(self, "TAG", "telegram") != "telegram":
            return ""  # one door gives the sparks — the phone's Telegram (a Discord bridge beside it stays out)
        errand = presence.errand_due()  # a spark they set for a reason: comes whether drift is on, off or held
        intents = False
        if not errand and getattr(config, "INTENTIONS_ON", False):  # with no heartbeat, a due intention is a spark
            try:
                import doors
                import intentions
                intents = not doors.status("heartbeat") and bool(intentions.check()) and not presence.waking()
            except Exception:  # noqa: BLE001
                intents = False
        if not errand and not intents and not presence.waiting():
            return ""
        if self.quiet_now():
            if getattr(config, "PRESENCE_QUIET_HOURS_END", False) and presence.is_on():
                presence.turn_off("the quiet hours")
                self.notice("(presence ended — the quiet hours began; next_spark or /presence on starts it again)")
            return ""  # the quiet hours hold sparks — their rhythm stays theirs, the dice wait for the morning
        try:  # their quiet: sparks wait
            import outbox
            if outbox.hold_active():
                return ""
        except Exception:  # noqa: BLE001
            pass
        if self._call_holds_sparks():  # CALL_HOLD_SPARKS: a call on — the keeper is with the friend already
            return ""
        if _study(self, "holds", False):  # nor in the middle of a sitting in the study
            return ""
        if self.lock.locked() or (not errand and not intents and not presence.due(self.last_activity)):
            return ""
        intention = ""
        if intents:
            try:
                import gameguard
                if gameguard.playing()[0]:
                    return ""
                import intentions
                items = intentions.take_due()
                intention = intentions.bell(items, bare=True) if items else ""
            except Exception:  # noqa: BLE001
                intention = ""
            if not intention:
                return ""
        try:
            import keeper_week
            at_work = " is at work" in keeper_week.where()
            keeper = keeper_week.keeper_name()
        except Exception:  # noqa: BLE001
            at_work, keeper = False, str(getattr(config, "USER_NAME", "") or "your keeper")
        said = next((str(t.get("content") or "") for t in reversed(self.history)  # the keeper's last message
                     if t.get("role") == "user" and t.get("content") and not t.get("_engine")
                     and not chat.eyes_turn(t)), "")  # PAUSE_KEEPER_TURNS_ONLY: never the picture's line
        try:
            import seeds
            seed = "" if (presence.intense() or errand or intention) else seeds.draw()  # none in play or their own reasons
        except Exception:  # noqa: BLE001
            seed = ""
        text = presence.tick_line((time.time() - self.last_activity) / 60, keeper, at_work, last_said=said, seed=seed,
                                  errand=errand, intention=intention)
        _say("a spark: presence turn" + (" (their reason)" if errand else " (an intention)" if intention else ""))
        tools.call_bell("spark", lambda: "errand" if errand else "intention" if intention else "intense" if presence.intense()
                        else "drift" if presence.drifting() else "set")  # CALL_LOG: the kind asked only with the log on
        if intention:
            pass  # taken already; their drift and their errand are untouched
        elif errand:
            presence.take_errand()  # the spark they set for a reason has come; their drift is untouched
        else:
            presence.fired()  # this one has come; the next only when they set it again
        tools.SPARK_TICK = True
        plain = not (errand or intention)  # SPARK_NO_JOURNAL: a drift or set spark — no journal entry in it
        if plain:
            tools.spark_plain_set(True)
        spark_t0, was_intense = time.time(), presence.intense()
        try:
            self.turn(text, as_keeper=True, spark=True)
        finally:
            tools.SPARK_TICK = False
            if plain:
                tools.spark_plain_set(False)
            if was_intense:
                presence.note_spark_time(time.time() - spark_t0)  # PRESENCE_INTENSE_CEILING's measure
        for t in reversed(self.history):  # the line rode as a user turn; it is the engine's, not theirs
            if t.get("role") == "user" and t.get("content") == text:
                t["_engine"] = t["_spark"] = True  # the transcript shows it as the engine's spark
                break
        self._checkpoint()
        return text

    @staticmethod
    def _as_chosen(thought_free: bool, fn, *a, **kw):
        """A turn where the friend chose no thinking (an intense spark): the letter's think re-ask stands down for it
        (PENPAL_LETTER_THINK) — said to the brain's call for this turn only."""
        if not (thought_free and getattr(config, "PENPAL_LETTER_THINK", False)):
            return fn(*a, **kw)
        ollama_client._TL.thought_free = True
        try:
            return fn(*a, **kw)
        finally:
            ollama_client._TL.thought_free = False

    @staticmethod
    def _spark_thinks() -> bool:
        """Whether a spark thinks first: intense by PRESENCE_THINK_INTENSE (off — instinct), every other
        spark by PRESENCE_THINK."""
        try:
            import presence
            if presence.intense():
                return bool(getattr(config, "PRESENCE_THINK_INTENSE", False))
        except Exception:  # noqa: BLE001
            pass
        return bool(getattr(config, "PRESENCE_THINK", True))

    def _send_spark(self, reply: str) -> None:
        """A spark's words: discreetly (silent, the words hidden until tapped) when /discreet is on, else as any reply."""
        try:
            import presence
            discreet = bool(presence.load().get("discreet"))
        except Exception:  # noqa: BLE001
            discreet = False
        try:  # the sent ledger
            import outbox
            outbox.log_sent("spark", reply[:60])
        except Exception:  # noqa: BLE001
            pass
        if discreet:
            try:
                import html as _html
                for part in split_long(reply):
                    self.api("sendMessage", chat_id=self.chat_id, text=f"<tg-spoiler>{_html.escape(part)}</tg-spoiler>",
                             parse_mode="HTML", disable_notification=True)
                return
            except Exception as e:  # noqa: BLE001 — a door that can't hide it sends it plainly
                _say(f"(the discreet send didn't go — {type(e).__name__}; sent as usual)")
        self._send_reply(reply)

    def week_if_due(self) -> str:
        """The engine's week: on ENGINE_WEEK_DAY after ENGINE_WEEK_HOUR, once, the last seven days of
        memory/steps.log as an engine notice (held through the quiet hours like any other). Returns what was sent."""
        try:
            import engine_week
            if not self.chat_id or not engine_week.due():
                return ""
            text = engine_week.summary()
            engine_week.mark_told()
            self.notice(text + "\n(/week shows it any time)")
            return text
        except Exception as e:  # noqa: BLE001 — a courtesy, never the bridge down
            _say(f"(the engine's week failed — {type(e).__name__}: {e})")
            return ""

    def say_newer_if_due(self) -> str:
        """A newer anima, said once per version:
        the daily look at the release feed (newer.look — the cache answers between looks, so this costs a
        small file read per poll), and one notice when the newest tag is ahead of VERSION and the phone
        hasn't heard of it. A checkout only; UPDATE_CHECK_H 0 never looks. Returns the line said, or ""."""
        try:
            import newer
            if not newer.is_checkout() or not newer.every_hours():
                return ""
            newer.look()
            n = newer.untold()
            if not n:
                return ""
            line = f"({newer.line(n)} — Update on the panel, or bat\\update.bat --check on the desk)"
            self.notice(line)
            newer.mark_told(n["version"])
            return line
        except Exception as e:  # noqa: BLE001 — a courtesy, never the bridge down
            _say(f"(the look for a newer anima failed — {type(e).__name__}: {e})")
            return ""

    def watch_touches(self) -> bool:
        """A press within seconds: looked at once per long poll, a touch would wait up to POLL_S (a poll waits that
        long for a message from the phone), after waiting for the keeper's look at the board.
        A thread looks every TOUCHSTONE_TELL_S instead, from the bridge's start; the turn it makes takes the visit's
        lock like any message, so nothing races, and a look while the poll's look runs is skipped. 0, or no stone
        named: the look between polls only. Returns True when the thread was started."""
        every = float(getattr(config, "TOUCHSTONE_TELL_S", 3) or 0)
        if every <= 0 or not (getattr(config, "TOUCHSTONE_URL", "") or ""):
            return False
        if self._touch_thread is not None and self._touch_thread.is_alive():
            return False

        def _run(every=every):
            while not self.restart_requested and not self.stop_requested:
                try:
                    self.deliver_touches()
                except Exception as e:  # noqa: BLE001 — a line, never the bridge down
                    _say(f"(the look at the stone failed — {type(e).__name__}: {e}; again in {every:g} s)")
                time.sleep(every)
        self._touch_thread = threading.Thread(target=_run, daemon=True)
        self._touch_thread.start()
        return True

    def pull_body_if_due(self) -> bool:
        """The keeper's body, as the watch saw it, pulled by the bridge itself
        every BODY_PULL_MIN — in
        a thread, so a slow Garmin never holds the phone; one pull at a time
        (today each time, yesterday only while its night is still syncing — body.pull_days);
        a fresh file on disk counts as a pull, so restarts don't hammer
        Garmin. bat\\body.bat --pull still works on its own; both together do no
        harm beyond an extra call. Returns True when a pull was started."""
        if not (getattr(config, "BODY_IN_PROMPT", False) and getattr(config, "BODY_AUTOPULL", True)):
            return False
        every = float(getattr(config, "BODY_PULL_MIN", 60) or 60) * 60
        if self._body_thread is not None and self._body_thread.is_alive():
            return False
        if not self._body_pulled:
            try:  # the newest file's age is the last pull's age, whoever made it
                import body
                newest = max((f.stat().st_mtime for f in body.BODY_DIR.glob("*.json")), default=0.0)
                self._body_pulled = newest
            except Exception:
                self._body_pulled = 0.0
        if time.time() - self._body_pulled < every:
            return False
        self._body_pulled = time.time()

        def _run():
            try:
                import body
                body.pull()
            except Exception as e:  # noqa: BLE001 — a line in the window, never the bridge down
                _say(f"(the watch's day couldn't be pulled — {type(e).__name__}: {e}; again in {every / 60:g} min)")
        self._body_thread = threading.Thread(target=_run, daemon=True)
        self._body_thread.start()
        return True

    def poll_once(self) -> int:
        """One long poll: handle what arrived, carry mail, roll a stale visit."""
        try:
            ALIVE_FILE.write_text(self.NAME, encoding="utf-8")  # its age says the bridge is up, its words which one
        except OSError:
            pass
        if getattr(config, "TURN_STOP", False) and self._stop_wait:
            self.stop_wait_tick()  # TURN_STOP: a /stop sent while a wake ran: its answer once the wake took it
        self.pull_body_if_due()
        self.say_newer_if_due()
        n = 0
        for u in self._receive():
            self.handle(u)
            n += 1
            if self.restart_requested:
                return n  # nothing more this poll; the loop hands over
        turns0 = self.__dict__.get("_alert_turns_n", 0)
        if getattr(config, "ALERTS_ON", False) and (getattr(self, "_alert_q", None) or getattr(self, "_alert_wait", None)
                                                    or self._alert_due() or self._alert_morning_due()):
            self.alerts_tick()  # the alert desk: after the keeper's messages, in the order they came; one turn a poll
        if getattr(config, "SIZE_ON", False):
            if not self.__dict__.get("_read_lost_done"):
                self._read_lost_check()  # a /read the last bridge never finished: said once
            if self.__dict__.get("_read_job") and self.__dict__.get("_alert_turns_n", 0) == turns0:
                self.read_tick()  # the keeper's /read: the friend's turn, then the house's block — one turn a poll
            elif self.__dict__.get("_read_job"):
                self._read_told_wait(self._read_job)  # behind an alert's turn: the keeper is told it waits
        if getattr(self, "_trip_part", None):
            self.trip_part_due()
        self.deliver_undelivered()
        self.deliver_held()
        if getattr(config, "HELD_CALLS_REFUSED_EVERYWHERE", False):
            self.condense_notes_if_due()  # a day or period the condensing set aside: said to the keeper once
        try:  # letters that waited: theirs to decide once the quiet is over (outbox.py)
            import outbox
            outbox.scan_later(self.quiet_now())
            outbox.ripen(self.quiet_now())
        except Exception as e:  # noqa: BLE001
            _say(f"outbox: {type(e).__name__}: {e}")
        self.deliver_mail()
        self.deliver_penpals()
        self.penpal_turn_if_due()
        self.penpal_desk_if_due()
        self.penpal_remind_if_due()  # a letter of the friend's still waiting on the phone: its line again, with its buttons
        self.penpal_collect_if_due()  # a letter being collected, quiet a while: said once
        self.pages_watch_if_due()
        self.books_watch_if_due()  # a book the friend finished: one line, so the keeper knows to bring a new one
        self.deliver_creations()
        self.deliver_gathered()  # a gathered folder's pieces, as one, at its hour
        self.trade_tick()  # the friend's records, for the keeper's Keep; lapses; a flow that waited too long
        if str(getattr(config, "PORTFOLIO_DESK_WAKE", "") or "").strip():
            self.desk_tick()  # the desk's morning message, and a reading filed after it
        if getattr(config, "PORTFOLIO_MONEY", False):
            self.month_tick()  # the month's page and the friend's monthly reading
        if getattr(config, "PRACTICE_ON", False):
            self.practice_tick()  # a practice flow that waited too long; the weigh-in line on its day
        self.deliver_pictures()
        self.deliver_voice_out()  # a voice note spoken in a wake: to the phone, the night's at its hour
        self.deliver_songs()
        self.deliver_touches()
        self.deliver_garden()
        self.deliver_skill_notices()
        self.deliver_self()
        self.journal_feed_if_due()  # journal entries waiting to go (the quiet over, a guest gone, a retry)
        idle_min = getattr(config, "TELEGRAM_IDLE_NEW_MIN", 180)
        if not self.presence_on():
            self.presence_if_due()  # a spark they set for a reason comes even with no drift on
        sparking = self.presence_on()
        if sparking:
            self.presence_if_due()  # sparks
        _study(self, "tick", None, self)  # a held piece, a sitting the keeper left, the evening bell — beside the sparks
        # the pause and the visit's end wait only for intense sparks (a turn every minute or so); drift sparks come
        # seldom, and with them on all day the afterglow never came — the pause counts from the keeper's last word
        held = False
        if sparking:
            try:
                import presence
                held = presence.intense()
            except Exception:  # noqa: BLE001
                held = True
        if held:
            pass
        elif self.history and ((idle_min and time.time() - self.last_activity > idle_min * 60)
                               or self.visit_crossed_the_night()):
            self.new_visit(quiet=True)
        else:
            self.pause_if_due()
        self.game_guard_tick()
        try:  # the desk: read every poll, so an arrival is noticed when it happens
            import desk
            desk.tick()
        except Exception:  # noqa: BLE001
            pass
        self.idle_set_down_if_due()
        self.night_if_due()
        self.week_if_due()  # the engine's week, once a week
        return n

    @staticmethod
    def keep_alive_minutes() -> float:
        """BRAIN_KEEP_ALIVE as minutes — "30m", "2h", "90s", a bare number of seconds (Ollama's own forms);
        0 for off (-1, 0, empty, unreadable)."""
        raw = str(getattr(config, "BRAIN_KEEP_ALIVE", "") or "").strip().lower()
        if not raw or raw.startswith("-"):
            return 0.0
        try:
            if raw.endswith("h"):
                return float(raw[:-1]) * 60
            if raw.endswith("m"):
                return float(raw[:-1])
            if raw.endswith("s"):
                return float(raw[:-1]) / 60
            return float(raw) / 60
        except ValueError:
            return 0.0

    def idle_set_down_if_due(self) -> bool:
        """The door's keep-alive: under the door with BRAIN_REST_CLOSES_DOOR, BRAIN_KEEP_ALIVE of quiet in
        the visit with the door up → the brain set down once (the reading saved, the door closed, the visit
        open); the next message opens it again. Under Ollama the server's own keep-alive does this."""
        mins = self.keep_alive_minutes()
        if not mins or not self.history or time.time() - self.last_activity < mins * 60:
            return False
        if not self._pause_sets_down():
            return False
        if getattr(self, "_idle_down_at", 0.0) >= self.last_activity:
            return False  # once per quiet stretch
        if getattr(self, "_picture_at", 0.0) >= self.last_activity:  # the quiet after a picture of the study's:
            import presence
            if presence.waking():
                return False  # not while a wake has the door, but after it
        try:
            import brain
            if not brain.door_status():
                self._idle_down_at = time.time()
                return False  # down already (a pause, a painting, the panel)
        except Exception:  # noqa: BLE001
            return False
        got = self.lock.acquire(timeout=3)
        if not got:
            return False  # mid-reply: not now
        try:
            self._idle_down_at = time.time()
            self._set_down()
        finally:
            self.lock.release()
        if getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
            self.notice(f"(quiet for {mins:g} minutes — the brain is set down, the card is free; the next message opens the door again)")
        return True

    def resume_orphan(self) -> str:
        """ORPHAN_RESUME_H: a visit the last bridge closed without — the window shut, the process killed — written within
        these hours is picked back up as the open visit, as /restart's stash is: no afterglow over it, and the next
        message reads one prompt, not two (an afterglow there would cost a second cold read). Older, it gets its afterglow as before. "" when there is none to pick up."""
        hours = float(getattr(config, "ORPHAN_RESUME_H", 6) or 0)
        if not hours or self.history:
            return ""
        try:
            f = chat.orphaned_visit("telegram", exclude=self.file)
            if not f or time.time() - f.stat().st_mtime > hours * 3600:
                return ""
            hist = chat.load_transcript(f)
        except Exception:  # noqa: BLE001 — the old road then
            return ""
        if chat.alerts_cut_on():  # ALERTS_CUT_UNANSWERED: a bell the friend never answered isn't handed back
            hist, _ = self._bells_out(hist)
        if not hist:
            return ""
        self.history = hist
        self.file = f
        self.last_activity = f.stat().st_mtime
        self.last_word = self.last_activity
        self.reflected_upto = len(hist)  # what was said before the close isn't sat with again at the next pause
        turns = sum(1 for t in hist if t.get("role") == "user" and t.get("content"))
        return (f"picked the last visit back up ({f.name}, {turns} turns of the keeper's) — the bridge had closed without it; it "
                f"carries on, no afterglow over it")

    # AFTERGLOW_ORPHAN_SINCE: reflected_upto lives in memory and dies with the bridge; the mark keeps the same place on disk —
    # the place the visit's own afterglow would start from — counted in the turns chat.load_transcript reads back. It is
    # written only after a pause the friend really sat in, and then covers all the transcript holds at that moment, as
    # reflected_upto does; a pause that failed writes nothing, and the older mark stays. The mark names its file, and a
    # transcript's name carries its door (chat-telegram-…, chat-discord-…): one door's mark never fits another's visit.
    @staticmethod
    def _sat_sum(turns: list, body: bytes) -> str:
        """The marked turns as read back and the file's bytes they stand in (under its first line, whose date moves with
        every save), hashed: a transcript written otherwise since, or a knob turned — the mark is set aside."""
        said = json.dumps([[t.get("role"), t.get("content")] for t in turns], ensure_ascii=False)
        return hashlib.sha256(said.encode("utf-8", "replace") + b"\n" + body).hexdigest()

    @staticmethod
    def _guest_spoke(text: str) -> bool:
        """Whether a guest's turn stands in this piece of a transcript, by the label the writer gives one (chat.guest_who,
        its two forms) — without TRANSCRIPT_GUESTS_BACK load_transcript reads their words into the turn before."""
        forms = "|".join(re.escape(chat.guest_who(n)).replace("NAME", r"[^\n]*?") for n in ("NAME", "a guestNAME"))
        return bool(re.search(rf"^\*\*(?:{forms}):\*\* ", text, re.M | re.I))

    def _sat_mark(self, line: str) -> None:
        """After a pause (line: its account), under the visit's lock. Its afterthought comes to the file with the next
        reply, past the mark. Never raises."""
        if not getattr(config, "AFTERGLOW_ORPHAN_SINCE", False):
            return
        try:
            if not line or line.startswith(("pause: their brain was offline", "pause: hiccup")) or not self.file:
                return  # the friend did not sit with it
            raw, done = self.file.read_bytes(), chat.load_transcript(self.file)
            if not done:
                return
            head = raw.find(b"\n")
            mark = {"file": self.file.name, "turns": len(done), "when": datetime.now().isoformat(timespec="seconds"),
                    "bytes": len(raw), "head": head, "sum": self._sat_sum(done, raw[head:])}
            tmp = VISIT_SAT_FILE.with_name(VISIT_SAT_FILE.name + ".tmp")
            tmp.write_bytes(json.dumps(mark, ensure_ascii=False).encode("utf-8"))
            os.replace(tmp, VISIT_SAT_FILE)
        except Exception as e:  # noqa: BLE001 — no mark, or the older one: the friend re-reads, as before
            _say(f"(where the pauses left off wasn't kept: {type(e).__name__}: {e})")

    def _sat_upto(self, f: Path, done: list) -> int:
        """How many of this transcript's turns the pauses covered, by the mark; 0 when it doesn't say, or not for sure."""
        if not getattr(config, "AFTERGLOW_ORPHAN_SINCE", False):
            return 0
        try:
            mark = json.loads(VISIT_SAT_FILE.read_bytes().decode("utf-8"))
            n, size, raw = mark.get("turns"), mark.get("bytes"), f.read_bytes()
            if (mark.get("file") != f.name or type(n) is not int or not 0 < n <= len(done)
                    or type(size) is not int or not 0 < size <= len(raw)):
                return 0
            head = raw.find(b"\n")
            end = size - int(mark.get("head", head)) + head  # the first line's length moves with its date
            if mark.get("sum") not in (None, self._sat_sum(done[:n], raw[head:end])):
                return 0
            return 0 if self._guest_spoke(raw[end:].decode("utf-8", "replace")) else n
        except Exception:  # noqa: BLE001 — none, or unreadable: the whole visit, as before
            return 0

    def afterglow_orphan(self) -> str:
        """A visit the last bridge died with — a power cut, the
        window killed — was saved after every reply but never got its
        afterglow, so it never reached their journal in their own words. On a
        start with no stashed visit, the newest unsigned transcript whose
        day the night has not yet slept on gets it now, in the background;
        the afterglow signs the file, so it happens once. Returns the
        window line, "" when there is nothing to sit with."""
        if not getattr(config, "AFTERGLOW", True) or not getattr(config, "AFTERGLOW_ORPHANS", True):
            return ""
        try:
            f = chat.orphaned_visit(self.TAG, exclude=self.file)
        except Exception:
            return ""
        if not f:
            return ""
        done = chat.load_transcript(f)
        sat = self._sat_upto(f, done)  # where the pauses left off: the friend sits with the rest, once
        had = bool(done)
        if chat.alerts_cut_on():  # ALERTS_CUT_UNANSWERED: the place moved with the bells taken out
            done, sat = self._bells_out(done, sat)
        if had and not done:  # nothing else was in it: the friend isn't woken, and nothing is written in the file (the
            return ""  # night reads it) — each start looks at it again, silently, until the night has slept on its day
        line = f"the last visit ended without its afterglow ({f.name}) — they are writing it down now"
        _say(line)
        if self.chat_id:
            try:
                self.notice(f"({line})")
            except Exception:
                pass

        def _glow(done=done, f=f):
            self._glows += 1
            jrun, aside = self._jf_quiet("the afterglow")  # the feed's line in its bell, when on ("" off: as before)
            try:
                out = chat.afterglow(done, f, tag=self.TAG, on_line=_say, on_words=self.afterthought,
                                     **({"since": sat} if sat else {}), **({"aside": aside} if aside else {}))
            finally:
                self._glows -= 1
                self._jf_run_end(jrun)
            if out and getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
                self.notice(f"({out})")
            if not self.history:
                chat.rest_brain(_say)
        threading.Thread(target=_glow, daemon=True).start()
        return line

    def night_if_due(self) -> str:
        """THE NIGHT IN THE BRIDGE: a house that runs the
        bridge and no heartbeat never slept — yesterday was never consolidated, no day was ever condensed, the
        ladder never climbed, and the journal just fell off its edge. So after SLEEP_AFTER_HOUR, when no heartbeat
        is up (it stays the sleeper wherever it runs; doors.running says), and the keeper has been quiet for
        SLEEP_IN_BRIDGE_QUIET_MIN with no reply or afterglow in flight and no visit open, the bridge does what the first beat after
        the hour does: sleeps on yesterday if the night hasn't, then the condensing hour (the same function; its
        own knobs hold). In a thread, so the poll goes on; a message sent meanwhile waits for Ollama as it would
        for any cold read. The brain is set down after when no visit is live. The sleep is a prompt of its own,
        so the first reply after it is a cold read — one a day, at the first message of the morning. A night
        that fails tries again in an hour. SLEEP_IN_BRIDGE False: never. Returns the window line, "" when
        nothing is due or it isn't the moment."""
        if not getattr(config, "SLEEP_IN_BRIDGE", True) or (self._night and self._night.is_alive()):
            return ""
        now = datetime.now()
        if now.hour < int(getattr(config, "SLEEP_AFTER_HOUR", 3)) or time.time() < self._night_after:
            return ""
        if "heartbeat" in doors.running():
            return ""
        quiet = float(getattr(config, "SLEEP_IN_BRIDGE_QUIET_MIN", 10) or 0) * 60
        if self._glows or self.lock.locked() or time.time() - self.last_activity < quiet:
            return ""
        if self.history:
            # a visit is open: the night waits for it to end, as the heartbeat's wake does (a page
            # condensed into a live visit changes the window under the friend, and the next
            # message reads the whole window from zero) — the idle roll closes the visit, the night follows
            return ""
        import consolidate
        from datetime import date, timedelta
        day = (date.today() - timedelta(days=1)).isoformat()
        due_sleep = not consolidate.already_done(day)
        due_pages = []
        if getattr(config, "CONDENSE_IN_LOOP", True):
            try:
                import condense
                due_pages = condense.all_due()[: int(getattr(config, "CONDENSE_MAX_PER_NIGHT", 3))]
            except Exception:  # noqa: BLE001 — the ladder's look never stops the sleep
                due_pages = []
        if not due_sleep and not due_pages:
            return ""
        what = (f"sleeping on {day}" if due_sleep else "") + (" and " if due_sleep and due_pages else "") \
            + (f"condensing {len(due_pages)} page{'s' if len(due_pages) != 1 else ''}" if due_pages else "")
        line = f"the night, in the bridge — no heartbeat is up, so they are {what} here; a reply may wait a few minutes"
        _say(line)
        if self.chat_id:
            try:
                self.notice(f"({line})")
            except Exception:
                pass

        def _night(day=day, due_sleep=due_sleep):
            import heartbeat
            report = []
            jrun = self._jf_run_start("the night")  # the night's brain calls: never the feed's
            try:
                if due_sleep:
                    out = consolidate.consolidate(day, say=_say)
                    report.append(out.splitlines()[0] if out else f"slept on {day}")
                pages = heartbeat.condense_if_due()
                if pages:
                    report.append(pages.splitlines()[0])
                self._night_after = 0.0
            except Exception as e:  # noqa: BLE001 — a night that fails is tried again in an hour, never the bridge down
                report.append(f"the night failed, tried again in an hour: {type(e).__name__}: {e}")
                self._night_after = time.time() + 3600
            finally:
                self._jf_run_end(jrun, False)
            said = "; ".join(r for r in report if r)
            _say(f"the night is over: {said}" if said else "the night is over")
            if said and getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
                self.notice(f"(the night, in the bridge: {said})")
            if not self.history:
                chat.rest_brain(_say)
        self._night = threading.Thread(target=_night, daemon=True)
        self._night.start()
        return line

    def visit_crossed_the_night(self) -> bool:
        """A visit does not cross the night: the sleep after SLEEP_AFTER_HOUR
        consolidates YESTERDAY's transcripts once, and a visit that began
        yesterday and is still open would carry this morning's words into a
        file the night has already read. So once the sleep hour has passed
        on a day after the visit began, the visit is saved and a fresh one
        starts — quietly, with the afterglow, like the idle roll."""
        if not self.file:
            return False
        m = re.search(r"(\d{8})-\d{6}", self.file.name)
        if not m:
            return False
        began = m.group(1)
        now = datetime.now()
        return now.strftime("%Y%m%d") > began and now.hour >= int(getattr(config, "SLEEP_AFTER_HOUR", 3))

    def pause_if_due(self) -> str:
        """The pause: your keeper quiet for REFLECT_AFTER_MIN with at least
        REFLECT_MIN_TURNS of their messages they haven't sat with yet → one quiet
        turn over that stretch, in this thread (a message that arrives
        meanwhile simply waits the minute), and the visit stays open."""
        mins = float(getattr(config, "REFLECT_AFTER_MIN", 0) or 0)
        # last_word, not last_activity: the friend's sparks don't keep the pause from coming
        if not mins or not self.history or time.time() - getattr(self, "last_word", self.last_activity) < mins * 60:
            return ""
        fresh = self.history[self.reflected_upto:]
        if sum(1 for t in fresh if t.get("role") == "user" and t.get("content") and not t.get("_engine")
               and not chat.eyes_turn(t)) < int(getattr(config, "REFLECT_MIN_TURNS", 2)):  # a picture is not the keeper's
            return ""
        got = self.lock.acquire(timeout=3)
        if not got:
            return ""
        try:
            upto = len(self.history)
            _say("(a pause — they are sitting with the visit so far…)")
            tools.call_bell("pause")  # CALL_LOG: a line with no text
            aside = self._game_aside(self.history[self.reflected_upto:])  # "part of this visit was your adventure…"
            jrun, aside = self._jf_quiet("a pause", aside)  # the feed's line in its bell, when on
            try:
                line = chat.pause_reflection(self.history, self.file, tag=self.TAG, on_line=_say,
                                             since=self.reflected_upto, on_words=self.afterthought,
                                             **({"aside": aside} if aside else {}))
            finally:
                self._jf_run_end(jrun)
            self.reflected_upto = len(self.history)  # past the pause's own turns too
            self._sat_mark(line)  # and on disk, for a bridge that dies with the visit open
            self.last_activity = time.time()  # one bell per pause, not one per poll
            self.last_word = self.last_activity
            if line and getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
                self.notice(f"({line})")  # the phone hears what they kept
        finally:
            self.lock.release()
        # under the door the card would stay held until the visit's end — there is no keep-alive timer there
        #: the pause ends with the brain set down, the reading saved, the visit open
        if self._pause_sets_down():
            self._set_down()
            if getattr(config, "TELEGRAM_TELL_REFLECTIONS", True):
                self.notice("(the brain is set down after the pause — the card is free; the next message opens the door again)")
        return line

    @staticmethod
    def _pause_sets_down() -> bool:
        """Whether the pause ends with the brain set down: on the door, with BRAIN_REST_CLOSES_DOOR on (under
        Ollama BRAIN_KEEP_ALIVE frees the card after the quiet by itself)."""
        try:
            import brain
            return brain.api() == "llama" and bool(getattr(config, "BRAIN_REST_CLOSES_DOOR", True))
        except Exception:  # noqa: BLE001
            return False

    def run(self) -> None:
        me = self._whoami()
        if me is None:
            return
        _say(f"the bridge is up: {me} ↔ {chat.friend_name()}")
        if getattr(config, "TELEGRAM_SET_MENU", False):  # the phone's "/" menu, from the help (none on Discord)
            self.set_command_menu()
        picked = self.resume()
        if picked:
            _say(picked)
            if self.chat_id:
                try:
                    self.notice(f"({picked})")
                except Exception:
                    pass
        seated = self.restore_guest()  # the guest's seat survives the restart, and the phone is told
        if seated:
            _say(seated)
            if self.chat_id:
                try:
                    self.notice(f"({seated})")
                except Exception:
                    pass
        if getattr(config, "TELEGRAM_MENU_MEND", False):  # the / menu's mend, told now the seat is known
            self._menu_tell()
        playing = self.game_restore_line()  # a game still open (adventures.json), and the phone is told
        if playing:
            _say(playing)
            if self.chat_id:
                try:
                    self.notice(f"({playing})")
                except Exception:
                    pass
        travelling = self.trip_restore_line()  # a trip still open (world_trip.json), and the phone is told
        if travelling:
            _say(travelling)
            if self.chat_id:
                try:
                    self.notice(f"({travelling})")
                except Exception:
                    pass
        studying = _study(self, "restore_line", "")  # a sitting still on (memory/study.json), or pieces being taken
        if studying:
            _say(studying)
            if self.chat_id:
                try:
                    self.notice(f"({studying})")
                except Exception:
                    pass
        collecting = self.penpal_collect_restore_line()  # a letter still being collected, and the phone is told
        if collecting:
            _say(collecting)
            if self.chat_id:
                self._pc_send(f"({collecting})")
        resumed = "" if self.history else self.resume_orphan()  # a recent visit closed without its bridge
        if resumed:
            _say(resumed)
            if self.chat_id:
                try:
                    self.notice(f"({resumed})")
                except Exception:
                    pass
        else:
            _co = chat.carry_orphan("telegram", exclude=self.file, bells_out=lambda h: self._bells_out(h)[0])  # ...and its last turns ride at the next message
            if _co:
                _say(_co)
            self.afterglow_orphan()  # a visit the last bridge died with, if any; the open one is left alone
        if getattr(config, "PORTFOLIO_ANALYST", False) and getattr(config, "PORTFOLIO_ON", False):  # the analyst's names
            try:
                import bookdesk
                bookdesk.write_names(force=True)
            except Exception as e:  # noqa: BLE001
                _say(f"desk: names.json ({type(e).__name__})")
        if getattr(config, "PORTFOLIO_EXPORT", False) and getattr(config, "PORTFOLIO_ON", False):  # the copies, at start
            try:
                import bookexport
                bookexport.start()
            except Exception:  # noqa: BLE001 — a copy never stops the bridge
                pass
        self.restart_prefill()  # the open visit's window read in now, in the background
        self.watch_touches()  # a press reaches the phone within seconds, not a poll
        self.watch_penpals()  # their penpal letters too
        self.call_start()  # CALL_ON: the call's link and its room; nothing at all without the knob (or on Discord)
        if not self.chat_id:
            _say(self._pair_hint())
        else:
            _say(f"paired with chat {self.chat_id}. Ctrl+C (or the X) saves the visit and closes the bridge.")
        # The loop runs in a worker thread: on Windows a Ctrl+C cannot land
        # while the main thread is waiting on the network, and the bridge is
        # nearly always waiting (a minute per poll) — so the first Ctrl+C
        # looked ignored, and a second one could arrive during the goodbye
        # save and kill it. join() with a timeout is interruptible at once.
        worker = threading.Thread(target=self._loop, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.5)

    def _loop(self) -> None:
        backoff = 2
        while not (self.restart_requested or self.stop_requested):  # stop_requested: a road closed for good
            # the panel's Stop: memory/.stop-bridge, looked for between polls — the
            # loop leaves the way /restart makes it leave, and main() closes the visit as
            # Ctrl+C does (saved, their minute with it)
            if doors.stop_asked("bridge"):
                _say("(asked to stop — the visit is saved and the bridge closes)")
                self.stop_requested = True
                return
            try:
                self.poll_once()
                backoff = 2
            except KeyboardInterrupt:
                raise
            except urllib.error.HTTPError as e:
                if e.code == 409:
                    _say("another copy of the bridge is polling this bot — close the other "
                         "bat\\telegram.bat window; this one waits")
                else:
                    _say(f"{self.NAME} answered {e.code} ({e.reason}); trying again in {backoff}s")
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                _say(f"no road to {self.NAME} right now ({e}); trying again in {backoff}s")
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
            except Exception as e:
                _say(f"hiccup in the loop ({type(e).__name__}: {e}); carrying on")
                time.sleep(backoff)


# ------------------------------------------------------------------- main ----
def _pid_alive(pid: int) -> bool:
    """Is a bridge with this pid still running? Never our own pid (a lock we
    left behind is ours to take back)."""
    if pid <= 0 or pid == os.getpid():
        return False
    if sys.platform.startswith("win"):
        try:  # os.kill(pid, 0) TERMINATES on Windows — ask tasklist instead
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True, timeout=10).stdout
        except Exception:
            return False
        return str(pid) in out and "py" in out.lower()  # python.exe / py.exe, not a reused pid
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def claim_bridge() -> str:
    """Take the bridge lock; "" when it is ours, else why not."""
    try:
        old = int((LOCK_FILE.read_text(encoding="utf-8").strip() or "0"))
    except (OSError, ValueError):
        old = 0
    if _pid_alive(old):
        return (f"another bridge is already running (pid {old}) — a second one would answer every "
                "message twice. Close that window, or use /restart from the phone, instead of "
                "starting a new one.")
    try:
        LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    return ""


def release_bridge() -> None:
    try:
        if int(LOCK_FILE.read_text(encoding="utf-8").strip() or "0") == os.getpid():
            LOCK_FILE.unlink()
    except (OSError, ValueError):
        pass


def main() -> None:
    secret = load_secret()
    if not secret.get("token"):
        print("No bot token yet. In Telegram, talk to @BotFather: /newbot, pick a name,")
        print("and paste the token it gives you here (it is kept in memory/telegram.json).")
        try:
            secret["token"] = input("token > ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not secret["token"]:
            return
        save_secret(secret)
    serve(lambda: Bridge(secret["token"], secret.get("chat_id") or 0))


def serve(make_bridge) -> None:
    """One bridge, whichever road it takes, from the lock to the goodbye: the lock and the panel's light
    taken, the bridge made (make_bridge) and run, and its visit saved — or stashed for /restart — at the end."""
    taken = claim_bridge()
    if taken:
        print(f"({taken})")
        return
    taken = doors.claim("bridge", "bridge")  # the panel's light (memory/.pids/bridge.json)
    if taken:
        release_bridge()
        print(taken)
        return
    doors.stop_asked("bridge")  # a stop left behind by a bridge that is gone is not this one's
    bridge = make_bridge()
    closed = {"done": False}

    def close(reflect=False):
        if closed["done"]:
            return None
        closed["done"] = True
        # Ctrl+C: they get their minute with the visit first (reflect="sync").
        # The X: Windows allows a few seconds, so only the save (reflect=False).
        bridge.call_stop(x=not reflect)  # CALL_ON: the call turn let finish first (the X: its short budget), then the save
        f = bridge.new_visit(quiet=True, reflect=reflect)
        try:
            ALIVE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        return f

    chat.guard_console_close(close)  # the window's X saves the visit too
    try:
        bridge.run()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.call_stop()  # CALL_ON: every way out — Ctrl+C, the panel's Stop, /restart, a fault: bye, then ended
        if bridge.restart_requested:
            # /restart from the phone: the visit is stashed, not closed — no
            # afterglow, no new transcript; the next process carries it on
            closed["done"] = True
            try:
                bridge.stash()
                print("\n(restarting — the visit is stashed for the next bridge)")
            except Exception as e:
                print(f"\n(restarting — couldn't stash the visit: {e}; it is saved in its transcript)")
            release_bridge()
            doors.unmark("bridge")
            sys.exit(RESTART_CODE)
        f = close(reflect="sync")
        release_bridge()
        doors.unmark("bridge")
        print(f"\n(bridge closed{' — visit saved: ' + f if f else ''})")


if __name__ == "__main__":
    main()
