# Ads system workflow and APK integration

The advertising system serves direct inventory configured by administrators. The backend decides which creatives are eligible, issues device-bound offers and records accepted delivery events. The APK creates the on-screen slots, renders the selected media, measures visibility/playback and reports real interactions. An API response is an offer, not an impression or payment.

This describes the repository on 27 November 2026. Production environment values and the installed APK may differ. Placement and renderer behavior below is the integration contract, not certification that every screen in a deployed APK already implements it.

## Core concepts

| Concept | Meaning | Example |
| --- | --- | --- |
| Creative | One AdBanner with media, format, placement, audience, dates and caps | A mobile shop video |
| Format | How the APK should render the creative | `video`, `banner`, `full_screen` |
| Placement zone | Where the creative is eligible | `feed`, `video_feed`, `splash` |
| Slot | An APK-provided label echoed in the decision | `spotlight_inline` |
| Advertising area | Saved text-based geography used for targeting | Telangana / Suryapet |
| Campaign | Optional commercial group with advertiser, funding, dates and shared goals | December promotion |
| Variant | Optional approved alternative media/destination for a managed creative | Offer A versus Offer B |
| Exposure | One issued offer, bound to actor, creative revision, zone and expiry | A UUID from the decision response |
| Event | An accepted render, viewability, click or interaction | One impression for that exposure |

A video format does not imply a video-feed placement. For example, a video creative can be configured for `feed`; the feed must have a video renderer to use it. A `full_screen` creative is not automatically eligible for `splash`. The creative has one placement; use separately configured creatives for multiple zones. A campaign can group these creatives and share its goals across them.

## Full delivery sequence

```text
Admin creates creative and optional commercial campaign
    -> APK reaches an implemented ad slot
    -> APK sends zone, stable device identity and actual context
    -> Backend filters inventory, applies caps and ranks candidates
    -> Decision checks story frequency and requested format
    -> Backend reserves managed capacity and selects any variant
    -> Backend returns an expiring exposure and selected media URLs
    -> APK loads and visibly renders media
    -> APK reports impression and receives acknowledgement
    -> APK measures and reports viewability
    -> APK reports real video activity and/or a click
    -> Backend commits ledger and aggregate counters
    -> Admin sees delivery and commercial reports
```

No APK slot means no opportunity, even when the admin enables an ad for that zone. These ad routes do not place a Flutter widget in an article or start a phone video. The APK must integrate each surface.

## Administrative workflows

### Basic inventory

Create a creative without a campaign, select the format and zone, upload media or provide URLs, choose global/area audience, set dates and caps, then enable it. Basic ads do not require invoices or recorded funding. Legacy clients may receive basic inventory, but new integration should use tracking v2.

Admin image/video uploads use multipart `image_upload` and `video_upload`. URL alternatives are `image_url` and `video_url`. Existing uploaded files take precedence when resolving media. PATCH only changed fields; do not upload the same video again when only changing placement.

The image is the creative for non-video formats and can be a poster for video. Video ads require a video source; non-video ads require an image source. A non-video format carrying an optional video URL must not silently be relabeled `video` by the APK. Declared format controls routing.

The inspected ad upload path saves through Django storage during the request. It does not supply an ad-specific transcoding job, automatic adaptive streaming, a standard aspect ratio, or a generated video poster. Asset dimensions, codec compatibility, compression and a suitable poster must be agreed with the APK team. CDN/storage delivery is separate from issuing an ad offer.

### Managed commercial campaigns

1. Create an advertiser; optionally approve and link an enquiry booking.
2. Create a draft campaign with contract amount, currency, interval, goals and optional language/category restrictions.
3. Attach active creatives for the required zones.
4. Issue matching-currency invoice records and manually record funds where payment is required.
5. Activate the existing campaign. The server checks the advertiser, linked booking, interval, creatives and required funding.
6. Deliver only to tracking-v2 clients; monitor actual offers, renders, clicks and delivery progress.

Approval can happen before the start date, but delivery waits for the interval. Runtime eligibility requires active status and approval metadata, an active advertiser, `start_date <= now < end_date`, approved linked booking where present, and sufficient recorded funding where required.

`require_payment:false` explicitly allows complimentary/unfunded delivery. Booking approval does not create a live creative, invoice or payment. Payments remain manual records with `provider_verified:false`; the backend does not verify a bank transfer or charge a gateway. Voiding a payment is not a refund and can block subsequent campaign delivery.

