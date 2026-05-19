from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.db.models import Q

from gateway.models import User, Transaction
from gateway.forms import UserForm, BalanceAdjustForm


@login_required
def user_list(request):
    if request.user.role != "admin":
        return redirect("gateway:user_keys")

    users = User.objects.all()
    search = request.GET.get("search", "")
    if search:
        users = users.filter(Q(username__icontains=search) | Q(display_name__icontains=search) | Q(email__icontains=search))

    total = users.count()
    active = users.filter(status="active").count()
    admins = users.filter(role="admin").count()
    total_balance = sum(u.balance for u in users)

    if request.htmx:
        return render(request, "gateway/users/partials/table.html", {"users": users})

    return render(request, "gateway/users/list.html", {
        "users": users,
        "stats": {"total": total, "active": active, "admins": admins, "total_balance": total_balance},
        "search": search,
    })


@login_required
def user_create(request):
    if request.method == "POST":
        form = UserForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("gateway:user_list")
    else:
        form = UserForm()

    return render(request, "gateway/users/form.html", {"form": form, "user_obj": None})


@login_required
def user_edit(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = UserForm(request.POST, instance=user_obj)
        if form.is_valid():
            form.save()
            return redirect("gateway:user_list")
    else:
        form = UserForm(instance=user_obj)

    return render(request, "gateway/users/form.html", {"form": form, "user_obj": user_obj})


@login_required
@require_POST
def user_delete(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if user_obj == request.user:
        return HttpResponse("Cannot delete yourself", status=400)
    user_obj.delete()
    if request.htmx:
        return HttpResponse("", status=200)
    return redirect("gateway:user_list")


@login_required
@require_POST
def user_toggle_status(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if user_obj.status == "active":
        user_obj.status = "disabled"
    else:
        user_obj.status = "active"
    user_obj.save(update_fields=["status", "updated_at"])
    if request.htmx:
        return render(request, "gateway/users/partials/row.html", {"user_obj": user_obj})
    return redirect("gateway:user_list")


@login_required
def user_balance(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        form = BalanceAdjustForm(request.POST)
        if form.is_valid():
            amount = form.cleaned_data["amount"]
            description = form.cleaned_data["description"] or f"Admin balance adjustment: {amount}"
            from django.utils import timezone
            Transaction.objects.create(
                user=user_obj,
                type="admin_grant" if amount > 0 else "usage_deduction",
                amount=amount,
                balance_before=user_obj.balance,
                balance_after=user_obj.balance + amount,
                description=description,
                operator=request.user,
            )
            user_obj.balance += amount
            user_obj.save(update_fields=["balance", "updated_at"])
            return redirect("gateway:user_list")
    else:
        form = BalanceAdjustForm()

    return render(request, "gateway/users/balance.html", {"form": form, "user_obj": user_obj})


@login_required
def user_transactions(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    transactions = user_obj.transactions.all()[:100]
    if request.htmx:
        return render(request, "gateway/users/partials/transactions.html", {"transactions": transactions, "user_obj": user_obj})
    return render(request, "gateway/users/transactions.html", {"transactions": transactions, "user_obj": user_obj})


@login_required
@require_POST
def user_reset_password(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    new_password = request.POST.get("new_password", "")
    if new_password:
        user_obj.set_password(new_password)
        user_obj.save(update_fields=[])
        return HttpResponse("Password reset", status=200)
    return HttpResponse("Password required", status=400)
