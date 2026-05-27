import uuid

from django.db import migrations, models

BUILTIN_TEMPLATES = [
    {
        "name": "OpenAI",
        "slug": "openai",
        "description": "Official OpenAI API — GPT-4o, o-series models",
        "provider_type": "openai",
        "app_type": "generic",
        "category": "official",
        "openai_url": "https://api.openai.com",
        "api_key_header": "Authorization",
        "default_model": "gpt-4o",
        "supported_models": ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1", "o1-mini", "o3-mini", "o4-mini"],
        "website_url": "https://platform.openai.com",
        "sort_index": 10,
    },
    {
        "name": "Anthropic",
        "slug": "anthropic",
        "description": "Official Anthropic API — Claude models",
        "provider_type": "anthropic",
        "app_type": "claude",
        "category": "official",
        "anthropic_url": "https://api.anthropic.com",
        "api_key_header": "x-api-key",
        "default_model": "claude-sonnet-4-5",
        "supported_models": [
            "claude-opus-4-5",
            "claude-sonnet-4-5",
            "claude-haiku-3-5",
            "claude-3-7-sonnet-20250219",
            "claude-3-5-sonnet-20241022",
        ],
        "website_url": "https://console.anthropic.com",
        "sort_index": 20,
    },
    {
        "name": "Google Gemini",
        "slug": "gemini",
        "description": "Official Google Gemini API",
        "provider_type": "gemini",
        "app_type": "gemini",
        "category": "official",
        "base_url": "https://generativelanguage.googleapis.com",
        "api_key_header": "Authorization",
        "default_model": "gemini-2.0-flash",
        "supported_models": [
            "gemini-2.5-pro",
            "gemini-2.5-flash",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
            "gemini-1.5-pro",
            "gemini-1.5-flash",
        ],
        "website_url": "https://ai.google.dev",
        "sort_index": 30,
    },
    {
        "name": "DeepSeek",
        "slug": "deepseek",
        "description": "Official DeepSeek API — DeepSeek-V3 and R1 reasoning",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "official",
        "openai_url": "https://api.deepseek.com",
        "api_key_header": "Authorization",
        "default_model": "deepseek-chat",
        "supported_models": ["deepseek-chat", "deepseek-reasoner"],
        "website_url": "https://platform.deepseek.com",
        "sort_index": 40,
    },
    {
        "name": "Moonshot (Kimi)",
        "slug": "moonshot",
        "description": "Moonshot AI — Kimi long-context models",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "cn_official",
        "openai_url": "https://api.moonshot.cn",
        "api_key_header": "Authorization",
        "default_model": "moonshot-v1-8k",
        "supported_models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "website_url": "https://platform.moonshot.cn",
        "sort_index": 50,
    },
    {
        "name": "SiliconFlow",
        "slug": "siliconflow",
        "description": "SiliconFlow — open-source model hosting (DeepSeek, Qwen, etc.)",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "third_party",
        "openai_url": "https://api.siliconflow.cn",
        "api_key_header": "Authorization",
        "default_model": "deepseek-ai/DeepSeek-V3",
        "supported_models": [
            "deepseek-ai/DeepSeek-V3",
            "deepseek-ai/DeepSeek-R1",
            "Qwen/Qwen2.5-72B-Instruct",
            "Qwen/Qwen2.5-7B-Instruct",
            "meta-llama/Meta-Llama-3.1-70B-Instruct",
        ],
        "website_url": "https://siliconflow.cn",
        "sort_index": 60,
    },
    {
        "name": "Zhipu AI (GLM)",
        "slug": "zhipu",
        "description": "智谱 AI — GLM-4 series models",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "cn_official",
        "openai_url": "https://open.bigmodel.cn/api/paas/v4",
        "api_key_header": "Authorization",
        "default_model": "glm-4-plus",
        "supported_models": ["glm-4-plus", "glm-4-0520", "glm-4-flash", "glm-z1-plus"],
        "website_url": "https://open.bigmodel.cn",
        "sort_index": 70,
    },
    {
        "name": "Alibaba Qwen (DashScope)",
        "slug": "qwen",
        "description": "阿里云百炼 — Qwen series models via OpenAI-compatible endpoint",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "cn_official",
        "openai_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_header": "Authorization",
        "default_model": "qwen-max",
        "supported_models": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen-long", "qwq-32b"],
        "website_url": "https://bailian.console.aliyun.com",
        "sort_index": 80,
    },
    {
        "name": "MiniMax",
        "slug": "minimax",
        "description": "MiniMax — abab models",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "cn_official",
        "openai_url": "https://api.minimax.chat/v1",
        "api_key_header": "Authorization",
        "default_model": "MiniMax-Text-01",
        "supported_models": ["MiniMax-Text-01", "abab6.5s-chat", "abab5.5-chat"],
        "website_url": "https://platform.minimaxi.com",
        "sort_index": 90,
    },
    {
        "name": "OpenRouter",
        "slug": "openrouter",
        "description": "OpenRouter — unified gateway for 200+ models",
        "provider_type": "openai_compatible",
        "app_type": "generic",
        "category": "third_party",
        "openai_url": "https://openrouter.ai/api",
        "api_key_header": "Authorization",
        "default_model": "openai/gpt-4o",
        "supported_models": ["openai/gpt-4o", "anthropic/claude-3.5-sonnet", "google/gemini-2.0-flash"],
        "website_url": "https://openrouter.ai",
        "sort_index": 100,
    },
    {
        "name": "Azure OpenAI",
        "slug": "azure-openai",
        "description": "Azure OpenAI Service — fill in your deployment URL",
        "provider_type": "azure",
        "app_type": "generic",
        "category": "official",
        "base_url": "",
        "api_key_header": "api-key",
        "default_model": "gpt-4o",
        "supported_models": ["gpt-4o", "gpt-4o-mini", "o1", "o3-mini"],
        "website_url": "https://azure.microsoft.com/en-us/products/ai-services/openai-service",
        "sort_index": 110,
    },
]


