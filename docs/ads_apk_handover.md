# Ads APK developer handover

Document revision: `2026-11-27.1`. Backend source baseline: `9efd9e1`.
This is a repository contract snapshot, not confirmation of the deployed backend version or authorization to run production tests.

Implement direct ad delivery using the existing public APIs. The APK renders and measures ads; the backend selects eligible inventory, binds offers to the device and counts accepted events. Managed commercial campaigns require tracking v2. Do not call admin financial APIs or embed advertiser conversion secrets in the APK.

Base URL: `https://api.vaaradhinews.com`. Paths require trailing slashes. This is the public integration contract; actual compatibility must be verified against the production APK and backend before managed paid campaigns are enabled.

## Contract confirmations

- Decision requests support one exact `ad_type` from the model choices. There is no `supported_formats`, format-list or host-capabilities filter. Omitting `ad_type` allows any otherwise eligible format; it does not restrict selection to the host's renderers. Skip unsupported offers without impressions. Do not fan out speculative managed decisions for every supported format: each issued offer can reserve capacity.
- With frequency greater than 1, a supplied content index must be positive and divisible by that creative's frequency. Frequency 1 is due even at index 0. Omitted/null index bypasses spacing for every zone. The `content_index_required` response value is guidance, not request validation. An index supplied for splash/home-top is still checked. Keep one documented story-index convention; do not apply frequency again after a positive decision.
- Actor precedence is device identity, then session identity, then IP fallback. V2 issuance and click-through explicitly require a device/session header. Use the same nonblank installation header on all calls; bearer user identity does not replace it. Do not mix body identity fields with conflicting headers or reuse exposures after identity changes.
- The public media/destination fields already reflect the selected variant. Keep them and any per-offer `tracking.creative`/`variant_id` together. Blank variant destination does not inherit the base URL. The APK owns presentation, not variant reassignment or format relabeling.
- Managed category/language restrictions are hard eligibility rules; basic creative ranking is not equivalent hard targeting. Send actual normalized content context and omit unknown fields. Campaign category exclusions also reject unknown category.
- Valid duplicate events return 200 with `recorded:false`, but ad status, offer identity, expiry, campaign eligibility and creative revision are checked first. There is no expired-event grace period, exposure-renewal endpoint or transfer of old telemetry to a new exposure. Retry the same event with bounded backoff only while valid; a new exposure needs its own actual render.
- A managed offer expires at the earliest of five minutes, campaign end, local midnight or an earlier banner end. Always obey the returned expiry. Impression/viewability count one render together; acknowledge render before click/video telemetry.

## Non-billable acceptance environment

An authorized isolated staging environment and test campaign IDs have not been supplied with this contract snapshot. Do not interpret the production base URL above as authorization to create test inventory or generate production events.

The backend has no general `test_mode` flag or per-device test-only campaign selector. `require_payment:false` allows complimentary delivery; it does not isolate inventory from normal readers or exclude events from reports. Even a zero-amount campaign can serve ordinary eligible users if enabled in production.

Before live acceptance, the owner must approve a staging base URL with isolated data/queues, test administrator and device identities, test creative/campaign IDs, a zero-amount complimentary campaign where appropriate, a time window and the reporting owner. Do not fabricate bank/payment records. Capture build version, device context, request/response, exposure UUID and event timestamps, then reconcile the durable ledger and campaign report. Keep production paid rollout blocked until that acceptance is complete.

## Required request identity

Use a stable `X-Device-ID` or `X-Session-ID` header for tracking v2. Prefer the same stable installation device header on decision, list, event and click-through calls. Do not generate a different ID per HTTP request. Keep the identity unchanged for the lifetime of an exposure, including across login/logout if using installation identity.

```http
Content-Type: application/json
X-Device-ID: <stable-installation-device-id>
```

