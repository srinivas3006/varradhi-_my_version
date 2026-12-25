from __future__ import annotations

from abc import ABC, abstractmethod

from django.conf import settings

from apps.core.utils.logging import structured_log
from apps.ugc.validators.mobile_validator import validate_indian_mobile


class SMSConfigurationError(RuntimeError):
    pass


class SMSDeliveryError(RuntimeError):
    pass


def mask_mobile(mobile: str) -> str:
    value = str(mobile or '')
    return f'******{value[-4:]}' if len(value) >= 4 else '******'


def _required_settings(*names: str) -> dict[str, str]:
    values = {name: str(getattr(settings, name, '') or '').strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise SMSConfigurationError(f'Missing SMS provider settings: {", ".join(missing)}')
    return values


class SMSProvider(ABC):
    name = 'base'

    @abstractmethod
    def send_otp(self, mobile: str, otp: str) -> str:
        raise NotImplementedError

    @staticmethod
    def _e164_india(mobile: str) -> str:
        return f'+91{validate_indian_mobile(mobile)}'


class AWSSNSProvider(SMSProvider):
    name = 'aws_sns'

    def __init__(self):
        values = _required_settings('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_REGION')
        import boto3

        self.client = boto3.client(
            'sns',
            aws_access_key_id=values['AWS_ACCESS_KEY_ID'],
            aws_secret_access_key=values['AWS_SECRET_ACCESS_KEY'],
            region_name=values['AWS_REGION'],
        )

    def send_otp(self, mobile: str, otp: str) -> str:
        message = f'Your VARADHI OTP is {otp}. It expires in {getattr(settings, "OTP_EXPIRY_MINUTES", 5)} minutes.'
        try:
            response = self.client.publish(
                PhoneNumber=self._e164_india(mobile),
                Message=message,
                MessageAttributes={
                    'AWS.SNS.SMS.SMSType': {
                        'DataType': 'String',
                        'StringValue': 'Transactional',
                    },
                },
            )
            return str(response.get('MessageId', '') or '')
        except Exception as exc:
            raise SMSDeliveryError('AWS SNS OTP delivery failed.') from exc


class TwilioProvider(SMSProvider):
    name = 'twilio'

    def __init__(self):
        values = _required_settings('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER')
        self.account_sid = values['TWILIO_ACCOUNT_SID']
        self.auth_token = values['TWILIO_AUTH_TOKEN']
        self.from_number = values['TWILIO_FROM_NUMBER']

    def send_otp(self, mobile: str, otp: str) -> str:
        import requests

        url = f'https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json'
        payload = {
            'From': self.from_number,
            'To': self._e164_india(mobile),
            'Body': f'Your VARADHI OTP is {otp}. It expires in {getattr(settings, "OTP_EXPIRY_MINUTES", 5)} minutes.',
        }
        try:
            response = requests.post(url, data=payload, auth=(self.account_sid, self.auth_token), timeout=10)
            if response.status_code >= 400:
                raise SMSDeliveryError(f'Twilio OTP delivery failed with status {response.status_code}.')
            try:
                payload = response.json()
                return str(payload.get('sid', '') or '')
            except Exception:
                return ''
        except SMSDeliveryError:
            raise
        except Exception as exc:
            raise SMSDeliveryError('Twilio OTP delivery failed.') from exc


class FirebaseProvider(SMSProvider):
    name = 'firebase'

    def __init__(self):
        _required_settings('FIREBASE_PROJECT_ID', 'FIREBASE_CREDENTIALS_PATH')

    def send_otp(self, mobile: str, otp: str) -> str:
        raise SMSDeliveryError(
            'Firebase Admin does not support server-side SMS delivery for backend-generated OTPs.'
        )


class MockProvider(SMSProvider):
    name = 'mock'

    def send_otp(self, mobile: str, otp: str) -> str:
        validate_indian_mobile(mobile)
        structured_log('info', 'sms_publish_success', provider=self.name, mobile=mask_mobile(mobile))
        return f'mock-{mobile[-4:]}'


PROVIDERS = {
    AWSSNSProvider.name: AWSSNSProvider,
    TwilioProvider.name: TwilioProvider,
    FirebaseProvider.name: FirebaseProvider,
    MockProvider.name: MockProvider,
}


def get_sms_provider(provider_name: str | None = None) -> SMSProvider:
    provider_name = str(
        provider_name
        or getattr(settings, 'PRIMARY_SMS_PROVIDER', '')
        or getattr(settings, 'SMS_PROVIDER', 'mock')
        or 'mock'
    ).strip().lower()
    provider_class = PROVIDERS.get(provider_name)
    if provider_class is None:
        raise SMSConfigurationError('SMS_PROVIDER must be one of aws_sns, twilio, firebase, mock.')
    structured_log('info', 'sms_provider_selected', provider=provider_name)
    return provider_class()


def validate_sms_provider_configuration() -> None:
    provider_names = [
        str(getattr(settings, 'PRIMARY_SMS_PROVIDER', '') or getattr(settings, 'SMS_PROVIDER', 'mock') or 'mock').strip().lower(),
        str(getattr(settings, 'FALLBACK_SMS_PROVIDER', '') or '').strip().lower(),
    ]
    for provider_name in [name for name in provider_names if name]:
        get_sms_provider(provider_name)


def configured_provider_names() -> list[str]:
    names = []
    primary = str(getattr(settings, 'PRIMARY_SMS_PROVIDER', '') or getattr(settings, 'SMS_PROVIDER', 'mock') or 'mock').strip().lower()
    fallback = str(getattr(settings, 'FALLBACK_SMS_PROVIDER', '') or '').strip().lower()
    for name in (primary, fallback):
        if name and name not in names:
            names.append(name)
    return names
