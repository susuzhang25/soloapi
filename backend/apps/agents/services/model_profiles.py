from __future__ import annotations

from django.conf import settings
from django.db import transaction

from apps.agents.models import AgentModelProfile, AgentRuntime

SOLOAPI_PROFILE_CLI_NAMES = ("claude", "opencode")
DEFAULT_AGENT_MODEL = "soloapi/default"
DEFAULT_API_KEY_ENV = "SOLOAPI_API_KEY"


def build_soloapi_profile(
    runtime: AgentRuntime,
    *,
    base_url: str = "",
    model_id: str = "",
    created_by=None,
) -> AgentModelProfile:
    if runtime.cli_name not in SOLOAPI_PROFILE_CLI_NAMES:
        raise ValueError("Only Claude Code and OpenCode runtimes support SoloAPI model profiles")
    model_id = (model_id or runtime.default_model or DEFAULT_AGENT_MODEL).strip()
    base_url = _normalize_base_url(base_url or getattr(settings, "PUBLIC_BASE_URL", "") or "http://localhost:8000")
    profile_name = "SoloAPI 默认模型"
    payload = _profile_payload(runtime.cli_name, base_url, model_id)
    profile, _ = AgentModelProfile.objects.update_or_create(
        runtime=runtime,
        profile_name=profile_name,
        defaults={
            "provider": "soloapi",
            "model_id": model_id,
            "base_url": base_url,
            "api_key_env": DEFAULT_API_KEY_ENV,
            "config_path": payload["config_path"],
            "config_payload": payload,
            "created_by": created_by,
        },
    )
    return activate_profile(profile)


@transaction.atomic
def activate_profile(profile: AgentModelProfile) -> AgentModelProfile:
    AgentModelProfile.objects.filter(runtime=profile.runtime).exclude(pk=profile.pk).update(is_active=False)
    if not profile.is_active:
        profile.is_active = True
        profile.save(update_fields=["is_active", "updated_at"])
    return profile


def _normalize_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return "http://localhost:8000"
    return value


def _profile_payload(cli_name: str, base_url: str, model_id: str) -> dict:
    if cli_name == "claude":
        return {
            "kind": "claude-code",
            "config_path": "~/.claude/settings.json",
            "writes_real_file": False,
            "env": {
                "ANTHROPIC_BASE_URL": base_url,
                "ANTHROPIC_API_KEY": f"${{{DEFAULT_API_KEY_ENV}}}",
                "ANTHROPIC_MODEL": model_id,
            },
            "notes": "SoloAPI 只保存配置模板；真实 API Key 通过环境变量提供。",
        }
    if cli_name == "opencode":
        return {
            "kind": "opencode",
            "config_path": "~/.config/opencode/opencode.json",
            "writes_real_file": False,
            "provider": {
                "id": "soloapi",
                "name": "SoloAPI",
                "baseURL": f"{base_url}/v1",
                "apiKey": f"${{{DEFAULT_API_KEY_ENV}}}",
                "models": [model_id],
            },
            "active_model": model_id,
            "notes": "SoloAPI 只保存配置模板；真实 API Key 通过环境变量提供。",
        }
    raise ValueError("Unsupported Agent CLI")
