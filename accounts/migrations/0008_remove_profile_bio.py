from django.db import migrations


class Migration(migrations.Migration):
    """
    Removes the duplicate 'bio' field from Profile.
    Bio is already on CustomUser — having it on both models caused
    confusion and data inconsistency.
    """

    dependencies = [
        # Replace with the name of your last migration in the accounts app
        ('accounts', '0007_customuser_bio'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='profile',
            name='bio',
        ),
    ]
