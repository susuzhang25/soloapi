from typing import Any

from django.shortcuts import get_object_or_404
from gateway.api.deps import _require_admin, _ts
from gateway.models import DeploymentIntegration
from ninja import Router, Schema
from ninja.errors import HttpError

from apps.agents.models import AgentMessage, AgentModelProfile, AgentRuntime, AgentSession
from apps.agents.services.detection import (
    AGENT_CLI_NAMES,
    check_runtime,
    detect_local_runtimes,
    detect_ssh_runtimes,
    install_local_runtime,
)
from apps.agents.services.model_profiles import activate_profile, build_soloapi_profile
from apps.products.models import WorkspaceProduct
from apps.products.services import ProductInstallationService, product_default_model_for_purpose

router = Router(tags=["Admin"])


class AgentRuntimeOut(Schema):
    id: str
    cli_name: str
    display_name: str
    host_type: str
    deployment_integration_id: str | None = None
    deployment_integration_name: str | None = None
    status: str
    executable_path: str
    version: str
    default_model: str
    configured_models: list[str]
    enabled: bool
    active_profile_id: str | None = None
    active_profile_name: str | None = None
    active_profile_model: str | None = None
    last_checked_at: int | None = None
    last_error: str
    created_at: int | None = None
    updated_at: int | None = None


class AgentRuntimePatchIn(Schema):
    display_name: str | None = None
    default_model: str | None = None
    configured_models: list[str] | None = None
    enabled: bool | None = None


class AgentRuntimeInstallIn(Schema):
    cli_name: str


class AgentSoloAPIProfileIn(Schema):
    base_url: str = ""
    model_id: str = ""


class AgentModelProfileOut(Schema):
    id: str
    runtime_id: str
    provider: str
    profile_name: str
    model_id: str
    base_url: str
    api_key_env: str
    config_path: str
    config_payload: dict[str, Any]
    is_active: bool
    created_at: int | None = None
    updated_at: int | None = None


class AgentSessionCreateIn(Schema):
    runtime_id: str | None = None
    title: str = ""
    goal: str = ""
    status: str = "draft"
    workdir: str = ""
    requested_model_id: str = ""
    model_selection_source: str = ""
    model_selection_scope: str = "final_answer_only"


class AgentMessageCreateIn(Schema):
    content: str


class AgentMessageOut(Schema):
    id: str
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: int | None = None


class AgentSessionOut(Schema):
    id: str
    workspace_product_id: str
    workspace_product_name: str
    runtime_id: str | None = None
    runtime_display_name: str | None = None
    title: str
    goal: str
    status: str
    workdir: str
    requested_model_id: str
    model_selection_source: str
    model_selection_scope: str
    created_by_id: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    messages: list[AgentMessageOut] = []


class WorkspaceProductOptionOut(Schema):
    id: str
    name: str
    status: str
    workspace_name: str
    product_name: str


def _runtime_to_dict(runtime: AgentRuntime) -> dict[str, Any]:
    integration = runtime.deployment_integration
    active_profile = getattr(runtime, "active_profile", None)
    if active_profile is None:
        active_profile = runtime.model_profiles.filter(is_active=True).first()
    return {
        "id": str(runtime.id),
        "cli_name": runtime.cli_name,
        "display_name": runtime.display_name,
        "host_type": runtime.host_type,
        "deployment_integration_id": str(runtime.deployment_integration_id)
        if runtime.deployment_integration_id
        else None,
        "deployment_integration_name": integration.name if integration else None,
        "status": "disabled" if not runtime.enabled else runtime.status,
        "executable_path": runtime.executable_path,
        "version": runtime.version,
        "default_model": runtime.default_model,
        "configured_models": runtime.configured_models or [],
        "enabled": runtime.enabled,
        "active_profile_id": str(active_profile.id) if active_profile else None,
        "active_profile_name": active_profile.profile_name if active_profile else None,
        "active_profile_model": active_profile.model_id if active_profile else None,
        "last_checked_at": _ts(runtime.last_checked_at),
        "last_error": runtime.last_error,
        "created_at": _ts(runtime.created_at),
        "updated_at": _ts(runtime.updated_at),
    }


def _profile_to_dict(profile: AgentModelProfile) -> dict[str, Any]:
    return {
        "id": str(profile.id),
        "runtime_id": str(profile.runtime_id),
        "provider": profile.provider,
        "profile_name": profile.profile_name,
        "model_id": profile.model_id,
        "base_url": profile.base_url,
        "api_key_env": profile.api_key_env,
        "config_path": profile.config_path,
        "config_payload": profile.config_payload or {},
        "is_active": profile.is_active,
        "created_at": _ts(profile.created_at),
        "updated_at": _ts(profile.updated_at),
    }