With `pacing:even`, the lifetime impression ceiling grows with elapsed campaign time. `asap` allows available lifetime capacity immediately. Daily and lifetime goals are shared campaign ceilings, not guaranteed reach. Zero disables the corresponding campaign goal ceiling. Unrendered, unexpired managed exposures reserve capacity under a campaign row lock. A render converts a reservation into delivered counts; unused reservations stop consuming capacity after expiry.

Advertiser/booking/currency changes lock after offers exist; financial history adds currency/invoice locks. Outstanding offers prevent changes to goals, dates or pacing. Pause, allow offers to expire and refresh before editing. Detailed form fields and financial error contracts are in [the admin handover](ads_admin_handover.md).

## All placement zones

The backend defines nine zones. APK layout descriptions are intended integration behavior; there is no backend-enforced pixel layout or automatic format-to-zone compatibility matrix.

| API zone | APK surface | Request and display behavior |
| --- | --- | --- |
| `feed` | Main news feed; Spotlight when mapped to this zone | Request at an inline/full-page story opportunity; use the current content index and actual adjacent content context |
| `article` | Inside an article | Request at the implemented article slot; omit story index unless intentionally applying frequency there |
| `splash` | App-open advertising surface | Request only when the app is eligible to open that surface; omit content index; failure must not block launch |
| `search` | Search results | Request at an implemented result-list opportunity; supply index according to the app convention |
| `home_top` | Home-top slot | Request for that slot; normally omit content index |
| `category` | A category feed | Supply actual category/language and current story index |
| `ugc_feed` | Citizen News feed | Supply actual available content context and current story index |
| `video_feed` | Video feed, Reels and Shorts where integrated | Supply actual video context and index; pause ad playback when leaving the active item |
| `article_end` | End of article | Request at the article-end slot; normally omit content index |

There are no `spotlight`, `reels` or `shorts` backend zone values. The APK developer previously reported Spotlight -> `feed` and Reels/Shorts -> `video_feed`. Keep those mappings explicit in the APK configuration and acceptance tests. Never reuse a feed exposure in a video-feed/splash slot.

`slot` is an echoed label, not a separate inventory selector, billing product or server frequency rule. Naming a slot `splash` while sending `placement_zone:feed` still selects feed inventory.

## All creative formats

| API format | Intended APK presentation | Important boundary |
| --- | --- | --- |
| `banner` | Image banner within its host slot | Image rendering, aspect fit and tap area belong to APK |
| `box` | Compact rectangular image unit | No fixed backend width/height is supplied |
| `three_d` | App-defined floating/depth/3D-style presentation | The backend does not send a 3D model, animation or interaction engine |
| `interstitial` | Interruptive full-screen ad surface | APK must implement dismissal/navigation and avoid stacked overlays |
| `native` | Ad integrated visually into a feed | There is no structured headline/body/brand/CTA asset bundle in the current public payload |
| `video` | Actual video player, optionally with poster | This is the format accepted by video telemetry |
| `poster` | Large image/poster presentation | No backend poster dimensions or auto-crop contract |
| `sponsored_card` | Feed card presentation with disclosure | Internal creative title/advertiser name is not returned publicly |
| `breaking_strip` | App-defined strip placement | No separate ticker text payload exists; do not invent one |
| `local_listing` | App-defined local promotion presentation | No structured address/contact/listing schema is supplied publicly |
| `full_screen` | Full-screen creative host | Not a synonym for the `splash` zone |
| `bottom_sticky` | Anchored bottom ad host | APK owns safe-area, keyboard and navigation avoidance |

The backend recognizes all twelve names, but that does not prove 108 usable format/zone combinations. The APK must maintain a tested support matrix. Prefer an explicit `ad_type` request filter when a host supports only one format. There is no current request field for a list of supported formats. Skip unsupported or malformed offers without reporting impressions; do not silently substitute another declared format.

No format supplies an automatic skip timer, a required image/video aspect ratio, audible autoplay policy or guaranteed rendering duration. Those need a consistent APK UX. `display_duration_seconds` is a timed-display hint, not an authoritative video duration. Zero delegates to the app's default.

## Selection and targeting

### Inventory and location

The backend queries nondeleted, enabled creatives in the exact requested zone and banner interval. Inventory IDs are cached for five minutes, but a cache hit re-queries current dates, active status, media and targeting. Cached inventory is not authority to replay an old offer.

