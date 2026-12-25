import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from datetime import datetime

root = Path(__file__).resolve().parent.parent
report = root/'build/reports/ads-four-face-integration-20261202'
apk = root/'build/app/outputs/flutter-apk/app-release.apk'
sdk = Path('C:/Users/user/AppData/Local/Android/Sdk/build-tools/36.0.0')
env = os.environ.copy()
env['JAVA_HOME'] = 'C:/Program Files/Android/Android Studio/jbr'
badging = subprocess.run([str(sdk/'aapt.exe'),'dump','badging',str(apk)],capture_output=True,text=True,check=True).stdout
assert "package: name='com.varadhi' versionCode='30' versionName='1.8.6'" in badging, 'Expected fresh version-30 normal release'
assert 'application-debuggable' not in badging
signature = subprocess.run([str(sdk/'apksigner.bat'),'verify','--verbose','--print-certs',str(apk)],
                          capture_output=True,text=True,check=True,env=env).stdout
cert = re.search(r'certificate SHA-256 digest: ([0-9a-f]+)',signature).group(1)
assert cert == '6ac4fdd7b908b14adfbc50882e3de7bda42e4e234e6d5ba8ed6774d2fef75dc8'
named = apk.with_name('vaaradhi-four-face-release-1.8.6-30.apk')
shutil.copy2(apk,named)
digest = hashlib.sha256(named.read_bytes()).hexdigest()
(report/'apk-badging.txt').write_text(badging)
(report/'apk-signature.txt').write_text(signature)
(report/'release-verification.json').write_text(json.dumps({
    'verified_at':datetime.now().astimezone().isoformat(),'apk':named.relative_to(root).as_posix(),
    'sha256':digest,'bytes':named.stat().st_size,'package':'com.varadhi','version':'1.8.6+30',
    'debuggable':False,'signer_certificate_sha256':cert,'signature_verified':True,
    'entrypoint':'lib/main.dart','source_manifest':'task-source-manifest.json',
    'flutter_sdk':'3.47.2','dart_sdk':'3.13.2',
    'four_face_production_enabled':False,'capability_v1_enabled':False,
    'physical_acceptance':'pending','production_certification':False},indent=2))
# Preserve regenerated diagnostics separately and restore sealed historical bytes.
problems=root/'build/reports/problems/problems-report.html'
backup=report/'previous-problems-report.html'
if problems.exists() and backup.exists():
    shutil.copy2(problems,report/'current-gradle-problems-report.html')
    problems.chmod(problems.stat().st_mode | stat.S_IWRITE)
    shutil.copy2(backup,problems)
original=json.loads((report/'protected-artifacts.json').read_text())
old_debug=root/'build/reports/ads-placement-display-acceptance/evidence/build-before/build/app/outputs/flutter-apk/app-debug.apk'
generic_debug=root/'build/app/outputs/flutter-apk/app-debug.apk'
if hashlib.sha256(old_debug.read_bytes()).hexdigest() == original[generic_debug.relative_to(root).as_posix()]:
    shutil.copy2(old_debug,generic_debug)
for current, previous, restore in (
    (generic_debug, old_debug, True),
    (apk, report/'previous-app-release.apk', False)):
    sha_path=current.with_suffix('.apk.sha1')
    expected=original.get(sha_path.relative_to(root).as_posix())
    if expected and previous.exists():
        value=hashlib.sha1(previous.read_bytes()).hexdigest()
        for text in (value,value+'\n',value+'\r\n'):
            data=text.encode('ascii')
            if hashlib.sha256(data).hexdigest() == expected:
                target=sha_path if restore else report/'previous-app-release.apk.sha1'
                target.write_bytes(data)
                break
print(json.dumps({'apk':str(named),'sha256':digest,'version':'1.8.6+30'},indent=2))
