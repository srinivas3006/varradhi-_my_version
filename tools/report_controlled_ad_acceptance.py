"""Publish the current preparation/evidence with explicit unavailable gates."""
import hashlib
import html
import json
from datetime import datetime
from pathlib import Path
import re

root = Path(__file__).resolve().parent.parent
out = root/'build/reports/ads-controlled-acceptance-20261203'
out.mkdir(parents=True, exist_ok=True)

def read_log(name):
    data = (out/name).read_bytes()
    return data.decode('utf-16' if data.startswith(b'\xff\xfe') else 'utf-8', errors='replace')

results = {}
for name in ['flutter-tests.log', 'isolated-config-tests.log', 'missing-origin-tests.log', 'reliability-tests.log', 'final-config-tests.log']:
    text = read_log(name)
    passed = re.findall(r'\+(\d+): All tests passed!', text)
    results[name] = dict(passed=int(passed[-1]) if passed else None, all_passed=bool(passed))
assert all(r['all_passed'] for r in results.values()), results
production = root/'build/app/outputs/flutter-apk/vaaradhi-four-face-release-1.8.6-30.apk'
production_sha = hashlib.sha256(production.read_bytes()).hexdigest()
assert production_sha == 'c3cd228ace72c8377ef7436c47eeec7e838fc705cb8bb0f54f18880b4fa32454'
files = ['lib/core/config/app_config.dart', 'tools/prepare_ad_acceptance.py',
         'test/ad_acceptance_config_test.dart', 'test/ad_acceptance_preparation_test.py',
         'test/ad_four_face_render_test.dart', 'test/ad_continuous_reliability_test.dart',
         'tools/build_current_four_face_harness.py', 'tools/report_controlled_ad_acceptance.py']
manifest = [{'path':p, 'sha256':hashlib.sha256((root/p).read_bytes()).hexdigest()} for p in files]
(out/'modified-files.json').write_text(json.dumps(manifest, indent=2))
template = dict(api_origin='', isolation_verified=False, approved_by='', isolation_evidence='',
    backend_revision='', migration='0013_four_face_creatives', migration_evidence='',
    approved_hosts=['spotlight_inline', 'search_inline', 'splash_single'])
(out/'acceptance-evidence.template.json').write_text(json.dumps(template, indent=2))
plan = dict(
    status='PREPARED; APPROVED ISOLATED ORIGIN PENDING; NOT AN EXECUTABLE ACCEPTANCE CONFIG',
    defines=dict(ADS_ACCEPTANCE_BUILD=True, ADS_ACCEPTANCE_API_ORIGIN='<approved isolated HTTPS origin>',
        ADS_FOUR_FACE_3D_VERIFIED=True, ADS_FOUR_FACE_3D_ORIGIN='<same exact origin>',
        ADS_HOST_CAPABILITY_V1_VERIFIED=False, ADS_HOST_CAPABILITY_V1_ORIGIN=''),
    preparation_command=['python', 'tools/prepare_ad_acceptance.py', '--evidence', '<completed approval evidence JSON>',
                         '--output', '<acceptance defines JSON>'],
    build_command_template=['flutter', 'build', 'apk', '--release', '--no-pub', '--target', 'lib/main.dart',
        '--build-name', '1.8.6', '--build-number', '<next unused build number>',
        '--dart-define-from-file', '<acceptance defines JSON>'],
    post_build_checks=['Preserve prior APKs and generic build artifacts first',
        'Verify com.varadhi; non-debuggable; expected release signing certificate and architectures',
        'Record source/defines manifest, backend revision, SHA-256 and unique acceptance filename',
        'Install upgrade without clearing data on authorized test phone; preserve identity/preferences'],
    managed_paid_rollout='not enabled; no campaign/admin mutation')
