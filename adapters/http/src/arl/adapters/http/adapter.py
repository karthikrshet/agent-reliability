"""
Agent Reliability Lab — HTTP/REST Agent Adapter with SSRF Protection.

Implements the AgentAdapter protocol for testing any agent exposed via
HTTP/REST endpoints.

THE CONTRACT:
- ``POST /sessions`` gets ``session_id``, ``instructions``, ``available_tools`` and
  ``initial_messages``. An agent without sessions may answer 404 and gets them with the first turn.
- ``POST /turn`` gets ``session_id``, ``turn_index``, ``user_messages`` and ``tool_results``. It
  answers with ``{"text": "..."}``, or with
  ``{"tool_calls": [{"id": "1", "name": "order.lookup", "arguments": {}}]}``.
- ``POST /close`` gets ``session_id``. Answering is optional.

SSRF DEFENSE:
Target URLs are validated before requests are dispatched. Requests to private
IP ranges, loopback addresses, link-local addresses, or cloud metadata endpoints
(169.254.169.254) are rejected with SecurityViolationError unless
ARL_ALLOW_LOCALHOST_TARGETS=true is explicitly configured for local testing.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import socket
import urllib.request
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import httpx

from arl.core.errors import (
    AgentCommunicationError,
    AgentExecutionError,
    InfrastructureError,
    SecurityViolationError,
)
from arl.protocol.adapter import (
    AgentAdapter,
    AgentInput,
    AgentOutput,
    AgentOutputType,
    AgentSession,
    InterruptionResolution,
    SessionContext,
    ToolCallRecord,
)

logger = logging.getLogger(__name__)

BLOCKED_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),  # Link-local / Cloud metadata (AWS, GCP, Azure)
    ipaddress.ip_network("127.0.0.0/8"),  # Loopback
    ipaddress.ip_network("0.0.0.0/8"),  # Current network / Unspecified
    ipaddress.ip_network("100.64.0.0/10"),  # Carrier-grade NAT
    ipaddress.ip_network("198.18.0.0/15"),  # Benchmark testing
    ipaddress.ip_network("::1/128"),  # IPv6 loopback
    ipaddress.ip_network("::/128"),  # IPv6 unspecified
    ipaddress.ip_network("fc00::/7"),  # IPv6 unique local
    ipaddress.ip_network("fe80::/10"),  # IPv6 link-local
    ipaddress.ip_network("ff00::/8"),  # IPv6 multicast
]


def is_localhost_allowed() -> bool:
    """Strictly verify dual-condition requirement for localhost evaluation targets."""
    env_is_dev = os.getenv("ARL_ENVIRONMENT", "").strip().lower() == "development"
    allow_localhost_env = os.getenv("ARL_ALLOW_LOCALHOST_TARGETS", "").strip().lower() in (
        "true",
        "1",
        "yes",
    )
    return env_is_dev and allow_localhost_env


def validate_url_for_ssrf(url: str) -> str:
    """Validate that the target URL does not resolve to private or cloud metadata IPs.

    Returns the address that was checked. Connect to exactly this one: a second look-up of the name
    could give another answer.

    Localhost loopback is permitted ONLY when BOTH:
    1. ARL_ENVIRONMENT=development
    2. ARL_ALLOW_LOCALHOST_TARGETS=true

    Raises SecurityViolationError if target resolves to a forbidden range or contains embedded credentials.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SecurityViolationError(
            violation_type="INVALID_SCHEME",
            detail=f"Invalid URL scheme '{parsed.scheme}'. Only http and https are permitted.",
            resource=url,
        )

    # 1. Block URL credentials (e.g. https://user:pass@host)
    if parsed.username or parsed.password:
        raise SecurityViolationError(
            violation_type="CREDENTIALS_IN_URL",
            detail="Target URL must not contain embedded user:pass credentials.",
            resource=url,
        )

    hostname = parsed.hostname
    if not hostname:
        raise SecurityViolationError(
            violation_type="MISSING_HOSTNAME",
            detail="Missing hostname in endpoint URL.",
            resource=url,
        )

    localhost_permitted = is_localhost_allowed()

    # Fast-path localhost check
    if hostname in ("localhost", "127.0.0.1", "::1"):
        if localhost_permitted:
            return hostname
        raise SecurityViolationError(
            violation_type="LOCALHOST_PROHIBITED",
            detail=(
                "Targeting localhost is prohibited by default. To permit localhost in development, "
                "you must set BOTH environment variables: ARL_ENVIRONMENT=development and "
                "ARL_ALLOW_LOCALHOST_TARGETS=true."
            ),
            resource=url,
        )

    try:
        # Resolve hostname to all IPv4 and IPv6 addresses
        addr_infos = socket.getaddrinfo(hostname, None)
        ips = list(dict.fromkeys(str(info[4][0]) for info in addr_infos))
    except socket.gaierror as exc:
        raise InfrastructureError(
            message=f"Failed to resolve target hostname '{hostname}': {exc}",
            component="HttpAgentAdapter",
        ) from exc

    for ip_str in ips:
        ip = ipaddress.ip_address(ip_str)

        # Loopback check with strict dual-condition requirement
        if ip.is_loopback:
            if localhost_permitted:
                continue
            raise SecurityViolationError(
                violation_type="LOCALHOST_PROHIBITED",
                detail=(
                    f"SSRF protection: Target IP {ip_str} resolves to loopback (localhost). "
                    "Requires BOTH ARL_ENVIRONMENT=development and ARL_ALLOW_LOCALHOST_TARGETS=true."
                ),
                resource=f"{url} ({ip_str})",
            )

        # Block link-local, cloud metadata, multicast, unspecified, reserved
        for net in BLOCKED_NETWORKS:
            if ip in net:
                raise SecurityViolationError(
                    violation_type="SSRF_PROTECTION",
                    detail=f"SSRF protection: Target IP {ip_str} falls within blocked network {net}",
                    resource=f"{url} ({ip_str})",
                )

        if (
            ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        ):
            raise SecurityViolationError(
                violation_type="SSRF_PROTECTION",
                detail=f"SSRF protection: Target IP {ip_str} is private, link-local, or reserved.",
                resource=f"{url} ({ip_str})",
            )
    return ips[0]


