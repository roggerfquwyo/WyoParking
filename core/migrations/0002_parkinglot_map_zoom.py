from django.db import migrations, models
from django.core.validators import URLValidator

class Migration(migrations.Migration):
    dependencies = [('core', '0001_initial')]
    operations = [migrations.AlterField(model_name="parkinglot", name="camera_url", field=models.URLField(max_length=1000, blank=True, validators=[URLValidator(schemes=["http", "https"])], help_text="Camera stream URL; do not expose credentials publicly.")), migrations.AddField(model_name='parkinglot', name='map_zoom', field=models.FloatField(null=True, blank=True))]
