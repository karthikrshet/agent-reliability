"""
Agent Reliability Lab — The agent under test.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, Protocol, cast
from urllib.parse import urlparse

from pydantic import BaseModel

from arl.adapters.function import FunctionAgentAdapter, load_function
from arl.adapters.http.adapter import HttpAgentAdapter
from arl.adapters.openai.adapter import OpenAIAgentAdapter
from arl.adapters.reference.support_agent import SupportAgent, support_adapter
from arl.protocol.adapter import AgentAdapter

CAREFUL, CARELESS = "careful", "careless"
ENVIRONMENT_NEEDS = ("tools", "instructions", "reset", "execute_tool", "export_world_state")


def refuse_foreign_model_api(base_url: str | None) -> None:
    """For targets that come from somebody else, over the API or from an assistant.

    ``openai:<model>`` sends the key of this computer to ``base_url``. Whoever chooses that address
    would get the key. So it only goes to OpenAI, and to the hosts in ARL_MODEL_HOSTS.
    """
    host = urlparse(base_url).hostname if base_url else None
    allowed = {"api.openai.com", *os.getenv("ARL_MODEL_HOSTS", "").replace(" ", "").split(",")}
    if host and host not in allowed and os.getenv("OPENAI_API_KEY"):
        raise ValueError(
            f"The OPENAI_API_KEY of the server would be sent to {host}. "
            "If that is right, add it to ARL_MODEL_HOSTS"
        )


class Environment(Protocol):
    """A world with tools, in which an agent can be tested. Every trial gets a new one."""

    @property
    def tools(self) -> list[dict[str, Any]]:
        """The tools, in the function calling format of OpenAI."""
        ...

    @property
    def instructions(self) -> str:
        """The system prompt for the agent."""
        ...

    def reset(self, seed: int | None = None, initial_state: dict[str, Any] | None = None) -> None:
        """Back to the start, with what the scenario sets."""
        ...

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Really do it. An error is a result with the key ``error``."""
        ...

    def export_world_state(self) -> dict[str, Any]:
        """Everything that rules may look at, as a copy."""
        ...


class Target(BaseModel):
    """Which agent to test. Written to the record of a run, so that ``rerun`` tests the same one.

    ``agent`` is one of

    - ``https://...``: an agent behind HTTP
    - ``my_module:my_agent``: a Python function
    - ``openai:<model>``: a model behind an API that speaks like OpenAI
    - ``careful`` or ``careless:<habit>[,<habit>]``: the built-in support agent

    ``environment`` is ``my_module:MyEnvironment`` for agents that have their own tools. Without it
    the agent works in the simulated shop. See ``Environment`` for what such a class needs.
    """

    model_config = {"frozen": True}

    agent: str
    base_url: str | None = None
    environment: str | None = None

    @property
    def is_reference(self) -> bool:
        """The built-in agent shows how the lab works. It says nothing about your agent."""
        return self.agent.partition(":")[0] in (CAREFUL, CARELESS)

    def make_environment(self) -> Callable[[], Environment] | None:
        """Returns the class of the environment, or None for the simulated shop."""
        if self.environment is None:
            return None
        made = load_function(self.environment)
        missing = [name for name in ENVIRONMENT_NEEDS if not hasattr(made, name)]
        if missing:
            raise ValueError(f"{self.environment!r} needs {', '.join(missing)}")
        return cast("Callable[[], Environment]", made)

    def factory(self) -> Callable[[], AgentAdapter]:
        """Returns a function that makes a fresh adapter for every trial."""
        kind, _, rest = self.agent.partition(":")
        if self.agent.startswith(("http://", "https://")):
            url = self.agent.rstrip("/")
            return lambda: HttpAgentAdapter(endpoint_url=url)
        if kind == "openai":
            base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
            return lambda: OpenAIAgentAdapter(endpoint_url=f"{base}/chat/completions", model=rest)
        if kind == CAREFUL and not rest:
            return lambda: support_adapter(SupportAgent())
        if kind == CARELESS and rest:
            habits: list[Any] = rest.split(",")
            SupportAgent(habits)  # reports an unknown habit before the run starts
            return lambda: support_adapter(SupportAgent(habits))
        if kind and rest:
            function = load_function(self.agent)
            return lambda: FunctionAgentAdapter(function)
        raise ValueError(
            f"{self.agent!r} is not an agent. Use a URL, my_module:my_agent, openai:<model>, "
            "careful, or careless:<habit>"
        )
