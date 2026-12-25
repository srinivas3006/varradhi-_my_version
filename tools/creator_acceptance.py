from pathlib import Path
import subprocess,json,hashlib,datetime,re,shutil,sys
ROOT=Path.cwd(); OUT=ROOT/'build/reports/creator-form-acceptance'; OUT.mkdir(parents=True,exist_ok=True)
SDK=Path('C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin')
ADB=Path('C:/Users/user/AppData/Local/Android/Sdk/platform-tools/adb.exe')
OLD=ROOT/'build/reports/creator-form-redesign'
def load(p): return json.loads(p.read_text(encoding='utf8'))
def write(n,v): (OUT/n).write_text(json.dumps(v,indent=2,ensure_ascii=False),encoding='utf8')
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def sources():
 paths=list((ROOT/'lib').rglob('*.dart'))+list((ROOT/'android/app/src').rglob('*.xml'))
 paths += [ROOT/'pubspec.yaml',ROOT/'pubspec.lock',ROOT/'build/reports/ad-live-acceptance.json',ROOT/'build/reports/ad-backend-handover.json']
 paths += [ROOT/s for s in suites()]
 return {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(set(paths)) if p.exists()}
def suites(): return [x for x in load(OLD/'regression-check-results.json')[0]['command'] if x.startswith('test/')]
def run(name,cmd):
 start=datetime.datetime.now().astimezone().isoformat()
 with (OUT/name).open('w',encoding='utf8') as log:r=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
 result={'log':name,'command':cmd,'exit_code':r.returncode,'started':start,'finished':datetime.datetime.now().astimezone().isoformat()}
 print(json.dumps(result),flush=True);return result
def parse(name):
 suites_by_id={};tests={};done={}
 for line in (OUT/name).read_text(encoding='utf8',errors='replace').splitlines():
  try:e=json.loads(line)
  except ValueError:continue
  if not isinstance(e,dict):continue
  if e.get('type')=='suite':suites_by_id[e['suite']['id']]=e['suite']['path']
  elif e.get('type')=='testStart':tests[e['test']['id']]=e['test']
  elif e.get('type')=='testDone':done[e['testID']]=e
 rows=[]
 for key,d in done.items():
  if d.get('hidden') or key not in tests:continue
  t=tests[key]
  if t['name'] in ['(setUpAll)','(tearDownAll)'] or t['name'].startswith('loading '):continue
  rows.append({'suite':Path(suites_by_id[t['suiteID']]).resolve().relative_to(ROOT).as_posix(),'name':t['name'],'result':d['result'],'skipped':d.get('skipped',False)})
 write(name.replace('.jsonl','-results.json'),rows)
 return {'passed':sum(x['result']=='success' and not x['skipped'] for x in rows),'failed':sum(x['result']!='success' for x in rows),'skipped':sum(x['skipped'] for x in rows)}
def snapshot():
 write('source-start.json',sources())
 write('prior-report-start.json',{p.name:sha(p) for p in OLD.iterdir() if p.is_file()})
 r=subprocess.run([str(ADB),'devices','-l'],capture_output=True,text=True)
 (OUT/'adb-devices.txt').write_text(r.stdout+r.stderr,encoding='utf8')
 write('device-discovery.json',{'timestamp':datetime.datetime.now().astimezone().isoformat(),'output':r.stdout,'physical_device_attached':False})
 for n,cmd in [('git-status.txt',['git','status','--short']),('git-redesign-diff.patch',['git','diff','--','lib/screens/create_post_screen.dart']),('git-numstat.txt',['git','diff','--numstat','--','lib/screens/create_post_screen.dart'])]:
  r=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace');(OUT/n).write_text(r.stdout,encoding='utf8')
 print('Snapshot and Git audit inputs saved.')
def checks(extra_only=False):
 commands=[('baseline.jsonl',[str(SDK/'flutter.bat'),'test','--no-pub','--machine',*suites()]),
  ('six-ui.jsonl',[str(SDK/'flutter.bat'),'test','--no-pub','--machine','test/create_post_ui_test.dart']),
  ('additional.jsonl',[str(SDK/'flutter.bat'),'test','--no-pub','--machine','test/creator_form_acceptance_test.dart']),
  ('analysis.log',[str(SDK/'cache/dart-sdk/bin/dart.exe'),'analyze','lib/screens/create_post_screen.dart','lib/widgets/ugc/creator_form_ui.dart','test/create_post_ui_test.dart','test/creator_form_acceptance_test.dart'])]
 results=load(OUT/'check-results.json')[:2] if extra_only else []
 if extra_only:commands=commands[2:]
 for name,cmd in commands:
  r=run(name,cmd)
  if name.endswith('.jsonl'):r.update(parse(name))
  results.append(r);write('check-results.json',results)
 return max(r['exit_code'] for r in results)
def build(probe=False):
 target='tools/creator_device_probe.dart' if probe else 'lib/main.dart'
 name='creator-form-audit-probe-debug.apk' if probe else 'vaaradhi-creator-form-redesign-debug.apk'
 r=run('probe-build.log' if probe else 'apk-build.log',[str(SDK/'flutter.bat'),'build','apk','--debug','--no-pub','--target',target])
 assert r['exit_code']==0
 output=ROOT/'build/app/outputs/flutter-apk'/name
 shutil.copy2(output.with_name('app-debug.apk'),output)
 data={'path':str(output),'sha256':sha(output),'bytes':output.stat().st_size,'entrypoint':target,'probe':probe,'build_exit_code':0}
 for suffix,cmd in [('signature',['apksigner.bat','verify','--verbose','--print-certs']),('badging',['aapt.exe','dump','badging'])]:
  tool=Path('C:/Users/user/AppData/Local/Android/Sdk/build-tools/36.0.0')/cmd[0]
  result=run(('probe-' if probe else 'apk-')+suffix+'.txt',[str(tool),*cmd[1:],str(output)])
  assert result['exit_code']==0
 write('probe-apk.json' if probe else 'apk.json',data)
if __name__=='__main__':
 action=sys.argv[1]
 if action=='snapshot':snapshot()
 elif action=='checks':sys.exit(checks())
 elif action=='checks-extra':sys.exit(checks(True))
 elif action=='build':build()
 elif action=='probe':build(True)