(out/'acceptance-build-plan.json').write_text(json.dumps(plan, indent=2))
summary = dict(generated_at=datetime.now().astimezone().isoformat(), tests=results,
    static_analysis_clean='No issues found!' in read_log('analysis.log'),
    python_preparation_tests=3, signed_acceptance_apk='pending approved isolated URL and evidence',
    production_apk_preserved_sha256=production_sha,
    backend_confirmation='User-relayed backend image 74ea632173ffed519fe9a9d6ee3da41f47852ee0; migration 0013 applied; checks healthy',
    production_requests=0, activation_approvals=[], recurring_disappearance_root_cause='Not reproduced with available controlled adapters; field root cause unconfirmed',
    recurring_delivery=json.loads((out/'flutter-long-cycles.json').read_text()),
    phone_acceptance='pending; no physical phone attached', staged_delivery='pending',
    admin_upload_cdn_ledger_end_to_end='pending approved isolated environment',
    sustained_60_to_120_minute_phone_browsing='not performed', upgrade_without_data_clear='pending test phone',
    postgresql_concurrency='separate acceptance requirement; not certified by Flutter tests')
if (out/'native-renderer-results.json').exists():
    summary['native_renderer'] = json.loads((out/'native-renderer-results.json').read_text())
if (out/'synthetic-build.json').exists():
    summary['synthetic_debug_artifact'] = json.loads((out/'synthetic-build.json').read_text())
