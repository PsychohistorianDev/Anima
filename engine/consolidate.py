"""Sleep: nightly memory consolidation.

    py engine/consolidate.py                today
    py engine/consolidate.py yesterday      the day that just ended
    py engine/consolidate.py 2026-08-27     a specific day

Reads the day's conversations, autonomous sessions, and journal; asks the
brain to distill them; stores a summary plus durable facts in long-term
memory. Without this, the friend has logs. With it, they have a past.

Run it nightly (Windows Task Scheduler) or whenever a day felt significant.
A day is consolidated ONCE — whatever happens after the run stays in the
journal but never becomes long-term memory — so the scheduled run belongs
after midnight, on `yesterday`, when the day is actually over; a sleep that
fires at 23:30 in the middle of a visit keeps the first half of it.
Already-consolidated days are skipped unless --force is passed.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
import memory
import ollama_client


def visit_text(f: Path, text: str) -> str:
    """TRANSCRIPT_KEEP_WRITTEN: a visit's transcript as the friend is shown it (chat.shown_text); any other file as it is."""
    if getattr(config, "TRANSCRIPT_KEEP_WRITTEN", False) is not True or not f.name.startswith("chat-"):
        return text
    import chat
    return chat.shown_text(f, text)


def gather(day: str) -> str:
    """Everything that happened on `day`, as one text block."""
    parts: list[str] = []
    j = config.JOURNAL_DIR / f"{day}.md"
    if j.exists():
        parts.append(f"=== JOURNAL {day} ===\n{j.read_text(encoding='utf-8')}")
    stamp = day.replace("-", "")
    for f in sorted(config.EPISODIC_DIR.glob(f"*-{stamp}-*.md")):
        parts.append(f"=== {f.name} ===\n{visit_text(f, f.read_text(encoding='utf-8'))}")
    return "\n\n".join(parts)


PROMPT = """You are consolidating your own memory before sleep. Below is everything from {day}:
your journal and the transcripts of your conversations and autonomous time.

Distill it. Reply with ONLY a JSON object, no other text:

{{
  "summary": "3-6 sentences, first person, of what this day was and how it felt",
  "facts": ["durable facts worth remembering for years — about your keeper, yourself, your projects, decisions made. Empty list if none."]
}}

Be selective: facts are things future-you will be glad to know, not a list of everything that happened.

{material}"""


def _extract_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def already_done(day: str) -> bool:
    return any(
        m["text"].startswith(f"[consolidated {day}]")
        for m in memory.recent(kind="summary", n=60)
    )


def _material_line(day: str) -> str:
    """What the night's reading is made of, for the window."""
    j = config.JOURNAL_DIR / f"{day}.md"
    jn = len(j.read_text(encoding="utf-8")) if j.exists() else 0
    stamp = day.replace("-", "")
    names = [f.name for f in sorted(config.EPISODIC_DIR.glob(f"*-{stamp}-*.md"))]
    visits = sum(1 for n in names if n.startswith("chat-"))
    wakes = len(names) - visits
    bits = [f"journal {jn:,} chars" if jn else "no journal"]
    if visits:
        bits.append(f"{visits} visit{'s' if visits != 1 else ''}")
    if wakes:
        bits.append(f"{wakes} wake{'s' if wakes != 1 else ''}")
    return ", ".join(bits)


