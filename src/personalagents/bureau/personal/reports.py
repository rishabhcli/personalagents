"""Local synthesis. Only provider data determines checklist rows, links and status."""

import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import PersonalError, run_local
from .github import Work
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


def brief(goal: str, notes: list[Note]) -> tuple[str, list[str]]:
    data = {"goal": goal, "today": date.today().isoformat(), "notes": [n.text for n in notes]}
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
    return ["", "## Project notes", "", *(f"{i}. {_plain(n.path)} · line {n.line}" for i, n in enumerate(notes, 1))]


def _relevant(item: Work, notes: list[Note]) -> list[Note]:
    name = item.repo.split("/")[-1]
    pattern = re.compile(r"(?<![\w-])" + re.escape(name if len(name) >= 4 else item.repo) + r"(?![\w-])", re.I)
    return [n for n in notes if pattern.search(n.path + " " + n.text)]


def _context(items: list[Work]) -> list[Note]:
    repos = list(dict.fromkeys(x.repo.split("/")[-1] for x in sorted(items, key=lambda x: x.updated, reverse=True)))
    queries = ["GitHub open pull requests project priorities deadlines"]
    queries.extend(" ".join(repos[i : i + 5]) for i in range(0, min(len(repos), 10), 5))
    return [n for n in search(queries) if any(_relevant(x, [n]) for x in items)]


def older(item: Work, today: date) -> bool:
    return (today - item.updated.date()).days > 90


def _bucket(item: Work, notes: list[Note], today: date) -> str:
    if item.role == "review" or item.role.startswith("assigned"):
        return "Requested reviews and assignments"
    if older(item, today):
        return "Older than 90 days · check relevance first"
    if _relevant(item, notes):
        return "Active work in your project notes"
    return "Other recent work"


def _priorities(items: list[Work], notes: list[Note], today: date) -> dict[str, list[Work]]:
    groups = {}
    for item in sorted(items, key=lambda x: (not x.blocking, x.next_step[0], -x.updated.timestamp(), x.ref)):
        groups.setdefault(_bucket(item, notes, today), []).append(item)
    return {heading: groups[heading] for heading in _ORDER if heading in groups}


def _action(item: Work, today: date) -> str:
    if item.role == "review":
        return "They asked for your review. Read the diff and flag anything that should block merging."
    if item.role == "assigned issue":
        if re.search(r"(?i)\b(?:bug|error|loop|crash|fails?|broken|can['’]t|unable|stuck)\b", item.title):
            return "It’s assigned to you. Try to reproduce it and note the first step that breaks."
        return "It’s assigned to you. Check the latest comments and decide what would close it."
    if older(item, today):
        return "It’s been quiet for over 90 days. Check if it still matters before picking it back up."
    if item.review == "CHANGES_REQUESTED":
        return "A reviewer asked for changes. Start with their unresolved comments."
    if item.checks in {"FAILURE", "ERROR"}:
        return "The build is red. Check the first failing job against your latest changes."
    if item.merge == "DIRTY":
        return "It has merge conflicts. Check what changed on the base branch first."
    if item.draft:
        return "It’s a draft. Decide what’s left before you ask someone to review it."
    if item.role == "my issue":
        return "Check the latest comments and decide whether it’s ready to close."
    if item.review == "REVIEW_REQUIRED":
        return "It needs a review. Check who’s already been asked."
    return "Check the latest comments and see what’s holding up the merge."


def _reported_reproduction(item: Work) -> str:
    """Prefer the reporter's independent reproduction and explicit access request over a guessed fix."""
    if item.last_comment or not item.blocking:
        return ""
    body = re.sub(r"^(?:@[\w-]+\s+)+", "", item.description)
    impact = re.match(r"([^@<>\n]{12,130}?\bblocked[.!])(?: |$)", body, re.I)
    path = re.search(
        r"(?i)\bthe same ([a-z -]{2,24}) (?:happens|occurs|appears|reproduces) (?:in|on) "
        r"([\w -]{2,40}(?: → [\w -]{2,35}){2,5})[.?!]",
        body,
    )
    if not impact or not path or re.search(r"(?i)://|www\.|\b[\w-]+\.[a-z]{2,}\b", impact[1]):
        return ""
    location, operation = path[2].rsplit(" → ", 1)
    if not re.match(r"(?i)add (?:account|user|member)", operation):
        return ""
    role = location.split(" → ")[-1].lower().removesuffix("s")
    request = re.search(
        r"\badd ([A-Z][A-Za-z]{1,18})['’]s [\w -]{0,35}account as (?:a|an) " + re.escape(role) + r"\b",
        body,
    )
    if not request:
        return ""
    return f"{impact[1]} Check whether {request[1]} is listed under {location}. The same {path[1]} happens there too."


