"""Assemble evidence without relabeling fixtures as live production proof."""
import hashlib
import html
import json
from pathlib import Path
import re
import sys
from datetime import datetime

root = Path(__file__).resolve().parent.parent
out = root / 'build/reports/ads-four-face-integration-20261202'
def read(name):
    path = out/name
    if not path.exists(): return ''
    data = path.read_bytes()
    return data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace')
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
baseline = json.loads(read('baseline-source.json'))
current = {}
for folder in ('lib','test','tools','docs'):
    for path in (root/folder).rglob('*'):
        if path.is_file():
            current[path.relative_to(root).as_posix()] = digest(path)
for name in ('pubspec.yaml','pubspec.lock'):
    current[name] = digest(root/name)
changes = [{'path':p,'before':baseline.get(p),'after':h,
            'status':'modified' if p in baseline else 'added'}
           for p,h in current.items() if baseline.get(p) != h]
(out/'task-source-manifest.json').write_text(json.dumps(changes,indent=2))
original = json.loads(read('protected-artifacts.json'))
cached = out/'protected-artifacts-verification.json'
reuse = '--reuse-protected' in sys.argv and cached.exists()
protected = json.loads(cached.read_text()) if reuse else {'checked':len(original),'unchanged':0,'changed':[],'missing':[]}
names = (set(protected['changed']+protected['missing']) | {
    'build/app/outputs/flutter-apk/app-release.apk','build/app/outputs/flutter-apk/app-debug.apk',
    'build/reports/problems/problems-report.html'}) if reuse else original.keys()
for name in names:
    before = original.get(name)
    if before is None: continue
    if reuse:
        for kind in ('changed','missing'):
            if name in protected[kind]: protected[kind].remove(name)
    path=root/name
    if not path.exists(): protected['missing'].append(name)
    elif digest(path) != before: protected['changed'].append(name)
protected['unchanged'] = len(original)-len(protected['changed'])-len(protected['missing'])
protected['expected_current_release_outputs'] = [p for p in protected['changed'] if p in (
    'build/app/outputs/flutter-apk/app-release.apk','build/app/outputs/flutter-apk/app-release.apk.sha1')]
protected['prior_release_preserved_as'] = 'previous-app-release.apk'
protected['prior_release_backup_matches_baseline'] = digest(out/'previous-app-release.apk') == original['build/app/outputs/flutter-apk/app-release.apk']
protected['prior_release_checksum_backup_matches_baseline'] = digest(out/'previous-app-release.apk.sha1') == original['build/app/outputs/flutter-apk/app-release.apk.sha1']
(out/'protected-artifacts-verification.json').write_text(json.dumps(protected,indent=2))
logs = ['contract-first.log','render-first.log','regression-tests.log',
        'four-face-final-tests.log','final-source-tests.log','pause-continuity-tests.log','delivery-endurance-tests.log','protected-ad-regressions.log','legacy-format-tests.log','backend-tests.log','backend-network-tests.log','analysis-final.log','endurance-analysis.log','continuity-analysis.log','final-test-analysis.log']
test_evidence = {}
for name in logs:
    text=read(name)
    matches=re.findall(r'\+(\d+)(?:\s+-\d+)?: All tests passed!',text)
    backend=re.findall(r'(\d+) passed(?:, (\d+) failed)?',text)
    test_evidence[name]={'all_passed':bool(matches) or bool(backend and 'FAILED ' not in text) or 'No issues found!' in text,
                         'role':'historical initial run' if name == 'regression-tests.log' else 'recorded verification run',
                         'passed':int(matches[-1]) if matches else int(backend[-1][0]) if backend else None,
                         'contains_initial_failure':'Some tests failed.' in text,
                         'clean_analysis':'No issues found!' in text}
