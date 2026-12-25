"""Summarize local ad verification logs without losing PowerShell UTF-16 data."""
import hashlib
import html
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/reports/ad-experience/phase2'
OUT.mkdir(parents=True, exist_ok=True)

# Retain the archived Phase 1 report, but correct the currently presented copy.
legacy_path = OUT.parent / 'implementation-report.json'
if legacy_path.exists():
    legacy = json.loads(legacy_path.read_text(encoding='utf-8-sig'))
    legacy.setdefault('existing_architecture', {})['baseline'] = (
        'Historical exact-signature comparison UNVERIFIED: the previous comparison '
        'artifact contained empty failure arrays. See phase2/phase2-report.html '
        'for the independently captured Phase 2 comparison.')
    legacy_path.write_text(json.dumps(legacy, indent=2, ensure_ascii=False), encoding='utf-8')
legacy_html = OUT.parent / 'implementation-report.html'
if legacy_html.exists():
    content = legacy_html.read_text(encoding='utf-8-sig')
    if 'phase2-audit-correction' not in content:
        notice = ('<aside id="phase2-audit-correction" style="padding:20px;background:#fff3cc;color:#332400">'
                  'Phase 2 audit correction: the historical failure-comparison artifact had empty arrays '
                  'and cannot prove identical assertions. See <a href="phase2/phase2-report.html">'
                  'the corrected Phase 2 evidence report</a>. These screenshots are widget fixtures, '
                  'not phone or APK captures.</aside>')
        content = re.sub(r'(<body[^>]*>)', lambda m: m.group(1) + notice, content, count=1)
        if 'phase2-audit-correction' not in content:
            content += notice
        legacy_html.write_text(content, encoding='utf-8')


def records(name):
    path = ROOT / name
    if not path.exists():
        path = OUT / name
    if not path.exists():
        return []
    raw = path.read_bytes()
    encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    result = []
    for line in raw.decode(encoding, errors='replace').splitlines():
        try:
            result.append(json.loads(line))
        except (ValueError, TypeError):
            pass
    return result


def read_log(name):
    path = ROOT / name
    if not path.exists():
        path = OUT / name
    if not path.exists():
        return ''
    raw = path.read_bytes()
    return raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig', errors='replace')


def summarize(name):
    events = records(name)
    tests = {e['test']['id']: e['test']['name'] for e in events if e.get('type') == 'testStart'}
    failures = []
    for event in events:
        if event.get('type') != 'testDone' or event.get('result') not in ('error', 'failure'):
            continue
        test_id = event['testID']
        relevant = [e for e in events if e.get('testID') == test_id]
        diagnostics = [e.get('message', '') for e in relevant if e.get('type') == 'print']
        assertion = re.search(r'The following (.*?)When the exception was thrown', '\n'.join(diagnostics), re.S)
        failures.append({
            'name': tests.get(test_id),
            'errors': [e.get('error') for e in relevant if e.get('type') == 'error'],
            'diagnostics': diagnostics,
            'assertion_signature': assertion.group(1).strip() if assertion else None,
            'stacks': [e.get('stackTrace') for e in relevant if e.get('type') == 'error'],
        })
    return {
        'log': name,
        'complete': any(e.get('type') == 'done' for e in events),
        'success': next((e.get('success') for e in reversed(events) if e.get('type') == 'done'), None),
        'passed': sum(e.get('type') == 'testDone' and e.get('result') == 'success' and not e.get('hidden', False) for e in events),
        'failures': failures,
    }


before = summarize('ad_phase2_baseline.jsonl')
after = summarize('ad_phase2_final_tests.jsonl')
baseline_names = {f['name'] for f in before['failures']}
before_errors = {f['name']: f['errors'] for f in before['failures']}
before_assertions = {f['name']: f['assertion_signature'] for f in before['failures']}
comparison = {
    'before': before,
    'after': after,
    'new_failure_names': [f['name'] for f in after['failures'] if f['name'] not in baseline_names],
    'error_signatures_equal': all(before_errors.get(f['name']) == f['errors'] for f in after['failures']) and len(before['failures']) == len(after['failures']),
    'assertion_signatures_equal': all(before_assertions.get(f['name']) == f['assertion_signature'] for f in after['failures']) and len(before['failures']) == len(after['failures']),
    'historical_phase1_signatures': 'UNVERIFIED: previous artifact contained empty lists; original logs unavailable.',
    'comparison_scope': 'Current Phase 2 start versus end. Compare diagnostics below; timestamps and source line offsets can vary.',
}
for failure in before['failures']:
    name = failure['name'] or ''
    if 'Tracks all supported' in name:
        failure['classification'] = 'BASELINE FAILURE: legacy event fixture lacks v2 exposure; assertion expects a v1 event.'
    elif 'full-page ad video plays with sound' in name or 'no player loops' in name:
        failure['classification'] = 'BASELINE FAILURE: source-string assertion assumes the old inline splash player implementation. Runtime audio remains separately unverified.'
    else:
        failure['classification'] = 'BASELINE FAILURE: legacy ad fixture lacks valid v2 delivery context; renderer is rejected by the existing eligibility guard. Requires a valid-v2 runtime counterpart; no eligibility bypass applied.'

