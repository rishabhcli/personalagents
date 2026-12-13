"""One fixed GitHub capability via the operator's OS-keyring-backed gh login."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime

from . import PersonalError, grant_access, read_grant, run_local
from .memory import clean

# This is the entire GitHub operation set. No user, model or Markdown text enters a query.
_FILTERS = {
    "review": "is:pr user-review-requested:@me",
    "assigned PR": "is:pr assignee:@me",
    "assigned issue": "is:issue assignee:@me",
    "my PR": "is:pr author:@me",
    "my issue": "is:issue author:@me",
}
_QUERY = """
query BureauWork($filter: String!, $after: String) {
  viewer { login databaseId }
  search(query: $filter, type: ISSUE, first: 50, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      __typename
      ... on Issue {
        id number title state updatedAt repository { nameWithOwner visibility } author { login }
        bodyText
        comments(last: 1) { nodes { bodyText createdAt } }
      }
      ... on PullRequest {
        id number title state updatedAt repository { nameWithOwner visibility } author { login }
        isDraft reviewDecision mergeStateStatus
        closingIssuesReferences(first: 25) { nodes { number repository { nameWithOwner } } }
        bodyText
        comments(last: 1) { nodes { bodyText createdAt } }
        commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
      }
    }
  }
}
"""
_MISMATCH = "GitHub account mismatch. Switch back to the enrolled account in gh or disconnect it."
_PARTIAL = "GitHub returned incomplete or changing results. No checklist saved. Try again."


def _identity() -> dict:
    # Require a keyring entry. Environment tokens and plaintext gh configurations are not accepted.
    active = json.loads(
        run_local(
            [
                "gh",
                "auth",
                "status",
                "--json",
                "hosts",
                "--jq",
                '[.hosts["github.com"][] | select(.active) | {login,state,tokenSource}]',
            ]
        )
    )
    if len(active) != 1 or active[0]["state"] != "success" or active[0]["tokenSource"] != "keyring":
        raise PersonalError("Sign in to github.com with gh using the OS keyring.")
    user = json.loads(
        run_local(["gh", "api", "--hostname", "github.com", "--method", "GET", "user", "--jq", "{login, id}"])
    )
    if user["login"] != active[0]["login"] or type(user["id"]) is not int or user["id"] <= 0:
        raise PersonalError(_MISMATCH)
    return {"provider": "gh", "action": "triage", "login": user["login"], "id": user["id"]}


def connect(login: str) -> None:
    identity = _identity()
    if identity["login"].casefold() != login.casefold():
        raise PersonalError(_MISMATCH)
    grant_access("github", identity)


@dataclass(frozen=True, repr=False)
class Work:
    repo: str
    number: int
    title: str
    role: str
    updated: datetime
    merge: str = ""
    review: str = ""
    checks: str = ""
    draft: bool = False
    public: bool = False
    description: str = ""
    last_comment: str = ""
    closes: tuple[str, ...] = ()
    node_id: str = ""
    failing_jobs: tuple[str, ...] = ()
    test_files: tuple[str, ...] = ()
    open_threads: int | None = None
    requested: int | None = None
    latest_commit: str = ""

    @property
    def open_risk(self) -> str:
        """Extract the actual paragraph reporting an unresolved finding, preserving its context."""
        return next(
            (
                line
                for line in self.last_comment.splitlines()
                if re.search(
                    r"(?i)\b(?:open risk|still (?:fails|broken|blocked)|remaining (?:issue|risk|bug)|"
                    r"unresolved (?:issue|bug)|found (?:while|during) testing|regression found)\b",
                    line,
                )
            ),
            "",
        )

    @property
    def blocking(self) -> bool:
        return bool(re.search(r"(?i)\b(?:blocked|blocking|blocker|blocks|regression|outage)\b", self.description))

    @property
    def ref(self) -> str:
        return f"{self.repo}#{self.number}"

    @property
    def url(self) -> str:
        kind = "issues" if self.role.endswith("issue") else "pull"
        return f"https://github.com/{self.repo}/{kind}/{self.number}"

    @property
    def next_step(self) -> tuple[int, str]:
        if self.role == "review":
            return 0, "Review the proposed changes"
        if self.role == "assigned issue":
            return 1, "Scope the assigned issue and pick a next step"
        if self.review == "CHANGES_REQUESTED":
            return 2, "Address requested changes"
        if self.checks in {"FAILURE", "ERROR"}:
            return 3, "Investigate failing checks"
        if self.merge == "DIRTY":
            return 4, "Check whether this is still needed before resolving conflicts"
        if self.draft:
            return 5, "Finish the draft or identify what is blocking it"
        if self.review == "REVIEW_REQUIRED":
            return 6, "Follow up on required review"
        if self.role == "my issue":
            return 7, "Check progress on the issue"
        if self.merge in {"BLOCKED", "BEHIND", "UNSTABLE"} or self.checks == "PENDING":
            return 8, "Check what is blocking this pull request"
        return 9, "Revisit the pull request and decide the next step"


def _work(node: dict, role: str, login: str) -> Work:
    issue = role.endswith("issue")
    repo = node["repository"]["nameWithOwner"]
    if (
        node["__typename"] != ("Issue" if issue else "PullRequest")
        or node["state"] != "OPEN"
        or (role.startswith("my ") and node["author"]["login"] != login)
        or not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII)
        or type(node["number"]) is not int
        or node["number"] <= 0
    ):
        raise PersonalError(_PARTIAL)
    commits = [] if issue else node["commits"]["nodes"]
    rollup = commits[0]["commit"]["statusCheckRollup"] if commits else None
    comments = (node.get("comments") or {}).get("nodes") or []

    def paragraphs(text, limit):
        return "\n".join(filter(None, (clean(line, 2800) for line in (text or "").splitlines())))[:limit]

    linked = (node.get("closingIssuesReferences") or {}).get("nodes") or []
    return Work(
        repo,
        node["number"],
        clean(node["title"], 180) or "(title withheld)",
        role,
        datetime.fromisoformat(node["updatedAt"]),
        node.get("mergeStateStatus") or "",
        node.get("reviewDecision") or "",
        rollup["state"] if rollup else "",
        bool(node.get("isDraft")),
        node["repository"].get("visibility") == "PUBLIC",
        paragraphs(node.get("bodyText"), 16000),
        paragraphs(comments[-1].get("bodyText"), 6000) if comments else "",
        tuple(f"{issue['repository']['nameWithOwner']}#{issue['number']}" for issue in linked),
        node.get("id") or "",
    )


def _group(role: str, grant: dict) -> list[Work]:
    items = {}
    variables = {
        "filter": f"is:open {_FILTERS[role]} sort:updated-desc",
    }
    for _ in range(20):  # GitHub search caps each query at 1,000 results.
        result = json.loads(
            run_local(
                ["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"],
                data=json.dumps({"query": _QUERY, "variables": variables}),
            )
        )
        if result.get("errors"):
            raise PersonalError(_PARTIAL)
        if result["data"]["viewer"] != {"login": grant["login"], "databaseId": grant["id"]}:
            raise PersonalError(_MISMATCH)
        group = result["data"]["search"]
        for node in group["nodes"]:
            item = _work(node, role, grant["login"])
            items[item.ref] = item
        if not group["pageInfo"]["hasNextPage"]:
            if len(items) != group["issueCount"]:
                raise PersonalError(_PARTIAL)
            return list(items.values())
        variables["after"] = group["pageInfo"]["endCursor"]
    raise PersonalError(_PARTIAL)


def open_work() -> list[Work]:
    grant = read_grant("github")
    if grant != _identity():
        raise PersonalError(_MISMATCH)
    items = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        # Preserve role precedence regardless of which query returns first.
        for group in pool.map(lambda role: _group(role, grant), _FILTERS):
            for item in group:
                items.setdefault(item.ref, item)
    return sorted(items.values(), key=lambda w: (w.next_step[0], -w.updated.timestamp(), w.ref))


_DETAIL_QUERY = """
query BureauReview($ids: [ID!]!) {
  viewer { login databaseId }
  nodes(ids: $ids) {
    ... on PullRequest {
      id url state updatedAt
      reviewRequests(first: 1) { totalCount }
      reviewThreads(first: 50) { nodes { isResolved isOutdated } }
      files(first: 100) { nodes { path } }
      commits(last: 1) { nodes { commit {
        messageHeadline
        statusCheckRollup {
          contexts(first: 50) { nodes {
            ... on CheckRun { name conclusion }
            ... on StatusContext { context state }
          } }
        }
      } } }
    }
  }
}
"""


def details(items: list[Work]) -> list[Work]:
    """Look up a bounded selection of PRs returned by the enrolled account's open-work search."""
    selection = [item for item in items if item.node_id and not item.role.endswith("issue")][:5]
    if not selection:
        return items
    grant = read_grant("github")
    raw = run_local(
        ["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"],
        data=json.dumps({"query": _DETAIL_QUERY, "variables": {"ids": [i.node_id for i in selection]}}),
    )
    response = json.loads(raw)
    if response.get("errors"):
        raise PersonalError(_PARTIAL)
    data = response["data"]
    if data["viewer"] != {"login": grant["login"], "databaseId": grant["id"]}:
        raise PersonalError(_MISMATCH)
    updated = {}
    for item, pr in zip(selection, data["nodes"], strict=True):
        if (
            not pr
            or pr["id"] != item.node_id
            or pr["url"] != item.url
            or pr["state"] != "OPEN"
            or datetime.fromisoformat(pr["updatedAt"]) != item.updated
        ):
            raise PersonalError(_PARTIAL)
        commits = pr["commits"]["nodes"]
        last = commits[0]["commit"] if commits else {}
        checks = (last.get("statusCheckRollup") or {}).get("contexts", {}).get("nodes", [])
        failures = dict.fromkeys(
            clean(c.get("name") or c.get("context") or "", 85)
            for c in checks
            if (c.get("conclusion") or c.get("state")) in {"ERROR", "FAILURE", "TIMED_OUT", "ACTION_REQUIRED"}
        )
        paths = (pr.get("files") or {}).get("nodes", [])
        updated[item.ref] = replace(
            item,
            failing_jobs=tuple(name for name in failures if name),
            test_files=tuple(
                f["path"]
                for f in paths
                if re.search(r"(?i)(?:^|[./_-])(?:tests?|spec)(?:[./_-]|$)", f["path"])
                and re.fullmatch(r"[\w./-]{1,170}", f["path"], re.ASCII)
                and ".." not in f["path"]
            ),
            requested=pr["reviewRequests"]["totalCount"],
            open_threads=sum(not r["isResolved"] and not r["isOutdated"] for r in pr["reviewThreads"]["nodes"]),
            latest_commit=clean(last.get("messageHeadline", ""), 145),
        )
    return [updated.get(i.ref, i) for i in items]
