from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Profile, CustomUser
import pyotp


@receiver(post_save, sender=CustomUser)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.get_or_create(user=instance)


@receiver(post_save, sender=CustomUser)
def save_user_profile(sender, instance, **kwargs):
    try:
        instance.profile.save()
    except Profile.DoesNotExist:
        Profile.objects.create(user=instance)


@receiver(post_save, sender=CustomUser)
def create_totp_secret(sender, instance, created, **kwargs):
    """Keep TOTP secret for backward compatibility (no longer used for OTP generation)."""
    if created and not instance.totp_secret:
        instance.totp_secret = pyotp.random_base32()
        CustomUser.objects.filter(pk=instance.pk).update(totp_secret=instance.totp_secret)
