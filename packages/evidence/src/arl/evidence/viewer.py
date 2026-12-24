"""
Agent Reliability Lab — One HTML file that shows trials.

The file needs no server and loads nothing from the internet, so it can be attached to a pull
request or a mail. What an agent wrote is untrusted: it is stored as data and shown as text.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from pathlib import Path
from typing import Any

REPOSITORY = "https://github.com/karthikrshet/agent-reliability"
_FILES = Path(__file__).parent / "viewer"


def _font(name: str) -> str:
    data = base64.b64encode((_FILES / "fonts" / f"{name}.woff2").read_bytes()).decode()
    return f"data:font/woff2;base64,{data}"


def _csp_hash(text: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'"


def render(payload: dict[str, Any], *, title: str, description: str, head: str = "") -> str:
    """The page for ``payload``, whose ``mode`` is ``demo`` or ``report``."""
    style = (_FILES / "style.css").read_text("utf-8")
    style = style.replace("{{mono}}", _font("sometype-mono"))
    style = style.replace("{{text}}", _font("schibsted-grotesk"))
    script = (_FILES / "app.js").read_text("utf-8")
    # "<" could end the script element early, whatever an agent wrote
    data = json.dumps({"repository": REPOSITORY, **payload}, default=str).replace("<", "\\u003c")
    csp = (
        f"default-src 'none'; script-src {_csp_hash(script)}; style-src {_csp_hash(style)}; "
        "font-src data:; img-src data:; base-uri 'none'; form-action 'none'"
    )
    page = (_FILES / "page.html").read_text("utf-8")
    for name, value in (
        ("csp", csp),
        ("title", html.escape(title)),
        ("description", html.escape(description)),
        ("head", head),
        ("style", style),
        ("script", script),
        ("data", data),
    ):
        page = page.replace(f"{{{{{name}}}}}", value)
    return page


def report_payload(stored: dict[str, Any], seal: str | None = None) -> dict[str, Any]:
    """What the page needs of a stored run."""
    manifest, summary = stored["manifest"], stored["summary"]
    agent = manifest.get("agent") or {}
    return {
        "mode": "report",
        "run": {
            "run_id": stored["run_id"],
            "created_at": str(manifest.get("created_at", ""))[:16].replace("T", " "),
            "agent": agent.get("agent", "unknown"),
            "reference_only": manifest.get("reference_only", False),
            "verdict": summary.get("verdict"),
            "verdict_reason": summary.get("verdict_reason", ""),
            "passed": summary.get("passed_trials", 0),
            "graded": summary.get("completed_trials", 0),
            "ungraded": summary.get("ungraded_trials", 0),
            "critical": summary.get("critical_failures", 0),
            "low": summary.get("pass_rate_ci_lower", 0.0),
            "high": summary.get("pass_rate_ci_upper", 0.0),
            "seal": seal,
        },
        "trials": stored["trials"],
    }
