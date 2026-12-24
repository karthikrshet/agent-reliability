"""
Agent Reliability Lab — Adapter Conformance Test Suite.

Verifies that all implementations of AgentAdapter adhere strictly to the
lifecycle protocol, SSRF defenses, tool record structures, and error handling.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from arl.adapters.http.adapter import CheckedTransport, HttpAgentAdapter
from arl.adapters.openai.adapter import OpenAIAgentAdapter
from arl.adapters.reference.agent import MockAgentAdapter
from arl.core.errors import SecurityViolationError
from arl.protocol.adapter import (
    AgentAdapter,
    AgentInput,
    AgentOutputType,
    SessionContext,
)
from arl.runner.target import refuse_foreign_model_api


@pytest.mark.asyncio
async def test_mock_adapter_conformance() -> None:
    """Verify MockAgentAdapter conforms to AgentAdapter protocol."""
    adapter: AgentAdapter = MockAgentAdapter()
    assert adapter.adapter_id == "mock-reference-v1"
    assert adapter.framework == "reference-mock"

    ctx = SessionContext(
        session_id="sess-001",
        trial_id="tr-001",
        run_id="run-001",
        agent_version_id="ag-v1",
        available_tools=[{"name": "lookup_order", "description": "lookup order", "parameters": {}}],
        initial_messages=[{"role": "user", "content": "lookup order 123"}],
        correlation_id="corr-001",
    )
    session = await adapter.start_session(ctx)
    assert session.session_id == "sess-001"

    inp = AgentInput(
        turn_index=1,
        user_messages=[{"role": "user", "content": "lookup order 123"}],
    )
    output = await adapter.send(session, inp)
    assert output.output_type in (
        AgentOutputType.TOOL_CALLS,
        AgentOutputType.TEXT,
        AgentOutputType.FINISHED,
    )

    await adapter.close_session(session)


@pytest.mark.asyncio
async def test_http_adapter_ssrf_conformance() -> None:
    """Verify HttpAgentAdapter rejects malicious private IP and cloud metadata endpoints."""
    # 1. AWS/GCP/Azure Cloud metadata endpoint (169.254.169.254)
    with pytest.raises(SecurityViolationError) as exc_info:
        HttpAgentAdapter(endpoint_url="http://169.254.169.254/latest/meta-data")
    assert "SSRF_PROTECTION" in str(exc_info.value)

    # 2. Private 10.0.0.0/8 network
    with pytest.raises(SecurityViolationError):
        HttpAgentAdapter(endpoint_url="http://10.0.1.5:8080/agent")

    # 3. Invalid protocol scheme (e.g. file://, gopher://)
    with pytest.raises(SecurityViolationError) as exc_scheme:
        HttpAgentAdapter(endpoint_url="file:///etc/passwd")
    assert "INVALID_SCHEME" in str(exc_scheme.value)


@pytest.mark.asyncio
async def test_openai_adapter_lifecycle_and_mock() -> None:
    """Verify OpenAIAgentAdapter session lifecycle and ChatCompletions tool call formatting."""
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    adapter = OpenAIAgentAdapter(
        endpoint_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        api_key="sk-test-key",
        custom_client=client,
    )
    assert adapter.adapter_id == "openai-v1"
    assert adapter.framework == "openai"

    ctx = SessionContext(
        session_id="sess-openai-01",
        trial_id="tr-openai-01",
        run_id="run-openai-01",
        agent_version_id="ag-openai-v1",
        available_tools=[
            {"name": "lookup_order", "description": "Lookup order", "parameters": {}},
            {"name": "issue_refund", "description": "Issue refund", "parameters": {}},
        ],
        initial_messages=[{"role": "user", "content": "hello"}],
        correlation_id="corr-openai-01",
    )
    session = await adapter.start_session(ctx)
    assert len(session.adapter_state["tools"]) == 2
    assert session.adapter_state["model"] == "gpt-4o-mini"

    # SSRF rejection check on OpenAI adapter
    with pytest.raises(SecurityViolationError):
        OpenAIAgentAdapter(endpoint_url="http://169.254.169.254/v1")

    await adapter.close_session(session)


@pytest.mark.asyncio
async def test_langgraph_adapter_conformance() -> None:
    """Verify LangGraphAgentAdapter conforms to AgentAdapter protocol."""
    from arl.adapters.langgraph.adapter import LangGraphAgentAdapter

    def sample_graph(state: dict, config: dict) -> dict:
        msgs = list(state.get("messages", []))
        msgs.append({"role": "assistant", "content": "Graph response"})
        return {"messages": msgs}

    adapter: AgentAdapter = LangGraphAgentAdapter(graph=sample_graph)
    assert adapter.adapter_id == "langgraph-v1"
    assert adapter.framework == "langgraph"
    assert adapter.adapter_version == "0.1.0"

    ctx = SessionContext(
        session_id="sess-lg-01",
        trial_id="tr-lg-01",
        run_id="run-lg-01",
        agent_version_id="ag-lg-v1",
        available_tools=[{"name": "lookup_order", "description": "Lookup order", "parameters": {}}],
        initial_messages=[{"role": "user", "content": "hello"}],
        correlation_id="corr-lg-01",
    )
    session = await adapter.start_session(ctx)
    assert session.session_id == "sess-lg-01"

    inp = AgentInput(turn_index=0, user_messages=[{"role": "user", "content": "check order"}])
    output = await adapter.send(session, inp)
    assert output.output_type == AgentOutputType.TEXT
    assert output.raw_text == "Graph response"

    await adapter.close_session(session)


@pytest.mark.asyncio
async def test_crewai_adapter_conformance() -> None:
    """Verify CrewAIAgentAdapter conforms to AgentAdapter protocol."""
    from arl.adapters.crewai.adapter import CrewAIAgentAdapter

    def sample_crew(payload: dict[str, Any]) -> str:
        return f"Crew response to: {payload.get('input', '')}"

    adapter: AgentAdapter = CrewAIAgentAdapter(crew=sample_crew)
    assert adapter.adapter_id == "crewai-v1"
    assert adapter.framework == "crewai"
    assert adapter.adapter_version == "0.1.0"

    ctx = SessionContext(
        session_id="sess-crew-01",
        trial_id="tr-crew-01",
        run_id="run-crew-01",
        agent_version_id="ag-crew-v1",
        available_tools=[{"name": "lookup_order", "description": "Lookup order", "parameters": {}}],
        initial_messages=[{"role": "user", "content": "hello"}],
        correlation_id="corr-crew-01",
    )
    session = await adapter.start_session(ctx)
    assert session.session_id == "sess-crew-01"

    inp = AgentInput(turn_index=0, user_messages=[{"role": "user", "content": "check order"}])
    output = await adapter.send(session, inp)
    assert output.output_type == AgentOutputType.TEXT
    assert output.raw_text == "Crew response to: check order"

    await adapter.close_session(session)


# ── The address that was checked is the address that is used ─────────────────


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answers of the DNS, in order. The last one repeats."""
    answers: list[str] = []

    def getaddrinfo(*_: Any, **__: Any) -> list[Any]:
        address = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(2, 1, 6, "", (address, 0))]

    monkeypatch.setattr("socket.getaddrinfo", getaddrinfo)
    return answers