Targeting supports global ads and active saved areas with text fields `state`, `district`, `subdistrict` (mandal), `village` and `city`. Matching uses trimmed request text and case-insensitive comparisons, not a live GPS lookup or automatic canonical location resolution.

| Reader context | Eligible geographic inventory, subject to other rules |
| --- | --- |
| No location | Global inventory |
| State | Matching state-level and global inventory |
| State and district | Matching district-level, state-level and global inventory |
| State, district and mandal | Matching mandal, district, state and global inventory |
| Full village hierarchy | Matching village and supplied broader mandal/district/state levels, plus global |
| City/town with parents | Matching city and supplied broader levels, plus global |
| Explicit advertising `area_id` | That active area plus global inventory, not automatic expansion to all parent areas |

No Assembly Constituency targeting/mapping exists for ads. Poll coverage support does not imply equivalent ads support. City is a text targeting field, not an electoral/municipal boundary mapping service. Missing parent fields can make similarly named lower locations ambiguous; send the real saved hierarchy and never fabricate a default city.

The request `scope` accepts `main`/`local`, but the inspected inventory targeting does not use it to exclude global or area ads. Do not treat `scope:local` as a strict local-only filter or `scope:main` as global-only. Geography and `area_id` drive matching.

### Language and category

Managed campaigns can restrict language (`te`/`en`), included category slugs and excluded category slugs. Missing required context is ineligible. Exclusion rules also reject unknown category. Send actual content language/category, not a reader preference, interface language or invented `general` value for unknown stories.

Basic creatives do not have equivalent dedicated hard language/category restrictions. Their ranking uses lightweight text/profile signals; that is not a reliable substitute for campaign eligibility rules.

### Ranking

Eligible candidates are scored using location relevance, interest context, language signals, historical CTR, freshness, pacing and a repeated-display penalty. Default weights are respectively 4, 2, 1, 2.5, 0.5, 1.5 and 3; the repeated-display term is subtracted. An additional frequency-derived priority term has weight 1, and managed campaign numeric priority is added directly.

These are deterministic heuristics, not an advertising auction, bid optimizer or machine-learning guarantee. Language matching in basic ranking uses title/area text; interest relevance also uses title/context and an available reader profile. Campaign hard restrictions are checked separately. Higher score/priority improves order but cannot override dates, funding, caps or capacity.

### Frequency and caps

Three independent controls apply:

1. Story spacing: when `content_index` is supplied and frequency exceeds 1, the index must be positive and divisible by `display_frequency`. Frequency 5 is due at 5, 10, 15. Frequency 1 is due even at index 0. Omitting the index bypasses this spacing check.
2. Actor caps: repository defaults are 4 rendered impressions per ad/actor over the recent hour and 20 per local day. A positive creative `daily_max_impressions_per_user` overrides the default daily cap; zero uses that default, not unlimited.
3. Campaign capacity: managed lifetime/daily goals and outstanding reservations impose additional ceilings. The optional `ADS_CAMPAIGN_DAILY_IMPRESSION_CAP` setting defaults to 0; despite its name, the decision counter it checks is per creative/ad, not the shared commercial campaign goal.

The response marks content-index use for feed/search/category/UGC/video-feed slots, but it does not reject an omitted index. APK integration must supply it consistently. Conversely, any supplied index is checked even for splash/home-top/article slots. Do not apply a second spacing rule after the backend approves a slot.

Caps use the actor hash and durable impression-counting events, with compatibility cache balances also considered. They are checked during selection; multiple previously issued offers can still render. Do not promise an absolute event-time per-device cap. A stable installation is not a verified person or one account across multiple phones. These settings are unrelated to notification limits of 150/hour and 1000/day.

## Public API contract

Base URL: `https://api.vaaradhinews.com`. Use trailing slashes and one stable installation `X-Device-ID` on decision, list, event and click-through requests. `X-Session-ID` is an alternative. Do not change identity per request or halfway through an exposure. Guest access is supported; invalid bearer tokens can still fail authentication, so do not attach expired credentials.

