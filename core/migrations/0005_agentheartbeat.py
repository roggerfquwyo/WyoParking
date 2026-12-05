from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('core', '0004_processing_permissions')]
    operations = [
        migrations.CreateModel(
            name='AgentHeartbeat',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token_hash', models.CharField(max_length=64)),
                ('last_seen', models.DateTimeField()),
                ('credential', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.agentcredential')),
                ('organization', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='agent_heartbeats', to='core.user')),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('organization', 'credential'), name='unique_org_agent_heartbeat')]},
        ),
    ]