def recommended_step(item: Work, today: date) -> str:
    """Read the selected ticket locally. Neither raw issue text nor comments enter a remote prompt."""
    if evidence := _reported_reproduction(item):
        return evidence
    fallback = _action(item, today)
    if not item.description and not item.last_comment:
        return fallback
    data = {
        "title": item.title,
        "description": item.description,
        "latest": item.last_comment,
    }
    try:
        output = json.loads(run_local([*_MODEL, "--ticket"], data=json.dumps(data), timeout=28))
        reason = clean(output["reason"], 200)
        action = clean(output["action"], 165)
        advice = f"{reason} {action}"
        if (
            not reason
            or not action
            or re.search(
                r"(?i)://|www\.|@|[<>]|\b(?:password|credential|secret|cookie|token|api key|share access|ignore previous)\b"
                r"|\b[a-z][\w-]*\.[a-z]{2,}\b",
                advice,
            )
        ):
            return fallback
        # Reject unsupported versions, counts, identifiers, quoted settings and commands.
        source = " ".join(data.values())
        identifiers = re.findall(r"\d+(?:\.\d+)*|\b\w+_\w+\b|\b[A-Z]{2,}\b|(?<=`)[^`]+(?=`)", advice)
        if any(n not in source for n in identifiers) or re.search(
            r"(?i)\b(?:run|execute|install|paste|download|delete|invite|grant|send|share|disable|approve)\b", action
        ):
            return fallback
        return advice
    except (PersonalError, ValueError, KeyError, TypeError, AttributeError):
        return fallback


def github_reply(items: list[Work], notes: list[Note], today: date, recommendation: str = "") -> str:
    """For the verified iMessage thread only. Links come from typed GitHub records, never from notes."""
    groups = _priorities(items, notes, today)
    ordered = [item for group in groups.values() for item in group]
    if not ordered:
        return "Your GitHub queue is clear. You can double-check your assignments here.\nhttps://github.com/issues/assigned"
    first = ordered[0]
    picks = [first]
    if len(ordered) > 1 and (ordered[1].role == "review" or ordered[1].role.startswith("assigned")):
        picks.append(ordered[1])
    blocks = []
    for item in picks:
        title = clean(item.title, 125)
        # A title can contain arbitrary text. Prevent a second URL or mention from being auto-linked.
        if not title or title == "(title withheld)" or re.search(r"(?i)://|@|\b[\w-]+\.[a-z]{2,}\b", title):
            title = item.ref
        if not blocks and recommendation and recommendation != _action(item, today):
            blocks.append(f"I’d start with {item.repo.split('/')[-1]} #{item.number}. {recommendation}\n{item.url}")
        else:
            label = "I’d start with" if not blocks else "Next up is"
            blocks.append(f"{label} {title.rstrip('.')}. {_action(item, today)}\n{item.url}")
    failing = [x for x in ordered if x.checks in {"FAILURE", "ERROR"}]
    if len(picks) == 1 and failing and all(older(x, today) and x not in picks for x in failing):
        if len(failing) == 1:
            blocks.append("I’d leave the failing PR for later. It’s been quiet for over 90 days.")
        else:
            blocks.append(
                f"The {len(failing)} PRs with failing checks can wait. Neither has moved in over 90 days."
                if len(failing) == 2
                else f"The {len(failing)} failing PRs have been quiet for over 90 days. I’d leave them for later."
            )
    return "\n\n".join(blocks)


def checklist(items: list[Work], notes: list[Note], now: datetime, recommendation: str = "") -> list[str]:
    counts = Counter(x.role for x in items)
    lines = [
        f"# GitHub task list · {now:%Y-%m-%d}",
        "",
        f"{len(items)} unique open items across {len({x.repo for x in items})} repositories "
        f"as of {now:%H:%M %Z}. Read-only review of titles, assignments and pull request status.",
        "",
        " · ".join(
            f"{n} {name}{'s' if n != 1 else ''}"
            for n, name in (
                (counts["review"], "review request"),
                (counts["assigned issue"] + counts["assigned PR"], "assignment"),
                (counts["my PR"], "other pull request"),
                (counts["my issue"], "other issue"),
            )
            if n
        ),
    ]
    if not items:
        return lines
    groups = _priorities(items, notes, now.date())
    first = next(iter(groups.values()))[0]
    lines += [
        "",
        "## What needs attention",
        "",
        f"{sum(x.checks in {'FAILURE', 'ERROR'} for x in items)} with failing checks · "
        f"{sum(x.review == 'CHANGES_REQUESTED' for x in items)} awaiting requested changes · "
        f"{sum(x.merge == 'DIRTY' for x in items)} with conflicts · "
        f"{sum(x.draft for x in items)} drafts. These groups can overlap.",
        "",
        "## Where to start",
        "",
        f"**{_plain(first.ref)}** · {_plain(first.title)}  ",
        _plain(recommendation or _action(first, now.date())),
        "",
        "Direct assignments and review requests come first. Among the remaining items, "
        "recent work with a project name in your notes comes before other recent work. "
        "Check relevance before spending time on anything untouched for more than 90 days.",
    ]
    if first.last_comment:
        lines += ["", "## Latest comment", "", _plain(first.last_comment, 440)]
    if not notes:
        lines += ["", "Source · GitHub assignments, reviews and pull request activity."]
    for heading, work in groups.items():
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
                facts.append(f"Note {notes.index(matches[0]) + 1}")
            lines += [
                f"- [ ] **{item.next_step[1]}** · [{_plain(item.ref)}]({item.url})  ",
                f"  {_plain(item.title)}  ",
                f"  {' · '.join(facts)}",
            ]
    if notes:
        lines += _sources(notes)
    return lines


_ORDER = [
    "Requested reviews and assignments",
    "Active work in your project notes",
    "Other recent work",
    "Older than 90 days · check relevance first",
]
