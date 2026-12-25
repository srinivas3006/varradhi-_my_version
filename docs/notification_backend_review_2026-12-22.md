# Vaaradhi Android notification integration review

**22 December 2026 · Flutter development source · com.varadhi · 1.8.7 (26)**

**Release decision pending.** Keep the production service unchanged and the location backfill on hold. The source cannot establish how many of the 537 Hyderabad matches reflect a reader's choice. In particular, a saved name and a local validity flag do not prove confirmation.

All routes below are relative to `https://api.vaaradhinews.com/api/v1/`. Angle brackets denote placeholders. Public location UUIDs come from directory reads. No personal identifiers, credentials or replayable receipt values are included.

## 1. Builds and server identification

| Artifact | Version | Evidence |
|---|---|---|
| Production Play track | 1.8.6 (25) | Last supplied Play Console screenshot, dated 17 December. Confirm the current track before rollout. No live Console access or installed Play binary was used. |
| Last Fast Share APK | 1.8.7 (26) | Built before this upgrade. Its ARM64 library contained the registration routes but lacked the receipt path and push_sync_required marker. |
| Current Flutter source | 1.8.7 (26) | pubspec.yaml and Flutter-managed Android version fields. The notification upgrade is in source. No new APK was produced for this review. |

Guest registration and password login send `app_version` from PackageInfo.version, falling back to 1.8.7 on lookup failure. No build code or integration marker is attached to these requests. Signup, token refresh, authenticated device health, device POST and receipts lack that version field. Feedback separately supports a version+build string. There is no universal application build header in the shared client.

Use a recorded version as a hint only. A record can be stale or missing, and the two 1.8.7 builds cannot be distinguished reliably. A valid receipt is positive evidence for that delivery. Absence of a receipt does not identify a legacy client. Treat unknown clients as legacy-compatible. Build 27 is not configured.

## 2. Guest installation

`POST notifications/guest-device/` uses JSON, no bearer, and X-Device-ID when available. The installed device ID goes in the body too. The client skips registration while authenticated or logging out. It requires a nonblank device ID and FCM token.

**First registration with no selected location** (including denied GPS on a fresh install)

```json
{
  "device_id": "<installation-id>",
  "device_name": "Mobile Device",
  "device_type": "android",
  "app_version": "1.8.7",
  "fcm_token": "<current-fcm>",
  "country": "India"
}
```

**Subsequent registration after confirming a district**, assuming a full parent hierarchy and an issued credential

```json
{
  "device_id": "<same-installation-id>",
  "device_name": "Mobile Device",
  "device_type": "android",
  "app_version": "1.8.7",
  "fcm_token": "<current-fcm>",
  "installation_secret": "<issued-credential>",
  "country": "India",
  "state": "Telangana",
  "district": "Ranga Reddy",
  "state_id": "aed82347-d058-479e-8a65-3c5ef3e0b09a",
  "district_id": "0c43f4ad-07ca-4d44-bc36-95869c8f4314"
}
```

| Event | Payload and timing |
|---|---|
| First launch | Fetch the token when push is enabled. Registration may precede onboarding. If the location arrives first, the first request can include it without a secret. |
| GPS denied or detection failed | Preserve an existing selection. Without one, omit state, district, city, mandal, village and IDs. Country still defaults to India. A GPS fix can yield a nearest mapped suggestion even if geocoding fails. |
| Manual selection or change | PATCH the guest profile first. Use returned nonempty hierarchy fields in place of the old hierarchy. A compact district response can yield only district_id. Never assume the parent ID was sent. |
| GPS | The confirmed canonical path also PATCHes the profile first. Immediate device data comes from that response. Later registrations can include a known city. No raw coordinates are sent to guest-device. |
| Restart | Reload local values and fetch Firebase's current token. Use nonempty saved names and IDs when valid. An identical successful request can be suppressed in memory during the same process. |
| FCM rotation | Same installation and saved location, new fcm_token. The current account state selects the endpoint. |
| Logout | After local cleanup attempt guest registration with the preserved ID, secret, token and device location. Pending server revocation may temporarily block it. |

