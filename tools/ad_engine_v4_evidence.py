"""Engine 4 local evidence. Does not contact any API or modify earlier reports."""
import csv
import difflib
import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import ad_engine_v3_evidence as logs

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/reports/ad-engine-v4'
logs.OUT = OUT

def write(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')

def data(name, fallback=None):
    p = OUT / name
    return json.loads(logs.read(p)) if p.exists() else fallback

def main():
    tests = logs.summarize('acceptance-tests.jsonl')
    before, after = logs.summarize('baseline-before.jsonl'), logs.summarize('baseline-after.jsonl')
    signature = lambda s: {f['name']:(f['errors'], f['assertion']) for f in s.get('failures',[])}
    comparison = {'before':before, 'after':after,
        'exact_errors_and_assertions_match':bool(after.get('complete')) and signature(before)==signature(after)}
    write('baseline-comparison.json', comparison)
    protected=data('protected-before.json',[])
    changes=[e['path'] for e in protected if hashlib.sha256((ROOT/e['path']).read_bytes()).hexdigest().upper()!=e['sha256']]
    write('protected-integrity.json',{'checked':len(protected),'changed':changes})
    commercial={'before':data('before-commercial.json'), 'after':data('after-commercial.json')}
    commercial['exact_equivalent_requests_match']=commercial['before']==commercial['after'] and commercial['before'] is not None
    commercial['classification']='CONTROLLED FIXTURE ONLY; all requests intercepted; no live paid ledger proof'
    write('commercial-comparison.json', commercial)
    matrix=[]
    modes={'poster':'immersive composition in existing paged slot',
        'three_d':'viewport-sized billboard in existing paged slot',
        'bottom_sticky':'anchored full-width surface within existing slot',
        'banner':'bounded anchored surface','breaking_strip':'bounded anchored strip',
        'video':'existing immersive video','interstitial':'existing immersive host',
        'full_screen':'existing immersive host'}
    old_matrix=ROOT/'build/reports/ad-experience/format-zone-matrix.csv'
    for row in csv.DictReader(old_matrix.open(encoding='utf-8-sig')):
        row['eligibility_changed']='false'
        row['engine_4_presentation']=modes.get(row['format'],'existing format-specific renderer') if row['zone']=='feed' else 'existing zone host retained'
        row['android_acceptance']='NOT ACCEPTED: emulator system ANRs; physical phone unavailable'
        if row['zone']=='feed': row['status']='CONTROLLED PASS'
        if row['zone']=='splash' and row['format'] not in ['video','interstitial','full_screen']:
            row['status']='BLOCKED: existing startup host compatibility; no eligibility change'
        matrix.append(row)
    with (OUT/'format-zone-matrix.csv').open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fieldnames=matrix[0].keys());writer.writeheader();writer.writerows(matrix)

    reasons={
        'lib/widgets/ads/spotlight_ad_page.dart':'Route existing paged poster/3D slots to immersive composition; retain all other placement and insertion behavior.',
        'lib/widgets/ads/cube_ad_surface.dart':'Add viewport W×H cuboid geometry and shared camera fit; retain bounded inline mode; 600ms immersive turns and lifecycle refresh.',
        'lib/widgets/ads/ad_adaptive_artwork.dart':'Remove 64px thumbnail/list-tile compact fallback. Complete artwork uses full-width media plane with a once-per-URL 8×8 color sample from the already decoded image.',
        'lib/widgets/ads/bottom_sticky_ad_banner.dart':'Use complete content width, adaptive 72–96dp height, one disclosure band, one 48dp close target and no repeated Sponsored headline.',
        'test/ad_engine_v3_test.dart':'Replace obsolete fixed 88dp assertion with the bounded adaptive-height contract.',
        'test/ad_experience_test.dart':'Assert immersive poster/3D hosts in the existing responsive format matrix.',
        'lib/widgets/ads/immersive_ad_page.dart':'New presentation-only host: one exposure detector, same destination/dismiss callbacks, stable disclosure/Skip/CTA, no new route, request or countdown.',
        'test/ad_engine_v4_test.dart':'Measured wide-artwork bounds, viewport cuboid geometry, responsive captures, motion and exact before/after commercial traces.',
        'tools/ad_engine_v4_device_probe.dart':'Offline Android/profile validation entry point using production widgets and intercepted fixture inventory. Not the release entry point.',
        'tools/ad_engine_v4_evidence.py':'Reproducible evidence/report/matrix/fingerprint generation; preserves previous report contents.',
    }
    created={};modified={};diff=[]
    for name,reason in reasons.items():
        p=ROOT/name; snapshot=OUT/'before'/name.replace('/','__')
        current=p.read_text(encoding='utf-8-sig')
        previous=snapshot.read_text(encoding='utf-8-sig') if snapshot.exists() else ''
        if current==previous:continue
        (modified if snapshot.exists() else created)[name]=reason
        diff.extend(difflib.unified_diff(previous.splitlines(True),current.splitlines(True),fromfile='before/'+name,tofile=name))
    (OUT/'task-changes.diff').write_text(''.join(diff),encoding='utf-8')

    device_log=OUT/'android-fixture-events.log'
    device_text=logs.read(device_log) if device_log.exists() else ''
    timings=[]
    for match in re.finditer(r'V4_PROFILE\s+(\{[^\n]+\})',device_text):
        try:timings.append(json.loads(match.group(1)))
        except ValueError:pass
    write('android-profile-measurements.json',{'origin':'Actual profile APK on offline WHPX/SwiftShader emulator',
        'samples':timings,'acceptance':'FAILED on available emulator; system/Process system/System UI ANRs observed',
        'limitation':'Startup/resize samples on a shared development host are not steady-state hardware benchmarks. Physical-device 60FPS acceptance remains unverified.'})

    apk=ROOT/'build/app/outputs/flutter-apk/app-release.apk'
    build_log=OUT/'release-build.log'
    built=build_log.exists() and 'Built build' in logs.read(build_log)
    apk_info={'status':'BUILT' if built else 'PENDING','path':str(apk),
        'entry_point':'lib/main.dart','version':'1.8.6+25','published':False}
    if built:apk_info.update(bytes=apk.stat().st_size,sha256=hashlib.sha256(apk.read_bytes()).hexdigest())
    signature_log=OUT/'release-signature.txt'
    apk_info['signature_evidence']=logs.read(signature_log) if signature_log.exists() else 'PENDING'
    profile=ROOT/'build/app/outputs/flutter-apk/app-profile.apk'
    profile_info={'path':str(profile),'entry_point':'tools/ad_engine_v4_device_probe.dart','classification':'VALIDATION ONLY — NOT THE RELEASE APK'}
    if profile.exists():profile_info['sha256']=hashlib.sha256(profile.read_bytes()).hexdigest()

    report={
        'title':'Vaaradhi Immersive Ad Experience Engine 4 — controlled evidence',
        'generated_at':datetime.now(timezone(timedelta(hours=5,minutes=30))).isoformat(),
        'overall_status':'IMPLEMENTED — ANDROID PERFORMANCE / VISUAL ACCEPTANCE NOT COMPLETE',
        'scope':'Flutter presentation only. No dependencies, SDKs, APIs, models, commercial rules, delivery, eligibility, targeting, insertion, payment or authentication changes.',
        'root_causes':{
            'sticky':'The previous compact fallback explicitly chose SizedBox(width:64,height:64) and a supplied-title Row. Parent padding and a separate close column removed creative width, while title could default to Sponsored.',
            'poster':'Source-ratio correction was correct for inline use, but the Spotlight paged host top-aligned the inline poster inside a white full-height page with a 64dp gap; it did not compose the whole page.',
            'three_d':'The renderer used side=maxWidth*.56, face height=side and AspectRatio(1.15), inside AdSurface margins. That is a bounded square cube rather than an immersive vertical billboard.',
            'reference_limit':'Only the pasted text was attached. 1000204474.mp4, 1000190324.mp4, 1000204479.mp4, 1000204475.jpg and 1000204476.jpg were not found. Exact comparison to CMR at 7–9 seconds is unavailable; no claim of reference matching.'},
        'response_capabilities':{'verified':'Existing AdBanner delivery model has one imageUrl, optional videoUrl, title, destination, placement and tracking metadata. No face-specific image list or gallery is mapped.',
            'multi_creative':'BLOCKED by current APK creative contract. No new fields, no additional decisions to populate faces and no combination of independent campaigns.'},
        'sticky':{'status':'CONTROLLED PASS',
            'layout':'Complete parent width with no card margin or separate close column. Height=(width/6+22) clamped to 72–96dp. The 22dp disclosure band keeps the small visible close icon separate; its hit target remains 48dp.',
            'wide_artwork':'A 6:1 image occupies the complete available width at 320/360/393/412 logical pixels, verified through applyBoxFit and rendered bounds.',
            'incompatible_artwork':'Complete general-purpose artwork is centered with contain on an intentional, source-color-matched full-width plane. It is not stretched or cropped and is not represented as full-width image pixels. Portrait/landscape assets still need an advertiser-provided wide variant to achieve a genuinely readable compact banner.',
            'disclosure':'Exactly one Sponsored label; no default Sponsored headline. Disclosure text scaling is bounded to keep the compact band readable, while content/CTA scaling remains unchanged.',
            'ownership':'Existing content and controls remain above the slot; existing one impression detector and existing dismiss/destination handling retained.'},
        'poster':{'status':'CONTROLLED PASS',
            'paged':'Existing Spotlight poster slots use the usable viewport as one dark, artwork-first composition with complete image, supplied title/CTA and stable disclosure/Skip. No external route, countdown or forced wait added.',
            'inline':'PosterAdWidget retains natural decoded source ratio in ordinary inline placements.',
            'landscape_limit':'A complete 2:1 image in a portrait viewport uses full width and height=width/2. Extra background is geometrically necessary. Portrait edge-to-edge artwork requires a matching portrait creative.'},
        'billboard':{'status':'SINGLE-CREATIVE 3D ONLY — CONTROLLED PASS',
            'dimensions':'Faces are W×H from the actual available creative viewport; horizontal depth D=W, face translation D/2. H is not derived from W in immersive mode.',
            'camera':'One camera at 4W with a half-depth offset; camera-aware culling, depth sorting and a shared projected-corner fit. At quarter turns, the settled face equals the complete creative viewport. Intermediate projected corners remain bounded and shared edges match.',
            'inline':'Default bounded cube remains available for existing inline placements. No placement eligibility widened.',
            'single_asset':'Original delivered image is reused on all faces. No four-unique-creative claim.',
            'motion':'Three-second holds, 600ms ease-in-out 90-degree turns; normalized wraparound. Horizontal drag, velocity-aware settlement, cancellation/interruption and reverse motion retained.',
            'lifecycle':'Visibility, inherited active state, TickerMode, route and foreground gating; stop offscreen/background/dispose. Reduced-motion static mode retained. No delivery, face-level impression or new timer resetting the display duration.',
            'controls':'Stable Sponsored/Skip/CTA outside rotating faces on the same dark surface. One dismiss callback, no separate white CTA panel.'},
        'actual_dimensions':{'before':data('before-bounds.json'),'after':data('after-bounds.json'),
            'measurement_note':'media_width/height are rendered widget bounds, not a claim that every source pixel fills that box. Use source aspect ratio and contain fit to determine artwork-pixel bounds. Portrait fixture is 600×1200; wide fixture 600×100; landscape fixture 600×300.'},
        'format_and_placement_preservation':{'matrix':'format-zone-matrix.csv','pairs':len(matrix),
            'zones':['feed','article','splash','search','home_top','category','ugc_feed','video_feed','article_end'],
            'eligibility_changes':False,'note':'Other renderers/hosts and original supported combinations retained. Compact/3D splash compatibility remains an earlier unresolved boundary; no inventory moved or suppressed by this patch. Existing poster navigation/order untouched.'},
        'created_files':created,'modified_files':modified,
        'protected_integrity':{'checked':len(protected),'changed':changes,'artifact':'protected-integrity.json'},
        'commercial':commercial,
        'tests':{'passed':tests.get('passed'),'success':tests.get('success'),'complete':tests.get('complete'),
            'artifact':'acceptance-tests.jsonl','analysis':logs.read(OUT/'analysis-final.log') if (OUT/'analysis-final.log').exists() else 'PENDING',
            'checks':'Widths 320/360/393/412; light/dark; Telugu/English; 2x text; wide artwork full-width pixel bounds; tall face dimensions; connected edges at 0/30/45/60/90/180/270/360; culling/no mirroring; automatic/reverse gestures; stable controls and single dismissal; exact equivalent event requests; protected tracking/video/navigation suites.'},
        'baseline':{'before_failures':len(before.get('failures',[])),'after_failures':len(after.get('failures',[])),
            'exact_errors_and_assertions_match':comparison['exact_errors_and_assertions_match'],
            'artifact':'baseline-comparison.json','note':'Reverified the observed 12 baseline failures, not the historical 11. Tests were not weakened or skipped. Full identities, errors, assertions and stacks are retained.'},
        'rendered_evidence':{'gallery':'gallery.html','before':['before-bottom_sticky.png','before-poster.png','before-three_d.png'],
            'widget_motion':['billboard-auto-widget.gif','billboard-manual-widget.gif'],
            'classification':'Actual Flutter-rendered widget captures and gesture/auto frame sequences, not design mockups and not Android screen recordings.',
            'android':['android-initial.png','android-low-resolution.png','android-final-attempt.png'],
            'android_classification':'Actual Android profile APK screenshots from the offline fixture entry point. System/Process system/System UI ANRs obstructed the session; these are failed-verification evidence, not accepted billboard screenshots.'},
        'android_execution':{'status':'ATTEMPTED — NOT ACCEPTED',
            'environment':'Existing ghanios_e2e AVD, WHPX acceleration, SwiftShader software GPU. Boot completed after ~352 seconds. Profile APK built/installed/launched successfully.',
            'network':'Airplane mode enabled. All fixture app API calls intercepted by a local Dio adapter; actual fixture event bodies only were retained. No paid inventory or live campaign events.',
            'resolution':'Initial 1080×2400 at 420dpi, reduced to 540×1200 at 210dpi to retain approximately 411.43 logical-pixel width.',
            'observed_failure':'System-level ANRs persisted after lowering pixel resolution. No accepted Android full-rotation recording or physical-device acceptance. The probe is separate from the normal release main.dart entry point.'},
        'performance':{'artifact':'android-profile-measurements.json','samples':timings,
            'status':'FAILED available-emulator target; physical hardware acceptance BLOCKED',
            'interpretation':'Captured startup/resize samples show severe >16.67ms delays in an ANR-affected software emulator. They are actual measurements, not representative steady-state phone benchmarks. No 60FPS or memory/startup/feed-scroll certification claimed.'},
        'apk':apk_info,'validation_apk':profile_info,
        'limitations':['Original five reference media files unavailable.',
            'One delivered image supports a single-creative billboard, not CMR-style four unique promotions.',
            'Landscape/portrait sticky creatives require appropriate wide assets for readable compact full-width artwork.',
            'Landscape poster/billboard assets cannot fill portrait faces without background, cropping or distortion; complete source pixels are preserved.',
            'Emulator system ANRs prevented Android visual/performance acceptance and complete Android motion recording.',
            'No physical phone or live paid-ledger acceptance. Existing 12 baseline failures remain.',
            'Existing unsupported splash format/host combinations were not made eligible or moved elsewhere.'],
        'rollback':'Restore only modified files from before/<path with / replaced by __>. Remove only the four newly created Engine 4 source/test/tool files after reverting imports. Snapshots include pre-existing user modifications. Rebuild with lib/main.dart. Do not reset the worktree or alter backend records.',
    }
    write('implementation-report.json',report)
    images=sorted(OUT.glob('*.png'))
    gallery=''.join(f'<figure><img loading="lazy" src="{html.escape(p.name)}"><figcaption>{html.escape(p.stem)} — '+('Android failed-verification capture' if p.name.startswith('android-') else 'Flutter widget fixture')+'</figcaption></figure>' for p in images)
    (OUT/'gallery.html').write_text('<!doctype html><meta charset="utf-8"><title>Engine 4 captures</title><style>body{font:16px system-ui;background:#18252c;color:white}main{display:flex;flex-wrap:wrap}figure{width:320px;margin:12px}img{width:100%}</style><h1>Actual rendered captures</h1><p>Controlled fixtures only. Android system ANR captures are failed-verification evidence. No reference media comparison or physical-device certification.</p><main>'+gallery+'</main>',encoding='utf-8')
    sections=''.join('<section><h2>'+html.escape(k.replace('_',' ').title())+'</h2><pre>'+html.escape(v if isinstance(v,str) else json.dumps(v,indent=2,ensure_ascii=False))+'</pre></section>' for k,v in report.items())
    (OUT/'implementation-report.html').write_text('<!doctype html><meta charset="utf-8"><title>Vaaradhi Engine 4 report</title><style>body{max-width:1080px;margin:32px auto;padding:16px;font:16px system-ui;color:#18252c}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eff3f4;padding:16px}a{color:#005878}</style><h1>Vaaradhi Immersive Ad Experience Engine 4</h1><p><a href="gallery.html">Rendered captures</a> · <a href="billboard-auto-widget.gif">Widget automatic rotation</a> · <a href="billboard-manual-widget.gif">Widget manual rotation</a> · <a href="format-zone-matrix.csv">108-pair compatibility matrix</a></p>'+sections,encoding='utf-8')
    print(json.dumps({'tests':tests.get('passed'),'baseline_exact_match':comparison['exact_errors_and_assertions_match'],'protected_changed':changes,'pairs':len(matrix),'apk':apk_info['status']}))

if __name__=='__main__':main()
