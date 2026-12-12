"""Provision the public OAuth clients and resources.

Usage: ``cd backend && uv run python scripts/provision_clients.py [base-url]``.

The base URL defaults to ``BETTER_AUTH_URL`` or ``FASTAPI_PUBLIC_URL``. The
script is idempotent; it does not overwrite ``disabled``, so revoking a client
stays a deliberate action.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import get_settings
from app.db import get_session_factory
from app.models import OauthClient, OauthClientResource, OauthResource

SCOPES = ["openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"]


async def main(base: str | None = None) -> None:
    settings = get_settings()
    base = (base or settings.base_url).rstrip("/")
    now = datetime.now(UTC)
    resources = [
        (f"{base}/mcp", "Gymlog MCP"),
        (f"{base}/api", "Gymlog sync API"),
    ]
    clients = [
        {
            "id": "client_gymlog_spa",
            "client_id": "gymlog-spa",
            "name": "Gymlog SPA",
            "redirect_uris": [
                "https://mishannn.github.io/gymlog/oauth/callback",
                "http://localhost:5173/oauth/callback",
            ],
        },
        {
            "id": "client_gymlog_agent",
            "client_id": "gymlog-agent",
            "name": "Gymlog Agent",
            "redirect_uris": [
                "https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback",
            ],
        },
    ]
    factory = get_session_factory()
    async with factory() as session:
        for identifier, name in resources:
            row = (
                await session.execute(
                    select(OauthResource).where(OauthResource.identifier == identifier).limit(1)
                )
            ).scalar_one_or_none()
            if row is None:
                session.add(
                    OauthResource(
                        id=f"res_{identifier.rsplit('/', 1)[-1]}",
                        identifier=identifier,
                        name=name,
                        access_token_ttl=3600,
                        refresh_token_ttl=30 * 24 * 3600,
                        allowed_scopes=["gymlog:read", "gymlog:write"],
                        disabled=False,
                        policy_version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                row.name = name
                row.access_token_ttl = 3600
                row.refresh_token_ttl = 30 * 24 * 3600
                row.allowed_scopes = ["gymlog:read", "gymlog:write"]
                row.policy_version = 1
                row.updated_at = now
        for client in clients:
            row = (
                await session.execute(
                    select(OauthClient).where(OauthClient.client_id == client["client_id"]).limit(1)
                )
            ).scalar_one_or_none()
            if row is None:
                session.add(
                    OauthClient(
                        id=client["id"],
                        client_id=client["client_id"],
                        client_secret=None,
                        name=client["name"],
                        redirect_uris=client["redirect_uris"],
                        scopes=SCOPES,
                        token_endpoint_auth_method="none",
                        application_type="web",
                        grant_types=["authorization_code", "refresh_token"],
                        response_types=["code"],
                        require_pkce=True,
                        disabled=False,
                        skip_consent=False,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                row.name = client["name"]
                row.redirect_uris = client["redirect_uris"]
                row.scopes = SCOPES
                row.updated_at = now
        await session.flush()
        for client in clients:
            for identifier, _name in resources:
                link = (
                    await session.execute(
                        select(OauthClientResource).where(
                            OauthClientResource.client_id == client["client_id"],
                            OauthClientResource.resource_id == identifier,
                        ).limit(1)
                    )
                ).scalar_one_or_none()
                if link is None:
                    session.add(
                        OauthClientResource(
                            id=str(uuid.uuid4()),
                            client_id=client["client_id"],
                            resource_id=identifier,
                            created_at=now,
                        )
                    )
        await session.commit()
    print(
        f"Provisioned {len(resources)} resources, {len(clients)} clients and "
        f"{len(resources) * len(clients)} links for {base}."
    )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
