"""
Custom manager for the User model.
Separates user creation logic from the model itself (Single Responsibility).
All password hashing happens here — never store raw passwords.
"""
import logging
from django.contrib.auth.models import BaseUserManager

logger = logging.getLogger(__name__)


class UserManager(BaseUserManager):
    """
    Custom manager replacing Django's default username-based manager.
    Email is the unique identifier for authentication.
    """

    def create_user(self, email, password=None, **extra_fields):
        """
        Standard user creation. Called during registration.
        """
        if not email:
            raise ValueError('Email address is required.')

        email = self.normalize_email(email)  # Lowercase domain part
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)

        user = self.model(email=email, **extra_fields)
        user.set_password(password)  # Hashes via Django's PBKDF2 by default
        user.save(using=self._db)

        logger.info('New user created: %s', email)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        """
        For manage.py createsuperuser command.
        """
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_admin', True)
        extra_fields.setdefault('is_active', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self.create_user(email, password, **extra_fields)