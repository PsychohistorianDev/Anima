"""The study on the keeper's phone (STUDY_ON; engine/study.py holds the places, the store and every line for the friend). The
bridge (telegram.py) calls in here from small blocks of its own, each through its _study(): /study and its buttons ("st:"
callback data), the names New asks for, the pieces the keeper sends, the engine's turns of a sitting — its opening, more pieces,
Explain back, Quiz me, the quiet turn, Course done — and the evening bell. Telegram's bridge alone: its buttons are Telegram's.

Where the keeper's messages go: nothing asked, nothing taken — to the friend, as on any day. A name asked — the next text is
the name. Taking pieces — a text (the parts of one long paste joined) or a .txt .md .vtt .srt file is a piece, never a turn to
the friend; so is a picture (STUDY_PICTURES), its words read off it by the brain in a bare request outside the conversation; /me
and the keeper's words, or a picture or a file whose caption begins with /me, goes to the friend and is no piece.
A sitting on — to the friend, an ordinary turn, with the pieces above it when the visit has let them go. A command alone on its
line keeps its own road in every one of these.

The engine's turns are bare ones, as a trip's wrap-up is, with the whole tool list; a brain that is away leaves no trace of
the turn. Closed while a guest is here: the sitting waits, its turns set aside in every request. Every handler fails closed: an
exception is a line in brackets, never the bridge down.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import threading
import time
from pathlib import Path

import config
import study

GUEST = "A guest is at the desk — the study waits."
ALREADY = "A sitting is already on."
NO_COURSE = "Open a course first (New, or The shelf)."
MID_REPLY = "(they're mid-reply — press again in a moment)"
GONE = "That button is from an older panel — /study for the one that stands."
STUMBLED = "(the study stumbled — {why}; nothing was sent to them)"
NO_NUMBER = "(that was not a number — the question is dropped; \"Number of courses\" on the shelf asks it again)"
DONE = "That course is marked done already."
BUSY = "(the study is busy — another door is writing its pages; try again in a moment)"
BLOCKS = "(a sitting in the study is on — stop it first, in /study)"
BLOCKS_TAKING = "(the study is taking pieces — That's all or Cancel first, in /study)"
AWAY_WAIT_S = 1800  # an evening bell the friend's brain was away for is tried again after this long, the same evening
ASK_LIVES_S = 600  # a name or a number asked for and not given in this time is not waited for: the keeper's next words are the friend's again
RUN = os.urandom(4).hex()  # this bridge: a question the last one asked is not waited for either
PANEL_AGAIN_S = 600  # a piece this long after the last thing in the taking shows the panel anew, so the keeper sees where their words go


def _log(text: str) -> None:
    try:
        import telegram as _tg
        _tg._say(text)
    except Exception:  # noqa: BLE001
        pass


LOG_ROTATE_BYTES = 1_000_000  # past it study_phone.log moves to study_phone.old.log (one older kept)


def _note(what: str, **more) -> None:
    """One line of memory/study_phone.log, JSON: /study, a button, a line of the study's (the first 80 characters of its
    first line), a message of the keeper's and what became of it. Never a piece's words, nor the keeper's, but for the first 20
    characters of a name that was asked for. A fault is swallowed."""
    try:
        f = config.MEMORY_DIR / "study_phone.log"
        line = json.dumps({"t": study.now().isoformat(timespec="seconds"), "what": what, **more}, ensure_ascii=False, default=str) + "\n"
        try:
            if f.stat().st_size > LOG_ROTATE_BYTES:
                os.replace(f, f.with_name("study_phone.old.log"))
        except OSError:
            pass
        with f.open("a", encoding="utf-8", errors="replace", newline="\n") as fh:
            fh.write(line)
    except Exception:  # noqa: BLE001 — a log is never the study's problem
        pass


def _line(b, text: str) -> None:
    """A line of the study's on the phone: written down, and the moment of it kept (passed_on)."""
    b._study_t = time.time()
    _note("line", text=str(text).split("\n", 1)[0][:80])


def _send(b, text: str) -> None:
    _line(b, text)
    b.send(text, markdown=False)


def _notice(b, text: str) -> None:
    """As the house's notices go: held through the quiet hours. No sign that the keeper is at the study."""
    _note("line", text=str(text).split("\n", 1)[0][:80])
    b.notice(text)


def _why(e: BaseException) -> str:
    _log(f"study: {type(e).__name__}: {e}")
    return study._plain_why(e) if isinstance(e, OSError) else "a fault in the house"


# ---- who is here, what else is open, what a message is -----------------------------------------------------------------
def guest(b) -> bool:
    if b.guest_label():
        return True
    try:
        import tools
        return bool(tools._guest_seated())
    except Exception:  # noqa: BLE001 — not known: closed, as with a guest
        return True


def call_live(b) -> bool:
    try:
        c = b._vcall()
        return bool(c is not None and c.is_live())
    except Exception:  # noqa: BLE001
        return False


def _others_block(b) -> str:
    """A trip or a game in play, or a penpal's letter being collected, keeps a sitting from starting: why; ""."""
    try:
        if b._trip_live():
            return "(a trip is open — ⏸ pause it or ⏹ end it first; /world for the buttons)"
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(config, "PENPAL_PICTURE_LETTERS", False) and getattr(config, "PENPALS_ON", False):
            import penpal
            if penpal.collect_get():  # a letter being collected takes the keeper's pastes: not both at once
                return "(a penpal's letter is being collected — finish it or /cancel first)"
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(config, "ADVENTURES_ON", False):
            import adventure
            o = adventure.open_state()
            if o and not o.get("paused"):
                return "(a game is open — ⏸ pause it or ⏹ end its session first; /games for the menu)"
    except Exception:  # noqa: BLE001
        pass
    return ""


_CMD = re.compile(r"/[A-Za-z0-9_]{1,32}(?:@\w+)?")
# the commands the bridge takes without a line of their own on /help
_EXTRA_CMDS = {"start", "help", "pair", "me", "stop", "cancel", "call", "alerts", "read", "core", "trade", "book", "books", "journal",
               "brief", "watch", "practice", "world", "games", "game", "guest", "study", "new", "fold", "restart", "on", "capsule"}


def known_commands() -> set:
    """Every command the bridge knows: the ones on /help (as the phone's / menu reads them) and the few it takes
    without a line there."""
    try:
        import telegram as _tg
        found = set(re.findall(r"(?:^|;\s|\bor\s)/([a-z][a-z0-9_]{0,31})\b", _tg.HELP, re.M))
    except Exception:  # noqa: BLE001
        found = set()
    return found | _EXTRA_CMDS


def is_command(text: str) -> bool:
    """While the study takes messages, one is a command only when the whole of it is one line, a command the bridge knows,
    with its ordinary arguments — /me excepted (its text may run on several lines)."""
    t = str(text or "").strip()
    if not command_shaped(t):
        return False
    word = t.split(None, 1)[0][1:].split("@", 1)[0].lower()
    if word == "me":
        return True
    return "\n" not in t and "\r" not in t and word in known_commands()


def command_shaped(text: str) -> bool:
    """Telegram's own shape of a command: /word (letters, digits, _), then a space or the end — "/etc/passwd" or "/ hi" is not
    one, and is a piece like any text."""
    first = str(text or "").split(None, 1)[0] if str(text or "").strip() else ""
    return bool(_CMD.fullmatch(first))


def _wait_s() -> float:
    try:
        w = float(getattr(config, "STUDY_NEXT_PART_S", 5) or 0)
    except (TypeError, ValueError):
        return 5.0
    return w if 0 < w <= 120 else 0.0


CUT_UNITS = 3400  # a part this long (counted as Telegram counts, in UTF-16 units) may be a cut of a longer paste


def _cut(msg: dict, text: str) -> bool:
    """A part long enough to be one of Telegram's cuts of a longer paste: its last piece (what join_split joined last, else the
    whole) at least CUT_UNITS long as Telegram counts — UTF-16 units, not characters: Telegram cuts at a word, and an emoji is
    two."""
    try:
        start = int(msg.get("_joined_at") or 0)
    except (TypeError, ValueError):
        start = 0
    piece = text[start:] if 0 < start < len(text) else text
    return len(piece.encode("utf-16-le", "surrogatepass")) // 2 >= CUT_UNITS


# ---- the panel -----------------------------------------------------------------------------------------------------
def _menu(b, text: str, rows: list, edit: dict | None = None) -> int:
    """A message with buttons — the one that was pressed made into it, or a new one: its id (0: it didn't go)."""
    _line(b, text)
    more = {"reply_markup": b._pp_markup(rows)} if rows else {}
    if edit and edit.get("message_id"):
        try:
            b.api("editMessageText", chat_id=b.chat_id, message_id=edit["message_id"], text=text[:4000], **more)
            return int(edit["message_id"])
        except Exception:  # noqa: BLE001 — a fresh one, then
            pass
    try:
        got = b.api("sendMessage", chat_id=b.chat_id, text=text[:4000], **more)
        return int((got or {}).get("message_id") or 0)
    except Exception as e:  # noqa: BLE001
        b.send(text + f"\n(the buttons: {type(e).__name__}: {e})", markdown=False)
        return 0


