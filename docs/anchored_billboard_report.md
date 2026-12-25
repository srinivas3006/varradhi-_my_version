# VAARADHI 1.8.6 · build 36

## What changed

Build 35 already filled the authorized host. The expanding stack puts SafeArea around stationary controls, and the immersive LayoutBuilder uses the whole available width and height. Both image modes used the same centered transform, clip rectangle and unbounded angle. The old camera projected parts of the solid outside the frame. To protect image edges, a second transform shrank and repositioned each texture inside the visible portion of its face as the angle changed. At 45° the solid covered 95.22% and the matching artwork covered 82.50%. The remaining 12.72 percentage points inside the solid were face material. This explains why increasing the canvas alone had little effect.

Build 36 uses a **stylized viewport projection of a physical rotating prism**. All four faces are W × H with depth W. The shared rotation acts on the square's four columns at x,z = ±W/2. The camera projects them once per pose, maps the two outermost projected columns to the viewport edges and sets the nearest column to full height. The horizontal aperture follows the projected silhouette, so the result has more horizontal foreshortening than a fixed pinhole camera. The result preserves a common perspective denominator, coincident seams, upright text and a stable vertical frame. Each source is uniformly contained in its complete local face. Its local size and placement stay fixed throughout rotation.

The old eye distance was 2.5W with focal length 2W and perspective coefficient 0.50. A sweep of free-camera candidates in the previous report found that flattening the perspective alone reduced complete-art coverage at diagonal poses. Increasing uniform scale would clip additional material. The new virtual eye is fixed at 10.5W with nominal focal length 10W and coefficient 0.10 before the shared screen mapping. At 45° the far-to-near projected height ratio is about 0.933, giving a mean of about 0.966 across the two faces. Culling uses the same eye and the outward face normal. Receding faces paint first. Their only shared area is the seam, so summing clipped polygon areas gives the union.

## Evidence

The 12:47:44 CMR clip shows face-on holds around 1–3 s and 5–6 s and a quick turn around 8.35–9.15 s. The 2:38:23 clip also shows CMR with a connected side entering around 1.5 s. The earlier 12:45:27 VAARADHI recording shows wide open corners around 1.07 s. The 2:25:10 single-image clip shows the centered seam near 0.416 s. The 2:25:44 recording shows the shorter orange artwork at 1.25 s and both images around 2.49 s. The 96.7% CMR comparison is an approximate manual silhouette trace at 8.69 s, excluding Android system bars. These recordings predate build 35. The direct build comparison uses Flutter captures of identical fixtures.

| Angle | Build 35 surface | Build 35 artwork | Build 36 surface and matching artwork |
| --- | ---: | ---: | ---: |
| 0° | 100% | 100% | 100% |
| 15° | 90.96% | 84.46% | 98.16% |
| 30° | 95.41% | 84.11% | 97.01% |
| 45° | 95.22% | 82.50% | 96.63% |

The 45° exterior background fell from 4.78% to 3.37%. Total area outside matching artwork fell from 17.50% to 3.37%. Single and four-image standard fixtures produced equivalent coverage. The fixtures use 1080 × 2340 px for FRONT, RIGHT, BACK and LEFT. This portrait standard also applies to single-image and fallback artwork. Allow approximately 5% design clearance on each edge plus clearance for controls. Existing legacy images use their own proportions.

| Viewport | Standard artwork face-on | Standard artwork at 45° |
| --- | ---: | ---: |
| 9:16 | 82.05% | 79.23% |
| 9:18 | 92.31% | 89.17% |
| 9:19.5 | 100% | 96.63% |
| 9:20 | 97.50% | 94.22% |
| 9:21 | 92.86% | 89.73% |

On the 384 × 794 recorded viewport the Aasha original occupied 95.43% face-on and 92.20% at 45°. Three verified 1080 × 2340 originals were available, comprising ATC 3D, Poster and Interstitial. The orange original's dimensions and upload order are unknown. A labeled synthetic fourth image completes the local fixture. The mixed fixture uses 1080 × 2340, 1080 × 1920, 852 × 1846 and 1080 × 1080. Its square texture leaves substantial vertical space even with full-height geometry.

## Acceptance

Flutter analysis passed for four Dart files. All 231 tests passed in the final isolated run. The mathematical sweep checks every degree and shared edges. The rendering harness captures 0°, 15°, 30°, 45°, 60°, 75°, 90°, 135°, 180°, 225°, 270°, 315° and 360°. Per-pose PNGs and coverage JSON are under `build/reports/anchored-billboard`. The `single-before-after-cmr.png` and `four-face-before-after-cmr.png` comparisons show the earlier renderer, corrected renderer and reference. The side-by-side video places build 35 on the left and build 36 on the right.

The controller retains the 12-second cruise period, signed drag, reversal, friction, cancellation and exact-angle lifecycle pauses. The existing light varies with face orientation. The owner decodes all four images by name before rotation and keeps its static fallback. Positive cardinal angles display front, right, back and left. Only decoded content reports creative paint. Tests cover one exposure across rotations, the 50% continuous 1000 ms gate, acknowledgement before click, deduplication, expiry, stale asset rejection, dismissal, refresh, restart and eligible Home, Search and article recovery. The isolated runs did not reproduce persistent disappearance.

Standalone video inspection and regression checks found one measured foreground surface and no duplicate background video. The existing renderer contains mismatched sources, leaving margins for incompatible proportions. The four-face contract remains image-only. The shared face widget interface can host future authorized media with separate resource ownership.

For four standard textures raw RGBA storage is 40,435,200 bytes (38.56 MiB) before GPU and cache overhead. Single mode shares one texture. The new projection removes per-frame fitting transforms and retains cached image and controller ownership. Across 13 standard four-face poses the Windows harness measured median widget mounting and pumping of 20.32 ms and offscreen image readback of 74.32 ms. Both include harness overhead. ADB reported zero connected devices and the SDK listed zero installed AVDs. Android GPU timing, memory residency, 60 FPS, upgrade installation, live delivery and physical visual acceptance remain pending.

## Changed files

- `lib/widgets/ads/cube_ad_surface.dart` implements the shared projection and removes the moving artwork transform.
- `lib/widgets/ads/four_face_ad_surface.dart` drops the redundant source-size list.
- `test/ad_viewport_rotation_test.dart` checks projection, camera and shared edges across portrait ratios.
- `test/ad_unified_cube_test.dart` renders named textures and compares matched, single and legacy artwork.
- `test/goldens/cmr-immersive-45.png` captures the revised diagonal pose.
- `docs/anchored_billboard_report.md` records the release evidence.

## Release and rollback

The signed APK is `build/reports/anchored-billboard/vaaradhi-anchored-billboard-1.8.6-36.apk`. SHA-256 `70c980c29d5860ebc42a6858df527def7163216ae8c8ac69819d9eb0fcb1ee15`. The manifest identifies com.varadhi version 1.8.6, code 36, with debugging and test-only mode disabled. The v2 signature matches the prior release certificate. ARM64, ARMv7 and x86-64 are included. Package identity, increased version code and signing identity support an upgrade from build 35. Existing rollout flags were reused and the APK remains local.

For comparison, use the build 35 coverage files under `build/reports/physical-billboard` and build 36 files under `build/reports/anchored-billboard`. The older adaptive model in the mathematical test's `before_face_polygon` field is the historical build 32 baseline. The two-turn video contains 301 Flutter frames at 12 fps over 25.08 seconds.

The retained build 35 APK and both archived copies verified against their original checksum. To roll back on a device already upgraded, restore the build 35 renderer in the same signed pipeline and package with a version code above 36 so app data and exposure history survive the update.