(out/'test-evidence.json').write_text(json.dumps(test_evidence,indent=2))
android = json.loads(read('android/acceptance.json') or '{}')
build = json.loads(read('release-verification.json') or '{}')
trace = json.loads(read('isolated-api-ledger-trace.json') or '{}')
topics = [
('Scope and baseline','IMPLEMENTED','This task extends the existing delivery repository, exposure tracker, host registry and cuboid. Task-start dirty source is backed up under before/ and task changes are separately hashed; no HEAD-wide rewrite.'),
('Authoritative backend contract','VERIFIED LOCALLY','ads_four_faces_handover.md revision 2026-12-02.four-faces-v1 and migration 0013_four_face_creatives. Local source compatibility is verified; deployment and production compatibility remain unverified.'),
('Backend and admin boundaries','UNCHANGED','Original Django/React source was not edited. Backend tests use a separate private copy and a dedicated PostgreSQL test database; React four-face administration is not certified.'),
('Typed response models','IMPLEMENTED AND TESTED','Typed single-image/four-face/unsupported mode, immutable named front/right/back/left assets and deep immutable tracking creative. Missing mode preserves legacy behavior; malformed four-face payloads fail safely.'),
('Host capability negotiation','IMPLEMENTED AND TESTED','Only Spotlight, search and splash opt in when ADS_FOUR_FACE_3D_VERIFIED=true and ADS_FOUR_FACE_3D_ORIGIN exactly matches a verified HTTPS API origin. Default/release flags are false; GET never opts in.'),
('Capability V1 isolation','IMPLEMENTED AND TESTED','Four-face capability is independent of supported_ad_types negotiation. Existing single-format ad_type and multi-format supported_ad_types selectors remain mutually exclusive. No speculative request fanout or new zone eligibility.'),
('Bound creative ownership','IMPLEMENTED AND TESTED','Public mode/faces/fallback/destination must match tracking.creative. One exposure owns all four textures and the shared destination. Registered same-exposure substitutions are rejected.'),
('Deterministic physical mapping','IMPLEMENTED AND TESTED','Named front/right/back/left are mapped to physical transform indices front/left/back/right. Positive global angles 0/90/180/270 show FRONT/RIGHT/BACK/LEFT, independent of JSON key order.'),
('Atomic preloading','IMPLEMENTED AND TESTED','Two workers download/decode all four textures before the cuboid becomes visible. Partial images and progress indicators do not emit painted-creative signals. A cancellation generation prevents stale completion from replacing another offer.'),
('Resource budgets','IMPLEMENTED; NATIVE PROFILE PENDING','Encoded-image budget 16 MiB per asset; decode targets capped at 1080 by 2400; four engine image handles retained atomically. This bounds intended decode size but is not a measured native peak-memory or FPS guarantee.'),
('Failure and fallback','IMPLEMENTED AND TESTED','Each single-face failure falls back to the same immutable offer image_url as a static surface. Fallback failure closes/hides through existing host behavior. No duplicate face substitution, unrelated creative request or new exposure is invented.'),
('Continuous geometry','IMPLEMENTED AND RASTER VERIFIED','The existing shared-camera W x H x W cuboid rotates continuously. Eleven requested poses and two revolutions use four labeled synthetic textures. Visible side faces share edges; diagonal poses necessarily expose background.'),
('Full-screen presentation','REUSED; DEVICE REVIEW REQUIRED','Immersive hosts use the existing full viewport layout and contain-fit textures without stretching. Controls/Skip and navigation remain owned by the host. Small inline search uses its existing aspect-constrained layout.'),
('Gesture direction and inertia','EXISTING ENGINE RETAINED','Existing continuous angle, horizontal drag, release snap and velocity are retained. Raster poses verify mapping; native gesture captures, when available, are separate from exact-angle fixture captures.'),
('Lifecycle and reduced motion','IMPLEMENTED; CONTROLLED CONTINUITY VERIFIED','Preparation requires visible active foreground route. Hidden/background/disposal cancels pending decode generations and releases owned images. The final patch preserves the last unbounded angle while textures reload; a dedicated wrapper-level background/resume test verifies continuity. Native captures predate this last correction; post-fix native lifecycle acceptance remains pending.'),
('Creative revision recovery','BACKEND TEST VERIFIED','Four-face snapshot matching prevents mixed public/tracking payloads. Backend PostgreSQL tests reject old offers after a face edit. Public revision IDs are not invented; exposure-specific asset keys avoid reusing old exposure textures.'),
('Offer expiry','IMPLEMENTED; BACKEND TEST VERIFIED','Existing freshness margin and detector/gate expiry are retained; preload/decode completion checks current validity. Expired offers cannot become renderable. Reacquisition remains the next genuine host opportunity.'),
('Cache and CDN limitation','DISCLOSED','Cache keys include ad ID, exposure ID, face name and bound URL. This favors snapshot safety over cross-exposure cache reuse. Arbitrary external same-URL byte replacement without a backend edit cannot be detected by this client; versioned immutable CDN URLs are required operationally.'),
('Frequency and opportunity integrity','EXISTING POLICY RETAINED','No cadence, actor cap, index advancement or frequency formula changed. Existing frequency regression tests run against current source. No persistent delivery disappearance incident is claimed reproduced or permanently fixed.'),
('Commercial events','IMPLEMENTED AND TESTED','Actual decoded paint produces one impression; continuous 50%/1-second non-video qualification produces one viewability event. Rebuilds and turns do not create per-face events. Four-face ads are never video telemetry sources.'),
('Click destination and deduplication','IMPLEMENTED AND TESTED','Rapid repeated taps share the existing serialized click-through request and acknowledged bound destination. Horizontal rotation itself creates no click. The single exposure and shared destination remain authoritative.'),
('PostgreSQL and ledger acceptance','LOCAL ONLY','117 PostgreSQL tests and a separate real loopback HTTPS/media/ledger test pass. Traces record local ad/campaign/exposure IDs, timezone timestamps and request/response sequence, duplicate suppression, one campaign/daily impression and no invoice for synthetic non-billable inventory. Pytest cleans fixture records afterward; these IDs are not production delivery proof. The HTTPS client is Python, not the APK.'),
('Android acceptance','MEDIA RENDERING VERIFIED; PARTIAL ACCEPTANCE','The exact synthetic APK hash was verified. Actual API36 captures show distinct connected, upright BACK/RIGHT and FRONT/LEFT faces; gestures and background/resume were exercised. Thirty force-stop/activity-start cycles completed with no filtered Flutter/AndroidRuntime errors. Rendering after every restart is not asserted. Native recording is only 4.830544 seconds/15 frames and is not two-turn proof. Captures precede the final pause-continuity correction; no physical device or complete APK/CDN/ledger acceptance.'),
('Endurance boundary','CONTROLLED AND NATIVE COUNTS SEPARATED','100 actual repository refetches plus 30 repository/tracker reconstructions use synthetic transport and preserve device identity. Separately, 30 Android harness force-stop/activity launches are recorded. Full production-app media readiness after every restart, real backend cap/history behavior over 100 app refreshes and commercial delivery endurance remain pending.'),
('Backward compatibility','REGRESSION VERIFIED','Legacy single-image parsing and all twelve format identifiers remain supported. Existing host rendering, placement selection, repository, frequency and tracking tests are rerun; this is not certification of every one of 108 possible format-zone pairs.'),
('Protected app flows','REGRESSION CHECKED','Poll contract regressions are included with ad recovery tests. Source outside the task delta is hash-compared against the task-start baseline; prior user work is retained. Full organic-news/UGC/device journey acceptance remains pending.'),
('Security and isolation','LOCAL VERIFICATION','Dedicated database names and loopback endpoint assertions; copied backend contains no .env. Filesystem media, in-memory broker/email/cache and blank external service keys isolate tests. No production request, deployment, paid campaign or cloud mutation was authorized or performed.'),
('Performance','NOT CERTIFIED','Widget-raster recording is not device FPS. The emulator harness is debug and cannot certify profile/release jank, thermals or memory stability. Run a 10-minute profile session on representative physical devices before rollout.'),
('Release build','SEE SIGNED BUILD EVIDENCE','Normal main.dart release is separate from the synthetic harness. Final version 1.8.6+30 includes pause-angle preservation and explicit false four-face and Capability V1 flags. The initial version-29 candidate remains preserved. Signature, package, debuggability, size and SHA-256 are recorded in release-verification.json.'),
('Rollout gate','DISABLED','Keep production four-face opt-in, Capability V1 and managed paid rollout disabled until backend migration/deployed contract, current-row validation and mandatory independent commercial/native acceptance pass. No automatic deployment or production campaign activation.'),
('Rollback','AVAILABLE','Leave both capability flags false for legacy-compatible inventory. The preserved version-28 release can be used through the normal update process, with Android version/downgrade handling. For backend rollback to code predating presentation gating, disable/archive four-face inventory first; do not blindly reverse migration 0013 or delete face/media records. Never clear installation identity or history.'),
('Remaining acceptance instructions','EXTERNAL GATES','Deploy migration 0013 and the reviewed backend contract through the authorized backend process. Supply sanctioned staging HTTPS/CDN inventory and ledger access. Validate live decision/creative changes/expiry and one impression/click per exposure on a physical phone, with profile traces and admin report reconciliation before enabling rollout.'),
('Final classification','IMPLEMENTED; LOCAL ACCEPTANCE ONLY','The Flutter four-face patch is implemented and controlled-test verified to the extent shown in the linked logs. Historical reports are not relabeled. Native/network/commercial end-to-end and production certification are not claimed.'),
]
summary={'generated_at':datetime.now().astimezone().isoformat(),'classification':'IMPLEMENTED; LOCAL ACCEPTANCE; PRODUCTION ROLLOUT DISABLED',
         'contract_revision':'2026-12-02.four-faces-v1','production_requests':0,'physical_device_acceptance':'pending',
         'four_face_production_enabled':False,'capability_v1_enabled':False,'managed_paid_rollout_enable_action':False,
         'four_face_hosts':['spotlight_inline','search_inline','splash_single'],
         'tests':test_evidence,'android':android,'release':build,'protected_artifacts':protected,
         'ledger_trace_available':bool(trace),'topics':[{'topic':a,'status':b,'finding':c} for a,b,c in topics]}
