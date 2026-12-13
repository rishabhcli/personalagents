"""Read public GitHub pages in a disposable, signed-out Notte cloud browser."""

import asyncio
import re
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from ..browser import _default_client
from ..settings import BureauSettings
from . import PersonalError
from .github import Work


def targets(items: list[Work]) -> list[Work]:
    return sorted(
        (
            i
            for i in items
            if i.public
            and not i.role.endswith("issue")
            and re.fullmatch(r"https://github.com/[\w-]+/[\w.-]+/pull/[1-9]\d*", i.url, re.ASCII)
        ),
        key=lambda i: i.updated,
        reverse=True,
    )[:3]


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


async def check(items: list[Work], progress, frame) -> list[Work]:
    pages = targets(items)
    if not pages:
        return []
    session = _session()
    confirmed = []
    await asyncio.to_thread(session.start, tries=1)
    try:
        # CDP, cookies and interactive viewer URLs never enter the dashboard.
        endpoint = await asyncio.to_thread(session.cdp_url)
        async with async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(endpoint, timeout=20000)
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()
            allowed = None

            async def read_only(route):
                req = route.request
                url = urlsplit(req.url)
                css = (
                    req.resource_type == "stylesheet"
                    and url.scheme == "https"
                    and url.netloc == "github.githubassets.com"
                )
                document = req.resource_type == "document" and req.url == allowed
                if req.method != "GET" or not (document or css):
                    return await route.abort()
                # Continue in the remote browser. route.fetch would load the page on the host.
                await route.continue_()

            await context.route("**/*", read_only)
            await page.set_viewport_size({"width": 1160, "height": 760})

            async def stream():
                while True:
                    await asyncio.sleep(0.32)
                    target = allowed
                    if target and page.url == target:
                        try:
                            image = await page.screenshot(type="jpeg", quality=62, timeout=2000)
                        except PlaywrightError:
                            # Navigation can replace the document mid-capture.
                            continue
                        if page.url == allowed == target:
                            frame(image)

            async with asyncio.TaskGroup() as tasks:
                capture = tasks.create_task(stream())
                try:
                    for item in pages:
                        progress(len(confirmed), len(pages))
                        allowed = item.url
                        response = await page.goto(allowed, wait_until="load", timeout=20000)
                        if not response or response.status != 200 or page.url != allowed:
                            break
                        heading = " ".join((await page.locator("h1").first.inner_text(timeout=4000)).split())
                        status = page.locator('main [class*="StateLabel"]').filter(has_text="Open")
                        if item.title not in heading or f"#{item.number}" not in heading or not await status.count():
                            break
                        if (await status.first.inner_text()).strip() != "Open":
                            break
                        image = await page.screenshot(type="jpeg", quality=72, timeout=5000)
                        if page.url != allowed:
                            break
                        frame(image, verified=True)
                        confirmed.append(item)
                finally:
                    capture.cancel()
    finally:
        await asyncio.to_thread(session.stop)
    return confirmed
