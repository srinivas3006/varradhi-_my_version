# VAARADHI physical 3D billboard

## Renderer audit and correction

Build 34 used a single unbounded `AnimationController` for the immersive billboard. Both single-image and four-image modes used `CubeAdSurface`. `FourFaceAdSurface` prepared and owned four decoded images by backend face name. It published them together or used the existing static fallback. The single-image route reused a cached provider and shared one decoded image across the four surfaces. Each host supplied its authorized constraints, with controls painted over the viewport. The compact inline placement used its own smaller projection within the same renderer.

The remaining floating appearance came from two properties of the immersive renderer. Texture fitting restricted every texture to the height available at the closest edge of the entire visible face, even when the texture could safely sit farther from the viewer. At some poses this undersized the artwork. The old camera-relative darkening also made a receding face look disconnected from the front. The new fit solves horizontal and vertical clipping constraints together in homogeneous coordinates. It finds the largest uniformly scaled artwork rectangle that fits, then chooses the closest safe offset to the physical face center. The shader is a single translucent black fill per visible face. A shared light 15° to the viewer's left and an ambient term limit darkening to 2.5–12%. Edge colors provide a continuous face material around the texture, including where a legacy aspect ratio leaves a gap.

## Geometry, camera and reference

Every face is W × H, with D = W. The x/z vertices are all combinations of ±W/2 and y ranges from −H/2 to +H/2. Flutter applies `Projection × View × RY(globalAngle) × RY(faceIndex × π/2) × TranslateLocal`, with the local plane translated W/2 along its normal. The camera lies on the z axis at 2.5W. The effective focal length is 2W, the perspective matrix entry is −0.5/W, and scale is 1. The nearest geometric corner has a positive homogeneous denominator of at least about 0.896. The same eye position determines the visible outward normals. Visible planes are ordered from the more receding face center to the nearer one and meet along the exact same transformed edge. The projection does not depend on the texture dimensions.

The CMR recording uses a tall, close-up prism with shallow darkening and readable front-facing poses. The men's artwork is nearly face-on from about 1 to 3 seconds. The family artwork holds near face-on around 5 to 6 seconds. The sequence near 8.35–9.15 seconds shows nearly a quarter turn in roughly 0.8 seconds, with a centered seam around 8.69 seconds. The shorter clip contains both holds and quicker movement, so it does not establish a constant revolution period. The production controller keeps the requested readable starting point of one revolution per 12 seconds while retaining continuous movement. The CMR diagonal occupies about 96.7% of the 384 × 794 creative viewport by a manually traced silhouette.

An offline camera sweep compared fixed perspective coefficients from 0.24 to 0.70 with near-plane-safe projection. The current 0.50 coefficient balances silhouette and complete-art coverage. A flatter 0.36 camera would increase the 45° silhouette from 95.2% to 96.7%, while reducing complete-art coverage at the same pose from 82.5% to 78.5%. A closer 0.60 camera would raise diagonal artwork coverage to 84.3%, while reducing minimum silhouette coverage throughout the quarter turn from about 89.9% to 88.3%. The fixed 0.50 camera avoids zoom pumping and keeps its diagonal coverage close to CMR. The viewport clips outer face material and the fit preserves all image edges.

| Matching 9:19.5 viewport | Build 34 | Updated |
| --- | ---: | ---: |
| Face area face-on | 100% | 100% |
| Face area at 45° | 95.2% | 95.2% |
| Artwork face-on | 100% | 100% |
| Artwork at 30° | 83.18% | 84.11% |
| Artwork at 45° | 82.50% | 82.50% |
| Mean artwork over 0–90°, sampled every degree | 86.06% | 86.21% |

## Creative mapping, controls and lifecycle

- The portrait artwork target is **1080 × 2340 px (9:19.5)** for the single image, all four faces and the fallback. The recommended design-safe margin is approximately 5% on each edge, with additional clearance near controls. Existing legacy dimensions remain supported and the client applies no upload constraint.
- Named front, right, back and left bindings remain deterministic. With the positive-angle convention used by the Flutter matrix, the displayed sequence of face centers is front, right, back, left. The code binds by backend field and never uses object insertion order. A four-face exposure retains one destination and one tracking identity.
- An immersive single-image ad waits for decoded pixels before starting. Four-face playback retains its atomic preparation and static fallback. Empty backgrounds have no creative paint signal. Paint acknowledgement, continuous viewability and click attribution stay under the existing exposure owner.
- Production cruises at 12 seconds per revolution. The surface's `revolutionSeconds` parameter can be tuned without affecting delivery cadence, timeouts or Skip. Rightward drags move the artwork rightward and leftward drags move it leftward. Touch pauses the same controller. Release uses signed velocity with exponential decay over a 0.24-second time constant. Pauses, gesture cancellation and reduced motion preserve the displayed angle, and resuming immersive motion accelerates from rest. The compact inline host retains its existing gesture settlement and reduced-motion behavior.
- The billboard uses the existing immersive placements and stationary Sponsored, Skip, close and CTA overlays. Android system bars and routes are controlled by the existing host.

