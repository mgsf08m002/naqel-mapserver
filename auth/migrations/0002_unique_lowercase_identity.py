"""Make every username the user's lowercase email, and let the database keep it unique."""

from collections import defaultdict

from django.db import migrations


def normalize_users(apps, schema_editor):
    User = apps.get_model("auth", "User")
    owners = defaultdict(list)
    changes = []
    for user in User.objects.order_by("pk"):
        email = user.email.strip().lower()
        username = email or user.username.strip().lower()
        owners[username].append(user.pk)
        if (user.email, user.username) != (email, username):
            user.email, user.username = email, username
            changes.append(user)

    clashes = sorted(ids for ids in owners.values() if len(ids) > 1)
    if clashes:
        # Which account to keep is a human decision, so stop before changing anything.
        raise RuntimeError(
            "Some users share one email address once letter case is ignored. Change the email of "
            f"the extra accounts, then run migrate again. User ids per address: {clashes}"
        )
    for user in changes:
        user.save(update_fields=["email", "username"])


class Migration(migrations.Migration):

    dependencies = [
        ("custom_auth", "0001_auththrottle"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(normalize_users, migrations.RunPython.noop),
        migrations.RunSQL(
            sql=[
                "CREATE UNIQUE INDEX auth_user_username_ci_uniq ON auth_user (LOWER(username))",
                "CREATE UNIQUE INDEX auth_user_email_ci_uniq ON auth_user (LOWER(email)) WHERE email <> ''",
            ],
            reverse_sql=[
                "DROP INDEX auth_user_username_ci_uniq",
                "DROP INDEX auth_user_email_ci_uniq",
            ],
        ),
    ]
