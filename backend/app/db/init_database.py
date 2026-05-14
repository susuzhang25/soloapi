"""Database initialization helpers."""

import sqlite3
import json
import hashlib
import secrets
from datetime import datetime
from pathlib import Path


def init_database(db_path: str = "api_gateway.db"):
    """init database helper."""

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Database initialization helpers.
    cursor.execute("PRAGMA foreign_keys = ON")

    # Database initialization helpers.
    with open('api_gateway_schema.sql', 'r', encoding='utf-8') as f:
        cursor.executescript(f.read())

    conn.commit()
    print(f"[OK] Database initialized: {db_path}")
    return conn


def add_sample_providers(conn: sqlite3.Connection):
    """add sample providers helper."""

    providers = [
        {
            "id": "openai-official",
            "name": "OpenAI Official",
            "provider_type": "openai",
            "app_type": "generic",
            "api_key_header": "Authorization",
            "category": "official",
            "website_url": "https://platform.openai.com",
            "base_url": "https://api.openai.com/v1",
            "supported_models": json.dumps(["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"]),
            "priority": 0,
            "is_enabled": 1,
            "is_current": 1,
            "in_failover_queue": 1,
            "cost_multiplier": "1.0",
            "config": json.dumps({
                "timeout": 60,
                "max_retries": 3,
                "supports_streaming": True,
                "rate_limit": {
                    "requests_per_minute": 60,
                    "tokens_per_minute": 150000
                }
            })
        },
        {
            "id": "anthropic-official",
            "name": "Anthropic Claude",
            "provider_type": "anthropic",
            "app_type": "claude",
            "api_key_header": "x-api-key",
            "category": "official",
            "website_url": "https://www.anthropic.com",
            "base_url": "https://api.anthropic.com",
            "supported_models": json.dumps(["claude-opus-4", "claude-sonnet-4", "claude-haiku-4"]),
            "priority": 1,
            "is_enabled": 1,
            "is_current": 0,
            "in_failover_queue": 1,
            "cost_multiplier": "1.0",
            "config": json.dumps({
                "timeout": 60,
                "max_retries": 3,
                "supports_streaming": True
            })
        },
        {
            "id": "azure-openai",
            "name": "Azure OpenAI",
            "provider_type": "azure",
            "app_type": "generic",
            "api_key_header": "api-key",
            "category": "official",
            "website_url": "https://azure.microsoft.com",
            "base_url": "https://{resource_name}.openai.azure.com",
            "supported_models": json.dumps(["gpt-4o", "gpt-4", "gpt-35-turbo"]),
            "priority": 2,
            "is_enabled": 1,
            "is_current": 0,
            "in_failover_queue": 1,
            "cost_multiplier": "1.1",
            "config": json.dumps({
                "api_version": "2024-02-15",
                "supports_streaming": True
            })
        },
        {
            "id": "aliyun-qwen",
            "name": "Alibaba Cloud Bailian (Qwen)",
            "provider_type": "openai_compatible",
            "app_type": "generic",
            "api_key_header": "Authorization",
            "category": "cn_official",
            "website_url": "https://bailian.console.aliyun.com",
            "base_url": "https://dashscope.aliyuncs.com/apps/anthropic",
            "supported_models": json.dumps(["qwen3.6-plus", "qwen-max", "qwen-turbo"]),
            "priority": 10,
            "is_enabled": 1,
            "is_current": 0,
            "in_failover_queue": 1,
            "cost_multiplier": "0.8",
            "config": json.dumps({
                "timeout": 60,
                "max_retries": 3,
                "supports_streaming": True,
                "region": "cn-beijing"
            })
        },
        {
            "id": "zhipu-ai",
            "name": "Zhipu AI",
            "provider_type": "anthropic_compatible",
            "app_type": "claude",
            "api_key_header": "Authorization",
            "category": "cn_official",
            "website_url": "https://open.bigmodel.cn",
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "supported_models": json.dumps(["glm-4", "glm-4-plus", "glm-3-turbo"]),
            "priority": 11,
            "is_enabled": 1,
            "is_current": 0,
            "in_failover_queue": 1,
            "cost_multiplier": "0.7",
            "config": json.dumps({
                "timeout": 60,
                "max_retries": 3,
                "supports_streaming": True
            })
        }
    ]

    cursor = conn.cursor()
    for p in providers:
        cursor.execute('''
            INSERT OR REPLACE INTO providers (
                id, name, provider_type, app_type, api_key_header, category, website_url, base_url,
                supported_models, priority, is_enabled, is_current, in_failover_queue,
                cost_multiplier, config, created_at
            ) VALUES (
                :id, :name, :provider_type, :app_type, :api_key_header, :category, :website_url, :base_url,
                :supported_models, :priority, :is_enabled, :is_current, :in_failover_queue,
                :cost_multiplier, :config, strftime('%s', 'now')
            )
        ''', p)

    conn.commit()
    print(f"[OK] Added {len(providers)} sample providers")


