import re

from django.db import migrations, models


def normalize_existing_emails(apps, schema_editor):
    User = apps.get_model("users", "User")
    seen = set()
    for user in User.objects.order_by("created_at", "id"):
        raw_email = (user.email or "").strip().lower()
        if raw_email and raw_email not in seen:
            user.email = raw_email
            seen.add(raw_email)
            user.save(update_fields=["email"])
            continue

        base = re.sub(r"[^a-z0-9._+-]+", "-", (user.username or str(user.id)).strip().lower()).strip("-")
        if not base:
            base = str(user.id)
        candidate = f"{base}@soloapi.local"
        if candidate in seen:
            candidate = f"{base}-{str(user.id).replace('-', '')[:8]}@soloapi.local"
        user.email = candidate[:254]
        seen.add(user.email)
        user.save(update_fields=["email"])


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(normalize_existing_emails, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(max_length=254, unique=True, verbose_name="email address"),
        ),
    ]