Additional optional fields are `city`, `subdistrict`, `subdistrict_id`, `village` and `village_id`. Country follows device state. A guest switch change can add `{"preferences":{"enabled":true}}` or `{"preferences":{"enabled":false}}`. Routine enabled registration omits preferences. With push off, normal registration with an existing secret is skipped. Credential establishment or explicit disable can register with enabled false and drop the FCM token afterward.

**Identity and response.** Read device_id from secure storage, fall back to deviceId in preferences, otherwise generate UUID v4 and mirror it. Reuse older nonempty IDs, including non-UUID formats. The server issues installation_secret. Save a nonempty top-level or nested value securely and reuse it. Null or missing values do not clear it. Successful registration accepts a map under data or at the root, including a 201 response. The client retains the last registered token. It does not validate returned canonical_state or canonical_district against the request. A successful map alone cannot establish correct targeting. A pending location clears only for the applicable selection on subsequent sync.

## 3. Authentication and device ownership

**Login** uses `POST auth/login/`. The device portion is the first guest example without country, plus the optional installation_secret. The form also supplies email and password. The token is optional when unavailable or push is disabled. With a cached token and missing secret the client can await guest credential recovery before login. It does not wait for Firebase to generate a token. An installation-related 403 with a previously supplied secret can trigger one login retry if credentials or token changed.

**Signup** uses `POST auth/register/` with email, password, password_confirm, full_name, preferred_language, theme, device_id, device_name, device_type, optional cached fcm_token and installation_secret. An authenticated result saves access, refresh and session_id (or nested session.id), records the account and starts recovery. Signup without an authenticated result does not establish a session.

**Health and repair** use bearer authentication, X-Device-ID and X-Session-ID when available. The request templates are

```http
GET /api/v1/notifications/device-token/?session_id=<backend-session-uuid>
```

```json
{"data":{"session_id":"<backend-session-uuid>","push_sync_required":false}}
```

`POST notifications/device-token/`

```json
{
  "session_id": "<backend-session-uuid>",
  "fcm_token": "<current-fcm>",
  "installation_secret": "<issued-credential-if-available>"
}
```

Omit the secret key when unavailable. The body does not include device_id or location. A 2xx result with guest is_active false still counts as authenticated registration success. Persist the session/token pair and any newly issued nonempty secret.

1. Startup, authenticated login and signup request recovery. Resume checks are spaced by 15 minutes. Connectivity recovery and the permission flow also trigger checks. The rotation listener routes a new token directly to registration.
2. A true push_sync_required on login or refresh requests a POST after Firebase supplies the token. Otherwise normal recovery checks health. A healthy response skips POST only if the locally synchronized token matches the session and current token. Missing flag in a health response triggers repair. A returned different session is ignored.
3. Missing or malformed local session IDs trigger the shared auth refresh when credentials permit. The client uses `POST auth/token/refresh/` with `{"refresh":"<refresh>","device_id":"<installation-id>"}`. It persists rotated credentials, a returned changed session and any new secret. A changed session or true push_sync_required schedules recovery outside the refresh. An unchanged session with false or absent flag does not trigger an extra check on every refresh.
4. Token acquisition has a four-second recovery timeout and bounded retries. A token rotation takes precedence over an older fetch. Account epochs, session checks, a shared refresh future, coalesced health calls and serialized registration guard against stale results. Logout stops registration and cancels refresh. Another account reuses installation identity with its own session.
5. `POST auth/logout/` uses the authenticated session and `{"refresh":"<refresh>","logout_all_devices":false}` for a single logout. Local logout completes on network failure. Outstanding revocations are retained securely and retried at guest startup and before login.

## 4. Location contract

| API | Current request and interpretation |
|---|---|
| GET locations/search/ | q and limit clamped to 1–50. Read data list. Search alone does not save home. |
| GET locations/nearest/ | lat and lng to six decimals, max_distance_km defaults to 5. Read data map. |
| GET locations/states/ | page_size=100. Read data list. |
| GET locations/districts/ | state and page_size=100. |
| GET locations/subdistricts/ | district, optional state, page_size=100. |
| GET locations/villages/ | subdistrict, optional state and district, page_size=100. |
| GET or PATCH auth/locations/guest/ | Guest profile using the installation header. No bearer in guest mode. This is separate from notification registration. |
| GET or PATCH auth/locations/profile/ | Authenticated home using the account session. Authenticated changes use PATCH here. |

