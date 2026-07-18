from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
import datetime


class CustomUser(AbstractUser):
    totp_secret = models.CharField(max_length=100, blank=True, null=True)
    is_email_verified = models.BooleanField(default=False)
    failed_login_attempts = models.IntegerField(default=0)
    is_locked = models.BooleanField(default=False)
    locked_until = models.DateTimeField(null=True, blank=True)
    bio = models.TextField(null=True, blank=True)

    # Login MFA fields
    login_otp = models.CharField(max_length=6, blank=True, null=True)
    login_otp_created_at = models.DateTimeField(null=True, blank=True)
    login_otp_verified = models.BooleanField(default=False)

    def __str__(self):
        return self.username

    def is_account_locked(self):
        """Check if account is locked; auto-unlock after lockout period."""
        if self.is_locked and self.locked_until:
            if timezone.now() >= self.locked_until:
                self.is_locked = False
                self.failed_login_attempts = 0
                self.locked_until = None
                self.save(update_fields=['is_locked', 'failed_login_attempts', 'locked_until'])
                return False
            return True
        return False

    def increment_failed_login(self):
        """Increment failed attempts; lock account after 5 failures."""
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= 5:
            self.is_locked = True
            self.locked_until = timezone.now() + datetime.timedelta(minutes=15)
        self.save(update_fields=['failed_login_attempts', 'is_locked', 'locked_until'])

    def reset_failed_login(self):
        self.failed_login_attempts = 0
        self.is_locked = False
        self.locked_until = None
        self.save(update_fields=['failed_login_attempts', 'is_locked', 'locked_until'])


class Profile(models.Model):
    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, related_name='profile')
    bio = models.TextField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    phone_number = models.CharField(max_length=15, blank=True, null=True)
    otp = models.CharField(max_length=6, blank=True, null=True)
    otp_created_at = models.DateTimeField(null=True, blank=True)
    active_sessions = models.JSONField(default=list)
    device_authorizations = models.JSONField(default=list)

    def __str__(self):
        return f"profile of {self.user.username}"

    def get_full_profile(self):
        return {
            "username": self.user.username,
            "email": self.user.email,
            "first_name": self.user.first_name,
            "last_name": self.user.last_name,
            "bio": self.bio,
            "address": self.address,
            "phone_number": self.phone_number,
        }


class ActivityLog(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='activity_logs')
    action = models.CharField(max_length=255)
    timestamp = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    was_successful = models.BooleanField()

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"{self.user.username} - {self.action} at {self.timestamp}"
