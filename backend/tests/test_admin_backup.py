import json

from gateway.api.admin_backup import _fixture_table_names, _fixture_user_pks, _normalize_restore_data
from gateway.models import GatewaySettings
from gateway.services.backup import (
    BACKUP_APP_LABELS,
    R2Config,
    backup_r2_settings_to_dict,
    r2_request,
    update_r2_settings,
)


def test_backup_app_labels_include_user_owned_domains():
    assert BACKUP_APP_LABELS == ("users", "wallet", "products", "billing", "gateway", "payment")


def test_normalize_restore_data_nulls_missing_nullable_user_refs():
    existing_user_id = "5804ae17-773b-4bcb-9152-d1bf4769a4d6"
    missing_user_id = "080fe053-b0dd-4ba2-8b54-f89fe7a0d282"
    data = json.dumps(
        [
            {
                "model": "gateway.apikey",
                "pk": "194c572c-8912-4d13-8bb4-ee169fda98dd",
                "fields": {"user": existing_user_id},
            },
            {
                "model": "gateway.apikey",
                "pk": "32ef6583-3ac6-4a9b-939d-1e02b1a8cdbd",
                "fields": {"user": missing_user_id},
            },
            {
                "model": "gateway.requestlog",
                "pk": 1,
                "fields": {"user": missing_user_id},
            },
            {
                "model": "billing.userrequestquota",
                "pk": "quota-1",
                "fields": {"user": missing_user_id},
            },
        ]
    )

    normalized = json.loads(_normalize_restore_data(data, {existing_user_id}))

    assert normalized[0]["fields"]["user"] == existing_user_id
    assert normalized[1]["fields"]["user"] is None
    assert normalized[2]["fields"]["user"] is None
    assert normalized[3]["fields"]["user"] == missing_user_id


def test_fixture_user_pks_detects_full_backup_users():
    user_id = "5804ae17-773b-4bcb-9152-d1bf4769a4d6"
    objects = [
        {"model": "users.user", "pk": user_id, "fields": {"username": "admin"}},
        {"model": "gateway.apikey", "pk": "key-1", "fields": {"user": user_id}},
    ]

    assert _fixture_user_pks(objects) == {user_id}


def test_fixture_table_names_resolves_known_fixture_models():
    objects = [
        {"model": "gateway.apikey", "pk": "key-1", "fields": {}},
        {"model": "gateway.requestlog", "pk": 1, "fields": {}},
        {"model": "unknown.model", "pk": 1, "fields": {}},
    ]

    assert _fixture_table_names(objects) == ["api_keys", "request_logs"]


def test_r2_request_uses_cloudflare_s3_endpoint_and_auto_region(monkeypatch):
    calls = []

    class Response:
        status_code = 200
        text = ""

    def fake_request(method, url, headers, content, timeout, trust_env):
        calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "content": content,
                "timeout": timeout,
                "trust_env": trust_env,
            }
        )
        return Response()

    monkeypatch.setattr("gateway.services.backup.httpx.request", fake_request)
    config = R2Config(
        enabled=True,
        account_id="account123",
        bucket="soloapi-test",
        access_key_id="access123",
        secret_access_key="secret123",
        endpoint_url="https://account123.r2.cloudflarestorage.com",
        prefix="soloapi-backups",
    )

    r2_request(config, "PUT", "soloapi-backups/backup.json.gz", content=b"backup", content_type="application/gzip")

    assert calls[0]["method"] == "PUT"
    assert calls[0]["url"] == (
        "https://account123.r2.cloudflarestorage.com/soloapi-test/soloapi-backups/backup.json.gz"
    )
    assert calls[0]["headers"]["x-amz-content-sha256"]
    assert "/auto/s3/aws4_request" in calls[0]["headers"]["authorization"]
    assert calls[0]["trust_env"] is False


def test_r2_request_raises_on_cloudflare_error(monkeypatch):
    class Response:
        status_code = 403
        text = "forbidden"

    monkeypatch.setattr("gateway.services.backup.httpx.request", lambda *args, **kwargs: Response())
    config = R2Config(
        enabled=True,
        account_id="account123",
        bucket="soloapi-test",
        access_key_id="access123",
        secret_access_key="secret123",
        endpoint_url="https://account123.r2.cloudflarestorage.com",
        prefix="soloapi-backups",
    )

    try:
        r2_request(config, "HEAD", "soloapi-backups/missing.json.gz")
    except RuntimeError as exc:
        assert "HTTP 403" in str(exc)
    else:
        raise AssertionError("expected R2 request failure")


def test_update_r2_settings_preserves_masked_secret(transactional_db):
    settings = GatewaySettings.load()
    settings.backup_r2_secret_access_key = "real-secret"
    settings.save()

    update_r2_settings(
        {
            "enabled": True,
            "account_id": "account123",
            "bucket": "soloapi-test",
            "access_key_id": "access123",
            "secret_access_key": "****cret",
            "prefix": "backups",
        }
    )

    settings.refresh_from_db()
    assert settings.backup_r2_enabled is True
    assert settings.backup_r2_secret_access_key == "real-secret"
    assert backup_r2_settings_to_dict(settings)["secret_access_key"] == "****cret"
