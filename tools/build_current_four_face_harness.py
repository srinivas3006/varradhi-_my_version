"""Build current-source embedded renderer, preserving existing generic artifacts."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parent.parent
out = root/'build/reports/ads-controlled-acceptance-20261203'
out.mkdir(parents=True, exist_ok=True)
protected = ['build/app/outputs/flutter-apk/app-debug.apk',
             'build/app/outputs/flutter-apk/app-debug.apk.sha1',
             'build/reports/problems/problems-report.html']
backups = {}
for name in protected:
    path = root/name
    if path.exists():
        target = out/'artifact-backup'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        backups[name] = hashlib.sha256(path.read_bytes()).hexdigest()
env = os.environ.copy()
env['JAVA_HOME'] = 'C:/Program Files/Android/Android Studio/jbr'
command = ['C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin/flutter.bat',
           'build', 'apk', '--debug', '--no-pub', '--target', 'tools/four_face_emulator.dart',
           '--build-name', '1.8.6', '--build-number', '30']
try:
    with (out/'synthetic-build.log').open('w') as log:
        subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    apk = out/'four-face-synthetic-debug.apk'
    shutil.copy2(root/protected[0], apk)
    (out/'synthetic-build.json').write_text(json.dumps(dict(
        apk=apk.relative_to(root).as_posix(), sha256=hashlib.sha256(apk.read_bytes()).hexdigest(),
        scope='Current-source embedded renderer only; not signed release acceptance candidate',
        network_requests=0, backend_delivery_verified=False), indent=2))
finally:
    for name, digest in backups.items():
        shutil.copy2(out/'artifact-backup'/name, root/name)
        assert hashlib.sha256((root/name).read_bytes()).hexdigest() == digest
    (out/'generic-artifact-preservation.json').write_text(json.dumps(backups, indent=2))