Manual selection sends one of these JSON bodies, according to the chosen level.

```json
{"state_id":"<state-uuid>"}
```
```json
{"district_id":"0c43f4ad-07ca-4d44-bc36-95869c8f4314"}
```
```json
{"subdistrict_id":"<mandal-uuid>"}
```
```json
{"village_id":"<village-uuid>"}
```

The GPS coordinator resolves names using search and hierarchy lookups, asks for confirmation and sends the known IDs together. The picker also supports a nearest-village suggestion and ranked search results. A separate signed-in GPS telemetry call to `POST user/location/` can send lat, lon, state, district, country, location_source, accuracy_meters and available city, subdistrict and village. This existing telemetry field is independent of the proposed registration fields.

PATCH expects HTTP 200 and a map, normally data. The parser reads location_type, location_id and nested state, district, subdistrict and village nodes with id and name_en. Guest confirmation checks requested IDs against the returned hierarchy or corresponding compact selection. A mismatched returned ID fails. The signed-in path tolerates omitted nodes. Manual guest selection can remain locally saved with guestLocationPending when device registration is unavailable. The strict GPS coordinator requires device confirmation for guests before applying the change.

**Login gap.** Startup and sign-in read the authenticated home. Restoration skips an already-valid local location and requires a usable state name and nested state UUID. A compact profile alone cannot restore a missing home. The client does not PATCH the guest district into the account on login. If the account and device differ, the displayed local home and server targeting can diverge. Logout retains device location, including a location selected while signed in. Decide how to handle shared phones before changing this behavior.

**Discussion only. No proposed fields enabled.** PackageInfo can supply app_build_number (currently 26). A future notification_integration_version can be a client constant after agreement. Manual and GPS paths can record location_source, location_confirmed and a UTC location_confirmed_at at an explicit confirmation. These values are not reliably stored today. Leave legacy provenance unknown. Do not infer confirmation from a name, timestamp of registration or hasValidLocation.

## 5. Upgrade from the Play installation

This is the source-defined sequence for a normal in-place update with application data intact. It has not been exercised over the Play-signed build.

1. Restore preferences, including onboarding, language, content filters, theme, saved place names and IDs, prompt history, push switch, local inbox and saved stories. A one-time cleanup clears a city copied from a district, state, mandal or village. It does not clear the district.
2. Reuse installation identity and secure credentials. Attempt migration of an existing plaintext installation secret into secure storage, then remove the plaintext key. A failed secure write is a migration risk because the legacy key is still removed. Missing or unreadable authentication credentials can put the app into guest mode. A valid retained session requires no planned forced login. Revoked or invalid refresh credentials can require sign-in.
3. Restore hasValidLocation from a boolean preference, default false. AppState.setLocation sets it true. No UUID, source or timestamp check determines the flag. Telangana and Hyderabad are initial values when names are absent. Existing names are retained. With false validity, feedPlace and feedCity are empty and ordinary guest registration omits location fields. With true validity, a stale or default name can be sent even when an ID is missing.
4. No general name-to-ID migration runs. Neither the name Hyderabad nor a true flag proves user choice. A valid-looking saved name can prevent account home restoration. Existing users with no saved home continue with broad feeds unless an account home can be restored or a location is chosen.
5. Initialize Firebase, check the current token and recover registration according to sections 2–3. Push opt-out is preserved. Existing server preferences are not reset on startup. The settings screen reads GET notifications/preferences/ and PATCHes changed values only. The displayed master switch also respects the local off state.
6. Existing location prompts use the validity flag, permanent denial, at most two displays and cooldowns of three days after dismissal, seven days after denial and twelve hours since display. This is not a targeted migration prompt. It can skip unverified legacy rows marked valid.

