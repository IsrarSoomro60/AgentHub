from django.db import migrations

PLANS = [
    ("free", "Free", {"agents": 2, "messages_per_month": 500, "voice_minutes": 10, "websites": 1}, 0),
    ("pro", "Pro", {"agents": 10, "messages_per_month": 10000, "voice_minutes": 300, "websites": 5}, 49),
    ("business", "Business", {"agents": 50, "messages_per_month": 100000, "voice_minutes": 3000, "websites": 25}, 199),
]


def seed(apps, schema_editor):
    Plan = apps.get_model("accounts", "Plan")
    for code, name, limits, price in PLANS:
        Plan.objects.get_or_create(code=code, defaults={"name": name, "limits": limits, "price_monthly": price})


def unseed(apps, schema_editor):
    apps.get_model("accounts", "Plan").objects.filter(code__in=[p[0] for p in PLANS]).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
