"""Read-only source/evidence audit; writes a separate public admin handover."""
import csv
import hashlib
import html
import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

root = Path(__file__).resolve().parent.parent
out = root / 'build/reports/ads-admin-compatibility-handover-20261203'
prior = root / 'build/reports/ads-four-face-integration-20261202'
out.mkdir(parents=True, exist_ok=True)
source = (root / 'lib/core/ads/ad_host_capabilities.dart').read_text()
formats = re.findall(r"'([^']+)'", source.split('recognizedFormats = {')[1].split('};')[0])
zones = ['feed', 'article', 'splash', 'search', 'home_top', 'category', 'ugc_feed', 'video_feed', 'article_end']
hosts = []
for match in re.finditer(r'static const (\w+)\s*=\s*AdHostCapabilities\((.*?)\);', source, re.S):
    body = match[2]
    head = re.match(r"\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*\{(.*?)\}", body, re.S)
    assert head, match[1]
    mode = re.search(r"mode:\s*'([^']+)'", body)
    hosts.append(dict(host=head[1], zone=head[2], formats=re.findall(r"'([^']+)'", head[3]),
                      ui_presentation=mode[1] if mode else 'inline',
                      four_faces='supportsFourFace3D: true' in body))
assert len(hosts) == 15 and len(formats) == 12

def save_csv(name, rows):
    with (out / name).open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

matrix = []
for fmt in formats:
    for zone in zones:
        for presentation in ['single_image', 'four_faces']:
            accepted = [h for h in hosts if h['zone'] == zone and fmt in h['formats']
                        and (presentation == 'single_image' or (fmt == 'three_d' and h['four_faces']))]
            matrix.append(dict(format=fmt, placement=zone, backend_presentation=presentation,
                               source_supported=bool(accepted),
                               hosts='; '.join(h['host'] for h in accepted),
                               host_ui_presentations='; '.join(sorted({h['ui_presentation'] for h in accepted})),
                               new_activation_approved=False,
                               activation_status='PENDING_JOINT_STAGING_ACCEPTANCE' if accepted else 'UNSUPPORTED_DO_NOT_ACTIVATE'))
save_csv('format-placement-presentation.csv', matrix)
compact = []
for fmt in formats:
    row = {'format': fmt}
    for zone in zones:
        matching = [r for r in matrix if r['format'] == fmt and r['placement'] == zone and r['source_supported']]
        row[zone] = ' + '.join(r['backend_presentation'] for r in matching) or 'unsupported'
    compact.append(row)
save_csv('format-placement-summary.csv', compact)
save_csv('host-rendering-matrix.csv', [dict(host=h['host'], placement=h['zone'], format=f,
    ui_presentation=h['ui_presentation'], backend_presentation=p,
    activation_status='PENDING_JOINT_STAGING_ACCEPTANCE') for h in hosts for f in h['formats']
    for p in (['single_image', 'four_faces'] if f == 'three_d' and h['four_faces'] else ['single_image'])])

release = json.loads((prior / 'release-verification.json').read_text())
apk = root / release['apk']
assert hashlib.sha256(apk.read_bytes()).hexdigest() == release['sha256']
manifest = json.loads((prior / 'task-source-manifest.json').read_text())
drift = [r['path'] for r in manifest if r['path'].startswith('lib/')
         and hashlib.sha256((root/r['path']).read_bytes()).hexdigest() != r['after']]
assert not drift, drift
now = datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat()
deployment_confirmation = dict(
    source='Backend developer confirmation relayed by user; not independently inspected on server',
    environment='production', image_tag='74ea632173ffed519fe9a9d6ee3da41f47852ee0',
    migration='0013_four_face_creatives', migration_status='reported applied',
    django_checks='reported passed', backend_health='reported healthy',
    isolated_acceptance_environment='not yet arranged',
    production_test_inventory_requires='explicit owner approval and verified isolation from ordinary readers',
    require_payment_false_establishes_isolation=False,
    postgresql_concurrency_acceptance='separate pending gate before managed paid rollout')
(out/'backend-deployment-confirmation.json').write_text(json.dumps(deployment_confirmation, indent=2), encoding='utf-8')
summary = dict(generated_at=now, apk=release, evidence_kind='existing local evidence reviewed; no new live tests',
    backend_deployment_confirmation=deployment_confirmation,
    registry_sha256=hashlib.sha256(source.encode()).hexdigest(), production_source_drift=drift,
    combinations=len(matrix), default_format_zone_pairs=sum(r['source_supported'] for r in matrix if r['backend_presentation']=='single_image'),
    four_face_format_zone_pairs=sum(r['source_supported'] for r in matrix if r['backend_presentation']=='four_faces'),
    new_activation_approvals=[], staging_acceptance='pending', physical_acceptance='pending',
    recurring_delivery_issue='controlled recovery tests pass; permanent physical/staging resolution not certified')
(out/'handover-summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')

def link(path, label):
    return '<a href="'+html.escape(path, quote=True)+'">'+html.escape(label)+'</a>'

