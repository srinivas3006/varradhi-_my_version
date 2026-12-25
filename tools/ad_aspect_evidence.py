from pathlib import Path
import json,hashlib,csv,difflib,html,datetime
root=Path.cwd();out=root/'build/reports/ad-aspect-audit-20261126'
formats=[('banner',1200,300,'Image'),('box',1200,1000,'Image'),('three_d',1080,2340,'One image repeated across existing faces'),('interstitial',1080,2340,'Image / existing direct video'),('native',1200,628,'Image'),('video_portrait',1080,1920,'Direct video'),('video_landscape',1920,1080,'Direct video'),('poster',1080,2340,'Image'),('sponsored_card',1200,900,'Image'),('breaking_strip',1200,150,'Image; not text-only in this APK'),('local_listing',1200,800,'Image + existing supplied title/area'),('full_screen',1080,2340,'Image / existing direct video'),('bottom_sticky',1200,240,'Image')]
zones=['feed','article','splash','search','home_top','category','ugc_feed','video_feed','article_end']
allowed={'home_top':{'banner','breaking_strip'},'category':{'banner','box','native','video'},'ugc_feed':{'native','banner','box'},'video_feed':{'video','banner'},'article_end':{'banner','box','native'}}
before=json.loads((out/'before/measurements.json').read_text());after=json.loads((out/'after/measurements.json').read_text())
video=json.loads((out/'video-geometry.json').read_text()) if (out/'video-geometry.json').exists() else []
changes={
'ad_presentation.dart':'Fixed media ratios reserved blank bands. Source geometry is now read from the same cached provider; the foreground remains contain-fit.',
'ad_banner_widget.dart':'16:5 fallback mismatched 4:1 banners; redundant horizontal inset reduced available artwork width. Uses 4:1 loading fallback, decoded ratio and full available width.',
'box_ad_widget.dart':'Square fallback left 16.7% of a 6:5 media box unused. Uses 6:5 fallback and shared source-aware sizing.',
'native_ad_card.dart':'16:9 fallback mismatched 1200x628. Uses the recommended loading fallback and decoded source; sponsored cards keep 4:3.',
'bottom_sticky_ad_banner.dart':'Fixed width/6+22 wrapper and separate 22px disclosure row squeezed a 5:1 image to 327.5px at 393px width. Source-aware proportional media replaces the fixed height; existing close/action/detector stay.',
'breaking_strip_ad_widget.dart':'Fixed 48px strip shrank an 8:1 creative on wide screens. Decoded image proportions now determine height. Existing image support retained; no new media capability.',
'full_screen_ad_image.dart':'20% near-match rule permitted destructive cropping. Foreground is always contain-fit; existing edge decoration fills mismatch gaps. Disposes decoded image-info handles.',
'immersive_ad_page.dart':'Poster header/footer reservations shrank 6:13 media inside a 628px viewport at 393x852. Poster now shares full viewport with floating existing controls/title. Cube geometry and gestures unchanged.',
'home_top_ad_strip.dart':'Home Top fixed 48px host compressed recommended banner artwork. Natural source height now determines strip layout, preserving close/action/detector.',
'banner_ad_slot.dart':'64/80px cap could squeeze a 4:1 article banner below natural size. Compact budget now allows available width/4 plus existing vertical surface margin.',
'home_screen.dart':'The manual 65dp bottom inset ignored the 20dp raised Post button and let it overlap sticky artwork. Scaffold now reserves the complete navigation stack; the sticky anchors to the remaining body bottom at full width.',
'news_feed_tab.dart':'Floating header padding assumed a fixed strip height. Content padding and refresh offset now follow the measured header height; feed requests, order and pagination untouched.'}
base=json.loads((out/'baseline-sha256.json').read_text())
actual={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in base}
changed=[p for p in base if actual[p]!=base[p]]
whitelist={p for p in base if Path(p).name in changes}
unexpected=[p for p in changed if p not in whitelist]
integrity={'baseline_files':len(base),'protected_files_checked':len(base)-len(whitelist),'unexpected_changes':unexpected,'authorized_presentation_changes':changed,'note':'Baseline includes pre-existing user modifications; compared exact session bytes, not clean Git HEAD.'}
if (out/'debug-manifest-after.sha256').exists(): integrity['debug_manifest_restored']=(out/'debug-manifest-before.sha256').read_text()==(out/'debug-manifest-after.sha256').read_text()
(out/'current-sha256.json').write_text(json.dumps(actual,indent=2))
(out/'protected-integrity.json').write_text(json.dumps(integrity,indent=2))
traces={p:json.loads((out/p/'commercial-trace.json').read_text()) for p in ['before','after'] if (out/p/'commercial-trace.json').exists()}
(out/'commercial-comparison.json').write_text(json.dumps({'equal':len(traces)==2 and traces['before']==traces['after'],'traces':traces,'live_delivery_proof':False},indent=2))
mat=[]
for f in [f[0] for f in formats if f[0]!='video_landscape']:
 f='video' if f=='video_portrait' else f
 for z in zones:
  api=(z not in allowed or f in allowed[z]); note='Source-audited; placement runtime not certified'
  host=api
  if not api:status='NOT APPLICABLE';note='Excluded by existing AdPlacement format restrictions; unchanged'
  elif z=='article':
   host=f=='banner';status='IMPLEMENTED — DEVICE VERIFICATION PENDING' if host else 'NOT APPLICABLE';note='Inside-article BannerAdSlot selects banner only'
  elif z=='splash':
   status='IMPLEMENTED — DEVICE VERIFICATION PENDING' if f in ['video','full_screen','interstitial','poster'] else 'PARTIALLY SUPPORTED'
   note='Splash uses common static image viewport or video; no native/card/3D-specific presentation here'
  elif z=='search' and f in ['interstitial','full_screen']:
   host=False;status='NOT APPLICABLE';note='Unified inline host deliberately collapses formats requiring a full-page host'
  elif z=='search' and f in ['three_d','bottom_sticky']:
   status='PARTIALLY SUPPORTED';note='Compact inline geometry, not immersive 6:13 or anchored sticky placement'
  else:
   status='IMPLEMENTED — DEVICE VERIFICATION PENDING'
   if z=='feed':note='Image widgets measured; real Spotlight/Home route capture tracked separately. Sticky is Home only, excluded from Spotlight.'
  if z=='feed' and api:
   status='PARTIALLY SUPPORTED' if f in ['video','three_d'] else 'FIXED AND VERIFIED'
   note+=' Emulator feed-route evidence exists. Portrait video/3D remain limited in compact inline hosts; immersive media is verified.'
  if z=='category' and f=='video':
   status='PARTIALLY SUPPORTED';note='Existing inline 16:9 frame preserved; portrait video smaller within it. Immersive video evidence does not certify this placement.'
  mat.append({'format':f,'zone':z,'resolver_allows':api,'actual_host':host,'status':status,'notes':note})
