from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.db.models import Q

from gateway.models import Provider, ProviderKey, ModelMapping, ModelPricing, ProviderHealth, ProviderTemplate
from gateway.forms import ProviderForm, ProviderKeyForm, ModelMappingForm, ProviderTemplateForm


def _sync_model_artifacts(provider, supported_models, custom_mappings=None):
    """Auto-create ModelMapping + ModelPricing for supported_models.

    Mirrors FastAPI's _sync_model_artifacts.  Existing rows are left untouched.
    Returns (created_mappings, created_pricings) lists of model_id strings.
    """
    mappings_to_create = {}
    if custom_mappings:
        for platform_model, provider_model in custom_mappings.items():
            mappings_to_create[platform_model.lower().strip()] = provider_model.strip()
    for m in (supported_models or []):
        platform = m.lower().strip()
        if platform and platform not in mappings_to_create:
            mappings_to_create[platform] = m.strip()

    created_mappings = []
    created_pricings = []

    for platform_model, provider_model in mappings_to_create.items():
        _, created = ModelMapping.objects.get_or_create(
            platform_model=platform_model,
            provider=provider,
            defaults={"provider_model": provider_model, "is_active": True,
                      "notes": f"Auto-created from provider {provider.name}"},
        )
        if created:
            created_mappings.append(platform_model)

        _, pricing_created = ModelPricing.objects.get_or_create(
            model_id=platform_model,
            defaults={"display_name": provider_model, "is_active": True},
        )
        if pricing_created:
            created_pricings.append(platform_model)

    return created_mappings, created_pricings


@login_required
def provider_list(request, tab="providers"):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    # Tab can also come from GET param for HTMX filter updates
    active_tab = request.GET.get("tab", tab)

    providers = Provider.objects.all()
    search = request.GET.get("search", "")
    if search:
        providers = providers.filter(Q(name__icontains=search) | Q(provider_type__icontains=search))
    enabled_filter = request.GET.get("enabled", "")
    if enabled_filter == "true":
        providers = providers.filter(is_enabled=True)
    elif enabled_filter == "false":
        providers = providers.filter(is_enabled=False)

    providers = providers.select_related("health").prefetch_related("keys")

    total = providers.count()
    enabled = providers.filter(is_enabled=True).count()
    failover = providers.filter(in_failover_queue=True).count()
    official = providers.filter(category="official").count()

    if request.htmx and active_tab == "providers":
        return render(request, "gateway/providers/partials/table.html", {
            "providers": providers,
        })

    templates = ProviderTemplate.objects.all()

    return render(request, "gateway/providers/list.html", {
        "providers": providers,
        "templates": templates,
        "active_tab": active_tab,
        "stats": {"total": total, "enabled": enabled, "failover": failover, "official": official},
        "search": search,
        "enabled_filter": enabled_filter,
    })


@login_required
@require_POST
def provider_toggle(request, pk):
    provider = get_object_or_404(Provider, pk=pk)
    provider.is_enabled = not provider.is_enabled
    provider.save(update_fields=["is_enabled", "updated_at"])
    status_text = "enabled" if provider.is_enabled else "disabled"

    if request.htmx:
        return render(request, "gateway/providers/partials/row.html", {"provider": provider})

    return HttpResponse(f"Provider {status_text}", status=200)


@login_required
def provider_create(request):
    import json
    # Load template if provided
    template_obj = None
    template_id = request.GET.get("template") or request.POST.get("_template_id")
    if template_id:
        try:
            template_obj = ProviderTemplate.objects.get(pk=template_id)
        except (ProviderTemplate.DoesNotExist, Exception):
            pass

    if request.method == "POST":
        form = ProviderForm(request.POST)
        if form.is_valid():
            provider = form.save()
            custom_mappings = None
            mappings_json = request.POST.get("model_mappings_json", "")
            if mappings_json:
                try:
                    custom_mappings = json.loads(mappings_json)
                except (json.JSONDecodeError, AttributeError):
                    pass
            _sync_model_artifacts(provider, provider.supported_models, custom_mappings)
            return redirect("gateway:provider_list")
    else:
        initial = {}
        if template_obj:
            initial = {
                "name": template_obj.name,
                "provider_type": template_obj.provider_type,
                "app_type": template_obj.app_type,
                "category": template_obj.category,
                "base_url": template_obj.base_url,
                "openai_url": template_obj.openai_url,
                "anthropic_url": template_obj.anthropic_url,
                "api_key_header": template_obj.api_key_header,
                "default_model": template_obj.default_model,
            }
            # Pre-fill supported_models_text in form initial
            if template_obj.supported_models:
                initial["supported_models_text"] = "\n".join(template_obj.supported_models)
        form = ProviderForm(initial=initial)

    return render(request, "gateway/providers/form.html", {
        "form": form,
        "provider": None,
        "template_obj": template_obj,
    })