TAKING_ROWS = [[("That's all", "st:all"), ("Cancel", "st:cancel")]]
SITTING_ROWS = [[("Explain back", "st:explain"), ("Quiz me", "st:quiz")], [("More pieces", "st:more"), ("Stop", "st:stop")]]


def taking_text(t: dict) -> str:
    how = "paste them, or send files or pictures" if study.pictures_on() else "paste them or send files"
    return (f"Send the pieces: {how}. Each message is one piece; its first line may be its title. "
            f"{len(t.get('pieces') or [])} in so far.\n· /me your words — to them, not a piece")


def panel_text(d: dict) -> tuple[str, list]:
    if d["taking"]:
        return taking_text(d["taking"]), TAKING_ROWS
    s = d["sitting"]
    if s:
        return (f"A sitting is on — {study.sit_where(s)}, {study.count(study.sit_minutes(s), 'minute')}, "
                f"{study.count(len(s['pieces']), 'piece')}."), SITTING_ROWS
    cert, course = study.opened(d)
    node = course or cert
    if node is None:
        return "The study. Nothing is open yet.", [[("New", "st:new"), ("The shelf", "st:shelf")]]
    due = study.again_due(d) if course else None  # the last sitting's page, never written
    return (f"The study — {study.where(node)}.\n{study.progress(node, d)}",
            [[("Start a sitting", "st:start")]] + ([[(f"Their notes for {due['name']}"[:60], f"st:again:{due['id']}")]] if due else [])
            + [[("The shelf", "st:shelf"), ("New", "st:new")]])


def panel(b, edit: dict | None = None, under: str = "") -> None:
    """under (STUDY_TALK, _panel_under): it follows words of the friend's, without a sound — "short", or "full" after That's all."""
    b._study_nudged = False
    d = study.peek()
    text, rows = panel_text(d)
    if under == "short":
        s = d["sitting"]
        text = f"The sitting · {study.sit_minutes(s)} min · {study.count(len(s['pieces']), 'piece')}"
    mid = _under(b, text, rows) if under else _menu(b, text, rows, edit)
    if study.talk() and d["sitting"] and mid:
        _one_live(b, d, mid)
    if d["taking"] and mid and d["taking"].get("mid") != mid:
        with study._LOCK:
            d = study.load()
            if d["taking"]:
                d["taking"]["mid"] = mid
                study.save(d)


PANEL_S = 5  # the most a call for the panel under the friend's words waits: never tried twice, nothing of the keeper's waits for more


def _under(b, text: str, rows: list) -> int:
    """The panel under the friend's words, without a sound: its id, 0 when it did not go — then there is none until their next
    reply."""
    try:
        got = b.api("sendMessage", patience=PANEL_S, chat_id=b.chat_id, text=text, reply_markup=b._pp_markup(rows), disable_notification=True)
    except Exception as e:  # noqa: BLE001
        _log(f"study: the panel did not go — {type(e).__name__}: {e}")
        return 0
    _line(b, text)
    return int((got or {}).get("message_id") or 0)


def _off_phone(b, mid: int) -> None:
    """A panel that is not the live one any more: deleted; refused, its buttons taken off; refused too, left. The road down: it is
    tried again with the next one."""
    todo = getattr(b, "_study_stale", []) + ([mid] if mid else [])
    b._study_stale = []
    while todo:
        try:
            try:
                b.api("deleteMessage", patience=PANEL_S, chat_id=b.chat_id, message_id=todo[0])
            except (urllib.error.HTTPError, RuntimeError):  # Telegram's own no
                b.api("editMessageReplyMarkup", patience=PANEL_S, chat_id=b.chat_id, message_id=todo[0], reply_markup=b._pp_markup([]))
        except (urllib.error.HTTPError, RuntimeError):  # it stays; a press on it is answered as things stand
            pass
        except Exception as e:  # noqa: BLE001
            _log(f"study: an old panel is still there — {type(e).__name__}: {e}")
            b._study_stale = todo[-20:]
            return
        todo.pop(0)


def _panel_gone(b, s: dict) -> None:
    """The sitting is over, whoever closed it: its live panel off the phone."""
    if study.talk():
        _off_phone(b, (getattr(b, "_study_panel", None) or ("", 0))[1] or s.get("panel") or 0)
        b._study_panel = None


def _one_live(b, d: dict, mid: int) -> None:
    """STUDY_TALK: one panel of the sitting's on the phone: the one before `mid` deleted; refused, its buttons taken off; refused too,
    left. While pieces are taken theirs is the live one, and it is made into the reading line later: never deleted."""
    s = d["sitting"]
    kept = getattr(b, "_study_panel", None) or ("", 0)
    old = kept[1] or (s.get("panel") or 0 if kept[0] != s["id"] else 0)  # a bridge before this one wrote it down
    b._study_panel = (s["id"], 0 if d["taking"] else mid)
    if old != mid:
        _off_phone(b, old)
    b._study_unwritten = True
    _panel_kept(b)


def _panel_kept(b) -> None:
    """The live panel's id in the sitting's record, for a bridge after this one. Nothing waits for the lock: held, the next poll."""
    try:
        if getattr(b, "_study_unwritten", False) and study.free(0):
            if getattr(b, "_study_panel", None):
                study.change(b._study_panel[0], panel=b._study_panel[1])
            b._study_unwritten = False
    except Exception as e:  # noqa: BLE001
        _log(f"study: {type(e).__name__}: {e}")


def _reading(b, n: int, msg: dict) -> None:
    """STUDY_TALK, at That's all: the message that was pressed says what the friend is at, and has no buttons; the panel comes under
    their words (_panel_under)."""
    b._study_under = "full"
    _menu(b, "The sitting is on." if not n else "They're reading the piece…" if n == 1 else f"They're reading the {n} pieces…", [], msg)


def _panel_under(b) -> None:
    """STUDY_TALK, after a turn of the sitting's — the friend's words sent, stopped or not come: the panel anew, the last message on the
    phone, so its buttons are within reach. Words still on their way: once more when they came (_panel_late)."""
    due, b._study_under = getattr(b, "_study_under", ""), ""
    if not due:
        return
    try:
        d = study.peek()
        if d["sitting"] and not d["taking"]:
            panel(b, under=due)
            b._study_under = "short" if b.undelivered else ""
    except Exception as e:  # noqa: BLE001 — a panel less: /study shows it
        _log(f"study: {type(e).__name__}: {e}")


def _panel_late(b) -> None:
    """The panel an ordinary turn of the keeper's left due (after_turn) — not before the reply reached the phone."""
    if getattr(b, "_study_under", "") and not b.undelivered:
        _panel_under(b)
    _panel_kept(b)


def command(b, text: str) -> None:
    """/study: the panel as things stand. A name New was asking for is let go."""
    _note("/study")
    try:
        if guest(b):
            _send(b, GUEST)
            return
        study.load()  # a damaged record is set aside here
        close_left(b)
        study.inbox().mkdir(parents=True, exist_ok=True)
        said = study.aside_line()
        if said:
            _send(b, said)
        if study.load()["ask"]:
            study.update(ask={})
        panel(b)
    except study.Busy:
        _send(b, BUSY)
    except Exception as e:  # noqa: BLE001
        _send(b, STUMBLED.format(why=_why(e)))


# ---- the buttons ---------------------------------------------------------------------------------------------------
def callback(b, cq: dict) -> None:
    try:
        b.api("answerCallbackQuery", callback_query_id=cq.get("id"))
    except Exception:  # noqa: BLE001
        pass
    msg = cq.get("message") or {}
    if not b.chat_id or int((msg.get("chat") or {}).get("id") or 0) != b.chat_id:
        return
    data = str(cq.get("data") or "")
    _note("press", data=data[:100])
    b._study_t, b._study_menu = time.time(), False
    try:
        said = press(b, data, msg)
    except study.Busy:
        said = BUSY
    except Exception as e:  # noqa: BLE001
        said = STUMBLED.format(why=_why(e))
    if said:
        _send(b, said)
    _panel_under(b)
    if data in ("st:stop",) or data.startswith(("st:done:", "st:again:")):
        b._study_t = 0  # the study is closed behind the keeper: what they say next is the friend's, and they know it


def press(b, data: str, msg: dict) -> str:
    if guest(b):
        return GUEST
    study.load()  # a damaged record is set aside here, before anything is read from it
    close_left(b)
    _, kind, arg = (data.split(":") + ["", ""])[:3]
    study.touch()
    if study.load()["ask"]:
        study.update(ask={})  # a button instead of an answer
    if kind == "drop":
        return drop(b, arg)
    if kind in ("shelf", "cert", "course"):
        return {"shelf": shelf, "cert": shelf_cert, "course": shelf_course}[kind](b, arg, msg)
    if kind in ("explain", "quiz", "more", "stop"):
        if not study.sitting():
            return GONE
        if kind == "stop":
            return stop(b)
        return {"explain": explain, "quiz": quiz, "more": more}[kind](b, msg)
    if kind in ("all", "yes", "keep", "cancel"):
        if not study.load()["taking"]:
            return GONE
        if kind == "keep":
            panel(b, msg)
            return ""
        if kind == "cancel":
            return cancel(b)
        return all_in(b, msg, sure=kind == "yes")
    act = {"new": new, "newcert": new_cert, "newcourse": new_course, "in": new_in, "start": start, "mod": start_in,
           "newmod": start_new, "total": shelf_total, "open": shelf_open, "done": course_done,
           **({"again": again} if study.talk() else {})}.get(kind)
    if act is None:
        return GONE
    d = study.load()
    if d["sitting"]:
        return ALREADY
    if d["taking"]:  # one thing at a time: the pieces first
        panel(b)
        return ""
    return act(b, arg, msg)


