import json

from gateway.api.admin_backup import _fixture_table_names, _fixture_user_pks, _normalize_restore_data
from gateway.models import BackupFileRecord, BackupPlan, DeploymentIntegration, GatewaySettings
from gateway.services.backup import (
    BACKUP_APP_LABELS,
    R2Config,
    backup_r2_settings_to_dict,
    create_backup,
    execute_backup_plan,
    provision_r2_plan,
    r2_request,
    update_backup_target_settings,
    update_r2_settings,
    upload_backup_file_to_server,
)


def test_backup_app_labels_include_user_owned_domains():
    assert BACKUP_APP_LABELS == ("users", "workspaces", "wallet", "products", "billing", "gateway", "payment")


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


def test_normalize_restore_data_injects_missing_workspace_refs():
    workspace_id = "0ac004c2-dd50-4f1c-85b1-b64b0f9d69f7"
    data = json.dumps(
        [
            {
                "model": "products.productdefinition",
                "pk": "d779def9-ab72-48b4-b063-828423ef6ab2",
                "fields": {
                    "publisher_workspace": workspace_id,
                    "slug": "tokenrouter",
                    "name": "TokenRouter",
                    "is_official": True,
                },
            }
        ]
    )

    normalized = json.loads(_normalize_restore_data(data, set()))

    assert normalized[0]["model"] == "workspaces.workspace"
    assert normalized[0]["pk"] == workspace_id
    assert normalized[0]["fields"]["type"] == "official"
    assert normalized[0]["fields"]["owner_account"] is None
    assert normalized[1]["model"] == "products.productdefinition"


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


def test_update_backup_target_uses_selected_cloudflare_account(transactional_db):
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="R2 admin",
        status="healthy",
        public_config={"account_id": "account123"},
    )

    update_backup_target_settings(
        {
            "target": "r2",
            "cloudflare_integration_id": str(integration.id),
        }
    )

    settings = GatewaySettings.load()
    assert settings.backup_target == "r2"
    assert settings.backup_r2_enabled is True
    assert settings.backup_cloudflare_integration_id == integration.id
    assert settings.backup_r2_account_id == "account123"
    assert settings.backup_r2_endpoint_url == "https://account123.r2.cloudflarestorage.com"


def test_upload_backup_file_to_server_records_remote_path(transactional_db, tmp_path, monkeypatch):
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Local SSH",
        status="healthy",
        public_config={"host": "localhost", "port": 22, "username": "tester"},
    )
    settings = GatewaySettings.load()
    settings.backup_server_integration_id = integration.id
    settings.backup_server_directory = "/tmp/soloapi-backups"
    settings.save()
    backup_file = tmp_path / "backup.json.gz"
    backup_file.write_bytes(b"backup")

    calls = []

    def fake_server_upload_file(selected_integration, file_path, directory):
        calls.append((selected_integration.id, file_path.name, directory))
        return f"{directory}/{file_path.name}"

    monkeypatch.setattr("gateway.services.backup.server_upload_file", fake_server_upload_file)

    result = upload_backup_file_to_server(backup_file)

    assert result == {
        "remote_uploaded": True,
        "remote_key": "/tmp/soloapi-backups/backup.json.gz",
        "remote_error": None,
    }
    assert calls == [(integration.id, "backup.json.gz", "/tmp/soloapi-backups")]
    settings.refresh_from_db()
    assert settings.backup_server_last_upload_path == "/tmp/soloapi-backups/backup.json.gz"
    assert settings.backup_server_last_error == ""


def test_create_backup_routes_to_server_target(transactional_db, tmp_path, monkeypatch):
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Local SSH",
        status="healthy",
        public_config={"host": "localhost", "port": 22, "username": "tester"},
    )
    settings = GatewaySettings.load()
    settings.backup_target = "server"
    settings.backup_server_integration_id = integration.id
    settings.backup_server_directory = "/tmp/soloapi-backups"
    settings.save()

    monkeypatch.setattr("gateway.services.backup.backup_dir", lambda: tmp_path)
    monkeypatch.setattr("gateway.services.backup.dump_project_data", lambda stdout: stdout.write("[]"))
    monkeypatch.setattr(
        "gateway.services.backup.server_upload_file",
        lambda selected_integration, file_path, directory: f"{directory}/{file_path.name}",
    )

    result = create_backup(reason="test")

    assert result["remote_uploaded"] is True
    assert result["remote_key"].startswith("/tmp/soloapi-backups/backup_")
    assert result["remote_key"].endswith(".json.gz")


def test_provision_r2_plan_derives_s3_credentials_from_cloudflare_token(transactional_db, monkeypatch):
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare Admin",
        status="healthy",
        public_config={"account_id": "account123"},
        secret_config={"api_token": "cf-admin-token"},
    )
    plan = BackupPlan.objects.create(
        name="R2 auto",
        target="r2",
        mode="auto",
        cloudflare_integration_id=integration.id,
        r2_bucket="soloapi-backups",
    )

    monkeypatch.setattr("gateway.services.backup.ensure_r2_bucket", lambda api_token, account_id, bucket: None)
    monkeypatch.setattr(
        "gateway.services.backup.create_cloudflare_r2_token",
        lambda api_token, account_id, bucket, plan_name: {
            "id": "token-id-123",
            "value": "token-value-abc",
            "name": "SoloAPI R2 token",
        },
    )

    provision_r2_plan(plan)

    plan.refresh_from_db()
    assert plan.r2_account_id == "account123"
    assert plan.r2_access_key_id == "token-id-123"
    assert plan.r2_secret_access_key == "9f653372802a706a5097d8f241c3b5ac2581bf7111b397522f70ee36bc4b456c"
    assert plan.r2_endpoint_url == "https://account123.r2.cloudflarestorage.com"


