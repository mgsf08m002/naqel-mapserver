from django.apps import AppConfig


class AuthConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'auth'
    label = 'custom_auth'

    def ready(self):
        from . import identity  # noqa: F401  registers the username/email signal