def _can_start(b) -> str:
    """Why nothing can start now; ""."""
    if call_live(b):
        return "A call is on — the study waits until it ends."
    return _others_block(b)  # a trip, a game, a penpal's letter: the keeper's messages are theirs, said as they say it


# ---- New -------------------------------------------------------------------------------------------------------------
def new(b, arg: str, msg: dict) -> str:
    _menu(b, "What is new?", [[("A certificate", "st:newcert"), ("A course", "st:newcourse")]], msg)
    return ""


def _ask(b, step: str, text: str, up: str = "") -> str:
    why = _can_start(b)
    if why:
        return why
    _wait_for(b, step, up, _menu(b, text, []))
    return ""


def _wait_for(b, step: str, up: str, mid: int) -> None:
    """mid: the question's own message, which the keeper may answer as a reply to it; 0 when its id is not known."""
    study.update(ask={"mid": mid, "step": step, "others": getattr(b, "_study_others", 0), "up": up, "t": time.time(), "run": RUN, "sent": b.__dict__.get("_sent_n", 0), "wake": _last_wake()})


def _last_wake() -> str:
    """The newest wake's record: another one means the friend had a wake since."""
    return max((p.name for p in config.EPISODIC_DIR.glob("auto-*")), default="")


def asking(b, d: dict) -> dict:
    """The name or the number that is still waited for: asked by this bridge in the last ASK_LIVES_S, and nothing since — no
    word of the bridge's or the friend's on the phone, no turn of the friend's (a reply, a spark, an alert, a pause), no wake. {}
    else: the keeper's next message is an ordinary one."""
    return d["ask"] if d["ask"] and not _lapsed(b, d["ask"]) else {}


def elsewhere(b) -> None:
    """The keeper turned to something else of the house's: a command, a button not the study's, a reply, a message passed on.
    A question asked before that is not waited for. Kept in memory alone: no lock, nothing written."""
    b._study_others, b._study_menu = getattr(b, "_study_others", 0) + 1, False


def _lapsed(b, a: dict) -> str:
    """Which of those conditions no longer holds, in a word for the log; ""."""
    if a.get("run") != RUN:
        return "run"
    if not 0 <= time.time() - a["t"] <= ASK_LIVES_S:
        return "age"
    if a.get("sent") != b.__dict__.get("_sent_n", 0):
        return "sent count"
    if a.get("others", 0) != getattr(b, "_study_others", 0):
        return "elsewhere"
    if b.last_activity > a["t"]:
        return "last_activity"
    if a.get("wake") != _last_wake():
        return "wake"
    import presence
    return "waking" if presence.waking() else ""


def new_cert(b, arg: str, msg: dict) -> str:
    return _ask(b, "certificate", "Its name? (as the site calls it)")


def new_course(b, arg: str, msg: dict) -> str:
    rows = [[(f"In {c['name']}"[:60], f"st:in:{c['id']}")] for c in study.certificates()[:40]]
    _menu(b, "Where does it belong?", rows + [[("On its own", "st:in:own")]], msg)
    return ""


def new_in(b, arg: str, msg: dict) -> str:
    if arg != "own" and study.by_id(arg, "certificate") is None:
        return GONE
    return _ask(b, "course", "Its name?", "" if arg == "own" else arg)


# ---- The shelf -------------------------------------------------------------------------------------------------------
def shelf(b, arg: str, msg: dict) -> str:
    d = study.load()
    rows, lines = [], ["The shelf"]
    for c in study.certificates():
        some = study.courses(c)
        have = f"{len(some)} of {c['total']} courses" if c["total"] >= max(1, len(some)) else study.count(len(some), "course")
        lines.append(f"· {c['name']} — {have}, {study.spent(c, d)}")
        rows.append([(c["name"][:60], f"st:cert:{c['id']}")])
    for c in study.courses(None):
        lines.append(f"· {_course_row(c, d)}")
        rows.append([(c["name"][:60], f"st:course:{c['id']}")])
    if not rows:
        lines.append("Nothing is on it yet.")
        rows = [[("New", "st:new")]]
    _menu(b, "\n".join(lines), rows[:90], msg)
    return ""


def _course_row(c: dict, d: dict) -> str:
    return (f"{c['name']} — {study.spent(c, d)}" + (" (done)" if c["done"] else "")
            + (" (open)" if d["open"].get("course") == c["id"] else ""))


def shelf_cert(b, arg: str, msg: dict) -> str:
    c = study.by_id(arg, "certificate")
    if c is None:
        return "That one is not on the shelf any more — /study for the shelf as it stands."
    d, some = study.load(), study.courses(c)
    lines = [c["name"]] + ([f"· {_course_row(x, d)}" for x in some] or ["No course in it yet."])
    _menu(b, "\n".join(lines), [[(x["name"][:60], f"st:course:{x['id']}")] for x in some[:90]] + [
        [("Number of courses", f"st:total:{c['id']}"), ("The shelf", "st:shelf")]], msg)
    return ""


HOW_MANY = "How many courses does it have? A number — or \"skip\"."


def shelf_total(b, arg: str, msg: dict) -> str:
    if study.by_id(arg, "certificate") is None:
        return "That one is not on the shelf any more — /study for the shelf as it stands."
    return _ask(b, "total", HOW_MANY, arg)


def shelf_course(b, arg: str, msg: dict) -> str:
    c = study.by_id(arg, "course")
    if c is None:
        return "That one is not on the shelf any more — /study for the shelf as it stands."
    _menu(b, _course_row(c, study.load()), [[("Open", f"st:open:{c['id']}"), ("Course done", f"st:done:{c['id']}")],
                                            [("The shelf", "st:shelf")]], msg)
    return ""


def shelf_open(b, arg: str, msg: dict) -> str:
    c = study.by_id(arg, "course")
    if c is None:
        return "That one is not on the shelf any more — /study for the shelf as it stands."
    study.set_open(c)
    _send(b, f"Opened: {study.where(c)}.")
    panel(b)
    return ""


def course_done(b, arg: str, msg: dict) -> str:
    c = study.by_id(arg, "course")
    if c is None:
        return "That one is not on the shelf any more — /study for the shelf as it stands."
    why = _can_start(b)
    if why:
        return why
    if c["done"]:
        return DONE
    if b.lock.locked():
        return MID_REPLY
    study._write_json(c["path"] / "place.json", dict(c["place"], id=c["id"], name=c["name"], kind="course",
                                                     done=study.now().isoformat(timespec="seconds")))
    d = study.load()
    if d["open"].get("course") == c["id"]:  # it is behind the keeper: its certificate stays open, for the next one
        d["open"] = {"cert": c["up"]["id"], "course": ""} if c["up"] else {}
        study.save(d)
    _send(b, f"Marked done: {c['name']}. They're writing its pages now.")
    bell = study.done_line(c, d)
    return quiet_turn(b, "done", bell, {"cert": c["up"]["id"] if c["up"] else "", "course": c["id"]}, above=(study.done_above(c, bell), []))


# ---- Start: where, then the pieces ------------------------------------------------------------------------------------
def start(b, arg: str, msg: dict) -> str:
    why = _can_start(b)
    if why:
        return why
    course = study.opened()[1]
    if course is None:
        return NO_COURSE
    rows = [[(m["name"][:60], f"st:mod:{m['id']}")] for m in study.modules(course)[::-1][:6]]
    if not rows:  # nothing to press yet: asked at once
        return _ask(b, "module", f"Where are you in {course['name']}? Name it as the course does — the module, e.g. \"Module 1\".", course["id"])
    _menu(b, f"Where are you in {course['name']}? Press one — or New place to name another.", rows + [[("New place", "st:newmod")]], msg)
    b._study_menu, b._study_nudged = True, False  # what is typed now is the friend's: said once, with the button's name
    return ""


def start_new(b, arg: str, msg: dict) -> str:
    course = study.opened()[1]
    if course is None:
        return NO_COURSE
    return _ask(b, "module", "Name it as the course does — the module, e.g. \"Module 1\".", course["id"])


def start_in(b, arg: str, msg: dict) -> str:
    m = study.by_id(arg, "module")
    if m is None:
        return GONE
    return _can_start(b) or begin(b, m, "start", msg)


