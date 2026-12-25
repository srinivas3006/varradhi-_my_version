# VAARADHI | Ad upload presets for the admin panel

APK 1.8.6 build 41 · 15 December 2026

Use **width × height in pixels**. These are suggested export sizes for the current app. Choose the preset for the actual placement. The admin panel should warn on a mismatch and offer a preview. Keep the original file unless the operator explicitly chooses to crop.

| Ad type | API value | Recommended pixels | Width : height | Inline alternative |
|---|---|---:|---:|---|
| Banner | `banner` | 1200 × 300 | 4:1 | — |
| Box | `box` | 1200 × 1000 | 6:5 | — |
| 3D billboard | `three_d` | 1080 × 2340 | 6:13 | 1150 × 1000 (23:20) |
| Interstitial | `interstitial` | 1080 × 2340 | 6:13 | — |
| Native | `native` | 1200 × 628 | 300:157 (≈ 1.91:1) | — |
| Video | `video` | 1080 × 2340 | 6:13 | 1920 × 1080 (16:9) |
| Poster | `poster` | 1080 × 2340 | 6:13 | 1080 × 1350 (4:5) |
| Sponsored card | `sponsored_card` | 1200 × 900 | 4:3 | — |
| Breaking strip | `breaking_strip` | 1200 × 150 | 8:1 | — |
| Local listing | `local_listing` | 1200 × 800 | 3:2 | — |
| Full screen | `full_screen` | 1080 × 2340 | 6:13 | — |
| Bottom sticky | `bottom_sticky` | 1200 × 240 | 5:1 | — |

**6:13 equals 9:19.5.** Use 1080 × 2340 for portrait Spotlight takeovers. Phone screens vary. Keep important text and logos away from the edges, the Sponsored label and Skip controls. Leave out baked-in black bars. Preview portrait media at 9:16, 9:19.5 and 9:20.

## Admin panel behavior

- Use the exact `ad_type` keys above. Keep existing format and placement eligibility checks. Bottom sticky is disabled in Spotlight. Home Top uses the 4:1 preset for banners and the 8:1 preset for breaking strips.
- Show the detected size, recommended size and placement preview. Compare the decoded width and height after orientation correction. Accept equivalent ratios at other resolutions. The JSON file contains UI presets only. Do not send its extra fields to the API.
- For images, recommend JPG or PNG. Use `image_upload` for a file or `image_url` for a hosted image. Retain backend file, MIME, size and media validation. Leave unchanged upload fields out of edits.
- For video, use `video_upload` or `video_url`. Recommend MP4 with H.264 video, AAC audio and 30 fps. Supply an optional matching poster through the image field. Use 16:9 for a landscape inline player. The backend does not generate the poster.
- For 3D, use `three_d` with `presentation_mode` set to `single_image` or `four_faces`. For four faces, save an inactive creative with a fallback image first. Upload four separate stills, ideally all at the same size as the fallback. Map each file to its named side, regardless of upload order.
- PATCH `/admin/api/ads/<id>/faces/<face>/` separately for `front`, `right`, `back` and `left`. Each request uses either multipart `image_upload` or JSON `image_url`. The returned `faces` map is read-only. Confirm all four saved sides in preview before enabling the creative.

## Implementation references

The preset sizes are derived from the Flutter ad widgets in `lib/widgets/ads/`, including the inline artwork ratios, Spotlight page and video layouts. The admin fields and face workflow follow `incite_backend/docs/ads_admin_handover.md`. The fixed pixel dimensions are design recommendations. They do not change the backend contract.
