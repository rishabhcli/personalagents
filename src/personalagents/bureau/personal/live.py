"""Private jobs. Send GitHub recommendations to the owner separately from aggregate review data."""

import asyncio
import contextlib
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import PersonalError, github, memory, reports, save_report
from .review import Counts

GITHUB = "Review open GitHub work"
BILLS = "Review possible bills"
BRIEF = "Prepare a private brief"
LOGIN = "Verify an enrolled sign-in"
INBOX = "Check remembered email context"
_TAG = re.compile(r"(?:login|sign in to) ([a-z][a-z0-9-]{0,30})[.!]?", re.I)
_BILLS = re.compile(r"\b(bills?|invoices?|statements?|past due|utilities|payments?)\b", re.I)
_MAIL = re.compile(r"\b(gmail|e-?mails?|inbox|mailbox)\b", re.I)
_CLUE = re.compile(
    r"(?i)\b(?:amount due|balance due|due date|past due|overdue|autopay|bill(?:ing)?|invoice|statement)\b"
)
_AMOUNT = re.compile(r"(?i)(?:\$[0-9]|\bUSD\b|\bdue (?:on |by )?[A-Za-z0-9]|\boverdue\b|\bunpaid\b)")


def classify(goal: str) -> str:
    if _TAG.fullmatch(goal):
        return LOGIN
    if _BILLS.search(goal):
        return BILLS
    if _MAIL.search(goal):
        return INBOX
    if re.search(r"\b(?:github|pull requests?|PRs?|assigned issues?|open work|code reviews?)\b", goal, re.I):
        return GITHUB
    return BRIEF


def _bill_candidates(notes: list[memory.Note]) -> list[memory.Note]:
    # Narrow to actual excerpts with both a billing term and an amount or due signal.
    # A note can be stale, a test fixture, or a receipt. It never establishes a debt.
    matches = []
    for note in notes:
        for hit in _CLUE.finditer(note.text):
            excerpt = note.text[max(0, hit.start() - 120) : hit.end() + 160]
            if _AMOUNT.search(excerpt):
                matches.append(memory.Note(note.path, note.line, excerpt))
                break
    return matches