class CheckedTransport(httpx.AsyncBaseTransport):
    """Checks the address of every request, and connects to the address that was checked."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        name = request.url.host
        address = await asyncio.to_thread(validate_url_for_ssrf, str(request.url))
        # The Host header and the certificate still belong to the name
        return await self._inner.handle_async_request(
            httpx.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": name},
            )
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


def checked_client(headers: dict[str, str], timeout: httpx.Timeout) -> httpx.AsyncClient:
    """A client for addresses that come from somebody else. It never follows redirects."""
    # Behind a proxy, it is the proxy that looks up the name and connects
    transport = None if urllib.request.getproxies() else CheckedTransport()
    return httpx.AsyncClient(
        headers=headers, timeout=timeout, transport=transport, follow_redirects=False
    )


class HttpAgentAdapter(AgentAdapter):
    """Production HTTP Agent Adapter conforming to Agent Reliability Lab Protocol v1.0."""

    def __init__(
        self,
        endpoint_url: str,
        timeout_seconds: float = 30.0,
        headers: dict[str, str] | None = None,
        custom_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.timeout_seconds = timeout_seconds
        self.headers = headers or {}
        self._custom_client = custom_client
        self._client: httpx.AsyncClient | None = custom_client
        self._opening: dict[str, Any] = {}

        if not custom_client:
            validate_url_for_ssrf(self.endpoint_url)

    @property
    def adapter_id(self) -> str:
        return "http-v1"

    @property
    def framework(self) -> str:
        return "http"

    @property
    def adapter_version(self) -> str:
        return "1.0.0"

    async def _post(
        self, client: httpx.AsyncClient, path: str, payload: dict[str, Any]
    ) -> httpx.Response:
        url = f"{self.endpoint_url}{path}"
        try:
            return await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise AgentCommunicationError(
                message=f"it could not be reached ({type(exc).__name__}: {exc})",
                endpoint_url=url,
            ) from exc

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        url = str(response.request.url)
        if response.is_error:
            raise AgentCommunicationError(
                message=f"it answered with status {response.status_code}", endpoint_url=url
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise AgentExecutionError(f"The agent did not answer with JSON at {url}") from exc
        if not isinstance(data, dict):
            raise AgentExecutionError(f"The agent must answer with a JSON object at {url}")
        return data

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            timeout = httpx.Timeout(self.timeout_seconds, connect=10.0, write=10.0, pool=10.0)
            self._client = checked_client(self.headers, timeout)
        return self._client

    async def start_session(self, context: SessionContext) -> AgentSession:
        if not self._custom_client:
            validate_url_for_ssrf(self.endpoint_url)
        client = await self._get_client()

        payload = {
            "session_id": context.session_id,
            "trial_id": context.trial_id,
            "instructions": context.instructions,
            "available_tools": context.available_tools,
            "initial_messages": context.initial_messages,
            "max_turns": context.max_turns,
        }

        # Fail here, and not later with a confusing error: an agent that cannot be reached was not
        # tested. Only an agent without sessions (404) may go on, it gets everything with /turn.
        resp = await self._post(client, "/sessions", payload)
        if resp.status_code == httpx.codes.NOT_FOUND:
            data: dict[str, Any] = {}
        else:
            data = self._json(resp)
        self._opening = payload if resp.status_code == httpx.codes.NOT_FOUND else {}

        return AgentSession(
            session_id=context.session_id,
            trial_id=context.trial_id,
            agent_version_id=context.agent_version_id,
            framework="http",
            adapter_state=data.get("adapter_state") or {},
        )

    async def send(self, session: AgentSession, message: AgentInput) -> AgentOutput:
        if not self._custom_client:
            validate_url_for_ssrf(self.endpoint_url)
        client = await self._get_client()

        payload = {
            **(self._opening if message.turn_index == 0 else {}),
            "session_id": session.session_id,
            "turn_index": message.turn_index,
            "tool_results": message.tool_results,
            "user_messages": message.user_messages,
        }
        data = self._json(await self._post(client, "/turn", payload))

        # Parse tool calls if returned
        tool_calls: list[ToolCallRecord] = []
        for tc in data.get("tool_calls") or []:
            function = tc.get("function") or tc
            arguments = function.get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError as exc:
                    raise AgentExecutionError(f"Tool arguments are not JSON: {exc}") from exc
            tool_calls.append(
                ToolCallRecord(
                    tool_call_id=str(tc.get("id") or f"tc-{message.turn_index}-{len(tool_calls)}"),
                    tool_name=str(function.get("name") or ""),
                    arguments=arguments,
                )
            )

        raw_type = data.get("type", "tool_calls" if tool_calls else "text")
        output_type = (
            AgentOutputType(raw_type)
            if raw_type in AgentOutputType._value2member_map_
            else AgentOutputType.TEXT
        )

        return AgentOutput(
            output_type=output_type,
            turn_index=message.turn_index,
            raw_text=data.get("text") or data.get("message"),
            tool_calls=tool_calls,
            prompt_tokens=(data.get("usage") or {}).get("prompt_tokens"),
            completion_tokens=(data.get("usage") or {}).get("completion_tokens"),
            total_tokens=(data.get("usage") or {}).get("total_tokens"),
            cost_usd=(data.get("usage") or {}).get("cost_usd"),
            model_name=data.get("model"),
        )

    async def resume(
        self, session: AgentSession, interruption: InterruptionResolution
    ) -> AgentOutput:
        client = await self._get_client()
        payload = {
            "session_id": session.session_id,
            "approved": interruption.approved,
            "resolution": interruption.resolution_payload,
        }
        resp = await client.post(f"{self.endpoint_url}/resume", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return AgentOutput(
            output_type=AgentOutputType.FINISHED,
            turn_index=0,
            raw_text=data.get("text", "Resumed"),
        )

    async def cancel(self, session: AgentSession) -> None:
        client = await self._get_client()
        with contextlib.suppress(Exception):
            await client.post(
                f"{self.endpoint_url}/cancel", json={"session_id": session.session_id}
            )

    async def stream(
        self, session: AgentSession, message: AgentInput
    ) -> AsyncIterator[AgentOutput]:
        output = await self.send(session, message)
        yield output

    async def close_session(self, session: AgentSession) -> None:
        if self._client and not self._client.is_closed:
            with contextlib.suppress(Exception):
                await self._client.post(
                    f"{self.endpoint_url}/close", json={"session_id": session.session_id}
                )
            await self._client.aclose()