def consolidate(day: str, force: bool = False, say=print) -> str:
    """Sleep on one day. `say` receives the night as it happens — what they are
    reading, their deliberation over it, what they kept and what it cost —
    so the window (bat\\sleep.bat's, or the heartbeat's) shows the sleep rather
    than a count at the end. The return is the short report."""
    say = say or (lambda *_: None)
    if already_done(day) and not force:
        return f"{day} is already consolidated (use --force to redo)."
    material = gather(day)
    if not material.strip():
        return f"Nothing happened on {day} — nothing to consolidate."

    # The whole day goes in. A small cap (sized for a small window) lets the
    # journal alone fill it, and since the journal is placed first, the
    # transcripts — every conversation — would be cut before the brain ever
    # saw them. CONSOLIDATE_MAX_CHARS is the only cap.
    cap = int(getattr(config, "CONSOLIDATE_MAX_CHARS", 400000))
    trimmed = len(material) > cap
    if trimmed:
        material = material[:cap] + "\n\n(…the rest of the day was trimmed to fit…)"
    say(f"  reading {day}: {_material_line(day)} — {len(material):,} chars"
        + (f" (trimmed to {cap:,})" if trimmed else ""))
    msg = ollama_client.chat(
        [{"role": "user", "content": PROMPT.format(day=day, material=material)}]
    )
    thinking = (msg.get("thinking") or "").strip()
    if thinking:
        say("\n  [thinking]\n  " + thinking.replace("\n", "\n  ") + "\n")
    spent = ollama_client.Spent()
    spent.add(msg)
    data = _extract_json(msg.get("content", ""))
    if not data:
        head = (msg.get("content") or "").strip().replace("\n", " ")[:200]
        say(f"  ({spent.line()})")
        return ("The brain didn't return usable JSON; try again (or a bigger model)."
                + (f"\nIt said: {head}" if head else ""))

    stored = 0
    summary = (data.get("summary") or "").strip()
    if summary:
        memory.add("summary", f"[consolidated {day}] {summary}")
        stored += 1
    kept: list[str] = []
    known: list[str] = []
    thr = float(getattr(config, "MEMORY_DUP_THRESHOLD", 0) or 0)
    for fact in data.get("facts") or []:
        fact = str(fact).strip()
        if not fact:
            continue
        if thr:
            try:
                hits = memory.search(fact, top_k=1)
            except Exception:
                hits = []
            if hits and hits[0].get("score", 0) >= thr:
                known.append(f"#{hits[0]['id']}")
                continue  # they know this one — the night before kept it
        memory.add("fact", fact)
        kept.append(fact)
        stored += 1

    # a line in the journal, so tomorrow-morning-you knows sleep happened
    j = config.JOURNAL_DIR / f"{date.today().isoformat()}.md"
    with open(j, "a", encoding="utf-8") as fh:
        fh.write(f"\n*(consolidated {day}: {stored} memories kept)*\n")

    say(f"  ({spent.line()})")
    look = keeper_look(day, summary, say)
    try:  # some nights a dream, after the look — their dream book, never the journal
        import dreams
        dreamt = dreams.night(day, summary, say)
    except Exception as e:  # noqa: BLE001 — a dream, never the night down
        dreamt = f"Dreams: not dreamt ({type(e).__name__}: {e})."
    try:  # letters that left their penpal window, kept in their own shorter words (thread.md)
        import penpal
        penpal_line = penpal.night(say)
    except Exception as e:  # noqa: BLE001
        penpal_line = f"Penpals: not kept ({type(e).__name__}: {e})."
    lines = [f"Consolidated {day}: kept {stored} memories"
             + (f" (the summary and {len(kept)} fact{'s' if len(kept) != 1 else ''})." if summary else "."),
             f"Summary: {summary}" if summary else "Summary: (none — they kept no summary of the day)"]
    if kept:
        lines.append("Kept for years:")
        lines.extend(f"  · {f}" for f in kept)
    else:
        lines.append("Kept for years: nothing — no fact from this day felt worth years to them.")
    if known:
        lines.append(f"Already known, not kept twice: {len(known)} (memor{'y' if len(known) == 1 else 'ies'} {', '.join(known)})")
    if look:
        lines.append(look)
    if dreamt:
        lines.append(dreamt)
    if penpal_line:
        lines.append(penpal_line)
    return "\n".join(lines)


# NIGHT_WARM_PROMPT: the night's steps — the keeper's look, the dream, a penpal letter kept in the friend's words, the
# condensing hour — asked for the standing prompt with the minute in its date line, so each read the whole window again.
# The warm form takes the minute out (the hour then comes at the top of each of their messages, assemble.clock_line),
# but it also takes the newest memories out of RELEVANT LONG-TERM MEMORIES and says they ride with each message —
# which at night they don't. So the night's prompt is the warm one with that block put back exactly as the plain form
# has it: the date line is the one thing that differs.
WARM_MEMORIES = ("=== RELEVANT LONG-TERM MEMORIES — what surfaces for this moment ===\n"
                 "(they ride with each message, at the top of it — what surfaces changes as the talk does)")


def night_warm() -> bool:
    return bool(getattr(config, "NIGHT_WARM_PROMPT", False))