| Method and path | Purpose |
| --- | --- |
| POST `/api/v1/ads/decision/` | Preferred one-slot decision |
| GET `/api/v1/ads/` | Eligible inventory list; v2 issues up to 20 offers |
| POST `/api/v1/ads/event/` | Render, viewability, interactions and video telemetry |
| POST `/api/v1/ads/click-through/` | Record a bound click and return its destination |
| GET `/api/v1/ads/areas/` | Active advertising areas |
| GET `/api/v1/ads/pricing/options/` | Configured enquiry pricing options |
| GET `/api/v1/ads/pricing/` | Quote lookup |
| POST `/api/v1/ads/bookings/` | Submit an enquiry, not payment or activation |

Use `tracking_version:2`. Its omission defaults to legacy v1. Managed campaigns require v2; never downgrade on failure. `ADS_REQUIRE_EXPOSURE_IDS` can additionally require exposures for event ingestion and defaults false for compatibility.

### Decision request

```json
{
  "tracking_version": 2,
  "placement_zone": "feed",
  "slot": "spotlight_inline",
  "content_index": 5,
  "limit": 1,
  "language": "te",
  "category": "sports",
  "state": "Telangana",
  "district": "Suryapet"
}
```

`limit` accepts 1 to 10; use 1 for a single host. Optional `ad_type` restricts format. Optional `area_id` is an advertising-area UUID, not a locations-module district/village UUID. Omit unknown fields. Use `placement_zone` and `language` consistently rather than mixing their `zone`/`lang` aliases.

### Decision response

This complete illustrative shape uses symbolic UUIDs that must be replaced with real IDs. Expiry comes from the actual response, not the example date.

```json
{
  "data": {
    "should_show": true,
    "reason": "matched",
    "slot": "spotlight_inline",
    "placement_zone": "feed",
    "content_index": 5,
    "ads": [{
      "id": "<ad-uuid>",
      "image_url": "https://cdn.example.com/poster.jpg",
      "video_url": "https://cdn.example.com/offer.mp4",
      "destination_url": "https://example.com/offer",
      "ad_type": "video",
      "placement_zone": "feed",
      "target_scope": "area",
      "area": {"id": "<area-uuid>", "name": "Suryapet district"},
      "display_frequency": 5,
      "display_duration_seconds": 10,
      "daily_max_impressions_per_user": 5,
      "ctr": 0.0,
      "start_date": null,
      "end_date": null,
      "tracking": {
        "exposure_id": "<exposure-uuid>",
        "exposure_expires_at": "2026-12-01T12:05:00+05:30",
        "tracking_version": 2,
        "variant_id": null
      }
    }],
    "frequency": {
      "rule": "show when content_index is divisible by display_frequency; omit content_index for non-feed slots",
      "content_index_required": true
    },
    "tracking": {
      "impression_endpoint": "/api/v1/ads/event/",
      "click_endpoint": "/api/v1/ads/event/",
      "device_header": "X-Device-ID",
      "record_impression_when": "after the ad creative is rendered/viewable, not when this decision API responds"
    },
    "fallback": {
      "enabled": false, "provider": null, "ad_unit": null,
      "reason": "network_not_configured", "contract_version": 1
    }
  },
  "meta": {},
  "errors": null
}
```

Read exposure identity from each `data.ads[i].tracking`, not decision-level `data.tracking`. The list endpoint instead returns `data:[...]`; do not parse it as a decision object. It does not perform story-index spacing. Avoid reserving twenty managed offers when the screen needs one.

Public creative fields do not include internal title, advertiser identity, campaign ID, CTA label, structured listing text, aspect ratio or media dimensions. Show a generic Sponsored disclosure; do not invent advertiser/body text. Returned URLs already contain the selected variant values, including its destination. Preserve optional per-offer `tracking.creative` and `variant_id` together with those URLs.

Normal empty decisions have `should_show:false` and `ads:[]`. Reasons include `no_eligible_ads`, `frequency_not_due` and `capacity_unavailable`. Hide the slot and continue content. Capacity is rechecked after candidate selection; the current route does not guarantee backfilling another candidate when a selected offer cannot be issued.

## Offers and media rendering

The backend hashes the actor and issues a unique exposure with creative revision, zone, expiry and selected variant. Managed offers expire at the earliest of five minutes, campaign end, local midnight or an earlier banner end. Basic exposure TTL defaults to 86400 seconds, is bounded to 60 through 86400 seconds, and is shortened by banner end.

Decision/v2 offer responses are private/no-store. Keep offers only in memory, keyed by exposure ID. Media bytes can follow ordinary URL-based caching, but cached bytes do not authorize replaying an expired offer. Clear pending offers when identity, placement or unused targeting context changes. Check expiry before display and telemetry, allowing conservatively for clock skew; backend validation is authoritative.

