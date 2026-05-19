from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.contrib.auth import login, logout
from django.views.decorators.http import require_POST
from django.contrib import messages

from gateway.models import User
from gateway.forms import LoginForm, SetupAdminForm


def setup_status(request):
    needs_setup = not User.objects.filter(role="admin").exists()
    return JsonResponse({"needs_setup": needs_setup})


def login_view(request):
    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            from django.utils import timezone
            user.last_login_at = timezone.now()
            user.save(update_fields=["last_login_at"])
            next_url = request.GET.get("next")
            if next_url:
                return redirect(next_url)
            if user.role == "admin":
                return redirect("gateway:dashboard")
            return redirect("gateway:user_keys")
    else:
        form = LoginForm(request)

    needs_setup = not User.objects.filter(role="admin").exists()

    if needs_setup and request.method == "POST":
        setup_form = SetupAdminForm(request.POST)
        if setup_form.is_valid():
            user = setup_form.save()
            login(request, user)
            messages.success(request, "Admin account created successfully!")
            return redirect("gateway:dashboard")
    else:
        setup_form = SetupAdminForm() if needs_setup else None

    return render(request, "auth/login.html", {
        "form": form,
        "setup_form": setup_form,
        "needs_setup": needs_setup,
    })


def logout_view(request):
    logout(request)
    return redirect("gateway:login")
