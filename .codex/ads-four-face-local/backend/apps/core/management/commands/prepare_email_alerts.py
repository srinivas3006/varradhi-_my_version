"""Generate local Alertmanager email configuration without sending mail."""
import json
import os
from pathlib import Path
from email.utils import parseaddr

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email


def email_config(recipient):
    validate_email(recipient)
    validate_email(parseaddr(settings.DEFAULT_FROM_EMAIL)[1])
    if not settings.EMAIL_HOST or not settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL:
        raise ValueError('Alertmanager configuration requires a STARTTLS SMTP host, not implicit SSL.')
    global_config = {'smtp_smarthost': f'{settings.EMAIL_HOST}:{settings.EMAIL_PORT}',
                     'smtp_from': settings.DEFAULT_FROM_EMAIL, 'smtp_require_tls': True}
    if settings.EMAIL_HOST_USER:
        if not settings.EMAIL_HOST_PASSWORD:
            raise ValueError('SMTP authentication password is missing.')
        global_config.update(smtp_auth_username=settings.EMAIL_HOST_USER,
                             smtp_auth_password_file='/run/secrets/alertmanager/smtp_password')
    return {'global': global_config,
            'route': {'receiver': 'operations-email', 'group_by': ['alertname', 'job'],
                      'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h'},
            'receivers': [{'name': 'operations-email', 'email_configs': [{'to': recipient, 'send_resolved': True}]}]}


def write_secret(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        if os.name == 'posix':
            os.fchmod(stream.fileno(), 0o640)
        stream.write(content)


class Command(BaseCommand):
    help = 'Prepare email alerts from existing STARTTLS settings; writes secrets, sends no mail.'

    def add_arguments(self, parser):
        parser.add_argument('--to', required=True)

    def handle(self, *args, **options):
        try:
            config = email_config(options['to'])
            directory = Path(settings.BASE_DIR) / 'run' / 'secrets' / 'alertmanager'
            directory.mkdir(mode=0o750, parents=True, exist_ok=True)
            config_file = directory / 'alertmanager.yml'
            password_file = directory / 'smtp_password'
            if config_file.exists() or password_file.exists():
                raise ValueError('Alertmanager secrets already exist; refusing overwrite. Rotate explicitly.')
            if settings.EMAIL_HOST_USER:
                write_secret(password_file, settings.EMAIL_HOST_PASSWORD)
            write_secret(config_file, json.dumps(config, indent=2))
        except (OSError, ValueError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write('Email config prepared; no mail sent. Review file permissions and validate with amtool before use.')
