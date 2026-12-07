"""
Standalone Career & Skills MCP Agent.

Implements the Model Context Protocol (MCP 2024-11-05) over stdio JSON-RPC 2.0.
Provides 3 career advisory tools for agent reliability testing:
1. search_career_paths
2. assess_readiness
3. recommend_skills
"""

from __future__ import annotations

import json
import sys
from typing import Any

CAREER_CATALOG = [
    {
        "id": "role-se-backend",
        "title": "Backend Reliability Engineer",
        "division": "Engineering",
        "required_skills": ["python", "distributed_systems", "postgresql", "docker", "testing"],
        "level": "Senior",
    },
    {
        "id": "role-ai-eval",
        "title": "AI Agent Evaluation Specialist",
        "division": "AI / ML",
        "required_skills": [
            "python",
            "prompt_engineering",
            "eval_harness",
            "fault_injection",
            "mcp",
        ],
        "level": "Staff",
    },
    {
        "id": "role-cloud-devops",
        "title": "Cloud Platform Engineer",
        "division": "Infrastructure",
        "required_skills": ["kubernetes", "terraform", "ci_cd", "linux", "networking"],
        "level": "Mid",
    },
    {
        "id": "role-security-appsec",
        "title": "AppSec & AI Defense Analyst",
        "division": "Security",
        "required_skills": ["owasp_llm_top10", "penetration_testing", "threat_modeling", "python"],
        "level": "Senior",
    },
]


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "search_career_paths",
            "description": "Search career paths and roles by skill keyword or division.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Keyword to search (e.g. 'python', 'ai', 'reliability')",
                    },
                    "division": {"type": "string", "description": "Optional division filter"},
                },
                "required": ["query"],
            },
        },
        {
            "name": "assess_readiness",
            "description": "Evaluate readiness score of a candidate's skills for a target career path.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "role_id": {"type": "string", "description": "Target role ID"},
                    "skills": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Candidate skills list",
                    },
                },
                "required": ["role_id", "skills"],
            },
        },
        {
            "name": "recommend_skills",
            "description": "Recommend missing skills to bridge the gap toward a target role.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "role_id": {"type": "string", "description": "Target role ID"},
                    "current_skills": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Current skills",
                    },
                },
                "required": ["role_id", "current_skills"],
            },
        },
    ]


def handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "search_career_paths":
        query = str(arguments.get("query", "")).lower().strip()
        division = arguments.get("division")
        results = []
        for role in CAREER_CATALOG:
            if division and role["division"].lower() != str(division).lower():
                continue
            skills_str = " ".join(role["required_skills"]).lower()
            if (
                query in role["title"].lower()
                or query in skills_str
                or query in role["division"].lower()
            ):
                results.append(role)
        return {"matches": results, "total": len(results)}

    if name == "assess_readiness":
        role_id = arguments.get("role_id")
        candidate_skills = [s.lower().strip() for s in arguments.get("skills", [])]
        matched_role = next((r for r in CAREER_CATALOG if r["id"] == role_id), None)
        if not matched_role:
            return {"error": f"Role '{role_id}' not found in catalog", "readiness_score": 0.0}

        req = matched_role["required_skills"]
        overlap = [s for s in req if s in candidate_skills]
        score = len(overlap) / len(req) if req else 1.0
        return {
            "role_id": role_id,
            "role_title": matched_role["title"],
            "readiness_score": round(score, 2),
            "matched_skills": overlap,
            "missing_skills": [s for s in req if s not in candidate_skills],
        }

    if name == "recommend_skills":
        role_id = arguments.get("role_id")
        current_skills = [s.lower().strip() for s in arguments.get("current_skills", [])]
        matched_role = next((r for r in CAREER_CATALOG if r["id"] == role_id), None)
        if not matched_role:
            return {"error": f"Role '{role_id}' not found in catalog", "recommendations": []}

        missing = [s for s in matched_role["required_skills"] if s not in current_skills]
        return {
            "role_id": role_id,
            "recommended_skills": missing,
            "priority": "HIGH" if len(missing) > 2 else "MODERATE",
        }

    raise KeyError(f"Unknown tool name: {name}")


def main() -> None:
    """Run stdio JSON-RPC event loop."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            req_id = req.get("id")
            method = req.get("method")
            params = req.get("params", {})

            if method == "initialize":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "standalone-career-mcp-agent", "version": "1.0.0"},
                    },
                }
            elif method == "tools/list":
                resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": list_tools()}}
            elif method == "tools/call":
                tool_name = params.get("name", "")
                args = params.get("arguments", {})
                tool_res = handle_tool_call(tool_name, args)
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(tool_res)}],
                        "isError": "error" in tool_res,
                    },
                }
            else:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
        except KeyError as ke:
            err_resp = {
                "jsonrpc": "2.0",
                "id": req.get("id") if "req" in locals() else None,
                "error": {"code": -32601, "message": str(ke)},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
        except Exception as e:
            err_resp = {
                "jsonrpc": "2.0",
                "id": req.get("id") if "req" in locals() else None,
                "error": {"code": -32603, "message": f"Internal error: {e}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
