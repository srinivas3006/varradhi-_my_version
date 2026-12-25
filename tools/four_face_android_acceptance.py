"""Native rendering of embedded synthetic textures; no delivery or billing events."""
import json
import hashlib
import re
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime

root = Path(__file__).resolve().parent.parent
out = root / 'build/reports/ads-four-face-integration-20261202/android'
out.mkdir(exist_ok=True)
adb = 'C:/Users/user/AppData/Local/Android/Sdk/platform-tools/adb.exe'
prefix = [adb, '-s', 'emulator-5580']
def command(*args, timeout=60):
    return subprocess.run(prefix+list(args), capture_output=True, timeout=timeout)
def screenshot(name):
    result = command('exec-out','screencap','-p')
    assert result.returncode == 0
    (out/name).write_bytes(result.stdout)
status = {'environment':'API36 x86_64 read-only Android emulator',
          'physical_device_acceptance':'pending', 'inventory':'embedded synthetic artwork',
          'commercial_events_sent':0, 'production_requests':0, 'test':'native media renderer only'}
try:
    deadline = time.monotonic()+300
    while time.monotonic() < deadline:
        if command('shell','getprop','sys.boot_completed').stdout.strip() == b'1':
            break
        time.sleep(2)
    else:
        raise RuntimeError('Emulator did not finish booting within 300 seconds')
    command('shell','cmd','connectivity','airplane-mode','enable')
    command('shell','svc','wifi','disable')
    command('shell','svc','data','disable')
    apk = out.parent/'four-face-synthetic-debug.apk'
    expected_hash = hashlib.sha256(apk.read_bytes()).hexdigest()
    def installed_matches():
        path = command('shell','pm','path','com.varadhi',timeout=30).stdout.decode(errors='replace').strip()
        if not path.startswith('package:'): return False
        check = command('shell','sha256sum',path.splitlines()[0].removeprefix('package:'),timeout=120)
        return check.stdout.decode(errors='replace').startswith(expected_hash)
    if not installed_matches():
        if '--installed-only' in sys.argv:
            raise RuntimeError('Final installed-APK verification failed; installation was not repeated')
        install = command('install','--no-streaming','-r','-d',str(apk),timeout=180)
        status['install'] = install.stdout.decode(errors='replace').strip()
        assert install.returncode == 0, 'Synthetic harness installation failed'
    assert installed_matches(), 'Refusing to launch anything except the exact synthetic APK'
    status['installed_apk_sha256'] = expected_hash
    badging=subprocess.run(['C:/Users/user/AppData/Local/Android/Sdk/build-tools/36.0.0/aapt.exe',
        'dump','badging',str(apk)],capture_output=True,text=True,check=True).stdout
    activity=re.search(r"launchable-activity: name='([^']+)'",badging).group(1)
    component='com.varadhi/'+activity
    status['launch_component']=component
    def launch():
        result=command('shell','am','start','-W','-n',component)
        text=result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace')
        if result.returncode != 0 or 'Error:' in text:
            (out/'failed-launch.txt').write_text(text)
            raise RuntimeError('Native activity failed to start; see failed-launch.txt')
        return text
    command('shell','settings','put','system','show_touches','1')
    command('shell','am','force-stop','com.varadhi')
    command('logcat','-c')
    launch()
    time.sleep(8)
    screenshot('native-start.png')
    recording = subprocess.Popen(prefix+['shell','screenrecord','--time-limit','28','/sdcard/four-face-synthetic.mp4'],
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for index in range(4):
        time.sleep(3)
        screenshot(f'native-pose-{index}.png')
    recording.wait(timeout=40)
    command('pull','/sdcard/four-face-synthetic.mp4',str(out/'native-two-revolutions.mp4'))
    command('shell','input','swipe','850','1100','180','1100','700')
    time.sleep(2)
    screenshot('native-drag-left.png')
    command('shell','input','swipe','180','1100','850','1100','700')
    time.sleep(2)
    screenshot('native-drag-right.png')
    command('shell','input','keyevent','3')
    time.sleep(2)
    launch()
    time.sleep(3)
    screenshot('native-resume.png')
    restarts=[]
    for cycle in range(30):
        command('shell','am','force-stop','com.varadhi')
        started=launch()
        restarts.append({'cycle':cycle+1,'timestamp':datetime.now().astimezone().isoformat(),
                         'activity_result':started.strip()})
    time.sleep(2)
    screenshot('native-restart-30.png')
    status['native_force_stop_restart_cycles']=len(restarts)
    (out/'restart-cycles.json').write_text(json.dumps(restarts,indent=2))
    logs = command('logcat','-d','-s','flutter:E','AndroidRuntime:E').stdout
    (out/'native-errors.log').write_bytes(logs)
    status['renderer_exercised'] = True
    status['error_log_bytes'] = len(logs)
    status['limitations'] = ['Debug build; no profile performance certification',
        'Embedded image loader; not CDN/download/cache or ledger end-to-end acceptance',
        'Native screenshots require visual review; no automatic commercial certification']
except Exception as error:
    status['renderer_exercised'] = False
    status['blocker'] = str(error)
finally:
    previous = out/'acceptance.json'
    if previous.exists():
        (out/f'previous-attempt-{int(time.time())}.json').write_bytes(previous.read_bytes())
    (out/'acceptance.json').write_text(json.dumps(status,indent=2))
    print(json.dumps(status,indent=2))
