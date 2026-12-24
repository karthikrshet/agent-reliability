"""
Projects, and the agents in them.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from arl.core.storage.models import AgentDefinitionModel, AgentVersionModel, ProjectModel
from arl.server.auth import AuthPrincipal, Role, require_role
from arl.server.db import get_db_session
from arl.worker.main import target_of

router = APIRouter(prefix="/api/v1/projects", tags=["Projects"])


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=80)
    description: str = Field(default="", max_length=2000)


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=2000)


class ProjectResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: str
    created_at: datetime


class CreateAgentRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    framework: Literal["http", "openai", "reference"] = Field(
        ...,
        description=(
            "http: an agent at endpoint_url. openai: a model, with the API at endpoint_url and "
            "metadata.model; its key comes from OPENAI_API_KEY of the worker. "
            "reference: the built-in agent, metadata.without lists habits to switch off"
        ),
    )
    description: str = Field(default="", max_length=2000)
    version_tag: str = Field(default="1.0.0", max_length=64)
    endpoint_url: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    id: str
    project_id: str
    name: str
    framework: str
    description: str
    latest_version_id: str | None = None
    version_tag: str | None = None
    endpoint_url: str | None = None
    created_at: datetime


class CreateVersionRequest(BaseModel):
    version_tag: str = Field(..., min_length=1, max_length=64)
    endpoint_url: str | None = Field(default=None, max_length=500)
    model_config_data: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


def _project(project: ProjectModel) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        slug=project.slug,
        description=project.description,
        created_at=project.created_at,
    )


def _agent(agent: AgentDefinitionModel, version: AgentVersionModel | None) -> AgentResponse:
    return AgentResponse(
        id=agent.id,
        project_id=agent.project_id,
        name=agent.name,
        framework=agent.framework,
        description=agent.description,
        latest_version_id=version.id if version else None,
        version_tag=version.version_tag if version else None,
        endpoint_url=version.endpoint_url if version else None,
        created_at=agent.created_at,
    )


async def _find_project(session: AsyncSession, project_id: str) -> ProjectModel:
    project = await session.get(ProjectModel, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project '{project_id}' not found")
    return project


async def _find_agent(
    session: AsyncSession, project_id: str, agent_id: str
) -> AgentDefinitionModel:
    agent = await session.get(AgentDefinitionModel, agent_id)
    if agent is None or agent.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Agent '{agent_id}' not found in project '{project_id}'"
        )
    return agent


async def _latest_versions(
    session: AsyncSession, agent_ids: list[str]
) -> dict[str, AgentVersionModel]:
    rows = await session.execute(
        select(AgentVersionModel)
        .where(AgentVersionModel.agent_definition_id.in_(agent_ids))
        .order_by(AgentVersionModel.created_at)
    )
    return {version.agent_definition_id: version for version in rows.scalars()}


def _must_be_usable(agent: AgentDefinitionModel, version: AgentVersionModel) -> None:
    """A version that a worker cannot test is refused now, and not after a run was started."""
    try:
        target_of(agent, version)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


async def _save(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There is already a project with this slug"
        ) from exc


# ── Projects ─────────────────────────────────────────────────────────────────


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    req: CreateProjectRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> ProjectResponse:
    """Create a project."""
    project_id = f"proj-{uuid.uuid4().hex[:12]}"
    name = re.sub(r"[^a-z0-9]+", "-", req.name.lower()).strip("-")[:60]
    now = datetime.now(UTC)
    project = ProjectModel(
        id=project_id,
        name=req.name,
        slug=req.slug or f"{name or 'project'}-{project_id[-6:]}",
        description=req.description,
        created_at=now,
        updated_at=now,
    )
    session.add(project)
    await _save(session)
    return _project(project)


@router.get("", response_model=list[ProjectResponse])
async def list_projects(session: AsyncSession = Depends(get_db_session)) -> list[ProjectResponse]:
    """All projects, the newest first."""
    rows = await session.execute(select(ProjectModel).order_by(ProjectModel.created_at.desc()))
    return [_project(project) for project in rows.scalars()]


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: str, session: AsyncSession = Depends(get_db_session)
) -> ProjectResponse:
    """One project."""
    return _project(await _find_project(session, project_id))


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    req: UpdateProjectRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> ProjectResponse:
    """Change what the request names. Everything else stays."""
    project = await _find_project(session, project_id)
    for name, value in req.model_dump(exclude_none=True).items():
        setattr(project, name, value)
    project.updated_at = datetime.now(UTC)
    await _save(session)
    return _project(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: str,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.ADMIN)),
) -> None:
    """Delete a project with its agents. The evidence of finished runs stays on disk."""
    await session.delete(await _find_project(session, project_id))
    await session.commit()


# ── Agents ───────────────────────────────────────────────────────────────────


@router.post(
    "/{project_id}/agents", response_model=AgentResponse, status_code=status.HTTP_201_CREATED
)
async def register_agent(
    project_id: str,
    req: CreateAgentRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> AgentResponse:
    """Register an agent with its first version."""
    await _find_project(session, project_id)
    now = datetime.now(UTC)
    agent = AgentDefinitionModel(
        id=f"ad-{uuid.uuid4().hex[:12]}",
        project_id=project_id,
        name=req.name,
        framework=req.framework,
        description=req.description,
        created_at=now,
    )
    version = AgentVersionModel(
        id=f"av-{uuid.uuid4().hex[:12]}",
        agent_definition_id=agent.id,
        version_tag=req.version_tag,
        endpoint_url=req.endpoint_url,
        model_config_data={},
        metadata_=req.metadata,
        created_at=now,
    )
    _must_be_usable(agent, version)
    session.add_all([agent, version])
    await session.commit()
    return _agent(agent, version)


@router.get("/{project_id}/agents", response_model=list[AgentResponse])
async def list_agents(
    project_id: str, session: AsyncSession = Depends(get_db_session)
) -> list[AgentResponse]:
    """The agents of a project, each with its latest version."""
    await _find_project(session, project_id)
    rows = await session.execute(
        select(AgentDefinitionModel)
        .where(AgentDefinitionModel.project_id == project_id)
        .order_by(AgentDefinitionModel.created_at.desc())
    )
    agents = list(rows.scalars())
    versions = await _latest_versions(session, [agent.id for agent in agents])
    return [_agent(agent, versions.get(agent.id)) for agent in agents]


@router.get("/{project_id}/agents/{agent_id}", response_model=AgentResponse)
async def get_agent(
    project_id: str, agent_id: str, session: AsyncSession = Depends(get_db_session)
) -> AgentResponse:
    """One agent, with its latest version."""
    agent = await _find_agent(session, project_id, agent_id)
    return _agent(agent, (await _latest_versions(session, [agent_id])).get(agent_id))


@router.post(
    "/{project_id}/agents/{agent_id}/versions",
    response_model=dict[str, Any],
    status_code=status.HTTP_201_CREATED,
)
async def create_agent_version(
    project_id: str,
    agent_id: str,
    req: CreateVersionRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> dict[str, Any]:
    """Add a version to an agent. New runs can use it, old ones keep theirs."""
    agent = await _find_agent(session, project_id, agent_id)
    version = AgentVersionModel(
        id=f"av-{uuid.uuid4().hex[:12]}",
        agent_definition_id=agent_id,
        version_tag=req.version_tag,
        endpoint_url=req.endpoint_url,
        model_config_data=req.model_config_data,
        metadata_=req.metadata,
        created_at=datetime.now(UTC),
    )
    _must_be_usable(agent, version)
    session.add(version)
    await session.commit()
    return {"id": version.id, "version_tag": req.version_tag, "agent_definition_id": agent_id}
