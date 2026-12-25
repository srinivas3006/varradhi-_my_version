"""Recheck local ad evidence without backend access or production mutations.

Run `snapshot`, `checks`, then `report`. Checks use intercepted Flutter fixtures.
The existing audit remains the source of Android screenshots and recordings.
"""
from pathlib import Path
import csv
import datetime as dt
import hashlib
import html
import json
import re
import struct
import subprocess
import sys
import shutil
import difflib

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'build/reports/ad-aspect-audit-20261126'
OUT = ROOT / 'build/reports/ad-final-acceptance-20261126'
FLUTTER = Path('C:/Users/user/Downloads/flutter_windows_3.29.3-stable/flutter/bin/flutter.bat')
DART = FLUTTER.parent / 'cache/dart-sdk/bin/dart.exe'
ADB = Path('C:/Users/user/AppData/Local/Android/Sdk/platform-tools/adb.exe')
STATUS = ('VAARADHI AD CREATIVE COMPATIBILITY — EMULATOR VERIFIED — '
          'PHYSICAL DEVICE AND INFRASTRUCTURE VERIFICATION PENDING.')
OUT.mkdir(parents=True, exist_ok=True)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def source_hashes():
    paths = list((ROOT / 'lib').rglob('*.dart'))
    paths += [p for p in (ROOT / 'android').rglob('*')
              if p.is_file() and p.suffix in {'.xml', '.gradle', '.kts', '.kt', '.java'}
              and 'build' not in p.relative_to(ROOT / 'android').parts]
    paths += [ROOT / 'pubspec.yaml', ROOT / 'pubspec.lock',
              ROOT / 'build/reports/ad-live-acceptance.json',
              ROOT / 'build/reports/ad-backend-handover.json']
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(set(paths)) if p.exists()}


def snapshot():
    write('session-start-sha256.json', source_hashes())
    write('prior-evidence-sha256.json', {
        p.relative_to(OLD).as_posix(): sha(p) for p in OLD.rglob('*')
        if p.is_file() and p.suffix in {'.json', '.png', '.mp4', '.log', '.csv', '.html', '.md'}
    })
    result = subprocess.run([str(ADB), 'devices', '-l'], capture_output=True, text=True)
    (OUT / 'adb-devices.txt').write_text(result.stdout + result.stderr, encoding='utf-8')
    write('device-discovery.json', {
        'checked_at': dt.datetime.now().astimezone().isoformat(),
        'exit_code': result.returncode,
        'attached': [line for line in result.stdout.splitlines()[1:] if line.strip()],
        'installed_or_launched': False,
    })
    print('Source/evidence snapshots and Android discovery saved.')


