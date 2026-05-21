from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("gateway", "0005_marketmodelprice"),
    ]

    operations = [
        migrations.DeleteModel(
            name="MarketModelPrice",
        ),
    ]