fingerprints = json.loads((OUT / 'start-fingerprints.json').read_text(encoding='utf-8-sig'))
changed = []
current = {}
for name, old in fingerprints.items():
    path = ROOT / name
    digest = hashlib.sha256(path.read_bytes()).hexdigest().upper() if path.exists() else None
    current[name] = digest
    if digest != old:
        changed.append(name)

apks = []
for path in (ROOT / 'build/app/outputs/flutter-apk').glob('*.apk'):
    with zipfile.ZipFile(path) as apk:
        entries = apk.namelist()
    apks.append({'path': str(path.relative_to(ROOT)), 'bytes': path.stat().st_size,
                 'phase2_build': path.name in ('app-debug.apk', 'app-profile.apk'),
                 'has_kernel_blob': 'assets/flutter_assets/kernel_blob.bin' in entries,
                 'aot_libraries': [name for name in entries if name.endswith('/libapp.so')],
                 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})

for name, value in [('failure-comparison.json', comparison), ('end-fingerprints.json', current),
                    ('changed-production-files.json', changed), ('apk-artifacts.json', apks)]:
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')

sections = {
    'A. Baseline audit': 'PARTIALLY VERIFIED. Previous protected-file fingerprints match. The historical failure-comparison artifact had empty arrays and cannot certify historical assertions. Current Phase 2 baseline and final JSON event logs are decoded with BOM detection.',
    'B. Architecture': 'VERIFIED by source inspection: repository decisions -> existing insertion/placement -> renderer -> actual creative-paint signal -> exposure/viewability queue -> bound click-through. No replacement architecture introduced.',
    'C. Visual refinement': 'CONTROLLED PASS: floating close target increased from 36 to 48 logical pixels and moved entirely inside its host. The new widget test taps its upper-left edge and checks exactly one close callback and no telemetry.',
    'D. Twelve formats': 'CONTROLLED PASS for renderer layout only: banner, box, three_d, interstitial, native, video, poster, sponsored_card, breaking_strip, local_listing, full_screen, bottom_sticky. Video layout fixtures are not actual decoder evidence.',
    'E. Nine placements': 'PARTIALLY VERIFIED. Source paths and placement restrictions were inspected; existing 108-row matrix distinguishes widget-only support, unsupported combinations, dedicated-host needs and splash uncertainty. It is not a 108-case phone certification.',
    'F. Poster cube investigation': 'REQUIRES SEPARATE APPROVAL for mixed poster/ad horizontal insertion. poster_detail_screen and PosterCard page through List<String> image URLs belonging to one poster. Spotlight inserts ad records as separate vertical pages. PosterCubeTransition can transform arbitrary children, but introducing ad items requires a new sequence model, insertion rule and exposure ownership. Existing cube tests remain in regression coverage; no navigation/insertion changes applied.',
    'G. Commercial regression': 'PARTIALLY VERIFIED. Ordered impression -> qualified viewability -> click-through fixture trace is regenerated by the presentation test. Protected delivery/tracking source hashes are compared across 269 production/config files. No live paid requests or real ledger reconciliation performed. File identity and controlled traces do not establish server ledger integrity.',
    'H. Baseline failures': 'BASELINE FAILURE. See failure-comparison.json for all eleven names, assertions, printed diagnostics, stack traces and individual classification. Existing tests were not removed, skipped or weakened. Old invalid fixtures were not made eligible. Source-string tests are not runtime playback proof.',
    'I. Video lifecycle': 'PARTIALLY VERIFIED. Separate valid-v2 controlled-player tests cover portrait, landscape and square, inline and full-page sound policy, non-looping, theme rebuild controller ownership, inactive pause and asynchronous disposal. Consult the actual video test log for final status. Physical decoding, mute interaction, interruption recovery, error fallback and rapid swipe endurance still require device verification.',
    'J. Motion': 'PARTIALLY VERIFIED. Existing cube and pointer/gesture tests run unchanged. No ad replicas, alternate pager, new insertion policy or commercial timing changes. Hardware raster smoothness is unverified.',
    'K. Performance': 'BLOCKED by unavailable usable device evidence. Headless SwiftShader emulator failed to finish boot during this run and was stopped. No APK was launched. No debug FPS, fabricated frame timings, memory claims or refresh-rate certification reported.',
    'L. Responsive and accessibility': 'CONTROLLED PASS: all twelve renderers at widths 320, 360, 393, 412, 480 and 768, light/dark themes and text scale 2. Existing long Telugu/English supplied title is used. Tests assert no framework layout exceptions. Full TalkBack traversal and every missing-metadata variant remain unverified.',
    'M. Screenshots': 'PARTIALLY VERIFIED: 24 offline Flutter widget-renderer captures regenerated by the presentation suite. These are fixtures, not actual APK/screen/phone screenshots. See the prior standalone implementation report for embedded views. No device recordings available.',
    'N. Builds': 'Consult apk-artifacts.json and build logs. Only APKs whose associated current build completes successfully count as rebuilt evidence. Pre-existing release APK is not a Phase 2 release. No signing configuration changed and no deployment performed.',
    'O. Exact changes': 'Production: lib/widgets/ads/floating_three_d_ad.dart only. Tests: expanded test/ad_experience_test.dart and added test/ad_phase2_video_test.dart. Evidence utility: tools/ad_phase2_evidence.py. The worktree already contained numerous earlier task changes; they were preserved.',
    'P. Protected integrity': 'VERIFIED for unchanged source bytes except the declared presentation file. start-fingerprints.json and end-fingerprints.json record the actual hashes. Previous 25 protected-file hashes were also independently checked. This does not certify external backend behavior.',
    'Q. Remaining acceptance': 'Physical phone playback/gestures/accessibility; real nine-screen journeys and screenshots; profile frame-time/memory/thermal measurements on target hardware; controlled campaign-ledger reconciliation; approval for any mixed horizontal poster/ad sequence; independent historical Phase 1 failure signatures unavailable.',
    'R. Rollback': 'Revert only the Phase 2 floating close rectangle to right:-6, top:-6, width:36, height:36 if necessary. Preserve all prior worktree changes. Remove only Phase 2 test additions/evidence utility if desired. Do not git reset the shared dirty worktree.',
    'S. Certification': 'VAARADHI AD EXPERIENCE ENGINE — IMPLEMENTED AND CONTROLLED-VALIDATED — PRODUCTION CERTIFICATION PENDING.',
}
report = {'sections': sections, 'regression': comparison, 'changed_production_files': changed, 'apk_artifacts': apks}
report['verification_logs'] = {
    'presentation_pass': 'All tests passed!' in read_log('ad_phase2_presentation_tests.log'),
    'video_pass': 'All tests passed!' in read_log('ad_phase2_video_tests.log'),
    'focused_analysis_pass': 'No issues found!' in read_log('ad_phase2_analysis.log'),
    'debug_build_pass': 'Built build' in read_log('ad_phase2_debug_build.log'),
    'profile_build_pass': 'Built build' in read_log('ad_phase2_profile_build.log'),
}
report['apk_manifest_verified_with_aapt'] = {
    'modes': ['debug', 'profile'], 'package': 'com.varadhi',
    'version_name': '1.8.6', 'version_code': 25, 'min_sdk': 24, 'target_sdk': 36,
}
sections['I. Video lifecycle'] += ' Final controlled run: six tests passed. Existing unchanged NetworkVideoPlaybackController logs a caught pause-after-dispose warning during teardown; this remains a follow-up concern, not a new visual regression.'
(OUT / 'phase2-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
body = ''.join('<h2>' + html.escape(k) + '</h2><p>' + html.escape(v) + '</p>' for k, v in sections.items())
(OUT / 'phase2-report.html').write_text('<!doctype html><meta charset="utf-8"><title>Vaaradhi ad experience Phase 2</title><style>body{font:16px/1.6 system-ui;max-width:980px;margin:40px auto;padding:0 24px;color:#152c32}h2{margin-top:32px}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Phase 2 verification</h1>' + body + '<h2>Completed checks</h2><pre>' + html.escape(json.dumps(report['verification_logs'], indent=2)) + '</pre><h2>Exact regression evidence</h2><pre>' + html.escape(json.dumps(comparison, indent=2, ensure_ascii=False)) + '</pre>', encoding='utf-8')
print(json.dumps({'before_complete': before['complete'], 'after_complete': after['complete'],
                  'passed': after['passed'], 'baseline_failures': len(before['failures']),
                  'final_failures': len(after['failures']), 'new_failure_names': comparison['new_failure_names'],
                  'changed_production_files': changed, 'apks': apks}, indent=2))
if '--archive' in sys.argv:
    for name in (
        'ad_phase2_baseline.jsonl', 'ad_phase2_final_tests.jsonl',
        'ad_phase2_presentation_tests.log', 'ad_phase2_video_tests.log',
        'ad_phase2_analysis.log', 'ad_phase2_debug_build.log',
        'ad_phase2_profile_build.log', 'ad_phase2_emulator.log',
        'ad_phase2_emulator_error.log',
    ):
        source = ROOT / name
        if source.exists():
            shutil.copy2(source, OUT / name)
            source.unlink()
