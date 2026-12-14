"""Parallel read-only workers, each with its own signed-out Notte browser."""

import asyncio
import logging
import re
from collections import deque
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from ..browser import _default_client
from ..settings import BureauSettings
from . import PersonalError
from .github import Work

log = logging.getLogger(__name__)


def targets(items: list[Work]) -> list[Work]:
    unique = {}
    for item in sorted(items, key=lambda i: i.updated, reverse=True):
        if (
            item.public
            and not item.role.endswith("issue")
            and re.fullmatch(r"https://github.com/[\w-]+/[\w.-]+/pull/[1-9]\d*", item.url, re.ASCII)
            and item.repo.split("/")[1] not in {".", ".."}
        ):
            unique.setdefault(item.url.casefold(), item)
    return list(unique.values())


def _session():
    settings = BureauSettings.from_env()
    if not settings.notte_api_key or settings.max_browsers < 1:
        raise PersonalError("Notte cloud browsing is unavailable.")
    return _default_client(settings).Session(
        record_session=False,
        log_session=False,
        proxies=False,
        solve_captchas=False,
        idle_timeout_minutes=3,
        max_duration_minutes=5,
    )


@asynccontextmanager
async def _remote(chromium):
    # A cancelled thread can still finish creating a paid session. Join it
    # before stopping, including when cancelled during the initial POST.
    session = _session()
    starting = asyncio.create_task(asyncio.to_thread(session.start, tries=1))
    try:
        await asyncio.shield(starting)
        endpoint = await asyncio.to_thread(session.cdp_url)
        browser = await chromium.connect_over_cdp(endpoint, timeout=20000)
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else await context.new_page()
        await page.set_viewport_size({"width": 1160, "height": 760})
        yield page
    finally:
        with suppress(Exception):
            await starting
        try:
            await asyncio.shield(asyncio.to_thread(session.stop))
        except Exception as exc:
            log.warning("Notte session cleanup: %s", type(exc).__name__)


async def _verify(page, item: Work, publish) -> bool:
    # One allowlist per worker and per assignment. Never use route.fetch,
    # which would send the request from the Mac instead of Notte.
    target = item.url

    async def read_only(route):
        req = route.request
        url = urlsplit(req.url)
        css = req.resource_type == "stylesheet" and url.scheme == "https" and url.netloc == "github.githubassets.com"
        document = req.resource_type == "document" and req.url == target
        if req.method != "GET" or not (document or css):
            return await route.abort()
        await route.continue_()

    async def stream():
        while True:
            await asyncio.sleep(0.4)
            try:
                if page.url == target and await page.locator("h1").first.is_visible():
                    image = await page.screenshot(type="jpeg", quality=62, timeout=2000)
                    if page.url == target:
                        publish(image)
            except PlaywrightError:
                continue

    await page.context.route("**/*", read_only)
    try:
        async with asyncio.TaskGroup() as tasks:
            capture = tasks.create_task(stream())
            try:
                response = await page.goto(target, wait_until="load", timeout=20000)
                if not response or response.status != 200 or page.url != target:
                    return False
                heading = " ".join((await page.locator("h1").first.inner_text(timeout=4000)).split())
                expected = "Draft" if item.draft else "Open"
                status = page.locator('main [class*="StateLabel"]').filter(has_text=expected)
                if item.title not in heading or not heading.endswith(f"#{item.number}") or not await status.count():
                    return False
                if (await status.first.inner_text()).strip() != expected:
                    return False
            finally:
                capture.cancel()
        image = await page.screenshot(type="jpeg", quality=72, timeout=5000)
        if page.url != target:
            return False
        publish(image, verified=True)
        return True
    finally:
        await page.context.unroute("**/*", read_only)


def capacity(limit: int | None = None) -> int:
    configured = BureauSettings.from_env().max_browsers
    return max(0, configured if limit is None else min(limit, configured))


async def check(items: list[Work], progress, frame, *, limit: int | None = None) -> list[Work]:
    pages = targets(items)
    slots = min(len(pages), capacity(limit))
    if slots <= 0:
        return []
    # Reserve a distinct assignment for each browser before connecting. A fast
    # session can then pick up overflow, but never consume a slower one's work.
    pending = deque(enumerate(pages[slots:], slots + 1))
    confirmed = {}

    async def worker(slot, chromium):
        number, item = slot, pages[slot - 1]
        progress(slot, number, "connecting")
        try:
            async with _remote(chromium) as page:
                while True:
                    progress(slot, number, "live")

                    def publish(image, *, verified=False, index=number):
                        frame(slot, index, image, verified=verified)

                    try:
                        if await _verify(page, item, publish):
                            confirmed[number] = item
                    except Exception as exc:
                        # Exceptions may contain a private CDP endpoint. Only report their type.
                        log.info("Public page check interrupted: %s", type(exc).__name__)
                    progress(slot, number, "verified" if number in confirmed else "unavailable")
                    if not pending:
                        break
                    number, item = pending.popleft()
        except Exception as exc:
            log.warning("Notte browser unavailable: %s", type(exc).__name__)
        finally:
            progress(slot, 0, "closed")

    # The personal service runs one job at a time. Share the Playwright driver,
    # never a browser context, between concurrent workers. Preserve input order.
    async with async_playwright() as pw:
        with suppress(TimeoutError):
            async with asyncio.timeout(90), asyncio.TaskGroup() as group:
                for slot in range(1, slots + 1):
                    group.create_task(worker(slot, pw.chromium))
    return [confirmed[i] for i in sorted(confirmed)]