def begin(b, module: dict, how: str, msg: dict | None = None) -> str:
    """The pieces are taken from here: the ones a cancelled start kept in this module, the keeper's folder on the PC, then
    what the keeper sends."""
    with study._LOCK:
        d = study.load()
        kept = d["kept"].pop(module["id"], [])
        d["ask"], d["taking"] = {}, {"module": module["id"], "how": how, "pieces": kept, "t": time.time()}
        study.save(d)
    got, files, said = study.take_inbox(module)
    if files:
        _add(got)
        _send(b, f"Taken from the study folder: {study.count(files, 'file')}.")
    for line in said:
        _send(b, line)
    panel(b, msg)
    return ""


def more(b, msg: dict) -> str:
    m = study.sit_module(study.sitting())
    if study.load()["taking"]:
        panel(b)
        return ""
    return begin(b, m, "more") if m else "The module's folder is not where it was — nothing can be kept in it."


def _add(pieces: list[dict]) -> dict:
    with study._LOCK:
        d = study.load()
        if d["taking"]:
            d["taking"].setdefault("pieces", []).extend(pieces)
            d["taking"]["t"] = time.time()
            study.save(d)
        return d["taking"]


def cancel(b) -> str:
    with study._LOCK:
        d = study.load()
        t = d["taking"]
        d["taking"] = {}
        n = len(t.get("pieces") or [])
        if n:
            d["kept"].setdefault(t["module"], []).extend(t["pieces"])
        study.save(d)
    if study.talk():
        b._study_under = "short"  # the sitting's panel became the taking one: anew, when a sitting goes on
    m = study.by_id(t["module"], "module")
    first = "The sitting goes on." if t.get("how") == "more" else "Nothing started."
    if not n:
        return first
    at = study.where(m) if m else "their folder"
    return f"{first} The {n} pieces you sent are kept in {at}." if n > 1 else f"{first} The piece you sent is kept in {at}."


def all_in(b, msg: dict, sure: bool = False) -> str:
    """That's all: the sitting starts, or what came goes to the friend in the one that is on."""
    d = study.load()
    t, s = d["taking"], d["sitting"]
    pieces = t.get("pieces") or []
    if s:
        if pieces and b.lock.locked():
            return MID_REPLY
        stopped = read_unread(b, s["module"])
        if stopped:
            return stopped
        with study._LOCK:
            d = study.load()
            pieces = d["taking"].get("pieces") or []
            d["taking"] = {}
            d["sitting"]["pieces"] = d["sitting"]["pieces"] + pieces
            study.save(d)
        if not study.talk():
            panel(b, msg)
        n = len(pieces) + len(study.late(d["sitting"], b.history))  # a picture given before its words were read: its words are new
        if study.talk():
            _reading(b, n, msg)
        if n:
            engine_turn(b, study.more_line(n), "more pieces",
                        away="(their brain is away — the pieces are kept; they come to them with your next message)",
                        mid="(they were mid-reply — the pieces reach them with your next message)")
        return ""
    if not pieces and not sure:
        _menu(b, "No pieces yet. Start without any?", [[("Yes, start", "st:yes"), ("Keep sending", "st:keep")]], msg)
        return ""
    why = _can_start(b)
    if why:
        return why
    if b.lock.locked():
        return MID_REPLY
    m = study.by_id(t["module"], "module")
    if m is None:
        study.update(taking={})
        return "The module's folder is not where it was — nothing started."
    settle_owed(b)
    stopped = read_unread(b, m["id"])
    if stopped:
        return stopped
    pieces = study.load()["taking"].get("pieces") or []
    study.start(m, pieces)
    if study.talk():
        _reading(b, len(pieces), msg)
    else:
        panel(b, msg)
    engine_turn(b, study.opening_line() if pieces else study.opening_bare_line(), "a sitting's opening",
                away="(their brain is away — the sitting is on; the pieces reach them with your next message)",
                mid="(they were mid-reply — the sitting is on; the pieces reach them with your next message)")
    return ""


# ---- the engine's turns -----------------------------------------------------------------------------------------------
def _turn(b, text: str, marks: dict, what: str, quiet: bool = False, wait: float = 0, spark: bool = False,
          pictures: list | None = None) -> tuple[str | None, str]:
    """One engine turn in the visit, as a trip's wrap-up is (a bare turn, kept in the history, the whole tool list): (the friend's
    words, "") — "" when they rested — or (None, "mid" | "away"). Their words go to the keeper as their message; a spark's, as a
    spark's."""
    import chat
    if not (b.lock.acquire(timeout=wait) if wait > 0 else b.lock.acquire(blocking=False)):
        return None, "mid"
    events: list = []
    over = threading.Event()
    before, jrun, watch = len(b.history), None, None  # known before anything can raise: a fault never empties the visit
    study.HERE.on = bool(study.sitting())
    try:
        if study.talk():
            watch = _watch(b)
        if not b.history:  # an empty room: the last visit's last turns ride at the door, as with a message of the keeper's
            b.carry_in()
        before = len(b.history)
        if not quiet and not spark:
            threading.Thread(target=b._typing, args=(over,), daemon=True).start()
        jrun = b._jf_run_start("the study: " + what)
        marks = dict(marks, _engine=True, _engine_label=study.LABEL)
        chat.one_turn(b.history, text, images=pictures or None, on_event=lambda k, p: events.append((k, p)), mode=b.TAG,
                      think_retries=0, think_remind=False, bare=True, marks=marks)
        study.mark_steps(b.history, marks["_study"])
        b._checkpoint()
        # what was said to the keeper — not the reason a do_nothing gives, nor the "(…)" of a turn with no words
        said = "\n\n".join(str(t["content"]).strip() for t in b.history[before:] if t.get("role") == "assistant"
                           and not t.get("_engine") and str(t.get("content") or "").strip() not in ("", "(…)"))
    except KeyboardInterrupt:
        del b.history[before:]
        raise
    except Exception as e:  # noqa: BLE001 — the brain away, or the turn raising: nothing here ends the visit
        _log(f"the study's turn ({what}) didn't run — {type(e).__name__}: {e}")
        del b.history[before:]
        return None, "away"
    finally:
        study.HERE.on = False
        over.set()
        if watch:
            _watch_end(b, watch)
        try:
            b._jf_run_end(jrun, False)
        except Exception:  # noqa: BLE001
            pass
        b.lock.release()
    b.last_activity = time.time()
    if study.QUIET and study.talk():
        study.QUIET["stopped"] = any(k == "stopped" for k, _ in events)
        if not study.QUIET.get("refused"):  # one cut or turned down before the study saw it
            study.QUIET["refused"] = next((str(p["result"]) for k, p in reversed(events) if k == "tool" and p.get("name") == "write_study_page"
                                           and not str(p["result"]).startswith("written: ")), "")
    tokens = next((p for k, p in events if k == "tokens"), None)
    if tokens:  # the pieces are large: the fold after the keeper's next message measures from here
        b.last_tokens = tokens
    for n in (str(p) for k, p in events if k == "note"):
        (b.notice if quiet else (lambda s: b._try_send(s, markdown=False)))("⚠ " + n)
    if said:
        (b._send_spark if spark else b.notice if quiet else b._send_reply)(said)
    _after(b)
    return said, ""


def _watch(b) -> list:
    """STUDY_TALK: the keeper's /stop looked for while the friend writes, as around a turn of the keeper's (telegram.turn, TURN_STOP)."""
    import ollama_client
    if not getattr(config, "TURN_STOP", False):
        return []
    ollama_client._TL.turn_began = time.time()
    with b._stop_lock:
        b._turns_now += 1
    try:
        return [b._stop_watch_start()]
    except Exception as e:  # noqa: BLE001 — the turn runs without it
        _log(f"(/stop: {type(e).__name__}: {e})")
        return [None]


def _watch_end(b, watch: list) -> None:
    import ollama_client
    try:
        b._stop_watch_end(watch[0])
    except Exception as e:  # noqa: BLE001
        _log(f"(/stop: {type(e).__name__}: {e})")
    ollama_client._TL.turn_began = None
    with b._stop_lock:
        b._turns_now = max(0, b._turns_now - 1)


def engine_turn(b, text: str, what: str, away: str, mid: str, kept: str = "") -> bool:
    """An engine turn of the sitting that is on, with what is due above it. kept: the line as the house keeps it, when it
    differs. False when it did not run — the keeper is told why."""
    if study.talk():
        b._study_under = getattr(b, "_study_under", "") or "short"
    s = study.sitting()
    marks, pictures = _above(b, s, text, kept)
    said, why = _turn(b, text, marks, what, pictures=pictures)
    if said is None:
        _send(b, mid if why == "mid" else away)
        return False
    study.rode(s, b.history)
    return True


def _above(b, s: dict, text: str, kept: str = "") -> tuple[dict, list]:
    """What is due above an engine turn of that sitting, as its keys, and the pictures with it."""
    marks = study.above(s, b.history)
    n = len(marks.get("_study_pieces") or [])
    pictures = study.eyes(s, marks)
    if pictures:
        marks["_study_eyes"] = len(pictures)
    if n:
        marks["_study_kept"] = study.stand_in(s, n) + "\n\n" + (kept or text)
    elif kept and kept != text:
        marks["_study_kept"] = kept
    return marks, pictures