Public ads endpoints allow guest requests. A valid reader bearer token may additionally provide authenticated interest context; never attach an expired token and assume AllowAny will ignore invalid authentication. Do not use admin tokens. The header is a client-supplied identity, not independent proof of a person.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/ads/decision/` | Ask whether a particular slot should show an ad; preferred |
| GET | `/api/v1/ads/` | List eligible ads; v2 can issue up to 20 offers |
| POST | `/api/v1/ads/event/` | Render, visibility, interaction and video events |
| POST | `/api/v1/ads/click-through/` | Record click and return bound destination |
| GET | `/api/v1/ads/areas/` | Active advertising areas, if an enquiry screen needs them |
| GET | `/api/v1/ads/pricing/options/` | Available enquiry prices and formats |
| GET | `/api/v1/ads/pricing/` | Quote for pricing class, area and duration |
| POST | `/api/v1/ads/bookings/` | Submit advertising enquiry |

Use `tracking_version:2` consistently. Existing v1 clients can receive unmanaged ads only. Do not downgrade to v1 when v2 fails: that bypasses the intended measurement contract and does not make managed ads available.

## Placement mapping

| Value | Intended placement |
| --- | --- |
| `feed` | News feed between stories; Spotlight only if it is intentionally integrated as this feed slot |
| `article` | Inside article |
| `splash` | App open splash |
| `search` | Search results |
| `home_top` | Home top |
| `category` | Category feed |
| `ugc_feed` | Citizen News feed |
| `video_feed` | Video feed; Reels/Shorts only where the app maps these surfaces to this zone |
| `article_end` | Article end |

There is no separate backend `spotlight`, `reels` or `shorts` placement value. Agree on the mapping and keep it consistent. A creative returned for one zone must not be reused in another. An empty zone does not authorize borrowing ads from elsewhere.

Formats currently recognized: `banner`, `box`, `three_d`, `interstitial`, `native`, `video`, `poster`, `sponsored_card`, `breaking_strip`, `local_listing`, `full_screen`, `bottom_sticky`. Backend recognition does not supply a 3D scene or guarantee the app has a renderer. Skip unsupported formats safely and report the compatibility gap; do not relabel them as another format or count unrendered impressions.

## Decision request

POST `/api/v1/ads/decision/`:

```json
{
  "tracking_version":2,
  "placement_zone":"feed",
  "slot":"spotlight_inline",
  "content_index":5,
  "limit":1,
  "language":"te",
  "category":"sports",
  "state":"Telangana",
  "district":"Suryapet"
}
```

| Field | Handling |
| --- | --- |
| `tracking_version` | Integer 2; omission defaults to legacy version 1 |
| `placement_zone` | Exact supported value; defaults to feed, but send it explicitly |
| `slot` | Optional app slot label, up to 80 characters; echoed for context, not an independent backend targeting rule |
| `content_index` | Nonnegative story index; frequency 5 is due at 5, 10, 15, not index 0. Frequency 1 is due even at 0; omitted/null bypasses spacing. |
| `limit` | Integer 1 to 10; normally request 1 |
| `ad_type` | Optional exact supported format filter; omit to accept supported eligible formats |
| `language` | Actual content language code where known; do not use interface language as a substitute |
| `category` | Actual normalized content category slug where known; do not manufacture a category for unknown content |
| `state`, `district`, `subdistrict`, `village`, `city` | Real saved reader location only; subdistrict means mandal |
| `area_id` | Optional advertising-area UUID, not a canonical village/district ID |
| `scope` | `main` or `local`, optional; not a replacement for zone or location |

For feed, search, category, Citizen News and video-feed story slots, send a stable content index according to the app's slot convention. Omit it for splash/home-top/non-feed slots. The decision checks any supplied index regardless of zone. Do not enforce display frequency again after a positive decision and accidentally double-space ads.

Omit unknown location fields; never send default Hyderabad, district-as-city, `Unknown`, `null` text or placeholder values. No location returns global inventory only. Matching broad state/district ads can accompany local inventory when the corresponding parent values are supplied. State-only location does not qualify for district/village ads. No ads Assembly Constituency field exists.

Managed campaign language/category restrictions are additional eligibility rules. Unknown required context fails closed. A reader selecting all languages does not justify always claiming every adjacent story is Telugu. Omit unknown language/category rather than falsely targeting a campaign; unrestricted campaigns may still qualify.

### Example decision response

Symbolic IDs below stand for real UUIDs. Returned dates are examples; always compare the actual expiry.

```json
{
  "data":{
    "should_show":true,
    "reason":"matched",
    "slot":"spotlight_inline",
    "placement_zone":"feed",
    "content_index":5,
    "ads":[{
      "id":"<ad-uuid>",
      "image_url":"https://cdn.example.com/poster.jpg",
      "video_url":"https://cdn.example.com/offer.mp4",
      "destination_url":"https://example.com/offer",
      "ad_type":"video",
      "placement_zone":"feed",
      "target_scope":"area",
      "area":{"id":"<area-uuid>","name":"Suryapet district"},
      "display_frequency":5,
      "display_duration_seconds":10,
      "daily_max_impressions_per_user":5,
      "ctr":0.0,
      "start_date":null,
      "end_date":null,
      "tracking":{
        "exposure_id":"<exposure-uuid>",
        "exposure_expires_at":"2026-12-01T12:05:00+05:30",
        "tracking_version":2,
        "variant_id":null
      }
    }],
    "frequency":{
      "rule":"show when content_index is divisible by display_frequency; omit content_index for non-feed slots",
      "content_index_required":true
    },
    "tracking":{
      "impression_endpoint":"/api/v1/ads/event/",
      "click_endpoint":"/api/v1/ads/event/",
      "device_header":"X-Device-ID",
      "record_impression_when":"after the ad creative is rendered/viewable, not when this decision API responds"
    },
    "fallback":{"enabled":false,"provider":null,"ad_unit":null,"reason":"network_not_configured","contract_version":1}
  },
  "meta":{},
  "errors":null
}
```

Parse the envelope once. Exposure identity is inside each `data.ads[i].tracking`, not the decision-level `data.tracking` endpoint instructions. Public ads do not return internal title, advertiser name, campaign ID or a ready-made CTA label. Do not display fabricated advertiser text. Use a generic Sponsored disclosure and a suitable CTA only when a valid destination exists.

Top-level `image_url`, `video_url`, `destination_url` already contain selected variant values. Optional per-ad tracking may additionally include `variant_id` and `creative` with selected URLs. Preserve that exact offer; never replace it with base URLs cached under only the ad ID.

### Empty or unavailable decisions

`should_show:false` with `ads:[]` is a normal 200 response. Reasons include `frequency_not_due`, `no_eligible_ads`, `capacity_unavailable`. Hide the slot and continue reading without an error screen or permanent spinner. Reason strings are diagnostics, not user-facing promises about specific payment/frequency failures.

If list integration is needed, request `GET /api/v1/ads/?placement_zone=feed&tracking_version=2&state=Telangana&district=Suryapet&language=te`. This returns an array under `data`, not a decision object, and does not perform the decision's content-index slot check. Prefer decision with limit 1: unused managed list offers reserve scarce capacity until expiry.

## Offer lifecycle and media rendering

V2 responses are private/no-store. Do not persist offers for offline replay or restore them from disk after restart. Media bytes may be cached by URL under normal media-cache policy, but cached media is not permission to display an expired offer. Do not share exposures between devices.

Keep in-memory offer state keyed by exposure ID, including selected URLs, placement, expiry, render acknowledgement and sent event types. Deduplicating only by ad ID incorrectly suppresses legitimate later exposures. Rebuilding a Flutter widget must not create another impression for the same exposure.

Check expiry before rendering and before telemetry. Managed offers expire within five minutes, campaign end or local midnight, whichever is earliest; basic v2 offers have configurable TTL and can expire sooner at banner end. Do not assume a fixed five-minute or 24-hour lifetime for every offer. Account for clock skew conservatively and request a fresh offer when needed. Backend validation is authoritative.

Prefetch only nearby needed media. Avoid reserving many future managed offers. If device identity, location or content context changes before an offer is used, discard it and request a decision for the new context. Never label a different offer's earlier rendering as the new exposure's impression.

For images, report rendering only after the image is visibly drawn, not after a widget placeholder, network response or failed decode. For video, a genuinely displayed poster can be the rendered creative; report video_start separately when playback actually starts. Never count a black loading surface as a rendered ad.

Portrait crop, landscape fit, blur, mute, skip countdown, preloading and layout are APK responsibilities, not backend guarantees. Use the configured display duration for timed UI according to the agreed UX. `display_duration_seconds:0` delegates default behavior to the app; it is not video length, a guaranteed minimum watch time or authority to report completion. Keep navigation usable on media failure and dispose/pause players when offscreen or backgrounded.

## Rendered impression

After actual display, POST `/api/v1/ads/event/` using the same device header:

```json
{"tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>","placement_zone":"feed","event_type":"impression"}
```

```json
{"data":{"recorded":true,"measurement_mode":"exposure"},"meta":{},"errors":null}
```

A valid duplicate returns `recorded:false` with 200. Treat true and false as acknowledgement for queue progression. An expired offer can fail even when retrying an event that previously succeeded; do not retry forever. Impression and viewability together count at most one rendered impression per exposure.

Serialize events per exposure. Wait for impression acknowledgement before click/video telemetry. Flutter firing independent HTTP calls concurrently can deliver a click/video_start first and cause a 400 even if the impression call was started earlier. A timeout may mean the server accepted the impression; bounded retry of the same payload/exposure resolves that ambiguity while the offer is valid.

## Viewability

Send once after at least 50% of the ad is visibly on screen for a continuous measurement interval: 1000 ms for non-video, 2000 ms for video. Pause/reset qualification when backgrounded, occluded or below the threshold. These are APK measurements; backend trusts supplied values within validation limits.

```json
{"tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>","placement_zone":"feed","event_type":"viewability","visible_fraction":0.75,"visible_duration_ms":2000}
```

The backend validates the threshold but cannot observe the screen. Do not send viewability immediately with a made-up duration. It can be the first impression-counting event, but the simpler integration is render impression first, then viewability when qualified.

## Click through

After impression acknowledgement, POST `/api/v1/ads/click-through/`:

```json
{"exposure_id":"<exposure-uuid>"}
```

```json
{"data":{"recorded":true,"destination_url":"https://example.com/offer"},"meta":{},"errors":null}
```

Open the returned HTTP/HTTPS URL externally using safe URL-launch handling. A valid duplicate may return recorded false with the same destination; it remains usable. Disable repeated taps while pending. Empty destination means no CTA. There is no automatic redirect from this endpoint, no click ID appended to URLs and no guaranteed exposure extension after click.

`event_type:"click"` on `/event/` is also supported but does not return the destination. Choose one click-accounting path, not both. If click-through fails because the offer expired or changed, do not substitute another ad's destination or fabricate success. Keep the reader in the app and allow retry through a newly rendered offer. Any offline direct-link fallback would be a separately agreed untracked UX, not this bound click contract.

## Video telemetry

Supported events are `video_start`, `video_25`, `video_50`, `video_75`, `video_complete`, `video_error`, `video_watch`. All require video format and exposure. Except video_error, all require an acknowledged rendered impression and duration/position/watch values.

```json
{
  "tracking_version":2,"ad_id":"<ad-uuid>","exposure_id":"<exposure-uuid>",
  "placement_zone":"video_feed","event_type":"video_25",
  "video_duration_ms":20000,"position_ms":5000,"watch_time_ms":5000
}
```

| Event or field | Rule |
| --- | --- |
| `video_start` | Send once when playback starts, not when controller initialization begins |
| `video_25`, `video_50`, `video_75` | Both playback position and accumulated actual watch time must reach the fraction of duration |
| `video_complete` | Both position and watched time must reach 90%; not merely a timer expiring |
| `video_watch` | One final watch-time report per exposure, not a repeating heartbeat |
| `video_error` | Actual playback failure; duration/position/watch may be omitted; no impression prerequisite |
| `video_duration_ms` | Actual stable asset duration, positive and at most 86400000 ms |
| `position_ms` | Current playback position, nonnegative and no greater than duration |
| `watch_time_ms` | Actual played time while on screen/foreground, monotonic and no greater than duration |

Do not count seek jumps, paused time or background time as watched time. Freeze telemetry payloads in chronological order and drain a per-exposure queue so a delayed earlier event cannot arrive with watch time lower than a later event. Send milestones at most once. Stop accumulating beyond duration for loops; the model allows one set of events per exposure, not unlimited replay watch time.

The first accepted non-error video telemetry fixes duration unless an admin variant duration was already assigned. A conflicting duration returns 400; do not change the reported duration to make it pass. The public response does not expose that admin duration field, so a real asset/configuration mismatch requires backend/admin reconciliation. Do not reuse display_duration_seconds as video duration.

Send final video_watch before disposing where practical, through the same ordered queue and only while the offer remains valid. The backend stores the maximum accepted watched time across video events rather than adding milestones together. Video starts/milestones/completion do not create extra impressions. A viewability/impression event and a video_start are different measurements.

## Skip and other interactions

Use `skip` for actual skipping, `dismiss` for dismissal, `hide` for a hide action. They use the same event payload as impression with a different event_type. Do not send all three for a single action. They do not independently add impressions.

These events do not implement a persistent per-reader campaign blocklist or cancel an outstanding reservation immediately. Do not promise "never show this advertiser again" from a hide event. A fresh eligible decision may return that ad later.

## Error handling

```json
{"data":null,"meta":{},"errors":{"code":400,"message":"An error occurred.","details":{"exposure_id":"Exposure expired or placement changed. Request a new ad."}}}
```

Read useful details from strings, arrays and nested dictionaries under `errors.details`; generic message may not explain the problem. Reader feeds should remain usable without exposing internal campaign/funding errors as blocking dialogs.

| Response or message | APK action |
| --- | --- |
| 200 empty decision/list | Hide slot, continue; no immediate retry loop |
| 200 recorded false | Valid duplicate acknowledgement; do not add another impression or new exposure just to retry |
| `Tracking v2 requires X-Device-ID or X-Session-ID.` | Fix request headers; do not downgrade tracking |
| `Tracking v2 requires an exposure ID.` | Preserve and send per-ad tracking ID |
| `Exposure is invalid for this device and campaign.` | Discard; investigate identity or cross-offer mixing |
| `Exposure expired or placement changed. Request a new ad.` | Stop retrying old offer; request fresh decision for next valid slot |
| `Campaign changed. Request a new ad.` / `Creative changed. Request a new ad.` | Discard old offer and media binding |
| `Campaign is not eligible for delivery.` / `Ad is not currently running.` | Stop telemetry/reuse for that offer; continue content |
| `Creative is no longer approved.` | Discard offer; no cached variant substitution |
| `Record the rendered impression before a click.` / `Record a rendered impression first.` | Correct ordered event queue; retry prerequisite only if an actual render occurred |
| `Requires at least 50% visibility for ... ms.` | Do not force retry; wait for actual qualifying measurement |
| `Duration changed for this exposure.` | Investigate real media/config mismatch, do not falsify duration |
| `Watch time must be monotonic and within video duration.` | Fix measurement/ordering; do not blindly replay the same invalid payload |
| `Milestone requires sufficient playback position and watch time.` | Wait for actual threshold; seeking is insufficient |
| `No valid destination is configured.` | Hide/disable CTA; report configuration issue |
| 401 | Existing auth recovery; valid guest ad flow must not be blocked by a stale reader token |
| 403 | Do not try admin routes or conversion keys from reader app |
| 404 | Ad/resource unavailable; discard stale offer |
| 429 | Respect Retry-After when supplied; bounded backoff, preserve valid event identity |
| Network failure/5xx | Skip unavailable slot; bounded same-event retry only while exposure is valid |

Do not replay telemetry after expiry, generate a new exposure for an old display, create impressions from failed loads, or keep the app on a splash spinner until ads succeed. An offered ad can legitimately become ineligible after an admin pause, funding change, media edit or placement change.

## Programmatic fallback

Decision fallback currently says `enabled:false`, provider and ad_unit null, reason `network_not_configured`, contract_version 1. Do not initialize or request third-party inventory based on that response. No current network activation switch, mediation, auction or consent integration is supplied. Empty direct inventory simply leaves the slot absent.

## Optional advertising enquiry screen

Use public area/pricing APIs only if this is in the APK scope. Pricing `ad_type` means `main`/`local`, unlike creative `ad_type` meaning video/banner. Fetch real configured options; do not calculate a price locally from a made-up per-day tariff.

POST `/api/v1/ads/bookings/`:

```json
{"advertiser_name":"Ravi","phone":"9876543210","business_name":"Ravi Mobiles","scope":"local","ad_format":"video","area_id":"<advertising-area-uuid>","duration_days":7,"message":"Festival promotion"}
```

Scope accepts global/state/local. Global uses main pricing without an area; state/local require suitable active advertising areas. Successful 201 includes `data.id`, status, scope, ad_format, pricing ad_type, area, duration_days, quoted_price, currency and whatsapp_url. Label as enquiry submitted, not campaign live or payment completed. Empty WhatsApp link means no configured contact link. Missing pricing returns 404; field validation returns 400; booking throttling can return 429. Avoid duplicate submissions after ambiguous timeouts.

## Integration and phone acceptance

1. Parse decision and list response shapes separately; tolerate null media, optional tracking creative and unknown future fields.
2. Fresh guest with no location receives only global ads; selected district/village never leaks default Hyderabad or invented city.
3. Check every integrated zone independently, including Spotlight and Reels/Shorts mappings. Unsupported format hides without a crash.
4. Confirm normal empty, network failure, bad media and 429 never block reading or app launch.
5. Prefetch media without impression; actual draw reports one impression despite widget rebuilds or visibility changes.
6. Send viewability only after real threshold; impression plus viewability counts one render and one qualified viewability.
7. Test rapid tap: click waits for impression acknowledgement, opens returned bound URL, and duplicate taps do not add clicks.
8. Test video playback, pause, background, resume, seek and skip. Seeking to the end must not produce false completion.
9. Confirm video events remain ordered, watch time never decreases and final watch report is sent at most once.
10. Let an offer expire, edit creative/placement, pause campaign and void required funding; old offers must not be reused or endlessly retried.
11. Verify variant media and destination remain together and are not replaced from base-media cache.
12. Have backend/admin confirm one offer -> one rendered impression -> one click in the durable ledger and campaign report.
13. Verify login/logout does not change device identity midway through an exposure; clear old offers when identity/context changes.
14. Confirm fallback remains disabled and no advertiser/server secret or financial/admin endpoint ships in the reader flow.

Before paid rollout, send the backend developer the APK version/build, supported format/zone matrix, exact v2 request, one exposure ID and timestamps for render/view/click/video tests. Use staging/test inventory for deliberate error and expiry tests. Source/unit tests alone do not establish phone playback or live measurement correctness.

## References

- `apps/ads/urls.py`, `views.py`, `serializers.py`: public routes and payloads.
- `apps/ads/services.py`, `decision.py`: selection, location and frequency.
- `apps/ads/tracking.py`: exposures and event acceptance.
- `apps/ads/commercial.py`: click-through and conversion-server contract.
- `docs/ads_phase2_phase3_handover.md`: detailed commercial and measurement contract.
- `docs/ads_admin_handover.md`: admin operations, funding and campaign controls.
