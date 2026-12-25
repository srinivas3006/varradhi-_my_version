"""Installation ownership shared by anonymous registration and account sessions."""
import secrets
import hashlib

from django.contrib.auth.hashers import check_password, make_password
from django.db import connection, transaction
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import DeviceSession
from .models import GuestDeviceSession


class DeviceRegistrationService:
    @staticmethod
    def lock_registration(device_id, token):
        # Serialize first registrations as well as updates: a row lock cannot
        # protect a device/token whose row does not exist yet.
        if connection.vendor == 'postgresql':
            keys = [f'notification-device:{device_id}']
            if token:
                keys.append(f'notification-token:{token}')
            lock_ids = sorted(int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], 'big', signed=True) for key in keys)
            with connection.cursor() as cursor:
                for lock_id in lock_ids:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [lock_id])

    @staticmethod
    def verify(device, secret, token=''):
        if not device.owner_id and not device.secret_hash and not device.fcm_token:
            return
        if device.secret_hash:
            if not secret or not check_password(secret, device.secret_hash):
                raise PermissionDenied('Installation credential required.')
        elif not device.fcm_token or not secrets.compare_digest(device.fcm_token, token or ''):
            raise PermissionDenied('Existing installation token required for upgrade.')

    @staticmethod
    def issue_secret(device):
        if not device.secret_hash:
            secret = secrets.token_urlsafe(32)
            device.secret_hash = make_password(secret)
            device.save(update_fields=['secret_hash', 'updated_at'])
            device.registration_secret = secret

    @staticmethod
    def check_token(device_id, token):
        if not token:
            return
        if GuestDeviceSession.objects.exclude(device_id=device_id).filter(fcm_token=token).exists():
            raise PermissionDenied('Token is registered to another installation.')
        if DeviceSession.objects.exclude(device_id=device_id).filter(fcm_token=token, is_active=True).exists():
            raise PermissionDenied('Token is registered to another installation.')

    @classmethod
    @transaction.atomic
    def bind(cls, user, data):
        cls.lock_registration(data['device_id'], data.get('fcm_token', ''))
        device = GuestDeviceSession.objects.select_for_update().filter(device_id=data['device_id']).first()
        token = data.get('fcm_token', '')
        if device:
            cls.verify(device, data.get('installation_secret', ''), token)
        else:
            legacy_tokens = DeviceSession.objects.filter(device_id=data['device_id'], is_active=True).exclude(fcm_token='').values_list('fcm_token', flat=True)
            if legacy_tokens.exists() and not any(secrets.compare_digest(old, token) for old in legacy_tokens):
                raise PermissionDenied('Existing installation token required for upgrade.')
            device = GuestDeviceSession.objects.create(device_id=data['device_id'])
        cls.check_token(device.device_id, token)
        cls.issue_secret(device)
        DeviceSession.objects.filter(device_id=device.device_id).exclude(user=user).update(is_active=False, fcm_token='')
        device.owner = user
        device.is_active = False
        device.fcm_token = token
        device.save(update_fields=['owner', 'is_active', 'fcm_token', 'updated_at'])
        return device

    @staticmethod
    def release(user, sessions):
        for session in sessions:
            GuestDeviceSession.objects.filter(device_id=session.device_id, owner=user).update(owner=None, is_active=True)

    @classmethod
    @transaction.atomic
    def rotate(cls, user, session_id, token, secret):
        device_id = DeviceSession.objects.filter(pk=session_id, user=user, is_active=True).values_list('device_id', flat=True).first()
        if not device_id:
            raise PermissionDenied('Active owned session required.')
        cls.lock_registration(device_id, token)
        session = DeviceSession.objects.select_for_update().filter(pk=session_id, user=user, is_active=True).first()
        if not session:
            raise PermissionDenied('Active owned session required.')
        device = GuestDeviceSession.objects.select_for_update().filter(device_id=session.device_id).first()
        if device:
            cls.verify(device, secret, session.fcm_token)
        else:
            device = GuestDeviceSession.objects.create(device_id=session.device_id, owner=user, is_active=False)
        cls.check_token(session.device_id, token)
        cls.issue_secret(device)
        old_token = session.fcm_token
        matches = Q(device_id=session.device_id)
        if old_token:
            matches |= Q(fcm_token=old_token)
        DeviceSession.objects.filter(matches).exclude(pk=session.pk).update(fcm_token='')
        session.fcm_token = token
        session.save(update_fields=['fcm_token', 'updated_at'])
        device.fcm_token = token
        device.owner = user
        device.is_active = False
        device.save(update_fields=['fcm_token', 'owner', 'is_active', 'updated_at'])
        return device