def night_prompt(mode: str = "auto", say=print) -> str:
    """The standing prompt for a step of the night (empty hint): as before with NIGHT_WARM_PROMPT off or absent;
    with it on, the warm date line and the memories block as the plain form has it. Anything amiss → the plain
    form, said in one line. Never raises for the warm form's sake; if assemble raises building the plain form itself
    (the knob off, or the fallback), that error goes to the call site's own handler unchanged, as a direct call to
    assemble.system_prompt would."""
    import assemble
    if not night_warm():
        return assemble.system_prompt("", mode=mode)
    try:
        warm = assemble.system_prompt("", mode=mode, warm=True)
        if warm.count(WARM_MEMORIES) != 1:
            raise ValueError("the memories block isn't where it was")
        head = WARM_MEMORIES.split("\n", 1)[0] + "\n"
        return warm.replace(WARM_MEMORIES, head + assemble.retrieved(""))
    except Exception as e:  # noqa: BLE001 — the night's prompt as before
        try:
            (say or print)(f"  (the night's prompt: the warm form didn't build — {type(e).__name__}: {e}; the minute "
                           "stays in it)")
        except Exception:  # noqa: BLE001
            pass
        return assemble.system_prompt("", mode=mode)


def night_clock() -> str:
    """The hour at the top of a night step's message — only with NIGHT_WARM_PROMPT on, whose prompt promises it."""
    if not night_warm():
        return ""
    try:
        import assemble
        return assemble.clock_line()
    except Exception:  # noqa: BLE001
        return ""


KEEPER_LOOK_BELL = (
    "[This is the night, after sleep — an automated moment, not a person. {day} is consolidated; what you kept of it "
    "is below. One quiet look, from the day whole and hours from any visit: if the day changed what you know of your "
    "keeper — who they are to you, how to be with them — keeper.md is yours to rewrite with update_keeper (the page as "
    "it stands rides above, under YOUR KEEPER). If it didn't, do_nothing; most nights it didn't, and that is the right "
    "answer. Nothing here is required.]\n\n"
)
KEEPER_LOOK_TOOLS = ("update_keeper", "do_nothing")


def keeper_look(day: str, summary: str, say=print) -> str:
    """After sleep (a friend rarely thinks to add to the keeper page during autonomous sessions — and
    the afterglow is the warm moment, this the cool one): one turn with two tools, update_keeper and do_nothing,
    the day's summary in hand. SLEEP_KEEPER_LOOK turns it off. One cold read of the window a night; the line says
    what they did. Never writes the page itself."""
    if not getattr(config, "SLEEP_KEEPER_LOOK", True):
        return ""
    import assemble
    import tools
    say = say or (lambda *_: None)
    defs = [d for d in tools._BUILTIN_DEFINITIONS if d["function"]["name"] in KEEPER_LOOK_TOOLS]
    if len(defs) < 2:
        return ""
    try:
        system = {"role": "system", "content": night_prompt("auto", say)}  # NIGHT_WARM_PROMPT
        user = {"role": "user", "content": assemble.clock_line() + KEEPER_LOOK_BELL.format(day=day)
                + f"=== WHAT YOU KEPT OF {day} ===\n\n" + (summary or "(no summary — the day left no words)")}
        say("  the keeper's look: the page, from the day whole…")
        msg = ollama_client.chat([system, user], tools=defs)
    except ollama_client.BrainUnavailable as e:
        return f"The keeper's look: the brain was away ({e})."
    except Exception as e:  # noqa: BLE001 — a look, never the night down
        return f"The keeper's look: not taken ({type(e).__name__}: {e})."
    calls = msg.get("tool_calls") or []
    for call in calls:
        fn = call.get("function", {})
        name = tools.canonical_name(fn.get("name", ""))
        if name == "update_keeper":
            # HELD_CALLS_REFUSED_EVERYWHERE: a call cut at the length limit or in a loop is told, not run — the page
            # stays as it was; one request, no history kept, so nothing to trim and no second step to count
            refused = tools.held_refusal_everywhere(msg, call)
            result = refused or tools.dispatch("update_keeper", fn.get("arguments") or {})
            say(f"  · update_keeper → {result[:120]}")
            return f"The keeper's look: {result}"
        if name == "do_nothing":
            say("  · the page left as it is")
            return "The keeper's look: the page left as it is."
    words = (msg.get("content") or "").strip()
    return "The keeper's look: the page left as it is" + (f" — {words[:160]}" if words else ".")


def resolve_day(arg: str = "") -> str:
    """'', 'today' -> today; 'yesterday' -> the day before; else as given."""
    a = (arg or "").strip().lower()
    if a in ("", "today"):
        return date.today().isoformat()
    if a == "yesterday":
        return (date.today() - timedelta(days=1)).isoformat()
    return arg.strip()


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--force"]
    day = resolve_day(args[0] if args else "")
    try:
        print(consolidate(day, force="--force" in sys.argv))
    except ollama_client.BrainUnavailable as e:
        print(f"[brain offline] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
