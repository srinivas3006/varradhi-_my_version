from pathlib import Path
import subprocess,json,hashlib,shutil
out=Path('build/reports/ad-aspect-audit-20261126')
with (out/'app-build-final.log').open('wb') as log:
 r=subprocess.run([r'C:\Users\user\Downloads\flutter_windows_3.29.3-stable\flutter\bin\flutter.bat','build','apk','--debug','--target','lib/main.dart','--no-pub'],stdout=log,stderr=subprocess.STDOUT,timeout=1200)
print('Normal debug build exit:',r.returncode)
if r.returncode==0:
 target=Path('build/app/outputs/flutter-apk/vaaradhi-aspect-compatible-debug.apk')
 shutil.copy2(target.with_name('app-debug.apk'),target)
 (out/'app-apk.json').write_text(json.dumps({'path':str(target.resolve()),'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'bytes':target.stat().st_size,'entrypoint':'lib/main.dart','type':'normal debug APK; not audit probe','build_log':'app-build-final.log','build_exit_code':r.returncode},indent=2))
