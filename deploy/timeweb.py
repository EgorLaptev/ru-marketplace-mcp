"""Timeweb entry point for the private marketplace MCP server."""

import os
from urllib.parse import quote, urlsplit

import httpx
import uvicorn
from fastmcp.server.auth import AccessToken, OAuthProxy, TokenVerifier
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from mcp_core.runtime import install_tool_error_middleware


def create_app():
    base_url = os.environ["MARKETPLACE_OAUTH_BASE_URL"].strip().rstrip("/")
    origin = urlsplit(base_url)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username is not None
        or origin.path
        or origin.query
        or origin.fragment
    ):
        raise ValueError("MARKETPLACE_OAUTH_BASE_URL must be an HTTPS origin")

    client_id = os.environ["MARKETPLACE_GITHUB_CLIENT_ID"].strip()
    client_secret = os.environ["MARKETPLACE_GITHUB_CLIENT_SECRET"].strip()
    owner_id = os.environ["MARKETPLACE_GITHUB_USER_ID"].strip()
    if not client_id or not client_secret or not (
        owner_id.isascii() and owner_id.isdecimal() and int(owner_id) > 0
    ):
        raise ValueError("GitHub OAuth requires a client ID, secret and numeric owner ID")

    class GitHubOwnerVerifier(TokenVerifier):
        async def verify_token(self, token: str) -> AccessToken | None:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.post(
                        f"https://api.github.com/applications/{quote(client_id, safe='')}/token",
                        auth=(client_id, client_secret),
                        headers={"Accept": "application/vnd.github+json"},
                        json={"access_token": token},
                    )
                response.raise_for_status()
                if str(response.json()["user"]["id"]) != owner_id:
                    return None
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                return None
            return AccessToken(token=token, client_id=client_id, subject=owner_id, scopes=["read:user"])

    os.environ.setdefault("MARKETPLACE_SOURCES", "yandex_market")
    from compare_connector.server import mcp

    mcp.disable(names={"compare_browser_snapshot"}, components={"tool"})
    mcp.auth = OAuthProxy(
        upstream_authorization_endpoint="https://github.com/login/oauth/authorize",
        upstream_token_endpoint="https://github.com/login/oauth/access_token",
        upstream_client_id=client_id,
        upstream_client_secret=client_secret,
        token_verifier=GitHubOwnerVerifier(required_scopes=["read:user"]),
        base_url=base_url,
        redirect_path="/auth/callback",
        allowed_client_redirect_uris=[
            "https://chatgpt.com/connector/oauth/*",
            "https://chatgpt.com/connector_platform_oauth_redirect",
        ],
        token_endpoint_auth_method="client_secret_post",
        forward_resource=False,
        enable_cimd=True,
    )
    install_tool_error_middleware(mcp)

    @mcp.custom_route("/", methods=["GET", "HEAD"])
    @mcp.custom_route("/health", methods=["GET", "HEAD"])
    async def health(_request: Request) -> PlainTextResponse:
        return PlainTextResponse("OK")

    return mcp.http_app(path="/mcp")


if __name__ == "__main__":
    uvicorn.run(
        create_app(), host="0.0.0.0", port=int(os.environ.get("MCP_HTTP_PORT", "8000")),
        access_log=False,
    )