def seed_builtin_templates(apps, schema_editor):
    ProviderTemplate = apps.get_model("gateway", "ProviderTemplate")
    for t in BUILTIN_TEMPLATES:
        slug = t["slug"]
        defaults = {k: v for k, v in t.items() if k != "slug"}
        defaults["is_builtin"] = True
        defaults.setdefault("base_url", "")
        defaults.setdefault("openai_url", "")
        defaults.setdefault("anthropic_url", "")
        defaults.setdefault("icon", "")
        obj, created = ProviderTemplate.objects.get_or_create(slug=slug, defaults=defaults)
        if not created and not obj.is_builtin:
            # Don't overwrite user-created templates with same slug
            pass


def remove_builtin_templates(apps, schema_editor):
    ProviderTemplate = apps.get_model("gateway", "ProviderTemplate")
    ProviderTemplate.objects.filter(is_builtin=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0002_provider_dual_url"),
    ]

    operations = [
        migrations.CreateModel(
            name="ProviderTemplate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=200)),
                ("slug", models.SlugField(blank=True, default="", unique=True)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "provider_type",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=30,
                        choices=[
                            ("openai", "OpenAI"),
                            ("openai_compatible", "OpenAI Compatible"),
                            ("anthropic", "Anthropic"),
                            ("gemini", "Gemini"),
                            ("azure", "Azure"),
                            ("custom", "Custom"),
                        ],
                    ),
                ),
                (
                    "app_type",
                    models.CharField(
                        default="generic",
                        max_length=20,
                        choices=[
                            ("claude", "Claude"),
                            ("codex", "Codex"),
                            ("gemini", "Gemini"),
                            ("generic", "Generic"),
                        ],
                    ),
                ),
                (
                    "category",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=20,
                        choices=[
                            ("official", "Official"),
                            ("third_party", "Third Party"),
                            ("cn_official", "CN Official"),
                            ("custom", "Custom"),
                        ],
                    ),
                ),
                ("base_url", models.URLField(blank=True, default="", max_length=500)),
                ("openai_url", models.URLField(blank=True, default="", max_length=500)),
                ("anthropic_url", models.URLField(blank=True, default="", max_length=500)),
                ("api_key_header", models.CharField(default="Authorization", max_length=100)),
                ("default_model", models.CharField(blank=True, default="", max_length=200)),
                ("supported_models", models.JSONField(blank=True, default=list)),
                ("website_url", models.URLField(blank=True, default="", max_length=500)),
                ("icon", models.CharField(blank=True, default="", max_length=100)),
                ("is_builtin", models.BooleanField(default=False)),
                ("sort_index", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "provider_templates",
                "ordering": ["sort_index", "name"],
            },
        ),
        migrations.RunPython(seed_builtin_templates, remove_builtin_templates),
    ]