**Proposed migration for review only.** Preserve verified account choices and existing opt-outs. Use an explicit server verification status or new local confirmation record to identify unknown locations. For district-level targeting, request confirmation only for uncertain records, without forcing a district on readers who chose state-only coverage. Support manual selection without GPS, postponement and continued general news. Do not silently backfill an ambiguous Hyderabad match. Decide how confirmed data differs from derived data before a backfill.

## 6. Delivery and open acknowledgements

The isolated public client sends one JSON body at a time to `POST notifications/receipts/`. It has no bearer, session header or authentication refresh interceptor. Redirect following is disabled.

```json
{"receipt_token":"<signed-delivery-value>","event":"received"}
```
```json
{"receipt_token":"<same-signed-delivery-value>","event":"opened"}
```

Expected success body

```json
{"data":{"acknowledged":true}}
```

| Situation | Behavior |
|---|---|
| Foreground | Queue received before the local display and deduplication checks. This measures callback observation, even for a suppressed alert. |
| Background or terminated | When the background isolate runs, initialize Firebase and attempt received. No second local notification is created there. System tray display can bypass the Dart receive callback. |
| Tap | FCM onMessageOpenedApp, getInitialMessage, local notification tap, local cold launch and the in-app pill converge on the tap handler. It schedules opened without blocking navigation, removes the receipt value from the routing map and deduplicates navigation. A tap can be the first observable event. |
| Dismissal | No dismissal event. Never infer an open. |
| Legacy message | Missing, blank or non-string receipt tokens are skipped. No substitute ID is generated. Routing remains available. |
| Offline or temporary failure | Secure per-event storage before sending, with a best-effort send if storage fails. Retry due entries at startup, resume and connectivity restoration. The background isolate does not keep a retry timer alive. |
| Duplicates | Pending events use event type plus a token digest. In-flight suppression is isolate-local. Success deletes the entry, so later redelivery or concurrent isolates can repeat POST. Backend idempotency and opened-first accounting are required. |

The client uses five-second connect, send and receive limits. Successful acknowledgement removes the row. Unexpected 2xx bodies without data.acknowledged true remain pending. Timer retries use 5, 30, 120 and 300 seconds, followed by later flush opportunities. Entries expire on processing after 30 days from local creation, independently of server expiry. Do not treat missing received as definitive delivery failure.

## 7. Android configuration

- Android package `com.varadhi`, compile and target SDK 36. The Google services plugin and matching Android client select project `vaaradhi-8e964`, public project number `730020121705`. This identifies the checked configuration only. Release delivery and the server sender configuration still need device verification.
- POST_NOTIFICATIONS is declared. The feed and Spotlight defer the runtime request until articles load. Android can report denied before the first prompt, so the code allows that first request. It stores hasRequestedNotificationPermission before the delayed request. A process interruption or earlier saved flag can prevent re-prompting. Settings links to Android app settings. Android permission, local push switch and backend preferences are distinct.
- Firebase background registration is attempted before runApp and again during initialization with a registration guard. The top-level background handler is an entry point. The main isolate registers foreground, open, cold-launch and token listeners. Early Firebase initialization has a four-second timeout. A failure before listener setup can leave this run without listeners.
- Manifest default channel `vaaradhi_news` uses high importance. Foreground messages use `vaaradhi_news_quiet` at low importance with sound and vibration disabled, plus a short in-app pill. The app suppresses duplicate foreground entries and ignores blank display content. Android user settings can override channel behavior.
- MainActivity uses singleTop and FLUTTER_NOTIFICATION_CLICK. The app supports varadhi:// and HTTPS links for vaaradhinews.com and www.vaaradhinews.com. The resolver and navigation gate wait for the UI and apply route-specific access rules. Link verification and OEM behavior need real-device checks.
- No battery-optimization exemption request or guaranteed background job was found in this flow. Retry timers cannot guarantee execution when Android suspends the app.

## 8. Storage and persistence