For images, wait until the creative is visibly drawn, not merely downloaded. A genuine visible video poster can establish a render; it is not a playback start. A black loading surface or error placeholder is not an impression. For video-only creatives, wait for actual visible playback/frame progress.

Only the active, visible, foreground player should play. Pause on navigation, background, occlusion or offscreen movement; dispose safely. Do not autoplay all prefetched controllers, loop an exposure to inflate watch time, or count seeks as watching. APK controls mute, fitting/cropping, countdown, skip/dismiss controls and safe-area layout. None is supplied by a format identifier alone.

### APK state machine

```text
empty -> requesting -> offered -> loading -> visibly rendered
      -> impression pending -> impression acknowledged
      -> viewability/video/click event queue -> finished/discarded
```

Maintain one ordered event queue per exposure, not per ad ID. Widget rebuilds must reuse state rather than recount a render. Different valid exposures for the same ad can legitimately count different renders. Stop old queues on terminal expiry/context errors; do not attach them to a replacement exposure.

## Impression and viewability

After actual rendering, send:

```json
{"tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>","placement_zone":"feed","event_type":"impression"}
```

```json
{"data":{"recorded":true,"measurement_mode":"exposure"},"meta":{},"errors":null}
```

A valid duplicate can return `recorded:false` with 200; treat it as acknowledgement. Impression and viewability count at most one rendered impression together per exposure. Prefetching, issuing an offer, playback milestones and API success do not create additional renders.

Send viewability after at least 50% visibility continuously for 1000 ms on non-video or 2000 ms on video:

```json
{"tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>","placement_zone":"feed","event_type":"viewability","visible_fraction":0.75,"visible_duration_ms":2000}
```

The APK measures foreground visibility and resets qualification when interrupted. The backend checks supplied thresholds but cannot inspect phone pixels. Exposure-backed or "verified" metrics are not independent human-attention or anti-fraud certification.

The database transaction locks the creative and relevant campaign, validates the offer, deduplicates, writes AdDeliveryEvent and updates counters together. Managed renders also update campaign lifetime and local-day delivery records. Supplementary analytics is queued after commit; it is not the counting authority. Redis remains useful for inventory and legacy balances but is not the new durable event ledger.

## Click handling

Wait for impression acknowledgement, then use the same device header:

```json
{"exposure_id":"<exposure-uuid>"}
```

POST this to `/api/v1/ads/click-through/`. A successful response is:

```json
{"data":{"recorded":true,"destination_url":"https://example.com/offer"},"meta":{},"errors":null}
```

Open the returned HTTP/HTTPS destination with safe external URL handling. Suppress rapid repeated taps while pending. Empty/invalid destinations should have no CTA. The endpoint returns JSON, not an HTTP redirect, and does not append a conversion/click ID.

Alternatively, `event_type:click` on `/event/` records a click without returning its destination. Choose one accounting path. The backend deduplicates per exposure, but duplicate calls are still unnecessary. Do not replace a failed bound destination with another creative's cached link.

## Video telemetry

Only declared `ad_type:video` supports video telemetry. An exposure and acknowledged render are required except that a real `video_error` can precede rendering.

```json
{
  "tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>",
  "placement_zone":"video_feed","event_type":"video_25",
  "video_duration_ms":20000,"position_ms":5000,"watch_time_ms":5000
}
```

| Event | When APK sends it |
| --- | --- |
| `video_start` | Real playback begins, not controller initialization |
| `video_25` | Both position and actual watched time reach 25% |
| `video_50` | Both reach 50% |
| `video_75` | Both reach 75% |
| `video_complete` | Both reach at least 90%; backend does not require literal 100% |
| `video_error` | Actual video failure; duration/position/watch fields can be omitted |
| `video_watch` | One final watched-time report, not a periodic heartbeat |

Actual duration must be positive and at most 86400000 ms. Position and watched time cannot exceed duration. Watched time must not decrease. Duration is fixed by the first accepted non-error video event unless a configured variant already fixed it. Do not use display duration as asset duration.

Watch time excludes pause, seek jumps, background and inactive-screen time. The backend retains accepted watch-time progress, not the sum of 25/50/75 milestone values. Milestones alone do not create impressions. Send each event at most once and serialize payloads chronologically so delayed earlier values cannot arrive after higher watch-time values.