def add_sample_model_pricing(conn: sqlite3.Connection):
    """add sample model pricing helper."""

    pricing = [
        # OpenAI
        ("openai-official:gpt-4o", "openai-official", "gpt-4o", "GPT-4o", "5.00", "15.00"),
        ("openai-official:gpt-4o-mini", "openai-official", "gpt-4o-mini", "GPT-4o Mini", "0.15", "0.60"),
        ("openai-official:gpt-4-turbo", "openai-official", "gpt-4-turbo", "GPT-4 Turbo", "10.00", "30.00"),

        # Anthropic
        ("anthropic-official:claude-opus-4", "anthropic-official", "claude-opus-4", "Claude Opus 4", "15.00", "75.00"),
        ("anthropic-official:claude-sonnet-4", "anthropic-official", "claude-sonnet-4", "Claude Sonnet 4", "3.00", "15.00"),
        ("anthropic-official:claude-haiku-4", "anthropic-official", "claude-haiku-4", "Claude Haiku 4", "0.25", "1.25"),

        # Aliyun
        ("aliyun-qwen:qwen3.6-plus", "aliyun-qwen", "qwen3.6-plus", "Qwen 3.6 Plus", "0.50", "2.00"),
        ("aliyun-qwen:qwen-max", "aliyun-qwen", "qwen-max", "Qwen Max", "1.00", "4.00"),
    ]

    cursor = conn.cursor()
    for p in pricing:
        cursor.execute('''
            INSERT OR REPLACE INTO model_pricing (
                id, provider_id, model_id, display_name,
                input_cost_per_million, output_cost_per_million
            ) VALUES (?, ?, ?, ?, ?, ?)
        ''', p)

    conn.commit()
    print(f"[OK] Added {len(pricing)} model pricing records")


def add_sample_endpoints(conn: sqlite3.Connection):
    """add sample endpoints helper."""

    endpoints = [
        ("openai-official", "generic", "default", "https://api.openai.com/v1", 1),
        ("anthropic-official", "claude", "default", "https://api.anthropic.com", 1),
        ("aliyun-qwen", "claude", "beijing", "https://dashscope.aliyuncs.com/apps/anthropic", 1),
        ("aliyun-qwen", "generic", "beijing-v1", "https://dashscope.aliyuncs.com/v1", 1),
        ("zhipu-ai", "claude", "default", "https://open.bigmodel.cn/api/anthropic", 1),
    ]

    cursor = conn.cursor()
    for e in endpoints:
        cursor.execute('''
            INSERT INTO provider_endpoints (provider_id, app_type, name, url, is_enabled)
            VALUES (?, ?, ?, ?, ?)
        ''', e)

    conn.commit()
    print(f"[OK] Added {len(endpoints)} sample endpoints")


def add_sample_api_keys(conn: sqlite3.Connection):
    """add sample api keys helper."""

    # Database initialization helpers.
    cursor = conn.cursor()

    # Database initialization helpers.
    cursor.execute('''
        INSERT INTO api_keys (id, provider_id, name, key_hash, key_prefix, is_active)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        secrets.token_hex(16),
        "openai-official",
        "Production Key",
        hashlib.sha256(b"placeholder").hexdigest(),
        "sk-...",
        1
    ))

    conn.commit()
    print("[OK] API Key table initialized (add real keys via UI or API)")


def verify_database(conn: sqlite3.Connection):
    """verify database helper."""

    cursor = conn.cursor()

    print("Database verification:")
    print("-" * 60)

    # Database initialization helpers.
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [row[0] for row in cursor.fetchall()]
    print(f"Tables: {len(tables)}")
    for table in sorted(tables):
        if not table.startswith('sqlite_'):
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  - {table}: {count} records")

    # Database initialization helpers.
    cursor.execute('''
        SELECT name, sql FROM sqlite_master
        WHERE type='table' AND sql LIKE '%FOREIGN KEY%'
    ''')
    fk_tables = cursor.fetchall()
    print(f"\nForeign key tables: {len(fk_tables)}")

    # Database initialization helpers.
    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = [row[0] for row in cursor.fetchall()]
    print(f"Indexes: {len(indexes)}")

    print("-" * 60)


def export_schema_info(conn: sqlite3.Connection):
    """export schema info helper."""

    cursor = conn.cursor()
    schema_info = {
        "tables": [],
        "indexes": [],
        "foreign_keys": []
    }

    # Database initialization helpers.
    cursor.execute('''
        SELECT name, sql FROM sqlite_master
        WHERE type='table' AND name NOT LIKE 'sqlite_%'
    ''')
    for name, sql in cursor.fetchall():
        schema_info["tables"].append({
            "name": name,
            "sql": sql
        })

    # Database initialization helpers.
    cursor.execute('''
        SELECT name, tbl_name, sql FROM sqlite_master
        WHERE type='index'
    ''')
    for name, table, sql in cursor.fetchall():
        schema_info["indexes"].append({
            "name": name,
            "table": table,
            "sql": sql
        })

    # Database initialization helpers.
    with open('api_gateway_schema.json', 'w', encoding='utf-8') as f:
        json.dump(schema_info, f, indent=2, ensure_ascii=False)

    print(f"[OK] Schema exported to: api_gateway_schema.json")


def backup_database(db_path: str = "api_gateway.db", backup_dir: str = "backup"):
    """Backup the database to the specified directory."""
    backup_path = Path(backup_dir) / f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    backup_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    with open(backup_path, 'wb') as f:
        for line in conn.iterdump():
            f.write(f"{line}\n".encode('utf-8'))

    print(f"[OK] Database backup created: {backup_path}")
    return str(backup_path)


def main():
    """main helper."""
    db_path = "api_gateway.db"

    print("=" * 60)
    print("API Gateway Database Initialization")
    print("=" * 60)

    # Database initialization helpers.
    conn = init_database(db_path)

    # Database initialization helpers.
    add_sample_providers(conn)
    add_sample_model_pricing(conn)
    add_sample_endpoints(conn)
    add_sample_api_keys(conn)

    # Database initialization helpers.
    verify_database(conn)

    # Database initialization helpers.
    export_schema_info(conn)

    # Database initialization helpers.
    backup_database(db_path)

    conn.close()

    print(f"\n[OK] Database initialization complete!")
    print(f"  File: {db_path}")
    print(f"  Size: {Path(db_path).stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
