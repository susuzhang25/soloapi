import json
from decimal import Decimal

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import (
    User, Provider, ProviderKey, ModelMapping,
    ModelPricing, ApiKey, Transaction, ProviderTemplate,
)

# DaisyUI + Tailwind CSS 样式常量 — 无边框，聚焦时底部高亮
_INPUT_CLASS = "input w-full focus:outline-none focus:bg-base-200/50 transition-all"
_SELECT_CLASS = "select w-full focus:outline-none focus:bg-base-200/50 transition-all"
_TEXTAREA_CLASS = "textarea w-full focus:outline-none focus:bg-base-200/50 transition-all min-h-[100px]"
_TEXTAREA_SMALL_CLASS = "textarea w-full focus:outline-none focus:bg-base-200/50 transition-all min-h-[60px]"
_CHECKBOX_CLASS = "checkbox checkbox-primary"
_NUMBER_CLASS = "input w-full focus:outline-none focus:bg-base-200/50 transition-all"
_URL_CLASS = "input w-full focus:outline-none focus:bg-base-200/50 transition-all font-mono text-sm"


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Enter your username"
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Enter your password"
        })
    )


class SetupAdminForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Create a secure password"
        })
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Confirm your password"
        })
    )

    class Meta:
        model = User
        fields = ["username", "display_name", "email"]
        widgets = {
            "username": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "admin"
            }),
            "display_name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "Administrator"
            }),
            "email": forms.EmailInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "admin@example.com"
            }),
        }

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("confirm_password")
        if password and confirm and password != confirm:
            raise forms.ValidationError("Passwords do not match")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        user.role = "admin"
        if commit:
            user.save()
        return user


