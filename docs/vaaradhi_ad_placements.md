# VAARADHI ad placements

APK 1.8.7 (26) · Pending source patch · Admin reference · 18 December 2026

Choose a format in `ad_type` and one placement in `placement_zone`. These tables show what the APK can display. The server selects an eligible creative for each opportunity. A supported placement does not guarantee an impression.

## Where each format appears

| Format | Supported APK locations |
|---|---|
| `banner` | Home top and list, Spotlight strip, category, search, citizen posts, Reels and Shorts, inside articles and at article end, Live Cricket, Horoscope, Jobs & Services, Magazines |
| `box` | Home list, Spotlight card, category, search, citizen posts, inside articles and at article end |
| `three_d` | Spotlight rotating page, startup and search. Single-image creatives can also float in a corner on Home and eligible Spotlight routes. |
| `interstitial` | Startup, Spotlight page and eligible article exits |
| `native` | Home list, Spotlight, category, search, citizen posts, inside articles and at article end |
| `video` | Startup, Spotlight, Reels and Shorts, Home list, category, search and inside articles |
| `poster` | Startup, full-page Spotlight poster, Home list, search and inside articles |
| `sponsored_card` | Home list, Spotlight, search and inside articles |
| `breaking_strip` | Home header, Spotlight strip and search |
| `local_listing` | Home list, Spotlight, search and inside articles. Set geographic targeting separately. |
| `full_screen` | Startup and Spotlight |
| `bottom_sticky` | Home news tab only, above the bottom navigation |

## Which placement to choose

| Admin zone | APK surface | Accepted formats |
|---|---|---|
| `splash` | App opening, before Home | full_screen, interstitial, video, poster, three_d |
| `home_top` | Above the Home news list | banner, breaking_strip |
| `feed` | Between Home news items | banner, box, native, video, poster, sponsored_card, local_listing |
| `feed` | Spotlight Main and Local news | All 12 except bottom_sticky |
| `feed` | Home above bottom navigation | bottom_sticky |
| `feed` | Floating corner on eligible Home and Spotlight routes | three_d, single image only |
| `feed` | Home header fallback if home_top is empty | breaking_strip |
| `feed` | Article back action, subject to app pacing | interstitial |
| `feed` | Live Cricket, Horoscope, Jobs & Services, Magazines | banner |
| `category` | Between category news items | banner, box, native, video |
| `search` | After visible direct search result rows, including article previews and See all articles | banner, box, native, video, poster, three_d, sponsored_card, breaking_strip, local_listing |
| `ugc_feed` | Between citizen posts | banner, box, native |
| `video_feed` | Video between clips or a banner at the top of a playing clip | video, banner |
| `article` | Once in the article reader, after paragraph two for long stories, after paragraph one for two paragraphs, or before a single paragraph | banner, box, native, video, poster, sponsored_card, local_listing |
| `article_end` | Immediately after story text | banner, box, native |

## Check a missing ad

1. Match the exact zone and format above. Inside Article uses `article`, separate from `article_end` and from reading a Spotlight card.
2. For Search, count visible result rows from 1. One horizontal results section counts once. Recommendations, suggestions and hidden carousel items do not count. With frequency 3, the first possible display is after row 3. The server decides whether to fill it.
3. For Inside Article and Article End, the app sends separate decisions without a list index. A story with no body or summary has no reading slot.
4. If an eligible slot is empty, compare the server decision with the requested zone, format, language, category and location. Check schedule, remaining campaign budget, caps and media availability. A negative decision leaves the slot empty. Do not substitute an ad from another zone.

## Delivery notes

- There are nine distinct zone values. The repeated `feed` rows describe different APK slots sharing one zone. Do not promise exclusive Home or Spotlight delivery from the zone alone.
- Spotlight uses the main or local reading context. Top Stories skips the regular inserted ad pages. Spotlight banners and breaking strips sit below reading content.
- Four-face 3D requires verified backend support and an eligible Spotlight, search or splash slot. The floating corner has separate pacing and is suppressed while a modal or immersive ad owns the screen.
- Frequency, targeting, schedule, available inventory, ranking, caps and media readiness affect actual delivery. Startup waits up to three seconds for an offer. Article exit also checks session age, cooldown and active video.

See [upload sizes](vaaradhi_ad_upload_guide.md) and [APK host definitions](../lib/core/ads/ad_host_capabilities.dart). This is a code-based mapping, not a live campaign report.
