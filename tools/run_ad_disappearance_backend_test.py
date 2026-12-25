"""Run only in the already-created local PostgreSQL acceptance lab."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parent.parent
lab = root/'.codex/ads-four-face-local'
backend = lab/'backend'
out = root/'build/reports/ads-disappearance-fix-20261203'
out.mkdir(parents=True, exist_ok=True)
assert (backend/'acceptance/test_settings.py').exists(), 'Existing isolated lab is required'
shutil.copy2(root/'tools/ad_disappearance_backend_test.py', backend/'acceptance/test_disappearance.py')
private = json.loads((root/'.codex/ads-stability-local/private.json').read_text())
env = os.environ.copy()
for key in list(env):
    if key.startswith(('AWS_', 'DATABASE_', 'DB_', 'DJANGO_', 'CELERY_', 'REDIS_', 'SENTRY_')):
        env.pop(key)
env.pop('DATABASE_URL', None)
env.update(AD_LAB_ROOT=str(lab), AD_INCIDENT_REPORT=str(out),
    DJANGO_SETTINGS_MODULE='acceptance.test_settings', DJANGO_SECRET_KEY=private['secret'],
    CI_USE_POSTGRES='1', DB_ENGINE='django.db.backends.postgresql', DB_HOST='127.0.0.1',
    DB_PORT='15433', DB_NAME='ads_four_face_acceptance', DB_USER='acceptance_owner',
    DB_PASSWORD=private['pg_password'])
pg = Path('C:/Program Files/PostgreSQL/17/bin')
data = root/'.codex/ads-stability-local/postgres'
if subprocess.run([str(pg/'pg_ctl.exe'), 'status', '-D', str(data)], capture_output=True).returncode:
    subprocess.run([str(pg/'pg_ctl.exe'), 'start', '-D', str(data), '-o', '-h 127.0.0.1 -p 15433',
                    '-l', str(lab/'postgres-start.log')], capture_output=True, check=True)
with (out/'backend-cap-reproduction.log').open('w') as log:
    result = subprocess.run(['C:/Users/user/incite_backend/venv/Scripts/python.exe', '-m', 'pytest',
        '-q', '-o', 'addopts=', '--ds=acceptance.test_settings', 'acceptance/test_disappearance.py'],
        cwd=backend, env=env, stdout=log, stderr=subprocess.STDOUT)
print('Isolated PostgreSQL reproduction exit:', result.returncode)
sys.exit(result.returncode)
