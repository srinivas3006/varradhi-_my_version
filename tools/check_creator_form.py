from pathlib import Path
import subprocess
import json
import hashlib
import re
import sys

out = Path('build/reports/creator-form-redesign')
out.mkdir(parents=True, exist_ok=True)
sdk = Path('C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin')
subprocess.run([str(sdk/'cache/dart-sdk/bin/dart.exe'), 'format',
    'lib/screens/create_post_screen.dart', 'lib/widgets/ugc/creator_form_ui.dart',
    'test/create_post_ui_test.dart'], check=True)
tests = ['test/create_post_ui_test.dart', 'test/ugc_multi_video_test.dart',
         'test/ugc_upload_handover_test.dart', 'test/ugc_handover_alignment_test.dart',
         'test/ugc_phone_verification_test.dart', 'test/post_button_guest_test.dart',
         'test/ugc_verification_memory_test.dart']
if '--ui-only' in sys.argv:
    tests = ['test/create_post_ui_test.dart']
if '--capture-before' in sys.argv:
    screen = Path('lib/screens/create_post_screen.dart')
    current_bytes = screen.read_bytes()
    original_bytes = (out/'create_post_screen.before.dart').read_bytes()
    try:
        screen.write_bytes(original_bytes)
        with (out/'before-capture.log').open('w', encoding='utf-8') as log:
            capture = subprocess.run([str(sdk/'flutter.bat'), 'test', '--no-pub',
                '--dart-define=CAPTURE_PHASE=before', 'test/create_post_ui_test.dart'],
                stdout=log, stderr=subprocess.STDOUT)
    finally:
        assert screen.read_bytes() == original_bytes, 'Screen edited during capture; do not overwrite newer work.'
        screen.write_bytes(current_bytes)
    assert capture.returncode == 0
    print('Before capture complete; redesigned source restored exactly.', flush=True)
results = []
for name, command in [
    ('ui-tests.log' if '--ui-only' in sys.argv else 'tests.log', [str(sdk/'flutter.bat'), 'test', '--no-pub', '--reporter', 'expanded', *tests]),
    ('analysis.log', [str(sdk/'cache/dart-sdk/bin/dart.exe'), 'analyze',
                      'lib/screens/create_post_screen.dart',
                      'lib/widgets/ugc/creator_form_ui.dart', 'test/create_post_ui_test.dart']),
]:
    with (out/name).open('w', encoding='utf-8') as log:
        run = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    results.append({'log': name, 'exit_code': run.returncode, 'command': command})
    (out/'check-results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(name, 'exit', run.returncode, flush=True)
before = json.loads((out/'source-baseline.json').read_text())
differences = [p for p,h in before.items() if hashlib.sha256(Path(p).read_bytes()).hexdigest()!=h]
assert differences == ['lib/screens/create_post_screen.dart'], differences
original = (out/'create_post_screen.before.dart').read_text(encoding='utf-8')
current = Path('lib/screens/create_post_screen.dart').read_text(encoding='utf-8')
methods = ['initState', '_onAppStateChanged', '_onControllerStateChanged',
           '_confirmDiscard', '_onSubmitPressed', '_verifyThenSubmit', '_openVerification',
           '_showMediaPickerSheet', '_buildLoginRequired', '_buildReporterOnboarding',
           '_submitLabel', '_editLocation', 'dispose']
def extract(text, name):
    # Next method boundary is stable in these two versions; braces in strings
    # and Dart interpolation do not affect this method-level comparison.
    match = re.search(r'^  (?:void|String|Widget|Future<[^>]+>) ' + re.escape(name) + r'\(', text, re.M)
    assert match, name
    tail = text[match.start():]
    end = re.search(r'\n  }\n', tail)
    assert end, name
    return re.sub(r'\s+', '', tail[:end.end()])
proof = [{'method': m, 'unchanged': extract(original,m)==extract(current,m)} for m in methods]
video_marker = 'class _VideoFramePreview extends StatefulWidget'
proof.append({'method': 'complete video-preview implementation', 'unchanged':
    re.sub(r'\s+', '', original[original.index(video_marker):]) ==
    re.sub(r'\s+', '', current[current.index(video_marker):])})
assert all(p['unchanged'] for p in proof), proof
(out/'functionality-integrity.json').write_text(json.dumps({
    'existing_production_files_changed': differences,
    'protected_source_files_checked': len(before)-1,
    'protected_source_files_unchanged': True,
    'methods': proof,
    'new_production_component': 'lib/widgets/ugc/creator_form_ui.dart',
    'note': 'Exact source hashes for controllers/repositories/API and whitespace-normalized existing screen actions. UI ordering and layout alone changed.'
}, indent=2), encoding='utf-8')
raise SystemExit(max(r['exit_code'] for r in results))
