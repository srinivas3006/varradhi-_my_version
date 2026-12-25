# Vaaradhi notification location audit

21 December 2026 · Android 1.8.7 (26)

## Scope and evidence

The current Flutter source includes the notification upgrade. The earlier Fast Share test APK predates that change. Its ARM64 application library contains the guest and authenticated registration paths but lacks the receipt path and push_sync_required marker. The version number alone cannot distinguish these builds. No Play Store binary was tested.

The only live requests were public directory reads. The [district search](https://api.vaaradhinews.com/api/v1/locations/search/?q=Ranga%20Reddy&limit=10) and [Telangana district list](https://api.vaaradhinews.com/api/v1/locations/districts/?state=Telangana&page_size=100) agreed on Ranga Reddy. Search returned the state name without a state ID. The [state list](https://api.vaaradhinews.com/api/v1/locations/states/?page_size=100) supplied Telangana’s ID for the test fixture.

No Android phone, configured emulator or installed system image was available. The test started with empty Flutter preferences and secure storage. It used the app’s location provider and registration client with synthetic Firebase tokens and simulated profile and registration responses. No production installation was created.

## Findings by audit question

| # | Finding in the current source |
|---|---|
| 1 | AppState initializes the state and district to Telangana and Hyderabad. The guest request omits these placeholders while hasValidLocation is false. An older record already marked valid can still send a saved Hyderabad name without IDs. |
| 2 | Denying GPS records permission status. With no saved selection, the guest payload omits district, state, city and their IDs. A prior valid choice remains usable. |
| 3 | A usable GPS fix can still yield a mapped suggestion. When detection fails without a match, no district is substituted. The reader can select manually. |
| 4 | The app sends nonempty IDs available from the selected profile. A compact district-only profile can supply district_id alone. State ID availability depends on the hierarchy returned. Older name-only preferences do not automatically acquire IDs. |
| 5 | Confirming a guest district updates the guest profile, then posts the location to the notification guest-device endpoint. A missing token or failed registration leaves a pending update. Search alone does not change the home district. |
| 6 | Login reads the authenticated home and can restore it when no valid local selection exists. It does not automatically PATCH the guest selection into an account. A signed-in selection updates the authenticated profile. Logout attempts guest registration with the retained installation and local location. |
| 7 | Startup, sign-in, Firebase token rotation and recovery trigger registration checks or synchronization when enabled. Authentication refresh schedules recovery for a changed session or push_sync_required. Delivery still depends on Firebase availability, permissions and backend eligibility. |
| 8 | The updated source posts received when Flutter observes delivery and opened on a notification tap. Legacy messages without a receipt token are skipped. Android may display a background notification without invoking Flutter until the tap. |

## Ranga Reddy test evidence

The following registration request is an allowlisted extract captured at the Flutter HTTP adapter. The 201 response is a fixture. It cannot establish how production stored the district.

**POST /api/v1/notifications/guest-device/**

```json
{
  "device_type": "android",
  "app_version": "1.8.7",
  "state": "Telangana",
  "district": "Ranga Reddy",
  "state_id": "aed82347-d058-479e-8a65-3c5ef3e0b09a",
  "district_id": "0c43f4ad-07ca-4d44-bc36-95869c8f4314",
  "country": "India"
}
```

**Simulated HTTP 201 response**

```json
{
  "data": {
    "canonical_state": "aed82347-d058-479e-8a65-3c5ef3e0b09a",
    "canonical_district": "0c43f4ad-07ca-4d44-bc36-95869c8f4314",
    "is_active": true
  }
}
```

The first registration after denying GPS had no state, district or city. Manual selection sent both IDs above. A subsequent GPS timeout preserved the district. Token rotation retained Ranga Reddy. Selecting Vikarabad replaced it. The test checked all four guest requests for absence of Hyderabad and Authorization. All 61 focused tests passed. Static analysis of the new test passed.

## Before backfilling production records

The reported 537 Hyderabad matches do not establish that those readers chose Hyderabad. Separate records with an explicit selection or confirmed GPS match from legacy name-only rows. Avoid assigning district-specific notifications from an ambiguous placeholder alone.

For production confirmation, use an isolated test phone with a fresh build containing the notification changes. Deny location access, select Ranga Reddy manually, then verify the actual guest registration response and stored canonical district against the public ID above. Check the authenticated profile after login and the guest installation after logout. Record received and opened for a test notification. Share only the location fields and HTTP status, excluding identifiers for the installation or reader, credentials and headers.
