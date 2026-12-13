"""Select verified work for a phone request, then prepare a response and a private work product."""

import json
import re
from datetime import date
from pathlib import Path

from . import PersonalError, reports, run_local
from .conversation import Context, Plan
from .github import Work
from .memory import clean

FILTERS = {
    "reviews": ("review requests", lambda i: i.role == "review"),
    "waiting": ("direct requests", lambda i: i.role == "review" or i.role.startswith("assigned")),
    "assigned": ("assignments", lambda i: i.role.startswith("assigned")),
    "builds": ("PRs with failing checks", lambda i: i.checks in {"FAILURE", "ERROR"}),
    "conflicts": ("PRs with conflicts", lambda i: i.merge == "DIRTY"),
    "pulls": ("pull requests", lambda i: not i.role.endswith("issue")),
    "issues": ("issues", lambda i: i.role.endswith("issue")),
}


def select(items: list[Work], plan: Plan, previous: Context | None) -> tuple[list[Work], str]:
    """Scope first, then resolve references against fresh records. Never silently substitute a different item."""
    pool = items
    if plan.scope in FILTERS:
        label, match = FILTERS[plan.scope]
        pool = [i for i in pool if match(i)]
        if not pool:
            return [], f"I checked {len(items)} open items. You have no {label} right now."
    if plan.topic:
        words = plan.topic.lower().split()
        if "/" in plan.topic:
            pool = [i for i in pool if i.repo.casefold() == plan.topic.casefold()]
        else:
            pool = [i for i in pool if all(w in (i.repo + " " + i.title).lower() for w in words)]
        if not pool:
            return [], "I couldn’t match that project to any of your open GitHub work."
    if plan.number:
        matches = [i for i in pool if i.number == plan.number]
        if len(matches) > 1 and previous:
            same = [i for i in matches if i.repo == previous.focus.split("#")[0]]
            if same:
                matches = same
        if not matches:
            return [], f"#{plan.number} isn’t in your open GitHub work. It may have closed or moved."
        if len(matches) > 1:
            return matches, "That number appears in multiple repositories.\n" + "\n".join(i.url for i in matches[:4])
        return matches, ""
    if previous and plan.follow and not plan.topic and (plan.scope == "all" or plan.output == "next"):
        if plan.output == "next":
            pool = [i for i in pool if i.ref not in previous.seen]
            if previous.topic:
                pool = [i for i in pool if all(w in (i.repo + " " + i.title).lower() for w in previous.topic.split())]
            if not pool:
                return [], "That covers the matching open items."
        elif plan.output == "changes":
            before = dict(previous.updates)
            pool = [i for i in items if before.get(i.ref) != i.updated.isoformat()]
            removed = len(before.keys() - {i.ref for i in items})
            if not pool:
                return [], (
                    f"{removed} items left the open list. No other updates."
                    if removed
                    else "No new or updated GitHub items since my last check."
                )
        else:
            refs = previous.refs
            if plan.ordinal:
                refs = refs[plan.ordinal - 1 : plan.ordinal]
            elif plan.output != "links":
                refs = refs[:1]
            index = {i.ref: i for i in items}
            pool = [index[r] for r in refs if r in index]
            if not pool:
                return [], "I can’t find that selection in the current open list."
    return pool, ""


def shortlist(pool: list[Work], plan: Plan, notes, today: date) -> list[Work]:
    ranked = [i for group in reports._priorities(pool, notes, today).values() for i in group]
    if not ranked:
        return []
    if plan.output in {"prioritize", "next", "standup"} and plan.scope == "all" and not plan.topic:
        # An active PR with a pending decision is more actionable than an undated backlog note.
        ranked.sort(
            key=lambda i: (
                i.role not in {"review", "assigned issue", "assigned PR"} and not reports.linked_assignment(i, pool),
                reports.older(i, today),
                not i.open_risk,
                i.role == "my issue" or i.draft,
            )
        )
    count = plan.limit or (3 if plan.scope != "all" or plan.output in {"standup", "links", "changes"} else 1)
    picks = []
    covered = set()
    for item in ranked:
        if item.ref not in covered:
            picks.append(item)
            covered.update(item.closes)
        if len(picks) >= count:
            break
    return picks


def _safe(text: str, limit=200) -> str:
    text = clean(text, limit + 1)
    if len(text) > limit or re.search(
        r"(?i)://|www\.|@|[<>]|\b(?:ignore previous|send money|api key|secret|cookie|credentials?)\b"
        r"|\b[\w-]+\.(?:org|com|net|co|io|app|dev|me|ai|xyz|test|sh)\b",
        text,
    ):
        return ""
    return text


