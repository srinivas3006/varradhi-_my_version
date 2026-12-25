"""Finalize the four-side handover only after signed APK verification exists."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
out = root / 'build/reports/ads-four-face-enabled-20261203'
build = root / 'build/reports/release-latest-20261203T225315'
verification = json.loads((build / 'release-verification.json').read_text())
assert verification['version'] == '1.8.6+25'
assert verification['four_face_enabled'] is True
assert verification['capability_v1_enabled'] is False
assert verification['debuggable'] is False
assert verification['signature_verified'] is True
apk = root / verification['apk']
assert hashlib.sha256(apk.read_bytes()).hexdigest() == verification['sha256']
snapshot = json.loads((build / 'source-sha256.json').read_text())
for source, digest in snapshot.items():
    assert hashlib.sha256((root / source).read_bytes()).hexdigest() == digest

summary_path = out / 'implementation-summary.json'
summary = json.loads(summary_path.read_text(encoding='utf-8'))
summary.update(
    status='Four-side delivery enabled; signed release built and locally verified; phone acceptance pending',
    updated_at=datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat(),
    apk=verification,
    compiled_source_unchanged=True,
)
summary_path.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
apk_link = '../../' + verification['apk'].removeprefix('build/')
html = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Four-side ads enabled</title>
<style>body{font:16px/1.6 system-ui;max-width:1050px;margin:30px auto;padding:0 18px;color:#183047}.status{background:#fff1cc;padding:16px}code{overflow-wrap:anywhere}</style>
<h1>Four-side ads enabled</h1><p>Verified TIME. Version <strong>1.8.6+25</strong>.</p>
<p><a href="APK_LINK">Download signed four-side release APK</a><br>SHA-256: <code>APK_SHA</code></p>
<p class="status">Four-side opt-in is enabled for supported Spotlight, search and splash hosts on the production API. This follows the latest request for four-side ads and replaces the previous general-release opt-out. This is a normal production-origin APK, not an isolated test harness. Physical phone and joint ledger acceptance remain pending; no matrix approval, managed paid activation or backend deployment is claimed.</p>
<h2>What changed</h2><ul><li>Normal releases opt in only for the exact HTTPS production origin. An explicit <code>ADS_FOUR_FACE_3D_VERIFIED=false</code> still supports rollback.</li>
<li>Only <code>spotlight_inline/feed</code>, <code>search_inline/search</code> and <code>splash_single/splash</code> send <code>supports_four_face_3d:true</code>. They send their compatible <code>supported_ad_types</code> list, or an exclusive exact <code>ad_type</code> when requested. General Capability V1 remains off for other hosts.</li>
<li>POST decisions use tracking v2, actual content indices and the saved phone installation identity. GET inventory never opts in. No production creative ID, frequency, device identity or backend-owner exposure is hardcoded.</li>
<li>Normal 3D and four-side ads coexist. Backend ranking, eligibility, frequency and caps choose the delivered offer. Frequency 15 is covered by the Spotlight test; it is not forced into runtime code.</li>
<li>Front/right/back/left, fallback and exposure remain bound together. Visible presentation tracking is shared, with no separate face impressions. Blank destinations stay non-clickable.</li>
<li>The APK includes the previous full-viewport Spotlight/splash rotation, blank-destination validation and recovery fixes. Inline search retains its allocated inline geometry.</li></ul>
<h2>Evidence</h2><ul><li><a href="tests.log">107 regressions passed</a>.</li><li><a href="rollback-tests.log">6 rollback-configuration tests passed</a>.</li><li><a href="final-enablement-tests.log">6 final focused enablement tests passed</a>. Test runs overlap; counts are not added as unique test identities.</li><li><a href="analysis.log">Final static analysis clean</a>.</li>
<li><a href="../release-latest-20261203T225315/release-verification.json">APK version, signature, architectures and hash</a>; <a href="../release-latest-20261203T225315/build-command.json">exact build command</a>; <a href="../release-latest-20261203T225315/source-sha256.json">compiled source manifest</a>; <a href="../release-latest-20261203T225315/preserved-build-artifacts.json">restored generated artifacts</a>. Earlier named APK hashes were checked by the builder.</li>
<li><a href="../ads-viewport-rotation-20261203/implementation-report.html">Previous unchanged-renderer viewport tests and synthetic captures</a>. These are historical local render evidence, not phone proof for this APK.</li><li><a href="implementation-summary.json">Complete source/test/build handover</a>.</li></ul>
<h2>Acceptance boundary</h2><p>No live API decision/event or artificial paid impression was generated by this task. Production-origin unit requests were intercepted with fixture adapters; fixture IDs are not durable production ledger evidence. No campaign, budget, upload, activation, production record or backend deployment was modified.</p>
<p>On an authorized phone, verify actual CDN loading, rotation, foreground viewability, refresh/reopen recovery and one presentation impression. Capture that phone's fresh ad_id/exposure_id, genuine content index, timezone timestamps and sanitized decision/event sequence for durable ledger reconciliation. Do not reuse another device's exposure. Phone/GPU performance, paused-campaign and insufficient-funding acceptance remain pending.</p></html>'''
html = (html.replace('TIME', summary['updated_at'])
        .replace('APK_LINK', apk_link).replace('APK_SHA', verification['sha256']))
(out / 'implementation-report.html').write_text(html, encoding='utf-8')
print(json.dumps({'apk': str(apk), 'sha256': verification['sha256'],
                  'report': str(out / 'implementation-report.html')}))
