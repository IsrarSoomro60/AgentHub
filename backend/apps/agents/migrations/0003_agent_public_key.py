from django.db import migrations, models

from apps.agents.models import generate_public_key


def fill_public_keys(apps, schema_editor):
    """Agents created before this migration each get their own key (a plain default would give them all the same one)."""
    Agent = apps.get_model("agents", "Agent")
    for agent in Agent.objects.filter(public_key__isnull=True).iterator():
        agent.public_key = generate_public_key()
        agent.save(update_fields=["public_key"])


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0002_agent_max_tokens_alter_agent_llm_provider_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="agent",
            name="public_key",
            field=models.CharField(editable=False, max_length=40, null=True),
        ),
        migrations.RunPython(fill_public_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="agent",
            name="public_key",
            field=models.CharField(default=generate_public_key, editable=False, max_length=40, unique=True),
        ),
    ]