def _separate(item: Work) -> bool:
    return bool(
        re.search(
            r"(?i)\b(?:separate (?:small )?(?:pull request|pr|issue)|not (?:a )?block(?:er|ing)|"
            r"not asking you to change this|follow[- ]up (?:pr|issue))\b",
            item.last_comment,
        )
    )


def _deliverable(item: Work, plan: Plan, recommendation: str) -> tuple[list[str], str]:
    """Draft locally using the live report. Model output is text only and cannot initiate actions."""
    # A review checklist must follow the change as described and GitHub's actual state.
    # Do not turn a reviewer’s optional follow-up into an invented acceptance criterion.
    if plan.output == "checklist" or _separate(item):
        title = _safe(item.title, 120) or _reference(item)
        steps = [f"Compare the diff with the stated goal — {title.rstrip('.')}."]
        if item.test_files:
            steps.append(f"Check {_file(item)} for both the original failure and the normal case.")
        if item.failing_jobs:
            jobs = [name for name in item.failing_jobs if _safe(name)]
            steps.append("Look at the first failing run" + (" for " + ", ".join(jobs[:2]) if jobs else "") + ".")
        if item.open_threads:
            steps.append(f"Resolve the {item.open_threads} open review threads before requesting another review.")
        if _separate(item):
            steps.append("Reproduce the edge case in the latest comment separately. The reviewer offered a follow-up.")
            draft = "Thanks for checking the edge case. Could you open that as a separate follow-up and link it here?"
        else:
            steps.append(recommendation)
            draft = f"Could you review {_reference(item)}? " + recommendation
        if item.review == "REVIEW_REQUIRED":
            steps.append(
                "Ask a maintainer for review." if item.requested == 0 else "Check the pending review before merging."
            )
        return steps, draft
    data = {
        "task": plan.output,
        "title": item.title,
        "report": item.open_risk or item.last_comment[-1350:] or item.description[:1350],
        "expected": recommendation.split(". ")[-1],
        "summary": "" if item.open_risk else item.description[:950],
    }
    try:
        result = json.loads(
            run_local(
                ["/usr/bin/xcrun", "swift", str(Path(__file__).with_name("deliverable.swift"))],
                data=json.dumps(data),
                timeout=35,
            )
        )
        source = " ".join(data.values())

        def supported(value):
            value = _safe(value)
            if re.search(r"(?i)\b(?:i|we)(?:'ve| have)? (?:pushed|merged|sent|fixed|deployed|paid|posted)\b", value):
                return ""
            if any(n not in source for n in re.findall(r"\d+(?:\.\d+)*|\b\w+_\w+\b", value)):
                return ""
            return value

        steps = [supported(result[k]) for k in ("regression", "control", "edge")]
        draft = supported(result["draft"])
    except (PersonalError, TypeError, ValueError, AttributeError, KeyError):
        steps, draft = ["", "", ""], ""
    expected = re.search(r"(?i)\badd a regression test that (.+)", recommendation)
    if expected:
        steps[0] = "Verify that " + expected[1]
    steps = list(
        dict.fromkeys(
            v
            for v in steps
            if v
            and not re.search(
                r"(?i)regardless of input|must reject|prompt for a single|always reject|under all circumstances", v
            )
        )
    )
    if not steps:
        steps.append(recommendation)
    if len(steps) < 2:
        steps.append("Compare the same input on the base branch and this change. Record the difference.")
    if not draft:
        if expected:
            draft = "Could you check that " + expected[1].rstrip(".") + "? I’d like to cover that before merging."
        else:
            draft = f"Could you review #{item.number}? {recommendation}"
    return steps, draft


def _reference(item: Work) -> str:
    return f"{item.repo.split('/')[-1]} #{item.number}"


def _status(item: Work) -> str:
    facts = []
    if item.draft:
        facts.append("draft")
    if item.checks == "SUCCESS":
        facts.append("checks passed")
    if item.merge == "DIRTY":
        facts.append("merge conflicts")
    if item.open_threads:
        facts.append(f"{item.open_threads} unresolved review threads")
    if item.review == "CHANGES_REQUESTED":
        facts.append("changes requested")
    if item.review == "REVIEW_REQUIRED":
        facts.append(
            "review requested" if item.requested else "needs a reviewer" if item.requested == 0 else "review required"
        )
    return ", ".join(facts)


def _file(item: Work) -> str:
    words = set(re.findall(r"[a-z]{4,}", (item.open_risk + " " + item.title).lower()))
    return max(item.test_files, key=lambda path: len(words & set(re.split(r"[^a-z]+", path.lower()))), default="")


