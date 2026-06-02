import json
import subprocess

import pytest
from django.test import Client
from gateway.models import DeploymentIntegration

from apps.agents.models import AgentExecution, AgentMessage, AgentModelProfile, AgentRuntime, AgentSession
from apps.agents.services.detection import detect_local_runtimes, detect_ssh_runtimes, install_local_runtime
from apps.products.models import ProductDefinition, WorkspaceProduct
from apps.users.models import User
from apps.workspaces.models import Workspace


def _admin_token(username: str = "agent-admin") -> str:
    admin = User.objects.create_user(username=username, password="pw1234", role="admin")
    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": admin.username, "password": "pw1234"}),
        content_type="application/json",
    )
    return login.json()["token"]


def _workspace_product(status: str = "active") -> WorkspaceProduct:
    user = User.objects.create_user(username=f"owner-{status}", password="pw1234")
    workspace = Workspace.objects.create(
        name=f"Workspace {status}", slug=f"workspace-{status}", type="team", owner_account=user
    )
    definition = ProductDefinition.objects.create(
        publisher_workspace=workspace,
        slug=f"agent-product-{status}",
        name=f"Agent Product {status}",
        type="agent",
        status="active",
    )
    return WorkspaceProduct.objects.create(
        workspace=workspace,
        product_definition=definition,
        instance_name=f"Instance {status}",
        status=status,
    )


@pytest.mark.django_db(transaction=True)
def test_local_detection_records_available_not_installed_and_version_failure(monkeypatch):
    paths = {"claude": "/usr/bin/claude", "codex": "/usr/bin/codex"}

    def fake_which(cli_name):
        return paths.get(cli_name)

    def fake_run(args, **kwargs):
        assert kwargs["shell"] is False
        assert kwargs["timeout"] == 5
        if args[0] == "/usr/bin/claude":
            return subprocess.CompletedProcess(args, 0, stdout="claude 1.2.3\n", stderr="")
        if args[0] == "/usr/bin/codex":
            return subprocess.CompletedProcess(args, 2, stdout="", stderr="missing auth")
        raise AssertionError(args)

    monkeypatch.setattr("apps.agents.services.detection.shutil.which", fake_which)
    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    runtimes = {runtime.cli_name: runtime for runtime in detect_local_runtimes()}

    assert runtimes["claude"].status == "available"
    assert runtimes["claude"].version == "claude 1.2.3"
    assert runtimes["codex"].status == "misconfigured"
    assert runtimes["codex"].last_error == "missing auth"
    assert runtimes["opencode"].status == "not_installed"


@pytest.mark.django_db(transaction=True)
def test_install_local_runtime_uses_whitelisted_npm_package_and_redetects(monkeypatch):
    calls = []

    def fake_which(name):
        if name == "npm":
            return "/usr/bin/npm"
        if name == "codex":
            return "/usr/local/bin/codex"
        return None

    def fake_run(args, **kwargs):
        calls.append(args)
        assert kwargs["shell"] is False
        if args == ["/usr/bin/npm", "install", "-g", "@openai/codex"]:
            assert kwargs["timeout"] == 300
            return subprocess.CompletedProcess(args, 0, stdout="installed", stderr="")
        if args == ["/usr/local/bin/codex", "--version"]:
            assert kwargs["timeout"] == 5
            return subprocess.CompletedProcess(args, 0, stdout="codex 1.2.3\n", stderr="")
        raise AssertionError(args)

    monkeypatch.setattr("apps.agents.services.detection.shutil.which", fake_which)
    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    runtime = install_local_runtime("codex")

    assert runtime.status == "available"
    assert runtime.version == "codex 1.2.3"
    assert calls[0] == ["/usr/bin/npm", "install", "-g", "@openai/codex"]
    with pytest.raises(ValueError):
        install_local_runtime("gemini")


@pytest.mark.django_db(transaction=True)
def test_local_detection_finds_npm_global_bin_when_path_is_missing(monkeypatch, tmp_path):
    npm_bin = tmp_path / "node" / "bin"
    npm_bin.mkdir(parents=True)
    opencode = npm_bin / "opencode"
    opencode.write_text("#!/bin/sh\n", encoding="utf-8")
    opencode.chmod(0o755)

    def fake_which(name):
        return "/usr/bin/npm" if name == "npm" else None

    def fake_run(args, **kwargs):
        assert kwargs["shell"] is False
        if args == ["/usr/bin/npm", "config", "get", "prefix"]:
            return subprocess.CompletedProcess(args, 0, stdout=str(tmp_path / "node"), stderr="")
        if args == [str(opencode), "--version"]:
            return subprocess.CompletedProcess(args, 0, stdout="opencode 1.15.13\n", stderr="")
        raise AssertionError(args)

    monkeypatch.setattr("apps.agents.services.detection.shutil.which", fake_which)
    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    runtimes = {runtime.cli_name: runtime for runtime in detect_local_runtimes()}

    assert runtimes["opencode"].status == "available"
    assert runtimes["opencode"].executable_path == str(opencode)


