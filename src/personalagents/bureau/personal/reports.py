"""Local synthesis. Only provider data determines checklist rows, links and status."""

import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import PersonalError, run_local, save_report
from .github import Work, open_work
from .memory import Note, clean, search

_MODEL = ["/usr/bin/xcrun", "swift", str(Path(__file__).with_name("brief.swift"))]


def check_model() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        run_local([*_MODEL, "--check"])
    except PersonalError:
        return False
    return True


def _plain(value: str, limit: int = 600) -> str:
    # Render untrusted titles, paths and generated prose as literal text, never active Markdown.
    text = re.sub(r"(?i)(?:https?://|www\.)\S+", "[link omitted]", clean(value, limit))
    return re.sub(r"([\\\[\]<>!\x60*_~|&])", r"\\\1", text)


def brief(goal: str, notes: list[Note], *, work: list[dict] | None = None) -> tuple[str, list[str]]:
    data = {"goal": goal, "today": date.today().isoformat(), "notes": [n.text for n in notes], "github": work}
    try:
        raw = run_local(_MODEL, data=json.dumps(data, ensure_ascii=False), timeout=90)
        result = json.loads(raw)
        answer = _plain(result["answer"], 2400)
        steps = [_plain(step, 320) for step in result["steps"][:4]]
        if not answer:
            raise ValueError
        return answer, [s for s in steps if s]
    except (PersonalError, ValueError, KeyError, TypeError, AttributeError):
        raise PersonalError(
            "The on-device model could not prepare a brief. Check Apple Intelligence and Swift."
        ) from None


def _sources(notes: list[Note]) -> list[str]:
    return ["", "## Aside sources", "", *(f"- {_plain(n.path)} · line {n.line}" for n in notes)]


def plan(goal: str) -> Path:
    goal = goal.strip()
    if not goal or len(goal) > 800 or not clean(goal, 800):
        raise PersonalError("Enter a short goal without credentials (up to 800 characters).")
    notes = search([goal])
    answer, steps = brief(goal, notes)
    lines = [f"# Private brief · {date.today()}", "", answer]
    if steps:
        lines += ["", "## Suggested next steps", "", *(f"- [ ] {step}" for step in steps)]
    lines += _sources(notes)
    return save_report("brief", "\n".join(lines) + "\n")


def _relevant(item: Work, notes: list[Note]) -> list[Note]:
    name = item.repo.split("/")[-1]
    pattern = re.compile(r"(?<![\w-])" + re.escape(name if len(name) >= 4 else item.repo) + r"(?![\w-])", re.I)
    return [n for n in notes if pattern.search(n.path + " " + n.text)]


def _context(items: list[Work]) -> list[Note]:
    repos = list(dict.fromkeys(x.repo.split("/")[-1] for x in sorted(items, key=lambda x: x.updated, reverse=True)))
    queries = ["GitHub open pull requests project priorities deadlines"]
    queries.extend(" ".join(repos[i : i + 5]) for i in range(0, min(len(repos), 10), 5))
    return search(queries)


def _bucket(item: Work, notes: list[Note], today: date) -> str:
    if item.role == "review" or item.role.startswith("assigned"):
        return "Requested reviews and assignments"
    if (today - item.updated.date()).days > 90:
        return "Older than 90 days · check relevance first"
    if _relevant(item, notes):
        return "Active work mentioned in Aside"
    return "Other recent work"


def checklist(items: list[Work], notes: list[Note], now: datetime) -> list[str]:
    counts = Counter(x.role for x in items)
    lines = [
        f"# GitHub task list · {now:%Y-%m-%d}",
        "",
        f"{len(items)} unique open items across {len({x.repo for x in items})} repositories "
        f"as of {now:%H:%M %Z}. Read-only review of titles, assignments and pull request status.",
        "",
        f"{counts['review']} review requests · {counts['assigned issue'] + counts['assigned PR']} assignments "
        f"· {counts['my PR']} other authored pull requests · {counts['my issue']} other authored issues",
    ]
    if not items:
        return lines
    groups = {}
    for item in items:
        groups.setdefault(_bucket(item, notes, now.date()), []).append(item)
    if notes:
        focus = [x for x in items if _relevant(x, notes) and (now.date() - x.updated.date()).days <= 90][:5]
        if focus:
            records = [{"item": x.ref, "title": x.title, "next": x.next_step[1]} for x in focus]
            context = [n for n in notes if any(n in _relevant(x, notes) for x in focus)]
            try:
                answer, _ = brief(
                    "In two sentences, suggest which of the listed GitHub items to revisit first and why. "
                    "Use only matching project context. Do not infer deadlines or completion.",
                    context,
                    work=records,
                )
                lines += ["", "## Suggested focus", "", answer]
            except PersonalError:
                lines += ["", "On-device summary unavailable. Project matches below use note titles and text."]
    else:
        lines += ["", "Aside context unavailable. This list uses GitHub data only."]
    for heading, work in sorted(groups.items(), key=lambda pair: _ORDER.index(pair[0])):
        lines += ["", f"## {heading} ({len(work)})", ""]
        for item in work:
            facts = [item.role, f"updated {item.updated.date()}"]
            if item.draft:
                facts.append("draft")
            if item.checks:
                facts.append(f"checks {item.checks.lower()}")
            if item.review:
                facts.append(item.review.lower().replace("_", " "))
            if item.merge:
                facts.append("conflicts" if item.merge == "DIRTY" else item.merge.lower())
            matches = _relevant(item, notes)
            if matches:
                facts.append(f"Aside source {notes.index(matches[0]) + 1}")
            lines += [
                f"- [ ] **{item.next_step[1]}** · [{_plain(item.ref)}]({item.url})",
                f"  {_plain(item.title)}  ",
                f"  {' · '.join(facts)}",
            ]
    if notes:
        lines += _sources(notes)
    return lines


_ORDER = [
    "Requested reviews and assignments",
    "Active work mentioned in Aside",
    "Other recent work",
    "Older than 90 days · check relevance first",
]


def triage() -> tuple[Path, int, int]:
    items = open_work()
    try:
        notes = _context(items) if items else []
    except PersonalError:
        notes = []
    lines = checklist(items, notes, datetime.now().astimezone())
    return save_report("github", "\n".join(lines) + "\n"), len(items), len(notes)