def _message_to_dict(message: AgentMessage) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "metadata": message.metadata or {},
        "created_at": _ts(message.created_at),
    }


def _session_to_dict(session: AgentSession, include_messages: bool = False) -> dict[str, Any]:
    messages = list(session.messages.all()) if include_messages else []
    runtime = session.runtime
    title = _session_title(session)
    return {
        "id": str(session.id),
        "workspace_product_id": str(session.workspace_product_id),
        "workspace_product_name": str(session.workspace_product),
        "runtime_id": str(session.runtime_id) if session.runtime_id else None,
        "runtime_display_name": runtime.display_name if runtime else None,
        "title": title,
        "goal": session.goal,
        "status": session.status,
        "workdir": session.workdir,
        "requested_model_id": session.requested_model_id,
        "model_selection_source": session.model_selection_source,
        "model_selection_scope": session.model_selection_scope,
        "created_by_id": str(session.created_by_id) if session.created_by_id else None,
        "created_at": _ts(session.created_at),
        "updated_at": _ts(session.updated_at),
        "messages": [_message_to_dict(message) for message in messages],
    }


def _session_title(session: AgentSession) -> str:
    if session.title.strip():
        return session.title.strip()
    goal = session.goal.strip()
    if goal:
        return goal[:40]
    product_name = str(session.workspace_product).strip()
    if product_name:
        return f"{product_name} Agent 会话"
    return "Agent 会话"


def _valid_runtime_queryset():
    return (
        AgentRuntime.objects.select_related("deployment_integration")
        .prefetch_related("model_profiles")
        .filter(
            cli_name__in=AGENT_CLI_NAMES,
            host_type__in=["local", "ssh"],
            status__in=[choice[0] for choice in AgentRuntime.STATUS_CHOICES],
        )
    )


@router.get("/admin/agents/runtimes", response=list[AgentRuntimeOut])
@_require_admin
def list_agent_runtimes(request):
    runtimes = _valid_runtime_queryset()
    return [_runtime_to_dict(runtime) for runtime in runtimes]


@router.post("/admin/agents/detect-local", response=list[AgentRuntimeOut])
@_require_admin
def detect_local_agents(request):
    return [_runtime_to_dict(runtime) for runtime in detect_local_runtimes()]


@router.post("/admin/agents/install-local", response=AgentRuntimeOut)
@_require_admin
def install_local_agent(request, payload: AgentRuntimeInstallIn):
    try:
        runtime = install_local_runtime(payload.cli_name.strip())
    except ValueError as exc:
        raise HttpError(400, str(exc))
    return _runtime_to_dict(runtime)


@router.post("/admin/agents/deployment-integrations/{integration_id}/detect", response=list[AgentRuntimeOut])
@_require_admin
def detect_deployment_agents(request, integration_id: str):
    integration = get_object_or_404(DeploymentIntegration, id=integration_id)
    if integration.provider != "ssh":
        raise HttpError(400, "Only SSH deployment integrations can be used for Agent detection")
    return [_runtime_to_dict(runtime) for runtime in detect_ssh_runtimes(integration)]


@router.post("/admin/agents/runtimes/{runtime_id}/check", response=AgentRuntimeOut)
@_require_admin
def check_agent_runtime(request, runtime_id: str):
    runtime = get_object_or_404(_valid_runtime_queryset(), id=runtime_id)
    return _runtime_to_dict(check_runtime(runtime))


@router.patch("/admin/agents/runtimes/{runtime_id}", response=AgentRuntimeOut)
@_require_admin
def update_agent_runtime(request, runtime_id: str, payload: AgentRuntimePatchIn):
    runtime = get_object_or_404(_valid_runtime_queryset(), id=runtime_id)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if field == "configured_models":
            value = [str(item).strip() for item in (value or []) if str(item).strip()]
        elif isinstance(value, str):
            value = value.strip()
        setattr(runtime, field, value)
    runtime.save(update_fields=[*data.keys(), "updated_at"] if data else ["updated_at"])
    return _runtime_to_dict(runtime)


@router.get("/admin/agents/runtimes/{runtime_id}/model-profiles", response=list[AgentModelProfileOut])
@_require_admin
def list_agent_model_profiles(request, runtime_id: str):
    runtime = get_object_or_404(_valid_runtime_queryset(), id=runtime_id)
    return [_profile_to_dict(profile) for profile in runtime.model_profiles.all()]


