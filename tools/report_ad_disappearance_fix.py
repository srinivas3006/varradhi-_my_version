"""Publish reproducible recovery findings without claiming live acceptance."""
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent.parent
out = root/'build/reports/ads-disappearance-fix-20261203'
def log(name):
    raw = (out/name).read_bytes()
    return raw.decode('utf-16' if raw[:2] == b'\xff\xfe' else 'utf-8', errors='replace')
tests = {}
for name in ['frontend-final.log', 'tracking-final.log']:
    matches = re.findall(r'\+(\d+): All tests passed!', log(name))
    assert matches, name
    tests[name] = int(matches[-1])
assert '1 passed' in log('backend-cap-reproduction.log')
assert 'No issues found!' in log('analysis-final.log')
release = json.loads((out/'release-verification.json').read_text())
assert release['version'] == '1.8.6+25' and release['signature_verified']
assert hashlib.sha256((root/release['apk']).read_bytes()).hexdigest() == release['sha256']
source_files = ['lib/core/ads/ad_opportunity.dart', 'lib/core/ads/ad_exposure_tracker.dart',
    'lib/widgets/ads/ad_banner_widget.dart', 'lib/widgets/ads/box_ad_widget.dart',
    'lib/widgets/ads/poster_ad_widget.dart', 'lib/widgets/ads/breaking_strip_ad_widget.dart',
    'lib/widgets/ads/local_listing_ad_widget.dart', 'test/ad_disappearance_regression_test.dart',
    'test/ad_aspect_commercial_test.dart', 'tools/ad_disappearance_backend_test.py',
    'tools/run_ad_disappearance_backend_test.py', 'tools/build_ads_recovery_release.py',
    'tools/report_ad_disappearance_fix.py']
files = [dict(path=p, sha256=hashlib.sha256((root/p).read_bytes()).hexdigest()) for p in source_files]
(out/'modified-files.json').write_text(json.dumps(files, indent=2))
cycles = json.loads((out/'flutter-long-cycles.json').read_text())
cap = json.loads((out/'isolated-actor-cap-trace.json').read_text())
summary = dict(generated_at=datetime.now().astimezone().isoformat(), release=release,
    verified_client_defects=['Failure flags survive a fresh same-creative exposure in five renderers',
        'Unexpired but terminally rejected exposure keeps organic boundary attempted'],
    tests=tests, isolated_postgresql_tests=1, static_analysis='passed', controlled_cycles=cycles,
    cap_reproduction={k:cap[k] for k in ['configured_hourly_cap','configured_daily_cap',
        'counted_impressions','duplicate_impressions_counted','same_identity_restart_remains_suppressed',
        'recovers_after_hour_window','data_reset_used_for_recovery']},
    live_incident_root_cause='Not confirmed; client defects reproduced and fixed; actor-cap symptoms independently reproduced locally',
    production_requests=0, production_settings_modified=False, device_identity_reset=False,
    application_storage_cleared=False, managed_paid_rollout_enabled=False,
    phone_acceptance='pending; no attached physical phone', version_changed=False,
    live_backend_action='Inspect effective cap values and ad_frequency_blocked logs for affected actor/time window',
    test_lab_generated_file='.codex/ads-four-face-local/backend/acceptance/test_disappearance.py',
    backend_fixture_lifetime='Isolated test transaction; fixtures rolled back, not retained production IDs')
