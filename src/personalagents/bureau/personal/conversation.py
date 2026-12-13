"""Resolve a short phone message into one of the enrolled, read-only workflows."""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import PersonalError, run_local
from .memory import _SENSITIVE, clean

GITHUB = "Review open GitHub work"
BILLS = "Review possible bills"
BRIEF = "Prepare a private brief"
LOGIN = "Verify an enrolled sign-in"
INBOX = "Check remembered email context"
TAG = re.compile(r"(?:login|sign in to) ([a-z][a-z0-9-]{0,30})[.!]?", re.I)
_BILLS = re.compile(
    r"\b(bills?|invoices?|statements?|past due|utilities|payments?|overdue|owe|autopay|rent due)\b", re.I
)
_MAIL = re.compile(r"\b(gmail|e-?mails?|inbox|mailbox)\b", re.I)
_WORK = re.compile(
    r"\b(git\s*hub|pull requests?|prs?|assigned issues?|open work|code reviews?|merge conflicts?|"
    r"builds?|triage|ci|anything failing|on my plate|worth tackling|what (?:should|can) i (?:tackle|ship|work on)|"
    r"waiting on me|standup|any fires|what(?:'s| is) broken)\b|#\d+\b",
    re.I,
)
_CONTINUE = re.compile(
    r"\b(it|that|those|this|these|them|there|the (?:first|second|third|next|other) one|"
    r"more detail|go deeper|level deeper|dig (?:in|deeper)|what else|what next|why|and then|"
    r"shorter|shorten|more specific|expand|again|follow up|draft (?:a |the )?reply|break (?:it|that) down)\b"
    r"|^(?:and |also |how about |what about |next\b|links?\b|tl;?dr\b)"
)
_SCOPES = {
    "builds": r"\b(failing|failed|red (?:builds?|checks?)|broken (?:builds?|ci)|ci failures?)\b",
    "conflicts": r"\b(conflicts?|conflicting)\b",
    "reviews": r"\b(review requests?|waiting (?:on|for) my review|needs? my review|requested reviews?|to review)\b",
    "assigned": r"\b(assigned to me|my assignments?|assigned issues?)\b",
    "waiting": r"\b(waiting (?:on|for) me|needs? my attention|up to me)\b",
    "pulls": r"\b(my (?:open )?(?:prs|pull requests)|all (?:open )?(?:prs|pull requests))\b",
    "issues": r"\b(my (?:open )?issues|all (?:open )?issues)\b",
}
_OUTPUTS = {
    "tests": r"\b(test plan|qa plan|test cases?|regression tests?|how (?:do|should|can|would) (?:we|i|you) test"
    r"|how to test)\b",
    "checklist": r"\b(checklist|game plan|action plan|make (?:me )?a plan|break (?:it|that) down|"
    r"step by step|todo list)\b",
    "draft": r"\b(draft|reply|respond|what (?:should|do|can) i say|write (?:a |the )?(?:message|comment|response))\b",
    "links": r"^(?:(?:send|give|show) (?:me )?)?(?:just |the |those )*(?:links?|urls?)\b",
    "shorten": r"\b(shorter|shorten|tl;?dr|one sentence|one line|sum it up|briefly)\b",
    "changes": r"\b(what changed|since (?:then|last time)|anything (?:new|change[ds]?))\b",
    "explain": r"\b(why|how come|holdup|hold up|what happened|is (?:it|that|this) fixed|what about|"
    r"go (?:a level )?deeper|dig (?:in|deeper)|what's left|more detail|blocking (?:it|that))\b",
    "next": r"\b(what else|what's next|next one|another one|anything else|second choice|after that|"
    r"skip (?:it|that))\b|^next$",
    "standup": r"\b(standup|stand-up)\b",
}


@dataclass(frozen=True, repr=False)
class Context:
    """Ephemeral. No message transcript or provider responses in the queue or dashboard."""

    kind: str
    run_id: str
    finished: float
    focus: str = ""
    refs: tuple[str, ...] = ()
    seen: tuple[str, ...] = ()
    scope: str = "all"
    topic: str = ""
    api_only: bool = False
    updates: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, repr=False)
class Plan:
    kind: str
    output: str = "prioritize"
    scope: str = "all"
    topic: str = ""
    follow: bool = False
    number: int = 0
    ordinal: int = 0
    limit: int = 0
    draft: bool = False
    api_only: bool = False


def classify(goal: str) -> str:
    if TAG.fullmatch(goal):
        return LOGIN
    if _BILLS.search(goal):
        return BILLS
    if _MAIL.search(goal):
        return INBOX
    if _WORK.search(goal.replace("’", "'")):
        return GITHUB
    return BRIEF


def _interpret(goal: str, previous: Context | None) -> dict:
    if sys.platform != "darwin":
        return {}
    try:
        result = json.loads(
            run_local(
                ["/usr/bin/xcrun", "swift", str(Path(__file__).with_name("intent.swift"))],
                data=json.dumps({"previous": previous.kind if previous else "", "message": goal}),
                timeout=12,
            )
        )
        return result if isinstance(result, dict) and all(isinstance(v, str) for v in result.values()) else {}
    except (PersonalError, ValueError, TypeError):
        return {}


