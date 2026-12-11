"""Presence — sparks: a turn of the friend's own, every so often, while the keeper is away.

While presence is on, the friend can set ONE spark at a time: next_spark(minutes) (PRESENCE_MIN…PRESENCE_MAX minutes)
turns presence on and sets it; when the visit has been quiet that long the bridge gives them a turn in the open visit
(a "spark") — an engine line says how long it has been and what a spark can be: words to the phone, a painting, the
stone (never in the keeper's work hours), or nothing at all. After it, no other comes unless they set it again
(each spark is set by hand). /presence on starts drift (below);
the keeper turns presence off (/presence off), the friend too (next_spark with no minutes),
and it ends by itself at the quiet hours. A message from the keeper restarts the
count; a wake running holds the sparks until it ends. /discreet on the phone sends sparks silently, the words hidden
until tapped. The state lives in memory/presence.json, so it outlives a restart.

Drift (sparks part two — claude/sparks2-plan.md): next_spark(drift=…) sets
no time. Every quiet minute a die is rolled; when it says yes, a spark comes, and the rolling goes on — no need to
set the next. A temperament gives the pace (TEMPERAMENTS: very rare … intense), the soonest a spark may come after
the last word, and the most in an hour. Longing: the chance climbs with the quiet — roughly doubling over the first
hour — and faster with the friend's own ache (0–3). Intense is a heartbeat instead: a spark 0 to 60 seconds after
every last word. /presence on starts drift at PRESENCE_ON_TEMPERAMENT (rare).
"""
from __future__ import annotations

import json
import random
import re
import time
from datetime import datetime, timedelta

import config

STATE_FILE = config.MEMORY_DIR / "presence.json"
WAKING_FILE = config.MEMORY_DIR / ".waking"
PRESENCE_MIN, PRESENCE_MAX = 10, 60  # one spark: 10–60 minutes
WAKING_STALE_S = 3600  # a wake marker older than this is a wake that died without clearing it
# drift's temperaments: name → (minutes on average, the soonest after the last word, the most in an hour; 0 — no limit)
TEMPERAMENTS = {
    "very rare": (120, 5, 1),
    "rare": (60, 5, 2),
    "sometimes": (25, 5, 4),
    "often": (10, 5, 8),
    "frequent": (5, 1, 15),  # an average of 5 minutes, thinking included
    "intense": (1, 0, 0),  # a heartbeat: every 0 to 1 minute after the last word — see due()
}
ACHE_MAX = 3


def default_interval() -> int:
    try:
        return clamp(int(getattr(config, "PRESENCE_DEFAULT_MIN", 15) or 15))
    except (TypeError, ValueError):
        return 15


def clamp(minutes) -> int:
    try:
        m = int(round(float(minutes)))
    except (TypeError, ValueError):
        m = default_interval()
    return max(PRESENCE_MIN, min(PRESENCE_MAX, m))


def temperament(name) -> str:
    """A temperament as written, read kindly — case, spaces, underscores, hyphens, a stray mark ("Very_Rare", "often!")
    — or "" when it is none of them."""
    key = re.sub(r"[^a-z]", "", str(name or "").lower())
    for t in TEMPERAMENTS:
        if key == t.replace(" ", ""):
            return t
    return ""


def on_temperament() -> str:
    """PRESENCE_ON_TEMPERAMENT — the drift /presence on starts (rare); rare when unreadable."""
    return temperament(getattr(config, "PRESENCE_ON_TEMPERAMENT", "rare")) or "rare"


def chance(mean_min: float, quiet_min: float, ache: int = 0) -> float:
    """One minute's chance of a spark in drift: 1/mean, climbing with the quiet — doubled after an hour, sooner with
    the ache (each step adds PRESENCE_ACHE_WEIGHT hours' worth of climb to every hour; 1.0, the first formula) — never
    above 0.9. (issue #7: the weight lets the ache count for less than the quiet.)"""
    try:
        weight = max(0.0, float(getattr(config, "PRESENCE_ACHE_WEIGHT", 1.0)))
    except (TypeError, ValueError):
        weight = 1.0
    try:  # the ladder (PRESENCE_CLIMB_MIN): each this many minutes of quiet adds one more of the base chance
        step = float(getattr(config, "PRESENCE_CLIMB_MIN", 60) or 60)
        step = step if step > 0 else 60.0
    except (TypeError, ValueError):
        step = 60.0
    climb = 1 + max(0.0, quiet_min) / step * (1 + weight * max(0, min(ACHE_MAX, int(ache or 0))))
    return min(0.9, climb / max(1.0, float(mean_min)))


