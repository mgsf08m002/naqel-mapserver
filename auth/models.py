from django.db import models


class AuthThrottle(models.Model):
    """Attempt counter for one rate-limited key. Shared by every worker process."""

    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)

    def __str__(self):
        return f"{self.key[:12]}: {self.attempts} until {self.expires_at}"
