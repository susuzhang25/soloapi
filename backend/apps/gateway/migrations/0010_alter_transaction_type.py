from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("gateway", "0009_requestlog_quota_counts"),
    ]

    operations = [
        migrations.AlterField(
            model_name="transaction",
            name="type",
            field=models.CharField(
                choices=[
                    ("recharge", "Recharge"),
                    ("admin_grant", "Admin Grant"),
                    ("system_reward", "System Reward"),
                    ("usage_deduction", "Usage Deduction"),
                    ("credit_recharge", "Credit Recharge"),
                    ("credit_grant", "Credit Grant"),
                    ("credit_reward", "Credit Reward"),
                    ("credit_consume", "Credit Consume"),
                    ("credit_refund", "Credit Refund"),
                    ("admin_adjustment", "Admin Adjustment"),
                ],
                max_length=20,
            ),
        ),
    ]
