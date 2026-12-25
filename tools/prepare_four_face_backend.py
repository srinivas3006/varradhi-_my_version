"""Copy production source read-only into a credential-free, isolated test lab."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parent.parent
source = Path('C:/Users/user/incite_backend')
lab = root / '.codex/ads-four-face-local'
backend = lab / 'backend'
report = root / 'build/reports/ads-four-face-integration-20261202'
lab.mkdir(parents=True, exist_ok=True)
backend.mkdir(exist_ok=True)
hashes = {}
for name in ('apps', 'config', 'ci', 'utils', 'templates', 'celery_app', 'tests'):
    if (source / name).exists():
        shutil.copytree(source / name, backend / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.env'))
        for file in (source / name).rglob('*.py'):
            hashes[str(file.relative_to(source))] = hashlib.sha256(file.read_bytes()).hexdigest()
for name in ('manage.py', 'pytest.ini', 'conftest.py'):
    if (source / name).exists():
        shutil.copy2(source / name, backend / name)
assert not (backend / '.env').exists()
acceptance = backend / 'acceptance'
acceptance.mkdir(exist_ok=True)
(acceptance / '__init__.py').touch()
settings = (root / '.codex/ads-continuous-local/backend/acceptance/test_settings.py').read_text()
settings = settings.replace('ads_continuous_acceptance', 'ads_four_face_acceptance')
(acceptance / 'test_settings.py').write_text(settings)
shutil.copy2(root / 'tools/four_face_backend_trace_test.py', acceptance / 'test_trace.py')
shutil.copy2(root / 'tools/four_face_backend_network_test.py', acceptance / 'test_network.py')
(report / 'backend-source-baseline.json').write_text(json.dumps(hashes, indent=2))
private = json.loads((root / '.codex/ads-stability-local/private.json').read_text())
env = os.environ.copy()
for key in list(env):
    if key.startswith(('AWS_', 'DATABASE_', 'DB_', 'DJANGO_', 'CELERY_', 'REDIS_', 'SENTRY_')):
        env.pop(key)
env.update(AD_LAB_ROOT=str(lab), FOUR_FACE_REPORT=str(report), DJANGO_SETTINGS_MODULE='acceptance.test_settings',
           DJANGO_SECRET_KEY=private['secret'], CI_USE_POSTGRES='1',
           DB_ENGINE='django.db.backends.postgresql', DB_HOST='127.0.0.1', DB_PORT='15433',
           DB_NAME='ads_four_face_acceptance', DB_USER='acceptance_owner', DB_PASSWORD=private['pg_password'],
           PGPASSWORD=private['pg_password'])
# psycopg uses explicit loopback; never read a service/DATABASE_URL inherited from a shell.
env.pop('DATABASE_URL', None)
pg = Path('C:/Program Files/PostgreSQL/17/bin')
status = subprocess.run([str(pg / 'pg_ctl.exe'), 'status', '-D', str(root / '.codex/ads-stability-local/postgres')], capture_output=True)
if status.returncode:
    with (lab / 'pg-launch.log').open('w') as launch:
        subprocess.run([str(pg / 'pg_ctl.exe'), 'start', '-D', str(root / '.codex/ads-stability-local/postgres'),
                        '-o', '-h 127.0.0.1 -p 15433', '-l', str(lab / 'postgres-start.log')],
                       check=True, stdout=launch, stderr=launch)
exists = subprocess.run([str(pg / 'psql.exe'), '-h', '127.0.0.1', '-p', '15433', '-U', 'acceptance_owner', '-d', 'postgres',
                         '-tAc', "SELECT 1 FROM pg_database WHERE datname='ads_four_face_acceptance'"],
                        env=env, capture_output=True, text=True, check=True)
if exists.stdout.strip() != '1':
    subprocess.run([str(pg / 'createdb.exe'), '-h', '127.0.0.1', '-p', '15433', '-U', 'acceptance_owner',
                    'ads_four_face_acceptance'], env=env, check=True, capture_output=True)
python = source / 'venv/Scripts/python.exe'
network = '--network' in sys.argv
if network and (report/'backend-network-tests.log').exists():
    shutil.copy2(report/'backend-network-tests.log',report/'backend-network-initial.log')
files = ['acceptance/test_network.py'] if network else [
    'apps/ads/tests/test_four_faces.py', 'apps/ads/tests/test_host_capabilities.py',
    'apps/ads/tests/test_delivery_tracking.py', 'acceptance/test_trace.py']
with (report / ('backend-network-tests.log' if network else 'backend-tests.log')).open('w') as log:
    result = subprocess.run([str(python), '-m', 'pytest', '-q', '-o', 'addopts=', '--ds=acceptance.test_settings',
        *files], cwd=backend, env=env, stdout=log, stderr=subprocess.STDOUT)
changed = [name for name, digest in hashes.items() if hashlib.sha256((source / name).read_bytes()).hexdigest() != digest]
(report / 'backend-test-isolation.json').write_text(json.dumps({
    'host': '127.0.0.1', 'port': 15433, 'database': 'ads_four_face_acceptance',
    'test_database': 'test_ads_four_face_acceptance', 'original_backend_changed': changed,
    'production_requests': 0, 'test_exit_code': result.returncode}, indent=2))
print('Isolated backend tests exit:', result.returncode)
raise SystemExit(result.returncode)