def checks():
    tests = [
        'test/ad_aspect_compatibility_test.dart', 'test/ad_aspect_video_test.dart',
        'test/ad_aspect_commercial_test.dart', 'test/ad_aspect_cube_test.dart',
        'test/ad_aspect_cube_coverage_test.dart', 'test/ad_aspect_home_layout_test.dart',
        'test/ad_aspect_hosts_test.dart', 'test/ad_aspect_failures_test.dart',
        'test/ad_phase2_video_test.dart', 'test/full_screen_ad_test.dart',
        'test/ads_strip_sticky_test.dart', 'test/spotlight_ad_decision_frequency_test.dart',
        'test/feed_ad_placement_test.dart', 'test/ad_experience_test.dart',
        'test/ad_final_spotlight_rail_test.dart',
    ]
    changed = read(OLD / 'files-and-deliverables.json')['production_files_modified']
    scope = changed + ['lib/widgets/ads/video_ad_card.dart', 'lib/widgets/ads/spotlight_ad_page.dart'] + tests
    runs = []
    commands = [
        ('tests.log', [str(FLUTTER), 'test', '--no-pub', '--reporter', 'expanded', *tests]),
        ('analysis.log', [str(DART), 'analyze', *scope]),
    ]
    for name, command in commands:
        started = dt.datetime.now().astimezone().isoformat()
        with (OUT / name).open('w', encoding='utf-8') as f:
            result = subprocess.run(command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
        log = (OUT / name).read_text(encoding='utf-8', errors='replace')
        counts = re.findall(r'\+(\d+)(?:\s+[^:]*)?:.*All tests passed!', log)
        runs.append({'log': name, 'command': command, 'started_at': started,
                     'finished_at': dt.datetime.now().astimezone().isoformat(),
                     'exit_code': result.returncode, 'last_test_count': counts[-1] if counts else None,
                     'tail': log.splitlines()[-3:]})
        write('check-results.json', runs)
        print(json.dumps(runs[-1], ensure_ascii=False), flush=True)
    return max(r['exit_code'] for r in runs)


def build():
    assert all(r['exit_code'] == 0 for r in read(OUT / 'check-results.json')), 'Resolve failed checks first.'
    command = [str(FLUTTER), 'build', 'apk', '--debug', '--target', 'lib/main.dart', '--no-pub']
    with (OUT / 'apk-build.log').open('w', encoding='utf-8') as f:
        result = subprocess.run(command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    assert result.returncode == 0, result.returncode
    target = ROOT / 'build/app/outputs/flutter-apk/vaaradhi-final-ad-acceptance-debug.apk'
    shutil.copy2(target.with_name('app-debug.apk'), target)
    build_tools = Path('C:/Users/user/AppData/Local/Android/Sdk/build-tools/36.0.0')
    verification = {}
    for name, cmd in [
        ('apk-signature.txt', [str(build_tools / 'apksigner.bat'), 'verify', '--verbose', '--print-certs', str(target)]),
        ('apk-badging.txt', [str(build_tools / 'aapt.exe'), 'dump', 'badging', str(target)]),
        ('apk-manifest.txt', [str(build_tools / 'aapt.exe'), 'dump', 'xmltree', str(target), 'AndroidManifest.xml']),
    ]:
        with (OUT / name).open('w', encoding='utf-8') as f:
            verified = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
        verification[name] = verified.returncode
    import zipfile
    with zipfile.ZipFile(target) as z:
        audit_marker = any(b'ASPECT_STAGE' in z.read(n) for n in z.namelist() if n.endswith('.dex'))
    manifest = (OUT / 'apk-manifest.txt').read_text(encoding='utf-8')
    cleartext_disabled = bool(re.search(r'usesCleartextTraffic[^\n]*0x0\b', manifest))
    assert not audit_marker and cleartext_disabled and not any(verification.values())
    write('new-apk.json', {'path': str(target), 'sha256': sha(target), 'bytes': target.stat().st_size,
                          'entrypoint': 'lib/main.dart', 'type': 'normal debug APK, not audit probe',
                          'build_exit_code': result.returncode, 'verification_exit_codes': verification,
                          'audit_stage_marker_present': audit_marker, 'cleartext_disabled': cleartext_disabled})
    print('Normal debug APK built, signed and manifest-verified.', flush=True)


def png_size(path):
    with path.open('rb') as f:
        header = f.read(24)
    assert header[:8] == b'\x89PNG\r\n\x1a\n', path
    return list(struct.unpack('>II', header[16:24]))


def mp4_video_geometry(path):
    """Read ISO-BMFF track display and AVC sample-entry dimensions, without decoding."""
    data = path.read_bytes()

    def boxes(start, end):
        while start + 8 <= end:
            size = int.from_bytes(data[start:start + 4], 'big')
            kind = data[start + 4:start + 8]
            header = 8
            if size == 1:
                size = int.from_bytes(data[start + 8:start + 16], 'big')
                header = 16
            if size == 0:
                size = end - start
            assert size >= header and start + size <= end, path
            yield kind, start + header, start + size
            start += size

    tracks = []
    for kind, begin, end in boxes(0, len(data)):
        if kind != b'moov':
            continue
        for track, ts, te in boxes(begin, end):
            if track != b'trak':
                continue
            result = {}

            def walk(start, stop):
                for typ, bs, be in boxes(start, stop):
                    if typ == b'tkhd':
                        result['track_display_dimensions'] = [
                            int.from_bytes(data[be - 8:be - 4], 'big') / 65536,
                            int.from_bytes(data[be - 4:be], 'big') / 65536]
                    if typ == b'stsd' and data[bs + 12:bs + 16] == b'avc1':
                        result['codec'] = 'avc1/H.264'
                        result['encoded_dimensions'] = list(struct.unpack('>HH', data[bs + 40:bs + 44]))
                    if typ in {b'mdia', b'minf', b'stbl'}:
                        walk(bs, be)
            walk(ts, te)
            if result.get('encoded_dimensions'):
                tracks.append(result)
    assert len(tracks) == 1, path
    return tracks[0]


def doc(name, text):
    (OUT / name).write_text(text.strip() + '\n', encoding='utf-8')


def report():
    assert all(r['exit_code'] == 0 for r in read(OUT / 'check-results.json')), 'Resolve failed checks first.'
    old = read(OLD / 'compatibility-report.json')
    measurements = read(OLD / 'after/measurements.json')
    videos = read(OLD / 'video-geometry.json')
    start = read(OUT / 'session-start-sha256.json')
    now = source_hashes()
    differences = [p for p in sorted(set(start) | set(now)) if start.get(p) != now.get(p)]
    prior = read(OLD / 'current-sha256.json')
    old_differences = [p for p, digest in prior.items()
                       if not (ROOT / p).exists() or sha(ROOT / p) != digest]
    authorized_changes = ['lib/widgets/ads/spotlight_ad_page.dart']
    write('source-integrity.json', {'files_checked': len(now), 'changed_this_audit': differences,
                                   'prior_implementation_hash_mismatches': old_differences,
                                   'production_files_modified_this_audit': differences,
                                   'scope': 'Exact session bytes, preserving all earlier working-tree changes.'})
    assert differences == authorized_changes and old_differences == authorized_changes, (differences, old_differences)
    original = (OUT / 'before/spotlight_ad_page.dart').read_text(encoding='utf-8')
    modified = (ROOT / authorized_changes[0]).read_text(encoding='utf-8')
    doc('presentation-correction.patch', ''.join(difflib.unified_diff(
        original.splitlines(True), modified.splitlines(True),
        fromfile='before/' + authorized_changes[0], tofile='after/' + authorized_changes[0])))
    apk = read(OUT / 'new-apk.json')
    apk_path = Path(apk['path'])
    apk['current_sha256'] = sha(apk_path)
    apk['sha256_matches'] = apk['current_sha256'] == apk['sha256']
    apk['current_bytes'] = apk_path.stat().st_size
    apk['rebuilt_this_audit'] = True
    apk['reason'] = 'Spotlight anchored banner/strip legacy-height containment correction.'
    assert apk['sha256_matches']
    write('apk-verification.json', apk)

    fixture_manifest = read(OLD / 'fixture-manifest.json')
    fixture_checks = [{'file': item['file'], 'sha256_matches': sha(OLD / item['file']) == item['sha256']}
                      for item in fixture_manifest]
    assert all(item['sha256_matches'] for item in fixture_checks)
    rows = []
    for item in old['formats']:
        name, dims = item['format'], item['resolution']
        fixture = OLD / f'fixtures/{name}.png'
        actual = png_size(fixture)
        assert actual == dims
        matching = [m for m in measurements if m['format'] == name]
        measured = next((m for m in matching if m['screen'] == [393.0, 852.0]), None)
        if not name.startswith('video'):
            assert len(matching) == 8 and all(not m['errors'] and m['media'] for m in matching)
            for measurement in matching:
                for media in measurement['media']:
                    assert media['source'] == dims
                    assert media['fit'] == 'BoxFit.contain' and media['crop_fraction'] == 0
                    w, h = media['artwork']
                    assert abs(w / h - dims[0] / dims[1]) < .00001
        runtime = OLD / f'runtime/{name}.png'
        assert runtime.exists()
        video_rows = [v for v in videos if v['source'] == dims] if name.startswith('video') else []
        encoded_video = mp4_video_geometry(OLD / f'fixtures/{name}.mp4') if video_rows else None
        if encoded_video:
            assert encoded_video['encoded_dimensions'] == dims
            assert encoded_video['track_display_dimensions'] == dims
        rows.append({
            'format': name, 'recommended_dimensions': dims, 'source_png_dimensions': actual,
            'ratio': dims[0] / dims[1],
            'decoded_source_and_render_geometry': measured or video_rows,
            'independent_mp4_header_geometry': encoded_video,
            'measured_widget_configurations': len(matching),
            'fit': 'contain', 'fit_based_cropping': False,
            'distortion': False, 'overlays_and_rounded_masks': 'Existing controls/masks may cover edge pixels.',
            'widget_coverage_is_not_device_coverage': True,
            'runtime_capture': '../ad-aspect-audit-20261126/runtime/' + runtime.name,
            'runtime_screenshot_pixels': png_size(runtime), 'runtime_sha256': sha(runtime),
            'native_scope': 'One controlled emulator, production Home/Spotlight widgets with intercepted API.',
            'physical_device_verified': False,
            'limitation': ('Inline 16:9 media frame; portrait artwork occupies 31.640625% of media area.'
                           if name == 'video_portrait' else item['cropping']),
            'evidence_status': 'EMULATOR VERIFIED IN CAPTURED CONTEXT; OTHER ZONES SEPARATE',
        })
    write('creative-compatibility.json', {'status': STATUS, 'format_count': 12, 'dimension_count': 13,
                                         'fixture_hashes': fixture_checks, 'formats': rows})
    recording_checks = []
    for name in ['three_d-motion.mp4', 'video_portrait-playback-long.mp4', 'video_landscape-playback.mp4']:
        path = OLD / 'runtime' / name
        geometry = mp4_video_geometry(path)
        assert geometry['encoded_dimensions'] == [540, 1200]
        recording_checks.append({'file': '../ad-aspect-audit-20261126/runtime/' + name,
                                 'sha256': sha(path), 'bytes': path.stat().st_size,
                                 'geometry': geometry,
                                 'scope': 'Prior actual emulator recording; not a new physical-device or profile run.'})
    write('runtime-asset-verification.json', {'screenshots': [
        {'format': r['format'], 'file': r['runtime_capture'], 'pixels': r['runtime_screenshot_pixels'],
         'sha256': r['runtime_sha256']} for r in rows], 'recordings': recording_checks})

    # Existing resolver restrictions are preserved. Source support is never runtime certification.
    with (OLD / 'format-placement-108.csv').open(encoding='utf-8-sig', newline='') as f:
        matrix = list(csv.DictReader(f))
    assert len(matrix) == 108 and len({(m['format'], m['zone']) for m in matrix}) == 108
    source_map = {
        'feed': 'lib/spotlight/spotlight_controller.dart; lib/widgets/ads/spotlight_ad_page.dart; lib/screens/news_feed_tab.dart; lib/widgets/ads/home_bottom_sticky_ad.dart',
        'article': 'lib/screens/news_detail_screen.dart; lib/widgets/ads/banner_ad_slot.dart',
        'splash': 'lib/screens/splash_screen.dart',
        'search': 'lib/screens/search_screen.dart; lib/widgets/ads/unified_ad_widget.dart',
        'home_top': 'lib/screens/news_feed_tab.dart; lib/widgets/ads/home_top_ad_strip.dart',
        'category': 'lib/screens/category_screen.dart; lib/core/ads/ad_placement.dart',
        'ugc_feed': 'lib/screens/ugc_feed_screen.dart; lib/core/ads/ad_placement.dart',
        'video_feed': 'lib/screens/shorts_viewer_screen.dart; lib/features/reels/reels_screen.dart; lib/widgets/ads/video_feed_ad_page.dart; lib/core/ads/ad_placement.dart',
        'article_end': 'lib/screens/news_detail_screen.dart; lib/widgets/ads/zone_ad_slot.dart',
    }
    assert all((ROOT / p).exists() for paths in source_map.values() for p in paths.split('; '))
    for m in matrix:
        allowed = m['resolver_allows'] == 'True' and m['actual_host'] == 'True'
        m['prior_report_status'] = m['status']
        m['source_support'] = ('NOT SUPPORTED' if not allowed else 'PARTIAL / HOST-SPECIFIC'
                               if m['prior_report_status'] == 'PARTIALLY SUPPORTED' else 'SUPPORTED')
        m['runtime_verification'] = ('EMULATOR: HOME STICKY ONLY; SPOTLIGHT EXCLUDED'
            if allowed and m['zone'] == 'feed' and m['format'] == 'bottom_sticky'
            else 'EMULATOR: CAPTURED SPOTLIGHT HOST ONLY; NOT EVERY FEED HOST'
            if allowed and m['zone'] == 'feed'
            else 'NOT APPLICABLE' if not allowed else 'PENDING IN THIS ZONE')
        m['physical_device_verification'] = 'PENDING' if allowed else 'NOT APPLICABLE'
        m['source_evidence'] = source_map[m['zone']]
        m['status'] = 'NOT SUPPORTED BY EXISTING HOST' if not allowed else (
            'PARTIAL / HOST-SPECIFIC' if m['source_support'] == 'PARTIAL / HOST-SPECIFIC'
            else 'SUPPORTED IN SOURCE; ACCEPTANCE SCOPED BY EVIDENCE')
    with (OUT / 'format-placement-108.csv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(matrix[0]))
        writer.writeheader()
        writer.writerows(matrix)
    write('format-placement-108.json', matrix)

    trace_before = read(OLD / 'before/commercial-trace.json')
    trace_after = read(OLD / 'after/commercial-trace.json')
    write('commercial-regression.json', {
        'equivalent_image_sequences_match': trace_before == trace_after,
        'before': trace_before, 'after': trace_after, 'live_paid_events_generated': False,
        'protected_function_methods': read(OLD / 'functional-method-integrity.json'),
        'fresh_tests': read(OUT / 'check-results.json'),
        'identity_scope': 'ad_id/exposure_id/placement compared in image requests. variant_id and campaign ownership remain backend-selected; no independent durable-ledger assertion.',
        'limits': 'No live campaign/creative ledger proof. Controlled video, expiry, dismissal and preload tests supplement source integrity; these are not before/after native-ledger traces for every format.',
    })
    doc('backend-upload-cdn-report.md', '''# Backend upload and CDN verification — pending infrastructure evidence

Read-only investigation found the Flutter APK repository, not Django models/validators, React admin upload code, storage or CDN configuration. No backend credentials, authorized staging origin or existing source/upload-original asset pair were supplied. No live paid decision/event/upload requests were made. Neither a hostname nor successful local decoding proves server upload acceptance.

| Pipeline stage | Evidence | Result |
|---|---|---|
| Admin upload and validation | Admin/backend source unavailable | Extensions, maximum bytes, minimum/maximum pixels and aspect restrictions UNKNOWN |
| Image/video processing | Worker/transcoder source unavailable | Compression, resize, thumbnail and original-preservation behavior UNKNOWN |
| Storage/CDN | No source-object/CDN asset pair or configuration | Transformations, cache headers, redirects and byte equivalence UNKNOWN |
| API creative selection | `lib/models/ad_banner.dart`, `lib/repositories/ad_repository.dart` | image_url/video_url and tracking-selected creative parsed; no local upload validation inferred |
| Flutter decode | 13 local fixture dimensions, actual RenderImage measurements and native video evidence | PNG and H.264/AAC MP4 locally verified |
| Renderer | AdArtwork / FullScreenAdImage / VideoAdCard / CubeAdSurface | Contain foreground; separate existing overlays, masks and edge decoration |

**1080×2340 and 1200×240 end-to-end upload preservation remains UNVERIFIED.** Both local fixture source dimensions reach the APK renderer unchanged. That does not establish what the backend/CDN does to an admin upload.

Image loading uses CachedNetworkImage/Flutter's shared image cache. AdArtwork resolves the same URL/provider key to discover dimensions; foreground loading can coalesce/cache it. This is not a guarantee of one network call after eviction or changed headers. No explicit decode-size hint is supplied in these aspect-aware foreground widgets, so full-resolution decoding is possible. Cached bytes, decoded pixels and GPU textures are different memory costs.

One delivered image is repeated across connected 3D faces. AdBanner holds one imageUrl/videoUrl and a selected variantId; variant selection is not a multi-face creative list. Genuine per-face multi-creative support is not implemented in this APK; backend upload cardinality remains unknown.

To close: obtain read-only validator/serializer and processor source or exports; record the exact accepted extensions/MIME/byte/pixel restrictions. In approved non-billable staging, compare original and processed bytes, SHA256, EXIF orientation, decoded dimensions and video rotation metadata for each recommendation. Inspect real API URLs, redirects, response Content-Type, cache/transform headers and decoded media on a phone. Include 1080×2340 and 1200×240 originals. Do not use production paid campaigns or fabricate view events.
''')
    doc('portrait-video-limitation.md', '''# Portrait-video presentation decision

No production change made. `lib/widgets/ads/video_ad_card.dart` is byte-identical to the previous implementation and the pre-aspect baseline.

The inline media AspectRatio is 16/9. The player reads actual controller aspectRatio and uses BoxFit.contain. Its VisibilityDetector encloses the **whole card**, including media, margins and title/CTA body. `_onVisibilityChanged` requires visibleFraction >= 0.7. `_syncPlayback` also requires active scope, foreground, current route and an undisposed controller. Fullscreen preinitialization does not bypass these playback gates.

A 9:16 width-filling player at 359dp wide would be 638.22dp tall before card text, controls and margins. At 320dp overall width its 288dp-wide media alone is 512dp high. The maximum visible fraction is bounded by available_height / total_card_height. A 500dp reading area cannot reach 70% once a 638.22dp player plus more than 76.06dp of card body is used. Safe areas and real font wrapping reduce available height further. This is a geometric risk, not a rule that every portrait card always fails.

At the measured 393×852 widget size, the existing inline player is 359×201.9375. A portrait source fits at 113.58984375×201.9375 (31.640625% of the player area); landscape fills it. This is contained portrait video, not native full-height portrait presentation.

Immersive hosts use their full viewport and contain both orientations, with unavoidable spare space when ratios differ. In the 393×852 measured widget viewport, portrait footage fits 393×698.6667 and landscape 393×221.0625. These are media-artwork bounds, not the total page ratio or universal phone dimensions.

A height-capped adaptive container is technically possible, but its changed card bounds change the visibility denominator and the scroll positions/timing at which playback and commercial qualification occur. There is no supplied placement height contract proving that safe across all supported hosts. The strict protected boundaries therefore favor keeping 16:9 inline and recommending landscape inline, portrait immersive. No weakening of the 70% gate, detector relocation, new ratio restriction or playback redesign is introduced.

AdViewabilityDetector separately requires valid rendered offers, visible/current/foreground state and qualifying time; AdVideoMeasurement accumulates normal forward visible watch time, excludes seek jumps and deduplicates milestone events. Image preload is not a rendered impression. Fresh controlled tests cover geometry, video lifecycle/seek/watch behavior and failed media. Native background/seek acceptance on a phone remains pending.
''')
    doc('physical-device-checklist.md', '''# Physical Android acceptance checklist

Discovery: see adb-devices.txt and device-discovery.json. No Android device was attached during this audit; no physical device was installed, launched or certified. Existing runtime/ images are emulator evidence. Use the normal debug APK in apk-verification.json, never the audit probe. Record device/model/OS, physical and logical viewport, DPR, insets, locale, theme, text scale and APK SHA256.

Use approved non-billable inventory and safe CTA destinations. Prevent live paid test impressions/clicks. For each case record start/end timestamps with timezone, device, placement, real controlled ad/exposure/variant identifiers, source/final URL dimensions, screenshot/recording and expected/actual result. Exclude tokens and installation secrets.

1. Launch normally, verify authentication/navigation unchanged, enter and return from Home, Spotlight, article, search, category, UGC and video routes. Check splash independently on a fresh eligible launch.
2. Preview all 13 recommended dimensions in each SOURCE-SUPPORTED host from format-placement-108.csv. Unsupported pairs should remain absent. Do not treat Spotlight proof as proof of all News Feed hosts.
3. Check PNG then server-approved JPEG/WebP formats, actual decoded dimensions, legible circle/grid/corners, no fit cropping or stretching, and predictable loading/error placeholders. Compare light/dark, normal/large fonts, small/tall phone, cutout and navigation-inset configurations.
4. For immersive 3D, use 1080×2340: record auto rotation, right and left drag, mid-drag reversal, settle, portrait corners, connected faces and overlay stability. Confirm same single artwork across faces. Tap permitted CTA/Skip and verify destinations/dismissal. Compare to the original CMR/Way2News reference when that exact reference is available; visual identity is not certified here.
5. On actual Home with 1200×240 sticky: verify full width and width/5 height, close target, bottom safe area, clearance above raised Post and navigation; scroll/read underlying news. Verify share/like/comment/download where present on their existing screens; Home does not acquire new controls. Sticky must stay absent from Spotlight. Close must not open a fullscreen ad route; CTA keeps its existing destination.
6. Play 1080×1920 and 1920×1080 videos in immersive and permitted inline hosts. Confirm inline portrait's documented letterboxing. Verify loading, mute, pause/background/foreground, route changes, seek/replay, end, skip/countdown and watched-time exclusions. Do not require autoplay if <70% of the whole card is visible.
7. Use slow/offline network, failed media, expired offers, creative replacement and paused campaign data; verify navigation is usable and invalid media does not gain a false impression. Preserve entered/news state.
8. Resize/rebuild/theme-change, scroll away/back, rotate 3D and preload without visibility. Compare intercepted/approved staging event sequences: one valid impression, one qualified viewability, rapid-tap click deduplication and unchanged identities. Backend ledger acceptance is a separate gate.
9. Run profile performance procedure, then capture a 15-minute supported-ad browsing session and memory checkpoints after controllers/images settle. Record failures rather than declaring universal certification.

Result template: case_id | device | timestamp+timezone | APK SHA256 | zone/host | creative/source/decoded/render bounds | expected | actual | status | screenshot/recording | event trace | issue. All physical cases currently PENDING.
''')
    doc('performance-profiling-report.md', '''# Performance verification — profile certification pending

No device is connected. Previous native recordings and timing batches came from a DEBUG emulator harness, not profile-mode representative hardware. No 60 FPS, GPU budget, decode latency, long-run memory or leak certification is claimed. The single debug meminfo snapshot is not a peak or leak result. Prior slow cold video initialization is retained in the runtime logs.

Read-only findings: AdArtwork and FullScreenAdImage detach ImageStream listeners and dispose received ImageInfo handles. VideoAdCard removes lifecycle/coordinator listeners, pauses playback, finishes measurement and disposes its player on removal or offer replacement. Cube rendering reuses one creative URL across faces, but this does not prove one GPU texture or zero allocation. Current compact aspect-aware widgets supply no memCacheWidth/Height; full-source decode is possible. Therefore optimized compact decoding is NOT VERIFIED and is a performance risk to measure, not silently marked passed. A production cache-size patch without device measurements could add duplicate full and resized cache entries and alter quality.

RGBA planning estimates (not measured process usage): 1080×2340 = 10,108,800 bytes (~9.64 MiB) per decoded bitmap; 1200×240 = 1,152,000 (~1.10 MiB); 1200×1000 = 4,800,000 (~4.58 MiB). Compressed PNG/MP4 byte sizes do not predict runtime image/video/GPU memory. Multiple cache entries, edge copies and video buffers can increase totals.

Procedure on approved non-billable hardware:
1. Build/run the controlled production-widget fixture harness in profile mode, with test networking explicitly confined to that harness; do not relax the normal manifest or enable managed paid delivery. Use a representative low/mid Android phone and a higher-end phone; document refresh rate and thermal state.
2. Connect DevTools timeline; collect UI and raster FrameTimings during 30 seconds of settled 3D auto/manual rotation and each video orientation, then at least 15 minutes of alternating supported placements. Target the 16.67ms budget at 60Hz; report p50/p90/p99, worst frame and count/fraction over budget for UI and raster separately. Do not infer presentation FPS from MP4 metadata.
3. Record cold/warm image decode timeline events and network fetches, ImageCache current/live/pending counts and bytes. Compare compact source/decoded pixels against width×DPR and verify if oversized decoding causes a real budget issue.
4. Take process/native/GPU memory snapshots before browsing, at repeated steady checkpoints, peak, after leaving routes and after idle/GC. Inspect retained listeners/controllers and texture/player releases. Use supported GPU tracing where available; label unavailable GPU counters explicitly.
5. Repeat slow network and background/foreground transitions. Report fixture codec/resolution, loaded count, test duration, tool versions and raw trace paths. Keep full debug logs as diagnostics only.

Status: NOT MEASURED IN PROFILE MODE; PHYSICAL-HARDWARE AND EXTENDED-BROWSING GATES OPEN. No unrelated dependency or performance/commercial code was changed.
''')
    doc('3d-and-sticky-regression.md', '''# Critical 3D and Home sticky verification

## Immersive 3D

Reviewed production CubeAdSurface/ImmersiveAdPage and the actual prior three_d.png, angle captures and native 3D recording. The existing viewport-anchored face matrices connect visible faces and keep the billboard vertical. The single creative URL is reused on all faces; there is no genuine per-face creative selection. ImmersiveAdPage overlays Sponsored, Skip and CTA on the viewport, without adding separate header/footer layout bands. Title/control overlays can still cover artwork.

Focused tests project faces at 0/30/45/60/90/180/270/360 degrees and check viewport coverage. Original-artwork coverage is evaluated separately from decorative pixels; it is not universally 100%. The inspected 540×1136 viewport estimate is ~97.09% at rest and ~97.08% at 45 degrees. The native recording contains auto motion, right/left dragging, reversal and settlement. Source retains the immersive screen-to-angle sign, velocity settlement, active/visible/foreground/reduced-motion gates and original animation controller. No new engine, rotation behavior or commercial source was changed.

Static captures and controlled geometry verify connected transforms/no fit distortion in their scope. Smooth 60 FPS, all-device mirrored-face/cutout checks and physical interaction acceptance remain pending. The exact prior CMR/Way2News reference asset is not available in this audit; no pixel-equivalence claim is made.

## Home bottom sticky

Reviewed the actual integrated Home bottom_sticky.png, source layout and fresh HomeScreen tests at 320×568, 393×852 and 800×1280. The real 1200×240 fixture is full width, proportionate at width/5, with no separate Sponsored headline row. Its disclosure and 48dp close target overlay the artwork. The screenshot shows news and navigation, with the banner above the raised Post target; tests compare the banner bottom against that target top. extendBody:false reserves the navigation stack instead of relying on a hardcoded screen inset.

BottomStickyAdBanner remains a compact widget, with no push of an immersive route. Dismissal retains its one-time state change, tracking callback and optional host callback. CTA keeps AdManager.openAd. Spotlight intentionally excludes bottom_sticky. Source supports existing safe-area layout; all physical cutouts/DPI/text scales remain pending. Home does not have every Spotlight share/like/comment/download control, so the Home screenshot cannot certify those controls on other routes. Existing navigation/action source is unchanged; normal phone CTA/share acceptance remains on the manual checklist.
''')

    admin = ['# Vaaradhi admin creative upload guide — evidence-scoped', '', STATUS, '',
             '## Verified APK behavior and mandatory constraints', '',
             '- Existing placement/type restrictions remain mandatory; use the 108-pair matrix. These are APK host rules, not server upload validators.',
             '- Deliver a decodable media URL through the existing contract. PNG and H.264/AAC MP4 fixtures are verified locally; server-accepted formats remain pending.',
             '- One selected creative per 3D exposure is repeated across faces. Independent artwork per face is unsupported in this APK.',
             '- Normal APK orientation remains portrait-up/down. Phone creative viewports differ; no ratio fills every screen without spare space or cropping.', '',
             '## Recommended design dimensions — not enforced upload restrictions', '',
             '| Format | Recommended pixels | Exact ratio | Verified local media | Example |',
             '|---|---:|---|---|---|']
    ratios = ['4:1', '6:5', '6:13', '6:13', '300:157 (~1.91:1)', '9:16', '16:9', '6:13', '4:3', '8:1', '3:2', '6:13', '5:1']
    for row, ratio in zip(rows, ratios):
        name = row['format']
        w, h = row['recommended_dimensions']
        admin.append(f'| {name} | {w}×{h} | {ratio} | {"MP4 H.264/AAC" if name.startswith("video") else "PNG"} | [Emulator screenshot]({row["runtime_capture"]}) |')
    admin += ['', '## Placement-specific limits', '',
              '- Home Top: banner and breaking strip. Category: banner, box, native, video. UGC: native, banner, box. Video Feed: video and banner. Article End: banner, box, native.',
              '- Inside Article currently selects banner only. Search uses inline widgets; fullscreen/interstitial are not rendered by that inline host. App Open uses its existing static/video startup host, not a universal card/3D host.',
              '- News Feed has distinct Home and Spotlight hosts: bottom sticky is Home only and intentionally absent from Spotlight. Immersive 3D/poster/video proof applies to captured Spotlight hosts, not every feed card.',
              '- Inline portrait video remains within 16:9; prefer landscape inline and portrait immersive. Inline/compact 3D does not acquire full-viewport billboard support.',
              '- Sticky source 1200×240 uses width/5 artwork height. Taller legacy images are contained inside a minimum 3:1 compact layout. Breaking strip retains 48dp touch area even when its artwork is only 40dp high at 320dp width.', '',
              '## Creative safe areas and compression recommendations', '',
              'Start with 8–10% content inset, then preview the actual placement. This is design guidance, not a guaranteed safe mask. Reserve disclosure, 48dp dismissal and bottom CTA/system-control areas. At 320dp width the 5:1 sticky is 64dp high; its 48dp close target can cover roughly the rightmost 180 source pixels. Avoid essential text in that region. Rounded card masks can affect extreme corners. Decorative edge extension is not original artwork.', '',
              'For text/line art use a lossless PNG design master. For photography, use high-quality JPEG only after backend format approval; avoid repeated recompression. MP4 H.264/AAC is the tested fixture encoding. Bitrate/quality settings and smaller working exports are recommendations to validate visually, not server restrictions. No mandatory byte cap or compression quality is invented.', '',
              '## Pending server restrictions and unsupported claims', '',
              'Upload file-size limits, accepted image/video extensions/MIME, dimension/aspect restrictions, resizing/compression, thumbnails, storage/CDN transformations and original-file preservation are UNKNOWN until the backend report checklist is closed. JPEG/WebP server acceptance is not certified. Do not publish an invented maximum MB value.', '',
              'All 13 rows have emulator screenshots. Physical phones, all nine integrated runtime zones, exact CMR/Way2News reference comparison, accessibility scaling and profile performance still need acceptance. Use the physical checklist before release approval.']
    doc('admin-creative-upload-specification.md', '\n'.join(admin))
    doc('rollback.md', '''# Rollback and source scope

This final audit changes only lib/widgets/ads/spotlight_ad_page.dart: a 40% viewport height budget for anchored image banner/strip layouts. Its original version is in before/spotlight_ad_page.dart; presentation-correction.patch records the exact change. It adds test/ad_final_spotlight_rail_test.dart, tools/ad_final_acceptance.py and this generated report folder. Backend, API, admin, navigation callbacks, video qualification, frequency, tracking and campaign source remain unchanged. Selected regression tests regenerate existing controlled evidence outputs; prior-evidence-sha256.json records initial fingerprints. The normal debug APK is rebuilt for this correction.

To roll back this correction, first compare current source with presentation-correction.patch and session-start-sha256.json, check for later edits, then restore only spotlight_ad_page.dart from this audit's before/ snapshot. Remove only the new test/script/report if desired. Do not delete prior evidence or alter unrelated working-tree changes. To roll back the earlier aspect implementation, compare ../ad-aspect-audit-20261126/presentation-changes.patch and its current-sha256.json first, restoring only matching task-owned files. Never run a whole-tree reset or overwrite live acceptance with fixtures.
''')
    summary = {
        'status': STATUS, 'audited_at': dt.datetime.now().astimezone().isoformat(),
        'production_corrections': authorized_changes, 'reason': 'Tall legacy Spotlight banner/strip could overflow a wide-screen page. Host rail now has a 40% viewport budget, keeping artwork contained and news visible.',
        'formats': 12, 'dimensions': 13, 'matrix_pairs': 108,
        'source_integrity': read(OUT / 'source-integrity.json'), 'apk': apk,
        'checks': read(OUT / 'check-results.json'), 'device': read(OUT / 'device-discovery.json'),
        'remaining_gates': [
            'Physical Android startup, CTA/dismissal, lifecycle, network and theme acceptance.',
            'Backend/admin upload validation, exact file-size limits, original/CDN asset comparison.',
            'Actual runtime verification of remaining placement-specific hosts.',
            'Profile 60FPS/decode/cache/GPU/memory/extended-browsing measurement.',
            'Exact original CMR/Way2News reference unavailable for independent visual comparison.',
            'Live controlled durable-ledger acceptance remains separate; fixture traces are not paid delivery proof.',
        ],
        'production_files_modified': authorized_changes,
        'files_added': ['tools/ad_final_acceptance.py', 'test/ad_final_spotlight_rail_test.dart', 'build/reports/ad-final-acceptance-20261126/*'],
    }
    write('acceptance-summary.json', summary)
    initial_evidence = read(OUT / 'prior-evidence-sha256.json')
    regenerated = [p for p, digest in initial_evidence.items()
                   if not (OLD / p).exists() or sha(OLD / p) != digest]
    write('files-modified.json', {
        'production_modified': authorized_changes,
        'test_added': ['test/ad_final_spotlight_rail_test.dart'],
        'tool_added': ['tools/ad_final_acceptance.py'],
        'source_integrity': 'source-integrity.json',
        'prior_audit_artifacts_changed_by_focused_tests': regenerated,
        'other_generated_test_outputs': ['build/reports/ad-experience/format-zone-matrix.csv',
                                          'build/reports/ad-experience/presentation-event-trace.json'] + [
            f'build/reports/ad-experience/{theme}-{name}.png'
            for theme in ['light', 'dark'] for name in [r['format'] for r in rows]
            if not name.startswith('video_')] + [
            'build/reports/ad-experience/light-video.png', 'build/reports/ad-experience/dark-video.png'],
        'note': 'Existing regression tests intentionally regenerate fixture evidence. Historical live-acceptance and handover files are protected by exact session hashes.',
        'new_report_directory': OUT.relative_to(ROOT).as_posix(),
    })
    links = ['creative-compatibility.json', 'format-placement-108.csv', 'format-placement-108.json',
             'backend-upload-cdn-report.md', 'portrait-video-limitation.md', 'physical-device-checklist.md',
             'performance-profiling-report.md', '3d-and-sticky-regression.md', 'commercial-regression.json',
             'admin-creative-upload-specification.md', 'files-modified.json', 'source-integrity.json', 'check-results.json',
             'apk-verification.json', 'runtime-asset-verification.json', 'rollback.md', 'presentation-correction.patch', 'acceptance-summary.json']
    body = '<!doctype html><meta charset="utf-8"><title>Vaaradhi final creative acceptance</title>'
    body += '<style>body{font:16px/1.6 system-ui;max-width:1150px;margin:32px auto;padding:0 18px;color:#20232b}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd;padding:8px;text-align:left}img{max-width:220px;max-height:460px}figure{display:inline-block;vertical-align:top;margin:10px}code{word-break:break-all}.pending{background:#fff3d6;padding:16px}</style>'
    body += '<h1>Final ad creative compatibility and acceptance audit</h1><p class="pending"><b>' + html.escape(STATUS) + '</b></p>'
    body += '<p>One presentation correction: Spotlight anchored banner/strip height is capped at 40% of its viewport so tall legacy creatives cannot overflow the page. The full image stays contained; news and existing controls remain accessible. Initial failures are retained in tests-initial.log. Source, fixture hashes, APK fingerprint, rendered geometry and event evidence were rechecked. Android captures below are prior controlled-emulator evidence, not a fresh normal-app or physical-device test. The probe harness differs from the normal APK; focused regression tests verify the corrected source.</p>'
    body += '<h2>Deliverables</h2><ul>' + ''.join(f'<li><a href="{p}">{p}</a></li>' for p in links) + '</ul>'
    apk_href = '../../app/outputs/flutter-apk/' + apk_path.name
    body += f'<p><a href="{apk_href}">Normal debug APK</a> · {apk["current_bytes"]:,} bytes<br>SHA256 <code>{apk["current_sha256"]}</code></p>'
    body += '<h2>Source, decoded and rendered geometry</h2><p>Source PNG dimensions were read from file headers and hash-checked; decoded sizes/render geometry come from the focused Flutter tests. Videos use controlled-platform geometry plus prior native playback evidence. Coverage applies to the measured media box, not the entire phone screen.</p><table><tr><th>Format</th><th>Source/decoded</th><th>Rendered foreground at 393×852</th><th>Coverage/scope</th></tr>'
    for row in rows:
        geometry = row['decoded_source_and_render_geometry']
        if isinstance(geometry, dict):
            media = geometry['media'][0]
            rendered = ' × '.join(f'{n:.3f}' for n in media['artwork'])
            coverage = f'{media["coverage"] * 100:.2f}% of media box; 8 widget sizes'
        else:
            rendered = 'See portrait-video report: immersive and inline differ'
            coverage = 'Native immersive emulator; inline frame remains 16:9'
        body += f'<tr><td>{row["format"]}</td><td>{row["recommended_dimensions"]}</td><td>{rendered}</td><td>{coverage}</td></tr>'
    body += '</table><p>Existing overlays/rounded masks can cover extreme corners. Full-viewport decoration is not original-artwork coverage: prior 3D measurements show ~97.09% original art in the inspected emulator viewport, ~99.94% in the matching widget viewport. No new engine or multi-face creative support was introduced.</p>'
    body += '<h2>Integrated emulator screenshots</h2>'
    for row in rows:
        body += f'<figure><a href="{row["runtime_capture"]}"><img src="{row["runtime_capture"]}" alt="{row["format"]} controlled emulator capture"></a><figcaption>{row["format"]}</figcaption></figure>'
    body += '<h2>Existing actual emulator recordings</h2><ul>'
    for file in ['three_d-motion.mp4', 'video_portrait-playback-long.mp4', 'video_landscape-playback.mp4']:
        body += f'<li><a href="../ad-aspect-audit-20261126/runtime/{file}">{file}</a></li>'
    body += '</ul><h2>Open acceptance gates</h2><ul>' + ''.join('<li>' + html.escape(g) + '</li>' for g in summary['remaining_gates']) + '</ul>'
    body += '<p>Inline portrait remains intentionally contained in 16:9. Compact image full-resolution decoding is possible; optimal decode budgets are not yet profile-certified. All 108 pairs separate source capability from runtime and physical evidence. No live paid events, uploads, deployment or release occurred.</p>'
    doc('compatibility-report.html', body)
    doc('README.md', '# Final creative acceptance audit\n\n' + STATUS + '\n\nOpen compatibility-report.html. All requested deliverables are linked there. One safe Spotlight anchored-height presentation correction was made; the normal debug APK was rebuilt and verified. Read the physical-device, infrastructure and performance gates before release approval.\n')
    write('deliverable-manifest.json', {
        p.name: {'sha256': sha(p), 'bytes': p.stat().st_size}
        for p in sorted(OUT.iterdir()) if p.is_file() and p.name != 'deliverable-manifest.json'
    })
    print(json.dumps({'status': STATUS, 'formats': len(rows), 'pairs': len(matrix),
                      'production_changes': differences, 'apk_sha256_matches': apk['sha256_matches']}))


if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) > 1 else 'report'
    if action == 'snapshot':
        snapshot()
    elif action == 'checks':
        sys.exit(checks())
    elif action == 'build':
        build()
    elif action == 'report':
        report()
    else:
        raise SystemExit('Use snapshot, checks or report.')
