from pathlib import Path
import json,hashlib,re,datetime,html
import creator_acceptance as audit
OUT=audit.OUT; OLD=audit.OLD
checks=audit.load(OUT/'check-results.json')
assert all(x['exit_code']==0 for x in checks)
start=audit.load(OUT/'source-start.json');current=audit.sources()
changed=[p for p,h in start.items() if current.get(p)!=h]
assert not changed,changed
proof=audit.load(OLD/'functionality-integrity.json')
original=(OLD/'create_post_screen.before.dart').read_text(encoding='utf8')
screen=(audit.ROOT/'lib/screens/create_post_screen.dart').read_text(encoding='utf8')
def method(text,name):
 start=re.search(r'^  (?:void|String|Widget|Future<[^>]+>) '+re.escape(name)+r'\(',text,re.M)
 assert start,name
 tail=text[start.start():];end=re.search(r'\n  }\n',tail)
 assert end,name
 return re.sub(r'\s+','',tail[:end.end()])
for entry in proof['methods']:
 name=entry['method']
 if name=='complete video-preview implementation':
  marker='class _VideoFramePreview extends StatefulWidget'
  entry['unchanged']=re.sub(r'\s+','',original[original.index(marker):])==re.sub(r'\s+','',screen[screen.index(marker):])
 else:entry['unchanged']=method(original,name)==method(screen,name)
assert all(m['unchanged'] for m in proof['methods'])
pre=audit.load(OLD/'source-baseline.json')
assert [p for p,h in pre.items() if audit.sha(audit.ROOT/p)!=h]==['lib/screens/create_post_screen.dart']
audit.write('functional-integrity.json',{'unchanged_this_audit':True,'protected_files_checked':len(start),
 'changed':changed,'before_redesign_action_comparison':proof,
 'notes':['Controllers, repositories, API payload construction, AppState, Home navigation, ads and permissions code are hash-identical to audit start.',
          'Extracted creator widgets are stateless and receive values/callbacks; no duplicate controller ownership.',
          'Pre-existing Git changes outside this task are retained, not represented as newly modified files.']})
old_log=(OLD/'tests.log').read_text(encoding='utf8')
old_names={(f,n) for f,n in re.findall(r'^\d+:\d+ \+\d+(?: -\d+)?: .*?/(test/[^:]+): (.+)$',old_log,re.M) if n not in ['(setUpAll)','(tearDownAll)']}
baseline=audit.load(OUT/'baseline-results.json');ids={(r['suite'],r['name']) for r in baseline}
assert len(baseline)==109 and not old_names-ids
ui=audit.load(OUT/'six-ui-results.json');extra=audit.load(OUT/'additional-results.json')
assert len(ui)==6 and len(extra)==11
audit.write('test-identity-comparison.json',{'fresh_baseline_cases':109,'fresh_six_ui_cases':6,
 'additional_cases':11,'six_ui_overlap_baseline':True,'prior_recoverable_case_names':len(old_names),
 'prior_names_missing_now':sorted(old_names-ids),'existing_test_sources_unchanged':True,
 'note':'Expanded parallel historical logs expose only recoverable names; full fresh machine manifests are included. Counts are not added as 126 unique tests.'})
apk=audit.load(OUT/'apk.json');assert audit.sha(Path(apk['path']))==apk['sha256']
runtime=OUT/'runtime';native=[runtime/(n+'.png') for n in ['normal-startup-offline','home-post-empty','photo-empty','video-empty','photo-attached','video-attached','upload-loading','upload-failure','verified-fixture'] if (runtime/(n+'.png')).exists()]
widgets=list((OUT/'widget').glob('*.png'))
audit.write('evidence-files.json',{'native':[{'file':'runtime/'+p.name,'sha256':audit.sha(p)} for p in native],
 'widget':[{'file':'widget/'+p.name,'sha256':audit.sha(p)} for p in widgets],
 'recording':'runtime/creator-form-native.mp4' if (runtime/'creator-form-native.mp4').exists() else None})
