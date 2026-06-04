import json

import pytest
from django.test import Client
from gateway.models import DeploymentIntegration
from gateway.services.deployment_integrations import ProbeResult, integration_to_dict, mask_secret, probe_cloudflare

from apps.users.models import User


def _admin_token() -> str:
    admin = User.objects.create_user(username="deploy-admin", password="pw1234", role="admin")
    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": admin.username, "password": "pw1234"}),
        content_type="application/json",
    )
    return login.json()["token"]


def test_mask_secret_handles_short_and_long_values():
    assert mask_secret("") == ""
    assert mask_secret("abc") == "****"
    assert mask_secret("secret-token") == "****oken"
    assert mask_secret("****oken") == "****oken"


def test_cloudflare_probe_extracts_token_policy_permissions(monkeypatch):
    calls = []

    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, path, params=None):
            calls.append((path, params))
            if path == "/user/tokens/verify":
                return Response(200, {"success": True, "result": {"id": "tok_1", "status": "active"}})
            if path == "/user/tokens":
                return Response(
                    200,
                    {
                        "success": True,
                        "result": [
                            {
                                "id": "tok_1",
                                "name": "SoloAPI",
                                "policies": [
                                    {
                                        "effect": "allow",
                                        "resources": {"com.cloudflare.api.account.abc": "*"},
                                        "permission_groups": [
                                            {
                                                "id": "pg_1",
                                                "name": "Workers Scripts Write",
                                                "meta": {
                                                    "label": "workers_scripts_write",
                                                    "scopes": "com.cloudflare.api.account",
                                                },
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                )
            if path == "/accounts":
                return Response(200, {"success": True, "result": [{"id": "abc", "name": "Jiuge"}]})
            if path == "/zones":
                return Response(200, {"success": True, "result": [{"id": "zone_1", "name": "soloapi.cloud", "status": "active"}]})
            raise AssertionError(path)

    monkeypatch.setattr("gateway.services.deployment_integrations.httpx.Client", FakeClient)

    result = probe_cloudflare("token")

    assert result.status == "healthy"
    assert result.permissions[0]["name"] == "Workers Scripts Write"
    assert result.permissions[0]["label"] == "workers_scripts_write"
    assert result.metadata["accounts"] == [{"id": "abc", "name": "Jiuge"}]
    assert result.metadata["zones"] == [{"id": "zone_1", "name": "soloapi.cloud", "status": "active"}]
    assert ("/user/tokens/verify", None) in calls


def test_cloudflare_probe_supports_account_scoped_token_verify(monkeypatch):
    calls = []

    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self.payload

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, path, params=None):
            calls.append((path, params))
            if path == "/accounts/acc_1/tokens/verify":
                return Response(200, {"success": True, "result": {"id": "tok_1", "status": "active"}})
            if path == "/user/tokens":
                return Response(403, {"success": False, "errors": [{"message": "forbidden"}]})
            if path == "/accounts":
                return Response(403, {"success": False, "errors": [{"message": "forbidden"}]})
            if path == "/accounts/acc_1":
                return Response(200, {"success": True, "result": {"id": "acc_1", "name": "Scoped Account"}})
            if path == "/zones":
                return Response(200, {"success": True, "result": []})
            if path == "/accounts/acc_1/d1/database":
                return Response(200, {"success": True, "result": [{"name": "db"}]})
            if path == "/accounts/acc_1/r2/buckets":
                return Response(200, {"success": True, "result": {"buckets": [{"name": "bucket"}]}})
            if path == "/accounts/acc_1/pages/projects":
                return Response(200, {"success": True, "result": [{"name": "pages"}]})
            raise AssertionError(path)

    monkeypatch.setattr("gateway.services.deployment_integrations.httpx.Client", FakeClient)

    result = probe_cloudflare("token", account_id="acc_1")

    assert result.status == "healthy"
    assert result.error == ""
    assert result.metadata["token_policy_readable"] is False
    assert result.metadata["accounts"] == [{"id": "acc_1", "name": "Scoped Account"}]
    assert result.metadata["zones"] == []
    assert result.metadata["d1_database_list"] == {"status": "ok", "count": 1}
    assert result.metadata["r2_bucket_list"] == {"status": "ok", "count": 1}
    assert result.metadata["pages_project_list"] == {"status": "ok", "count": 1}
    assert any(item["name"] == "D1 database list" and item["status"] == "ok" for item in result.capabilities)
    assert any(item["name"] == "R2 bucket list" and item["status"] == "ok" for item in result.capabilities)
    assert any(item["name"] == "Pages project list" and item["status"] == "ok" for item in result.capabilities)
    assert ("/accounts/acc_1/tokens/verify", None) in calls


@pytest.mark.django_db(transaction=True)
def test_admin_cloudflare_connect_masks_secret_and_saves_permissions(monkeypatch):
    def fake_probe(api_token, account_id=""):
        assert api_token == "cf-secret-token"
        assert account_id == "acc_1"
        return ProbeResult(
            status="healthy",
            permissions=[
                {
                    "name": "Zone Read",
                    "scope": "com.cloudflare.api.account",
                    "label": "zone_read",
                    "effect": "allow",
                    "resources": {"*": "*"},
                }
            ],
            capabilities=[{"name": "Token verify", "status": "active", "detail": "tok_1"}],
            metadata={"token": {"id": "tok_1"}},
        )

    monkeypatch.setattr("gateway.api.admin_deployments.probe_cloudflare", fake_probe)
    token = _admin_token()
    client = Client()

    response = client.post(
        "/api/admin/deployments/cloudflare",
        data=json.dumps({"name": "CF", "account_id": "acc_1", "api_token": "cf-secret-token"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "cloudflare"
    assert payload["secret_preview"]["api_token"] == "****oken"
    assert "cf-secret-token" not in json.dumps(payload)
    assert payload["permissions"][0]["name"] == "Zone Read"
    integration = DeploymentIntegration.objects.get(id=payload["id"])
    assert integration.secret_config["api_token"] == "cf-secret-token"


@pytest.mark.django_db(transaction=True)
def test_admin_aliyun_connect_masks_secret_and_saves_permissions(monkeypatch):
    def fake_probe(access_key_id, access_key_secret, region):
        assert access_key_id == "aliyun-key-id"
        assert access_key_secret == "aliyun-secret-value"
        assert region == "cn-hangzhou"
        return ProbeResult(
            status="healthy",
            permissions=[
                {
                    "name": "DescribeInstances",
                    "scope": "ecs",
                    "label": "ecs:DescribeInstances",
                    "effect": "allow",
                    "resources": {"region": "cn-hangzhou"},
                }
            ],
            capabilities=[{"name": "DescribeInstances", "status": "ok", "detail": "cn-hangzhou"}],
            metadata={"RequestId": "req_1"},
        )

    monkeypatch.setattr("gateway.api.admin_deployments.probe_aliyun", fake_probe)
    token = _admin_token()
    client = Client()

    response = client.post(
        "/api/admin/deployments/aliyun",
        data=json.dumps(
            {
                "name": "Aliyun",
                "access_key_id": "aliyun-key-id",
                "access_key_secret": "aliyun-secret-value",
                "region": "cn-hangzhou",
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "aliyun"
    assert payload["secret_preview"]["access_key_id"] == "****y-id"
    assert payload["secret_preview"]["access_key_secret"] == "****alue"
    assert "aliyun-secret-value" not in json.dumps(payload)
    assert payload["permissions"][0]["label"] == "ecs:DescribeInstances"
    integration = DeploymentIntegration.objects.get(id=payload["id"])
    assert integration.secret_config["access_key_secret"] == "aliyun-secret-value"


@pytest.mark.django_db(transaction=True)
def test_integration_to_dict_never_returns_raw_secret():
    integration = DeploymentIntegration.objects.create(
        provider="tencent",
        name="Tencent",
        public_config={"region": "ap-guangzhou"},
        secret_config={"secret_id": "AKID123456", "secret_key": "raw-secret-value"},
    )

    payload = integration_to_dict(integration)

    assert payload["secret_preview"] == {"secret_id": "****3456", "secret_key": "****alue"}
    assert "raw-secret-value" not in json.dumps(payload)


@pytest.mark.django_db(transaction=True)
def test_admin_can_create_builtin_local_ssh(monkeypatch):
    def fake_probe_local_ssh():
        return ProbeResult(
            status="healthy",
            permissions=[
                {
                    "name": "Local command execution",
                    "scope": "root@localhost",
                    "label": "local:exec",
                    "effect": "allow",
                    "resources": {"host": "localhost", "local": True},
                }
            ],
            capabilities={"ssh": {"available": True, "local": True}},
            metadata={"local_builtin": True, "capability_schema": "ssh_host_v1"},
        )

    monkeypatch.setattr("gateway.api.admin_deployments.probe_local_ssh", fake_probe_local_ssh)
    token = _admin_token()
    client = Client()

    response = client.post(
        "/api/admin/deployments/ssh-local",
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    second = client.post(
        "/api/admin/deployments/ssh-local",
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    assert second.status_code == 200
    payload = response.json()
    assert payload["provider"] == "ssh"
    assert payload["status"] == "healthy"
    assert payload["public_config"]["host"] == "localhost"
    assert payload["public_config"]["local"] is True
    assert payload["metadata"]["local_builtin"] is True
    assert payload["secret_preview"] == {}
    assert DeploymentIntegration.objects.filter(provider="ssh", metadata__local_builtin=True).count() == 1
