from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from django.utils import timezone
from gateway.models import DeploymentIntegration

from apps.agents.models import AgentRuntime

AGENT_CLI_NAMES = ("claude", "codex", "opencode")
LOCAL_INSTALL_PACKAGES = {
    "claude": "@anthropic-ai/claude-code",
    "codex": "@openai/codex",
    "opencode": "opencode-ai",
}


@dataclass(frozen=True)
class RuntimeDetection:
    cli_name: str
    status: str
    executable_path: str = ""
    version: str = ""
    error: str = ""


def detect_local_runtimes() -> list[AgentRuntime]:
    return [_save_runtime(_detect_local_cli(cli_name), host_type="local") for cli_name in AGENT_CLI_NAMES]


def detect_ssh_runtimes(integration: DeploymentIntegration) -> list[AgentRuntime]:
    if integration.provider != "ssh":
        raise ValueError("Only SSH deployment integrations can be used for Agent detection")
    return [
        _save_runtime(_detect_ssh_cli(integration, cli_name), host_type="ssh", integration=integration)
        for cli_name in AGENT_CLI_NAMES
    ]


def check_runtime(runtime: AgentRuntime) -> AgentRuntime:
    if runtime.host_type == "local":
        return _save_runtime(_detect_local_cli(runtime.cli_name), host_type="local", existing=runtime)
    if runtime.host_type == "ssh" and runtime.deployment_integration:
        return _save_runtime(
            _detect_ssh_cli(runtime.deployment_integration, runtime.cli_name),
            host_type="ssh",
            integration=runtime.deployment_integration,
            existing=runtime,
        )
    runtime.status = "error"
    runtime.last_error = "Runtime host binding is invalid"
    runtime.last_checked_at = timezone.now()
    runtime.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
    return runtime


