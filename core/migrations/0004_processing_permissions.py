from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0003_alter_user_options_alter_user_managers_and_more')]
    operations = [
        migrations.AddField(model_name='user', name='processing_granted', field=models.BooleanField(default=False)),
        migrations.AddField(model_name='user', name='processing_accepted', field=models.BooleanField(default=False)),
    ]