@router.post("/admin/agents/runtimes/{runtime_id}/soloapi-profile", response=AgentModelProfileOut)
@_require_admin
def configure_soloapi_profile(request, runtime_id: str, payload: AgentSoloAPIProfileIn):
    runtime = get_object_or_404(_valid_runtime_queryset(), id=runtime_id)
    try:
        profile = build_soloapi_profile(
            runtime,
            base_url=payload.base_url,
            model_id=payload.model_id,
            created_by=request.api_user,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc))
    return _profile_to_dict(profile)


@router.post("/admin/agents/model-profiles/{profile_id}/activate", response=AgentModelProfileOut)
@_require_admin
def activate_agent_model_profile(request, profile_id: str):
    profile = get_object_or_404(AgentModelProfile.objects.select_related("runtime"), id=profile_id)
    return _profile_to_dict(activate_profile(profile))


@router.get("/admin/workspace-products", response=list[WorkspaceProductOptionOut])
@_require_admin
def list_admin_workspace_products(request):
    products = WorkspaceProduct.objects.select_related("workspace", "product_definition").all()
    return [
        {
            "id": str(item.id),
            "name": str(item),
            "status": item.status,
            "workspace_name": item.workspace.name,
            "product_name": item.product_definition.name,
        }
        for item in products
    ]


@router.post("/admin/workspace-products/{workspace_product_id}/agent-sessions", response=AgentSessionOut)
@_require_admin
def create_agent_session(request, workspace_product_id: str, payload: AgentSessionCreateIn):
    workspace_product = get_object_or_404(WorkspaceProduct, id=workspace_product_id)
    if workspace_product.status not in {"draft", "active"}:
        raise HttpError(400, "WorkspaceProduct status does not allow Agent sessions")
    runtime = None
    if payload.runtime_id:
        runtime = get_object_or_404(AgentRuntime, id=payload.runtime_id)
    if payload.status not in {choice[0] for choice in AgentSession.STATUS_CHOICES}:
        raise HttpError(400, "Invalid Agent session status")
    requested_model = payload.requested_model_id.strip().lower()
    model_selection_source = payload.model_selection_source.strip() or ("user" if requested_model else "")
    if not requested_model:
        requested_model, model_selection_source = product_default_model_for_purpose(
            workspace_product,
            purpose="final_answer",
        )
    ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=workspace_product,
        account=request.api_user,
        source="agent_session",
    )
    session = AgentSession.objects.create(
        workspace_product=workspace_product,
        runtime=runtime,
        title=payload.title.strip() or _default_session_title(workspace_product, payload.goal),
        goal=payload.goal.strip(),
        status=payload.status,
        workdir=payload.workdir.strip(),
        requested_model_id=requested_model,
        model_selection_source=model_selection_source or "product_default",
        model_selection_scope=payload.model_selection_scope.strip() or "final_answer_only",
        created_by=request.api_user,
    )
    return _session_to_dict(session)


def _default_session_title(workspace_product: WorkspaceProduct, goal: str) -> str:
    goal = goal.strip()
    if goal:
        return goal[:40]
    return f"{workspace_product} Agent 会话"


@router.get("/admin/agent-sessions", response=list[AgentSessionOut])
@_require_admin
def list_agent_sessions(request, workspace_product_id: str | None = None):
    sessions = AgentSession.objects.select_related("workspace_product", "runtime").all()
    if workspace_product_id:
        sessions = sessions.filter(workspace_product_id=workspace_product_id)
    return [_session_to_dict(session) for session in sessions]


@router.get("/admin/agent-sessions/{session_id}", response=AgentSessionOut)
@_require_admin
def get_agent_session(request, session_id: str):
    session = get_object_or_404(
        AgentSession.objects.select_related("workspace_product", "runtime").prefetch_related("messages"),
        id=session_id,
    )
    return _session_to_dict(session, include_messages=True)


@router.post("/admin/agent-sessions/{session_id}/messages", response=AgentMessageOut)
@_require_admin
def create_agent_message(request, session_id: str, payload: AgentMessageCreateIn):
    session = get_object_or_404(AgentSession, id=session_id)
    content = payload.content.strip()
    if not content:
        raise HttpError(400, "Message content is required")
    message = AgentMessage.objects.create(session=session, role="user", content=content)
    return _message_to_dict(message)
