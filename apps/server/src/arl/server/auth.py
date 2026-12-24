"""
Agent Reliability Lab — Who may use the API.

Keys come from the environment, never from the request:

    ARL_API_KEYS="admin:<key>,operator:<key>,viewer:<key>"

A request sends its key as ``X-API-Key`` or as ``Authorization: Bearer <key>``. Without any
configured key, the server only answers this computer, which is what ``agentlab serve`` is for.

There is no way to claim a role with a header. A gateway that does its own login has to send one
of the keys.
"""

from __future__ import annotations

import enum
import hmac
import ipaddress
import os
from collections.abc import Callable, Sequence
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

MIN_KEY_LENGTH = 16


class Role(str, enum.Enum):
    """What a key may do. Each role includes the ones after it."""

    ADMIN = "admin"  # also delete and cancel
    OPERATOR = "operator"  # also start runs and register agents
    VIEWER = "viewer"  # read


_INCLUDES = {
    Role.ADMIN: {Role.ADMIN, Role.OPERATOR, Role.VIEWER},
    Role.OPERATOR: {Role.OPERATOR, Role.VIEWER},
    Role.VIEWER: {Role.VIEWER},
}


class AuthPrincipal(BaseModel):
    """Who sent the request."""

    user_id: str
    role: Role


def configured_keys() -> list[tuple[Role, str]]:
    """Read ARL_API_KEYS. A mistake in it stops the server instead of opening it."""
    keys: list[tuple[Role, str]] = []
    for entry in filter(None, (e.strip() for e in os.getenv("ARL_API_KEYS", "").split(","))):
        name, _, key = entry.partition(":")
        try:
            role = Role(name.strip().lower())
        except ValueError:
            raise ValueError("ARL_API_KEYS needs entries like viewer:<key>") from None
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError(f"The {role.value} key in ARL_API_KEYS is too short")
        keys.append((role, key))
    return keys


def _is_this_computer(request: Request) -> bool:
    try:
        return request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def get_current_principal(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthPrincipal:
    """Find out who sent the request, or refuse it."""
    keys = configured_keys()
    if not keys:
        if _is_this_computer(request):
            return AuthPrincipal(user_id="local", role=Role.ADMIN)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "This server has no keys, so it only answers its own computer. Set ARL_API_KEYS.",
        )
    sent = x_api_key or ""
    if not sent and authorization and authorization.startswith("Bearer "):
        sent = authorization.removeprefix("Bearer ").strip()
    # Compares with every key, so that the time does not tell which one was close
    matches = [role for role, key in keys if hmac.compare_digest(sent.encode(), key.encode())]
    if not matches:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "The API key is missing or wrong")
    return AuthPrincipal(user_id=f"{matches[0].value}-key", role=matches[0])


def require_role(allowed: Role | Sequence[Role]) -> Callable[[AuthPrincipal], AuthPrincipal]:
    """FastAPI dependency: only for these roles, and the ones that include them."""
    wanted = {allowed} if isinstance(allowed, Role) else set(allowed)

    def verify(principal: AuthPrincipal = Depends(get_current_principal)) -> AuthPrincipal:
        if _INCLUDES[principal.role] & wanted:
            return principal
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Insufficient permissions: this needs the role {' or '.join(sorted(r.value for r in wanted))}",
        )

    return verify