(out/'implementation-summary.json').write_text(json.dumps(summary,indent=2))
links=['release-verification.json','test-evidence.json','analysis-final.log','four-face-final-tests.log',
       'final-source-tests.log','pause-continuity-tests.log','continuity-analysis.log','final-test-analysis.log','delivery-endurance-tests.log',
       'protected-ad-regressions.log','legacy-format-tests.log','regression-tests.log','backend-tests.log','backend-network-tests.log','backend-test-isolation.json',
       'isolated-api-ledger-trace.json','isolated-https-trace.json','task-source-manifest.json','protected-artifacts-verification.json',
       'android/acceptance.json','android/restart-cycles.json','android/native-errors.log',
       'android/native-renderer-recording-incomplete.mp4','rotation/two-revolutions.mp4']
page='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Vaaradhi four-face advertising integration</title><style>body{font:16px/1.6 system-ui,sans-serif;max-width:1120px;margin:32px auto;padding:0 20px;background:#f5f7fb;color:#172b42}h1{line-height:1.2}section{background:white;border:1px solid #d5deea;border-radius:10px;padding:18px;margin:16px 0}.status{background:#fff0cf;border-left:5px solid #945000;padding:18px}img{width:150px;max-width:30%;margin:6px}a{color:#0755a5}code{overflow-wrap:anywhere}video{max-width:360px;width:100%}</style>'''
page+='<h1>Four-face 3D advertising integration</h1><p class="status"><strong>IMPLEMENTED — LOCAL ACCEPTANCE ONLY — PRODUCTION ROLLOUT DISABLED</strong><br>No production certification or physical-device acceptance is claimed.</p>'
page+='<p>Generated '+html.escape(summary['generated_at'])+'</p><p>'+' · '.join('<a href="'+p+'">'+html.escape(p)+'</a>' for p in links)+'</p>'
page+='<p><a href="../../app/outputs/flutter-apk/vaaradhi-four-face-release-1.8.6-30.apk">Signed release APK 1.8.6+30</a> · SHA-256 <code>'+html.escape(build.get('sha256','pending'))+'</code></p>'
page+='<h2>Actual raster captures</h2><p>Four distinct labeled synthetic textures, fixture-rendered angles. These are not production creatives.</p>'
page+='<p>Fixture viewport: 360 × 780 logical pixels; PNG captures: 360 × 780 pixels. One rotation: 12 seconds. Two-turn capture: 289 frames at 12 frames/second; this is deterministic raster evidence, not native frame-rate measurement.</p>'
page+=''.join(f'<a href="rotation/pose-{d}.png"><img alt="{d} degree pose" src="rotation/pose-{d}.png"></a>' for d in (0,30,45,60,90,135,180,225,270,315,360))
page+='<p><video controls src="rotation/two-revolutions.mp4"></video></p>'
page+='<p>Initial test corrections: a click assertion used /click/ instead of /click-through/; the codec test assumed completion within 50 ms and now uses a bounded readiness wait without advancing fake time. The final-source suite passes all 61 tests. The initial HTTPS probe used an expired local certificate; a fresh local certificate and strict TLS verification pass. Initial emulator activity selection was wrong and is now read from the APK; failed captures are retained separately. These initial failures are not counted as passing acceptance.</p>'
if android.get('renderer_exercised'):
    page+='<h2>Native emulator captures</h2><p>Embedded synthetic media; no delivery/events. Debug rendering evidence only.</p>'
    page+=''.join(f'<a href="android/{p.name}"><img alt="native {p.stem}" src="android/{p.name}"></a>' for p in sorted((out/'android').glob('*.png')))
    page+='<p>Native video is incomplete (4.830544 seconds / 15 frames); it is not two-revolution evidence. The final-restart capture initially shows Android launch splash; the much later settled capture was taken after the synthetic offer TTL. Neither certifies readiness after each restart. Earlier failed captures are retained separately. Native snapshots precede the final pause-continuity fix.</p>'
for index,(topic,status,detail) in enumerate(topics,1):
    page+=f'<section><h2>{index}. {html.escape(topic)}</h2><strong>{html.escape(status)}</strong><p>{html.escape(detail)}</p></section>'
page+='<footer>Credentials, installation secrets and bearer tokens are excluded. Test IDs identify isolated synthetic database records only.</footer></html>'
(out/'implementation-report.html').write_text(page,encoding='utf-8')
print(json.dumps({'task_files':len(changes),'protected_unchanged':protected['unchanged'],
                  'protected_changed':protected['changed'],'protected_missing':protected['missing']},indent=2))
