"""Local evidence for the final immersive ad edge correction."""
from pathlib import Path
import json,hashlib,html,shutil,difflib
from datetime import datetime
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'build/reports/ad-edge-final'; V4=ROOT/'build/reports/ad-engine-v4'
def read(p):
 b=Path(p).read_bytes();return b.decode('utf-16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace')
def data(p):return json.loads(read(p))
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2,ensure_ascii=False),encoding='utf-8')
def main():
 protected=data(V4/'protected-before.json')
 integrity={'checked':len(protected),'changed':[p['path'] for p in protected if hashlib.sha256((ROOT/p['path']).read_bytes()).hexdigest().upper()!=p['sha256']]};write('protected-integrity.json',integrity)
 before=data(OUT/'before-commercial.json')['after'];after=data(V4/'after-commercial.json')
 commercial={'classification':'INTERCEPTED FIXTURES ONLY; NOT LIVE LEDGER ACCEPTANCE','before':before,'after':after,'identical':before==after};write('commercial-comparison.json',commercial)
 shutil.copyfile(V4/'after-bounds.json',OUT/'after-bounds.json')
 for n in ['after-three_d.png','after-poster.png']:shutil.copyfile(V4/n,OUT/n)
 for d in [0,30,45,60,90,180,270,360]:
  p=ROOT/f'build/reports/ad-engine-v5/angle-{d}.png'
  if p.exists():shutil.copyfile(p,OUT/p.name)
 for prefix,count in [('auto',28),('manual',6)]:
  frames=[]
  for i in range(count):
   n=f'{prefix}-{i:02d}.png' if prefix=='auto' else f'{prefix}-{i}.png'
   if (V4/n).exists():frames.append(Image.open(V4/n).convert('RGB'))
  if frames:frames[0].save(OUT/f'{prefix}-widget.gif',save_all=True,append_images=frames[1:],duration=150,loop=0)
 diff=[]
 for n in ['cube_ad_surface.dart','immersive_ad_page.dart']:
  diff.extend(difflib.unified_diff(read(OUT/'before'/n).splitlines(True),read(ROOT/'lib/widgets/ads'/n).splitlines(True),fromfile='before/'+n,tofile='lib/widgets/ads/'+n))
 (OUT/'presentation-changes.patch').write_text(''.join(diff),encoding='utf-8')
 apk=ROOT/'build/app/outputs/flutter-apk/app-release.apk'; log=read(OUT/'release-build.log') if (OUT/'release-build.log').exists() else '';built='Built build' in log and 'app-release.apk' in log
 if built:
  tagged=apk.with_name('vaaradhi-edge-final-release.apk')
  shutil.copyfile(apk,tagged)
  apk=tagged
 result={
 'status':'PRESENTATION IMPLEMENTED; see runtime acceptance and limitations',
 'generated_at':datetime.now().astimezone().isoformat(),
 'root_cause_top_gap':'Engine6 already eliminated dedicated Sponsored/Skip header. Existing outer SafeArea still inset the renderer when parent provided padding. In production Spotlight, parent starts below status bar and removes top padding; additional permanent top gaps there originate from contain-fit source/viewport mismatch. Named screenshot was not attached, so its exact APK/version cannot be established.',
 'root_cause_bottom_gap':'Outer SafeArea inset renderer by bottom system padding; contain-fit image can also letterbox above/below when source is shorter than viewport. Engine6 CTA already floated and did not reserve footer height. Source audit found no new application AppBar or BottomNavigationBar around immersive ad.',
 'before_architecture':'Existing exposure detector -> ColoredBox -> SafeArea -> Stack -> full-size CubeAdSurface + floating controls. Faces were neutral-color surface + contain-fit image.',
 'after_architecture':'Same exposure detector -> ColoredBox -> full-size Stack. Positioned.fill renderer receives complete parent constraints. Separate Positioned.fill SafeArea/Stack contains only controls; empty overlay regions pass through gestures. Each existing rotating face gains an edge-pixel decorative painter behind unchanged contain-fit foreground.',
 'viewport_measurements':{'before_unpadded_host':data(OUT/'before-bounds.json'),'after_unpadded_host':data(OUT/'after-bounds.json'),'safe_area_cases':data(OUT/'viewport.json'),'interpretation':'With393x786 parent and24px top/bottom padding, previous renderer393x738; corrected393x786. Controls remain in padded safe region. With zero parent insets, renderer size unchanged: no invented extra height. Dedicated header/footer reservation0px.'},
 'original_creative_dimensions':{'production':'not available: supplied1000204508.jpg/1000190324.mp4 missing, no live ad requested','controlled_pixel_source':'90x160','android_fixture':'600x1200','matching_assets':'generated to exact viewport ratio for each tested width','user_reported_9_16':'reported description, not a measured production asset'},
 'aspect_ratio_handling':'Foreground remains BoxFit.contain: zero new crop/stretch. Opaque edge rows or columns extend into unused space with cached source pixels, no blur/readback. Decorated face coverage can reach100%; original artwork coverage remains source/viewport dependent. Edge extension does not create additional promotional content. Transparent/black source borders may remain transparent/black; full distinct-artwork coverage is not claimed.',
 'overlay_controls':'Existing Sponsored badge,48dp Skip target and compact existing CTA retained, positioned inside controls-only SafeArea. Decorative Sponsored badge is pointer-transparent; actual host regression proves a drag starting on the badge reaches the creative. No action callback, countdown, dismissal eligibility or whole-image tap contract introduced. Unknown creative safe zones require visual review; no automatic promise that arbitrary advertiser text is unobscured.',
 'functionality_preservation':integrity,
 'gesture_direction':'Engine6 signed displacement/velocity mapping,320ms manual settlement,600ms auto transition/3second hold and shared projection geometry unchanged. Actual projected anchor tests cover right/left drag/fling, reversal, interruption, cancellation, wraparound and click separation.',
 'commercial_tracking':commercial,
 'files_modified':['lib/widgets/ads/immersive_ad_page.dart','lib/widgets/ads/cube_ad_surface.dart','test/ad_engine_v6_test.dart (new full-renderer viewport contract; controls still checked inside safe region)'],
 'files_created':['lib/widgets/ads/ad_edge_extension.dart (decoration only, not a new3D engine)','test/ad_edge_final_test.dart','tools/ad_edge_final_device_probe.dart','tools/ad_edge_final_evidence.py'],
 'tests':{'final_suite':read(OUT/'tests-final.log').splitlines()[-1],'analysis':read(OUT/'analysis-final.log') if (OUT/'analysis-final.log').exists() else read(OUT/'analysis.log'),'pixel_assertions':'Exact ARGB checks at extended top/bottom and left/right pixels; foreground center preserved; matching aspect ratio tested. Initial two failures were Color versus MaterialColor equality and fixed by exact ARGB comparison, not changing renderer.','known_baseline':'12 pre-existing failures in separate baseline suites documented earlier; these suites not rerun for this patch.'},
 'screenshots':'edge-*.png are actual Flutter pixel-test output. angle-*.png and after-three_d.png are controlled Flutter captures, not Android screenshots. Android-prefixed files, if present, are raw emulator evidence described in runtime report.',
 'screen_recording':data(OUT/'runtime.json') if (OUT/'runtime.json').exists() else {'status':'runtime attempt pending','physical_phone':'not connected'},
 'apk':{'built':built,'path':str(apk) if built else None,'sha256':hashlib.sha256(apk.read_bytes()).hexdigest() if built else None,'entrypoint':'lib/main.dart','signature':'release-signature.txt' if (OUT/'release-signature.txt').exists() else 'pending'},
 'limitations':['1000204508.jpg and1000190324.mp4 were not attached/found; exact reference comparison pending.','No physical phone connected; emulator measurements do not certify representative Android performance.','Existing model supplies one image; single-creative presentation only.','Decorative edge coverage is not additional original artwork coverage. Arbitrary or transparent edge pixels may remain visually unsuitable.','Managed paid rollout, live ledger acceptance and existing backend behavior unchanged.'],
 'rollback':'Restore only cube_ad_surface.dart and immersive_ad_page.dart from before/ snapshots, then remove import-dependent new ad_edge_extension.dart after restore. Restore prior test from before/ad_engine_v6_test.dart if rolling back test contract. Remove only new edge-final test/probe/evidence utility if desired. Preserve all other user changes; rebuild release.'}
 write('implementation-report.json',result)
 style='<style>body{font:16px system-ui;max-width:1100px;margin:30px auto;padding:16px;background:#f4f5f6;color:#18252c}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:16px}img{width:240px}figure{display:inline-block;margin:8px}h2{font-size:21px}</style>'
 sections=''.join(f'<h2>{html.escape(k.replace("_"," "))}</h2><pre>{html.escape(v if isinstance(v,str) else json.dumps(v,indent=2,ensure_ascii=False))}</pre>' for k,v in result.items())
 (OUT/'implementation-report.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Immersive3D final edge correction</h1><a href="gallery.html">Evidence gallery</a>'+sections,encoding='utf-8')
 images=''.join(f'<figure><img src="{p.name}"><figcaption>{html.escape(p.name)}</figcaption></figure>' for p in sorted(OUT.glob('*.png')))
 videos=''.join(f'<p>{html.escape(p.name)}</p><video controls width="320" src="{p.name}"></video>' for p in OUT.glob('*.mp4'))
 (OUT/'gallery.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Actual controlled rendering evidence</h1><p>Widget captures are not device evidence. Android-prefixed captures are raw emulator output; consult runtime acceptance report.</p>'+videos+images,encoding='utf-8')
 print(json.dumps({'protected':integrity,'commercial_identical':commercial['identical'],'release_built':built}))
if __name__=='__main__':main()
