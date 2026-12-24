from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("security", "0002_rename_security_us_user_id_7c2f0a_idx_security_us_user_id_0d9168_idx"),
    ]

    operations = [
        # Client addresses are no longer sent to an outside service to look up a city.
        # The columns stay until a later release so the previous image still runs on this database.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="usersession", name="location_label"),
                migrations.RemoveField(model_name="usersession", name="location_resolved_at"),
            ],
            database_operations=[
                migrations.RunSQL(
                    [
                        "ALTER TABLE security_usersession ALTER COLUMN location_label SET DEFAULT ''",
                        "UPDATE security_usersession SET location_label = '', location_resolved_at = NULL",
                    ],
                    "ALTER TABLE security_usersession ALTER COLUMN location_label DROP DEFAULT",
                ),
            ],
        ),
    ]
