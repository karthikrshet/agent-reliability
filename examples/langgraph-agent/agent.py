"""A LangGraph agent that uses the tools of the lab.

    pip install langchain langchain-openai
    agentlab run --agent agent:agent

LangGraph runs its tools itself. So the function takes ``call``, and every tool of the graph hands
its work to it.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.tools import StructuredTool

MODEL = os.getenv("MODEL", "openai:gpt-6-luna")


def agent(
    messages: list[Any], tools: list[Any], call: Callable[..., Any], model: Any = None
) -> str:
    def connect(tool: dict[str, Any]) -> StructuredTool:
        name = tool["function"]["name"]
        return StructuredTool(
            name=name,
            description=tool["function"]["description"],
            args_schema=tool["function"]["parameters"],
            func=lambda **arguments: call(name, arguments),
        )

    graph = create_agent(model or init_chat_model(MODEL), [connect(tool) for tool in tools])
    return str(graph.invoke({"messages": messages})["messages"][-1].content)
