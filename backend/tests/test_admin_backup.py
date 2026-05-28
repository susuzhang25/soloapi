import json

from gateway.api.admin_backup import BACKUP_APP_LABELS, _fixture_table_names, _fixture_user_pks, _normalize_restore_data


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