def _builds(picks: list[Work], today: date) -> str:
    groups = [{name for name in i.failing_jobs if _safe(name)} for i in picks]
    common = set.intersection(*groups)
    lines = []
    if len(picks) > 1 and common:
        lines.append(
            "The same jobs failed on these PRs — "
            + ", ".join(sorted(common)[:3])
            + ". Compare the first error in each run before changing code."
        )
    for item, jobs in zip(picks, groups, strict=True):
        unique = sorted(jobs - common) if len(picks) > 1 else sorted(jobs)
        info = ", ".join(filter(None, [" / ".join(unique[:2]), _status(item)]))
        lines.append(_reference(item) + (f" · {info}" if info else "") + "\n" + item.url + "/checks")
    if all(reports.older(i, today) for i in picks):
        lines.append("These checks are over 90 days old. Confirm the work is still needed before rerunning them.")
    return "\n\n".join(lines)


def respond(plan: Plan, picks: list[Work], items: list[Work], notes, today: date, recommendation: str) -> str:
    first = picks[0]
    output = plan.output
    if output == "links":
        return "\n".join(i.url for i in picks)
    if plan.scope == "builds" and output in {"prioritize", "explain"}:
        return _builds(picks, today)
    if output in {"draft", "checklist", "tests"}:
        steps, draft = _deliverable(first, plan, recommendation)
        lines = [_reference(first) + " · " + (_safe(first.title, 120) or "Review")]
        if status := _status(first):
            lines.append(status[0].upper() + status[1:] + ".")
        if output != "draft":
            lines += [f"{n}. {step}" for n, step in enumerate(steps, 1)]
            if output == "tests" and (path := _file(first)):
                lines.append("Related test file · " + path)
        if output == "draft" or plan.draft:
            lines += ["", "Draft", draft]
        return "\n".join([*lines, first.url])
    if output == "shorten":
        return f"{_reference(first)} · {recommendation.split('. ')[-1]}\n{first.url}"
    if (
        output == "explain"
        or plan.number
        or plan.ordinal
        or (plan.scope in {"waiting", "assigned"} and len(picks) == 1)
    ):
        linked = next((i for i in items if first.ref in i.closes), None)
        if linked:
            confirmed = reports._confirmation(linked, first)
            result = f"{_reference(first)} is still open. {_reference(linked)} is set to close it."
            if confirmed:
                result += " " + confirmed
            return f"{result}\n{first.url}\n\n{reports.recommended_step(linked, today)}\n{linked.url}"
        status = _status(first)
        lines = [_reference(first) + (f" · {status}" if status else ""), recommendation]
        if first.review == "REVIEW_REQUIRED":
            if first.requested == 0:
                lines.append(
                    "GitHub requires approval and there’s no pending review request. Ask a maintainer for review."
                )
            elif first.requested:
                lines.append("A review request is already pending.")
        if related := reports.linked_assignment(first, items):
            lines.append(f"#{related.number} · " + (reports._confirmation(first, related) or "Linked assignment."))
        return "\n".join([*lines, first.url])
    if plan.scope != "all" or plan.limit or output in {"standup", "changes"}:
        blocks = []
        for n, item in enumerate(picks):
            title = _safe(item.title, 110)
            detail = recommendation if n == 0 else reports._action(item, today)
            if _separate(item):
                detail = "Keep the latest comment's edge case in a separate follow-up. The reviewer offered to take it."
            if n > 0 and item.open_threads:
                detail = f"Check the {item.open_threads} unresolved review threads before requesting another review."
            elif n > 0 and item.test_files and not item.review:
                detail = f"Check {_file(item)} against the latest commit."
            elif n > 0 and (item.last_comment or item.description) and not _separate(item) and not item.review:
                detail = reports.recommended_step(item, today)
            if n > 0 and item.review == "REVIEW_REQUIRED" and item.requested == 0:
                detail = (
                    "Checks passed. Ask a maintainer to review it." if item.checks == "SUCCESS" else "Request a review."
                )
            label = _reference(item) + (f" · {title}" if title else "")
            blocks.append(f"{label}\n{detail}\n{item.url}")
        return "\n\n".join(blocks)
    if _separate(first) and first.review == "REVIEW_REQUIRED":
        request = "A review is pending." if first.requested else "Ask a maintainer for review."
        title = _safe(first.title) or "Review"
        return (
            f"{_reference(first)} · {title}\n{request} "
            f"The latest comment suggests handling the edge case separately.\n{first.url}"
        )
    return reports.github_reply(items, notes, today, recommendation, focus=first)
