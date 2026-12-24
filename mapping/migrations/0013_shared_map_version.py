import django.contrib.gis.db.models as gis_models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mapping", "0012_protect_work_history"),
    ]

    operations = [
        migrations.CreateModel(
            name="MapDataVersion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("tiles_version", models.BigIntegerField()),
            ],
        ),
        # The columns already exist; RiyadhRoad is an unmanaged model.
        migrations.AddField(
            model_name="riyadhroad",
            name="name_en",
            field=gis_models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="riyadhroad",
            name="name_ar",
            field=gis_models.TextField(blank=True, null=True),
        ),
    ]