## Media and performance

The geometry accepts paintable face widgets with source dimensions. The current face owner creates only image widgets and owns their readiness and lifetime. Flutter `Texture` can supply frames from a platform registry and update without Dart rebuilding the face. A future authorized video owner can reuse projection and input while keeping decoder count, audio focus, visibility, completion and accounting in that owner's contract. Android renderer validation must cover transformed external textures, texture lifecycle and device-specific decoder capacity before production use. [Flutter Texture API](https://api.flutter.dev/flutter/widgets/Texture-class.html)

Four full-size RGBA artwork buffers use 40,435,200 bytes (38.56 MiB) before cache and rendering overhead. The production four-face owner retains its existing viewport/DPR-sized decoding, two concurrent decode workers and post-paint disposal. The single-image mode uses one decoded texture. Geometry and shading update inside the billboard animation builder. The implementation uses no per-frame image decode, newly allocated media texture, blur, shadow map or offscreen compositing pass for the new shading. The harness reports widget-pump time and raster readback time, which include test overhead. The device acceptance pass should capture engine UI and raster timings on a representative Android phone in profile mode. [Flutter profiling guidance](https://docs.flutter.dev/perf/ui-performance) · [FrameTiming callback](https://api.flutter.dev/flutter/scheduler/SchedulerBinding/addTimingsCallback.html)

The Windows standard four-face fixture measured a median 21.7 ms for a new-pose widget mount and pump and 66.1 ms for the offscreen `toImage` readback across 13 poses. Maxima were 53.8 ms and 96.4 ms respectively. These timings include test work and concurrent runs and therefore do not establish a 60 FPS Android result. Per-fixture numbers are saved to `build/reports/physical-billboard/harness-timings.json`.

## Verification and evidence

Flutter analysis reported no issues in the changed Dart files. All 219 tests in the final regression passed, including projection, named face mapping, the golden, signed gesture momentum, exact pause/resume, texture readiness and fallback, continuous exposure accounting, standalone Video Ad behavior and refresh/restart recovery. Home, Search and Inside Article delivery checks used isolated fixtures. Live delivery and on-device GPU timing remain pending. The SDK reported no attached Android device and no installed AVD.

The isolated standard single, standard four-face and mixed-ratio four-face fixtures each captured 13 rendered poses from 0° through 360°. The local artwork fixture repeats the 13 angles using the 1080 × 2340 Aasha `ATC_3D_Ad`, `ATC_Poster_Ad` and `ATC_Interstitial_Ad` originals and a labeled synthetic face. The orange original remains unavailable. The matched single-image capture uses the same Aasha original shown in the prior phone recording. Fixture order is isolated from production mappings.

The `build/reports/physical-billboard` directory contains `single-before-after-cmr.png`, `four-face-before-after-cmr.png`, `cmr-near-diagonal-sequence.jpg`, the per-pose PNGs and coverage tables, and `two-full-rotations.mp4`. The MP4 uses 301 rendered frames at 12 fps for 25.08 seconds. `two-rotations-before-after.mp4` places build 34 on the left and build 35 on the right. The updated screenshots and videos are actual Flutter raster output.

For physical Android acceptance, check both presentation modes on representative phones with authorized non-billable inventory. Confirm frame pacing, texture legibility, the two swipe directions, motion continuity after backgrounding, system bars and overlays, and one exposure across multiple turns. Confirm the orange creative separately when the authorized original is available.

## Files and rollback

- `lib/widgets/ads/cube_ad_surface.dart` updates the shared fit, lighting, speed and readiness.
- `test/ad_continuous_cube_test.dart` covers cruise configuration, touch momentum and pause continuity.
- `test/ad_unified_cube_test.dart` covers both modes, decoded readiness, safe fitting, all requested poses and harness timings.
- `test/ad_viewport_rotation_test.dart` exercises the original matching artwork at full decode size and writes comparison evidence to an isolated output folder.
- `test/goldens/cmr-immersive-45.png` records the test fixture with the lighter directional shading.

Build 34 remains the rollback artifact. For a rollout rollback, restore the build 34 renderer in the existing signing pipeline and publish with a version code above 35 to preserve upgrade eligibility and app data. Keep the same package, signing certificate and deployment flags. The archived build 34 APK can be used directly on an eligible test installation already on build 34 or earlier.

The signed release is `build/reports/physical-billboard/vaaradhi-physical-billboard-1.8.6-35.apk`, package `com.varadhi`, version 1.8.6, build 35. SHA-256 `aaa85374b7d0cbd2d7f0e1991c4c15dcaa9e3c84e1c4840f6f132f854fb2e226`. APK Signature Scheme v2 verified with the build 34 release certificate. The manifest is non-debuggable and the binaries cover ARM64, ARMv7 and x86-64. The build reused the authorized release flags. All retained build 34 APK copies match the earlier checksum. The release was kept local.