@login_required
def provider_edit(request, pk):
    provider = get_object_or_404(Provider, pk=pk)
    keys = provider.keys.all()  # type: ignore[attr-defined]
    mappings = provider.model_mappings.all()  # type: ignore[attr-defined]

    if request.method == "POST":
        old_models = set(provider.supported_models or [])
        form = ProviderForm(request.POST, instance=provider)
        if form.is_valid():
            provider = form.save()
            # Sync newly added models only
            new_models = set(provider.supported_models or [])
            added = list(new_models - old_models)
            if added:
                _sync_model_artifacts(provider, added)
            return redirect("gateway:provider_list")
    else:
        form = ProviderForm(instance=provider)

    key_form = ProviderKeyForm()
    mapping_form = ModelMappingForm()

    # Build mappings JSON for Alpine.js pre-population
    import json as _json
    existing_mappings = {}
    if mappings:
        for m in mappings:
            if m.platform_model != m.provider_model:
                existing_mappings[m.platform_model] = m.provider_model
    mappings_json_str = _json.dumps(existing_mappings) if existing_mappings else "{}"

    return render(request, "gateway/providers/form.html", {
        "form": form,
        "provider": provider,
        "keys": keys,
        "mappings": mappings,
        "mappings_json_str": mappings_json_str,
        "key_form": key_form,
        "mapping_form": mapping_form,
    })


@login_required
@require_POST
def provider_delete(request, pk):
    provider = get_object_or_404(Provider, pk=pk)
    provider.delete()
    if request.htmx:
        return HttpResponse("", status=200)
    return redirect("gateway:provider_list")


@login_required
def provider_key_reveal(request, provider_pk, key_pk):
    """Return plaintext API key as JSON (admin only)."""
    if request.user.role != "admin":
        return JsonResponse({"error": "Forbidden"}, status=403)
    key = get_object_or_404(ProviderKey, pk=key_pk, provider__pk=provider_pk)
    return JsonResponse({"api_key": key.api_key})