with (out/'format-placement-108.csv').open('w',newline='',encoding='utf-8-sig') as file:
 writer=csv.DictWriter(file,fieldnames=list(mat[0]));writer.writeheader();writer.writerows(mat)
rows=[]
for name,w,h,media in formats:
 b=next((r for r in before if r['format']==name and r['screen']==[393,852]),None)
 a=next((r for r in after if r['format']==name and r['screen']==[393,852]),None)
 if name.startswith('video_'):
  vv=[r for r in video if r['source']==[w,h]]
 else: vv=[]
 for v in vv:
  bw,bh=v['box'];scale=min(bw/w,bh/h)
  v['fitted_artwork']=[w*scale,h*scale];v['original_artwork_coverage']=w*scale*h*scale/(bw*bh)
 rows.append({'format':name,'resolution':[w,h],'ratio':w/h,'media':media,
  'existing_support':('Yes' if name in ['three_d','sponsored_card','local_listing','video_landscape'] else 'Partial'),
  'correction_required':name not in ['three_d','sponsored_card','local_listing','video_landscape'],
  'correction_completed':('Immersive yes; inline portrait remains limited' if name=='video_portrait' else name not in ['three_d','sponsored_card','local_listing','video_landscape']),
  'original_aspect_ratio_preserved':True,
  'unnecessary_blank_space':('None in settled recommended media boxes; existing paged/card host background is outside artwork. Mismatch space/control budgets are intentional.'),
  'placement_compatibility':[m for m in mat if m['format']==('video' if name.startswith('video') else name)],
  'support':('Image support, one controlled emulator context' if not name.startswith('video') else 'Native immersive playback verified on emulator; inline portrait retains existing 16:9 frame and is limited' if name=='video_portrait' else 'Native immersive playback and existing inline geometry verified; other runtime zones pending'),
  'measured_before':b,'measured_after':a,'video_geometry':vv,'fit':'BoxFit.contain','cropping':'No fit-based crop; existing rounded card masks/overlaid controls can cover extreme edge pixels. Reserve safe areas.',
  'status':('PARTIALLY SUPPORTED' if name=='video_portrait' else 'VERIFIED — CORRECTLY SUPPORTED' if name in ['three_d','sponsored_card','local_listing','video_landscape'] else 'FIXED AND VERIFIED'),'widget_evidence':None if a is None else f'after/{name}.png',
  'runtime_evidence':f'runtime/{name}.png' if (out/f'runtime/{name}.png').exists() else None})
