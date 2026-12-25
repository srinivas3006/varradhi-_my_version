from pathlib import Path
import subprocess
root=Path.cwd();out=root/'build/reports/ad-aspect-audit-20261126'
paths=[]
for before in (out/'before').glob('*.dart'):
 matches=list((root/'lib').rglob(before.name))
 if len(matches)!=1: raise RuntimeError(matches)
 paths.append((before,matches[0]))
current={p:p.read_bytes() for _,p in paths}
try:
 for before,p in paths:p.write_bytes(before.read_bytes())
 with (out/'commercial-before-tests.log').open('wb') as log:
  result=subprocess.run([r'C:\Users\user\Downloads\flutter_windows_3.29.3-stable\flutter\bin\flutter.bat','test','--no-pub','--concurrency=1','--dart-define=AUDIT_PHASE=before','test/ad_aspect_commercial_test.dart'],stdout=log,stderr=subprocess.STDOUT,timeout=600)
 print('Before commercial test exit:',result.returncode)
finally:
 for p,data in current.items():p.write_bytes(data)
 print('All current presentation sources restored')