rows = ''.join('<tr><th>'+html.escape(r['format'])+'</th>'+''.join('<td>'+html.escape(r[z])+'</td>' for z in zones)+'</tr>' for r in compact)
evidence = [
 ('final-source-tests.log', '61 final-source Flutter tests passed'),
 ('backend-tests.log', '117 isolated PostgreSQL backend tests passed'),
 ('isolated-api-ledger-trace.json', 'Local API request/response IDs, timestamps, duplicate suppression, creative-change and expiry rejection'),
 ('isolated-https-trace.json', 'Actual loopback HTTPS/media/ledger trace; Python client, not native Flutter end-to-end'),
 ('android/acceptance.json', 'Partial synthetic emulator acceptance and explicit limitations'),
 ('rotation/two-revolutions.mp4', 'Controlled raster animation; not native performance proof'),
 ('implementation-report.html', 'Complete implementation and evidence boundaries')]
doc = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Admin APK compatibility handover</title><style>body{font:16px/1.55 system-ui;max-width:1200px;margin:30px auto;padding:0 18px;color:#183047}table{border-collapse:collapse;font-size:12px}td,th{border:1px solid #bccbd7;padding:8px;text-align:left}.scroll{overflow:auto}.status{background:#fff1cc;padding:16px}code{overflow-wrap:anywhere}</style>
<h1>Admin APK compatibility handover</h1>'''
doc += '<p>Evidence reviewed '+html.escape(now)+'. No campaign, deployment, activation flag or production data changed.</p>'
doc += '<p class="status"><strong>No new combinations approved for activation.</strong> Source support and controlled tests are not joint staging acceptance. Keep unverified combinations, Capability V1 and four-face production inventory disabled. This handover does not revoke independently documented earlier approvals.</p>'
doc += '<h2>Build</h2><p>Signed release <strong>1.8.6+30</strong>, package com.varadhi, non-debuggable. '+link('../../app/outputs/flutter-apk/'+apk.name, 'Download release APK')+'. SHA-256: <code>'+release['sha256']+'</code>.</p>'
doc += '<p>This is the normal production-origin build (https://api.vaaradhinews.com), not an isolated staging build. ADS_FOUR_FACE_3D_VERIFIED=false and ADS_HOST_CAPABILITY_V1_VERIFIED=false. A dedicated staging-origin candidate is pending an approved isolated acceptance environment. The synthetic emulator harness is a separate debug build and is not a staging delivery candidate.</p>'
doc += '<h2>Backend deployment confirmation</h2><p>The backend developer reports production image <code>74ea632173ffed519fe9a9d6ee3da41f47852ee0</code>, migration <code>0013_four_face_creatives</code> applied, Django checks passed and backend healthy. This is developer-supplied confirmation relayed by the user, not an independent server inspection. '+link('backend-deployment-confirmation.json', 'Recorded deployment confirmation')+'. Deployment is reported complete; isolated acceptance and activation approval remain pending.</p><p>Separate staging is preferred. Production test inventory requires explicit owner approval and verified isolation from ordinary readers. <code>require_payment:false</code> alone does not isolate public delivery. No production test inventory or commercial requests were created by this handover.</p>'
doc += '<h2>All formats, placements and presentations</h2><p>'+str(summary['default_format_zone_pairs'])+' default format/zone pairs and '+str(summary['four_face_format_zone_pairs'])+' four-face pairs have source host support. All require joint acceptance for new activation. Unsupported cells must remain disabled. Backend single_image means legacy/default presentation; video formats still use their video renderer. It does not turn videos into images.</p>'
doc += '<p>'+link('format-placement-presentation.csv', 'Complete 216-row presentation matrix')+' | '+link('host-rendering-matrix.csv', 'Exact host and UI presentation matrix')+' | '+link('format-placement-summary.csv', 'Compact 12 by 9 matrix')+'</p>'
doc += '<div class="scroll"><table><tr><th>Format</th>'+''.join('<th>'+z+'</th>' for z in zones)+'</tr>'+rows+'</table></div>'
doc += '''<p>Feed is an aggregate zone: Spotlight supports 11 formats; Home inline supports seven; bottom_sticky belongs to Home, not Spotlight. Global floating corner supports legacy single-image 3D only. Article exit requests interstitial in feed. Never infer that every feed host renders every feed format.</p>
<h2>Four-face contract and artwork</h2><p>Only three_d at feed/spotlight_inline (paged immersive), search/search_inline (inline), and splash/splash_single (immersive) supports four_faces. Backend revision 2026-12-02.four-faces-v1 requires deployed compatibility verification. Home inline, corner, article, article_end, category, UGC, Reels and Shorts do not opt in.</p>
<p>Four named independent images (front, right, back, left), one bound static fallback and shared destination; no per-face exposure or click, no variant selection. All faces preload atomically; failures use the bound fallback or leave the host unavailable. Rotation is continuous connected cuboid geometry, not four unrelated offers.</p>
<p>Backend imposes no universal pixel size or aspect ratio. Design recommendation for Spotlight/Splash: all four sides plus fallback at matching 1080 x 2340 (6:13) portrait. Search inline defaults to width / 1.15 height (1.15:1 host); preview separately, since portrait artwork will have space around it. Aspect is preserved with contain, without intentional cropping/stretching; perspective and diagonal background gaps are expected. Client decode targets cap at 1080 x 2400; that is a resource limit, not an upload requirement.</p>
<p>Provisional artwork safe area: keep critical text/logo within the central 80%, away from top-left Sponsored and top-right Skip/close overlays and platform bars. This 10% inset is a design recommendation, not a certified numeric safe-area contract. Validate actual controls and phone insets for every placement before approval.</p>
<h2>Identity, impressions and event integrity</h2><p>Decision and event paths use tracking_version=2. Existing installation identity is restored from secure storage/preferences, not generated per request. Existing session ID is restored and sent in X-Session-ID when present; guests may have no session and use their installation identity. Login/logout can change account session; session is not claimed immutable across identity changes.</p>
<p>Exposure ID and bound creative remain unchanged through impression, viewability, click and transport retry. The painted creative must be on an active foreground route with at least 50% visibility (some hosts stricter). Impression occurs after eligible paint; viewability requires continuous one second for images or two for video. Fetch/preload alone emits no impression. Per-exposure queues suppress repeated events and rapid clicks; backend recorded:false dedup is treated as acknowledged. Rotation and fallback do not create extra exposures. Arbitrary sibling occlusion and transformed geometry remain device acceptance boundaries.</p>
<p>Pending event recovery is in memory and expiry-aware. Process death can lose unsent events; no durable cross-restart telemetry outbox is claimed. Server ledger dedup remains authoritative.</p>
<h2>Frequency and recurring delivery</h2><p>Indexed hosts send genuine organic content_index to backend decisions. Same-generation boundaries deduplicate; refresh/navigation/context reset requests fresh decisions, not reuse expired private exposures. Backend eligibility, frequency, actor caps, campaign state and funds remain authoritative. Negative decisions can be reconsidered after 60 seconds on a genuine trigger; no background polling. Transient failures use bounded retry/backoff and honor Retry-After. Legacy insertion uses display_frequency with a default of five when unset; fixed slots follow their mount/appearance lifecycle rather than organic article spacing.</p>
<p>Restart reconstructs client state, restores installation identity and obtains fresh offers; it does not clear server caps. Controlled tests passed 100 refetches and 30 reconstructed clients with unique exposures and one impression each. Another synthetic emulator harness completed 30 activity restarts, but media readiness after every restart was not proven. The reported real-world recurring delivery failure is not certified permanently resolved; staging and physical-phone endurance remain pending.</p>
<h2>Evidence and missing acceptance</h2><ul>'''
doc += ''.join('<li>'+link('../ads-four-face-integration-20261202/'+p, label)+'</li>' for p,label in evidence)
doc += '''</ul><p>These are historical local test runs reviewed today, not fresh staging tests. Isolated traces contain actual local test UUIDs/timestamps; fixtures were cleaned up and are not production delivery IDs. Local no-payment campaigns produced no invoice; no live commercial events were sent. No tokens, installation secrets, TLS keys or credentials are included.</p>
<p>Rendering/click/dedup/expiry have controlled local evidence. Pause-angle continuity has a final-source Flutter test; emulator captures predate that final correction. Native video captured only 4.83 seconds, not two full native revolutions. Final APK native lifecycle, paused-campaign and insufficient-funding staging scenarios, all supported host journeys, ledger/report reconciliation and physical-device tests remain pending. Local no-payment accounting does not prove paid insufficient-funding behavior.</p>
<h2>Exact activation gate</h2><ol><li>Backend deployment is reported complete. Arrange an approved isolated acceptance environment, preferably staging, with its deployed revision and sanctioned inventory/ledger access. Production testing requires explicit owner approval and verified reader isolation.</li><li>Build a separately configured acceptance candidate for that verified origin; keep Capability V1 and four-face opt-ins disabled in the general release.</li><li>Jointly create a disabled four-face draft, verify all four uploads/CDN assets, then activate only isolated test inventory and request a compatible decision.</li><li>On a phone, verify each proposed format/zone/host/presentation: rendering, viewability, click-through, expiry, pause/resume, paused campaigns, insufficient funds, navigation and delivery after refresh/restart. Confirm creative replacement invalidates stale offers and legacy clients remain unaffected.</li><li>Record real acceptance ad_id/exposure_id, placement, timezone timestamps and request/response sequence; reconcile durable ledger, campaign reports and funding effects.</li><li>Approve only format/placement/presentation rows actually tested and accepted. Unaccepted and unsupported rows remain disabled. PostgreSQL concurrency acceptance remains a separate requirement before managed paid rollout.</li></ol></html>'''
(out/'admin-handover.html').write_text(doc, encoding='utf-8')
for href in re.findall(r'href="([^"]+)"', doc):
    assert (out/href).exists(), href
assert len(matrix) == 216
print(json.dumps({k:summary[k] for k in ['combinations','default_format_zone_pairs','four_face_format_zone_pairs','new_activation_approvals','production_source_drift']}))
