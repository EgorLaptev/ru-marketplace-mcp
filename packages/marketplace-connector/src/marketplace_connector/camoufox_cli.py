"""Camoufox operator commands for the dedicated marketplace profile."""

from __future__ import annotations

import asyncio
import sys

from mcp_core.errors import TransportDownError
from mcp_core.sources import BY_NAME, LOGIN_UNBLOCK_SOURCES
from mcp_core.transport.camoufox_browser import marketplace_context, probe
from playwright.async_api import Error as PlaywrightError


def browser_command(*, visible: bool) -> int:
    return manual_session([], 0) if visible else status()


def status() -> int:
    report = asyncio.run(probe())
    if report["reachable"]:
        print("Camoufox: ready. Browser sessions start on demand.", file=sys.stderr)
        return 0
    print(report["reason"], file=sys.stderr)
    return 1


def manual_session(pages: list[tuple[str, str]], wait_s: float) -> int:
    async def open_and_wait() -> None:
        sources = (
            [BY_NAME[name] for name, _ in pages] if pages else [s for s in BY_NAME.values() if s.kind == "marketplace"]
        )
        hosts = {host for source in sources for host in source.page_hosts}
        async with marketplace_context(hosts, headless=False) as browser:
            for name, url in pages:
                page = await browser.new_page()
                try:
                    await page.goto(url, wait_until="commit", timeout=15_000)
                except PlaywrightError:
                    print(f"  {name}: the page did not finish opening.", file=sys.stderr)
                action = "log in by hand" if name in LOGIN_UNBLOCK_SOURCES else "pass the site's check by hand"
                print(f"  {name}: {action} if prompted.", file=sys.stderr)
            if sys.stdin.isatty():
                print("Press Enter to close Camoufox and save the session...", file=sys.stderr)
                await asyncio.to_thread(input)
            elif pages:
                print(f"Waiting {wait_s:g}s for you to finish in Camoufox.", file=sys.stderr)
                await asyncio.sleep(wait_s)
            else:
                await browser.wait_for_event("close", timeout=0)

    try:
        asyncio.run(open_and_wait())
    except EOFError:
        pass
    except KeyboardInterrupt:
        return 130
    except TransportDownError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