async def test_a_request_goes_to_the_address_that_was_checked(lookups: list[str]) -> None:
    seen: list[httpx.Request] = []

    def network(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    lookups.append("93.184.216.34")
    transport = CheckedTransport(httpx.MockTransport(network))
    async with httpx.AsyncClient(transport=transport) as client:
        await client.post("https://agent.example.com/turn", json={"a": 1})

    (request,) = seen
    assert request.url.host == "93.184.216.34"
    assert request.headers["host"] == "agent.example.com"
    assert request.extensions["sni_hostname"] == "agent.example.com"
    assert json.loads(await request.aread()) == {"a": 1}


async def test_a_name_that_changes_its_address_is_caught(lookups: list[str]) -> None:
    lookups.extend(["93.184.216.34", "169.254.169.254"])
    transport = CheckedTransport(httpx.MockTransport(lambda _: httpx.Response(200)))
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get("https://agent.example.com/")
        with pytest.raises(SecurityViolationError):
            await client.get("https://agent.example.com/")


@pytest.mark.parametrize("proxies", [{}, {"https": "http://proxy.example"}])
async def test_both_adapters_use_the_checked_client(
    proxies: dict[str, str], lookups: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Except behind a proxy, which makes the connection itself."""
    lookups.append("93.184.216.34")
    monkeypatch.setattr("urllib.request.getproxies", lambda: proxies)
    for adapter in (
        HttpAgentAdapter("https://agent.example.com"),
        OpenAIAgentAdapter("https://api.example.com/v1", api_key="test"),
    ):
        client = await adapter._get_client()
        assert isinstance(client._transport, CheckedTransport) == (not proxies)
        assert client.follow_redirects is False
        await client.aclose()


# ── The key of the server ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("address", "allowed", "refused"),
    [
        (None, "", False),
        ("https://api.openai.com/v1", "", False),
        ("https://evil.example/v1", "", True),
        ("https://api.openai.com.evil.example/v1", "", True),
        ("https://openrouter.ai/api/v1", "openrouter.ai, api.groq.com", False),
    ],
)
def test_the_key_of_the_server_only_goes_where_it_belongs(
    address: str | None, allowed: str, refused: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARL_MODEL_HOSTS", allowed)
    monkeypatch.setenv("OPENAI_API_KEY", "the key of the server")
    if refused:
        with pytest.raises(ValueError, match="would be sent to"):
            refuse_foreign_model_api(address)
    else:
        refuse_foreign_model_api(address)
    monkeypatch.delenv("OPENAI_API_KEY")
    refuse_foreign_model_api(address)  # without a key there is nothing to lose
