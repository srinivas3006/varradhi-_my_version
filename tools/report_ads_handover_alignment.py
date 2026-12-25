"""Record alignment with the latest user-supplied backend handover."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent.parent
out = root/'build/reports/ads-handover-alignment-20261203'
def read(name):
    raw = (out/name).read_bytes()
    return raw.decode('utf-16' if raw[:2] == b'\xff\xfe' else 'utf-8', errors='replace')
tests = re.findall(r'\+(\d+): All tests passed!', read('tests.log'))
assert tests and int(tests[-1]) == 92
assert 'No issues found!' in read('analysis.log')
assert 'version: 1.8.6+25' in (root/'pubspec.yaml').read_text()
paths = ['lib/core/ads/ad_opportunity.dart', 'lib/spotlight/spotlight_controller.dart',
         'lib/models/ad_banner.dart', 'lib/models/ad_three_d_creative.dart',
         'test/ad_four_face_contract_test.dart', 'test/ad_revenue_engine_test.dart',
         'test/spotlight_ad_decision_frequency_test.dart', 'tools/report_ads_handover_alignment.py']
manifest = [dict(path=p, sha256=hashlib.sha256((root/p).read_bytes()).hexdigest()) for p in paths]
(out/'modified-files.json').write_text(json.dumps(manifest, indent=2))
prior = json.loads((root/'build/reports/ads-disappearance-fix-20261203/release-verification.json').read_text())
assert hashlib.sha256((root/prior['apk']).read_bytes()).hexdigest() == prior['sha256']
summary = dict(generated_at=datetime.now().astimezone().isoformat(), contract_source=
    'User attachment 538242f5-7b1e-453a-a456-d367a6250e29/Pasted text.txt',
    fixes=['Actual current parent boundary only by default, including Spotlight/Reels/Shorts',
           'Optional tracking.creative: freeze same-response public four-face fields when absent; validate supplied snapshot strictly'],
    frontend_tests_passed=92, static_analysis='passed', pubspec_version='1.8.6+25',
    apk_rebuilt=False, prior_recovery_apk=prior['apk'], prior_apk_unchanged=True,
    four_face_general_opt_in=False, capability_v1_general_opt_in=False,
    paid_rollout_enable_action=False, production_requests=0,
    live_actor_caps='source defaults 4/hour and 20/day per creative; effective production settings remain backend-owned',
    physical_phone_and_joint_ledger_acceptance='pending')
(out/'implementation-summary.json').write_text(json.dumps(summary, indent=2))
doc = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Backend ads handover alignment</title><style>body{font:16px/1.6 system-ui;max-width:1000px;margin:30px auto;padding:0 20px;color:#183047}.status{padding:16px;background:#fff0ca}code{overflow-wrap:anywhere}</style>
<h1>Backend ads handover alignment</h1><p class="status"><strong>Two additional source corrections implemented and tested. Existing APK predates these corrections; no new APK was built during this review.</strong> App version remains 1.8.6+25. General four-face and Capability V1 opt-ins remain disabled; no managed paid rollout or live test was performed.</p>
<h2>Unnecessary future reservations removed</h2><p>Spotlight requested both the current story's offer and the next story's offer. Reels/Shorts inherited a controller default probing one ahead. A managed decision can reserve capacity even if the user refreshes or leaves before reaching that story. The default now requests only the genuine current parent boundary, and Spotlight's explicit next-story decision was removed. News/media preloading is unaffected. No content index, placement or frequency is hardcoded; the backend still decides spacing, actor caps and eligibility. Fast swipes coalesce to the latest actual boundary.</p>
<h2>Optional creative snapshot</h2><p>The supplied handover describes tracking.creative as optional. Earlier local four-face documentation always included it, and the parser rejected its absence. When the field is omitted, the parser now freezes the actual named face URLs, fallback, destination and mode from the same selected response. It preserves the server's real exposure ID, expiry and variant; no other creative lookup or invented exposure is used. A supplied snapshot is still validated strictly, including empty/malformed/mismatched maps. Copying a changed fallback onto an existing bound exposure remains invalid. Missing/unsafe face assets and invalid tracking remain rejected.</p>
<h2>Contract comparison</h2><p>Active reader delivery uses v2 decisions, trailing slashes and stable device headers. Context omits unknown language/location; fixed non-story slots omit the index. Positive backend decisions are not subjected to a second spacing check. Offers stay in memory; event/click identity and selected media remain bound. Visible paint, continuous image/video viewability, duplicate acknowledgement, ordered click-through, bounded valid-offer retries and video seek/background exclusions remain in the existing tracker. No third-party advertising SDK is initialized by these changes.</p>
<p>Backend recognition of twelve formats/nine zones still does not mean every host supports every combination. The existing host registry remains authoritative. The reader flow does not gain admin/upload/financial APIs or credentials.</p>
<h2>Verification and boundaries</h2><p><a href="tests.log">92 targeted tests passed</a>, covering optional snapshots, strict mismatch rejection, immutable binding, host opt-ins, real index cadence, backpressure, 100 refetches/30 reconstructed clients, and the earlier media-error/rejected-offer fixes. <a href="analysis.log">Static analysis passed</a>. These are controlled local tests; physical phone, deployed delivery, CDN and durable live ledger acceptance remain pending. No new activation rows are approved.</p>
<p>The handover confirms the separate source-default actor caps of four/hour and twenty/day per creative. The earlier <a href="../ads-disappearance-fix-20261203/isolated-actor-cap-trace.json">isolated PostgreSQL reproduction</a> showed why suppression can survive a restart with unchanged identity. That is earlier local evidence, not this user's live production cause. Effective caps, paused/funded-out inventory and the affected actor's decision logs still need backend correlation. No cap bypass or identity reset was introduced.</p>
<p><a href="modified-files.json">Exact source files and hashes</a> | <a href="implementation-summary.json">Machine-readable summary</a>. The previously delivered recovery APK remains unchanged and does not include these additional source edits.</p></html>'''
(out/'implementation-report.html').write_text(doc, encoding='utf-8')
for href in re.findall(r'href="([^"]+)"', doc):
    assert (out/href).exists(), href
print(json.dumps(dict(tests_passed=92, static_analysis='passed', version='1.8.6+25', apk_rebuilt=False)))