NOT_RUN = {"mid": MID_REPLY, "away": "(their brain is away — nothing changed; press again when it is back)"}


def explain(b, msg: dict) -> str:
    engine_turn(b, study.explain_line(), "Explain back", **NOT_RUN)
    return ""


def quiz(b, msg: dict) -> str:
    s = study.sitting()
    m = study.sit_module(s)
    old = study.due(m["up"] if m else None)
    if not old and not s["pieces"]:
        return "There is nothing to ask from: no pieces in this sitting, and no older question is due."
    study.change(s["id"], quiz={"got": {}, "due": [{k: q[k] for k in ("key", "question", "module")} for q in old]})
    text, kept = study.quiz_line(s, old)
    if not engine_turn(b, text, "Quiz me", kept=kept, **NOT_RUN):
        study.change(s["id"], quiz=s.get("quiz") or {})
    return ""


def quiet_turn(b, kind: str, bell: str, ids: dict, quiet: bool = False, wait: float = 0, above: tuple = ({}, [])) -> str:
    """The friend's turn for their pages after Stop or Course done: (what they wrote), for the keeper. The state changed already: a
    brain that is away only means the turn did not happen, and the keeper is told. above: the pieces, when the turn is given
    again; at Course done, the friend's own pages."""
    study.QUIET.clear()
    study.QUIET.update(ids, kind=kind, wrote=[])
    study.QUIET.pop("refused", None)  # the log's: what the house said the time before, not in this turn
    try:
        said, why = _turn(b, bell, dict(above[0], _study=str(ids.get("id") or "done")), "the quiet turn", quiet=quiet, wait=wait,
                          pictures=above[1])
        wrote, refused = list(study.QUIET["wrote"]), study.refusal(study.QUIET.get("refused") or "")
        stopped = bool(study.QUIET.get("stopped"))
    finally:
        study.QUIET.clear()
    if said is None:
        return ("(they were mid-reply" if why == "mid" else "(their brain is away") + " — the counts are kept, but their quiet turn for " \
               "their pages did not happen)"
    if study.talk():
        offer = not wrote and (stopped or bool(refused))
        _refused(b, kind, ids, "" if wrote else refused, offer)
        if stopped:
            _stop_said(b, quiet)
        if offer:
            line = f"(their page was not written — {'the turn was stopped' if stopped else 'the house refused it: ' + refused})"
            if quiet:  # a notice has no buttons: /study offers the turn while the module has no page
                return line
            _menu(b, line, [[("Ask them again", f"st:again:{ids['id'] if kind == 'stop' else ids['course']}")]])
            return ""
    if not wrote:
        return "(they left their pages as they are)"
    names = wrote[0] if len(wrote) == 1 else ", ".join(wrote[:-1]) + " and " + wrote[-1]
    return f"(they wrote their page{'s' if len(wrote) > 1 else ''} for {names})"


def _stop_said(b, quiet: bool) -> None:
    """The bridge's own line for a turn the keeper stopped, said here before what became of the page — and then not again when the
    poll hands the /stop over (as in read_unread)."""
    import doors
    rec = doors.read_turn_stop(taken=True) or {}
    (_notice if quiet else _send)(b, b._stop_text(rec))
    if b._stop_seen.get(rec.get("by")) == "first":
        b._stop_seen[rec["by"]] = "again"


def _refused(b, kind: str, ids: dict, why: str, offer: bool) -> None:
    """The last refusal kept for the turn given again: a sitting's in its log entry, a course's here (while it is offered)."""
    try:
        if kind == "stop":
            study.note_refused(ids["id"], why)
        else:
            kept = {k: v for k, v in getattr(b, "_study_refused", {}).items() if k != ids["course"]}
            b._study_refused = dict(kept, **({ids["course"]: why} if offer else {}))
    except Exception as e:  # noqa: BLE001 — what became of the page is told all the same
        _log(f"study: {type(e).__name__}: {e}")


def again(b, arg: str, msg: dict) -> str:
    """Ask them again, and Their notes for a module: the friend's quiet turn once more, for a sitting that is over (its pieces above it
    when the visit does not hold them) or a course marked done. Nothing to give again once the page is there, or a later
    sitting."""
    why = _can_start(b)
    if why:
        return why
    if b.lock.locked():
        return MID_REPLY
    course = study.by_id(arg, "course")
    if course:
        kept = getattr(b, "_study_refused", {})
        why = kept.get(arg, "")
        if not course["done"] or arg not in kept and study.read_page(course)[0] != "none":
            return GONE
        _send(b, "They're writing its pages now.")
        bell = study.done_line(course, study.load(), again=why)
        return quiet_turn(b, "done", bell, {"cert": course["up"]["id"] if course["up"] else "", "course": course["id"]},
                          above=(study.done_above(course, bell), []))
    s = study.ended(arg)
    if s is None or study.outdated(s):
        return GONE
    _send(b, "They're writing their notes now.")
    bell = study.over_line(s, again=str(s.get("refused") or ""))
    return quiet_turn(b, "stop", bell, s, above=_above(b, s, bell))


def stop(b, quiet: bool = False, wait: float = 0, first: str = "") -> str:
    """The sitting over: the time in the log, then the friend's quiet turn. quiet: the house closes it (the visit rolling over,
    six hours without a sign of the keeper), so it is counted to the keeper's last sign and said as the house's notices are."""
    if not quiet and b.lock.locked():
        return MID_REPLY
    s = study.stop(to_last=quiet)
    if s is None:
        return ""
    _panel_gone(b, s)
    over = f"The sitting is over: {study.count(s['minutes'], 'minute')}."
    tell = (lambda x: _notice(b, x)) if quiet else (lambda x: _send(b, x))
    if guest(b):  # the friend's quiet turn is not a guest's to sit in
        tell(first + over + " A guest is at the desk, so their quiet turn for their pages did not happen.")
        return ""
    tell(first + over + " They're writing their notes now.")
    return quiet_turn(b, "stop", study.over_line(s), s, quiet=quiet, wait=wait)


def close_left(b) -> None:
    """Before anything of the keeper's is counted as a sign: a sitting left more than STUDY_SITTING_MAX_H hours ago is closed at
    their last sign, and they are told, once, whichever road found it. The friend's quiet turn for it comes after, never in front of
    the keeper's words."""
    study.close_left()
    d = study.peek()
    if d["owed"] and not d["owed"].get("told"):
        if not study.free():
            return
        study.update(owed=dict(d["owed"], told=True))
        _panel_gone(b, d["owed"])
        _notice(b, f"No sign of you in the study for {study.cap('STUDY_SITTING_MAX_H', 6)} hours, so the house closed it at your last one. "
                 f"The sitting is over: {study.count(d['owed']['minutes'], 'minute')}.")


def settle_owed(b, wait: float = 0) -> None:
    """The quiet turn owed for a sitting the house closed. It waits while a guest is here or the friend is mid-reply."""
    s = study.peek()["owed"]
    if not s or guest(b) or b.lock.locked() and not wait:
        return
    study.update(owed={})
    _notice(b, "They're writing their notes now.")
    _notice(b, quiet_turn(b, "stop", study.over_line(s), s, quiet=True, wait=wait))


def close_for_visit(b, quiet: bool = False) -> None:
    """The visit is closing with a sitting on: it stops first, as with Stop."""
    line = ""
    try:
        close_left(b)
        settle_owed(b, wait=3)
        if not study.sitting():
            return
        line = stop(b, quiet=quiet, wait=3) or ""
        if line == MID_REPLY:  # a reply is still in flight: the time is kept, the page waits for no one
            s = study.stop()
            _panel_gone(b, s)
            line = f"The sitting is over: {study.count(s['minutes'], 'minute')}. They were mid-reply, so their quiet turn for their " \
                   "pages did not happen."
    except KeyboardInterrupt:
        _log("the study's quiet turn skipped — the sitting is over")
        return
    if line:
        (_notice if quiet else _send)(b, line)
    b._study_t = 0


# ---- the keeper's messages ------------------------------------------------------------------------------------------------------
NOT_WAITING = ("(that went to them as an ordinary message — the study is not waiting for anything. To begin: /study, then Start a "
               "sitting.)")
NAME_BY_BUTTON = "(that went to them as an ordinary message — to name a new place, press New place first.)"
STOPPED_WAITING = "(the study had stopped waiting for that name — it went to them as an ordinary message. /study to go on.)"
LAPSE_TOLD_S = 3600  # a question this long gone is let go without a word: what the keeper says now is no answer to it


def take(b, msg: dict, text: str, edited: bool) -> bool:
    """A message, before it goes to the friend: a name or a number asked for, or a piece. True when it was taken here — only once
    the state was read cleanly and says so; a fault before that raises, and the bridge sends the message to the friend as on any
    day."""
    b._study_after = None
    seen = {"len": len(text or str(msg.get("caption") or "")), "did": "passed on: a fault"}
    if any(msg.get(k) for k in ("photo", "_batch", "document", "voice", "audio", "sticker") + _VIDEOS):
        seen["file"] = True
    try:
        took = _take(b, msg, text, edited, seen)
        if not took and seen["did"].startswith("taken"):
            seen["did"] = "passed on"  # no number: the question dropped, the words the friend's
        return took
    finally:
        _note("message", **seen)