states={
 'empty_photo':('runtime/home-post-empty.png','Actual Home/Post route under intercepted fixture API'),
 'video_selected':('runtime/video-empty.png','Actual creator widget in native controlled host'),
 'photo_attached':('runtime/photo-attached.png','Attached-state controls render, but native preview is black; native image rendering unverified'),
 'video_attached':('runtime/video-attached.png','Attached-state/play controls render, but native preview is black; first-frame rendering and playback unverified'),
 'media_replaced':('widget/photo-replaced.png','Controlled widget fixture; existing UI callbacks retained'),
 'media_removed':('widget/media-removed.png','Actual remove-all UI action in widget test'),
 'location_loading':(None,'GPS loading is handled in existing location sheet/controller; native permissions and real GPS pending'),
 'location_detected':('runtime/photo-empty.png','Fixture-provided location, not a real GPS fix'),
 'manual_location':(None,'Existing 109-suite location sheet search/manual selection and payload assertions pass; native GPS/manual acceptance pending'),
 'empty_validation':('widget/validation-empty-title.png','Actual existing title validation snackbar'),
 'title_60_and_description_500':('widget/keyboard-open.png','Actual input formatters enforce 60/500 in all ten responsive cases'),
 'category_and_language':('../creator-form-redesign/after-bottom.png','Existing single category and te/en actions tested; no selection-mode change'),
 'unverified':('runtime/upload-failure.png','Fixture account is unverified; no real phone number used'),
 'verified':('runtime/verified-fixture.png','Explicit synthetic fixture number; not a real account verification or OTP'),
 'submit_loading':('runtime/upload-loading.png','Injected loading state, not a live upload'),
 'submit_failure':('runtime/upload-failure.png','Injected failure; existing real controller/API error tests pass'),
 'submission_success':(None,'Controlled controller/repository tests cover completion and retry IDs. No live submission/status route screenshot claimed.'),
 'keyboard_open':('widget/keyboard-open.png','Simulated keyboard inset in production screen widget'),
 'small_screen':('widget/width-320.png','320 logical width at 160% text, real bottom navigation widget'),
}
audit.write('interaction-state-matrix.json',{k:{'evidence':p,'scope':s,'available':p is not None and (OUT/p).exists()} for k,(p,s) in states.items()})
limitations=[
 'No physical phone connected. Camera/gallery OS pickers, permission dialogs, real GPS, OTP and full online authenticated posting still require authorized phone/staging acceptance.',
 'Normal APK launched offline to avoid live traffic. It rendered splash/offline Retry, not an end-to-end online startup or login-to-form flow. Emulator System UI and cold probe app ANRs were recovered with Wait; initial loading/ANR diagnostics are retained and excluded from canonical state evidence.',
 'Offline normal startup attempted existing remote font loading and logged network/font and Impeller diagnostics. No global font, renderer or network logic was changed for this scoped creator audit.',
 'Native form screenshots use a separately named controlled probe with production Home/CreatePostScreen/BottomNavBar widgets, intercepted APIs and injected states/local media. They do not prove a live upload, real GPS or successful OTP.',
 'Widget video screenshot uses a controlled platform renderer. Native attached-photo and video captures show black previews: attachment controls render, but native image/first-frame rendering and playback are unverified and require phone acceptance. Photo preview retains its pre-existing cover crop; original files/payloads are not altered.',
 'Physical TalkBack, OEM keyboard behavior, camera permissions and online successful submission/status navigation are pending. No public posts were created.',
 'Debug emulator timings are not production performance or animation-FPS certification.',
]
summary={'status':'CREATOR FORM UI VERIFIED IN CONTROLLED WIDGET/EMULATOR CONTEXTS; PHYSICAL AND ONLINE ACCEPTANCE PENDING',
 'timestamp':datetime.datetime.now().astimezone().isoformat(),'production_files_changed_this_audit':[],
 'baseline_passes':109,'repeated_ui_passes':6,'additional_passes':11,'analysis':'No issues found',
 'apk':apk,'limitations':limitations,
 'files_added':['test/creator_form_acceptance_test.dart','tools/creator_acceptance.py','tools/creator_device_probe.dart','tools/creator_device_capture.py','tools/creator_acceptance_report.py','build/reports/creator-form-acceptance/*']}
