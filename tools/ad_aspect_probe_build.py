from pathlib import Path
import subprocess,hashlib,json,shutil
root=Path.cwd();out=root/'build/reports/ad-aspect-audit-20261126'
manifest=root/'android/app/src/debug/AndroidManifest.xml'
original=manifest.read_bytes()
(out/'debug-manifest-before.sha256').write_text(hashlib.sha256(original).hexdigest())
try:
 text=original.decode('utf-8').replace('xmlns:android="http://schemas.android.com/apk/res/android"','xmlns:android="http://schemas.android.com/apk/res/android" xmlns:tools="http://schemas.android.com/tools"')
 text=text.replace('</manifest>','<application android:usesCleartextTraffic="true" tools:replace="android:usesCleartextTraffic"/>\n</manifest>')
 manifest.write_text(text,encoding='utf-8')
 with (out/'probe-build.log').open('wb') as log:
  r=subprocess.run([r'C:\Users\user\Downloads\flutter_windows_3.29.3-stable\flutter\bin\flutter.bat','build','apk','--debug','--target','tools/ad_aspect_device_probe.dart','--no-pub'],stdout=log,stderr=subprocess.STDOUT,timeout=1200)
 if r.returncode==0:
  target=root/'build/app/outputs/flutter-apk/vaaradhi-aspect-audit-probe-debug.apk'
  shutil.copy2(root/'build/app/outputs/flutter-apk/app-debug.apk',target)
  (out/'probe-apk.json').write_text(json.dumps({'path':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'controlled_harness':True,'cleartext_fixture_traffic':'debug probe only; production manifest unchanged'},indent=2))
 print('Probe build:',r.returncode)
finally:
 manifest.write_bytes(original)
 (out/'debug-manifest-after.sha256').write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
 print('Original debug manifest restored')
