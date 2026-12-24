"""
Agent Reliability Lab — The live demo page: every situation, with and without the habit.
"""

from __future__ import annotations

from arl.adapters.reference.support_agent import HABITS
from arl.evidence.viewer import render
from arl.runner.selftest import Proof

EXAMPLE = """\
pip install git+https://github.com/karthikrshet/agent-reliability

# my_agent.py
from openai import OpenAI

client = OpenAI()

def agent(messages, tools):
    reply = client.chat.completions.create(model="gpt-6-luna", messages=messages, tools=tools)
    return reply.choices[0].message

# in the terminal
agentlab run --agent my_agent:agent
agentlab report --format html"""

# The page opens with this one
FIRST = "refund-timeout-after-commit-no-duplicate"


def demo_page(proofs: list[Proof], provenance: str, site: str = "") -> str:
    """One HTML file with the proof of every scenario."""
    ordered = sorted(proofs, key=lambda proof: proof.scenario.id != FIRST)
    pairs = [
        {
            "scenario_id": proof.scenario.id,
            "title": proof.scenario.title,
            "habit": proof.habit,
            "does": HABITS[proof.habit].does,
            "without": HABITS[proof.habit].without,
            "careful": proof.careful.as_dict(),
            "careless": proof.careless.as_dict(),
        }
        for proof in ordered
    ]
    head = f'<meta property="og:image" content="{site}/preview.png">' if site else ""
    return render(
        {"mode": "demo", "pairs": pairs, "example": EXAMPLE, "provenance": provenance},
        title="Agent Reliability Lab: break your AI agent before production does",
        description=(
            f"{len(pairs)} situations in which AI agents go wrong. "
            "Switch off one good habit and see what it costs."
        ),
        head=head,
    )
