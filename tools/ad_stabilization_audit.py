"""Read-only production acceptance audit; all test traffic is intercepted."""
from pathlib import Path
import datetime as dt
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIOR = ROOT / 'build/reports/ad-final-acceptance-20261126'
ASPECT = ROOT / 'build/reports/ad-aspect-audit-20261126'
OUT = ROOT / 'build/reports/ad-stabilization-20261126'
OUT.mkdir(parents=True, exist_ok=True)
FLUTTER = Path('C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin/flutter.bat')
DART = FLUTTER.parent / 'cache/dart-sdk/bin/dart.exe'
ADB = Path('C:/Users/user/AppData/Local/Android/Sdk/platform-tools/adb.exe')
STATUS = 'VAARADHI ADVERTISING SYSTEM — EMULATOR VERIFIED — REMAINING PRODUCTION ACCEPTANCE GATES PENDING.'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def doc(name, value):
    (OUT / name).write_text(value.strip() + '\n', encoding='utf-8')


def baseline_suites():
    return [p for p in load(PRIOR / 'check-results.json')[0]['command'] if p.startswith('test/')]


def sources():
    paths = list(load(PRIOR / 'source-integrity.json')['changed_this_audit'])
    paths += list(load(PRIOR / 'session-start-sha256.json'))
    paths += baseline_suites()
    paths += ['test/ad_stabilization_commercial_test.dart']
    return {p: sha(ROOT / p) for p in sorted(set(paths)) if (ROOT / p).is_file()}


def snapshot():
    save('source-baseline.json', sources())
    save('baseline-evidence.json', {p.relative_to(PRIOR).as_posix(): sha(p)
         for p in PRIOR.rglob('*') if p.is_file()})
    result = subprocess.run([str(ADB), 'devices', '-l'], capture_output=True, text=True)
    doc('adb-devices.txt', result.stdout + result.stderr)
    save('device-discovery.json', {'checked_at': dt.datetime.now().astimezone().isoformat(),
         'exit_code': result.returncode,
         'attached': [s for s in result.stdout.splitlines()[1:] if s.strip()],
         'installed': False, 'uninstalled': False, 'data_cleared': False})
    apk = load(PRIOR / 'new-apk.json')
    apk['verified_at'] = dt.datetime.now().astimezone().isoformat()
    apk['current_sha256'] = sha(Path(apk['path']))
    apk['matches'] = apk['sha256'] == apk['current_sha256']
    assert apk['matches']
    save('apk-verification.json', apk)
    print('Baseline, APK SHA256 and current Android discovery recorded.')


def machine_results(name):
    suites, tests, done, errors = {}, {}, {}, []
    for line in (OUT / name).read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        typ = event.get('type')
        if typ == 'suite':
            suites[event['suite']['id']] = event['suite']['path']
        elif typ == 'testStart':
            tests[event['test']['id']] = event['test']
        elif typ == 'testDone':
            done[event['testID']] = event
        elif typ == 'error':
            errors.append(event)
    results = []
    for identity, result in done.items():
        if result.get('hidden') or identity not in tests:
            continue
        test = tests[identity]
        name = test['name']
        if name in {'(setUpAll)', '(tearDownAll)'} or name.startswith('loading '):
            continue
        path = Path(suites[test['suiteID']]).resolve().relative_to(ROOT).as_posix()
        results.append({'suite': path, 'name': name, 'result': result['result'],
                        'skipped': result.get('skipped', False)})
    return {'tests': sorted(results, key=lambda r: (r['suite'], r['name'])), 'errors': errors,
            'passed': sum(r['result'] == 'success' and not r['skipped'] for r in results),
            'failed': sum(r['result'] != 'success' for r in results),
            'skipped': sum(r['skipped'] for r in results)}


