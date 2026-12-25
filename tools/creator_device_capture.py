"""Capture only the previously established isolated test AVD; never a phone."""
from pathlib import Path
import subprocess,json,time,sys,datetime
OUT=Path('build/reports/creator-form-acceptance'); R=OUT/'runtime';R.mkdir(exist_ok=True)
ADB='C:/Users/user/AppData/Local/Android/Sdk/platform-tools/adb.exe'
def cmd(*args,**kw):return subprocess.run([ADB,'-s','emulator-5554',*args],capture_output=True,timeout=60,**kw)
def screenshot(name):
 r=cmd('exec-out','screencap','-p');assert r.returncode==0
 (R/(name+'.png')).write_bytes(r.stdout)
def action(*args):
 r=cmd(*args);assert r.returncode==0,(args,r.stderr.decode(errors='replace'));return r
def normal():
 assert b'device' in subprocess.run([ADB,'devices'],capture_output=True).stdout
 action('shell','wm','size','540x1200');action('shell','wm','density','210')
 time.sleep(2)
 commands=[]
 for args in [('shell','settings','put','global','airplane_mode_on','1'),('shell','svc','wifi','disable'),('shell','svc','data','disable')]:
  r=cmd(*args);commands.append({'command':args,'exit':r.returncode})
 (R/'network-isolation.json').write_text(json.dumps(commands,indent=2))
 connectivity=action('shell','dumpsys','connectivity').stdout
 (R/'connectivity-offline.txt').write_bytes(connectivity)
 assert b'Active default network: none' in connectivity or b'Active default network: null' in connectivity, 'Do not launch normal app before verifying no active network.'
 (R/'package-before.txt').write_bytes(cmd('shell','dumpsys','package','com.varadhi').stdout)
 apk=json.loads((OUT/'apk.json').read_text())
 r=action('install','-r',apk['path']);(R/'normal-install.txt').write_bytes(r.stdout+r.stderr)
 action('shell','am','force-stop','com.varadhi')
 r=action('shell','am','start','-W','-n','com.varadhi/com.vaaradhi.vaaradhi.MainActivity')
 (R/'normal-startup.txt').write_bytes(r.stdout+r.stderr)
 time.sleep(12); screenshot('normal-startup-offline')
 (R/'normal-startup-logcat.txt').write_bytes(cmd('logcat','-d','-s','flutter:I','AndroidRuntime:E').stdout)
 print('Normal APK launched offline; startup evidence captured.',flush=True)
def probe():
 action('shell','am','force-stop','com.varadhi')
 apk=json.loads((OUT/'probe-apk.json').read_text());action('install','-r',apk['path'])
 for local,remote in [('native.png','creator-photo.png'),('video_portrait.mp4','creator-video.mp4')]:
  f=Path('build/reports/ad-aspect-audit-20261126/fixtures')/local
  r=cmd('exec-in','run-as','com.varadhi','dd','of=cache/'+remote,input=f.read_bytes())
  assert r.returncode==0,r.stderr
 action('shell','am','start','-W','-n','com.varadhi/com.vaaradhi.vaaradhi.MainActivity')
 time.sleep(12);screenshot('home-post-empty')
 names=['photo-empty','video-empty','photo-attached','video-attached','upload-loading','upload-failure','verified-fixture']
 recording=subprocess.Popen([ADB,'-s','emulator-5554','shell','screenrecord','--time-limit','45','/sdcard/creator-audit.mp4'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 for index,name in enumerate(names,1):
  action('shell','input','tap','465','105');time.sleep(2)
  if index>=5:
   for _ in range(3):action('shell','input','swipe','270','950','270','280','350');time.sleep(.3)
  screenshot(name);print('Captured',name,flush=True)
 recording.wait(timeout=55)
 action('pull','/sdcard/creator-audit.mp4',str(R/'creator-form-native.mp4'))
 (R/'probe-logcat.txt').write_bytes(cmd('logcat','-d','-s','flutter:I','AndroidRuntime:E').stdout)
 print('Controlled production-form native capture finished.',flush=True)
def cleanup():
 for args in [('shell','am','force-stop','com.varadhi'),('shell','wm','size','reset'),('shell','wm','density','reset'),('shell','settings','put','global','airplane_mode_on','0'),('shell','svc','wifi','enable'),('shell','svc','data','enable'),('emu','kill')]:cmd(*args)
 print('Owned emulator geometry/network restored and emulator stopped.')
if __name__=='__main__':{'normal':normal,'probe':probe,'cleanup':cleanup}[sys.argv[1]]()
