"""Managed Auth only. A grant permits sign-in verification, never general browsing."""

import re
import time

import httpx

from . import PersonalError, grant_access, grant_path, read_grant

_ID = re.compile(r"[A-Za-z0-9_-]{6,160}")


def _client() -> httpx.Client:
    from personalagents.config import settings

    if not settings.notte_api_key:
        raise PersonalError("NOTTE_API_KEY is required for Managed Auth.")
    return httpx.Client(
        base_url="https://api.notte.cc",
        headers={"Authorization": f"Bearer {settings.notte_api_key}"},
        timeout=30,
        follow_redirects=False,
        trust_env=False,
    )


def sites() -> list[str]:
    with _client() as client:
        templates = client.get("/managed-auth/templates").raise_for_status().json()
        return sorted(
            t["slug"]
            for t in templates
            if t["connectable"] is True and t["status"] == "available" and re.fullmatch("[a-z0-9-]+", t["slug"])
        )


def connect(alias: str, connection: str) -> None:
    if alias == "github" or not _ID.fullmatch(connection):
        raise PersonalError("Choose a separate alias and a dedicated Notte Managed Auth connection ID.")
    grant_path(alias)
    # Compare locally. An accidental password pasted into the prompt must never be saved or sent.
    with _client() as client:
        for page in range(1, 21):
            response = client.get("/managed-auth/connections", params={"page": page, "page_size": 50})
            listing = response.raise_for_status().json()
            if any((item.get("id") or item.get("connection_id")) == connection for item in listing["items"]):
                grant_access(alias, {"provider": "notte", "action": "login", "connection": connection})
                return
            if not listing["has_next"]:
                break
    raise PersonalError("No matching Managed Auth connection in this workspace. Nothing was saved.")


def _verify(client: httpx.Client, connection: str) -> None:
    # One create, no transport or login retries. No browser handles ever go to a model or a worker.
    session = (
        client.post(
            "/sessions/start",
            json={
                "auth_ids": [connection],
                "auth_retry": 0,
                "record_session": False,
                "log_session": False,
                "solve_captchas": False,
                "proxies": False,
                "idle_timeout_minutes": 3,
                "max_duration_minutes": 5,
            },
        )
        .raise_for_status()
        .json()
    )
    sid = session["session_id"]
    if not _ID.fullmatch(sid):
        raise PersonalError("Unexpected Notte session ID. Check the Notte console.")
    try:
        if (
            session["auth_ids"] != [connection]
            or session["record_session"] is not False
            or session["log_session"] is not False
        ):
            raise PersonalError("Notte did not confirm the requested account and privacy settings.")
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            auth = client.get(f"/sessions/{sid}/auth").raise_for_status().json()
            if auth["session_id"] != sid:
                break
            if auth["status"] == "active":
                ops = auth.get("operations") or []
                # A session verified inline can be active from creation, with no background operation.
                if (ops or session.get("status") == "active") and all(
                    op["connection_id"] == connection and op["status"] == "succeeded" and op["authenticated"] is True
                    for op in ops
                ):
                    return
                break
            if auth["status"] != "authenticating":
                break
            time.sleep(2)
        raise PersonalError("Notte could not confirm sign-in. Check the dedicated connection in Notte.")
    finally:
        closed = client.delete(f"/sessions/{sid}/stop").raise_for_status().json()
        if closed["session_id"] != sid or closed["status"] != "closed":
            raise PersonalError("Session closure unconfirmed. Check the Notte console.")


def login(alias: str) -> None:
    grant = read_grant(alias)
    if (
        alias == "github"
        or grant.get("provider") != "notte"
        or grant.get("action") != "login"
        or not _ID.fullmatch(grant.get("connection", ""))
    ):
        raise PersonalError("This account has no Managed Auth login grant.")
    with _client() as client:
        _verify(client, grant["connection"])
