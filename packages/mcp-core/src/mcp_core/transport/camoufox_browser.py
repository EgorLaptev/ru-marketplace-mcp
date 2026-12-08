"""Local Firefox browser with a fail-closed main-document host policy."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from collections.abc import AsyncIterator, Collection
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from mcp_core.errors import TransportDownError
from mcp_core.transport.attempt_deadline import spend_attempt_credit

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext

_INSTALL_HINT = "Install the browser extra and run `python -m camoufox fetch`."
_START_TIMEOUT_S = 45
_BROWSER_ENV = {
    "APPDATA",
    "DISPLAY",
    "HOME",
    "LANG",
    "LC_ALL",
    "LOCALAPPDATA",
    "PATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USERPROFILE",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "XDG_DATA_HOME",
    "XDG_RUNTIME_DIR",
}

# Playwright routing sees only the first URL in a redirect chain. Firefox
# webRequest checks each outgoing HTTP(S) hop before the network dispatch.
_GUARD = """
function isAllowed(raw) {
    const url = new URL(raw);
    const host = url.hostname.toLowerCase().replace(/\\.$/, "");
    return !url.username && !url.password && hosts.some(allowed =>
        host === allowed || (allowed.startsWith(".") && host.length > allowed.length
            && host.endsWith(allowed)));
}
browser.webRequest.onBeforeRequest.addListener(
    ({url}) => {
        try {
            return {cancel: !isAllowed(url)};
        } catch {
            return {cancel: true};
        }
    },
    {urls: ["http://*/*", "https://*/*"], types: ["main_frame"]},
    ["blocking"]
);
fetch(ready, {credentials: "omit", cache: "no-store"}).catch(() => {});
"""


def enabled() -> bool:
    return os.environ.get("MCP_BROWSER", "").strip().lower() == "camoufox"


def profile_dir() -> Path:
    configured = os.environ.get("CAMOUFOX_PROFILE")
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "marketplace-mcp" / "camoufox"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "marketplace-mcp" / "camoufox"


def _write_guard(directory: Path, allowed_hosts: Collection[str], ready_url: str) -> None:
    manifest = {
        "manifest_version": 2,
        "name": "Marketplace MCP navigation policy",
        "version": "1.0",
        "permissions": ["webRequest", "webRequestBlocking", "http://*/*", "https://*/*"],
        "background": {"scripts": ["guard.js"]},
        "browser_specific_settings": {"gecko": {"id": "navigation@marketplace-mcp.local"}},
    }
    hosts = sorted({host.lower().removesuffix(".") for host in allowed_hosts})
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "guard.js").write_text(
        f"const hosts = {json.dumps(hosts)};\nconst ready = {json.dumps(ready_url)};\n{_GUARD}",
        encoding="utf-8",
    )


@asynccontextmanager
async def _guard_ready() -> AsyncIterator[tuple[str, asyncio.Event]]:
    ready = asyncio.Event()
    token = secrets.token_urlsafe(24)

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(1):
                request = await reader.readuntil(b"\r\n\r\n")
                if request.split(b"\r\n", 1)[0] == f"GET /{token} HTTP/1.1".encode("ascii"):
                    writer.write(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    server.close()
                    ready.set()
        except (OSError, EOFError, TimeoutError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(accept, "127.0.0.1", 0, limit=8192)
    async with server:
        port = server.sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}/{token}", ready


def installed_executable() -> str:
    try:
        from camoufox.multiversion import load_config
        from camoufox.pkgman import INSTALL_DIR, installed_interface, interface_supported, launch_path

        # The package's default resolver may clean or download its browser
        # cache. An operator installs Camoufox before the server starts.
        configured = os.environ.get("CAMOUFOX_EXECUTABLE_PATH")
        if configured:
            path = Path(configured).expanduser().resolve(strict=True)
            if path.is_file():
                return str(path)
            raise ValueError("the configured browser executable is not a file")
        root = Path(INSTALL_DIR).resolve()
        build = (root / load_config()["active_version"]).resolve()
        if not build.is_relative_to(root / "browsers") or not interface_supported(installed_interface(build)):
            raise ValueError("no compatible installed browser")
        return str(launch_path(build))
    except Exception:
        raise TransportDownError(f"Camoufox is unavailable. {_INSTALL_HINT}") from None


def installation_status() -> dict[str, object]:
    try:
        installed_executable()
    except TransportDownError as exc:
        return {"backend": "camoufox", "installed": False, "reachable": False, "reason": str(exc)}
    return {"backend": "camoufox", "installed": True, "reachable": False, "reason": "Camoufox starts per call."}


@asynccontextmanager
async def context(
    allowed_hosts: Collection[str], *, profile: Path, headless: bool = True
) -> AsyncIterator[BrowserContext]:
    """Start an isolated Firefox session only after installing its guard."""
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright

    executable = installed_executable()

    with TemporaryDirectory(prefix="marketplace-nav-", ignore_cleanup_errors=True) as directory:
        async with _guard_ready() as (ready_url, ready), async_playwright() as driver:
            _write_guard(Path(directory), allowed_hosts, ready_url)
            # Launch the Camoufox engine with its native identity. The Python
            # convenience launcher generates a fingerprint using an external model.
            env: dict[str, str | float | bool] = {
                key: value for key, value in os.environ.items() if key.upper() in _BROWSER_ENV
            }
            env["CAMOU_CONFIG_1"] = json.dumps({"addons": [directory]})
            try:
                browser_context = await driver.firefox.launch_persistent_context(
                    user_data_dir=profile,
                    executable_path=executable,
                    headless=headless,
                    env=env,
                    timeout=_START_TIMEOUT_S * 1000,
                    no_viewport=True,
                )
            except PlaywrightTimeoutError:
                raise TransportDownError("Camoufox timed out while opening the dedicated browser profile.") from None
            except Exception:
                raise TransportDownError("Camoufox could not open the dedicated browser profile.") from None
            try:
                try:
                    await asyncio.wait_for(ready.wait(), timeout=5)
                except TimeoutError:
                    raise TransportDownError("Camoufox navigation protection did not start.") from None
                yield browser_context
            finally:
                try:
                    async with asyncio.timeout(5):
                        await browser_context.close()
                except Exception:
                    pass


async def preflight() -> None:
    """Launch a fresh profile and confirm the guard without marketplace traffic."""
    with TemporaryDirectory(prefix="marketplace-camoufox-preflight-", ignore_cleanup_errors=True) as profile:
        async with context((), profile=Path(profile)):
            pass


@asynccontextmanager
async def marketplace_context(
    allowed_hosts: Collection[str], *, headless: bool = True
) -> AsyncIterator[BrowserContext]:
    from filelock import AsyncFileLock, Timeout

    profile = profile_dir()
    async with AsyncExitStack() as stack:
        try:
            profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with spend_attempt_credit():
                await stack.enter_async_context(AsyncFileLock(profile.with_name(f"{profile.name}.lock"), timeout=15))
                browser_context = await stack.enter_async_context(
                    context(allowed_hosts, profile=profile, headless=headless)
                )
        except Timeout:
            raise TransportDownError("Camoufox is busy with another marketplace call or manual session.") from None
        except OSError:
            raise TransportDownError("Camoufox could not access the dedicated browser profile.") from None
        yield browser_context


async def probe() -> dict[str, object]:
    try:
        await preflight()
    except TransportDownError as exc:
        return {"backend": "camoufox", "reachable": False, "reason": str(exc)}
    return {"backend": "camoufox", "reachable": True, "reason": None}
