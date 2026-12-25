"""Build the latest verified source at fixed version 1.8.6+25; preserve earlier APKs."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

root = Path(__file__).resolve().parent.parent
stamp = datetime.now().strftime('%Y%m%dT%H%M%S')
out = root/('build/reports/release-latest-' + stamp)
out.mkdir(parents=True, exist_ok=True)
apk = root/'build/app/outputs/flutter-apk/app-release.apk'
assert 'version: 1.8.6+25' in (root/'pubspec.yaml').read_text()
for report, filename in [
    ('ads-four-face-delivery-review-20261203', 'final-tests.log'),
    ('backend-reliability-apk-recovery-20261203', 'final-tests.log'),
    ('backend-reliability-apk-recovery-20261203', 'ugc-final-tests.log'),
    ('ads-viewport-rotation-20261203', 'viewport-tests.log'),
    ('ads-four-face-enabled-20261203', 'tests.log'),
    ('ads-four-face-enabled-20261203', 'rollback-tests.log'),
    ('ads-four-face-enabled-20261203', 'final-enablement-tests.log'),
]:
    raw = (root/'build/reports'/report/filename).read_bytes()
    text = raw.decode('utf-16' if raw[:2] == b'\xff\xfe' else 'utf-8', errors='replace')
    assert 'All tests passed!' in text, report
analysis_raw = (root/'build/reports/ads-four-face-enabled-20261203/analysis.log').read_bytes()
analysis_text = analysis_raw.decode('utf-16' if analysis_raw[:2] == b'\xff\xfe' else 'utf-8', errors='replace')
assert 'No issues found!' in analysis_text, 'Finish source analysis before release'
source = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
          for p in [*(root/'lib').rglob('*.dart'), root/'pubspec.yaml', root/'pubspec.lock']}
(out/'source-sha256.json').write_text(json.dumps(source, indent=2))
named_apks = {p: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in apk.parent.glob('*.apk') if p.name != 'app-release.apk'}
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
    '--dart-define=ADS_FOUR_FACE_3D_VERIFIED=true',
    '--dart-define=ADS_FOUR_FACE_3D_ORIGIN=https://api.vaaradhinews.com',
    '--dart-define=ADS_HOST_CAPABILITY_V1_VERIFIED=false']
(out/'build-command.json').write_text(json.dumps(command, indent=2))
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
    name = apk.with_name('vaaradhi-four-side-release-1.8.6-25-' + stamp + '.apk')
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
        four_face_enabled=True, four_face_origin='https://api.vaaradhinews.com',
        four_face_hosts=['spotlight_inline','search_inline','splash_single'],
        capability_v1_enabled=False, acceptance_build=False,
        managed_paid_rollout='unchanged; no activation performed or approval granted', actual_phone_acceptance='pending',
        production_actor_cap_settings='not independently verified'), indent=2))
finally:
    for name, digest in backup.items():
        path = root/name
        shutil.copy2(out/'build-backup'/name, path)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == previous_digest
    for preserved_apk, digest in named_apks.items():
        assert hashlib.sha256(preserved_apk.read_bytes()).hexdigest() == digest
    for source_path, digest in source.items():
        assert hashlib.sha256((root/source_path).read_bytes()).hexdigest() == digest
    (out/'preserved-build-artifacts.json').write_text(json.dumps(backup, indent=2))
verified_apk_path = json.loads((out/'release-verification.json').read_text())['apk']
print(json.dumps({'apk':str(root/verified_apk_path), 'verification':str(out/'release-verification.json')}))