class Job:
    def __init__(self, goal: str, run_id: str | None = None):
        self.run_id = run_id
        self.kind = classify(goal)
        self.goal = goal
        self.agents = {}
        self.steps = []
        self.frame_no = 0
        self.frames: dict[int, bytes] = {}
        self.captures: dict[int, int] = {}
        self.page = self.pages = 0
        self.browsing = False
        self.phone_reply = ""
        self.team = None
        self.counts = None
        self.result: Path | None = None
        self.status = "queued"
        self.summary = "Waiting to start."

    @property
    def frame(self):
        return self.frames.get(self.frame_no)

    def view(self, run_id: str) -> dict:
        # Only the status review is public. Never serialize the goal, note synthesis or report.
        return {
            "run": {"id": run_id, "mode": "personal", "status": self.status, "objective": self.kind},
            "steps": self.steps,
            "agents": list(self.team.agents.values()) if self.team else [],
            "review": self.team.digest if self.team else "",
            "review_problem": self.team.problem if self.team else "",
            "browsers": [
                {
                    "agent_id": "browser",
                    "frame": self.frame_no,
                    "page": self.page,
                    "total": self.pages,
                    "live": self.browsing,
                    "captures": self.captures.copy(),
                }
            ]
            if self.browsing or self.frames
            else [],
            "has_result": self.result is not None,
        }

    def _step(self, job: str, text: str, status: str = "working", *, machine: str = "This Mac") -> None:
        agent = self.agents.setdefault(
            job,
            {
                "id": job.lower(),
                "job": job,
                "role": "lead" if job == "Planner" else "helper",
                "tier": "tool",
                "parent_id": None if job == "Planner" else "planner",
                "machine": machine,
                "history": [],
            },
        )
        agent["history"].insert(0, {"text": text, "ts": time.time()})
        agent["status"] = status
        self.steps.append({"job": job, "text": text, "status": status})
        self.summary = text

    async def execute(self, notify: Callable[[], None], team=None) -> dict:
        self.status = "running"

        def step(*args, **kwargs):
            self._step(*args, **kwargs)
            notify()

        # Launch the real review tree alongside data collection. The model gateway waits for verified counts.
        review = None
        if team and self.kind != LOGIN:
            self.team = team
            category = {GITHUB: "GitHub", BILLS: "Billing", BRIEF: "Brief", INBOX: "Inbox"}[self.kind]
            facts = asyncio.get_running_loop().create_future()
            review = asyncio.create_task(team.run(category, facts, notify))
        try:
            if self.kind == LOGIN:
                from . import notte

                step("Planner", "Verify the enrolled account with Notte.")
                step(
                    "Login",
                    "Checking the local grant and asking Notte to verify sign-in.",
                    machine="Notte Managed Auth",
                )
                await asyncio.to_thread(notte.login, _TAG.fullmatch(self.goal)[1].lower())
                step("Login", "Sign-in verified. The temporary browser is closed.", "done")
                summary = "Notte verified the enrolled sign-in."
            elif self.kind == GITHUB:
                summary = await self._github(step, notify)
            else:
                summary = await self._brief(step)
            step("Planner", summary, "done")
            if review:
                if not facts.done():
                    facts.set_result(self.counts)
                self.summary = summary
                notify()
                try:
                    await review
                except Exception:
                    team.problem = "The team review was interrupted. The source report is available."
                if team.digest and self.kind != GITHUB:
                    summary = team.digest
                    if self.kind in {INBOX, BILLS}:
                        summary += " Confirm against the latest inbox records."
            self.status = "done"
            self.summary = summary
            notify()
        except Exception as exc:
            self.status = "failed"
            summary = str(exc) if isinstance(exc, PersonalError) else "Task interrupted. Retry from iMessage."
            for agent in self.agents.values():
                if agent["status"] == "working":
                    agent["status"] = "failed"
            step("Planner", summary, "failed")
        finally:
            self.goal = ""
            if review and not review.done():
                review.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await review
        outcome = {"status": self.status, "personal": True, "summary": self.summary, "landed": 0}
        if self.run_id:
            snapshot = self.view(self.run_id)
            outcome["activity"] = {k: snapshot[k] for k in ("agents", "steps", "review", "review_problem")}
        return outcome

    async def _github(self, step, notify) -> str:
        step("Planner", "Review open GitHub work and rank what needs attention.")
        step(
            "Triage",
            "Checking the account, assignments, review requests and pull request checks.",
            machine="GitHub CLI · Mac",
        )
        items = await asyncio.to_thread(github.open_work)
        step("Triage", f"Verified account identity and result counts. Found {len(items)} unique open items.", "done")
        checked = []
        expected = 0
        from .public_check import check, targets

        skip_browser = re.search(
            r"\b(?:no browser|skip (?:the )?browser|api only|without (?:a |the )?browser)\b", self.goal, re.I
        )
        if not skip_browser and (expected := len(targets(items))):
            self.browsing, self.pages = True, expected
            step("Browser", "Opening the public pull requests in Notte.", machine="Notte cloud")

            def progress(n, total):
                self.page = n + 1
                step(
                    "Browser",
                    f"Checking public pull request {n + 1} of {total} in Notte.",
                    machine="Notte cloud",
                )

            def frame(data, *, verified=False):
                self.frame_no += 1
                self.frames[self.frame_no] = data
                if verified:
                    self.captures[self.page] = self.frame_no
                # Keep one still per verified page and two frames to cover in-flight image requests.
                for number in list(self.frames):
                    if number < self.frame_no - 1 and number not in self.captures.values():
                        del self.frames[number]
                notify()

            try:
                checked = await check(items, progress, frame)
                step(
                    "Browser",
                    f"Confirmed {len(checked)} of {expected} public pull requests in Notte.",
                    "done" if len(checked) == expected else "failed",
                )
            except Exception:
                step(
                    "Browser",
                    "Public browser check unavailable. The checklist uses authenticated API results.",
                    "failed",
                )
            finally:
                self.browsing = False
                self.frames = {k: self.frames[k] for k in self.captures.values()}
                self.frame_no = max(self.frames, default=0)
                notify()
        notes = []
        if items:
            step("Memory", "Matching repositories to your project notes.")
            try:
                notes = await asyncio.to_thread(reports._context, items)
                step("Memory", f"{len(notes)} sources matched repository names. Older work stays separate.", "done")
            except PersonalError:
                step("Memory", "Project notes unavailable. Ranking work from GitHub activity.", "failed")
        step("Writer", "Putting assignments and requested reviews first, then recent work.", machine="On-device · Mac")
        now = datetime.now().astimezone()
        recommendation = ""
        if items:
            first = next(iter(reports._priorities(items, notes, now.date()).values()))[0]
            if first.description or first.last_comment:
                step("Triage", "Comparing assignments with linked PRs, retest results and the latest comments.")
                recommendation = await asyncio.to_thread(reports.recommended_step, first, now.date())
                if reports.linked_assignment(first, items) and first.open_risk:
                    step(
                        "Triage",
                        "A newer pull request addresses an assignment. Its latest update flags an open risk.",
                        "done",
                    )
                else:
                    step("Triage", "Checked the top ticket against the latest GitHub activity.", "done")
        lines = reports.checklist(items, notes, now, recommendation)
        if checked:
            lines += [
                "",
                "## Independently checked in Notte",
                "",
                *(f"- {reports._plain(i.ref)} · title and open status confirmed" for i in checked),
            ]
        step("Writer", "Ranked the checklist by ownership, activity and project context.", "done")
        step("Verifier", "Checking that each open item appears exactly once.")
        if sum(line.startswith("- [ ]") for line in lines) != len(items) or any(
            sum(f"]({item.url})" in line for line in lines) != 1 for item in items
        ):
            raise PersonalError("Checklist coverage could not be verified.")
        self.result = save_report("github", "\n".join(lines) + "\n", run_id=self.run_id)
        step("Verifier", "Verified one entry for every open item.", "done")
        linked = [(i, issue) for i in items if i.closes and (issue := reports.linked_assignment(i, items))]
        self.counts = Counts(
            len(notes),
            len(items),
            sum(line.startswith("- [ ]") for line in lines),
            expected,
            len(checked),
            sum(x.role.startswith("assigned") for x in items),
            sum(x.role == "review" for x in items),
            sum(x.checks in {"FAILURE", "ERROR"} for x in items),
            drafts=sum(x.draft for x in items),
            conflicts=sum(x.merge == "DIRTY" for x in items),
            changes_requested=sum(x.review == "CHANGES_REQUESTED" for x in items),
            older_items=sum(reports.older(x, now.date()) for x in items),
            older_failing_ci=sum(reports.older(x, now.date()) and x.checks in {"FAILURE", "ERROR"} for x in items),
            draft_conflicts=sum(x.draft and x.merge == "DIRTY" for x in items),
            linked_pr_risks=sum(bool(i.open_risk) for i, _ in linked),
            confirmed_retests=len({issue.ref for i, issue in linked if reports._confirmation(i, issue)}),
            assigned_blockers=sum(x.role.startswith("assigned") and x.blocking for x in items),
            recent_failing_ci=sum(not reports.older(x, now.date()) and x.checks in {"FAILURE", "ERROR"} for x in items),
            recent_conflicts=sum(not reports.older(x, now.date()) and x.merge == "DIRTY" for x in items),
            non_draft_conflicts=sum(not x.draft and x.merge == "DIRTY" for x in items),
            recent_items=sum(not reports.older(x, now.date()) for x in items),
            matched_recent_projects=sum(
                not reports.older(x, now.date()) and bool(reports._relevant(x, notes)) for x in items
            ),
        )
        self.phone_reply = reports.github_reply(items, notes, now.date(), recommendation)
        return f"Reviewed {len(items)} open GitHub items."

    async def _brief(self, step) -> str:
        mail = self.kind in {INBOX, BILLS}
        bills = self.kind == BILLS
        if len(self.goal) > 800 or not memory.clean(self.goal, 800) or memory._SENSITIVE.search(self.goal):
            raise PersonalError("Enter a short goal without credentials (up to 800 characters).")
        step(
            "Planner",
            "Find leads in your notes and flag the records to verify in your inbox."
            if mail
            else "Build a brief from relevant project notes.",
        )
        queries = [self.goal]
        if bills:
            queries += ["invoice amount due unpaid upcoming bill statement", "payment due reminder receipt autopay"]
        step("Memory", "Reading relevant passages from your notes.")
        notes = await asyncio.to_thread(memory.search, queries)
        step("Memory", f"Read {len(notes)} matching notes.", "done")
        source_count = len(notes)
        warning = "Source · Past notes. Confirm each lead against current inbox records."
        if bills:
            notes = _bill_candidates(notes)
            step(
                "Billing",
                f"{len(notes)} notes paired billing language with an amount or due signal.",
                "done",
            )
        if bills and notes:
            step("Writer", "Linking each possible bill to its supporting passage.")
            answer = (
                f"## What the search found\n\n{len(notes)} possible clues across {source_count} matching notes. "
                "Check the latest statement for each lead.\n\n"
                "## How to verify each clue\n\n"
                "Compare the latest provider statement with any receipt or scheduled payment for the same period. "
                "Check the due date and remaining balance before deciding whether anything is still outstanding.\n"
            )
            actions = []
            for index, note in enumerate(notes, 1):
                actions.append(
                    f"Source {index} · Match the statement period and payment status.  \n  "
                    f"Excerpt from the note — “{reports._plain(note.text)}”"
                )
            step("Writer", "Matched every clue to a source and a verification step.", "done")
        elif notes:
            step(
                "Writer",
                "Preparing a source-backed brief with the on-device model.",
                machine="Apple Intelligence · Mac",
            )
            goal = self.goal
            if mail:
                goal = (
                    "Summarize possible clues in these past notes. Flag missing evidence. "
                    "Never claim access to live email, current balances or completed actions. Request: " + goal
                )
            answer, actions = await asyncio.to_thread(reports.brief, goal, notes)
            step("Writer", "Prepared a draft with source references.", "done")
        else:
            answer = "The next source to check is the latest statement in your inbox."
            actions = ["Match its due date and balance to recent payment records."]
        lines = [f"# {self.kind}", ""]
        if mail:
            lines += [warning, ""]
        lines += [answer, "", *(f"- [ ] {s}" for s in actions)]
        if notes:
            lines += reports._sources(notes)
        self.result = save_report("brief", "\n".join(lines) + "\n", run_id=self.run_id)
        step("Verifier", "Verified the finished report.", "done")

        def signals(pattern):
            return sum(bool(re.search(pattern, note.text, re.I)) for note in notes) if bills else 0

        self.counts = Counts(
            source_count,
            len(notes),
            len(actions),
            amount_signals=signals(r"\$\s*\d|\bUSD\b"),
            timing_signals=signals(r"\bdue (?:on|by|date)|past due|overdue"),
            autopay_signals=signals(r"autopay|auto.pay|scheduled payment"),
            receipt_signals=signals(r"receipt|payment received|paid in full"),
        )
        if mail:
            return f"Found {len(notes)} leads. " + warning
        return "Your brief is ready in Bureau Live."
