"""Build recovery release at the user's fixed 1.8.6+25 version; preserve prior APKs."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

root = Path(__file__).resolve().parent.parent
out = root/'build/reports/ads-disappearance-fix-20261203'
out.mkdir(parents=True, exist_ok=True)
apk = root/'build/app/outputs/flutter-apk/app-release.apk'
assert 'version: 1.8.6+25' in (root/'pubspec.yaml').read_text()
raw = (out/'frontend-final.log').read_bytes()
tests = raw.decode('utf-16' if raw[:2] == b'\xff\xfe' else 'utf-8', errors='replace')
assert 'All tests passed!' in tests, 'Recovery checks must pass before building'
previous = root/'build/app/outputs/flutter-apk/vaaradhi-four-face-release-1.8.6-30.apk'
previous_digest = hashlib.sha256(previous.read_bytes()).hexdigest()
assert previous_digest == 'c3cd228ace72c8377ef7436c47eeec7e838fc705cb8bb0f54f18880b4fa32454'
protected = [apk, apk.with_suffix('.apk.sha1'), root/'build/reports/problems/problems-report.html']
backup = {}
for path in protected:
    if path.exists():
        name = path.relative_to(root).as_posix()
        target = out/'build-backup'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        backup[name] = hashlib.sha256(path.read_bytes()).hexdigest()
env = os.environ.copy()
env['JAVA_HOME'] = 'C:/Program Files/Android/Android Studio/jbr'
command = ['C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin/flutter.bat',
    'build', 'apk', '--release', '--no-pub', '--target', 'lib/main.dart',
    '--build-name', '1.8.6', '--build-number', '25',
    '--dart-define=ADS_ACCEPTANCE_BUILD=false',
    '--dart-define=ADS_FOUR_FACE_3D_VERIFIED=false',
    '--dart-define=ADS_HOST_CAPABILITY_V1_VERIFIED=false']
try:
    with (out/'release-build.log').open('w') as log:
        subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    sdk = Path('C:/Users/user/AppData/Local/Android/Sdk/build-tools/36.0.0')
    badging = subprocess.run([str(sdk/'aapt.exe'), 'dump', 'badging', str(apk)],
        capture_output=True, text=True, check=True).stdout
    assert "package: name='com.varadhi' versionCode='25' versionName='1.8.6'" in badging
    assert 'application-debuggable' not in badging
    signature = subprocess.run([str(sdk/'apksigner.bat'), 'verify', '--verbose', '--print-certs', str(apk)],
        capture_output=True, text=True, check=True, env=env).stdout
    cert = re.search(r'certificate SHA-256 digest: ([0-9a-f]+)', signature)[1]
    assert cert == '6ac4fdd7b908b14adfbc50882e3de7bda42e4e234e6d5ba8ed6774d2fef75dc8'
    name = apk.with_name('vaaradhi-ads-recovery-release-1.8.6-25.apk')
    assert not name.exists(), 'Preserve previously named releases; choose a new filename'
    shutil.copy2(apk, name)
    (out/'apk-badging.txt').write_text(badging)
    (out/'apk-signature.txt').write_text(signature)
    (out/'release-verification.json').write_text(json.dumps(dict(
        verified_at=datetime.now().astimezone().isoformat(), apk=name.relative_to(root).as_posix(),
        version='1.8.6+25', package='com.varadhi', debuggable=False,
        bytes=name.stat().st_size, sha256=hashlib.sha256(name.read_bytes()).hexdigest(),
        signing_certificate_sha256=cert, signature_verified=True,
        architectures=re.search(r'native-code: (.+)', badging)[1],
        four_face_enabled=False, capability_v1_enabled=False, acceptance_build=False,
        managed_paid_rollout='not enabled', actual_phone_acceptance='pending',
        production_actor_cap_settings='not independently verified'), indent=2))
finally:
    for name, digest in backup.items():
        path = root/name
        shutil.copy2(out/'build-backup'/name, path)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == previous_digest
    (out/'preserved-build-artifacts.json').write_text(json.dumps(backup, indent=2))
print('Version 1.8.6+25 recovery release built and verified; previous APKs preserved.')
