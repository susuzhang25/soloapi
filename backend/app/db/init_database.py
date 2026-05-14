"""
API Gateway Database Initialization Script
基于 CC Switch 设计，适配 API 网关需求
"""

import sqlite3
import json
import hashlib
import secrets
from datetime import datetime
from pathlib import Path


def init_database(db_path: str = "api_gateway.db"):
    """初始化数据库"""

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 启用外键约束
    cursor.execute("PRAGMA foreign_keys = ON")

    # 读取并执行 SQL 文件
    with open('api_gateway_schema.sql', 'r', encoding='utf-8') as f:
        cursor.executescript(f.read())

    conn.commit()
    print(f"[OK] Database initialized: {db_path}")
    return conn


def add_sample_providers(conn: sqlite3.Connection):
    """添加示例供应商"""

    providers = [
        {
            "id": "openai-official",
            "name": "OpenAI Official",
            "provider_type": "openai",
            "app_type": "generic",
            "category": "official",
            "website_url": "https://platform.openai.com",
            "base_url": "https://api.openai.com/v1",
            "supported_models": json.dumps(["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"]),
            "priority": 0,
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
            "category": "official",
            "website_url": "https://www.anthropic.com",
            "base_url": "https://api.anthropic.com",
            "supported_models": json.dumps(["claude-opus-4", "claude-sonnet-4", "claude-haiku-4"]),
            "priority": 1,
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
            "category": "official",
            "website_url": "https://azure.microsoft.com",
            "base_url": "https://{resource_name}.openai.azure.com",
            "supported_models": json.dumps(["gpt-4o", "gpt-4", "gpt-35-turbo"]),
            "priority": 2,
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
            "name": "阿里云百炼 (Qwen)",
            "provider_type": "openai_compatible",
            "app_type": "generic",
            "category": "cn_official",
            "website_url": "https://bailian.console.aliyun.com",
            "base_url": "https://dashscope.aliyuncs.com/apps/anthropic",
            "supported_models": json.dumps(["qwen3.6-plus", "qwen-max", "qwen-turbo"]),
            "priority": 10,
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
            "name": "智谱 AI",
            "provider_type": "anthropic_compatible",
            "app_type": "claude",
            "category": "cn_official",
            "website_url": "https://open.bigmodel.cn",
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "supported_models": json.dumps(["glm-4", "glm-4-plus", "glm-3-turbo"]),
            "priority": 11,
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
                id, name, provider_type, app_type, category, website_url, base_url,
                supported_models, priority, is_current, in_failover_queue,
                cost_multiplier, config, created_at
            ) VALUES (
                :id, :name, :provider_type, :app_type, :category, :website_url, :base_url,
                :supported_models, :priority, :is_current, :in_failover_queue,
                :cost_multiplier, :config, strftime('%s', 'now')
            )
        ''', p)

    conn.commit()
    print(f"[OK] Added {len(providers)} sample providers")


def add_sample_model_pricing(conn: sqlite3.Connection):
    """添加示例模型定价"""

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
    """添加示例端点"""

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
    """添加示例 API Keys (仅示例，不包含真实 key)"""

    # 这里只是示例，实际使用时应该从配置文件读取
    cursor = conn.cursor()

    # 添加占位记录，实际使用时应该加密存储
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
    """验证数据库结构"""

    cursor = conn.cursor()

    print("Database verification:")
    print("-" * 60)

    # 检查表
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [row[0] for row in cursor.fetchall()]
    print(f"Tables: {len(tables)}")
    for table in sorted(tables):
        if not table.startswith('sqlite_'):
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]
            print(f"  - {table}: {count} records")

    # 检查外键
    cursor.execute('''
        SELECT name, sql FROM sqlite_master
        WHERE type='table' AND sql LIKE '%FOREIGN KEY%'
    ''')
    fk_tables = cursor.fetchall()
    print(f"\nForeign key tables: {len(fk_tables)}")

    # 检查索引
    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = [row[0] for row in cursor.fetchall()]
    print(f"Indexes: {len(indexes)}")

    print("-" * 60)


def export_schema_info(conn: sqlite3.Connection):
    """导出数据库结构信息"""

    cursor = conn.cursor()
    schema_info = {
        "tables": [],
        "indexes": [],
        "foreign_keys": []
    }

    # 获取所有表
    cursor.execute('''
        SELECT name, sql FROM sqlite_master
        WHERE type='table' AND name NOT LIKE 'sqlite_%'
    ''')
    for name, sql in cursor.fetchall():
        schema_info["tables"].append({
            "name": name,
            "sql": sql
        })

    # 获取所有索引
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

    # 保存为 JSON
    with open('api_gateway_schema.json', 'w', encoding='utf-8') as f:
        json.dump(schema_info, f, indent=2, ensure_ascii=False)

    print(f"[OK] Schema exported to: api_gateway_schema.json")


def main():
    """主函数"""
    db_path = "api_gateway.db"

    print("=" * 60)
    print("API Gateway Database Initialization")
    print("=" * 60)

    # 初始化数据库
    conn = init_database(db_path)

    # 添加示例数据
    add_sample_providers(conn)
    add_sample_model_pricing(conn)
    add_sample_endpoints(conn)
    add_sample_api_keys(conn)

    # 验证
    verify_database(conn)

    # 导出结构
    export_schema_info(conn)

    conn.close()

    print(f"\n[OK] Database initialization complete!")
    print(f"  文件: {db_path}")
    print(f"  大小: {Path(db_path).stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