@pytest.mark.django_db(transaction=True)
def test_ssh_detection_only_runs_against_ssh_integrations(monkeypatch):
    ssh = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Build host",
        public_config={"host": "10.0.0.2", "port": 22, "username": "deploy"},
    )
    cloudflare = DeploymentIntegration.objects.create(provider="cloudflare", name="CF")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        assert args[0] == "ssh"
        assert kwargs["shell"] is False
        remote_command = args[-1]
        if remote_command == "command -v claude":
            return subprocess.CompletedProcess(args, 0, stdout="/usr/local/bin/claude\n", stderr="")
        if remote_command == "claude --version":
            return subprocess.CompletedProcess(args, 0, stdout="claude 2.0.0\n", stderr="")
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="not found")

    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    runtimes = {runtime.cli_name: runtime for runtime in detect_ssh_runtimes(ssh)}

    assert runtimes["claude"].status == "available"
    assert runtimes["claude"].deployment_integration == ssh
    assert runtimes["opencode"].status == "not_installed"
    assert all(
        call[-1].startswith(("command -v ", "claude --version")) or call[-1].endswith("--version") for call in calls
    )
    with pytest.raises(ValueError):
        detect_ssh_runtimes(cloudflare)


@pytest.mark.django_db(transaction=True)
def test_runtime_list_hides_secrets_and_patch_allows_only_model_fields():
    token = _admin_token()
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="SSH",
        public_config={"host": "10.0.0.3"},
        secret_config={"private_key": "raw-private-key"},
    )
    runtime = AgentRuntime.objects.create(
        cli_name="codex",
        host_type="ssh",
        deployment_integration=integration,
        display_name="Codex SSH",
        status="available",
        executable_path="/usr/bin/codex",
        version="codex 1.0",
    )
    client = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    list_response = client.get("/api/admin/agents/runtimes")
    assert list_response.status_code == 200
    assert "raw-private-key" not in json.dumps(list_response.json())

    patch_response = client.patch(
        f"/api/admin/agents/runtimes/{runtime.id}",
        data=json.dumps(
            {
                "display_name": "Codex Agent",
                "default_model": "gpt-5-codex",
                "configured_models": ["gpt-5-codex", ""],
                "enabled": False,
                "executable_path": "/tmp/hijack",
                "version": "evil",
            }
        ),
        content_type="application/json",
    )

    assert patch_response.status_code == 200
    runtime.refresh_from_db()
    assert runtime.display_name == "Codex Agent"
    assert runtime.default_model == "gpt-5-codex"
    assert runtime.configured_models == ["gpt-5-codex"]
    assert runtime.enabled is False
    assert runtime.executable_path == "/usr/bin/codex"
    assert runtime.version == "codex 1.0"


@pytest.mark.django_db(transaction=True)
def test_runtime_list_ignores_malformed_empty_runtime_rows():
    token = _admin_token("agent-admin-malformed")
    AgentRuntime.objects.create(cli_name="", host_type="local", status="")
    AgentRuntime.objects.create(
        cli_name="claude", host_type="local", status="not_installed", display_name="Claude 本机"
    )

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").get("/api/admin/agents/runtimes")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["cli_name"] == "claude"


@pytest.mark.django_db(transaction=True)
def test_configure_soloapi_profile_records_template_without_secret_or_file_write():
    token = _admin_token("agent-admin-profile")
    runtime = AgentRuntime.objects.create(
        cli_name="claude",
        host_type="local",
        display_name="Claude Code",
        default_model="claude-sonnet-4",
    )

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").post(
        f"/api/admin/agents/runtimes/{runtime.id}/soloapi-profile",
        data=json.dumps({"base_url": "http://soloapi.test/", "model_id": ""}),
        content_type="application/json",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "soloapi"
    assert payload["model_id"] == "claude-sonnet-4"
    assert payload["base_url"] == "http://soloapi.test"
    assert payload["api_key_env"] == "SOLOAPI_API_KEY"
    assert payload["config_payload"]["writes_real_file"] is False
    assert payload["config_payload"]["env"]["ANTHROPIC_BASE_URL"] == "http://soloapi.test"
    assert payload["config_payload"]["env"]["ANTHROPIC_API_KEY"] == "${SOLOAPI_API_KEY}"
    assert "sk-" not in json.dumps(payload)
    assert AgentModelProfile.objects.get(id=payload["id"]).is_active is True