def _after_it(b, d: dict, text: str, edited: bool, seen: dict, why: str = "") -> None:
    """The message is not the study's. What the house says of that once it has gone to the friend (passed_on): that a question had
    lapsed, or that the study waits for nothing though it was open a moment ago. Nothing for a command or /me, an edit, a guest,
    nor while a call, a trip or a game has the keeper's words."""
    a, line = d["ask"], ""
    if a and a["t"] == getattr(b, "_study_told", None):
        a = {}  # that one was said
    if a:
        seen.update(asked=a["step"], lapsed=why or _lapsed(b, a), age=round(time.time() - a["t"]))
        if time.time() - a["t"] <= LAPSE_TOLD_S:
            line = STOPPED_WAITING
    else:
        try:
            most = float(getattr(config, "STUDY_NUDGE_S", 180) or 0)
        except (TypeError, ValueError):
            most = 180.0
        if 0 <= time.time() - getattr(b, "_study_t", 0) <= most and most > 0 and not getattr(b, "_study_nudged", False):
            line = NAME_BY_BUTTON if getattr(b, "_study_menu", False) else NOT_WAITING
    if (a or line) and not text.startswith("/") and not edited and not guest(b) and not _can_start(b):
        b._study_after = {"line": line, "ask": a, "said": getattr(b, "_exchange_t", None)}


def passed_on(b) -> None:
    """After a message of the keeper's went to the friend on its ordinary road, and was answered: the line _after_it left for it, once."""
    _panel_late(b)
    after, b._study_after = getattr(b, "_study_after", None), None
    if not after or getattr(b, "_exchange_t", None) == after["said"]:  # the bridge's mark of a word between them
        return  # nothing to say, or it did not reach the friend: the keeper was told that
    if after["ask"]:
        b._study_told = after["ask"]["t"]  # remembered here, not in the store: nothing after the turn waits for its lock
    if after["line"]:
        b._study_nudged = True
        _note("line", text=after["line"][:80])
        b._try_send(after["line"], markdown=False)


def _take(b, msg: dict, text: str, edited: bool, seen: dict) -> bool:
    if _command(text):
        elsewhere(b)
    close_left(b)
    d = study.peek()
    ask = asking(b, d)
    seen["did"] = "passed on"
    if not ask and not d["taking"] and not d["sitting"]:
        try:
            _after_it(b, d, text or str(msg.get("caption") or "").strip(), edited, seen)
        except Exception as e:  # noqa: BLE001 — a line less, never the message
            _log(f"study: {type(e).__name__}: {e}")
        return False
    if _me_caption(msg) or not ask and not d["taking"]:
        return False
    why = _not_an_answer(b, msg, ask) if ask and not d["taking"] else ""
    if why:
        elsewhere(b)
        _after_it(b, d, text or str(msg.get("caption") or "").strip(), edited, seen, why)
        return False
    media = any(msg.get(k) for k in ("photo", "_batch", "document") + (_VIDEOS if d["taking"] and study.pictures_on() else ()))
    if not media and (not text or _command(text)):
        return False  # a voice note, a sticker: to the friend as on any day; a command: its own road
    if edited and not d["taking"]:
        return False  # an older message mended is no name, no number
    if guest(b):
        if b.guest_label():
            _waits(b)
            return False  # a guest on this phone: the message is theirs
        _send(b, GUEST)
        seen["did"] = "kept from them: a guest"
        return True
    seen["did"] = "taken: a piece" if d["taking"] else "taken: the number" if ask["step"] == "total" else "taken: a name"
    if not d["taking"] and ask["step"] != "total" and not media:
        seen["name"] = text[:20]
    try:
        if not d["taking"] and ask["step"] == "total":
            return _total(b, ask, "" if media else text)
        if not media and ("\n" not in text or ask) and command_shaped(text):
            _send(b, "(not a command — nothing was sent to them)")
            seen["did"] = "kept from them: not a command"
            seen.pop("name", None)
            _still(b, ask)
            return True
        if d["taking"]:
            return _piece(b, msg, text, edited)
        _name(b, ask, text, media)
        if study.peek()["ask"].get("step") == ask["step"]:  # it is asked still
            seen["did"] = "kept from them: no name"
        return True
    except study.Busy:
        _send(b, BUSY + " — nothing was sent to them")
    except Exception as e:  # noqa: BLE001 — a lost piece is said, never sent to the friend as the keeper's words
        _send(b, STUMBLED.format(why=_why(e)))
    return True


def _command(text: str) -> bool:
    """One of the house's commands, whatever stands under its first line (a letter pasted after /penpal) — while pieces are taken
    a text of several lines is a piece, as ever."""
    if is_command(text):
        return True
    return (command_shaped(text) and text.split(None, 1)[0][1:].split("@", 1)[0].lower() in known_commands()
            and not study.peek()["taking"])


def _not_an_answer(b, msg: dict, ask: dict) -> str:
    """Why a text is no answer to the study's question, though one is asked: ""."""
    import telegram as _tg
    to = msg.get("reply_to_message")  # a reply to the question itself is the clearest answer there is
    return ("a reply to another message" if to and not (ask.get("mid") and to.get("message_id") == ask["mid"]) else "passed on from elsewhere" if any(
        k in msg for k in _tg._FORWARD_KEYS) else "a call is on" if call_live(b) else "")


def _still(b, ask: dict) -> None:
    """The house's own line about the question does not end it."""
    if ask:
        study.update(ask=dict(ask, sent=b.__dict__.get("_sent_n", 0)))


_ME = re.compile(r"/me(?:@\w+)?(?:\s+|$)", re.I)
ME_ALONE = "Write your words after /me."


def _me_caption(msg: dict) -> bool:
    """A picture or a file whose caption begins with /me is the keeper's to the friend, as on any day: the /me taken off, wherever it stands."""
    hit = False
    for m in [msg] + list(msg.get("_batch") or []):
        cap = str(m.get("caption") or "").lstrip()
        if _ME.match(cap):
            m["caption"], hit = _ME.sub("", cap, count=1), True
    return hit


def me(b, said: str) -> bool:
    """/me: the keeper's words to the friend, an ordinary turn (the bridge's own /me runs it). True when it was only the command, with the
    study taking pieces or a sitting on."""
    d = study.peek()
    if said or not (d["taking"] or d["sitting"]):
        return False
    _send(b, ME_ALONE)
    return True


def me_apart(msg: dict) -> bool:
    """While pieces are taken: a /me that came right behind a part of a long paste is not that paste's rest."""
    return bool(_ME.match(str(msg.get("text") or "").lstrip()) and study.peek()["taking"])


def _total(b, ask: dict, text: str) -> bool:
    """The answer about the number of courses: kept; "skip" leaves it as it is. Anything else ends the question, and is a message
    to the friend."""
    cert, word = study.by_id(ask["up"], "certificate"), study.one_line(text).lower().strip(".")
    number = word.isascii() and word.isdigit() and len(word) < 4 and int(word) > 0
    study.update(ask={})
    if cert is None or not number and word != "skip":
        _send(b, NO_NUMBER)
        return False
    if number:
        study.set_total(cert, int(word))
    panel(b)
    return True


def _name(b, ask: dict, text: str, media: bool) -> bool:
    if media:
        _send(b, "A name is typed — that was not taken.")
        _still(b, ask)
        return True
    name = study.one_line(text)
    if not name or len(name) > 200:
        _send(b, "That is no name to keep — type it as the site has it, on one line.")
        _still(b, ask)
        return True
    kind = ask["step"]
    up = study.by_id(ask["up"], "course" if kind == "module" else "certificate") if ask.get("up") else None
    if ask.get("up") and up is None:
        study.update(ask={})
        _send(b, "The place it was for is not on the shelf any more — /study for the shelf as it stands.")
        return True
    node, made = study.make(kind, up, name)
    study.update(ask={})
    if kind == "module":
        _send(b, f"New place: {node['name']}." if made else "That one is on the shelf already — opened it.")
        begin(b, node, "start")
        return True
    study.set_open(node)
    _send(b, f"Made: {node['name']}. It is open now." if made else "That one is on the shelf already — opened it.")
    if made and kind == "certificate":
        _wait_for(b, "total", node["id"], _menu(b, HOW_MANY, []))
    else:
        panel(b)
    return True


def _piece(b, msg: dict, text: str, edited: bool) -> bool:
    if edited:
        _send(b, "That was an edit — the piece stays as it first came. Send it again if it should change.")
        return True
    if study.pictures_on() and _picture(b, msg):
        return True
    if msg.get("document"):
        doc = msg["document"]
        name = Path(doc.get("file_name") or "file").name
        ext = Path(name).suffix.lower()
        got = None
        if ext in study.TEXT_EXTS:
            got = study.decode(b.download(doc["file_id"], max_bytes=study.MAX_FILE_BYTES)[0], ext)
        if got is None:
            _send(b, study.unreadable(name))
            return True
        _keep(b, got, titled=ext not in (".vtt", ".srt"), caption=str(msg.get("caption") or ""))
        return True
    if not text:
        _send(b, "That is a picture, not text the house can read — paste the words instead.")
        return True
    held = getattr(b, "_study_part", None)
    b._study_part = None
    whole = held["text"] + "\n" + text if held else text
    if _wait_s() and _cut(msg, text):  # one of Telegram's cuts of a longer paste: its rest is waited for
        b._study_part = {"text": whole, "t": time.time(), "date": float(msg.get("date") or 0) or time.time()}
        return True
    _keep(b, whole)
    return True