class ProviderForm(forms.ModelForm):
    supported_models_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "class": _TEXTAREA_CLASS,
            "placeholder": "gpt-4o\nclaude-3-5-sonnet\ndeepseek-chat",
            "rows": "4"
        }),
        help_text="One model name per line. Used for model listing and validation.",
    )
    model_mappings_json = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "class": _TEXTAREA_CLASS + " font-mono text-sm",
            "placeholder": '{\n  "gpt-4o": "qwen-plus",\n  "claude-3": "deepseek-v3"\n}',
            "rows": "4"
        }),
        help_text="JSON mapping from platform model names to provider-specific names",
    )
    config_json = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "class": _TEXTAREA_CLASS + " font-mono text-sm",
            "placeholder": '{\n  "timeout": 30,\n  "retries": 3\n}',
            "rows": "4"
        }),
        help_text="Custom provider configuration in JSON format"
    )
    headers_json = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "class": _TEXTAREA_CLASS + " font-mono text-sm",
            "placeholder": '{\n  "X-Custom-Header": "value"\n}',
            "rows": "3"
        }),
        help_text="Extra HTTP headers to include in requests (JSON format)"
    )

    class Meta:
        model = Provider
        fields = [
            "name", "provider_type", "app_type", "category",
            "base_url", "openai_url", "anthropic_url",
            "api_key", "api_key_header", "default_model",
            "weight", "cost_multiplier",
            "limit_daily_usd", "limit_monthly_usd",
            "limit_requests_per_minute", "limit_tokens_per_minute",
            "is_enabled", "in_failover_queue", "notes",
        ]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., OpenAI Production"
            }),
            "provider_type": forms.Select(attrs={"class": _SELECT_CLASS}),
            "app_type": forms.Select(attrs={"class": _SELECT_CLASS}),
            "category": forms.Select(attrs={"class": _SELECT_CLASS}),
            "base_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.openai.com/v1"
            }),
            "openai_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.openai.com/v1/chat/completions"
            }),
            "anthropic_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.anthropic.com/v1/messages"
            }),
            "api_key": forms.TextInput(attrs={
                "class": _INPUT_CLASS + " font-mono",
                "placeholder": "sk-..."
            }),
            "api_key_header": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "Authorization"
            }),
            "default_model": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., gpt-4o"
            }),
            "weight": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "100"
            }),
            "cost_multiplier": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.0001",
                "placeholder": "1.0"
            }),
            "limit_daily_usd": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.01",
                "placeholder": "Unlimited"
            }),
            "limit_monthly_usd": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.01",
                "placeholder": "Unlimited"
            }),
            "limit_requests_per_minute": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "Unlimited"
            }),
            "limit_tokens_per_minute": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "Unlimited"
            }),
            "is_enabled": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "in_failover_queue": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "notes": forms.Textarea(attrs={
                "class": _TEXTAREA_SMALL_CLASS,
                "placeholder": "Optional notes about this provider...",
                "rows": "3"
            }),
        }
        help_texts = {
            "weight": "Higher weight = more traffic. Default: 100",
            "cost_multiplier": "Multiplier applied to all costs from this provider",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.supported_models:
                self.fields["supported_models_text"].initial = "\n".join(self.instance.supported_models)
            if self.instance.config:
                self.fields["config_json"].initial = json.dumps(self.instance.config, indent=2)
            if self.instance.headers:
                self.fields["headers_json"].initial = json.dumps(self.instance.headers, indent=2)

    def save(self, commit=True):
        provider = super().save(commit=False)
        models_text = self.cleaned_data.get("supported_models_text", "")
        if models_text:
            provider.supported_models = [m.strip() for m in models_text.split("\n") if m.strip()]
        else:
            provider.supported_models = []
        config_text = self.cleaned_data.get("config_json", "")
        if config_text:
            try:
                provider.config = json.loads(config_text)
            except json.JSONDecodeError:
                pass
        headers_text = self.cleaned_data.get("headers_json", "")
        if headers_text:
            try:
                provider.headers = json.loads(headers_text)
            except json.JSONDecodeError:
                pass
        if commit:
            provider.save()
        return provider


class ProviderKeyForm(forms.ModelForm):
    class Meta:
        model = ProviderKey
        fields = ["name", "api_key", "weight", "notes"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., Primary Key"
            }),
            "api_key": forms.TextInput(attrs={
                "class": _INPUT_CLASS + " font-mono",
                "placeholder": "sk-..."
            }),
            "weight": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "100"
            }),
            "notes": forms.Textarea(attrs={
                "class": _TEXTAREA_SMALL_CLASS,
                "placeholder": "Optional notes...",
                "rows": "2"
            }),
        }


class ProviderTemplateForm(forms.ModelForm):
    supported_models_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            "class": _TEXTAREA_CLASS,
            "placeholder": "gpt-4o\nclaude-3-5-sonnet",
            "rows": "4"
        }),
        help_text="One model name per line"
    )

    class Meta:
        model = ProviderTemplate
        fields = [
            "name", "slug", "description", "provider_type", "app_type", "category",
            "base_url", "openai_url", "anthropic_url",
            "api_key_header", "default_model", "website_url", "sort_index",
        ]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., OpenAI"
            }),
            "slug": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., openai"
            }),
            "description": forms.Textarea(attrs={
                "class": _TEXTAREA_SMALL_CLASS,
                "placeholder": "Brief description of this provider...",
                "rows": "2"
            }),
            "provider_type": forms.Select(attrs={"class": _SELECT_CLASS}),
            "app_type": forms.Select(attrs={"class": _SELECT_CLASS}),
            "category": forms.Select(attrs={"class": _SELECT_CLASS}),
            "base_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.openai.com/v1"
            }),
            "openai_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.openai.com/v1/chat/completions"
            }),
            "anthropic_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://api.anthropic.com/v1/messages"
            }),
            "api_key_header": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "Authorization"
            }),
            "default_model": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., gpt-4o"
            }),
            "website_url": forms.URLInput(attrs={
                "class": _URL_CLASS,
                "placeholder": "https://openai.com"
            }),
            "sort_index": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "0"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            if self.instance.supported_models:
                self.fields["supported_models_text"].initial = "\n".join(self.instance.supported_models)

    def save(self, commit=True):
        tmpl = super().save(commit=False)
        models_text = self.cleaned_data.get("supported_models_text", "")
        tmpl.supported_models = [m.strip() for m in models_text.split("\n") if m.strip()] if models_text else []
        if commit:
            tmpl.save()
        return tmpl