(out/'implementation-summary.json').write_text(json.dumps(summary, indent=2))
doc = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Ad disappearance recovery fix</title>
<style>body{font:16px/1.6 system-ui;max-width:1050px;margin:30px auto;padding:0 20px;color:#173047}code{overflow-wrap:anywhere}.status{background:#fff0cd;padding:16px}td,th{border:1px solid #bac8d7;padding:10px;text-align:left}table{border-collapse:collapse;width:100%}</style>
<h1>Advertisement disappearance: verified client fixes and cap reproduction</h1>
<p class="status"><strong>Two client recovery defects fixed. General signed release remains 1.8.6+25.</strong> The exact cause of the user's live incident is not certified without affected-device/backend evidence. Hourly actor-cap suppression was independently reproduced using local PostgreSQL.</p>
<h2>Reproduced and corrected</h2><p>Banner, Box, Poster, Breaking Strip and Local Listing kept media-failure state when an eligible new exposure reused the same creative/URL. Banner, Poster and Strip lacked update recovery; Box and Listing reset only when creative identity/URL changed. The patch resets failure state when offerKey or image URL changes, while rebuilding the same failed exposure still stays hidden and does not loop or inflate impressions.</p>
<p>A terminal server rejection can happen before an exposure TTL ends, for example after creative replacement. The opportunity controller previously kept this rejected offer occupying its boundary until TTL expiry or a generation reset. It now removes the rejected offer and clears that boundary's local attempt state; only a genuine later opportunity requests a new backend decision. The controller does not revive the rejected exposure. Backend eligibility, frequency, actor caps, expiry, visible-only measurements and fresh exposure IDs remain authoritative.</p>
<p><a href="reproduction-before-fixture-corrected.log">Six failing before-fix regressions</a> | <a href="frontend-final.log">Passing final recovery suite</a>. The first test draft missed required model fixture fields; its compiler failure is retained in reproduction-before.log. An initial patched run exposed a test visibility timer and an overly broad tracker validity check; the check was narrowed to terminal rejection and final tests pass. Historical failures are not counted as passes.</p>
<h2>Why restart/reinstall symptoms can be backend caps</h2><p>The local backend contract and decision source default to four counted impressions per ad/actor per hour and twenty per local day, unless effective settings/creative overrides differ. In an isolated APIClient/PostgreSQL test with those values, four unique impressions and four duplicate event attempts produced exactly four counted events. Subsequent refresh and reconstructed client requests with the same installation remained suppressed. Advancing the test clock beyond the hourly window restored delivery without clearing data, changing identity or modifying caps.</p>
<p>This proves the mechanism, not the affected phone's production settings. Reinstalling may create a new installation identity and make capped inventory appear again; doing so is not an acceptable cap recovery strategy. No production cap, campaign, funding, inventory, device ID or application preference was changed. Fixtures in the separate test database were rolled back; test UUIDs are not production proof.</p>
<p><a href="isolated-actor-cap-trace.json">Actual isolated request/response and ledger evidence</a> | <a href="backend-cap-reproduction.log">PostgreSQL test result</a>.</p>
<h2>Fresh checks</h2><table><tr><th>Check</th><th>Result</th></tr>'''
for name, count in tests.items():
    doc += '<tr><td><a href="'+name+'">'+html.escape(name)+'</a></td><td>'+str(count)+' passed</td></tr>'
doc += '''<tr><td>Isolated PostgreSQL cap test</td><td>1 passed</td></tr><tr><td><a href="analysis-final.log">Final static analysis</a></td><td>No issues found</td></tr></table>
<p>Recovery checks include 100 refreshes each for Home/Search, 30 controller recreations, 40 controlled no-fill responses and 40 recoveries, with 230 eligible offers, zero unexpected suppression, unchanged preferences and unchanged installation. These are controlled adapter/fake-clock runs, not physical app restarts or an extended real-phone session. <a href="flutter-long-cycles.json">Cycle evidence</a>.</p>
<p>Tracking regressions cover one impression per exposure, no placeholder impressions, continuous viewability, immutable creative/exposure identity and click deduplication. An old test expected a FilledButton removed by the user's earlier Learn-more request; it was corrected to tap the existing creative, and the final commercial sequence is still impression, viewability, click-through. No Learn-more button was restored. <a href="commercial-trace.json">Controlled commercial event sequence</a>.</p>
<h2>Release artifact</h2><p>'''
doc += '<a href="../../app/outputs/flutter-apk/'+Path(release['apk']).name+'">Download signed recovery release 1.8.6+25</a>. Non-debuggable, package com.varadhi, expected existing release certificate verified. SHA-256: <code>'+release['sha256']+'</code>. Architectures: '+html.escape(release['architectures'])+'.</p>'
doc += '''<p>Normal production API; four-face opt-in, Capability V1 and acceptance-build flags explicitly false. Managed paid rollout not enabled. Prior APKs and generic build artifacts are preserved. <a href="release-verification.json">APK verification</a> | <a href="apk-badging.txt">Version/architecture metadata</a> | <a href="apk-signature.txt">Signature</a> | <a href="preserved-build-artifacts.json">Preservation hashes</a>.</p>
<p>Existing local APKs with versionCode greater than 25 cannot be upgraded to this lower version through normal installation. Do not uninstall/clear data as a diagnostic shortcut; use an authorized phone on version 25 for an identity-preserving update test. Store publication is separate and was not performed.</p>
<h2>Backend developer follow-up</h2><p>Please inspect the effective ADS_FREQUENCY_HOURLY_CAP, ADS_FREQUENCY_DAILY_CAP and each creative's daily_max_impressions_per_user for the affected actor/time window. Correlate ad_frequency_blocked cap/count logs, decision reason, compatible inventory, campaign pause/funding/reservations and durable counted impressions. The local default-four test reproduces the reported suppression-after-refresh plus persistence-after-restart. Confirm whether live suppression is policy or a server defect. Any business change to caps must be explicit; the APK must not bypass them, rotate installation identity, fabricate impressions or increase density.</p>
<p>Live incident closure needs sanitized decisions from the affected installation and timestamps when disappearance starts. The public no_eligible_ads reason alone does not distinguish actor caps from empty/paused/funded-out inventory. No live production request or paid event was generated during this task. Physical upgrade, real navigation/restart endurance, actual CDN recovery and deployed ledger reconciliation remain pending.</p>
<h2>External guidance reviewed</h2><p>Google documents refresh rates controlled by ad configuration and disposal of failed/unused ad objects in <a href="https://developers.google.com/admob/flutter/banner">its Flutter banner guide</a>; <a href="https://support.google.com/admob/answer/6244508">AdMob frequency caps</a> explain suppression by configured limits. Unity documents distinct capped/no-fill/load errors in <a href="https://docs.unity.com/en-us/grow/levelplay/sdk/flutter/advanced-settings">Flutter advanced settings</a> and warns against reusing destroyed ad objects in <a href="https://docs.unity.com/en-us/grow/levelplay/sdk/unity/troubleshooting/troubleshooting-load-errors">load troubleshooting</a>. These inform lifecycle/error distinctions; they do not replace Vaaradhi's backend contract. No new advertising SDK was installed.</p>
<p><a href="modified-files.json">Exact changed files and source hashes</a> | <a href="implementation-summary.json">Machine-readable summary</a></p></html>'''
(out/'implementation-report.html').write_text(doc, encoding='utf-8')
for href in re.findall(r'href="([^"]+)"', doc):
    if not href.startswith('https://'):
        assert (out/href).exists(), href
print(json.dumps(dict(tests=tests, backend_passed=1, apk=release['apk'], sha256=release['sha256'])))