@pytest.mark.django_db(transaction=True)
def test_configure_soloapi_profile_only_supports_claude_and_opencode():
    token = _admin_token("agent-admin-profile-codex")
    runtime = AgentRuntime.objects.create(cli_name="codex", host_type="local", display_name="Codex")

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").post(
        f"/api/admin/agents/runtimes/{runtime.id}/soloapi-profile",
        data=json.dumps({"model_id": "gpt-5-codex"}),
        content_type="application/json",
    )

    assert response.status_code == 400
    assert AgentModelProfile.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_activate_agent_model_profile_switches_active_record():
    token = _admin_token("agent-admin-profile-switch")
    runtime = AgentRuntime.objects.create(cli_name="opencode", host_type="local", display_name="OpenCode")
    old_profile = AgentModelProfile.objects.create(
        runtime=runtime,
        profile_name="Old",
        model_id="old-model",
        base_url="http://soloapi.old",
        is_active=True,
    )
    new_profile = AgentModelProfile.objects.create(
        runtime=runtime,
        profile_name="New",
        model_id="new-model",
        base_url="http://soloapi.new",
        is_active=False,
    )

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").post(
        f"/api/admin/agents/model-profiles/{new_profile.id}/activate"
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True
    old_profile.refresh_from_db()
    new_profile.refresh_from_db()
    assert old_profile.is_active is False
    assert new_profile.is_active is True


@pytest.mark.django_db(transaction=True)
def test_detect_deployment_endpoint_rejects_non_ssh_without_subprocess(monkeypatch):
    token = _admin_token("agent-admin-non-ssh")
    integration = DeploymentIntegration.objects.create(provider="tencent", name="Tencent")

    def fake_run(*args, **kwargs):
        raise AssertionError("subprocess must not run for non-SSH integrations")

    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").post(
        f"/api/admin/agents/deployment-integrations/{integration.id}/detect"
    )

    assert response.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_create_session_requires_valid_workspace_product_status():
    token = _admin_token("agent-admin-session")
    runtime = AgentRuntime.objects.create(cli_name="claude", host_type="local", display_name="Claude Local")
    active_product = _workspace_product("active")
    archived_product = _workspace_product("archived")
    client = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    response = client.post(
        f"/api/admin/workspace-products/{active_product.id}/agent-sessions",
        data=json.dumps(
            {
                "runtime_id": str(runtime.id),
                "title": "Build feature",
                "goal": "Create agent management",
                "status": "active",
                "workdir": "/root/soloapi",
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["workspace_product_id"] == str(active_product.id)
    assert payload["title"] == "Build feature"
    assert AgentSession.objects.get(id=payload["id"]).workspace_product == active_product

    archived_response = client.post(
        f"/api/admin/workspace-products/{archived_product.id}/agent-sessions",
        data=json.dumps({"title": "Nope"}),
        content_type="application/json",
    )
    assert archived_response.status_code == 400

    missing_response = client.post(
        "/api/admin/workspace-products/00000000-0000-0000-0000-000000000000/agent-sessions",
        data=json.dumps({"title": "Missing"}),
        content_type="application/json",
    )
    assert missing_response.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_create_session_generates_title_when_title_is_empty():
    token = _admin_token("agent-admin-session-title")
    product = _workspace_product("active")
    client = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    response = client.post(
        f"/api/admin/workspace-products/{product.id}/agent-sessions",
        data=json.dumps({"goal": "实现 Agent 管理页面联调"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["title"] == "实现 Agent 管理页面联调"
    assert AgentSession.objects.get(id=payload["id"]).title == "实现 Agent 管理页面联调"


@pytest.mark.django_db(transaction=True)
def test_message_creation_only_writes_user_message_without_execution(monkeypatch):
    token = _admin_token("agent-admin-message")
    product = _workspace_product("active")
    session = AgentSession.objects.create(workspace_product=product, title="Session")

    def fake_run(*args, **kwargs):
        raise AssertionError("message creation must not trigger subprocess")

    monkeypatch.setattr("apps.agents.services.detection.subprocess.run", fake_run)

    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").post(
        f"/api/admin/agent-sessions/{session.id}/messages",
        data=json.dumps({"content": "Please inspect this"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["role"] == "user"
    assert AgentMessage.objects.get(id=payload["id"]).content == "Please inspect this"
    assert AgentExecution.objects.count() == 0