## Other interactions and failures

Supported interaction events also include `skip`, `dismiss` and `hide`. Send the actual action, not all three together. They do not add impressions, implement a permanent advertiser blocklist or immediately release a managed reservation.

Errors use the standard envelope; useful strings can be nested under `errors.details`:

```json
{"data":null,"meta":{},"errors":{"code":400,"message":"An error occurred.","details":{"exposure_id":"Exposure expired or placement changed. Request a new ad."}}}
```

| Condition or message | APK response |
| --- | --- |
| 200 empty decision/list | Continue reading with no slot; do not loop requests |
| 200 `recorded:false` | Acknowledge duplicate; do not create a new exposure to retry it |
| `Tracking v2 requires X-Device-ID or X-Session-ID.` | Fix stable request identity, not a v1 downgrade |
| `Tracking v2 requires an exposure ID.` | Preserve per-ad tracking and send its UUID |
| `Exposure is invalid for this device and campaign.` | Discard mixed/incorrect offer; investigate identity |
| `Exposure expired or placement changed. Request a new ad.` | Stop old telemetry and obtain a fresh decision at an appropriate slot |
| `Creative changed. Request a new ad.` / `Campaign changed. Request a new ad.` | Discard cached offer/media binding |
| `Campaign is not eligible for delivery.` | Stop using the offer; funding/status/context can have changed |
| `Record the rendered impression before a click.` | Fix ordering; do not fabricate a prerequisite render |
| `Record a rendered impression first.` | Fix video event ordering |
| `Requires at least 50% visibility for 1000 ms.` or `2000 ms.` | Fix visibility measurement |
| `Duration changed for this exposure.` | Reconcile real media/variant duration; do not falsify payload |
| `Watch time must be monotonic and within video duration.` | Fix measurement and queue order |
| `Milestone requires sufficient playback position and watch time.` | Do not infer watched time from seeking |
| 404 deleted/missing ad | Terminal for that offer; keep the feed usable |
| 401/403 | Recover reader authentication or permissions appropriately |
| 429 | Honor Retry-After and use bounded backoff |
| Timeout/5xx | Bounded retry of the same event while valid; never block content indefinitely |

Default ads event throttling is 120/minute and booking throttling is 5/hour; production can override them. Impression timeout does not prove rejection: retrying the same exposure while valid can return duplicate acknowledgement. An already accepted event retried after expiry can still fail validation, so retries must be bounded.

## Variants and commercial reporting

Approved managed variants are assigned deterministically using actor/ad and relative weights. Weights 1:1 approximate equal allocation; 3:1 approximates 75/25 over sufficient actors. This is not an automatic statistically significant winner test. Changing weights/set can change assignments. If variants exist but none is eligible and approved, no managed offer is issued for that creative. Variant destinations replace rather than inherit base destinations.

| Report metric | Meaning |
| --- | --- |
| Offered | Exposures issued, not displays |
| Rendered | Accepted first impression-counting event per exposure |
| Viewable | Accepted threshold-qualified viewability |
| Clicks | Accepted clicks, v2 deduplicated per exposure |
| CTR | Clicks / impressions * 100, using matching scope/window |
| Reach | Distinct actor hashes, not independently verified people |
| Fill | Filled measured v2 decision opportunities / measured opportunities; frequency-not-due requests excluded |
| Contracted | Agreed commercial amount, not received revenue |
| Invoiced | Issued invoice records, not received funds |
| Recorded payments | Manual finance records, not provider verification |
| Conversion value | Advertiser-reported attribution value, not collected money |

Overview delivery metrics cover the last 24 hours; creative counters are accumulated/resettable. Campaign reports accept 1 to 90 days and include daily/zone/location/variant/video breakdowns plus lifetime delivery and finance. Variant/video/watch sections follow offers created in the window; render/click/conversion headlines follow their event timestamps. Raw history cleanup can reduce historical breakdown availability while aggregate delivery counters remain.

Forecasting is an estimate only after enough observed traffic: at least 50 matching identified v2 decision opportunities and five actors in seven days. Otherwise show insufficient data, not guaranteed zero inventory. Contract, invoice, payment and conversion values must never be added together as revenue.

Advertiser conversions use `/api/v1/ads/conversions/` with a server-held advertiser secret and a tracked click within seven days. They deduplicate advertiser/external reference. The APK must not embed this secret, rotate it, call finance APIs or manufacture purchases/leads. Returning a destination alone does not implement a complete external conversion-ID propagation scheme.

