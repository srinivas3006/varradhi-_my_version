import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/notification_settings_screen.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/services/notification_service.dart';
import 'package:vaaradhi/state/app_state.dart';

class _Adapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];
  Completer<void>? holdFirstPreferencesRequest;
  Completer<void>? firstPreferencesRequestStarted;
  int _preferencesRequestCount = 0;
  int? failPreferenceRequest;
  int guestFailures = 0;
  int logoutStatus = 200;
  Completer<void>? holdGuest;
  Completer<void>? guestStarted;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancel) async {
    requests.add(options);
    void expectNoDeliveryLimits(dynamic data) {
      if (data is Map) {
        expect(data.keys, isNot(contains('max_per_hour')));
        expect(data.keys, isNot(contains('max_per_day')));
        for (final value in data.values) {
          expectNoDeliveryLimits(value);
        }
      } else if (data is List) {
        for (final value in data) {
          expectNoDeliveryLimits(value);
        }
      }
    }

    var status = 200;
    if (options.path.startsWith('/api/v1/notifications/')) {
      expectNoDeliveryLimits(options.data);
    }
    if (options.path.endsWith('/guest-device/')) {
      if (guestStarted?.isCompleted == false) guestStarted!.complete();
      if (holdGuest != null) await holdGuest!.future;
      if (guestFailures > 0) {
        guestFailures--;
        status = 503;
      }
    }
    if (options.path.endsWith('/auth/logout/')) status = logoutStatus;
    if (options.path == '/api/v1/notifications/preferences/' &&
        options.method == 'PATCH') {
      final request = ++_preferencesRequestCount;
      if (request == 1 && holdFirstPreferencesRequest != null) {
        firstPreferencesRequestStarted?.complete();
        await holdFirstPreferencesRequest!.future;
      }
      if (request == failPreferenceRequest) {
        status = 400;
      }
    }
    return ResponseBody.fromString(
      jsonEncode({
        'data': {'installation_secret': 'secret'},
        'errors': null,
      }),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _Adapter adapter;
  late HttpClientAdapter previous;
  late int drops;
  final state = AppState.instance;

  setUp(() {
    PackageInfo.setMockInitialValues(
      appName: 'Vaaradhi',
      packageName: 'com.varadhi',
      version: '9.8.7',
      buildNumber: '65',
      buildSignature: '',
    );
    ApiService.instance.invalidateNotificationRegistration();
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    previous = ApiClient.instance.dio.httpClientAdapter;
    adapter = _Adapter();
    ApiClient.instance.dio.httpClientAdapter = adapter;
    drops = 0;
    ApiService.fcmTokenDropper = () async => drops++;
    state
      ..pendingGuestPushEnabled = null
      ..pendingGuestPushLanguage = null
      ..notificationTokenNeedsRemoval = false
      ..sessionId = null
      ..userId = null
      ..refreshToken = null
      ..hasValidLocation = false;
    state.isLoggedIn = false;
    state.fcmToken = 'old-token';
    state.deviceId = 'device-1';
    state.pushNotificationsEnabled = false;
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = previous;
    ApiService.fcmTokenDropper = null;
    state.isLoggedIn = false;
    state.authToken = null;
    state.pushNotificationsEnabled = true;
    state.fcmToken = null;
    state.installationSecret = null;
  });

  Iterable<RequestOptions> tokenCalls() => adapter.requests.where((r) =>
      r.path.contains('/guest-device/') || r.path.contains('/device-token/'));

  test('logged-in push preference updates are sent in toggle order', () async {
    state
      ..isLoggedIn = true
      ..authToken = 'access-token'
      ..pushNotificationsEnabled = true;
    adapter.holdFirstPreferencesRequest = Completer<void>();
    adapter.firstPreferencesRequestStarted = Completer<void>();

    final turnOff = NotificationService.instance.setPushEnabled(false);
    await adapter.firstPreferencesRequestStarted!.future;
    final turnOn = NotificationService.instance.setPushEnabled(true);
    await Future<void>.delayed(Duration.zero);

    Iterable<RequestOptions> preferenceCalls() => adapter.requests.where((r) =>
        r.path == '/api/v1/notifications/preferences/' && r.method == 'PATCH');
    expect(preferenceCalls().length, 1,
        reason: 'the next update must wait for the in-flight PATCH');

    adapter.holdFirstPreferencesRequest!.complete();
    await Future.wait([turnOff, turnOn]);

    final values = preferenceCalls()
        .map((request) => (request.data as Map)['enabled'])
        .toList();
    expect(values, [false, true]);
  });

  group('notifications off', () {
    test('no token is registered', () async {
      state.installationSecret = 'secret';
      await ApiService.instance.updateFcmToken('new-token');
      await ApiService.instance.registerGuestDevice(fcmToken: 'new-token');
      await ApiService.instance.handoffDeviceToken(fcmToken: 'new-token');
      expect(tokenCalls(), isEmpty);
    });

    test('a phone with no credential still gets one, then loses the token',
        () async {
      state.installationSecret = null;
      await ApiService.instance.registerGuestDevice(fcmToken: 'tmp-token');
      final call = tokenCalls().single;
      expect((call.data as Map)['preferences']['enabled'], isFalse);
      expect(state.installationSecret, 'secret');
      expect(drops, 1, reason: 'the token used to register must not stay');
    });

    test('login recovery can register, and the token does not stay', () async {
      state.installationSecret = 'lost';
      await ApiService.instance.recoverInstallation('tmp-token');
      expect(tokenCalls(), isNotEmpty);
      expect(drops, greaterThan(0));
    });

    test('a guest turning off tells the backend, then loses the token',
        () async {
      state
        ..pushNotificationsEnabled = true
        ..installationSecret = 'secret'
        ..fcmToken = 'old-token';
      await NotificationService.instance.setPushEnabled(false);
      final call = tokenCalls().single;
      expect((call.data as Map)['fcm_token'], 'old-token');
      expect((call.data as Map)['preferences']['enabled'], isFalse);
      expect(drops, greaterThan(0));
      expect(state.fcmToken, isNull);
    });

    test('dropping forgets the token on this phone', () async {
      await ApiService.instance.dropFcmToken();
      expect(state.fcmToken, isNull);
      expect(drops, 1);
    });

    test('the switch stays off after a restart', () async {
      await NotificationService.instance.setPushEnabled(false);
      await Future<void>.delayed(Duration.zero);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getBool('pushNotificationsEnabled'), isFalse);
      expect(state.pushNotificationsEnabled, isFalse);
    });
  });

  test('guest startup uses installed metadata and leaves preferences alone',
      () async {
    state.pushNotificationsEnabled = true;
    state.installationSecret = 'secret';
    await ApiService.instance.registerGuestDevice(fcmToken: 'token');
    final payload = tokenCalls().single.data as Map;
    expect(payload, {
      'device_id': 'device-1',
      'device_name': 'Mobile Device',
      'device_type': 'android',
      'app_version': '9.8.7',
      'fcm_token': 'token',
      'installation_secret': 'secret',
    });
    expect(drops, 0);
  });

  test('a metadata failure never sends a fabricated version', () async {
    PackageInfo.setMockInitialValues(
      appName: 'Vaaradhi',
      packageName: '',
      version: '',
      buildNumber: '',
      buildSignature: '',
    );
    state.pushNotificationsEnabled = true;
    await ApiService.instance.registerGuestDevice();
    expect(tokenCalls(), isEmpty);
    expect(state.deviceId, 'device-1');
  });

  test('concurrent startup requests deduplicate after secret is returned',
      () async {
    state.pushNotificationsEnabled = true;
    state.installationSecret = null;
    adapter.guestStarted = Completer<void>();
    adapter.holdGuest = Completer<void>();
    final first = ApiService.instance.registerGuestDevice();
    await adapter.guestStarted!.future;
    final second = ApiService.instance.registerGuestDevice();
    expect(tokenCalls().length, 1);
    adapter.holdGuest!.complete();
    await Future.wait([first, second]);
    expect(tokenCalls().length, 1);
    expect(state.installationSecret, 'secret');
  });

  test('refresh serializes behind startup and retries the latest token',
      () async {
    state.pushNotificationsEnabled = true;
    state.installationSecret = 'secret';
    adapter.guestFailures = 1;
    adapter.guestStarted = Completer<void>();
    adapter.holdGuest = Completer<void>();
    final startup = ApiService.instance.registerGuestDevice();
    await adapter.guestStarted!.future;
    final refresh = ApiService.instance.updateFcmToken('new-token');
    final retry = ApiService.instance.updateFcmToken('new-token');
    expect(tokenCalls().length, 1);
    adapter.holdGuest!.complete();
    await Future.wait([startup, refresh, retry]);
    expect(tokenCalls().map((call) => (call.data as Map)['fcm_token']),
        ['old-token', 'new-token']);
    await ApiService.instance.updateFcmToken('new-token');
    expect(tokenCalls().length, 2);
  });

  test('new account cannot register with an old session UUID', () async {
    const previous = '550e8400-e29b-41d4-a716-446655440001';
    const current = '550e8400-e29b-41d4-a716-446655440002';
    state
      ..isLoggedIn = true
      ..sessionId = previous
      ..userId = 'one'
      ..authToken = 'first'
      ..refreshToken = 'first-refresh'
      ..pushNotificationsEnabled = true;
    await ApiService.instance.updateFcmToken('device-token');
    await state.logout();
    state
      ..isLoggedIn = true
      ..sessionId = current
      ..userId = 'two'
      ..authToken = 'second';
    await ApiService.instance
        .handoffDeviceToken(sessionId: previous, fcmToken: 'device-token');
    await ApiService.instance.updateFcmToken('device-token');
    final requests = adapter.requests
        .where((r) => r.path.endsWith('/device-token/'))
        .toList();
    expect(requests.map((r) => r.data['session_id']), [previous, current]);
    expect(requests.map((r) => r.headers['Authorization']),
        ['Bearer first', 'Bearer second']);
  });

  test('authenticated handoff is scoped and only sends contract fields',
      () async {
    state
      ..isLoggedIn = true
      ..userId = 'account'
      ..authToken = 'access'
      ..sessionId = '550e8400-e29b-41d4-a716-446655440001'
      ..installationSecret = 'secret'
      ..pushNotificationsEnabled = true;
    await Future.wait([
      ApiService.instance.updateFcmToken('new-token'),
      ApiService.instance.updateFcmToken('new-token'),
    ]);
    final request = tokenCalls().single;
    expect(request.path, '/api/v1/notifications/device-token/');
    expect(request.data, {
      'session_id': '550e8400-e29b-41d4-a716-446655440001',
      'fcm_token': 'new-token',
      'installation_secret': 'secret',
    });
  });

  test('logout sends the previous bearer and refresh before guest mode',
      () async {
    state
      ..isLoggedIn = true
      ..authToken = 'first-access'
      ..refreshToken = 'first-refresh'
      ..sessionId = 'old-session';
    await state.logoutAllDevices();
    final request =
        adapter.requests.firstWhere((r) => r.path.endsWith('/logout/'));
    expect(request.headers['Authorization'], 'Bearer first-access');
    expect(
        request.data, {'refresh': 'first-refresh', 'logout_all_devices': true});
    expect(state.sessionId, isNull);
    expect(state.authToken, isNull);
    expect(state.refreshToken, isNull);
  });

  test('failed revocation is retried without another session bearer', () async {
    state
      ..isLoggedIn = true
      ..authToken = 'previous-access'
      ..refreshToken = 'previous-refresh'
      ..sessionId = 'old-session';
    adapter.logoutStatus = 503;
    await state.logout();
    adapter.logoutStatus = 200;
    await state.retryPendingRevocations();
    await state.retryPendingRevocations();
    final calls =
        adapter.requests.where((r) => r.path.endsWith('/logout/')).toList();
    expect(calls, hasLength(2));
    expect(calls.last.headers['Authorization'], isNull);
    expect(calls.last.data['refresh'], 'previous-refresh');
  });

  test('logout revokes the session before registering the same installation',
      () async {
    state
      ..isLoggedIn = true
      ..authToken = 'access'
      ..refreshToken = 'refresh'
      ..sessionId = 'session'
      ..installationSecret = 'secret'
      ..pushNotificationsEnabled = true;
    await state.logout();
    // Queue behind the automatic guest transition.
    await ApiService.instance.registerGuestDevice();
    expect(adapter.requests.map((r) => r.path),
        ['/api/v1/auth/logout/', '/api/v1/notifications/guest-device/']);
    final request = tokenCalls().single;
    expect(request.headers.containsKey('Authorization'), isFalse);
    expect(request.headers.containsKey('X-Session-ID'), isFalse);
    expect(request.data, containsPair('device_id', 'device-1'));
    expect(request.data, containsPair('installation_secret', 'secret'));
    expect(request.data, isNot(contains('preferences')));
    expect(drops, 0);
  });

  test('failed revocation discards the account FCM token', () async {
    state
      ..isLoggedIn = true
      ..authToken = 'access'
      ..refreshToken = 'refresh'
      ..sessionId = 'session'
      ..installationSecret = 'secret'
      ..pushNotificationsEnabled = true;
    adapter.logoutStatus = 503;
    final removed = Completer<void>();
    ApiService.fcmTokenDropper = () async {
      drops++;
      removed.complete();
    };
    await state.logout();
    await removed.future;
    expect(state.isLoggedIn, isFalse);
    expect(state.deviceId, 'device-1');
    expect(state.installationSecret, 'secret');
    expect(state.fcmToken, isNull);
    expect(tokenCalls(), isEmpty);
    expect(drops, 1);
  });

  test('partial PATCH strips legacy replay fields and preserves explicit null',
      () async {
    state
      ..isLoggedIn = true
      ..authToken = 'access';
    final api = ApiService.instance;
    expect(
        await api.updateNotificationPreferences({
          'sports': false,
          'max_per_hour': 150,
          'max_per_day': null,
          'maxPerHour': 5,
          'response_metadata': {'max_per_day': 25},
        }),
        isTrue);
    expect(await api.updateNotificationPreferences({'snoozed_until': null}),
        isTrue);
    expect(await api.updateNotificationPreferences({'max_per_day': 0}), isTrue);
    expect(adapter.requests.map((r) => r.data), [
      {'sports': false},
      {'snoozed_until': null},
    ]);
  });

  test('the shared transport strips limits from nested legacy bodies',
      () async {
    await ApiClient.instance.dio
        .post('/api/v1/notifications/guest-device/', data: {
      'preferences': {
        'enabled': false,
        'max_per_hour': 5,
        'max_per_day': null,
      },
    });
    expect(tokenCalls().single.data, {
      'preferences': {'enabled': false},
    });
  });

  test('legacy storage migration preserves opt-out, categories and schedule',
      () async {
    FlutterSecureStorage.setMockInitialValues({'device_id': 'stable-device'});
    SharedPreferences.setMockInitialValues({
      'notification_preferences_v1': jsonEncode({
        'data': {
          'enabled': false,
          'ugc': true,
          'content_language': 'en',
          'quiet_hours_start': '21:00:00',
          'quiet_hours_end': '07:00:00',
          'snoozed_until': '2027-01-01T00:00:00Z',
          'max_per_hour': 5,
          'max_per_day': 25,
        },
      }),
      'pending_notification_preferences': [
        '{"preferences":{"enabled":false,"max_per_hour":0,"maxPerDay":25}}',
      ],
      'pushNotificationsEnabled': false,
      'district': 'Vikarabad',
      'max_per_hour': 5,
    });
    await state.init();
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString('notification_preferences_v1')!;
    expect(jsonDecode(raw), {
      'data': {
        'enabled': false,
        'ugc': true,
        'content_language': 'en',
        'quiet_hours_start': '21:00:00',
        'quiet_hours_end': '07:00:00',
        'snoozed_until': '2027-01-01T00:00:00Z',
      },
    });
    expect(prefs.getStringList('pending_notification_preferences'),
        ['{"preferences":{"enabled":false}}']);
    expect(prefs.containsKey('max_per_hour'), isFalse);
    expect(prefs.getString('district'), 'Vikarabad');
    expect(state.pushNotificationsEnabled, isFalse);
    expect(state.deviceId, 'stable-device');
    await state.init();
    expect(prefs.getString('notification_preferences_v1'), raw);
  });

  testWidgets('a failed rapid toggle restores the latest confirmed value',
      (tester) async {
    state
      ..isLoggedIn = true
      ..authToken = 'access'
      ..pushNotificationsEnabled = true;
    adapter.holdFirstPreferencesRequest = Completer<void>();
    adapter.firstPreferencesRequestStarted = Completer<void>();
    adapter.failPreferenceRequest = 2;
    tester.view.physicalSize = const Size(900, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester
        .pumpWidget(const MaterialApp(home: NotificationSettingsScreen()));
    await tester.pumpAndSettle();
    final sports = find.widgetWithText(SwitchListTile, 'క్రీడలు');
    expect(tester.widget<SwitchListTile>(sports).value, isTrue);

    Future<void> pumpUntil(bool Function() condition) async {
      for (var tick = 0; tick < 100 && !condition(); tick++) {
        await tester.pump(const Duration(milliseconds: 16));
        await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 10)));
      }
      expect(condition(), isTrue);
    }

    await tester.tap(sports);
    await pumpUntil(() => adapter.firstPreferencesRequestStarted!.isCompleted);
    await tester.pumpAndSettle();
    expect(tester.widget<SwitchListTile>(sports).value, isFalse);
    await tester.tap(sports);
    await tester.pumpAndSettle();
    expect(tester.widget<SwitchListTile>(sports).value, isTrue);

    final patches = adapter.requests.where((r) => r.method == 'PATCH');
    expect(patches.map((r) => r.data), [
      {'sports': false}
    ]);
    adapter.holdFirstPreferencesRequest!.complete();
    await pumpUntil(() =>
        patches.length == 2 && !tester.widget<SwitchListTile>(sports).value);
    await tester.pumpAndSettle();
    expect(patches.map((r) => r.data), [
      {'sports': false},
      {'sports': true}
    ]);
    expect(tester.widget<SwitchListTile>(sports).value, isFalse);
  });

  test('saving settings does not send delivery limits', () {
    final src = File('lib/screens/notification_settings_screen.dart')
        .readAsStringSync();
    expect(src, isNot(contains("'max_per_hour':")));
    expect(src, isNot(contains("'max_per_day':")));
  });

  group('every way in respects the switch', () {
    final src = File('lib/services/notification_service.dart')
        .readAsStringSync()
        .replaceAll('\r\n', '\n');

    test('Profile bell and the settings switch act on the token', () {
      final profile = File('lib/screens/profile_tab.dart').readAsStringSync();
      expect(profile, contains('.setPushEnabled('));
      expect(profile, isNot(contains('state.togglePushNotifications(')));
      final settings = File('lib/screens/notification_settings_screen.dart')
          .readAsStringSync();
      expect(settings,
          contains('.setPushEnabled(value as bool, syncAccount: false)'));
    });

    test('off removes the token; a push on its way is dropped', () {
      final apply = src.substring(src.indexOf('Future<void> _applyPushSetting'),
          src.indexOf('/// Creates the channel'));
      expect(apply, contains('setAutoInitEnabled(enabled)'));
      expect(apply, contains('dropFcmToken()'));
      final onMessage = src.substring(
          src.indexOf('FirebaseMessaging.onMessage.listen'),
          src.indexOf('final data = message.data;',
              src.indexOf('FirebaseMessaging.onMessage.listen')));
      expect(onMessage, contains('pushNotificationsEnabled) return'));
    });

    test('startup, token refresh and the permission step get no new token', () {
      expect(
          src,
          contains('if (!AppState.instance.pushNotificationsEnabled) {\n'
              '        unawaited(_applyPushSetting());'));
      final refresh = src.substring(src.indexOf('onTokenRefresh.listen'));
      expect(refresh.substring(0, 120), contains('pushNotificationsEnabled'));
      final permission = src.substring(
          src.indexOf('requestPermissionAfterArticlesLoaded() async'));
      expect(
          permission.substring(0, 120), contains('pushNotificationsEnabled'));
    });
  });
}
