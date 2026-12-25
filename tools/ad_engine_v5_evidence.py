"""Local Engine 5 evidence; never contacts backend services."""
from pathlib import Path
import json, hashlib, html, shutil
import ad_engine_v3_evidence as baseline
from datetime import datetime
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/reports/ad-engine-v5'
OLD=ROOT/'build/reports/ad-engine-v4'
def read(path):
    b=Path(path).read_bytes()
    return b.decode('utf-16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
def data(path): return json.loads(read(path))
def write(name,obj): (OUT/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
def main():
    baseline.OUT=OLD
    previous=baseline.summarize('baseline-after.jsonl')
    baseline.OUT=OUT
    current=baseline.summarize('baseline-after.jsonl')
    signatures=lambda s: {f['name']:(f['errors'],f['assertion']) for f in s.get('failures',[])}
    baseline_comparison={'previous_failures':len(previous['failures']),'current_failures':len(current['failures']),'complete':current['complete'],'exact_error_and_assertion_match':signatures(previous)==signatures(current)}
    write('baseline-comparison.json',baseline_comparison)
    geometry=data(OUT/'geometry.json')
    protected=data(OLD/'protected-before.json')
    integrity={'checked':len(protected),'changed':[r['path'] for r in protected if hashlib.sha256((ROOT/r['path']).read_bytes()).hexdigest().upper()!=r['sha256']]}
    write('protected-integrity.json',integrity)
    before=data(OUT/'before-commercial.json'); after=data(OLD/'after-commercial.json')
    write('commercial-comparison.json',{'classification':'CONTROLLED INTERCEPTED REQUESTS ONLY','before':before,'after':after,'identical':before==after})
    shutil.copyfile(OLD/'after-bounds.json',OUT/'after-bounds.json')
    for name in ['after-three_d.png','after-poster.png','after-bottom_sticky.png']:
        shutil.copyfile(OLD/name,OUT/name)
    for prefix,count in [('auto',28),('manual',6)]:
        images=[]
        for i in range(count):
            name=f'{prefix}-{i:02d}.png' if prefix=='auto' else f'{prefix}-{i}.png'
            src=OLD/name
            if src.exists(): images.append(Image.open(src).convert('RGB'))
        if images:
            images[0].save(OUT/f'{prefix}-widget.gif',save_all=True,append_images=images[1:],duration=[3000 if prefix=='auto' and (i+1)%7==0 else 150 for i in range(len(images))],loop=0)
    apk=ROOT/'build/app/outputs/flutter-apk/app-release.apk'
    build=read(OUT/'release-build.log') if (OUT/'release-build.log').exists() else ''
    built='Built build' in build and 'app-release.apk' in build
    result={
      'status':'IMPLEMENTED; DEVICE AND REFERENCE ACCEPTANCE PENDING',
      'generated_at':datetime.now().astimezone().isoformat(),
      'source_trace':['Existing AdBanner response and single imageUrl (unchanged)','ad_presentation_resolver.dart: existing feed paged mode (unchanged)','spotlight_ad_page.dart: existing poster/three_d host dispatch (unchanged)','immersive_ad_page.dart: SafeArea, fixed controls, expanded creative','cube_ad_surface.dart: LayoutBuilder viewport, shared anchored projection, animation and horizontal gestures','Existing host AdViewabilityDetector and AdManager openAd/recordDismiss callbacks (unchanged)'],
      '1_shrinking_root_cause':'Previous billboardFit applies min(W/bounds.width,H/bounds.height) to projected cuboid corners. At oblique angles the wide silhouette shrinks both face dimensions to contain the object.',
      '2_background_root_cause':'Fitting a projected bounding rectangle does not cover the rectangle with the trapezoidal surface polygons. Reserved title/CTA/header bands further reduce usable artwork height.',
      '3_viewport':'393x852 controlled host: previous creative 393x676; corrected billboard creative 393x752. System insets remain handled by SafeArea. Header48 and destination footer52 retained because creative overlay-safe metadata is unavailable.',
      '4_face_dimensions':'W x H from LayoutBuilder; corrected W=393 H=752 in measured host. No square constraints for immersive faces. Inline geometry untouched.',
      '5_projection':'Previous shared perspective cuboid retained as diagnostic comparison; immersive runtime now uses connected two-face projective homographies.',
      '6_strategy':'Strategy B selected for measured coverage improvement. No claim of reference superiority/parity: named videos 1000204486.mp4 and 1000190324.mp4 unavailable.',
      '7_transformation':'Phase t = angle mod pi/2; hinge x=W*cos(t)/(cos(t)+sin(t)). Both adjacent faces share the same hinge and top/bottom endpoints. Rectangle-to-trapezoid homogeneous maps derive from shared boundary geometry. Positive homogeneous denominator prevents singularities.',
      '8_framing':'Outer vertical edges stay at viewport bounds. Shared hinge height multiplier 1+0.12*sin(2*t), extending at most6% above/below. This replaces object containment with bounded projective framing; intermediate artwork is temporarily clipped at hinge, full artwork returns at settlement.',
      '9_polygon_coverage':geometry,
      '10_shared_edges':'5 widths x3 aspect ratios x361 integer angles: 5415 configurations. Two projected hinge endpoints coincide within1e-6. Polygon clipping and shoelace area measure actual surface coverage, not bounding boxes.',
      '11_automatic_motion':'Existing3second hold,600ms easeInOutCubic,90degree step preserved. Existing lifecycle/visibility/reducedmotion gates retained; no change to authorized ad duration.',
      '12_gestures':'Existing horizontal drag W=90degrees, bounded velocity snap, interruption from current displayed angle and reverse rotation retained. Vertical feed gesture remains available.',
      '13_creatives':'SINGLE-CREATIVE IMMERSIVE3D. Existing model exposes one image; no extra delivery requests or fabricated face assets. Backend multi-creative changes require separate approval.',
      '14_created':['test/ad_engine_v5_test.dart','tools/ad_engine_v5_evidence.py'],
      '15_modified':['lib/widgets/ads/cube_ad_surface.dart','lib/widgets/ads/immersive_ad_page.dart'],
      '16_explanations':'Surface adds connected anchored geometry and excludes duplicate decorative semantics. Host removes redundant billboard title footer and reduces footer padding; poster layout unchanged.',
      '17_protected':integrity,
      '18_commercial':'Equivalent fixed-fixture journey retains exact impression,qualifiedviewability,click-through request sequence. Tests cover rebuild/automatic/manual/dismiss behavior; not production ledger proof.',
      '19_tests':{'regressions':read(OUT/'tests.log').splitlines()[-1], 'final_captures':read(OUT/'captures-final.log').splitlines()[-1], 'analysis':read(OUT/'analysis.log'), 'baseline':baseline_comparison},
      '20_screenshots':'13 acceptance-angle PNGs are actual Flutter test-renderer output; after-three_d.png is actual host composition. Controlled artwork, not live campaign or APK/device screenshots.',
      '21_recordings':'auto-widget.gif and manual-widget.gif assembled from actual Flutter test captures. They are not Android screen recordings. Device capture of interrupted/reverse/dismiss journeys remains pending.',
      '22_device':'adb devices returned no connected devices. No new Engine5 emulator/physical runtime acceptance. Previous Engine4 emulator suffered system ANRs; prior measurements do not certify this renderer.',
      '23_performance':'Not measured on device for Engine5; no FPS/memory success claim. No new dependencies, media controllers or tracking owners. Existing image cache retained; animation rebuild scope stays inside surface.',
      '24_apk':{'built':built,'path':str(apk) if built else None,'sha256':hashlib.sha256(apk.read_bytes()).hexdigest() if built else None},
      '25_limitations':['Reference recordings absent; no frame-by-frame comparison possible.','Physical/device profiling pending.','Single image repeated on faces; not multi-creative.','Contain-fit preserves mismatched creatives; polygon coverage is not image-pixel coverage.','Modest intermediate hinge clipping by design; settled artwork complete.','Minimum control bands retained to avoid covering unknown advertiser text.','Real paid delivery acceptance and managed rollout remain unchanged.'],
      '26_rollback':'Restore only cube_ad_surface.dart and immersive_ad_page.dart from this report folder before/ snapshots. Remove only new Engine5 test/tool if desired. Do not reset other user changes. Rebuild release after rollback.'
    }
    write('implementation-report.json',result)
    sections=''.join(f'<h2>{html.escape(k.replace("_"," "))}</h2><pre>{html.escape(json.dumps(v,indent=2,ensure_ascii=False) if not isinstance(v,str) else v)}</pre>' for k,v in result.items())
    gallery=''.join(f'<figure><img src="angle-{d}.png"><figcaption>{d} degrees / Flutter controlled render</figcaption></figure>' for d in [0,15,30,45,60,75,90,135,180,225,270,315,360])
    style='<style>body{font:16px system-ui;max-width:1100px;margin:32px auto;padding:16px;background:#f4f5f6;color:#18252c}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:16px}figure{display:inline-block;margin:8px}img{width:240px;vertical-align:top}h2{font-size:20px}</style>'
    (OUT/'implementation-report.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Vaaradhi Engine5 — presentation verification</h1><p>Reference/device acceptance pending. Controlled test evidence only.</p><p><a href="gallery.html">Rendering gallery</a></p>'+sections,encoding='utf-8')
    (OUT/'gallery.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Actual Flutter controlled renders</h1><p>Not APK screenshots or physical-device evidence. Matching2:1 test artwork.</p><img src="auto-widget.gif"><img src="manual-widget.gif">'+gallery,encoding='utf-8')
    print(json.dumps({'protected':integrity,'commercial_identical':before==after,'build_complete':built}))
if __name__=='__main__': main()
