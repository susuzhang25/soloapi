from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0015_creditpackage_creditrechargeorder_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="userrequestquota",
            name="reference_type",
            field=models.CharField(blank=True, default="", max_length=50, verbose_name="关联类型"),
        ),
        migrations.AddField(
            model_name="userrequestquota",
            name="reference_id",
            field=models.CharField(blank=True, default="", max_length=100, verbose_name="关联ID"),
        ),
        migrations.AddIndex(
            model_name="transaction",
            index=models.Index(fields=["user", "created_at"], name="tx_user_created_idx"),
        ),
        migrations.AddIndex(
            model_name="requestlog",
            index=models.Index(fields=["user", "created_at"], name="rl_user_created_idx"),
        ),
        migrations.AddConstraint(
            model_name="userrequestquota",
            constraint=models.UniqueConstraint(
                fields=["reference_type", "reference_id"],
                condition=~Q(reference_type="") & ~Q(reference_id=""),
                name="uniq_quota_reference",
            ),
        ),
        migrations.AddConstraint(
            model_name="userrequestquota",
            constraint=models.CheckConstraint(condition=Q(total_count__gte=0), name="quota_total_count_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="userrequestquota",
            constraint=models.CheckConstraint(condition=Q(used_count__gte=0), name="quota_used_count_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="userrequestquota",
            constraint=models.CheckConstraint(condition=Q(remaining_count__gte=0), name="quota_remaining_count_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditpackage",
            constraint=models.CheckConstraint(condition=Q(price_amount__gte=0), name="credit_pkg_price_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditpackage",
            constraint=models.CheckConstraint(condition=Q(credit_amount__gte=0), name="credit_pkg_credit_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditpackage",
            constraint=models.CheckConstraint(condition=Q(request_count__gte=0), name="credit_pkg_request_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditpackage",
            constraint=models.CheckConstraint(
                condition=Q(valid_days__isnull=True) | Q(valid_days__gt=0),
                name="credit_pkg_valid_days_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="creditrechargeorder",
            constraint=models.CheckConstraint(condition=Q(price_amount__gte=0), name="recharge_order_price_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditrechargeorder",
            constraint=models.CheckConstraint(condition=Q(credit_amount__gte=0), name="recharge_order_credit_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditrechargeorder",
            constraint=models.CheckConstraint(condition=Q(request_count__gte=0), name="recharge_order_request_nonneg"),
        ),
        migrations.AddConstraint(
            model_name="creditrechargeorder",
            constraint=models.CheckConstraint(
                condition=Q(valid_days__isnull=True) | Q(valid_days__gt=0),
                name="recharge_order_valid_days_positive",
            ),
        ),
    ]
