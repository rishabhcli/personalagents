"""A single form submission or an independent read via a Notte browser."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from .outcomes import cents


async def route_portal(page: Any, portal: Any, url: str, *, writable: bool) -> None:
    """Carry the browser's exact request to ProxyGate over CDP. No public listener or operator routes."""
    import httpx

    async def forward(route):
        request = route.request
        if request.url != url or request.method not in (("GET", "POST") if writable else ("GET",)):
            await route.abort()
            return
        # Keep the capability URL out of the HTTP client's request log. No cookies or browser credentials.
        message = httpx.Request(
            request.method,
            url,
            headers={"content-type": request.headers.get("content-type", "")},
            content=request.post_data_buffer or b"",
        )
        try:
            async with httpx.ASGITransport(app=portal) as transport:
                response = await transport.handle_async_request(message)
                body = await response.aread()
            await route.fulfill(status=response.status_code, headers=dict(response.headers), body=body)
        except Exception:
            # An interrupted POST is never retried. The broker checks for an existing receipt.
            await route.abort()

    await page.route("**/*", forward)


async def drive_page(page: Any, url: str, form: dict | None, retry_s: float) -> dict:
    from playwright.async_api import Error

    page.set_default_timeout(10000)
    deadline = time.monotonic() + retry_s
    # Only navigation is retryable, while the tunnel hostname propagates.
    while True:
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            if response and response.status < 500:
                break
        except Error:
            if time.monotonic() >= deadline:
                raise
        if time.monotonic() >= deadline:
            raise ValueError("payment portal unavailable")
        await asyncio.sleep(1)
    if response.status != 200 or page.url != url:
        raise ValueError("payment portal did not load the assigned page")

    if form is None:
        text = await page.locator("main").inner_text()
        posted = re.search(r"Paid so far:\s*\$([\d,.]+\d)", text)
        status = re.search(r"Status:\s*(paid|partial)\b", text)
        if not posted or not status:
            raise ValueError("no posted payment visible")
        return {"posted_cents": cents(posted[1].replace(",", "")), "status": status[1]}

    if set(form) != {"method", "amount"} or form["method"] != "bank" or cents(form["amount"]) <= 0:
        raise ValueError("expected an approved bank payment")
    pay = page.locator('form[method="post" i]')
    if await pay.count() != 1 or await pay.evaluate("f => f.action") != url:
        raise ValueError("unexpected payment form")
    bank = pay.locator('input[name="method"][value="bank"]')
    if "no fee" not in (await bank.locator("..").inner_text()).lower():
        raise ValueError("cannot establish a fee-free bank account")
    await bank.check()
    await pay.locator('input[name="amount"]').fill(str(form["amount"]))
    for addon in await pay.locator('input[name="addon"][type="checkbox"]').all():
        await addon.uncheck()
    fields = await pay.evaluate("f => Array.from(new FormData(f).entries())")
    if len(fields) != len(form) or dict(fields) != form:
        raise ValueError("browser fields differ from the approval")
    # No retries past this point. The proxy persists the attempt and captures the original receipt.
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url == url) as posted_response:
        await pay.locator('button[type="submit"]').click()
    if (await posted_response.value).status != 200:
        raise ValueError("payment not confirmed")
    await page.locator("main").get_by_text("Payment received", exact=True).wait_for()
    text = await page.locator("main").inner_text()
    receipt = re.search(r"Confirmation number:\s*(BL-[A-Z0-9]{6})\b", text)
    paid = re.search(r"Paid\s*\$([\d,]+\.\d{2})", text)
    if not receipt or not paid or cents(paid[1].replace(",", "")) != cents(form["amount"]):
        raise ValueError("payment receipt mismatch")
    return {"confirmation": receipt[1], "amount_cents": cents(form["amount"])}


async def payment_step(state: Any, agent: Any, commit: dict) -> dict:
    """No user-supplied navigation or fields. Require a fresh browser for each role."""
    cid = commit["id"]
    verifier = agent["role"] == "verifier"
    if agent["commit_id"] != cid or commit["action"] != "pay" or not commit["predicate"]:
        raise ValueError("missing assigned payment")
    p = json.loads(commit["predicate"])
    path = "/bill/" + p["entity"] if verifier else "/pay/" + p["entity"]
    if verifier:
        if commit["status"] != "executed":
            raise ValueError("no executed payment to verify")
        form = None
    else:
        reason, _ = state.check_write(agent, commit["site"], "POST", path)
        if reason or state.pending_steps(cid) != 1:
            raise ValueError("payment is not authorized")
        form = state.approved_form(cid)
    aid = agent["id"]
    step = "reread" if verifier else "submit"
    try:
        result = await state.browser.payment_page(aid, commit["site"], path, form)
        if verifier:
            expected = {
                "posted_cents": p["posted_before"] + p["amount_cents"],
                "status": "partial" if p["amount_cents"] < p["due_cents"] else "paid",
            }
            if result != expected:
                raise ValueError("posted payment mismatch")
        else:
            receipt = state.broker.conn.execute(
                "SELECT confirmation FROM receipts WHERE commit_id=?", (cid,)
            ).fetchone()
            if not receipt or receipt[0] != result["confirmation"] or result["amount_cents"] != p["amount_cents"]:
                raise ValueError("unmatched confirmation")
    except Exception as exc:
        state.broker.emit("browser.failed", aid, commit_id=cid, step=step, reason=type(exc).__name__)
        # SDK errors can include the CDP address, capability URL or viewer credentials.
        raise RuntimeError(f"browser {step} unconfirmed, check the existing state before any further action") from None
    state.broker.emit("browser.checked", aid, commit_id=cid, step=step, **result)
    return result