(out/'implementation-summary.json').write_text(json.dumps(summary, indent=2))
doc = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Controlled four-face acceptance preparation</title>
<style>body{max-width:1050px;margin:30px auto;padding:20px;font:16px/1.6 system-ui;color:#173047}table{border-collapse:collapse;width:100%}th,td{padding:10px;border:1px solid #bcc8d6;text-align:left}code{overflow-wrap:anywhere}.status{background:#fff0ce;padding:16px}</style>
<h1>Controlled four-face acceptance preparation</h1><p class="status"><strong>Configuration prepared and local checks completed. Signed acceptance APK awaits the approved isolated backend origin. No new activation approvals.</strong></p>
<p>The user confirmed they will coordinate the isolated HTTPS URL, backend revision and inventory-isolation evidence. Production deployment was reported by the backend developer; its reported image is 74ea632173ffed519fe9a9d6ee3da41f47852ee0, migration 0013_four_face_creatives applied. This report does not independently inspect that server.</p>
<h2>Configuration correction</h2><p>The existing Environment.staging label resolves to production. An explicit ADS_ACCEPTANCE_BUILD path now requires an isolated HTTPS origin, rejects the production hostname and incomplete configuration, requires matching four-face capability origin, and rejects Capability V1. Normal production configuration is unchanged. No approved URL was invented or inferred from the old Render testing URL. No deploy, ad decision, tracking or paid campaign operation was performed.</p>
<p><a href="acceptance-build-plan.json">Exact proposed defines and preparation/build commands</a> | <a href="acceptance-evidence.template.json">Required environment evidence template</a>. The template is intentionally incomplete and is rejected by the preparation tool. A hostname or require_payment:false alone is not isolation proof.</p>
<h2>Fresh controlled tests</h2><table><tr><th>Run</th><th>Passed</th></tr>'''
for name, result in results.items():
    doc += '<tr><td><a href="'+name+'">'+name+'</a></td><td>'+str(result['passed'])+'</td></tr>'
doc += '''</table><p>Three Python preparation tests also pass. Runs overlap and are not a unique aggregate test count. Compile-time acceptance was tested with a synthetic .invalid origin and no network. Incomplete acceptance configuration was separately compiled and rejected. Four-face tests cover named mapping, atomic readiness/fallback, stale downloads, pause/resume, repeated events, and 100 refetches plus 30 reconstructed repository/tracker clients.</p>
<h2>P0 delivery investigation</h2><p>Fresh controlled Home and Search tests completed 100 refreshes per host, 30 controller recreations, 40 legitimate no-fill responses and 40 subsequent recoveries. There were 230 eligible offers and no unexpected suppression; preferences and installation identity stayed unchanged. These are fake-clock/adapter tests, not Android process restarts or deployed-backend billing evidence. <a href="flutter-long-cycles.json">Exact cycle results</a>.</p>
<p>Reviewed request ownership/generation, deadline release, negative-decision backoff, expiry recovery and host filtering. Positive offers remain constrained by backend eligibility and frequency. Existing generation checks reject stale requests; transient requests recover only on genuine triggers. The repeated-disappearance field incident was not reproduced in controlled tests, so no permanent incident root cause or speculative delivery rewrite is claimed. With Capability V1 disabled, a multi-format host can still filter an incompatible generic first offer; this is distinct from proof of the reported incident and is not bypassed.</p>
<p>Home/Search inline and Spotlight frequency/recovery have controlled tests; Article fixed-slot recovery has controlled coverage in the main suite. Actual Home/Search/Inside Article navigation, fresh-install/upgrade behavior and 60-120 minute physical browsing remain acceptance work. No cap bypass, identity reset, storage clear or increased ad density was introduced.</p>
<h2>Commercial and visual boundaries</h2><p>One exposure covers all faces and fallback; preload alone emits no impression. Existing paint/foreground/route visibility qualification and continuous 50%/1000ms image viewability remain unchanged. Impression and viewability are separate events: the existing impression qualifies at eligible painted visibility; it is not silently delayed to one second. One-second image viewability, ordered impression acknowledgement before click, shared destination, expiry/revision rejection and duplicate suppression are covered locally. Do not infer ledger or paid funding acceptance from adapter tests.</p>
<p>Current general release 1.8.6+30 is preserved byte-for-byte: SHA-256 <code>'''+production_sha+'''</code>. Four-face and Capability V1 opt-ins remain off; managed paid rollout remains disabled. A signed acceptance artifact cannot truthfully be labeled configured for the approved backend until the origin is provided. Any embedded synthetic debug harness is a separate renderer-only tool.</p>
<p>The available read-only Android emulator was attempted headlessly. ADB eventually connected, but completed boot was not observed during roughly eight minutes; the task emulator was stopped to release resources. No current-source native screenshots or recordings were accepted. No physical phone was attached. <a href="native-renderer-results.json">Native attempt and limitations</a>.</p>
<p>Earlier isolated backend evidence remains historical: <a href="../ads-four-face-integration-20261202/isolated-api-ledger-trace.json">local PostgreSQL API/ledger trace</a> and <a href="../ads-four-face-integration-20261202/isolated-https-trace.json">local HTTPS/media trace</a>. Those are separate from the fresh Flutter runs and do not establish deployed staging or phone acceptance.</p>
<h2>Remaining gates</h2><p>Approved environment and explicit isolation evidence; disabled draft/fallback and four uploads/CDN; isolated activation and compatible decision; actual phone rendering/gestures/Skip/CTA and lifecycle; refresh/restart/upgrade endurance; failed media recovery; creative replacement invalidating stale offers; legacy-client compatibility; durable PostgreSQL ledger/campaign reconciliation; paused campaigns and insufficient funds. PostgreSQL concurrency remains a separate gate before managed paid rollout. Approve only exact tested format/placement/presentation rows.</p>
<p><a href="implementation-summary.json">Machine-readable results and native status</a> | <a href="modified-files.json">Exact task files and hashes</a> | <a href="analysis.log">Static analysis</a> | <a href="../../app/outputs/flutter-apk/vaaradhi-four-face-release-1.8.6-30.apk">Preserved general release</a></p></html>'''
(out/'implementation-report.html').write_text(doc, encoding='utf-8')
for href in re.findall(r'href="([^"]+)"', doc):
    assert (out/href).exists(), href
print(json.dumps(dict(tests=results, production_preserved=True, new_activation_approvals=0)))