audit.write('acceptance-summary.json',summary)
manual='''# Remaining physical / online acceptance

Use an authorized test phone and non-public staging account/inventory. Verify package/signing/version first; do not uninstall, clear data or overwrite a production installation without authorization. Install the normal named debug APK, not the fixture probe. Record viewport/DPR/insets, Android/OEM, language, text scale, theme and APK SHA256. Redact tokens, installation IDs and real phone numbers from evidence.

1. Start normally online and offline, navigate through the existing Home center Post button and back; confirm nav clearance and discard handling.
2. Exercise native camera and gallery photo/video picking, existing permission denial/retry, replacement/removal/reorder, actual video preview and long media counts.
3. Exercise GPS loading/denial/fix and manual location sheet. Confirm corrected district/place is preserved and app location is unchanged where intended.
4. Type Telugu/English and long labels with real keyboard, hardware back/dismiss, focus movement, 160%/200% fonts and TalkBack. Check all controls, counters, 60/500 input limits, submit and nav remain accessible.
5. With approved staging only, validate the actual verified/unverified account/OTP path, invalid fields, loading/disabled/cancel/retry, failure, success/status navigation and background/resume. Confirm equivalent payloads and no duplicate submission after rebuilds/rapid actions.
6. Confirm existing news/poster/ads remain intact; this audit did not alter their code or send paid ad events.

All physical cases pending. Widget and injected emulator evidence must not be relabeled as physical/live posting proof.
'''
(OUT/'physical-device-checklist.md').write_text(manual,encoding='utf8')
notes='''# Independent creator form acceptance

No additional production change was needed. The original redesign is preserved. Exact pre-redesign comparison confirms existing state initialization/disposal, validation, picking, verification, submit labels/actions, location edit, guest/onboarding gates and complete video-preview implementation remain unchanged after whitespace normalization. Controller/repository/API/permissions source is hash-identical. New presentation widgets are stateless, so controller ownership is unchanged.

The ten source diff hunks and the new creator UI file are classified in diff-classification.json. The complete Git diff and status are retained, with older uncommitted user work distinguished from the exact pre-redesign snapshot. Raw Git line totals are not functional evidence. Visual/layout changes include the subtitle moving into the form, card grouping, native icon choices, wrapped chips/language choices, full readable place labels, neutral input fills, accessible option/CTA sizing and keyboard drag-dismiss/scroll padding. Photo preview continues its existing cover crop. No upload bytes are resized by these UI changes.

All 109 baseline tests and the repeated six UI cases passed. Eleven added tests cover five requested widths in both themes at 160% text, actual 60/500 input truncation, keyboard insets, real bottom-nav/Post geometry, selection/data retention, picker callback dispatch, media presentation/removal, loading-disable and error states. Full machine-readable identities are supplied; the repeated six overlap the baseline. Initial missing test-only import failure is retained; no existing test was weakened.

Visual review: header/supporting text, numbered media/location/details/submission cards, selected red controls, neutral inputs and integrated trust/CTA hierarchy render correctly in inspected captures. Native controls use existing Material touch feedback; reduced-motion widget cases pass without whole-form animation. White text on the deeper selected/CTA red is approximately 5.69:1. Physical screen-reader and OS-keyboard acceptance remains separate.

Archived before/after pictures are actual Flutter widget captures. Current native pictures/recording are actual emulator pixels in the controlled probe, not generated mockups or public submissions. See interaction-state-matrix.json for the evidence level of each state and acceptance-summary.json for remaining gates. Normal offline startup proves rendering to its offline Retry screen; online startup/authentication is not certified.

Exact files added in this audit are in acceptance-summary.json. No existing production file or baseline test changed. The named normal APK uses lib/main.dart and is separate from the fixture-probe APK. Signature/badging logs and SHA256 are included; previous named APK artifacts were preserved.

Rollback: no production rollback is required for this audit. Remove only its added test/tools/report after checking later changes. To roll back the earlier redesign, compare current files and the archived creator-form-redesign/create_post_screen.before.dart first, then restore only that matching screen and remove the creator UI file when no longer referenced. Preserve all other user work; never reset the repository or clear device data.
'''
(OUT/'audit-notes.md').write_text(notes,encoding='utf8')
body='<!doctype html><meta charset="utf-8"><title>Creator form final acceptance</title><style>body{font:16px/1.6 system-ui;max-width:1120px;margin:32px auto;padding:0 18px;color:#20232b}img{max-width:240px;max-height:530px}figure{display:inline-block;vertical-align:top;margin:10px}code{word-break:break-all}.pending{background:#fff1d5;padding:16px}</style><h1>Creator form final acceptance</h1>'
body+='<p class="pending"><b>'+html.escape(summary['status'])+'</b></p><p>No production redesign or correction was needed. 109 baseline + repeated six UI checks + 11 additional checks passed; counts overlap. Final analysis is clean.</p>'
links=['audit-notes.md','acceptance-summary.json','diff-classification.json','presentation-only.patch','git-redesign-diff.patch','functional-integrity.json','test-identity-comparison.json','baseline-results.json','six-ui-results.json','additional-results.json','check-results.json','analysis.log','interaction-state-matrix.json','physical-device-checklist.md','apk.json','apk-signature.txt','apk-badging.txt','../creator-form-redesign/comparison.html']
body+='<ul>'+''.join('<li><a href="'+p+'">'+p+'</a></li>' for p in links)+'</ul>'
body+='<p><a href="../../app/outputs/flutter-apk/'+Path(apk['path']).name+'">Normal debug APK</a><br>SHA256 <code>'+apk['sha256']+'</code></p>'
for title,paths in [('Native emulator evidence - controlled fixture host',native),('Widget responsive/state evidence',widgets)]:
 body+='<h2>'+title+'</h2>'
 for p in sorted(paths):
  relative=p.relative_to(OUT).as_posix();body+='<figure><a href="'+relative+'"><img src="'+relative+'" alt="'+p.stem+'"></a><figcaption>'+p.stem+'</figcaption></figure>'
if (runtime/'creator-form-native.mp4').exists():body+='<p><a href="runtime/creator-form-native.mp4">Actual emulator recording</a></p>'
body+='<h2>Remaining limitations</h2><ul>'+''.join('<li>'+html.escape(x)+'</li>' for x in limitations)+'</ul>'
(OUT/'acceptance-report.html').write_text(body,encoding='utf8')
audit.write('deliverable-manifest.json',{p.relative_to(OUT).as_posix():{'sha256':audit.sha(p),'bytes':p.stat().st_size} for p in OUT.rglob('*') if p.is_file() and p.name!='deliverable-manifest.json'})
print(json.dumps({'baseline':109,'repeated_ui':6,'additional':11,'production_changes':changed,'native_images':len(native),'apk_sha256':apk['sha256']}))