def test_execute_backup_plan_uploads_to_server(transactional_db, tmp_path, monkeypatch):
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Local SSH",
        status="healthy",
        public_config={"host": "localhost", "port": 22, "username": "tester"},
    )
    plan = BackupPlan.objects.create(
        name="Server plan",
        target="server",
        frequency="manual",
        server_integration_id=integration.id,
        server_directory="/tmp/soloapi-backups",
    )

    monkeypatch.setattr("gateway.services.backup.backup_dir", lambda: tmp_path)
    monkeypatch.setattr("gateway.services.backup.dump_project_data", lambda stdout: stdout.write("[]"))
    monkeypatch.setattr(
        "gateway.services.backup.server_upload_file",
        lambda selected_integration, file_path, directory: f"{directory}/{file_path.name}",
    )

    result = execute_backup_plan(plan, reason="test plan")

    assert result["remote_uploaded"] is True
    assert result["remote_key"].startswith("/tmp/soloapi-backups/backup_")
    plan.refresh_from_db()
    assert plan.last_success_at is not None
    assert plan.last_upload_key == result["remote_key"]
    assert plan.last_error == ""
    record = BackupFileRecord.objects.get(plan=plan)
    assert record.filename == result["filename"]
    assert record.remote_uploaded is True
    assert record.remote_key == result["remote_key"]


def test_execute_backup_plan_enforces_retention_count(transactional_db, tmp_path, monkeypatch):
    plan = BackupPlan.objects.create(
        name="Local plan",
        target="local",
        frequency="manual",
        retention_count=2,
    )
    counter = {"value": 0}

    def fake_create_local_backup_file(reason):
        counter["value"] += 1
        backup_file = tmp_path / f"backup_{counter['value']}.json.gz"
        content = f"backup-{counter['value']}".encode()
        backup_file.write_bytes(content)
        return (
            backup_file,
            {
                "filename": backup_file.name,
                "size_bytes": backup_file.stat().st_size,
                "created_at": int(backup_file.stat().st_mtime),
                "reason": reason,
                "remote_uploaded": False,
                "remote_key": None,
                "remote_error": None,
            },
            content,
        )

    monkeypatch.setattr("gateway.services.backup.backup_dir", lambda: tmp_path)
    monkeypatch.setattr("gateway.services.backup.create_local_backup_file", fake_create_local_backup_file)

    execute_backup_plan(plan, reason="one")
    execute_backup_plan(plan, reason="two")
    execute_backup_plan(plan, reason="three")

    filenames = list(plan.file_records.order_by("filename").values_list("filename", flat=True))
    assert filenames == ["backup_2.json.gz", "backup_3.json.gz"]
    assert not (tmp_path / "backup_1.json.gz").exists()
    assert (tmp_path / "backup_2.json.gz").exists()
    assert (tmp_path / "backup_3.json.gz").exists()


def test_retention_deletes_r2_objects(transactional_db, tmp_path, monkeypatch):
    plan = BackupPlan.objects.create(
        name="R2 retention",
        target="r2",
        mode="manual",
        frequency="manual",
        retention_count=1,
        r2_account_id="account123",
        r2_bucket="soloapi-backups",
        r2_access_key_id="access123",
        r2_secret_access_key="secret123",
        r2_endpoint_url="https://account123.r2.cloudflarestorage.com",
        r2_prefix="soloapi-backups",
    )
    counter = {"value": 0}
    calls = []

    def fake_create_local_backup_file(reason):
        counter["value"] += 1
        backup_file = tmp_path / f"backup_{counter['value']}.json.gz"
        content = f"backup-{counter['value']}".encode()
        backup_file.write_bytes(content)
        return (
            backup_file,
            {
                "filename": backup_file.name,
                "size_bytes": backup_file.stat().st_size,
                "created_at": int(backup_file.stat().st_mtime),
                "reason": reason,
                "remote_uploaded": False,
                "remote_key": None,
                "remote_error": None,
            },
            content,
        )

    def fake_r2_request(config, method, key, **kwargs):
        calls.append((method, key))

    monkeypatch.setattr("gateway.services.backup.backup_dir", lambda: tmp_path)
    monkeypatch.setattr("gateway.services.backup.create_local_backup_file", fake_create_local_backup_file)
    monkeypatch.setattr("gateway.services.backup.r2_request", fake_r2_request)

    execute_backup_plan(plan, reason="one")
    execute_backup_plan(plan, reason="two")

    assert ("DELETE", "soloapi-backups/backup_1.json.gz") in calls
    assert list(plan.file_records.values_list("filename", flat=True)) == ["backup_2.json.gz"]
    assert not (tmp_path / "backup_1.json.gz").exists()
    assert (tmp_path / "backup_2.json.gz").exists()
