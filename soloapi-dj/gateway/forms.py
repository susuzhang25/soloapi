import json
from decimal import Decimal

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import (
    User, Provider, ProviderKey, ModelMapping,
    ModelPricing, ApiKey, Transaction, ProviderTemplate,
)

# Shared Tailwind CSS class strings
_INPUT = "field"
_SELECT = "field"
_TEXTAREA = "field"
_CHECKBOX = "cb"


class LoginForm(AuthenticationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "Username"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT, "placeholder": "Password"}))


class SetupAdminForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT, "placeholder": "Password"}))
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT, "placeholder": "Confirm Password"}))

    class Meta:
        model = User
        fields = ["username", "display_name", "email"]
        widgets = {
            "username": forms.TextInput(attrs={"class": _INPUT}),
            "display_name": forms.TextInput(attrs={"class": _INPUT}),
            "email": forms.EmailInput(attrs={"class": _INPUT}),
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
        widget=forms.Textarea(attrs={"class": _TEXTAREA, "placeholder": "One model per line"}),
        help_text="One model name per line",
    )
    model_mappings_json = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": _TEXTAREA, "placeholder": '{"gpt-4o": "qwen-plus"}'}),
        help_text="JSON: platform_model -> provider_model",
    )
    config_json = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": _TEXTAREA}))
    headers_json = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": _TEXTAREA}))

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
            "name": forms.TextInput(attrs={"class": _INPUT}),
            "provider_type": forms.Select(attrs={"class": _SELECT}),
            "app_type": forms.Select(attrs={"class": _SELECT}),
            "category": forms.Select(attrs={"class": _SELECT}),
            "base_url": forms.URLInput(attrs={"class": _INPUT}),
            "openai_url": forms.URLInput(attrs={"class": _INPUT, "placeholder": "https://..."}),
            "anthropic_url": forms.URLInput(attrs={"class": _INPUT, "placeholder": "https://..."}),
            "api_key": forms.TextInput(attrs={"class": _INPUT}),
            "api_key_header": forms.TextInput(attrs={"class": _INPUT}),
            "default_model": forms.TextInput(attrs={"class": _INPUT}),
            "weight": forms.NumberInput(attrs={"class": _INPUT}),
            "cost_multiplier": forms.NumberInput(attrs={"class": _INPUT, "step": "0.0001"}),
            "limit_daily_usd": forms.NumberInput(attrs={"class": _INPUT, "step": "0.01"}),
            "limit_monthly_usd": forms.NumberInput(attrs={"class": _INPUT, "step": "0.01"}),
            "limit_requests_per_minute": forms.NumberInput(attrs={"class": _INPUT}),
            "limit_tokens_per_minute": forms.NumberInput(attrs={"class": _INPUT}),
            "is_enabled": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "in_failover_queue": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "notes": forms.Textarea(attrs={"class": _TEXTAREA}),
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
            "name": forms.TextInput(attrs={"class": _INPUT}),
            "api_key": forms.TextInput(attrs={"class": _INPUT, "placeholder": "sk-..."}),
            "weight": forms.NumberInput(attrs={"class": _INPUT}),
            "notes": forms.Textarea(attrs={"class": _TEXTAREA}),
        }


class ProviderTemplateForm(forms.ModelForm):
    supported_models_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": _TEXTAREA, "rows": "5", "placeholder": "One model per line"}),
    )

    class Meta:
        model = ProviderTemplate
        fields = [
            "name", "slug", "description", "provider_type", "app_type", "category",
            "base_url", "openai_url", "anthropic_url",
            "api_key_header", "default_model", "website_url", "sort_index",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT}),
            "slug": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. my-provider"}),
            "description": forms.Textarea(attrs={"class": _TEXTAREA, "rows": "2"}),
            "provider_type": forms.Select(attrs={"class": _SELECT}),
            "app_type": forms.Select(attrs={"class": _SELECT}),
            "category": forms.Select(attrs={"class": _SELECT}),
            "base_url": forms.URLInput(attrs={"class": _INPUT}),
            "openai_url": forms.URLInput(attrs={"class": _INPUT, "placeholder": "https://..."}),
            "anthropic_url": forms.URLInput(attrs={"class": _INPUT, "placeholder": "https://..."}),
            "api_key_header": forms.TextInput(attrs={"class": _INPUT}),
            "default_model": forms.TextInput(attrs={"class": _INPUT}),
            "website_url": forms.URLInput(attrs={"class": _INPUT}),
            "sort_index": forms.NumberInput(attrs={"class": _INPUT}),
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
            "platform_model": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. gpt-4o"}),
            "provider_model": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. qwen-plus"}),
            "is_active": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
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
            "display_name": forms.TextInput(attrs={"class": _INPUT}),
            "input_cost_per_million": forms.NumberInput(attrs={"class": _INPUT, "step": "0.000001"}),
            "output_cost_per_million": forms.NumberInput(attrs={"class": _INPUT, "step": "0.000001"}),
            "cache_read_cost_per_million": forms.NumberInput(attrs={"class": _INPUT, "step": "0.000001"}),
            "cache_creation_cost_per_million": forms.NumberInput(attrs={"class": _INPUT, "step": "0.000001"}),
            "context_length": forms.NumberInput(attrs={"class": _INPUT}),
            "max_output_tokens": forms.NumberInput(attrs={"class": _INPUT}),
            "supports_streaming": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "supports_vision": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "supports_function_calling": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "supports_json_mode": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
            "is_active": forms.CheckboxInput(attrs={"class": _CHECKBOX}),
        }


class ApiKeyForm(forms.ModelForm):
    class Meta:
        model = ApiKey
        fields = ["name", "daily_limit_usd", "tags"]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "My API Key"}),
            "daily_limit_usd": forms.NumberInput(attrs={"class": _INPUT, "step": "0.01"}),
            "tags": forms.TextInput(attrs={"class": _INPUT, "placeholder": "tag1, tag2"}),
        }


class UserForm(forms.ModelForm):
    password = forms.CharField(required=False, widget=forms.PasswordInput(attrs={"class": _INPUT, "placeholder": "Leave blank to keep current"}))

    class Meta:
        model = User
        fields = ["username", "display_name", "email", "role", "status", "notes"]
        widgets = {
            "username": forms.TextInput(attrs={"class": _INPUT}),
            "display_name": forms.TextInput(attrs={"class": _INPUT}),
            "email": forms.EmailInput(attrs={"class": _INPUT}),
            "role": forms.Select(attrs={"class": _SELECT}),
            "status": forms.Select(attrs={"class": _SELECT}),
            "notes": forms.Textarea(attrs={"class": _TEXTAREA}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["password"].required = False
            self.fields["password"].help_text = "Leave blank to keep current password"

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
        widget=forms.NumberInput(attrs={"class": _INPUT, "step": "0.01"}),
        help_text="Positive to add, negative to deduct",
    )
    description = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "Reason for adjustment"}),
    )


class ChangePasswordForm(forms.Form):
    old_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT}))
    new_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT}))
    confirm_password = forms.CharField(widget=forms.PasswordInput(attrs={"class": _INPUT}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("new_password") != cleaned.get("confirm_password"):
            raise forms.ValidationError("Passwords do not match")
        return cleaned
