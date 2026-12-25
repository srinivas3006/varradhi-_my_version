# VAARADHI ad placement review

15 December 2026 · Android 1.8.6 (41) · com.varadhi

**Decision:** Format routing passed the offline checks. Full visual and production delivery approval is still open.

## Findings

1. **Portrait video leaves bands.** The simulated 1080 × 1920 player painted rows 77–774 of a 393 × 852 viewport in Spotlight, startup, Reels and Shorts. That is 698 pixels of video height with 77 pixels left on each side vertically. The card selects cover, but the network player centers a loosely constrained FittedBox. Check the final painted player bounds when correcting this. Keep inline 16:9 cards separate. See the four full-page video previews in the gallery.
2. **Home controls overlap.** In the Home Top breaking strip and Home bottom sticky captures, the close icon covers part of the Sponsored badge at the upper right. Reserve separate areas for the two controls. This finding concerns these placements, not every banner.
3. **An eligible ad can be missed.** Build 41 disables the general host format selector. Home inline, Home Top, category, citizen feed, article end, Reels and Shorts can request a single winner without an accepted-format list. An incompatible winner can be discarded by the APK with no second candidate. Home inline is especially exposed because it shares feed inventory with other slots. This is a potential delivery gap, not evidence that a specific campaign was rejected. Confirm using non-billable decision traces before changing rollout settings. Keep ranking and caps intact.

## Coverage

| Backend zone | Distinct supported formats | Widget previews |
|---|---:|---:|
| feed | 12 across separate slots | 22 |
| search | 9 | 9 |
| splash | 5 | 5 |
| video_feed | 2 | 4 |
| category | 4 | 4 |
| ugc_feed | 3 | 3 |
| article_end | 3 | 3 |
| home_top | 2 | 2 |
| article | 1 | 1 |
| Total | 41 zone and format pairs | 53 |

The [placement map](vaaradhi_ad_placements.md) details individual screens. The [offline gallery](../build/reports/ad-placement-41/placement-gallery.html) contains 46 image and seven simulated video captures. It shows isolated Flutter layouts, not device recordings. The separate Home header fallback uses a feed breaking strip and does not have a dedicated capture in the 53.

## Test evidence and limits

- APK v2 signature, package, version and SHA-256 matched the release record. Compared 313 files in the app, assets, Android sources and pubspec inputs against the staged build. APK SHA-256 is `b6b38d68ef56bdfb9a1a8969a1715a524578e980a87a39115cb83af1b0cec019`.
- The [routing tests](../test/ad_placement_matrix_test.dart) passed 16 checks. Across 15 host definitions, they submitted 180 format cases, 180 wrong-zone cases and 15 four-face cases through a simulated repository. Only Spotlight, search and startup admitted four-face offers. This checks format admission separately from on-screen delivery.
- The wider 34-suite run passed 508 tests and failed 16. Failures grouped by test file cover poster failure handling (1), old frequency policy (1), Spotlight presentation (4), Spotlight video flow (1), corner 3D (7) and paced overlays (2). Some expect legacy behavior such as local insertion policies or corner video, or supply offers without current exposure metadata. These failures remain unresolved. They do not establish 16 separate production defects.
- [Matrix log](../build/reports/ad-placement-41/matrix.log) · [Wider test log](../build/reports/ad-placement-41/tests.log) · [Geometry](../build/reports/ad-placement-41/geometry.json)
- No phone or emulator was available. No live inventory, billable impressions, real video decoding or deployed server ranking was tested. For final acceptance use non-billable inventory on a test device and compare returned offers with visible placements after refresh, relaunch and rapid swipes.