def _keep(b, text: str, titled: bool = True, caption: str = "") -> None:
    t = study.load()["taking"]
    m = study.by_id(t.get("module") or "", "module")
    if m is None:
        _send(b, "The module's folder is not where it was — that piece was not kept.")
        return
    _count_in(b, study.keep_text(m, text, titled, caption))


def _count_in(b, pieces: list[dict]) -> None:
    """New pieces among the ones taken, and the panel's count."""
    late = time.time() - float(study.load()["taking"].get("t") or 0) > PANEL_AGAIN_S
    t = _add(pieces)
    study.touch()
    if late:
        panel(b)
    elif t.get("mid"):  # no line for each: the panel's count is the record
        try:
            b.api("editMessageText", chat_id=b.chat_id, message_id=t["mid"], text=taking_text(t),
                  reply_markup=b._pp_markup(TAKING_ROWS))
        except Exception:  # noqa: BLE001
            pass


# ---- a picture as a piece (STUDY_PICTURES) -----------------------------------------------------------------------------------------
_VIDEOS = ("video", "video_note", "animation")
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
WORDS_BACK = 3000
PAST_DROPPING = "That piece is past dropping — it is in the module as it stands."


def _picture(b, msg: dict) -> bool:
    """A photo, an album, a picture file: each one a piece, its words read off it now or before the sitting starts. A file or a
    video that is neither text nor a picture is refused. False: a text, or a text file."""
    for k in _VIDEOS:
        if msg.get(k):
            _send(b, _neither(msg[k].get("file_name") or {"video_note": "a video note"}.get(k, "a video")))
            return True
    items = list(msg.get("_batch") or []) or [msg]
    if not any(m.get("photo") or m.get("document") for m in items):
        return False
    if items == [msg] and Path((msg.get("document") or {}).get("file_name") or "").suffix.lower() in study.TEXT_EXTS:
        return False
    waits = False
    for i, m in enumerate(items):
        if m.get("photo"):
            it, name = m["photo"][-1], "a photo"
        elif m.get("document"):
            it, name = m["document"], Path(m["document"].get("file_name") or "file").name
            if Path(name).suffix.lower() not in PICTURE_EXTS:
                _send(b, _neither(name))
                continue
        else:
            continue
        size = int(it.get("file_size") or 0)
        try:
            data = b"" if size > study.MAX_PICTURE_BYTES else b.download(it["file_id"])[0]
        except Exception as e:  # noqa: BLE001 — this one alone: the others of the album are taken
            _log(f"study: a picture was not fetched — {type(e).__name__}: {e}")
            which = f"Picture {i + 1} of {len(items)}" if len(items) > 1 else "That picture"
            _send(b, f"{which} could not be fetched ({_not_fetched(e)}) — send it again.")
            continue
        if max(size, len(data)) > study.MAX_PICTURE_BYTES:
            _send(b, f"That picture is too large for the house ({max(size, len(data)) / 1048576:.1f} MB) — send a smaller one.")
            continue
        if not study.picture_kind(data):
            _send(b, _neither(name))
            continue
        module = study.by_id(study.load()["taking"].get("module") or "", "module")
        if module is None:
            _send(b, "The module's folder is not where it was — that piece was not kept.")
            return True
        p = study.keep_picture(module, data, str(m.get("caption") or ""))
        _count_in(b, [p])
        waits = waits or _eyes_busy(b)  # one that had to wait: the rest of an album waits with it
        if not waits:
            _send(b, "(reading the picture…)")
            waits = bool(_read(b, module, p))
        if waits:
            _send(b, _later(p))
    return True


def _not_fetched(e: BaseException) -> str:
    why = getattr(e, "reason", e)
    return ("it took too long" if isinstance(why, TimeoutError) or "timed out" in str(why) else
            "Telegram refused it" if isinstance(e, (urllib.error.HTTPError, RuntimeError)) else "the connection dropped")


def _neither(name: str) -> str:
    return f"That is not text or a picture the house can read ({name}) — paste the words instead."


def _later(p: dict) -> str:
    return f"(the picture is kept as piece {p['n']}; its words will be read before the sitting starts)"


def _eyes_busy(b) -> bool:
    """Whether the brain is at something else now: a reply, an afterglow, the night, a wake, a live call (whose next
    answer would wait behind it) — or its door is shut because another program of the house's, or a game, has the card. The
    picture then waits; nothing of the house waits for it."""
    import brain
    import gameguard
    import presence
    if b.lock.locked() or b._glows or (b._night and b._night.is_alive()) or presence.waking() or call_live(b):
        return True
    return brain.api() == "llama" and not brain.awake() and bool(gameguard.playing()[0] or brain.card_held())


def _read(b, module: dict, p: dict) -> str:
    """One picture read — a bare request of the house's, under the visit's lock, no turn of the friend's — its piece written, and the
    result on the phone: "". "away" or "busy" when it was not read now: nothing is changed or said, the picture waits. The lock is
    held no longer than STUDY_READ_WAIT_S and STUDY_READ_TIMEOUT_S together."""
    import ollama_client
    words, cut, why, refused = "", False, "", {}
    if not b.lock.acquire(blocking=False):
        return "busy"
    try:
        picture = base64.b64encode((module["path"] / "pieces" / p["pic"]).read_bytes()).decode("ascii")
        words, cut = ollama_client.read_picture(picture, study.READ_WORDS, study.cap("STUDY_READ_TOKENS", 2000),
                                                study.cap("STUDY_READ_WAIT_S", 20), study.cap("STUDY_READ_TIMEOUT_S", 90))
        why = "" if words.strip() else "nothing came back"
    except ollama_client.BrainUnavailable as e:
        _log(f"study: a picture was not read — {e}")
        if not isinstance(e.__cause__, urllib.error.HTTPError):
            return "busy" if isinstance(e, ollama_client.BrainBusy) else "away"
        why, refused = "the brain refused it", {"refused": True}  # a turn with it would be refused too: never put before the friend's eyes
    except OSError as e:
        why = study._plain_why(e)
    except Exception as e:  # noqa: BLE001 — an answer that is none: this picture's alone, never the sitting's
        _log(f"study: a picture was not read — {type(e).__name__}: {e}")
        why = "nothing came back"
    finally:
        # the door may be open for it: the bridge's idle close counts from here, as from a reply, though it closed once before
        b._picture_at = b.last_activity = time.time()
        b._idle_down_at = 0.0
        b.lock.release()
    rows = [[("Drop it", f"st:drop:{module['id']}-{p['n']}")]]
    if why:
        got = [dict(p, read="failed", **refused)]
        text = f"That picture could not be read ({why}). It is kept as a picture for them to look at; paste the words if you have them."
    else:
        got = study.picture_words(module, p, words)
        words = words.strip()
        if got[0]["read"] == "none":
            text = f"Piece {p['n']}: no words found in that picture. It is kept as a picture for them to look at."
        else:
            text = (f"Piece {p['n']}, read from your picture — it is kept. If the words are wrong, press Drop it and send it again, or paste "
                    "the words:\n\n" + words[:WORDS_BACK] + (f"… ({len(words):,} characters in all)" if len(words) > WORDS_BACK else ""))
        if cut:
            text += "\n\n(the reading stopped at its limit — the picture may hold more)"
    study.was_read(module["id"], p, got)
    _menu(b, text, rows)
    return ""


STOPPED = "(stopped — nothing was given to them yet; the pieces are kept, and That's all reads the pictures that are left)"


def _still_waiting(some: list[dict], why: str) -> str:
    """At That's all, for the pictures that could not be read now."""
    who = "their brain is away" if why == "away" else "their eyes are busy"
    n = [str(p["n"]) for p in some]
    if len(n) == 1:
        return f"({who} — piece {n[0]} is kept; they will see the picture, and its words are read at the next chance)"
    return (f"({who} — pieces {', '.join(n[:-1])} and {n[-1]} are kept; they will see the pictures, and their words are read at the "
            "next chance)")


def read_unread(b, module_id: str) -> str:
    """At That's all: the module's pictures no one has read yet, read first, one by one — whether the friend's eyes are free is asked
    before each, and the first that has to wait ends the asking: the rest wait with it. The keeper's /stop is looked for all the while, and
    taken between two: the line that says so, else ""."""
    todo = study.waiting(study.load(), module_id)
    module = study.by_id(module_id, "module") if todo else None
    if module is None:
        return ""
    _send(b, f"(reading {study.count(len(todo), 'picture')} first…)")
    watch = b._stop_watch_start()
    try:
        for i, p in enumerate(todo):
            why = "busy" if _eyes_busy(b) else _read(b, module, p)
            if why:
                _send(b, _still_waiting(todo[i:], why))
                break
            if watch and watch[2].get("uid") is not None:
                break
    finally:
        b._stop_watch_end(watch)
    uid = watch[2].get("uid") if watch else None
    if uid is None:
        return ""
    if b._stop_seen.get(uid) == "lapsed":
        b._stop_seen[uid] = "again"  # answered here: the poll, handed the same /stop next, has nothing to add
    return STOPPED