def checks(only_extra=False):
    suites = baseline_suites()
    prior_scope = load(PRIOR / 'check-results.json')[1]['command'][2:]
    commands = [
        ('baseline-machine.jsonl', [str(FLUTTER), 'test', '--no-pub', '--machine', *suites]),
        ('commercial-machine.jsonl', [str(FLUTTER), 'test', '--no-pub', '--machine',
                                    'test/ad_stabilization_commercial_test.dart']),
        ('analysis.log', [str(DART), 'analyze', *prior_scope, 'test/ad_stabilization_commercial_test.dart']),
    ]
    results = load(OUT / 'check-results.json')[:1] if only_extra else []
    if only_extra:
        commands = commands[1:]
    for file, command in commands:
        started = dt.datetime.now().astimezone().isoformat()
        with (OUT / file).open('w', encoding='utf-8') as f:
            result = subprocess.run(command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
        item = {'log': file, 'command': command, 'exit_code': result.returncode,
                'started_at': started, 'finished_at': dt.datetime.now().astimezone().isoformat()}
        if file.endswith('.jsonl'):
            data = machine_results(file)
            save(file.replace('.jsonl', '-results.json'), data)
            item.update({k: data[k] for k in ('passed', 'failed', 'skipped')})
        results.append(item)
        save('check-results.json', results)
        print(json.dumps(item), flush=True)
    return max(r['exit_code'] for r in results)


def report():
    checks = load(OUT / 'check-results.json')
    assert all(r['exit_code'] == 0 for r in checks), 'Resolve or disclose failed checks before acceptance.'
    baseline = load(OUT / 'baseline-machine-results.json')
    assert baseline['passed'] == 189 and not baseline['failed'] and not baseline['skipped']
    initial = load(OUT / 'source-baseline.json')
    # Newly authored test harness iterations are not baseline product/test edits.
    initial.pop('test/ad_stabilization_commercial_test.dart', None)
    current = sources()
    current.pop('test/ad_stabilization_commercial_test.dart', None)
    modified = [p for p in sorted(set(initial) | set(current)) if initial.get(p) != current.get(p)]
    assert not modified, modified
    evidence_start = load(OUT / 'baseline-evidence.json')
    assert all(sha(PRIOR / p) == digest for p, digest in evidence_start.items())
    save('protected-functionality.json', {'checked_files': len(current), 'modified': modified,
         'production_changes': [], 'baseline_test_sources_unchanged': True,
         'prior_acceptance_evidence_unchanged': True,
         'source_hashes': current,
         'commercial_qualifiers': 'Exact source identity protects selection, requests, order, tracking, playback, duration, CTA, Skip and navigation; controlled tests are additional evidence, not live ledger proof.'})
    old_log = (PRIOR / 'tests.log').read_text(encoding='utf-8')
    recovered = {(f, n) for f, n in re.findall(
        r'^\d+:\d+ \+\d+(?: -\d+)?: .*?/(test/[^:]+): (.+)$', old_log, re.M)
        if n not in {'(setUpAll)', '(tearDownAll)'}}
    identities = {(r['suite'], r['name']) for r in baseline['tests']}
    fresh_suite_paths = {r['suite'] for r in baseline['tests']}
    assert fresh_suite_paths == set(baseline_suites())
    missing = sorted(recovered - identities)
    assert not missing, missing
    save('baseline-189-comparison.json', {
        'prior_reported_passes': 189, 'fresh_passes': baseline['passed'],
        'same_15_suite_paths': fresh_suite_paths == set(baseline_suites()),
        'all_existing_suite_sources_unchanged': True,
        'prior_expanded_log_recoverable_identities': len(recovered),
        'recovered_names_missing_now': missing,
        'fresh_full_identity_manifest': 'baseline-machine-results.json',
        'limitation': 'Prior parallel expanded reporter exposes only 122 unique case identities. All 122 match; the complete original 189-case identity manifest did not exist. Same source hashes and suite list plus fresh 189 successes support continuity; no invented historical identities.'})
    for file in ['creative-compatibility.json', 'format-placement-108.csv', 'format-placement-108.json',
                 'runtime-asset-verification.json', 'backend-upload-cdn-report.md',
                 'portrait-video-limitation.md', '3d-and-sticky-regression.md']:
        shutil.copy2(PRIOR / file, OUT / file)
    # Existing media URLs are relative to report folders at the same depth.
    doc('physical-device-acceptance.md', (PRIOR / 'physical-device-checklist.md').read_text(encoding='utf-8') + '''

## Current stabilization audit

See current device-discovery.json and adb-devices.txt: no device is attached. APK hash was independently rechecked before any possible installation. No application was installed, uninstalled, replaced, launched, or cleared. Do not overwrite com.varadhi on a future phone without confirming it is an authorized test installation and checking version/signature; do not clear data or uninstall to bypass signing conflicts. Record existing package identity and preserve user data. Use approved non-billable inventory only.
''')
    doc('performance-certification.md', (PRIOR / 'performance-profiling-report.md').read_text(encoding='utf-8') + '''

## Existing profile configuration and current evidence

android/app/src/profile/AndroidManifest.xml retains its existing INTERNET permission; no manifest/build configuration changed. No physical Android target is attached and no profile run was performed. Startup, news/ad-heavy scrolling, immersive images, 3D automatic/manual rotation, poster navigation, videos, Home sticky, Spotlight and extended browsing all remain UNMEASURED IN PROFILE MODE. Peak texture memory, decode latency, CPU/GPU workload and before/after equivalent-condition traces are unavailable. The existing debug data is retained only as diagnostics.

Do not install a profile variant over a production package to obtain data. Use an authorized test device and approved non-billable fixture setup, preserve signing/data, record tool/APK identity, and compare to the unchanged baseline under the same screen/network/thermal conditions. Capture separate UI/raster distributions and over-budget frame fractions, process/texture/cache peaks, cold/warm decodes and teardown snapshots. No confirmed presentation bottleneck was established, so no speculative image-cache or rendering optimization was made.
''')
    sdk_mode_source = FLUTTER.parent.parent / 'packages/flutter_tools/lib/src/build_info.dart'
    mode_text = sdk_mode_source.read_text(encoding='utf-8')
    match = re.search(r'bool isEmulatorBuildMode\(BuildMode mode\) \{[^}]+\}', mode_text)
    save('profile-configuration.json', {
        'existing_profile_manifest': 'android/app/src/profile/AndroidManifest.xml',
        'manifest_sha256': sha(ROOT / 'android/app/src/profile/AndroidManifest.xml'),
        'sdk_mode_source': str(sdk_mode_source), 'sdk_mode_sha256': sha(sdk_mode_source),
        'sdk_emulator_mode_check': match.group(0) if match else 'Not found; do not infer supported modes.',
        'physical_target_present': False, 'profile_execution_performed': False,
        'configuration_changed': False,
    })
    with (OUT / 'performance-certification.md').open('a', encoding='utf-8') as f:
        f.write('\nThe installed Flutter tool source (`build_info.dart`, `isEmulatorBuildMode`) returns true only for BuildMode.debug. The prior emulator therefore does not provide a supported profile target with this tool configuration. See profile-configuration.json for the exact source/hash. No emulator was started to manufacture profile measurements.\n')
    save('performance-results.json', {'status': 'PENDING — NO SUPPORTED CONNECTED PROFILE TARGET',
        'measurements': [{'workload': work, 'ui_frame_ms': None, 'raster_frame_ms': None,
                          'jank_fraction': None, 'process_memory_bytes': None,
                          'peak_texture_bytes': None, 'decode_ms': None,
                          'cpu_gpu_workload': None, 'status': 'NOT MEASURED'}
                         for work in ['startup', 'news_feed_scrolling', 'ad_heavy_scrolling',
                                      'fullscreen_ads', '3d_automatic_rotation', '3d_manual_dragging',
                                      'poster_navigation', 'video_playback', 'home_bottom_sticky',
                                      'spotlight_ads', 'extended_browsing', 'controller_cleanup']],
        'debug_values_substituted': False, 'performance_claim_fps': None})
    technical = (PRIOR / 'admin-creative-upload-specification.md').read_text(encoding='utf-8')
    technical += '''

## Stabilization clarification

Recommended dimensions are creative design guidance, not verified upload limits. The existing Spotlight anchored banner/strip host has a 40% viewport height budget for legacy artwork; its full image remains contained and at least 60% of the bounded reading viewport remains available. Very tall artwork may therefore display narrow: use the recommended 4:1 banner or 8:1 strip instead. No change was made in this audit. Upload-size/MIME/pixel restrictions, video rotation metadata preservation and production source-to-CDN equivalence remain pending.
'''
    doc('admin-technical-specification.md', technical)
    rows = load(OUT / 'creative-compatibility.json')['formats']
    short = ['# Admin quick guide — creative preparation', '',
             '**Use these as recommended design sizes. Production upload limits are not yet verified.**', '',
             '| Ad format | Recommended pixels |', '|---|---:|']
    for row in rows:
        w, h = row['recommended_dimensions']
        short.append(f'| {row["format"]} | {w}×{h} |')
    short += ['', '- PNG images and MP4 H.264/AAC videos were tested in the APK using local fixtures. Confirm server acceptance before publishing uploads; no maximum MB value is certified.',
              '- Use landscape video for inline cards. Portrait files play in immersive hosts; inline portrait stays inside 16:9.',
              '- 3D uses one selected image repeated across faces. Different creative images on each face are unsupported.',
              '- Bottom sticky belongs on Home and stays absent from Spotlight. Use the 5:1 design; keep close/disclosure areas clear.',
              '- Keep important text inset and away from overlay controls; preview each placement. An 8–10% starting inset is guidance, not a universal safe-area guarantee.',
              '- Home Top supports banner/strip; Category banner/box/native/video; UGC banner/box/native; Video Feed banner/video; Article End banner/box/native. Inside Article selects banner. Other hosts require the detailed matrix.',
              '- Use the detailed technical specification and 108-pair matrix for placement limits. Do not activate unsupported combinations.',
              '- Physical-phone, upload/CDN and profile performance acceptance are pending. No release approval is implied.']
    doc('admin-quick-guide.md', '\n'.join(short))
    before = load(ASPECT / 'before/commercial-trace.json')
    after = load(ASPECT / 'after/commercial-trace.json')
    assert before == after
    commercial = load(OUT / 'commercial-controlled-traces.json')
    save('commercial-regression.json', {'prior_equivalent_image_traces_equal': True,
        'before': before, 'after': after, 'additional_controlled_traces': commercial,
        'live_paid_events_sent': False,
        'qualifiers': 'All added traces use intercepted fixture requests. No real campaign ownership or durable-ledger certification. No production source changed; the same preexisting video qualification and tracking code remain in use.'})
    apk = load(OUT / 'apk-verification.json')
    assert sha(Path(apk['path'])) == apk['sha256']
    limitations = ['No connected physical Android target; manual checklist supplied.',
                  'React/Django upload validators, processing jobs, S3/CDN configuration and approved source/delivered asset pairs unavailable. Exact upload limits, MIME/orientation and end-to-end dimension preservation remain unverified.',
                  'No profile measurements or representative-hardware FPS, peak texture memory, decode/cache/GPU or extended-browsing certification.',
                  '13 prior controlled emulator captures are retained evidence, not fresh physical certification; runtime acceptance is scoped to captured hosts, not all 108 pairs.',
                  'Inline portrait remains contained in a 16:9 frame; 3D uses one repeated creative.',
                  'Prior expanded log recoverable identities are incomplete; all 122 recoverable names match the new full 189-case manifest.',
                  'No live paid ledger/campaign acceptance; commercial traces are controlled local evidence.']
    summary = {'status': STATUS, 'audited_at': dt.datetime.now().astimezone().isoformat(),
               'format_count': 12, 'dimension_count': 13, 'matrix_pairs': 108,
               'production_files_modified': [], 'tests_modified_or_weakened': [],
               'baseline': {'passed': baseline['passed'], 'suite_count': 15},
               'additional_tests': load(OUT / 'commercial-machine-results.json')['passed'],
               'analysis_exit_code': checks[-1]['exit_code'], 'apk': apk,
               'limitations': limitations,
               'files_added': ['test/ad_stabilization_commercial_test.dart', 'tools/ad_stabilization_audit.py', OUT.relative_to(ROOT).as_posix() + '/*'],
               'release_or_deployment': False}
    save('acceptance-summary.json', summary)
    doc('rollback.md', '''# Exact change scope and rollback

No production source, existing tests, dependencies, backend, admin, API, AWS configuration or historical live-acceptance records changed. Added only test/ad_stabilization_commercial_test.dart, tools/ad_stabilization_audit.py and this report directory. Existing tests regenerate controlled fixture outputs in earlier audit/experience directories; prior acceptance documents remain hash-identical. The named normal debug APK is retained byte-identical; no rebuild or release was necessary.

To remove this audit, check for later edits and remove only its added test, tool and report files. Preserve previous audit folders and APKs. Rollback of earlier presentation work follows the prior acceptance report's presentation-correction.patch and before/ snapshots, only after checking current hashes and later user changes. Never reset the whole workspace, clear device data or replace live evidence with fixture IDs.
''')
    doc('test-harness-notes.md', '''# Additional commercial test harness

The first added 3D gesture test failed because it measured the initial touch-slop acceptance sample as a rotation update. Flutter starts the drag at that sample; a subsequent movement is needed to test angular direction. The harness now explicitly crosses touch slop before measuring the next movement. Both direction assertions and duplicate-event assertions are retained. No production implementation or existing 189-case test was altered. Initial logs/results are preserved as commercial-machine-initial.jsonl and commercial-machine-initial-results.json. The fresh additional-test run verifies the corrected input sequence.
''')
    links = ['acceptance-summary.json', 'creative-compatibility.json', 'format-placement-108.csv',
             'format-placement-108.json', 'physical-device-acceptance.md', 'backend-upload-cdn-report.md',
             'performance-certification.md', 'profile-configuration.json', 'performance-results.json',
             'commercial-regression.json', 'commercial-controlled-traces.json',
             'baseline-189-comparison.json', 'baseline-machine-results.json', 'commercial-machine-results.json',
             'check-results.json', 'analysis.log', 'test-harness-notes.md', 'protected-functionality.json', 'runtime-asset-verification.json',
             'admin-quick-guide.md', 'admin-technical-specification.md', 'portrait-video-limitation.md',
             '3d-and-sticky-regression.md', 'apk-verification.json', 'rollback.md']
    body = '<!doctype html><meta charset="utf-8"><title>Vaaradhi stabilization acceptance</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 18px;color:#20232b}img{max-width:200px;max-height:440px}figure{display:inline-block;vertical-align:top;margin:10px}.pending{background:#fff0cc;padding:16px}code{word-break:break-all}</style>'
    body += '<h1>Advertising system stabilization</h1><p class="pending"><b>' + html.escape(STATUS) + '</b></p>'
    body += f'<p>No production correction required or made. The unchanged 15-suite baseline passed all 189 cases; {summary["additional_tests"]} additional controlled commercial tests passed. Analysis is clean. The named debug APK remains byte-identical, signature/build evidence is retained, and it was not installed or released. All prior acceptance document hashes match.</p>'
    body += '<h2>Evidence package</h2><ul>' + ''.join(f'<li><a href="{p}">{p}</a></li>' for p in links) + '</ul>'
    body += '<p><a href="../../app/outputs/flutter-apk/' + Path(apk['path']).name + '">Existing verified normal debug APK</a><br>SHA256 <code>' + apk['sha256'] + '</code></p>'
    body += '<h2>All 13 creative dimensions — prior actual emulator evidence</h2><p>The machine-readable dimension report distinguishes source/decoded geometry, fitting, overlays and placement scope. These are prior controlled Android route captures; no new physical screenshots or native recordings were possible in this audit.</p>'
    for row in rows:
        image = row['runtime_capture']
        body += f'<figure><a href="{image}"><img src="{image}" alt="{row["format"]}"></a><figcaption>{row["format"]}: {row["recommended_dimensions"]}</figcaption></figure>'
    body += '<h2>Existing native emulator recordings</h2><ul>'
    for file in ['three_d-motion.mp4', 'video_portrait-playback-long.mp4', 'video_landscape-playback.mp4']:
        body += '<li><a href="../ad-aspect-audit-20261126/runtime/' + file + '">' + file + '</a></li>'
    body += '</ul><h2>Remaining gates</h2><ul>' + ''.join('<li>' + html.escape(s) + '</li>' for s in limitations) + '</ul>'
    doc('acceptance-report.html', body)
    doc('README.md', '# Advertising system stabilization\n\n' + STATUS + '\n\nOpen acceptance-report.html. No production code changed. See admin-quick-guide.md and admin-technical-specification.md. APK identity and all remaining acceptance gates are explicit.\n')
    save('deliverable-manifest.json', {p.name: {'sha256': sha(p), 'bytes': p.stat().st_size}
         for p in sorted(OUT.iterdir()) if p.is_file() and p.name != 'deliverable-manifest.json'})
    print(json.dumps({'baseline_passed': 189, 'additional_passed': summary['additional_tests'],
                      'production_changes': [], 'status': STATUS}))


if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) > 1 else 'report'
    if action == 'snapshot':
        snapshot()
    elif action == 'checks':
        sys.exit(checks())
    elif action == 'checks-extra':
        sys.exit(checks(only_extra=True))
    elif action == 'report':
        report()
    else:
        raise SystemExit('Use snapshot, checks or report.')