## Deletion and retention

Admin creative DELETE on `/api/v1/ads/admin/<id>/` and `/admin/api/ads/<id>/` archives the creative by setting `deleted_at`, disabling it and invalidating inventory cache. It returns 204 without JSON. Normal admin/public queries hide it, and tracking the deleted ad returns 404. Existing exposures/events and their counters remain for reporting; media files are not automatically removed from object storage.

This is specific to the creative REST endpoint. Do not assume the shared model mixin or Django admin bulk actions provide the same archival contract. Commercial advertiser/campaign/invoice/payment resources do not offer hard delete.

`purge_ad_tracking` previews raw history older than 90 days by default. With `--execute`, it removes eligible records in batches while preserving aggregate counters and exposures referenced by conversions. Its existence is not evidence of a configured recurring schedule. The analytics/history retention settings are a separate workflow and do not automatically clean ad creatives or media assets.

## Unsupported promises

The inspected system does not provide a configured third-party ad network, real-time bidding, automatic CPM/CPC charging, payment gateway verification, refunds, tax invoice generation, guaranteed campaign delivery, independent viewability/fraud certification, electoral constituency targeting, automatic video transcoding or universal format/zone rendering.

Programmatic fallback is explicitly disabled: `enabled:false`, null provider/ad unit, `network_not_configured`. Do not initialize a third-party SDK because a direct slot is empty. Managed paid rollout requires a tested v2 APK and actual end-to-end ledger acceptance, not merely an active creative or successful APK build.

## APK acceptance checklist

1. Agree and test every implemented zone and format; record unsupported combinations explicitly.
2. Test guest and logged-in identity, login/logout, location changes and unknown content language/category.
3. Verify no-location readers see only global inventory and local readers do not receive other districts' inventory.
4. Verify frequency, actor caps, campaign funding, schedule, pause, goals and capacity behavior with controlled inventory.
5. Ensure empty responses, bad media, unsupported formats and offline/429/5xx do not block the reader.
6. Confirm prefetch has no impression, real paint counts once, rebuilds do not count again, and visibility is continuous/foreground.
7. Confirm click waits for render acknowledgement and rapid taps open only the correct bound URL without extra clicks.
8. Verify video frame progress, pause/resume, navigation, seek, background, error, milestones and final watch report on a phone.
9. Verify expiry, edited media, changed placement, rejected variant, paused campaign and deleted ad invalidate old offers.
10. Preserve variant media/destination together; do not reload base media by ad ID over the chosen offer.
11. Send a real exposure UUID, device context, APK build and event timestamps to the backend team; reconcile one offer, one render and one click in the durable ledger/report.
12. Keep financial/conversion secrets out of APK code and keep programmatic fallback disabled.

The previously supplied APK build/test report is useful implementation evidence, but its live phone and managed-campaign acceptance were pending. This backend inspection does not replace those checks.

## Source map and handovers

| Backend source | Responsibility |
| --- | --- |
| [models.py](../apps/ads/models.py) | Formats, zones, inventory, exposures, ledger and commercial records |
| [serializers.py](../apps/ads/serializers.py) | Public/admin fields and request validation |
| [views.py](../apps/ads/views.py) | Decision/list/event APIs, admin creative updates and REST archival |
| [services.py](../apps/ads/services.py) | Inventory cache, geography, slot frequency and supplementary analytics |
| [decision.py](../apps/ads/decision.py) | Ranking and actor-cap selection |
| [tracking.py](../apps/ads/tracking.py) | Exposure binding, event validation, deduplication and transactional counters |
| [campaigns.py](../apps/ads/campaigns.py) | Runtime funding/eligibility, capacity, variants and reports |
| [commercial.py](../apps/ads/commercial.py) | Finance validation, admin campaign actions, bound clicks and server conversions |
| [urls.py](../apps/ads/urls.py), [admin_urls.py](../apps/ads/admin_urls.py) | Public/admin routing |
| [base.py](../config/settings/base.py) | Repository defaults, caps, weights and throttles |

Continue with [APK payload and event handover](ads_apk_handover.md), [admin panel handover](ads_admin_handover.md), and [Phase 2 and Phase 3 handover](ads_phase2_phase3_handover.md) for role-specific implementation details.