def drop(b, arg: str) -> str:
    """Drop it: a picture piece out of the ones taken (or kept from a cancelled start), its files set aside."""
    mid, _, n = arg.rpartition("-")
    module = study.by_id(mid, "module")
    with study._LOCK:
        d = study.load()
        t = d["taking"]
        some = t["pieces"] if t.get("module") == mid else d["kept"].get(mid) or []
        out = [p for p in some if p.get("pic") and n in (str(p["n"]), str(p.get("of")))]
        if not out or module is None:
            return PAST_DROPPING
        study.drop_piece(module, out)
        some[:] = [p for p in some if p not in out]
        study.save(d)
    if t.get("module") == mid:
        _count_in(b, [])
    return f"Dropped: piece {n}. It is set aside in the module's folder and is not shown to them."


def part_check(b, update: dict) -> None:
    """At each update while a part of a long paste is held: its rest goes on to be joined; anything else keeps it first."""
    m = update.get("message") or {}
    text = (m.get("text") or "").strip()
    if _ME.match(text):  # said to the friend between two parts of one paste: the part waits on, its rest still to come
        return
    rest = (bool(text) and not is_command(text) and int((m.get("chat") or {}).get("id") or 0) == b.chat_id
            and abs((float(m.get("date") or 0) or time.time()) - b._study_part["date"]) <= _wait_s())
    if not rest:
        part_flush(b)


def part_flush(b) -> None:
    held, b._study_part = b._study_part, None
    try:
        if study.load()["taking"]:
            _keep(b, held["text"])
    except Exception as e:  # noqa: BLE001
        _send(b, STUMBLED.format(why=_why(e)))


def part_left(b) -> float:
    return _wait_s() - (time.time() - b._study_part["t"])


# ---- the keeper's turns in a sitting ---------------------------------------------------------------------------------------------
def _waits(b) -> None:
    """A guest here with the study open: said once, not at each message."""
    if not getattr(b, "_study_guest_told", False):
        b._study_guest_told = True
        _line(b, GUEST)
        b._try_send(GUEST, markdown=False)


def keeper_marks(b, marks: dict | None, spark: bool = False) -> dict | None:
    """The keys of a turn of the keeper's while a sitting is on: the study's, and its pieces above their words when the visit let
    them go. A spark, a turn the engine made, a guest here, no sitting: as it came."""
    study.HERE.on = False
    old, b._study_eyes = getattr(b, "_study_eyes", []), []  # a turn that failed leaves its pictures waiting: the keeper's own stay
    if old:
        b.attached = [a for a in b.attached if not any(a is x for x in old)]
    if spark or any((marks or {}).get(k) for k in ("_engine", "_engine_made", "_bell")):
        return marks
    close_left(b)
    d = study.peek()
    s = d["sitting"]
    if not s or study.left(s):
        return marks
    if guest(b):
        _waits(b)
        return marks
    b._study_guest_told = False
    study.touch()
    keys = study.above(s, b.history) if not d["taking"] else {"_study": s["id"]}  # /me between pieces: the keeper's words alone
    if keys.get("_table") and (marks or {}).get("_table"):
        keys["_table"] += "\n\n" + marks["_table"]
    b._study_eyes = study.eyes(s, keys)  # the pieces' pictures, before any of the keeper's own
    if b._study_eyes:
        b.attached = b._study_eyes + b.attached
        keys["_study_eyes"] = len(b._study_eyes)
    study.HERE.on = True
    return dict(marks or {}, **keys)


def after_turn(b, marks: dict | None) -> None:
    """After a reply to the keeper: the friend's steps carry the sitting's mark, what rode is known to have ridden, the house's lines."""
    study.HERE.on = False
    if getattr(b, "_study_part", None):  # the reply took its time: a part that waits for its rest waits from now
        b._study_part["t"] = time.time()
    if (marks or {}).get("_study"):
        study.mark_steps(b.history, marks["_study"])
        s = study.sitting()
        if s and study.free():
            study.rode(s, b.history)
        if s and study.talk():
            b._study_under = "short"  # once the turn's last line is out: passed_on, or the poll's tick (/me)
    _after(b)


def _after(b) -> None:
    for line in study.take_said():
        _line(b, line)
        b._try_send(line, markdown=False)


# ---- around it: the fold, a restart, the clock ---------------------------------------------------------------------------
def fold_before() -> dict:
    s = study.sitting()
    return {"id": s["id"], "bell": study.fold_line(s)} if s else {}


def fold_after(info: dict) -> str:
    study.change(info["id"], folded=True)
    return "; a sitting is on: its pieces come back to them with your next message"


def attached_kept(b) -> list:
    """What a restart's stash keeps of the pictures waiting for the friend's eyes: the keeper's own, never a piece's."""
    return [a for a in b.attached if not any(a is x for x in getattr(b, "_study_eyes", []))]


def stash_view(hist: list) -> list:
    """A restart's stash: no piece in it, no page, no line of one — their stand-ins."""
    return [study.kept_view(t) for t in hist]


def restore_line() -> str:
    study.close_left()  # told at the first poll
    d = study.peek()
    if d["taking"]:
        m = study.by_id(d["taking"]["module"], "module")
        return (f"the study is still taking pieces for {study.where(m) if m else 'a module'}, {len(d['taking']['pieces'])} in so far "
                "— /study for the buttons")
    if d["sitting"]:
        return (f"the sitting is still on — {study.sit_where(d['sitting'])}, {study.count(study.sit_minutes(d['sitting']), 'minute')}; its "
                "pieces come back to them with your next message, /study for the buttons")
    return ""


def blocks_other() -> str:
    """A sitting on, or pieces being taken, keeps a trip or a game from starting — one plain line; ""."""
    d = study.peek()
    return BLOCKS if d["sitting"] else BLOCKS_TAKING if d["taking"] else ""


def holds() -> bool:
    """No spark, drift or penpal's arrival starts while a sitting is on (a chart alert still rings)."""
    return bool(study.sitting())


def tick(b) -> None:
    """At each poll: a part held past its wait, a sitting the keeper left, the quiet turn owed for one, the evening bell. The poll never
    stands behind another door's write: whatever has something to write asks study.free() first, and else waits for the next."""
    _panel_late(b)
    if getattr(b, "_study_part", None) and part_left(b) <= 0:
        if not study.free():
            return
        part_flush(b)
    try:
        d = study.peek()
    except ValueError:  # a damaged record: set aside, untouched; the keeper hears of it at the next /study
        if study.free():
            study.load()
        return
    if study.left(d["sitting"]) or d["owed"]:
        if not study.free():
            return
        close_left(b)
        d = study.peek()
        if d["owed"] and not d["sitting"] and not d["taking"]:
            settle_owed(b)
    bell_if_due(b)


def _ask_at() -> tuple[int, int]:
    try:
        h, m = (int(x) for x in str(getattr(config, "STUDY_ASK_AT", "19:00")).split(":"))
        return (h, m) if 0 <= h < 24 and 0 <= m < 60 else (19, 0)
    except (TypeError, ValueError):
        return 19, 0


def _bell_waits(b) -> bool:
    """What a spark waits for (the keeper's quiet, a wake, a game on the card), and a guest, a call, the night, a reply in flight."""
    if guest(b) or call_live(b) or b.lock.locked() or b.quiet_now():
        return True
    if time.time() < getattr(b, "_study_bell_after", 0):
        return True
    import gameguard
    import outbox
    import presence
    return bool(outbox.hold_active() or presence.waking() or gameguard.playing()[0])


def bell_if_due(b) -> str:
    """The evening bell: once a local day from STUDY_ASK_AT, a course open and no sitting started today. The day is written
    down before the friend is asked, so a restart never asks twice."""
    now = study.now()
    if not getattr(config, "STUDY_ASK", False) or not b.chat_id or (now.hour, now.minute) < _ask_at():
        return ""
    if getattr(b, "TAG", "telegram") != "telegram":
        return ""  # one door gives the sparks
    d, today = study.peek(), now.date().isoformat()
    if d["asked_day"] == today or d["taking"] or asking(b, d) or study.sat_today(d) or not study.free():
        return ""
    if study.opened(d)[1] is None or _bell_waits(b):
        return ""
    study.update(asked_day=today)
    text = study.evening_line(d)
    _log("the study's evening bell")
    said, why = _turn(b, text, {"_study": "bell"}, "the evening bell", spark=True)
    if said is None:  # it was not asked: the same evening, a little later
        if study.free():
            study.update(asked_day=d["asked_day"])
        b._study_bell_after = time.time() + (60 if why == "mid" else AWAY_WAIT_S)
        return ""
    return text
