from pathlib import Path
import time,subprocess,json,datetime
from ad_aspect_native_capture import command,swipe,screenshot,wait_ready,out,adb
for _ in range(6):
 command('shell','input','tap','250','100');wait_ready();time.sleep(.3)
recording=subprocess.Popen([adb,'shell','screenrecord','--time-limit','60','--bit-rate','2000000','--size','540x1200','/sdcard/aspect-portrait-long.mp4'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
swipe();start=time.monotonic();verified=False
while time.monotonic()-start<45:
 log=command('logcat','-d','-s','flutter:I').stdout.decode(errors='replace')
 tail=log[log.rfind('ASPECT_STAGE 5 '):]
 if any('controlled-aspect-5' in line and 'video_start' in line for line in tail.splitlines()):
  screenshot('video_portrait');time.sleep(3);screenshot('video_portrait-later');verified=True;break
 time.sleep(2)
if not verified:screenshot('video_portrait-timeout-poster-only')
recording.wait(timeout=65)
command('pull','/sdcard/aspect-portrait-long.mp4',str(out/'video_portrait-playback-long.mp4'))
(out/'portrait-attempt.json').write_text(json.dumps({'native_video_start_observed':verified,'wait_limit_seconds':45,'time':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5,minutes=30))).isoformat(),'evidence':'video_portrait-playback-long.mp4','note':'Only video_start plus a changing encoded timestamp is playback proof; a loading spinner or poster is not.'},indent=2))
(out/'flutter-final.log').write_bytes(command('logcat','-d','-s','flutter:I').stdout)
print(json.dumps({'portrait_video_start':verified}))

