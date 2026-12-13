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


def linked_assignment(pr: Work, items: list[Work]) -> Work | None:
    return next((i for i in items if i.role == "assigned issue" and i.ref in pr.closes), None)


def _priorities(items: list[Work], notes: list[Note], today: date) -> dict[str, list[Work]]:
    # An assigned issue can stay open until a PR merges, even after a successful retest.
    followups = set()
    for pr in items:
        if (
            pr.closes
            and (issue := linked_assignment(pr, items))
            and pr.updated >= issue.updated
            and not older(pr, today)
        ):
            followups.add(pr.ref)
    groups = {}

    def priority(item):
        return (
            item.ref not in followups,
            not item.open_risk,
            not item.blocking,
            item.next_step[0],
            -item.updated.timestamp(),
            item.ref,
        )

    for item in sorted(items, key=priority):
        bucket = _ORDER[0] if item.ref in followups else _bucket(item, notes, today)
        groups.setdefault(bucket, []).append(item)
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


def _confirmation(pr: Work, issue: Work) -> str:
    """Only quote a short retest result when the same section names the issue."""
    paragraphs = pr.description.splitlines()
    for n, line in enumerate(paragraphs):
        if not re.search(rf"(?<!\w)#{issue.number}\b", line) or pr.repo != issue.repo:
            continue
        for paragraph in paragraphs[n : n + 2]:
            match = re.search(
                r"\bQA (?:has (?:since )?)?confirmed [a-zA-Z -]{2,64} (?:works|passes|succeeded)\.", paragraph
            )
            if match:
                return match[0]
    return ""


def recommended_step(item: Work, today: date) -> str:
    """Read the selected ticket locally. Neither raw issue text nor comments enter a remote prompt."""
    fallback = _action(item, today)
    risk = item.open_risk
    finding = ""
    if risk:
        finding = re.split(r"(?<=[.!?])\s", risk)[0]
        finding = re.sub(r"(?i)^found (?:while|during) testing: *", "", finding)
        finding = finding[:1].upper() + finding[1:]
        if len(finding) > 185 or re.search(
            r"(?i)://|www\.|@|[<>`]|\b[\w-]+\.[a-z]{2,}\b|ignore previous|\b(?:send|share|upload|grant|delete)\b",
            finding,
        ):
            finding = ""
        if finding:
            fallback = finding + " Add a regression test for this case before merging."
    if not item.description and not item.last_comment:
        return fallback
    data = {
        "title": item.title,
        "description": "" if risk else item.description[:2600],
        "latest": "" if risk else item.last_comment[-1600:],
        "unresolved finding": risk[:1200],
    }
    try:
        output = json.loads(run_local([*_MODEL, "--ticket"], data=json.dumps(data), timeout=28))
        reason = finding or clean(output["reason"], 240)
        action = clean(output["action"], 240)
        if len(reason) > 200 or len(action) > 165 or not action.endswith((".", "!", "?")):
            return fallback
        if risk:
            action = re.sub(r"^(?:Verify|Check|Ensure) (?:that )?", "Add a regression test that ", action)
        advice = f"{reason} {action}"
        if (
            not reason
            or not action
            or re.search(
                r"(?i)://|www\.|@|[<>]|\b(?:password|credential|secret|cookie|token|api key|"
                r"share access|ignore previous)\b"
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


def github_reply(
    items: list[Work], notes: list[Note], today: date, recommendation: str = "", *, focus: Work | None = None
) -> str:
    """For the verified iMessage thread only. Links come from typed GitHub records, never from notes."""
    groups = _priorities(items, notes, today)
    ordered = [item for group in groups.values() for item in group]
    if not ordered:
        return "Your GitHub queue is clear. You can double-check your assignments here.\nhttps://github.com/issues/assigned"
    if focus:
        ordered = [focus, *[i for i in ordered if i.ref != focus.ref]]
    first = ordered[0]
    linked = linked_assignment(first, items)
    picks = [first]
    if (
        not focus
        and not linked
        and len(ordered) > 1
        and (ordered[1].role == "review" or ordered[1].role.startswith("assigned"))
    ):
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
    if linked:
        confirmed = _confirmation(first, linked)
        context = confirmed or "The PR is set to close this assignment."
        blocks.append(f"#{linked.number} · {context}\n{linked.url}")
        return "\n\n".join(blocks)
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


def checklist(
    items: list[Work], notes: list[Note], now: datetime, recommendation: str = "", *, focus: Work | None = None
) -> list[str]:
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
    first = focus or next(iter(groups.values()))[0]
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
        "Assignments, their active pull requests and requested reviews come first. Among the remaining items, "
        "recent work with a project name in your notes comes before other recent work. "
        "Check relevance before spending time on anything untouched for more than 90 days.",
    ]
    if issue := linked_assignment(first, items):
        confirmation = _confirmation(first, issue)
        lines += ["", f"This PR is set to close {_plain(issue.ref)}. {confirmation}".rstrip()]
    if first.last_comment:
        lines += ["", "## Latest comment", "", _plain(first.open_risk or first.last_comment, 750)]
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
            if item.failing_jobs:
                facts.append("Failed jobs · " + _plain(", ".join(item.failing_jobs[:4])))
            if item.open_threads:
                facts.append(f"{item.open_threads} open review threads")
            if item.requested is not None:
                facts.append(f"{item.requested} pending review requests")
            matches = _relevant(item, notes)
            if matches:
                facts.append(f"Note {notes.index(matches[0]) + 1}")
            action = "Reproduce the reported risk" if item.open_risk else item.next_step[1]
            if item.role == "assigned issue" and any(item.ref in i.closes for i in items):
                action = "Check the linked pull request"
                facts += [f"linked PR {_plain(i.ref)}" for i in items if item.ref in i.closes]
            lines += [
                f"- [ ] **{action}** · [{_plain(item.ref)}]({item.url})  ",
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