report={'status':'PARTIALLY VERIFIED — REMAINING ACCEPTANCE GATES DISCLOSED','date':'2026-11-26','timezone':'Asia/Calcutta',
 'formats':rows,'format_count':12,'dimension_count':13,'matrix_rows':len(mat),'integrity':integrity,
 'architecture':'Admin/backend source unavailable -> existing image_url/video_url plus tracking-selected creative -> AdBanner -> AdTypeResolver/AdPlacement -> presentation resolver -> actual host -> cached source decode -> contain-fit renderer. Backend resize, upload validation and CDN transformation remain externally unverified.',
 'root_causes':changes,
 'geometry_helpers_note':'AdTypeResolver.getFixedAspectRatio/getFixedHeight retain legacy defaults but are not called by current renderers. They are not backend upload validation or the source of these recommendations.',
 'runtime':json.loads((out/'runtime-verification.json').read_text()),
 'apk':json.loads((out/'app-apk.json').read_text()),
 'test_runs':{'selected_regression':'201 passed before final isolated follow-ups; includes overlaps','compact_touch':'112 passed','home_layout':'16 passed','final_media':'12 passed after preserving original inline-video file','failure':'1 passed','projected_coverage':'1 passed','note':'Counts overlap. Later focused runs cover changed branches; not a claim that all repository tests pass.'},
 'inline_portrait_limit':'Original VideoAdCard source is byte-identical to the task baseline. Its inline 16:9 frame preserves autoplay/visibility behavior. Portrait video is immersive-verified; inline portrait is contained at a smaller size and not certified as full-width.',
 'orientation':'Normal APK retains portraitUp/portraitDown only; widget landscape results are component tests, not added orientation support.',
 'limitations':['No physical Android phone available. Emulator evidence and widget captures are distinguished.',
 'Backend/admin upload code, live variant dimensions, compression/CDN processing and server file-size limits unavailable; no upload validation rules invented.',
 'A portrait original cannot fill every landscape/square viewport without cropping; decorative edge pixels are not original artwork coverage.',
 '3D uses one creative repeated across faces; no multi-creative API support added. Inline 3D remains compact; recommend portrait 6:13 for existing immersive hosts.',
 'Nine zones and 108 pairs are source-audited. Screens not exercised on Android remain unverified, even when their shared renderer passes geometry tests.',
 'Debug timings are diagnostic only. No current profile-mode 60 FPS, low-end phone, extended browsing or memory-stability certification.',
 'Existing overlays can cover advertiser content in their control regions; admin safe areas remain necessary.',
 'Known historical full-project legacy/specification failures outside the selected suite are not represented as passing. Initial failures and corrections retained in regression-initial.log.']}
