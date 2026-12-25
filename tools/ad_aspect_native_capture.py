from pathlib import Path
import subprocess,time,sys,json,datetime
adb=r'C:\Users\user\AppData\Local\Android\Sdk\platform-tools\adb.exe'
out=Path('build/reports/ad-aspect-audit-20261126/runtime')
def command(*args): return subprocess.run([adb,*args],capture_output=True,timeout=45)
def screenshot(name):
 with (out/f'{name}.png').open('wb') as f:subprocess.run([adb,'exec-out','screencap','-p'],stdout=f,timeout=45)
def swipe():
 for action,y in [('DOWN',1000),('MOVE',900),('MOVE',700),('MOVE',450),('MOVE',200)]:
  command('shell','input','touchscreen','motionevent',action,'270',str(y));time.sleep(.08)
 command('shell','input','touchscreen','motionevent','UP','270','200')
def wait_ready():
 for _ in range(20):
  log=command('logcat','-d','-s','flutter:I').stdout.decode(errors='replace')
  tail=log[log.rfind('ASPECT_STAGE '):]
  if '[RESP] POST /api/v1/ads/decision/' in tail:return
  time.sleep(1)
def stage(name):
 command('shell','input','tap','250','100');wait_ready();time.sleep(1)
 if name!='bottom_sticky':swipe()
 time.sleep(2);screenshot(name)
def record_three_d():
 recording=subprocess.Popen([adb,'shell','screenrecord','--time-limit','30','--bit-rate','2000000','--size','540x1200','/sdcard/aspect-three-d.mp4'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 time.sleep(3)
 for action,x in [('DOWN',270),('MOVE',305),('MOVE',440)]:command('shell','input','touchscreen','motionevent',action,str(x),'650');time.sleep(.15)
 screenshot('three_d-drag-right')
 command('shell','input','touchscreen','motionevent','MOVE','170','650');time.sleep(.3);screenshot('three_d-drag-left')
 command('shell','input','touchscreen','motionevent','UP','170','650');time.sleep(1);screenshot('three_d-settled')
 recording.wait(timeout=40)
 command('pull','/sdcard/aspect-three-d.mp4',str(out/'three_d-motion.mp4'))
def record_video(name):
 remote=f'/sdcard/aspect-{name}.mp4'
 recording=subprocess.Popen([adb,'shell','screenrecord','--time-limit','20','--bit-rate','2000000','--size','540x1200',remote],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 stage(name)
 time.sleep(3);screenshot(name+'-later')
 recording.wait(timeout=35)
 command('pull',remote,str(out/(name+'-playback.mp4')))
if __name__=='__main__':
 name=sys.argv[1]
 if name.startswith('video_'):record_video(name)
 else:stage(name)
 if name=='three_d':record_three_d()
 log=command('logcat','-d','-s','flutter:I').stdout;(out/'flutter.log').write_bytes(log)
 print(json.dumps({'capture':name,'timestamp':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5,minutes=30))).isoformat()}))
