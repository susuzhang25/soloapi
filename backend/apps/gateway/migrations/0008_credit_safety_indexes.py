from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0007_credit_billing"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="balance",
            field=models.DecimalField(
                decimal_places=6,
                default=Decimal("0"),
                help_text="Credit balance. Legacy field name kept for upgrade compatibility.",
                max_digits=16,
            ),
        ),
        migrations.AddIndex(
            model_name="userrequestquota",
            index=models.Index(
                fields=["user", "status", "remaining_count"],
                name="quota_user_status_rem_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="userrequestquota",
            index=models.Index(fields=["user", "expires_at"], name="quota_user_expires_idx"),
        ),
    ]
