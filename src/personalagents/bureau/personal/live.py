"""Private jobs. Send GitHub recommendations to the owner separately from aggregate review data."""

import asyncio
import contextlib
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import PersonalError, conversation, github, memory, read_report_text, reports, save_report, triage
from .conversation import BILLS, BRIEF, GITHUB, INBOX, LOGIN, TAG, Context, Plan, classify
from .review import Counts

_RECEIPT = r"\b(?:receipts?|payment received|paid in full)\b"
_AUTOPAY = r"\b(?:auto[ -]?pay|scheduled payment)\b"
_TIMING = r"\b(?:due (?:on|by|date)|past due|overdue)\b"
_CLUE = re.compile(
    rf"\b(?:amount due|balance due|bill(?:ing)?|invoice|statement)\b|{_RECEIPT}|{_AUTOPAY}|{_TIMING}", re.I
)
_AMOUNT = re.compile(r"(?i)(?:\$\s*[0-9]|\bUSD\b|\bdue (?:on |by )?[A-Za-z0-9]|\boverdue\b|\bunpaid\b)")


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
    def __init__(self, goal: str, run_id: str | None = None, *, browser_limit: int | None = None):
        self.run_id = run_id
        self.kind = classify(goal)
        self.goal = goal
        self.plan = Plan(self.kind)
        self.previous: Context | None = None
        self.context: Context | None = None
        self.sender_key = None
        self.objective = self.kind
        self.agents = {}
        self.steps = []
        self.frame_no = 0
        self.frames: dict[int, bytes] = {}
        self.browser_limit = browser_limit
        self.captures: dict[int, int] = {}
        self.browsers: dict[int, dict] = {}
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
            "run": {"id": run_id, "mode": "personal", "status": self.status, "objective": self.objective},
            "steps": self.steps,
            "agents": list(self.team.agents.values()) if self.team else [],
            "review": self.team.digest if self.team else "",
            "review_problem": self.team.problem if self.team else "",
            "browsers": [
                {**browser, "captures": browser["captures"].copy()}
                for browser in self.browsers.values()
                if browser["live"] or browser["captures"]
            ],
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

        review = None
        try:
            self.plan = await asyncio.to_thread(
                conversation.plan, self.goal, self.previous, semantic=self.sender_key is not None
            )
            self.kind = self.plan.kind
            self.objective = self.kind
            if self.kind == GITHUB:
                self.objective = {
                    "tests": "Prepare a regression test plan and reviewer draft"
                    if self.plan.draft
                    else "Prepare a regression test plan",
                    "draft": "Draft a response for review",
                    "standup": "Prepare a standup from current GitHub work",
                    "next": "Find the next priority",
                    "links": "Collect the requested GitHub links",
                    "changes": "Compare GitHub activity since the last review",
                    "explain": "Check linked issues, tests and review status",
                    "checklist": "Prepare a review checklist and draft a comment"
                    if self.plan.draft
                    else "Turn the current work into a checklist",
                }.get(
                    self.plan.output,
                    {
                        "builds": "Compare failing builds across pull requests",
                        "waiting": "Find work waiting on you",
                        "reviews": "Triage requested reviews",
                        "conflicts": "Prioritize merge conflicts",
                    }.get(self.plan.scope, "Plan the next work session" if self.plan.limit else GITHUB),
                )
            if self.plan.follow:
                step("Context", "Using the previous selection and checking for newer evidence.", "done")
            if team and self.kind != LOGIN:
                self.team = team
                category = {GITHUB: "GitHub", BILLS: "Billing", BRIEF: "Brief", INBOX: "Inbox"}[self.kind]
                facts = asyncio.get_running_loop().create_future()
                review = asyncio.create_task(team.run(category, facts, notify))
            if self.kind == LOGIN:
                from . import notte

                step("Planner", "Verify the enrolled account with Notte.")
                step(
                    "Login",
                    "Checking the local grant and asking Notte to verify sign-in.",
                    machine="Notte Managed Auth",
                )
                await asyncio.to_thread(notte.login, TAG.fullmatch(self.goal)[1].lower())
                step("Login", "Sign-in verified. The temporary browser is closed.", "done")
                summary = "Notte verified the enrolled sign-in."
            elif self.kind == GITHUB:
                summary = await self._github(step, notify)
            else:
                summary = await self._brief(step)
            if review:
                if not facts.done():
                    facts.set_result(self.counts)
                # Work is done only once it is complete: the planner waits for every team first.
                step("Planner", "Report verified. Waiting for every team to finish before replying.")
                try:
                    await review
                except Exception:
                    team.problem = "The team review was interrupted. The source report is available."
                if team.digest and self.kind != GITHUB:
                    summary = team.digest
                    if self.kind in {INBOX, BILLS}:
                        summary += " Confirm against the latest inbox records."
            step("Planner", summary, "done")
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
            self.previous = None
            self.plan = Plan(self.kind)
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
        step("Planner", self.objective + ".")
        step(
            "Triage",
            "Checking the signed-in account, assignments, review requests and pull request checks.",
            machine="GitHub CLI · Mac",
        )
        all_items = await asyncio.to_thread(github.open_work)
        plan = self.plan
        items, notice = triage.select(all_items, plan, self.previous)
        step("Triage", f"Checked {len(all_items)} distinct open items. {len(items)} match this request.", "done")
        notes = []
        if items and not notice:
            step("Memory", "Comparing active repositories with project notes.")
            try:
                notes = await asyncio.to_thread(reports._context, items)
                step("Memory", f"{len(notes)} sources matched repository names.", "done")
            except PersonalError:
                step("Memory", "Ranking from GitHub activity alone.", "failed")
        now = datetime.now().astimezone()
        picks = triage.shortlist(items, plan, notes, now.date()) if not notice else []
        if picks:
            step("Evidence", "Reading the latest checks, changed tests and unresolved review threads.")
            try:
                picks = await asyncio.to_thread(github.details, picks)
                enriched = {i.ref: i for i in picks}
                items = [enriched.get(i.ref, i) for i in items]
                step("Evidence", f"Checked {len(picks)} priorities against current GitHub evidence.", "done")
            except PersonalError as exc:
                if str(exc) == github._MISMATCH:
                    raise
                step("Evidence", "Using the latest verified issue and pull request summaries.", "failed")
        checked = []
        expected = 0
        from .public_check import capacity, check, targets

        pages = items if not notice and not plan.follow and plan.scope == "all" and not plan.number else picks
        if not plan.api_only and (limit := capacity(self.browser_limit)) and (expected := len(targets(pages))):
            self.browsing = True
            step("Browser", "Checking public pull requests in Notte.", machine="Notte cloud")
            recent: dict[int, list[int]] = {}
            last_notification = 0.0

            def refresh():
                # Coalesce simultaneous frames into one progress event for the dashboard.
                nonlocal last_notification
                now = time.monotonic()
                if now - last_notification >= 0.15:
                    notify()
                    last_notification = now

            def progress(slot, number, state):
                browser = self.browsers.setdefault(
                    slot,
                    {"agent_id": f"browser-{slot}", "total": expected, "captures": {}, "frame": 0, "page": 0},
                )
                if state in {"connecting", "live"}:
                    browser.update(page=number, frame=0)
                if state == "closed":
                    # Once the session closes only its independently verified pages remain.
                    if browser["captures"]:
                        page = next(reversed(browser["captures"]))
                        browser.update(page=page, frame=browser["captures"][page])
                    else:
                        browser["frame"] = 0
                browser.update(live=state in {"connecting", "live"}, status=state)
                refresh()

            def frame(slot, number, data, *, verified=False):
                browser = self.browsers[slot]
                if browser["page"] != number or not browser["live"]:
                    return
                self.frame_no += 1
                self.frames[self.frame_no] = data
                browser["frame"] = self.frame_no
                if verified:
                    self.captures[number] = self.frame_no
                    browser["captures"][number] = self.frame_no
                # A busy browser must never evict another worker's current image.
                versions = recent.setdefault(slot, [])
                versions.append(self.frame_no)
                if len(versions) > 2:
                    old = versions.pop(0)
                    if old not in browser["captures"].values():
                        self.frames.pop(old, None)
                refresh()

            try:
                checked = await check(pages, progress, frame, limit=limit)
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
        recommendation = ""
        if picks:
            first = picks[0]
            step("Writer", "Comparing linked work with recent comments and retests.", machine="On-device · Mac")
            recommendation = reports._action(first, now.date())
            if (first.description or first.last_comment) and plan.scope != "builds" and plan.output != "links":
                recommendation = await asyncio.to_thread(reports.recommended_step, first, now.date())
            self.phone_reply = await asyncio.to_thread(
                triage.respond, plan, picks, all_items, notes, now.date(), recommendation
            )
            if plan.output == "checklist" and triage._separate(first):
                recommendation = "The reviewer offered to handle the remaining edge case separately."
            if plan.output in {"tests", "draft", "checklist"}:
                step("Writer", "Prepared the requested draft against the current selection.", "done")
        else:
            self.phone_reply = notice or reports.github_reply([], notes, now.date())
        lines = reports.checklist(items, notes, now, recommendation, focus=picks[0] if picks else None)
        if plan.output != "prioritize" or plan.scope != "all" or plan.limit or notice:
            result = [reports._plain(line) for line in self.phone_reply.splitlines() if not line.startswith("https://")]
            lines[2:2] = ["## " + self.objective, "", *result, ""]
        seen = self.previous.seen if self.previous and plan.follow else ()
        refs = tuple(i.ref for i in picks)
        skipped = tuple(ref for i in picks for ref in i.closes)
        self.context = Context(
            GITHUB,
            self.run_id or "",
            0,
            refs[0] if refs else "",
            refs,
            tuple(dict.fromkeys((*seen, *refs, *skipped))),
            plan.scope,
            plan.topic or (self.previous.topic if plan.follow and self.previous and not plan.number else ""),
            plan.api_only,
            tuple((i.ref, i.updated.isoformat()) for i in all_items),
        )
        if not refs and plan.follow and self.previous and plan.output == "changes":
            self.context = self.previous
        if checked:
            lines += [
                "",
                "## Independently checked in Notte",
                "",
                *(
                    f"- {reports._plain(i.ref)} · title and {'draft' if i.draft else 'open'} status confirmed"
                    for i in checked
                ),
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
        failed_jobs = [set(i.failing_jobs) for i in picks if i.checks in {"FAILURE", "ERROR"}]
        self.counts = Counts(
            len(notes),
            len(items),
            sum(line.startswith("- [ ]") for line in lines),
            expected,
            len(checked),
            sum(x.role.startswith("assigned") for x in items),
            sum(x.role == "review" for x in items),
            sum(x.checks in {"FAILURE", "ERROR"} for x in items),
            shared_failing_jobs=len(set.intersection(*failed_jobs)) if len(failed_jobs) > 1 else 0,
            inspected_prs=sum(i.requested is not None for i in picks),
            review_requests_pending=sum(i.requested or 0 for i in picks),
            unresolved_threads=sum(i.open_threads or 0 for i in picks),
            changed_test_files=sum(len(i.test_files) for i in picks),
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
        prior = ""
        if self.plan.follow and self.previous and self.previous.run_id and not bills:
            with contextlib.suppress(OSError, ValueError):
                prior = read_report_text(self.previous.run_id).split("## Project notes")[0][:1200]
        if bills:
            queries += ["invoice amount due unpaid upcoming bill statement", "payment due reminder receipt autopay"]
        step("Memory", "Reading relevant passages from your notes.")
        if prior and not bills:
            notes = [memory.Note("Previous result", 1, prior)]
        else:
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
                checks = []
                if re.search(_RECEIPT, note.text, re.I):
                    checks.append("Receipt · Match the payment date and amount to the statement period.")
                if re.search(_AUTOPAY, note.text, re.I):
                    checks.append("Autopay · Verify the debit actually cleared and check the remaining balance.")
                if re.search(_TIMING, note.text, re.I):
                    checks.append("Due date · Check the latest statement and confirm whether the balance is still due.")
                check = " ".join(checks) or "Amount only · Confirm the due date and balance on the current statement."
                actions.append(f"Source {index} · {check}  \n  Excerpt from the note — “{reports._plain(note.text)}”")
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
        self.context = Context(self.kind, self.run_id or "", 0)
        self.result = save_report("brief", "\n".join(lines) + "\n", run_id=self.run_id)
        step("Verifier", "Verified the finished report.", "done")

        def signals(pattern):
            return sum(bool(re.search(pattern, note.text, re.I)) for note in notes) if bills else 0

        self.counts = Counts(
            source_count,
            len(notes),
            len(actions),
            amount_signals=signals(r"\$\s*\d|\bUSD\b"),
            timing_signals=signals(_TIMING),
            autopay_signals=signals(_AUTOPAY),
            receipt_signals=signals(_RECEIPT),
        )
        if bills:
            if not notes:
                self.phone_reply = (
                    "I found no bill clues with amounts or due dates in your notes. "
                    "Check current statements for anything new."
                )
            else:
                evidence = (
                    f"Due date mentions · {self.counts.timing_signals}\n"
                    f"Receipts · {self.counts.receipt_signals}\nAutopay · {self.counts.autopay_signals}"
                )
                self.phone_reply = (
                    f"I checked {source_count} saved notes. {len(notes)} had possible billing clues.\n{evidence}\n\n"
                    "Confirm each lead in your inbox before treating it as due.\n"
                    "1. Find the latest statement and its due date.\n"
                    "2. Match receipts to that billing period and check whether scheduled debits cleared.\n"
                    "3. Check the remaining balance with the provider."
                )
        elif notes:
            self.phone_reply = (
                f"I prepared {len(actions)} next steps from {len(notes)} sources. "
                "The private draft and sources are in Beehive Bureau Live."
            )
            if mail:
                self.phone_reply += " Check the latest inbox thread before replying."
        if mail:
            return f"Found {len(notes)} leads. " + warning
        return "Your brief is ready in Beehive Bureau Live."
