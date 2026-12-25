"""Engine 6 evidence generator. Local files only; no backend traffic."""
from pathlib import Path
import json, hashlib, shutil, html
from datetime import datetime
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/reports/ad-engine-v6'
V4=ROOT/'build/reports/ad-engine-v4'
def read(p):
 b=Path(p).read_bytes(); return b.decode('utf-16' if b.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace')
def data(p): return json.loads(read(p))
def write(n,obj): (OUT/n).write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
def main():
 protected=data(V4/'protected-before.json')
 integrity={'checked':len(protected),'changed':[p['path'] for p in protected if hashlib.sha256((ROOT/p['path']).read_bytes()).hexdigest().upper()!=p['sha256']]}
 write('protected-integrity.json',integrity)
 before=data(OUT/'before-commercial.json')['after']; after=data(V4/'after-commercial.json')
 commercial={'classification':'CONTROLLED FIXTURE ONLY; no live ledger proof','before':before,'after':after,'identical':before==after}
 write('commercial-comparison.json',commercial)
 for n in ['after-three_d.png','after-poster.png']:
  shutil.copyfile(V4/n,OUT/n)
 for prefix,count in [('auto',28),('manual',6)]:
  frames=[]
  for i in range(count):
   n=f'{prefix}-{i:02d}.png' if prefix=='auto' else f'{prefix}-{i}.png'
   if (V4/n).exists(): frames.append(Image.open(V4/n).convert('RGB'))
  if frames: frames[0].save(OUT/f'{prefix}-widget.gif',save_all=True,append_images=frames[1:],duration=150,loop=0)
 for d in [0,15,30,45,60,75,90]:
  src=ROOT/f'build/reports/ad-engine-v5/angle-{d}.png'
  if src.exists(): shutil.copyfile(src,OUT/src.name)
 apk=ROOT/'build/app/outputs/flutter-apk/app-release.apk'
 build=read(OUT/'release-build.log') if (OUT/'release-build.log').exists() else ''
 built='Built build' in build and 'app-release.apk' in build
 gesture={}
 for direction in ['right','left']:
  p=OUT/f'gesture-{direction}.json'
  if p.exists(): gesture[direction]=data(p)
 result={
 'status':'IMPLEMENTED; runtime/reference acceptance assessed below',
 'generated_at':datetime.now().astimezone().isoformat(),
 '1_sizing_root_cause':'ImmersiveAdPage SafeArea->Column reserved48px disclosure/Skip header plus52px CTA footer. Cube received only the remaining Expanded height. Existing static FullScreenAdImage instead fills its parent.',
 '2_direction_root_cause':'Positive drag delta increased immersive anchored angle. Projection moves current face center left for positive angle. Before tests reproduce both reversed directions; +125px total drag (25px recognition plus100px update) produced -64.0536px projected center movement.',
 '3_previous_mapping':'angle += dx/W*pi/2; velocity = vx/W. Positive angle advances faces toward screen-left.',
 '4_corrected_mapping':'One _screenToAngularProgress mapping returns -dx/W for immersive. Angle delta = progress*pi/2; release velocity uses the same signed progress. Inline cuboid preserves prior convention.',
 '5_sign_convention':'Leftward drag advances nextface; rightward drag reveals preceding face. Automatic positive-angle advancement continues toward nextface, matching leftward manual advancement. No matrix inversion or second sign conversion.',
 '6_before_viewport':data(OUT/'before-bounds.json'),
 '7_after_viewport':data(OUT/'after-bounds.json'),
 '8_static_comparison':data(OUT/'viewport.json') if (OUT/'viewport.json').exists() else 'pending final test',
 '9_overlay_architecture':'Only billboard=true branch uses SafeArea->Stack->Positioned.fill creative; stable compact Sponsored top-left; existing Skip callback top-right with48dp target/translucent contrast; existing compact AdActionButton bottom-right. No header/footer reservation. Original poster branch unchanged. No new countdown or dismissal eligibility.',
 '10_11_projected_drag_verification':gesture,
 '12_fling':'Injected +/-220px fling at1200px/s; preceding/next face settles at projectedcenter0 respectively. Uses actual face transform, not only controller angle.',
 '13_reversal':'Injected reverse displacement before lifting; projected center changes direction immediately, without returning to rest first.',
 '14_interruption':'Auto hold3seconds/600ms easeInOutCubic retained. Interrupt at250ms; test checks the interpolated displayed angle minus the initial25px drag displacement at recognition, proving no reset to a settled face; manual settlement320ms easeOutCubic, no business duration changes.',
 '15_geometry':'Existing Engine5 shared projective hinge geometry retained.5widths x3aspect ratios x361angles passes actual polygon coverage/shared-edge tolerance. Wraparound compared for positive and negative equivalent angles. No new renderer.',
 '16_protected':integrity,
 '17_commercial':commercial,
 '18_files':{'modified':['lib/widgets/ads/cube_ad_surface.dart','lib/widgets/ads/immersive_ad_page.dart'],'created':['test/ad_engine_v6_test.dart','tools/ad_engine_v6_device_probe.dart','tools/ad_engine_v6_evidence.py'],'scope':'Presentation only; isolated Android probe is not release entrypoint.'},
 '19_tests':{'suite':read(OUT/'tests.log').splitlines()[-1],'final_targeted':read(OUT/'targeted-final.log').splitlines()[-1] if (OUT/'targeted-final.log').exists() else 'pending','analysis':read(OUT/'analysis-final.log') if (OUT/'analysis-final.log').exists() else read(OUT/'analysis.log'),'baseline':'12 pre-existing baseline failures documented in Engine5; these two suites not rerun in Engine6.122 selected tests pass.'},
 '20_visual_evidence':'PNG angle/host captures and GIFs are actual Flutter widget renderer output, controlled artwork; not Android evidence. Android screenshots/recording, if present, listed in runtime.json and gallery. Named external1000204498.jpg/1000204497.mp4 were not attached/found; no exact reference comparison claim.',
 '21_runtime':data(OUT/'runtime.json') if (OUT/'runtime.json').exists() else {'status':'pending controlled emulator attempt','physical_phone':'not connected','performance':'no FPS/memory acceptance claim'},
 '22_apk':{'built':built,'path':str(apk) if built else None,'sha256':hashlib.sha256(apk.read_bytes()).hexdigest() if built else None,'release_entrypoint':'lib/main.dart','signature_verification':'release-signature.txt' if (OUT/'release-signature.txt').exists() else 'pending','package_metadata':'release-badging.txt' if (OUT/'release-badging.txt').exists() else 'pending'},
 '23_limitations':['Single creative only: current model supplies one image; no extra ad requests.','Mismatched artwork remains contain-fit and may letterbox. Matching aspect ratio verified separately.','Compact overlay areas can cover pixels; arbitrary creatives lack safe-region metadata, so advertiser artwork must be reviewed before rollout. No automatic crop or safety claim.','No physical phone connected. Reference files unavailable.','Managed paid rollout and live ad acceptance unchanged; fixture evidence is not billing proof.'],
 '24_rollback':'Restore only cube_ad_surface.dart and immersive_ad_page.dart from before/ snapshots in this report. Remove Engine6 test/probe/evidence script if desired. Preserve other working-tree changes; rebuild release.'
 }
 write('implementation-report.json',result)
 style='<style>body{font:16px system-ui;max-width:1050px;margin:30px auto;padding:16px;background:#f3f5f6;color:#18252c}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:16px}img{width:260px}figure{display:inline-block;margin:8px}h2{font-size:21px}</style>'
 sections=''.join(f'<h2>{html.escape(k.replace("_"," "))}</h2><pre>{html.escape(v if isinstance(v,str) else json.dumps(v,indent=2,ensure_ascii=False))}</pre>' for k,v in result.items())
 (OUT/'implementation-report.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Vaaradhi Engine6 — scoped presentation correction</h1><a href="gallery.html">Visual evidence</a>'+sections,encoding='utf-8')
 images=''.join(f'<figure><img src="{p.name}"><figcaption>{html.escape(p.name)}</figcaption></figure>' for p in sorted(OUT.glob('*.png')))
 videos=''.join(f'<p>{html.escape(p.name)}</p><video controls width="320" src="{p.name}"></video>' for p in OUT.glob('*.mp4'))
 (OUT/'gallery.html').write_text('<!doctype html><meta charset="utf-8">'+style+'<h1>Engine6 evidence</h1><p>Widget captures are controlled Flutter renders. Android-prefixed files are raw emulator output; consult runtime report for acceptance limitations.</p>'+videos+images,encoding='utf-8')
 print(json.dumps({'protected':integrity,'commercial_identical':commercial['identical'],'release_built':built}))
if __name__=='__main__':main()