@login_required
async def provider_test(request, pk):
    """Test a provider connection with a minimal LLM call."""
    import time
    from asgiref.sync import sync_to_async
    from gateway.services.http_client import get_async_client

    if request.user.role != "admin":
        return JsonResponse({"error": "Forbidden"}, status=403)

    provider = await sync_to_async(get_object_or_404)(Provider, pk=pk)

    # Pick API key: try pool first, fall back to provider.api_key
    from gateway.services.key_pool import KeyPool
    pool_key = await sync_to_async(KeyPool.get_key)(str(provider.id))
    api_key_value = (pool_key.api_key if pool_key else None) or provider.api_key
    if not api_key_value:
        return JsonResponse({"success": False, "message": "No API key configured", "status_code": 0, "latency_ms": 0})

    base_url = (provider.base_url or "").rstrip("/")
    ptype = (provider.provider_type or "").lower()
    is_anthropic = ptype == "anthropic" or "anthropic" in base_url

    models_to_test = list(provider.supported_models or [])
    if not models_to_test and provider.default_model:
        models_to_test = [provider.default_model]
    if not models_to_test:
        return JsonResponse({"success": False, "message": "No model configured", "status_code": 0, "latency_ms": 0})
    test_model = models_to_test[0]

    start = time.time()
    try:
        if is_anthropic:
            url = f"{base_url}/v1/messages" if "/v1/messages" not in base_url else base_url
            headers = {"x-api-key": api_key_value, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            payload = {"model": test_model, "max_tokens": 16, "messages": [{"role": "user", "content": "Hi"}]}
            protocol = "anthropic"
        else:
            url = f"{base_url}/v1/chat/completions" if "/v1/chat/completions" not in base_url else base_url
            key_header = provider.api_key_header or "Authorization"
            key_val = f"Bearer {api_key_value}" if key_header.lower() == "authorization" else api_key_value
            headers = {key_header: key_val, "content-type": "application/json"}
            payload = {"model": test_model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 16, "stream": False}
            protocol = "openai"

        client = get_async_client(protocol=protocol, timeout=30)
        resp = await client.post(url, json=payload, headers=headers)
        latency_ms = int((time.time() - start) * 1000)
        ok = resp.status_code < 400
        try:
            body = resp.json()
        except Exception:
            body = {}
        if ok:
            if is_anthropic:
                blocks = body.get("content", [])
                msg = blocks[0].get("text", "") if blocks else ""
            else:
                msg = body.get("choices", [{}])[0].get("message", {}).get("content", "")
        else:
            msg = body.get("error", {}).get("message") or resp.text[:200]
        return JsonResponse({"success": ok, "status_code": resp.status_code, "latency_ms": latency_ms, "model": test_model, "message": msg})
    except Exception as exc:
        latency_ms = int((time.time() - start) * 1000)
        return JsonResponse({"success": False, "status_code": 0, "latency_ms": latency_ms, "model": test_model, "message": str(exc)})


@login_required
@require_POST
def provider_key_add(request, provider_pk):
    provider = get_object_or_404(Provider, pk=provider_pk)
    form = ProviderKeyForm(request.POST)
    if form.is_valid():
        key = form.save(commit=False)
        key.provider = provider
        key.save()
    if request.htmx:
        keys = provider.keys.all()  # type: ignore[attr-defined]
        return render(request, "gateway/providers/partials/keys_table.html", {"keys": keys, "provider": provider})
    return redirect("gateway:provider_edit", pk=provider.pk)


@login_required
@require_POST
def provider_key_delete(request, provider_pk, key_pk):
    from gateway.models import ProviderKey
    key = get_object_or_404(ProviderKey, pk=key_pk)
    provider = key.provider
    key.delete()
    if request.htmx:
        keys = provider.keys.all()
        return render(request, "gateway/providers/partials/keys_table.html", {"keys": keys, "provider": provider})
    return redirect("gateway:provider_edit", pk=provider.pk)


@login_required
@require_POST
def provider_key_toggle(request, provider_pk, key_pk):
    from gateway.models import ProviderKey
    key = get_object_or_404(ProviderKey, pk=key_pk)
    key.is_active = not key.is_active
    key.save(update_fields=["is_active"])
    if request.htmx:
        keys = key.provider.keys.all()
        return render(request, "gateway/providers/partials/keys_table.html", {"keys": keys, "provider": key.provider})
    return redirect("gateway:provider_edit", pk=key.provider.pk)


# ── Provider Templates ────────────────────────────────────────────────────────

@login_required
def template_list(request):
    """Returns the templates partial for HTMX tab, or full page."""
    if request.user.role != "admin":
        return redirect("gateway:user_keys")
    templates = ProviderTemplate.objects.all()
    ctx = {"templates": templates}
    if request.htmx:
        return render(request, "gateway/providers/partials/templates_tab.html", ctx)
    # Full-page redirect to providers list with tab=templates
    return redirect("gateway:provider_list_tab", tab="templates")


@login_required
def template_create(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")
    if request.method == "POST":
        form = ProviderTemplateForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("gateway:provider_list_tab", tab="templates")
    else:
        form = ProviderTemplateForm()
    return render(request, "gateway/providers/template_form.html", {"form": form, "template_obj": None})


@login_required
def template_edit(request, pk):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")
    tmpl = get_object_or_404(ProviderTemplate, pk=pk)
    if request.method == "POST":
        form = ProviderTemplateForm(request.POST, instance=tmpl)
        if form.is_valid():
            form.save()
            return redirect("gateway:provider_list_tab", tab="templates")
    else:
        form = ProviderTemplateForm(instance=tmpl)
    return render(request, "gateway/providers/template_form.html", {"form": form, "template_obj": tmpl})


@login_required
@require_POST
def template_delete(request, pk):
    if request.user.role != "admin":
        return JsonResponse({"error": "Forbidden"}, status=403)
    tmpl = get_object_or_404(ProviderTemplate, pk=pk)
    if tmpl.is_builtin:
        return JsonResponse({"error": "Cannot delete built-in template"}, status=400)
    tmpl.delete()
    if request.htmx:
        return HttpResponse("", status=200)
    return redirect("gateway:provider_list_tab", tab="templates")


@login_required
@require_POST
def template_save_from_provider(request, provider_pk):
    """Save an existing provider's configuration as a new template."""
    import re
    if request.user.role != "admin":
        return JsonResponse({"error": "Forbidden"}, status=403)
    provider = get_object_or_404(Provider, pk=provider_pk)
    base_slug = re.sub(r"[^a-z0-9-]", "-", provider.name.lower()).strip("-")
    slug = base_slug
    counter = 1
    while ProviderTemplate.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1
    ProviderTemplate.objects.create(
        name=provider.name,
        slug=slug,
        description=f"Saved from provider '{provider.name}'",
        provider_type=provider.provider_type,
        app_type=provider.app_type,
        category=provider.category,
        base_url=provider.base_url,
        openai_url=provider.openai_url,
        anthropic_url=provider.anthropic_url,
        api_key_header=provider.api_key_header,
        default_model=provider.default_model,
        supported_models=list(provider.supported_models or []),
        website_url=provider.website_url,
        is_builtin=False,
    )
    if request.htmx:
        return HttpResponse(
            '<span class="text-emerald-600 text-xs font-medium">✓ Saved as template</span>',
            status=200,
        )
    return redirect("gateway:provider_list_tab", tab="templates")