def install_local_runtime(cli_name: str) -> AgentRuntime:
    if cli_name not in LOCAL_INSTALL_PACKAGES:
        raise ValueError("Unsupported Agent CLI")
    npm_path = shutil.which("npm")
    if not npm_path:
        detection = RuntimeDetection(
            cli_name=cli_name,
            status="error",
            error="npm is required for one-click Agent CLI installation",
        )
        return _save_runtime(detection, host_type="local")

    package_name = LOCAL_INSTALL_PACKAGES[cli_name]
    try:
        completed = subprocess.run(
            [npm_path, "install", "-g", package_name],
            shell=False,
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        detection = RuntimeDetection(
            cli_name=cli_name,
            status="error",
            error=f"Install timed out after {exc.timeout}s",
        )
        return _save_runtime(detection, host_type="local")
    except OSError as exc:
        detection = RuntimeDetection(cli_name=cli_name, status="error", error=str(exc))
        return _save_runtime(detection, host_type="local")

    if completed.returncode != 0:
        detection = RuntimeDetection(
            cli_name=cli_name,
            status="error",
            error=(completed.stderr or completed.stdout or "Install failed").strip()[:4000],
        )
        return _save_runtime(detection, host_type="local")
    return _save_runtime(_detect_local_cli(cli_name), host_type="local")


def _detect_local_cli(cli_name: str) -> RuntimeDetection:
    executable_path = _which_local_cli(cli_name)
    if not executable_path:
        return RuntimeDetection(cli_name=cli_name, status="not_installed")
    try:
        completed = subprocess.run(
            [executable_path, "--version"],
            shell=False,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired as exc:
        return RuntimeDetection(
            cli_name=cli_name,
            status="misconfigured",
            executable_path=executable_path,
            error=f"Version check timed out after {exc.timeout}s",
        )
    except OSError as exc:
        return RuntimeDetection(
            cli_name=cli_name,
            status="error",
            executable_path=executable_path,
            error=str(exc),
        )
    if completed.returncode != 0:
        return RuntimeDetection(
            cli_name=cli_name,
            status="misconfigured",
            executable_path=executable_path,
            error=(completed.stderr or completed.stdout or "Version check failed").strip()[:4000],
        )
    version = (
        (completed.stdout or completed.stderr or "").strip().splitlines()[0]
        if (completed.stdout or completed.stderr)
        else ""
    )
    return RuntimeDetection(cli_name=cli_name, status="available", executable_path=executable_path, version=version)


def _which_local_cli(cli_name: str) -> str:
    executable_path = shutil.which(cli_name)
    if executable_path:
        return executable_path
    for candidate in _npm_global_bin_candidates(cli_name):
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return ""


def _npm_global_bin_candidates(cli_name: str) -> list[Path]:
    npm_path = shutil.which("npm")
    if not npm_path:
        return []
    try:
        completed = subprocess.run(
            [npm_path, "config", "get", "prefix"],
            shell=False,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    prefix = completed.stdout.strip()
    if not prefix:
        return []
    names = [cli_name]
    if os.name == "nt":
        names.extend([f"{cli_name}.cmd", f"{cli_name}.ps1", f"{cli_name}.exe"])
    return [Path(prefix) / "bin" / name for name in names]


def _detect_ssh_cli(integration: DeploymentIntegration, cli_name: str) -> RuntimeDetection:
    executable = _run_ssh_detection_command(integration, f"command -v {cli_name}")
    if executable.returncode != 0:
        return RuntimeDetection(cli_name=cli_name, status="not_installed", error=_completed_error(executable))
    executable_path = executable.stdout.strip().splitlines()[0] if executable.stdout.strip() else ""

    version = _run_ssh_detection_command(integration, f"{cli_name} --version")
    if version.returncode != 0:
        return RuntimeDetection(
            cli_name=cli_name,
            status="misconfigured",
            executable_path=executable_path,
            error=_completed_error(version) or "Version check failed",
        )
    version_text = (
        (version.stdout or version.stderr or "").strip().splitlines()[0] if (version.stdout or version.stderr) else ""
    )
    return RuntimeDetection(
        cli_name=cli_name,
        status="available",
        executable_path=executable_path,
        version=version_text,
    )


def _run_ssh_detection_command(integration: DeploymentIntegration, remote_command: str) -> subprocess.CompletedProcess:
    allowed_commands = {f"command -v {cli_name}" for cli_name in AGENT_CLI_NAMES} | {
        f"{cli_name} --version" for cli_name in AGENT_CLI_NAMES
    }
    if remote_command not in allowed_commands:
        raise ValueError("Remote Agent detection command is not allowed")

    base, target, temp_key_path = _ssh_base_cmd(integration)
    try:
        return subprocess.run(
            ["ssh", *base, target, remote_command],
            shell=False,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            args=["ssh", *base, target, remote_command],
            returncode=124,
            stdout="",
            stderr=f"Version check timed out after {exc.timeout}s",
        )
    finally:
        if temp_key_path:
            Path(temp_key_path).unlink(missing_ok=True)


def _ssh_base_cmd(integration: DeploymentIntegration) -> tuple[list[str], str, str]:
    public_config = integration.public_config or {}
    secret_config = integration.secret_config or {}
    host = str(public_config.get("host") or "").strip()
    port = int(public_config.get("port") or 22)
    username = str(public_config.get("username") or "").strip()
    key_path = str(public_config.get("key_path") or "").strip()
    private_key = str(secret_config.get("private_key") or "").strip()
    temp_key_path = ""
    if private_key:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as key_file:
            key_file.write(private_key + "\n")
            temp_key_path = key_file.name
        os.chmod(temp_key_path, 0o600)
        key_path = temp_key_path
    target = f"{username}@{host}" if username else host
    base = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new", "-p", str(port)]
    if key_path:
        base.extend(["-i", key_path])
    return base, target, temp_key_path


def _save_runtime(
    detection: RuntimeDetection,
    *,
    host_type: str,
    integration: DeploymentIntegration | None = None,
    existing: AgentRuntime | None = None,
) -> AgentRuntime:
    defaults = {
        "status": detection.status,
        "executable_path": detection.executable_path,
        "version": detection.version,
        "last_checked_at": timezone.now(),
        "last_error": detection.error[:4000],
    }
    if existing is not None:
        runtime = existing
        for field, value in defaults.items():
            setattr(runtime, field, value)
        runtime.save(update_fields=[*defaults.keys(), "updated_at"])
        return runtime

    lookup = {"cli_name": detection.cli_name, "host_type": host_type}
    if host_type == "ssh":
        lookup["deployment_integration"] = integration
    runtime, _ = AgentRuntime.objects.update_or_create(
        **lookup,
        defaults={
            **defaults,
            "deployment_integration": integration,
            "display_name": _default_display_name(detection.cli_name, host_type, integration),
        },
    )
    return runtime


def _default_display_name(cli_name: str, host_type: str, integration: DeploymentIntegration | None) -> str:
    label = {"claude": "Claude", "codex": "Codex", "opencode": "OpenCode"}.get(cli_name, cli_name)
    if host_type == "local":
        return f"{label} 本机"
    return f"{label} {integration.name or 'SSH'}" if integration else label


def _completed_error(completed: subprocess.CompletedProcess) -> str:
    return (completed.stderr or completed.stdout or "").strip()[:4000]
