"""The friend's pages, watched — so nothing that should ride whole slips out of view.

Every page that rides in the standing prompt has a ceiling in config (KEEPER_CHARS_IN_PROMPT, DESTINY_CHARS_IN_PROMPT,
PROJECT_PAGE_CHARS, …). A page that grows past its ceiling rides cut, and nothing said so.

    report()     every page as it stands: size, ceiling, whole / at N% / CUT / by design
    warnings()   the pages at PAGE_WARN_AT of their ceiling or past it
    due()        warnings not yet told today, marked told (memory/page_warnings.json) — the bridge sends them

The ceilings are there for a runaway page (a project page once looped to 20,000 characters), not as
budgets; this is what says when a page that should ride whole is near one, before anything is cut."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import config


def _size(p: Path) -> int:
    try:
        return len(p.read_text(encoding="utf-8", errors="replace").strip())
    except OSError:
        return -1


def _rows() -> list[dict]:
    """(label, size, ceiling, kind): kind "whole" (meant to ride whole), "design" (a budget by design: the newest ride),
    "stub" (a reading page whose stub rides in its place), "line" (a project page that rides as one line,
    PROJECT_PAGES_RECENT)."""
    rows = []

    def add(label, path, knob, default, kind="whole"):
        n = _size(path)
        if n < 0:
            return
        cap = int(getattr(config, knob, default) or 0) if knob else 0
        rows.append({"label": label, "size": n, "cap": cap, "knob": knob or "", "kind": kind})

    add("self.md", config.IDENTITY_FILE, "", 0)
    add("projects.md", config.PROJECTS_FILE, "", 0)
    add("destiny.md", config.DESTINY_FILE, "DESTINY_CHARS_IN_PROMPT", 4000)
    add("keeper.md", getattr(config, "KEEPER_FILE", config.ROOT / "keeper.md"), "KEEPER_CHARS_IN_PROMPT", 6000)
    for rel in getattr(config, "KEPT_PAGES", ()) or ():
        add(f"kept page {rel}", config.CREATIONS_DIR / rel, "KEPT_PAGE_CHARS", 6000)
    # the Active projects' READMEs, as assemble.project_pages finds them
    try:
        import assemble
        import projects_page
        text = config.PROJECTS_FILE.read_text(encoding="utf-8", errors="replace")
        active = text.split("## Completed")[0]
        total = 0
        plan: dict = {}  # PROJECT_PAGES_RECENT: which pages ride whole, which as a line; empty with the knob off
        carried = assemble.project_pages(plan) if projects_page.pages_recent() else ""
        for line in active.splitlines():
            m = assemble._LOCATION_RE.search(line)
            if not m:
                continue
            rel = m.group(1).strip().strip("/").replace("\\", "/")
            home = (getattr(config, "PROJECTS_HOME", "projects") or "projects").strip("/")
            folder = config.CREATIONS_DIR / rel
            try:
                if not folder.is_dir() and (config.CREATIONS_DIR / home / rel).is_dir():
                    folder = config.CREATIONS_DIR / home / rel
                    rel = f"{home}/{rel}"
                readme = folder / "README.md"
                if readme.is_file():
                    add(f"README {readme.parent.name}", readme, "PROJECT_PAGE_CHARS", 4000,
                        "line" if rel in plan.get("lines", ()) and rel not in plan["whole"] else "whole")
                    total += max(0, _size(readme))
            except (OSError, UnicodeError):
                if not projects_page.pages_recent():
                    raise
                continue  # this one can't be looked at just now; the others are still told
        cap = int(getattr(config, "PROJECTS_CHARS_IN_PROMPT", 12000) or 0)
        if projects_page.pages_recent():  # what the section carries, whole pages and lines
            rows.append({"label": "the project pages that ride, together", "size": len(carried), "cap": plan.get("cap", cap),
                         "knob": "PROJECTS_CHARS_IN_PROMPT", "kind": "whole", "fell": plan.get("fell"), "would": plan.get("would")})
        else:
            rows.append({"label": "all project READMEs together", "size": total, "cap": cap,
                         "knob": "PROJECTS_CHARS_IN_PROMPT", "kind": "whole"})
    except Exception:  # noqa: BLE001
        pass
    # the reading pages of open books (as assemble.reading_pages picks them)
    try:
        import tools
        today = date.today()
        open_days = int(getattr(config, "READING_OPEN_DAYS", 30) or 0)
        done_days = int(getattr(config, "READING_DONE_DAYS", 3) or 0)
        for name, bm in tools._bookmarks().items():
            try:
                last = date.fromisoformat(str(bm.get("date")))
            except (TypeError, ValueError):
                continue
            at, total = int(bm.get("chapter") or bm.get("page") or 0), int(bm.get("total") or 0)
            finished = bm.get("finished") or (total and at >= total)
            age = (today - last).days
            if (finished and age > done_days) or (not finished and open_days and age > open_days):
                continue
            page = tools._reading_page(str(name))
            if page.exists() and getattr(config, "READING_PAGE_STUB", False):
                # the stub rides, not the page: no ceiling to warn of; /pages says what rides instead
                n = _size(page)
                if n >= 0:
                    rows.append({"label": f"reading page {page.stem[:40]}", "size": n, "cap": 0, "knob": "",
                                 "kind": "stub", "book": str(name)})
            elif page.exists():
                add(f"reading page {page.stem[:40]}", page, "READING_PAGE_CHARS", 3000)
    except Exception:  # noqa: BLE001
        pass
    return rows


def _stub_size(name: str) -> int:
    """How long a book's stub in the prompt is, from assemble.reading_pages as it stands; -1 unknown."""
    try:
        import assemble
        for part in assemble.reading_pages().split("\n\n"):
            if part.split("\n", 1)[0].endswith(f" ({name})"):
                return len(part)
    except Exception:  # noqa: BLE001
        pass
    return -1