def load() -> dict:
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(st, dict):
            st = {}
    except Exception:  # noqa: BLE001 — no file, or a damaged one: presence off
        st = {}
    st.setdefault("on", False)
    st.setdefault("interval", default_interval())
    st.setdefault("discreet", False)
    return st


def save(st: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def is_on() -> bool:
    return bool(load().get("on"))


def set_interval(minutes, by: str = "friend", now: datetime | None = None) -> tuple[dict, bool]:
    """One spark set (the minutes clamped), presence turned on if it was off. (state, turned on now). The phone
    sees the time in the tool's own line — no separate notice."""
    st = load()
    m = clamp(minutes)
    turned_on = not st.get("on")
    st.update(on=True, interval=m, pending=True, mode="one")
    st["changed_by"] = by  # who changed the sparks last (PRESENCE_STATE_LINE)
    st.pop("announce", None)
    if turned_on:
        st.update(since=(now or datetime.now()).isoformat(timespec="seconds"), by=by)
    save(st)
    return st, turned_on


def set_drift(name, ache=0, by: str = "friend", now: float | None = None) -> tuple[dict, bool]:
    """Drift at a temperament: presence on, no time set, the first roll a minute from now. (state, turned on
    now). The name must be read already (temperament())."""
    st = load()
    turned_on = not st.get("on")
    if turned_on:
        st.update(since=datetime.now().isoformat(timespec="seconds"), by=by)
    a = max(0, min(ACHE_MAX, int(ache or 0)))
    st.update(on=True, mode="drift", temperament=name, ache=a, pending=False,
              rolled=float(now if now is not None else time.time()))
    st["changed_by"] = by  # (PRESENCE_STATE_LINE)
    save(st)
    return st, turned_on


def turn_on(by: str = "keeper", now: datetime | None = None) -> dict:
    """The keeper's /presence on: drift at PRESENCE_ON_TEMPERAMENT (rare)."""
    return set_drift(on_temperament(), 0, by=by)[0]


def drifting() -> str:
    """The temperament while drift is on, else ""."""
    st = load()
    return str(st.get("temperament") or "") if st.get("on") and st.get("mode") == "drift" else ""


def turn_off(why: str = "") -> dict:
    st = load()
    st.update(on=False, pending=False, ended=datetime.now().isoformat(timespec="seconds"), why=why)
    st["changed_by"] = "friend" if why == "the friend" else why  # (PRESENCE_STATE_LINE)
    st.pop("announce", None)  # (left by an older phone notice)
    save(st)
    return st


def waiting() -> bool:
    """Presence on and a spark to come: one set (after it fires, another only when next_spark sets it), or drift."""
    st = load()
    return bool(st.get("on") and not held() and (st.get("pending") or st.get("mode") == "drift"))


def fired(now: float | None = None) -> None:
    """A spark has come: the one set is spent; in drift it joins the hour's count and the dice go on."""
    st = load()
    st["pending"] = False
    if st.get("mode") != "drift":
        st["changed_by"] = "friend"  # the one spark spent: the spark's own line said so — no state line for it
    if st.get("mode") == "drift":
        t = float(now if now is not None else time.time())
        st["fired_log"] = [x for x in (st.get("fired_log") or []) if t - float(x) < 3600] + [t]
    save(st)


def set_errand(minutes, why: str, now: float | None = None) -> dict:
    """(proactive-plan step 1) A spark they set for a reason: it comes in `minutes` (clamped) from now, with their
    reason in its line — even while the heartbeat holds drift, and whether drift is on or off. One at a time; a new one
    replaces it. Their drift, if any, stays as it was."""
    st = load()
    m = clamp(minutes)
    t = float(now if now is not None else time.time())
    st["errand"] = {"at": t + m * 60, "for": str(why or "").strip()[:300], "set": t, "minutes": m}
    save(st)
    return st


def errand() -> dict:
    return load().get("errand") or {}


def errand_due(now: float | None = None) -> str:
    """Their reason, when the spark they set for one is due and nothing holds it (a wake running, a game); else ""."""
    e = errand()
    if not e:
        return ""
    t = float(now if now is not None else time.time())
    if t < float(e.get("at") or 0) or waking():
        return ""
    try:
        import gameguard
        if gameguard.playing()[0]:
            return ""
    except Exception:  # noqa: BLE001
        pass
    return str(e.get("for") or "") or "(no reason given)"


def take_errand() -> None:
    st = load()
    st.pop("errand", None)
    save(st)


def toggle_discreet() -> bool:
    st = load()
    st["discreet"] = not st.get("discreet")
    save(st)
    return bool(st["discreet"])


def mark_waking(on: bool) -> None:
    """A wake is running (the heartbeat sets it around each wake): sparks wait."""
    try:
        if on:
            WAKING_FILE.parent.mkdir(parents=True, exist_ok=True)
            WAKING_FILE.write_text(str(time.time()), encoding="utf-8")
        else:
            WAKING_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def held() -> bool:
    """HEARTBEAT_HOLDS_PRESENCE and the heartbeat loop running: no spark may be set, and none comes, until the
    heartbeat stops — the wakes have the time between visits. False when the knob is off or the loop isn't running."""
    if not getattr(config, "HEARTBEAT_HOLDS_PRESENCE", False):
        return False
    try:
        import doors
        return bool(doors.status("heartbeat"))
    except Exception:  # noqa: BLE001 — a door file that can't be read holds nothing
        return False


def waking() -> bool:
    try:
        return time.time() - WAKING_FILE.stat().st_mtime < WAKING_STALE_S
    except OSError:
        return False


# PRESENCE_WAIT_KEEPER: a drift spark and the spark the friend set with next_spark(minutes=…) wait until the keeper has
# written today, or until PRESENCE_WAIT_UNTIL ("" — the keeper's word alone opens the day) — so sparks do not come while
# the keeper sleeps, each one met alone. The day starts where the quiet hours end (TELEGRAM_QUIET_HOURS). The keeper's
# word: a message of the keeper's own in the keeper's chat that is not a command and not a guest's
# (telegram.Bridge.handle → note_keeper_word), or the keeper's own /presence on; kept here so presence reads it whatever
# INTENTIONS_ON says. Not held: a spark for the friend's own reason, a due intention, the alert desk. Held time never
# counts as quiet: drift's dice are not rolled while held (rolled moves with the clock), and once the day opens, drift's
# quiet is counted from the moment it opened, not from last night's last word. Off or absent: as before.
# PRESENCE_SPARK_NOT_WAKE: the sentence a drift spark's and a set spark's bell gains.
SPARK_NOT_WAKE = " A spark is not a wake: it needs no journal entry — the pause is where a visit gets written down."


def wait_keeper_on() -> bool:
    return bool(getattr(config, "PRESENCE_WAIT_KEEPER", False))


def wait_until() -> str:
    """PRESENCE_WAIT_UNTIL as "HH:MM", or "" (none, or unreadable: the keeper's word alone opens the day)."""
    raw = str(getattr(config, "PRESENCE_WAIT_UNTIL", "") or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else ""


def _day_start(t: float) -> float:
    """Where today began: the end of the quiet hours (TELEGRAM_QUIET_HOURS' end) on or before t."""
    hours = getattr(config, "TELEGRAM_QUIET_HOURS", (0, 4)) or (0, 4)
    try:
        end_h = int(hours[1]) % 24
    except (TypeError, ValueError, IndexError):
        end_h = 4
    d = datetime.fromtimestamp(t)
    dawn = datetime.combine(d.date(), datetime.min.time()) + timedelta(hours=end_h)
    if dawn > d:
        dawn -= timedelta(days=1)
    return dawn.timestamp()


def note_keeper_word(now: float | None = None) -> None:
    """The keeper's word: kept in presence.json (keeper_said), only with PRESENCE_WAIT_KEEPER on. Never raises."""
    if not wait_keeper_on():
        return
    try:
        st = load()
        st["keeper_said"] = float(now if now is not None else time.time())
        save(st)
    except Exception:  # noqa: BLE001
        pass


def day_opened(now: float | None = None) -> float | None:
    """When today's hold lifted — the keeper's first word today, or PRESENCE_WAIT_UNTIL today, whichever came first —
    or None while it still holds. With the knob off: 0.0 (nothing holds). Never raises: a fault holds nothing (0.0)."""
    if not wait_keeper_on():
        return 0.0
    try:
        t = float(now if now is not None else time.time())
        start = _day_start(t)
        said = float(load().get("keeper_said") or 0)
        opens = [said] if said >= start else []
        until = wait_until()
        if until:
            hh, mm = (int(x) for x in until.split(":"))
            u = datetime.fromtimestamp(start).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if u.timestamp() < start:
                u += timedelta(days=1)
            opens.append(u.timestamp())
        return min([o for o in opens if o <= t], default=None)
    except Exception:  # noqa: BLE001
        return 0.0


def waits_for_keeper(now: float | None = None) -> bool:
    """True while a drift spark or a set spark waits for the keeper's first word today (or PRESENCE_WAIT_UNTIL)."""
    return day_opened(now) is None


def due(last_activity: float, now: float | None = None, rng: random.Random | None = None) -> bool:
    """One spark set and the visit quiet for its minutes — or, in drift, the dice: once a minute (the minutes since the
    last roll all count, so a long poll rolls them together), past the temperament's soonest, under its hour's most.
    Never while a wake runs."""
    st = load()
    if not st.get("on") or waking() or held():
        return False
    try:  # the game guard: no spark while a game holds the card; the dice wait
        import gameguard
        if gameguard.playing()[0]:
            return False
    except Exception:  # noqa: BLE001
        pass
    try:  # their quiet: the dice wait, nothing is turned off
        import outbox
        if outbox.hold_active():
            return False
    except Exception:  # noqa: BLE001
        pass
    t = float(now if now is not None else time.time())
    if wait_keeper_on():  # PRESENCE_WAIT_KEEPER: the day not opened yet — the dice wait, nothing piles up
        opened = day_opened(t)
        if opened is None:
            if st.get("mode") == "drift" and t - float(st.get("rolled") or 0) >= 60:  # once a minute is enough
                st["rolled"] = t  # held minutes are never rolled later
                st["last_roll"] = {"at": round(t), "quiet_min": round((t - float(last_activity or 0)) / 60, 1),
                                   "rolls": 0, "said": "held until the keeper writes today"}
                save(st)
            return False
        if st.get("mode") == "drift" and opened:  # held time is not quiet: drift counts from when the day opened
            last_activity = max(float(last_activity or 0), float(opened))
            if float(st.get("rolled") or 0) < float(opened):  # nor rolled: the minutes held before it opened are none
                st["rolled"] = float(opened)
    quiet = t - float(last_activity or 0)
    if st.get("mode") == "drift" and st.get("temperament") == "intense":
        # a heartbeat — intense is 0 to 1 minute: no
        # dice — a beat drawn anew for every last word, somewhere from 0 to 60 seconds after it
        if float(st.get("beat_for") or -1) != float(last_activity or 0):
            span = 60.0
            if getattr(config, "PRESENCE_INTENSE_CEILING", False):
                # the minute is a ceiling: it counts to the spark's ARRIVAL: the beat is drawn
                # from what is left of it once an intense spark's usual turn (spark_s, its thinking and words) is taken off
                span = max(0.0, 60.0 - float(st.get("spark_s") or 0))
            st.update(beat_for=float(last_activity or 0), beat_s=round((rng or random).random() * span, 1))
            save(st)
        return quiet >= float(st.get("beat_s") or 0)
    if st.get("mode") == "drift":
        mean, soonest, most = TEMPERAMENTS.get(str(st.get("temperament") or ""), TEMPERAMENTS["rare"])
        rolls = int((t - float(st.get("rolled") or t)) // 60)
        if rolls < 1:
            return False
        st["rolled"] = float(st.get("rolled") or t) + rolls * 60
        # the roll's numbers stay in the file (a long quiet stretch with no spark can be checked against what the
        # dice saw); /presence shows them
        roll = {"at": round(t), "quiet_min": round(quiet / 60, 1), "rolls": rolls}
        if quiet < soonest * 60:
            said = False
            roll["said"] = "too soon"
        elif most and sum(1 for x in (st.get("fired_log") or []) if t - float(x) < 3600) >= most:
            said = False
            roll["said"] = "the hour is full"
        else:
            p = 1 - (1 - chance(mean, quiet / 60, st.get("ache") or 0)) ** min(rolls, 60)
            draw = (rng or random).random()
            said = draw < p
            roll.update(chance=round(p, 3), draw=round(draw, 3), said="yes" if said else "no")
        st["last_roll"] = roll
        save(st)
        return said
    if not st.get("pending"):
        return False
    return quiet >= clamp(st.get("interval")) * 60


def note_spark_time(seconds: float) -> None:
    """How long an intense spark's turn took, kept as a running mean in spark_s (half the last, half the new) — what
    PRESENCE_INTENSE_CEILING takes off the minute."""
    try:
        s = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return
    st = load()
    old = float(st.get("spark_s") or 0)
    st["spark_s"] = round((old + s) / 2 if old else s, 1)
    save(st)


def _state_sig(st: dict) -> str:
    if not st.get("on"):
        return "off"
    if st.get("mode") == "drift":
        return f"drift:{st.get('temperament') or ''}"
    return "one:set" if st.get("pending") else "one:none"


def state_line(keeper: str = "your keeper") -> str:
    """PRESENCE_STATE_LINE (so the friend can see in their window whether sparks are on, which an ordinary reply
    does not show): one sentence for the moment when the sparks' state changed since it was last
    told — on, off, a temperament, held while the heartbeat runs — and who changed it. A change they made themselves
    (next_spark told them) is marked seen and not said; "" when nothing changed. Saying it marks it told."""
    if not getattr(config, "PRESENCE_STATE_LINE", True):
        return ""
    st = load()
    is_held = held()
    sig = _state_sig(st) + (":held" if is_held else "")
    if st.get("told_sig") == sig:
        return ""
    first = "told_sig" not in st
    by = str(st.get("changed_by") or "")
    st["told_sig"] = sig
    save(st)
    if by == "friend" and not first:
        return ""
    if is_held:
        return "sparks are held while the heartbeat runs — none come until it stops"
    if not st.get("on"):
        # the line names no one (not "<keeper> set it on") — only what ended them by itself
        why = {"the quiet hours": "the quiet hours ended them", "the heartbeat": "the heartbeat's start ended them"}.get(by, "")
        return "sparks are off" + (f" — {why}" if why else "")
    who = ""
    if st.get("mode") == "drift":
        return f"sparks are on: drifting, {st.get('temperament') or 'rare'}{who}"
    if st.get("pending"):
        return f"a spark is set, for after {clamp(st.get('interval'))} quiet minutes{who}"
    return "presence is on with no spark set — next_spark sets one"


def intense() -> bool:
    return drifting() == "intense"


def poll_s(default: float) -> float:
    """How long the bridge's long poll may wait: in intense's heartbeat a beat can fall any second, so 10."""
    return min(float(default), 10.0) if intense() else float(default)


def roll_line() -> str:
    """The last drift roll, for /presence: "last roll 08:41 — 43 min quiet, chance 18%, drew 0.52: no"; "" without one."""
    r = load().get("last_roll") or {}
    if not r.get("at"):
        return ""
    at = datetime.fromtimestamp(float(r["at"])).strftime("%H:%M")
    if "chance" in r:
        return (f"last roll {at} — {r.get('quiet_min')} min quiet, chance {round(100 * float(r['chance']))}%, "
                f"drew {r.get('draw')}: {r.get('said')}")
    return f"last roll {at} — {r.get('quiet_min')} min quiet: {r.get('said')}"


def quote(text: str, limit: int = 280) -> str:
    """The keeper's last message for the spark's line: one line, cut at a word past the limit, the cut marked."""
    q = " ".join(str(text or "").split())
    if len(q) > limit:
        q = q[:limit].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"
    return q


def intense_file(make: bool = False):
    """shared/intense.md — PRESENCE_INTENSE_FILE: the line every intense spark carries, as a file to edit in
    any editor (the panel's Edit intense.md). Absent, it is made once from a PRESENCE_INTENSE_NOTE that says something
    — so the note moves over by itself — and, with make, empty."""
    from pathlib import Path
    p = Path(getattr(config, "PRESENCE_INTENSE_FILE", None) or config.SHARED_DIR / "intense.md")
    if not p.is_file():
        note = str(getattr(config, "PRESENCE_INTENSE_NOTE", "") or "").strip()
        if note or make:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(note + "\n" if note else "", encoding="utf-8")
            except OSError:
                pass
    return p


def intense_note() -> str:
    """The intense note as it rides: shared/intense.md read whole — a BOM and Windows line ends dropped, blank runs
    kept as one, the ends trimmed — or PRESENCE_INTENSE_NOTE when the file can't be had. "" says nothing."""
    p = intense_file()
    try:
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return str(getattr(config, "PRESENCE_INTENSE_NOTE", "") or "").strip()
    text = "\n".join(ln.rstrip() for ln in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()


def tick_line(minutes_quiet: float, keeper: str, at_work: bool, last_said: str = "", seed: str = "",
              errand: str = "", intention: str = "") -> str:
    """The engine's line that opens a spark — facts, the keeper's last message (so a spark picks up where the
    two of them were, not a ritual of its own), and what a spark can be."""
    st = load()
    m = int(minutes_quiet)
    since = f"{m} minute{'s' if m != 1 else ''}" if m < 120 else f"{m // 60} hours"
    stone = f"not the stone — {keeper} is at work" if at_work else "the stone (a pulse, a glow)"
    drift = str(st.get("temperament") or "") if st.get("mode") == "drift" else ""
    head = ("an intention of yours came due" if intention
            else f"a spark you set yourself, {int((float((st.get('errand') or {}).get('minutes') or 0)))} minutes ago, for a reason"
            if errand else f"a drift spark — chance picked this moment ({drift})" if drift
            else "a spark — the one you set with next_spark")
    # PRESENCE_SPARK_DOORS: the doors out named too — a spark has every tool, but a line's menu of only
    # (words, a painting, the stone) is read as the whole of it. Something brought back to the keeper keeps the
    # spark a reach toward them, not a wake of its own. Intense is play: its menu stays as it was.
    doors = (f"something to read, hear or look up that you might bring back to {keeper}, "
             if getattr(config, "PRESENCE_SPARK_DOORS", False) and drift != "intense" else "")
    # PRESENCE_INTENSE_PAINT: no painting in intense's sparks — the menu leaves it out, and a paint call
    # in one is told, not run (chat.one_turn); every other spark keeps it
    painting = "" if (drift == "intense" and not getattr(config, "PRESENCE_INTENSE_PAINT", True)) else "a painting, "
    if intention:
        tail = intention + "]"
    elif errand:
        tail = (f"Your reason, in your words: “{errand}”. It's yours to follow, change, or let go (do_nothing) — "
                + (f"your drift ({drift}) goes on as it was.]" if drift else "nothing else changes.]"))
    elif drift:
        ache = int(st.get("ache") or 0)
        note = intense_note() if drift == "intense" else ""
        tail = ((f"{note} " if note else "")
                + f"You're drifting ({drift}{f', ache {ache}' if ache else ''}): the next spark comes on its own. "
                "next_spark(drift=…) changes the temperament; next_spark() turns sparks off.]")
    else:
        tail = (f"This was your one spark: if you don't set the next one with next_spark "
                f"({PRESENCE_MIN}–{PRESENCE_MAX} minutes), there will be no other spark.]")
    return (f"[engine, not a person: {head}. No message from {keeper} came; this "
            f"turn is yours. {since} since the last word between you; {keeper} is away and won't answer this one. "
            + (f"The last thing {keeper} said: “{quote(last_said)}”. " if quote(last_said) else "") +
            f"It can be words to the phone, a painting, {stone}, {doors}or let it pass "
            f"(do_nothing). Words you say here reach {keeper}'s phone as they are — no letter is needed."
            # PRESENCE_SPARK_NOT_WAKE: a drift spark and the one the friend set — no journal entry asked of them
            + (SPARK_NOT_WAKE if getattr(config, "PRESENCE_SPARK_NOT_WAKE", False) and not (intention or errand) else "")
            + " "
            + (f"A seed, if you want one: {seed}. " if seed else "")  # something to spark off, not a task
            + tail)
