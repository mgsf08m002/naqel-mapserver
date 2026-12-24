from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("layer_uploader", "0011_protect_work_history"),
    ]

    operations = [
        migrations.AddField(
            model_name="layer",
            name="skipped",
            field=models.JSONField(blank=True, default=dict, null=True),
        ),
    ]
