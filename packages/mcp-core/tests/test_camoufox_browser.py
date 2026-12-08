from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp_core.transport import camoufox_browser, chrome_cdp
from mcp_core.transport.attempt_deadline import bounded_attempt, current_attempt_credit, spend_attempt_credit
from playwright.async_api import Error


@pytest.mark.req("R-CAMOUFOX", "R-CAMOUFOX.selection")
@pytest.mark.asyncio
async def test_open_page_selects_camoufox_with_the_callers_host_policy(monkeypatch):
    monkeypatch.setenv("MCP_BROWSER", "camoufox")
    url = "https://shop.example/"
    calls = []

    async def goto(target, **_options):
        assert target == url
        return SimpleNamespace(status=200)

    page = SimpleNamespace(url=url, goto=goto)

    async def new_page():
        return page

    @asynccontextmanager
    async def context(hosts):
        calls.append(hosts)
        yield SimpleNamespace(new_page=new_page)

    def wrong_backend():
        pytest.fail("the Chrome context was selected for a Camoufox call")

    monkeypatch.setattr(camoufox_browser, "marketplace_context", context)
    monkeypatch.setattr(chrome_cdp, "get_context", wrong_backend)
    async with chrome_cdp.open_page(url, wait_ms=0, allowed_hosts={"shop.example"}) as result:
        assert result is page
    assert calls == [frozenset({"shop.example"})]


@pytest.mark.req("R-CAMOUFOX", "R-CAMOUFOX.startup-deadline")
@pytest.mark.asyncio
async def test_local_startup_uses_the_attempts_existing_credit():
    async def open_browser():
        credit = current_attempt_credit()
        assert credit is not None
        deadline = credit.timeout.when()
        with spend_attempt_credit():
            assert credit.timeout.when() == credit.max_deadline
            await asyncio.sleep(0.01)
        assert deadline < credit.timeout.when() < credit.max_deadline
        assert 0 < credit.left_s < 1

    await bounded_attempt(open_browser(), timeout_s=1)


@pytest.mark.req("R-CAMOUFOX", "R-CAMOUFOX.hosts", "R-CDP-REDIRECT-GUARD")
@pytest.mark.cdp
@pytest.mark.asyncio
async def test_real_camoufox_blocks_a_second_hop_before_network_dispatch(tmp_path: Path):
    pytest.importorskip("camoufox")
    camoufox_browser.installed_executable()
    requests = []

    async def serve(reader, writer):
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            path = raw.split(b" ", 2)[1]
            requests.append(path)
            if path == b"/first":
                response = b"302 Found\r\nLocation: /second"
            elif path == b"/second":
                response = f"302 Found\r\nLocation: http://localhost:{port}/foreign".encode()
            else:
                response = b"200 OK"
            writer.write(b"HTTP/1.1 " + response + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        except (OSError, EOFError):
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        profile = tmp_path / "browser"
        async with camoufox_browser.context({"127.0.0.1"}, profile=profile) as ctx:
            page = await ctx.new_page()
            response = await page.goto(f"http://127.0.0.1:{port}/allowed")
            assert response is not None and response.ok
            with pytest.raises(Error):
                await page.goto(f"http://127.0.0.1:{port}/first")
        # Reopening the profile with a different policy proves the foreign URL
        # is reachable and the profile does not reuse the previous guard.
        assert b"/first" in requests and b"/second" in requests
        assert b"/foreign" not in requests
        async with camoufox_browser.context({"localhost"}, profile=profile) as ctx:
            page = await ctx.new_page()
            response = await page.goto(f"http://localhost:{port}/foreign")
            assert response is not None and response.ok
        assert requests.count(b"/foreign") == 1
