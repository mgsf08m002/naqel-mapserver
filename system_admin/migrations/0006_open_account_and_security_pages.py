from django.db import migrations, models

# Everyone manages their own account now, so these switches are gone from the code.
REMOVED = ("can_access_dashboard", "can_access_security", "can_access_account_information")


class Migration(migrations.Migration):

    dependencies = [
        ("system_admin", "0005_password_reset_and_change_event"),
    ]

    operations = [
        # The columns stay until a later release, with a default, because deploy.sh can put
        # the previous image back on top of this database.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="userprofile", name=name) for name in REMOVED
            ],
            database_operations=[
                migrations.RunSQL(
                    f"ALTER TABLE system_admin_userprofile ALTER COLUMN {name} SET DEFAULT false",
                    f"ALTER TABLE system_admin_userprofile ALTER COLUMN {name} DROP DEFAULT",
                )
                for name in REMOVED
            ],
        ),
        migrations.AlterField(
            model_name="passwordchangeevent",
            name="source",
            field=models.CharField(
                choices=[
                    ("admin_direct", "Admin direct change"),
                    ("forgot_request", "Forgot password request"),
                    ("self_security", "Self service (Security)"),
                    ("first_login", "Personal password at first sign-in"),
                ],
                max_length=32,
            ),
        ),
    ]
