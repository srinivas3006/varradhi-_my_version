# Polls QA handover for Vaaradhi 1.8.6 (29)

The QA build targets https://api.vaaradhinews.com. Four-face ad requests are enabled only in Spotlight. General managed delivery is off.

The local Flutter run passed 132 tests across nine suites with one managed-slot test skipped. Fixtures exercise the seven coverage values, option ordering and results, legacy and UUID voting, account transitions, guest headers, pagination beyond 20, stale response rejection, draft recovery and the feed. These checks cannot establish real region membership or server vote totals.

## Phone acceptance still required

Use reviewed test mappings and designated test polls. Record each result with device model, Android version, build, timestamp with UTC offset, poll ID, coverage, HTTP status and visible outcome. Omit personal information, headers, tokens and installation credentials.

1. Start as a guest with notifications off. Confirm global polls are available without a saved location. Test a missing credential and a rejected credential on prepared test installations. Check that recovery preserves the installation ID.
2. Save a location and wait for confirmation. Check State, District, Mandal and Village with matching and nonmatching readers. Verify a mandal-only reader cannot see village polls. Check invalid hierarchies show global only.
3. Compare reviewed mapped and unmapped localities for Municipality/Town and Assembly. Confirm city text alone grants neither. Check labels for raw IDs.
4. Change location without restarting, then log in, switch accounts and log out. Confirm stale results disappear. Test an empty list and a reader eligible for more than 20 polls.
5. Open a shared regional link as eligible and ineligible readers. Check unavailable, expired and closed states. Vote on a third option, double tap, refresh and compare the highlighted choice and total with detail. Repeat with a legacy poll. Ask the test administrator to reset a designated test poll and verify refresh unlocks voting.
6. Interrupt connectivity during a vote. Restore it and confirm detail is checked before any second POST. Check duplicate, invalid option and throttling responses using controlled fixtures. Confirm the UI honors Retry-After.

No live campaign or backend configuration changes are required for the local checks.