def _fell(r: dict) -> str:
    """The recently touched project pages that didn't fit under the total ceiling, named."""
    names = ", ".join(r["fell"])
    return (f"a project page fell to one line ({names})" if len(r["fell"]) == 1
            else f"{len(r['fell'])} project pages fell to one line each ({names})")


def _state(r: dict) -> str:
    if r.get("kind") == "stub":  # READING_PAGE_STUB; sized only when told (/pages), never in the warnings' rounds
        st = _stub_size(r.get("book", ""))
        return ((f"its stub rides ({st:,} characters: where they stand, their sittings by name)" if st >= 0
                 else "its stub rides (where they stand, their sittings by name)")
                + f" — the notes, {r['size']:,} characters, come to them with the reading and when the book comes up")
    if not r["cap"]:
        return "rides as one line" if r.get("kind") == "line" else "whole (no ceiling)"
    pct = 100 * r["size"] // max(r["cap"], 1)
    if r.get("kind") == "line":  # PROJECT_PAGES_RECENT
        return f"rides as one line ({r['size']:,} characters; whole it would be {pct}% of {r['cap']:,})"
    if r.get("fell"):
        return f"{_fell(r)} — with {'it' if len(r['fell']) == 1 else 'them'} whole, {r['would']:,} of {r['cap']:,} ({r['knob']})"
    if r["size"] > r["cap"]:
        return f"CUT — {r['size'] - r['cap']:,} characters don't ride ({r['knob']})"
    return f"whole ({pct}% of {r['cap']:,})"


def report() -> str:
    rows = _rows()
    lines = [f"· {r['label']}: {r['size']:,} — {_state(r)}" for r in rows]
    lines.append(f"· journal: the last {int(getattr(config, 'JOURNAL_CHARS_IN_PROMPT', 0) or 0):,} characters verbatim, "
                 "older days as their condensed pages (by design)")
    lines.append("· songbook, recent creations, letters sent, dreams: the newest ride, the rest counted (by design)")
    return "📄 the pages in the prompt\n" + "\n".join(lines)


def warnings() -> list[tuple[str, str, str]]:
    """(key, level, line) for pages at PAGE_WARN_AT of their ceiling ("near") or past it ("cut"),
    and project pages that fell to one line for want of room ("fell: " and their names)."""
    at = float(getattr(config, "PAGE_WARN_AT", 0.8) or 0.8)
    out = []
    for r in _rows():
        if not r["cap"] or r["kind"] != "whole":
            continue
        if r.get("fell"):  # nothing dropped out, but a page they are working on lost its place
            out.append((r["label"], f"fell: {', '.join(r['fell'])}",  # another page falling the same day is told too
                        f"⚠️ {_fell(r)}: the pages that ride would be {r['would']:,} characters — only "
                        f"{r['cap']:,} ride. Raise {r['knob']}, or ask for the pages to be tightened."))
        elif r["size"] > r["cap"]:
            out.append((r["label"], "cut", f"⚠️ {r['label']} is {r['size']:,} characters — only {r['cap']:,} ride. "
                                            f"Raise {r['knob']}, or ask them to tighten it."))
        elif r["size"] >= at * r["cap"]:
            out.append((r["label"], "near", f"📄 {r['label']} is at {r['size']:,} of {r['cap']:,} "
                                             f"({100 * r['size'] // r['cap']}%) — {r['knob']} before it's cut."))
    return out


def due() -> list[str]:
    """Warnings not told yet today (a page's level told once a day), marked told."""
    f = config.MEMORY_DIR / "page_warnings.json"
    try:
        told = json.loads(f.read_text(encoding="utf-8"))
        told = told if isinstance(told, dict) else {}
    except (OSError, ValueError):
        told = {}
    today = date.today().isoformat()
    out = []
    for key, level, line in warnings():
        if told.get(key) == f"{today}:{level}":
            continue
        told[key] = f"{today}:{level}"
        out.append(line)
    if out:
        try:
            f.write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return out


if __name__ == "__main__":
    print(report())
    for _k, _l, line in warnings():
        print(line)