| Store | Keys | Use |
|---|---|---|
| FlutterSecureStorage | device_id, installation_secret | Installation lifetime, retained on logout. |
| SharedPreferences | deviceId | Legacy ID fallback and mirror. |
| FlutterSecureStorage | authToken, refreshToken, session_id | Authenticated session, cleared on logout. |
| FlutterSecureStorage | fcm_token, last_registered_fcm | Current token and last successful registration for installation recovery. Explicit push disable removes the current token. |
| FlutterSecureStorage | push_session, last_synced_fcm_token | Single session/token pair, cleared on logout. |
| FlutterSecureStorage | pending_logout_v1 | Pending server revocations. |
| FlutterSecureStorage | push_ack_ followed by event and token digest | Pending receipt, event, creation time, retry count and due time. |
| SharedPreferences | stateName, district, city, subdistrict, village, country, stateId, districtId, subdistrictId, villageId, latitude, longitude | Device location and available hierarchy. |
| SharedPreferences | hasValidLocation, guestLocationPending, cityCleanedV1 | Location flag, guest registration debt and legacy city cleanup. |
| SharedPreferences | locationPrompted, locationPromptShownCount, locationPromptLastShownAtMs, locationPromptDismissedAtMs, locationPermissionDeniedAtMs, locationPermissionDeniedForever | Prompt history. |
| SharedPreferences | pushNotificationsEnabled, hasRequestedNotificationPermission, opened_notification_ids | Local push choice, permission request history and tap deduplication. |
| Memory only | Registration lock, cached result, retries and last check time | Recomputed after restart. No persistent general push_sync_required flag or exact registration request queue. |
| No dedicated saved keys | location_source, location_confirmed, location_confirmed_at | Cannot reconstruct proof of historical selection. |

## 9. Failures and restart behavior

| Failure | Current behavior |
|---|---|
| 400 | Registration recognizes invalid FCM text or fcm_token detail, reads a current token and retries once only if different and valid locally. Rejected location saves do not commit a new selection. No general automatic correction of invalid location IDs. Invalid receipts are discarded. |
| 401 | The shared client can perform one coordinated refresh. Replay is limited to eligible requests, including health GET and device-token POST. Location and preference PATCHes are not generally replayed. Public receipt requests never refresh. |
| 403 | Credential-required can reload a stored secret. Installation upgrade can first try the previous registered token. Structured DEVICE_TOKEN_CONFLICT can trigger a fresh Firebase token. Active-session or login-required failures stop that attempt. Free-text and structured errors are not fully equivalent. No new device ID is generated to escape a conflict. |
| 404 or 405 | Health GET falls back to device POST for 405 or a 404 without session wording. A session-specific 404 stops the attempt. Other resources have no universal fallback. |
| 409 | No dedicated reconciliation or timed retry for registration conflict. Agree on status and machine-readable code. |
| 429 | Registration and receipts read Retry-After as seconds or HTTP date, otherwise default to one minute. Shared client cooldowns are in memory. Receipt due times are persisted. |
| 500, 502, 503 and timeouts | Registration POST retries network/no-status failures and 500–504. Health GET retries network and 5xx. Bounded schedule of 5, 30, 120 and 300 seconds, guarded by current owner, mode and token. Profile PATCH retries once after 350 ms on selected connection failures or 500/502/503/504. Receipt handling is independent. |

Receipt HTTP failures below 500 except 408 and 429 are terminal. Registration timers and the exact request do not survive restart. The app reconstructs from current state. A pending guest location, stored receipts and pending logout can survive. Failed profile or preference PATCHes have no durable general write queue. Missing Firebase tokens are retried in memory and checked again at startup.

## 10. Source review index

Paths and symbols refer to the reviewed workspace. Line numbers are approximate anchors. No signing files or provider configuration files are included.