def plan(goal: str, previous: Context | None = None, *, semantic: bool = True) -> Plan:
    kind = classify(goal)
    if kind == LOGIN:
        return Plan(LOGIN)
    if len(goal) > 800 or not clean(goal, 800) or _SENSITIVE.search(goal):
        raise PersonalError("Send a short request without credentials or codes.")
    text = " ".join(goal.lower().replace("’", "'").split()).rstrip(".!?")
    # Resolve pasted links strictly against the enrolled account's open list.
    # Never fetch a URL supplied in a message.
    text = re.sub(
        r"(?<![\w./-])(?:https?://)?github\.com/([\w-]+/[\w.-]+)/(?:pull|issues)/([1-9]\d{0,8})\b[^\s]*",
        r"\1#\2",
        text,
        flags=re.ASCII,
    )
    scope = next((k for k, v in _SCOPES.items() if re.search(v, text)), "all")
    output = next((k for k, v in _OUTPUTS.items() if re.search(v, text)), "")
    if not output and previous and re.search(r"\b(?:the other one|next best|second option|something else)\b", text):
        output = "next"
    number = re.search(r"(?:#|\b(?:pr|issue|pull request)\s+)([1-9]\d{0,8})\b", text)
    ordinal = next(
        (
            i
            for i, w in enumerate(("first", "second", "third"), 1)
            if re.search(rf"\b{w} (?:one|item|pr|issue)\b", text)
        ),
        0,
    )
    limit = re.search(r"\b(?:top|first|give me|pick|choose) (\d|one|two|three|four|five)\b", text)
    size = (
        (int(limit[1]) if limit[1].isdigit() else ("one", "two", "three", "four", "five").index(limit[1]) + 1)
        if limit
        else 0
    )
    explicit = re.search(r"(?<![\w./:])(?:github\.com/)?([\w-]+/[\w.-]+)(?=#|\b)", text, re.ASCII)
    topic = explicit[1] if explicit else ""
    if previous and previous.kind == GITHUB and not topic and not number and kind not in {BILLS, INBOX}:
        # A repository explicitly named in a prior verified queue outranks model guesses.
        repos = {ref.split("#")[0].lower() for ref, _ in previous.updates}
        names = {part for repo in repos for part in repo.split("/") if len(part) >= 4}
        topic = next(
            (
                n
                for n in sorted(names, key=lambda n: (-len(n), n))
                if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text)
            ),
            "",
        )
    if topic and kind not in {BILLS, INBOX}:
        kind = GITHUB
    follow = bool(
        previous and (_CONTINUE.search(text) or ordinal or number or output in {"next", "shorten", "links", "changes"})
    )
    # Use local language understanding for underspecified requests and named projects. The model
    # cannot construct tools, URLs, account aliases or search filters.
    guess = {}
    if (
        semantic
        and kind not in {BILLS, INBOX}
        and not number
        and not topic
        and (
            (kind == BRIEF and not (follow and output))
            or re.search(r"\b(?:about|with|for|in) (?!tomorrow|today|me\b|my\b|the\b)[\w.-]{3,}", text)
        )
    ):
        guess = _interpret(goal, previous)
    proposed = guess.get("topic", "").strip().lower()
    if (
        not topic
        and len(proposed) >= 3
        and proposed in text
        and re.fullmatch(r"[\w. -]{3,60}", proposed)
        and proposed
        not in {
            "today",
            "tomorrow",
            "my work",
            "github",
            "work",
            "my plate",
            "project",
            "the team",
            "this week",
            "team",
        }
    ):
        topic = proposed
    if re.search(r"\b(?:my notes|project notes|my calendar|my meeting|my flight)\b", text) and kind == BRIEF:
        follow = False
        guess = {}
    if kind == BRIEF:
        source = guess.get("source")
        if (
            source == "work"
            and scope == "all"
            and not topic
            and guess.get("scope") in {"builds", "conflicts", "assigned", "reviews"}
        ):
            scope = guess["scope"]
        if (
            previous
            and (follow or source == "continue")
            and not re.search(r"\b(?:new topic|start over|my notes)\b", text)
        ):
            kind, follow = previous.kind, True
        elif scope != "all" or source == "work":
            kind = GITHUB
        else:
            kind = {"billing": BILLS, "inbox": INBOX}.get(source, BRIEF)
    if (
        kind == GITHUB
        and previous
        and previous.kind == GITHUB
        and (output in {"draft", "tests", "checklist", "explain"} and not topic)
    ):
        follow = True
    follow = bool(follow and previous and previous.kind == kind)
    if not output and guess.get("output") in _OUTPUTS:
        output = guess["output"]
    if follow and previous and previous.kind == GITHUB and output == "next" and previous.scope != "all":
        scope = previous.scope
    if not output and (ordinal or number):
        output = "explain"
    api_only = bool(re.search(r"\b(?:no browser|skip (?:the )?browser|api only|without (?:a |the )?browser)\b", text))
    if follow and previous:
        api_only |= previous.api_only and "use the browser" not in text
    if (
        previous
        and previous.kind == kind
        and kind == GITHUB
        and not topic
        and output in {"draft", "tests", "shorten", "links", "next"}
    ):
        follow = True
    if follow and not output and kind == GITHUB:
        output = "explain"
    if re.search(r"\b(?:standup|stand-up)\b", text):
        output = "standup"
    return Plan(
        kind,
        output or "prioritize",
        scope,
        topic,
        follow,
        int(number[1]) if number else 0,
        ordinal,
        0 if ordinal else min(size, 5),
        bool(re.search(_OUTPUTS["draft"], text)),
        api_only,
    )