class ModelMappingForm(forms.ModelForm):
    class Meta:
        model = ModelMapping
        fields = ["platform_model", "provider_model", "is_active"]
        widgets = {
            "platform_model": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., gpt-4o"
            }),
            "provider_model": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., qwen-plus"
            }),
            "is_active": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
        }


class ModelPricingForm(forms.ModelForm):
    class Meta:
        model = ModelPricing
        fields = [
            "display_name", "input_cost_per_million", "output_cost_per_million",
            "cache_read_cost_per_million", "cache_creation_cost_per_million",
            "context_length", "max_output_tokens",
            "supports_streaming", "supports_vision", "supports_function_calling", "supports_json_mode",
            "is_active",
        ]
        widgets = {
            "display_name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "e.g., GPT-4 Turbo"
            }),
            "input_cost_per_million": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.000001",
                "placeholder": "10.00"
            }),
            "output_cost_per_million": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.000001",
                "placeholder": "30.00"
            }),
            "cache_read_cost_per_million": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.000001",
                "placeholder": "0.00"
            }),
            "cache_creation_cost_per_million": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.000001",
                "placeholder": "0.00"
            }),
            "context_length": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "128000"
            }),
            "max_output_tokens": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "placeholder": "4096"
            }),
            "supports_streaming": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "supports_vision": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "supports_function_calling": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "supports_json_mode": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
            "is_active": forms.CheckboxInput(attrs={"class": _CHECKBOX_CLASS}),
        }


class ApiKeyForm(forms.ModelForm):
    class Meta:
        model = ApiKey
        fields = ["name", "daily_limit_usd", "tags"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "My API Key"
            }),
            "daily_limit_usd": forms.NumberInput(attrs={
                "class": _NUMBER_CLASS,
                "step": "0.01",
                "placeholder": "Unlimited"
            }),
            "tags": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "production, app-v1"
            }),
        }


class UserForm(forms.ModelForm):
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Leave blank to keep current password"
        }),
        help_text="Leave blank to keep current password"
    )

    class Meta:
        model = User
        fields = ["username", "display_name", "email", "role", "status", "notes"]
        widgets = {
            "username": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "username"
            }),
            "display_name": forms.TextInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "Full Name"
            }),
            "email": forms.EmailInput(attrs={
                "class": _INPUT_CLASS,
                "placeholder": "user@example.com"
            }),
            "role": forms.Select(attrs={"class": _SELECT_CLASS}),
            "status": forms.Select(attrs={"class": _SELECT_CLASS}),
            "notes": forms.Textarea(attrs={
                "class": _TEXTAREA_SMALL_CLASS,
                "placeholder": "Optional notes...",
                "rows": "3"
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["password"].required = False

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password")
        if password:
            user.set_password(password)
        if commit:
            user.save()
        return user


class BalanceAdjustForm(forms.Form):
    amount = forms.DecimalField(
        max_digits=12, decimal_places=4,
        widget=forms.NumberInput(attrs={
            "class": _NUMBER_CLASS,
            "step": "0.01",
            "placeholder": "0.00"
        }),
        help_text="Positive to add, negative to deduct"
    )
    description = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Reason for adjustment"
        })
    )


class ChangePasswordForm(forms.Form):
    old_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Current password"
        })
    )
    new_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "New password"
        })
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            "class": _INPUT_CLASS,
            "placeholder": "Confirm new password"
        })
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("new_password") != cleaned.get("confirm_password"):
            raise forms.ValidationError("Passwords do not match")
        return cleaned