| File | Sections |
|---|---|
| lib/main.dart | Lines 94–139, background registration and startup |
| lib/services/notification_service.dart | 47–215 channels, permission switch and local taps. 316–645 startup, receive, recovery, permission and tap dispatch |
| lib/services/api_service.dart | 61–190 login and credential recovery. 194–633 guest and session registration, retry, health and signup. 780 logout. 878–1388 GPS, directory, profile, selection and pending sync. 2944 preferences |
| lib/services/notification_receipts.dart | enqueue, flush, _schedule, _send |
| lib/core/network/dio_client.dart | 45–68 replay eligibility, 133–338 headers and auth, 368–450 refresh and session recovery |
| lib/state/app_state.dart | 124–159 placeholders, 201–316 secure identity, 481–756 load and persist, 997–1024 prompts, 1109–1178 location writes, 1783–1918 logout |
| lib/screens/account_login_screen.dart and lib/screens/account_signup_screen.dart | Session establishment, recovery and home lookup |
| lib/providers/location_provider.dart | detectLocation and apply |
| lib/services/location_permission_coordinator.dart and lib/core/utils/location_detector.dart | GPS permission, detection, confirmation and manual fallback |
| lib/models/location_model.dart and lib/repositories/location_repository.dart | Hierarchy mapping and search |
| lib/screens/notification_settings_screen.dart | Preference snapshot, changed fields and system settings link |
| lib/core/navigation/notification_deep_link_resolver.dart and lib/core/navigation/notification_navigation_gate.dart | Tap resolution and cold-start routing |
| android/app/src/main/AndroidManifest.xml | Lines 13, 32, 53–85 and 104–105, permission, activity, links and default channel |
| test/guest_district_audit_test.dart and test/push_upgrade_test.dart | Isolated request and recovery regression tests |

## 11. Decisions before release

**No missing endpoint has been demonstrated by this review.** The app has routes for the required operations. The following contracts need confirmation or a coordinated change.

1. Keep existing versions working with omitted build, provenance and receipt fields. Accept stable legacy device IDs. Decide which requests will carry a build and integration marker. Do not require them until rollout is coordinated.
2. Confirm whether a profile PATCH with a single district replaces stale lower levels. Define how omitted guest-device fields clear an old village versus preserve a known location. Prefer returning the resolved hierarchy with IDs and display names, and canonical IDs on registration. The client needs to verify the returned mapping before claiming server confirmation.
3. Agree on precedence when guest, device and account homes disagree. Preserve account choices. Define how to mark unknown provenance, state-only selections and confirmation. A blanket Hyderabad migration is unsafe.
4. Validate the health response, refresh session ID, nullable installation secret, ownership conflict codes and cooldown headers. Decide how to recover 409 and session-specific 404. Confirm idempotent receipts, opened-first behavior and the acknowledgement envelope.
5. Client follow-ups include targeted confirmation, legacy ID recovery, shared-device location policy, resilience to early initialization failure and secure migration failure. Keep new fields disabled until support is agreed.

### Evidence and remaining acceptance

**Read-only live verification.** The public district search and Telangana district list agreed on Ranga Reddy. Search did not provide the parent ID. The state list supplied it separately. No authenticated production writes, guest-device POST, receipt POST or backfill were performed for this audit.

**Simulated verification.** Existing logs show 61 focused location/notification tests and 220 broader notification-related regression tests passing in separate, overlapping runs. The clean-storage Flutter test used simulated GPS denial, a manually selected Ranga Reddy fixture, GPS timeout, token rotation and a switch to Vikarabad. It checked that guest requests had no Authorization header or Hyderabad value. No phone was installed during that test. An earlier wider run had two unrelated failures in retired ad-queue tests. Do not count these results as a complete release pass.

**Sanitized simulated guest response, HTTP 201** for the district request in section 2. This is a fixture, not evidence of a production database write.

```json
{"data":{"canonical_state":"aed82347-d058-479e-8a65-3c5ef3e0b09a","canonical_district":"0c43f4ad-07ca-4d44-bc36-95869c8f4314","is_active":true}}
```

**Physical device and Play upgrade pending.** Test a Play-signed in-place update from 25 via a compatible track, plus a clean install. Compare valid, absent and ambiguous legacy locations. Confirm preserved login, push off and topic choices. Test GPS denied, manual and automatic district changes, missing and rotated tokens, two accounts, offline logout and restart. On an approved test installation compare sanitized requests to actual persisted state and district IDs. Verify foreground, background, terminated, tap, dismissal, duplicate and offline events in backend reports. Record version and build separately. Exclude credentials, coordinates, installation identifiers and user data from shared evidence.