(out/'compatibility-report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
# Task-only source patch supports rollback without touching unrelated changes.
patch=[]
for filename in changes:
 matches=[root/p for p in changed if Path(p).name==filename]
 if not matches:continue
 p=matches[0];old=out/'before'/filename
 if old.exists():patch.extend(difflib.unified_diff(old.read_text(encoding='utf-8').splitlines(True),p.read_text(encoding='utf-8').splitlines(True),fromfile='before/'+p.relative_to(root).as_posix(),tofile='after/'+p.relative_to(root).as_posix()))
(out/'presentation-changes.patch').write_text(''.join(patch),encoding='utf-8')
admin='''# Vaaradhi creative specification — provisional, 26 November 2026

Status: **PARTIALLY VERIFIED — remaining acceptance gates disclosed.** These are design recommendations, not backend upload validation rules. Do not publish them as universally device-certified yet.

| Format | Proposed source pixels | Source ratio | Use / limitation |
|---|---:|---:|---|
'''
for n,w,h,m in formats:admin+=f'| {n} | {w} × {h} | {w/h:.6f}:1 | {m} |\n'
admin+='''
PNG fixtures and H.264/AAC MP4 fixtures were decoded/rendered in the controlled Android run. This verifies the local rendering pipeline, not backend upload acceptance or CDN transformations. Flutter image loading uses cached_network_image and platform image decoding; backend-accepted image extensions and file-size limits remain unverified. Do not infer upload limits from the APK's decoder. JPEG/WebP require actual codec and upload verification before admin certification. File byte counts in fixture-manifest.json describe local test files, not server limits.

For photographic artwork, JPEG at an appropriate high quality is a compression recommendation, not a server rule. PNG is suitable for sharp text/line art; avoid repeated lossy recompression. Keep source dimensions and test on a phone before booking campaigns. MP4 H.264/AAC is the controlled-video fixture encoding, not a newly enforced upload restriction.

Keep essential text, prices, logos and phone numbers within a central safe region. As a design recommendation start with 8–10% inset; preview each placement. Reserve the top-left disclosure, top-right 48dp dismissal target and bottom CTA/system-inset regions. No universal safe inset guarantees all devices: controls use logical pixels, creatives use source pixels. For a 5:1 banner at 320 logical px width, the artwork is 64dp high and the close target is 48dp: leave the rightmost approximately 180 source pixels of a 1200px-wide creative clear of essential copy. Preview the disclosure footprint at the left; its width depends on localization. These are design recommendations, not server validation.

Use 1080×2340 for authorized immersive 3D/poster/fullscreen hosts. Portrait mismatch stays whole with edge decoration; the decoration does not increase original-artwork coverage. 3D supports one creative repeated on the existing faces. This task adds no multi-creative upload feature. Compact inline 3D/search is not certified as a full-width 6:13 presentation.

A 1200×240 sticky image renders at placement_width/5 when compatible. It is enabled on Home above navigation and intentionally excluded from Spotlight. Very tall legacy sticky creatives are contained in a compact minimum-3:1 layout; replace them with 5:1 artwork for the intended full-width result.

Breaking strip keeps a 48dp touch area on narrow screens; at 320dp width its 8:1 artwork is 40dp high inside that area. This small control budget preserves accessibility without stretching the image.

Breaking strip already supports an image (it is not a text-only ticker in this APK). Use 1200×150 for that image. No new ticker/text capability was added.

Portrait 9:16 is verified in existing immersive hosts. Inline cards retain the original 16:9 frame and playback gating; portrait is contain-fit but can appear narrow there. Use 1920?1080 for inline cards. Generic feed inventory also reaches Home inline hosts, so 9:16 is not universally certified for every feed subplacement. No eligibility or autoplay rules were changed.

Video retains its original orientation. A landscape clip in a portrait page has intentional spare space; the APK must not crop embedded promotional details to remove it. Immersive playback reads the initialized controller ratio; the inline host retains its existing 16:9 frame and contains other orientations.

Examples: open compatibility-report.html and the runtime folder. Widget images and Android screenshots are labelled separately. Upload/variant/CDN dimensions, every placement context, physical phone checks and profile-mode performance remain approval gates.
'''
(out/'admin-creative-specification.md').write_text(admin,encoding='utf-8')
def esc(x):return html.escape(str(x))
body='''<!doctype html><meta charset="utf-8"><title>Vaaradhi creative compatibility audit</title><style>body{font:16px system-ui;max-width:1400px;margin:32px auto;padding:0 24px;background:#f3f5f6;color:#17272e}table{border-collapse:collapse;width:100%;background:white}td,th{border:1px solid #ccd4d8;padding:10px;text-align:left}figure{display:inline-block;vertical-align:top;margin:12px}img{max-width:260px;max-height:540px;object-fit:contain;background:#18252c}small{display:block}code{overflow-wrap:anywhere}</style><h1>Vaaradhi ad aspect-ratio audit</h1><p><b>PARTIALLY VERIFIED — REMAINING ACCEPTANCE GATES DISCLOSED</b></p><p>26 November 2026 · Asia/Calcutta. Local controlled creatives, no live campaign proof.</p>'''
body+='<p><a href="../../app/outputs/flutter-apk/vaaradhi-aspect-compatible-debug.apk">Normal debug APK</a> ? <a href="app-apk.json">APK SHA-256</a> ? <a href="runtime-verification.json">Runtime verification</a> ? <a href="angle-artwork-coverage.json">Original artwork coverage at all eight angles</a> ? <a href="functional-method-integrity.json">Playback/commercial method integrity</a> ? <a href="compatibility-report.json">Complete JSON report</a> · <a href="format-placement-108.csv">108 format/zone pairs</a> · <a href="admin-creative-specification.md">Provisional admin guide</a> · <a href="protected-integrity.json">Protected integrity</a> · <a href="commercial-comparison.json">Commercial traces</a> · <a href="regression-tests.log">Tests</a> · <a href="analysis.log">Analysis</a></p>'
body+='<h2>Measured original-artwork bounds at 393×852 logical pixels</h2><p>Bounds come from actual painted RenderImage objects and their source/destination fit. Original art remains contain-fit. Decorative edge extensions are excluded from artwork coverage.</p><table><tr><th>Format/source</th><th>Before artwork</th><th>After artwork</th><th>After media box coverage</th><th>Android evidence</th></tr>'
for r in rows:
 def measurement(item):
  if not item or not item['media']:return 'See video-geometry.json; fake platform is not native playback'
  m=item['media'][0];return f"{m['artwork'][0]:.2f} × {m['artwork'][1]:.2f}"
 a=r['measured_after'];cov=f"{a['media'][0]['coverage']*100:.2f}%" if a and a['media'] else 'video geometry separately'
 runtime=f'<a href="{r["runtime_evidence"]}">Android capture</a>' if r['runtime_evidence'] else 'Pending / see runtime status'
 body+=f'<tr><td>{esc(r["format"])}<small>{r["resolution"]}</small></td><td>{measurement(r["measured_before"])}</td><td>{measurement(a)}</td><td>{cov}</td><td>{runtime}</td></tr>'
body+='</table><h2>Root causes and corrections</h2><ul>'
for f,reason in changes.items():body+=f'<li><code>{f}</code>: {esc(reason)}</li>'
body+='</ul><h2>Controlled Flutter captures — not APK screenshots</h2>'
for r in rows:
 if r['widget_evidence']:body+=f'<figure><img src="{r["widget_evidence"]}"><figcaption>{esc(r["format"])}</figcaption></figure>'
body+='<h2>Actual Android route captures</h2><p>Canonical format captures are inspected runtime images. Landscape video is a frame from an actual screen recording; portrait screenshots include advancing encoded timestamps. Files named loading, initial, timeout or before are diagnostics, not successful playback proof. The audit toolbar/DEBUG banner are test-only.</p>'
for p in [out/'runtime'/f'{name}.png' for name,_,_,_ in formats if (out/'runtime'/f'{name}.png').exists()]:body+=f'<figure><img src="runtime/{p.name}"><figcaption>{esc(p.name)}</figcaption></figure>'
body+='<p>Diagnostic attempts, initial loaders and the pre-fix Home overlap remain in runtime/; they are not successful playback evidence. Runtime verification uses one emulator. See runtime-verification.json for the exact scope.</p>'
body+='<h2>Playback recordings</h2><p><a href="runtime/three_d-motion.mp4">Actual Android 3D auto/manual rotation</a> ? <a href="runtime/video_portrait-playback-long.mp4">Actual portrait playback</a> ? <a href="runtime/video_landscape-playback.mp4">Actual landscape playback</a></p>'
body+='<h2>Remaining acceptance gates</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in report['limitations'])+'</ul>'
body+='''<h2>Rollback</h2><p>Before editing, stop running builds/tests. The before/ directory contains exact pre-task versions of each edited production renderer/host. Restore only a task-owned file after confirming nobody changed it afterward; compare presentation-changes.patch first. Do not reset the whole working tree. Generated audit tests/tools and this report folder can be removed individually if unwanted. Never overwrite historical ad-live-acceptance.json with fixture IDs.</p>'''
body+='<p><b>VAARADHI AD CREATIVE ASPECT-RATIO COMPATIBILITY — PARTIALLY VERIFIED — REMAINING ACCEPTANCE GATES DISCLOSED.</b></p>'
(out/'compatibility-report.html').write_text(body,encoding='utf-8')
print(json.dumps({'rows':len(rows),'pairs':len(mat),'protected':integrity['protected_files_checked'],'unexpected':unexpected}))
