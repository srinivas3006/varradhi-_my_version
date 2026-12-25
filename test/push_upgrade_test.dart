import 'package:flutter/material.dart';
import 'package:vaaradhi/screens/notification_settings_screen.dart';
import 'package:vaaradhi/services/notification_receipts.dart';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'production_reliability_test.dart' show ReleaseMockAdapter;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  final dio = ApiClient.instance.dio;
  final api = ApiService.instance;
  const reply = ReleaseMockAdapter.jsonResponse;
  const session = '11111111-2222-4333-8444-555555555555';

  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    api.stopRegistration();
    app
      ..deviceId = 'phone'
      ..authToken = 'a'
      ..refreshToken = 'ra'
      ..isLoggedIn = true
      ..sessionId = session
      ..installationSecret = 'install'
      ..pushNotificationsEnabled = true
      ..fcmToken = 'current';
  });
  test('upgraded account recovers session from one shared refresh', () async {
    app
      ..sessionId = null
      ..pushNotificationsEnabled = false;
    var calls = 0;
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      calls++;
      expect(r.path, '/api/v1/auth/token/refresh/');
      expect(r.data['refresh'], 'ra');
      expect(r.data['device_id'], 'phone');
      expect(r.data['notification_integration_version'], 2);
      return reply({
        'data': {
          'session_id': session,
          'access': 'fresh',
          'refresh': 'rotated',
          'push_sync_required': false
        }
      }, 200);
    });
    await Future.wait([
      ApiClient.instance.restorePushSession(),
      ApiClient.instance.restorePushSession()
    ]);
    await Future<void>.delayed(Duration.zero);
    expect(calls, 1);
    expect(app.sessionId, session);
    expect(app.refreshToken, 'rotated');
    expect(await app.storedCredential(session: true), session);
  });
  testWidgets('one saved category change leaves other settings untouched',
      (tester) async {
    final writes = <dynamic>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.method == 'PATCH') {
        writes.add(r.data);
      }
      return reply({
        'data': {
          'enabled': true,
          'breaking_news': false,
          'sports': false,
          'content_language': ''
        }
      }, 200);
    });
    await tester
        .pumpWidget(const MaterialApp(home: NotificationSettingsScreen()));
    await tester.pumpAndSettle();
    expect(writes, isEmpty);
    final tile = tester
        .widgetList<SwitchListTile>(find.byType(SwitchListTile))
        .firstWhere((w) => !w.value);
    tile.onChanged!(true);
    await tester.pumpAndSettle();
    expect(writes, [
      {'breaking_news': true}
    ]);
  });
  test('compact location selection replaces previous hierarchy', () async {
    app
      ..isLoggedIn = false
      ..hasValidLocation = true
      ..villageId = 'old-village'
      ..districtId = 'old-district';
    final requests = <RequestOptions>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      requests.add(r);
      if (r.method == 'POST') {
        return reply({
          'data': {'canonical_district': session, 'location_confirmed': true}
        }, 201);
      }
      return reply({
        'data': {'location_type': 'district', 'location_id': session}
      }, 200);
    });
    final result = await api.saveSelectedLocation({'district_id': session});
    expect(result?.pending, false);
    expect(requests.last.data['district_id'], session);
    expect(requests.last.data.containsKey('village_id'), false);
    expect(requests.last.data.containsKey('preferences'), false);
    expect(requests.last.headers.containsKey('Authorization'), false);
  });
  const other = '88888888-2222-4333-8444-555555555555';
  test(
      'same session repairs backend loss, skips healthy post and handles rotation',
      () async {
    var missing = false;
    var gets = 0;
    final posted = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      expect(r.headers['Authorization'], 'Bearer a');
      expect(r.path, '/api/v1/notifications/device-token/');
      if (r.method == 'GET') {
        gets++;
        expect(r.queryParameters, {'session_id': session});
        return reply({
          'data': {'session_id': session, 'push_sync_required': missing}
        }, 200);
      }
      expect(r.data['installation_secret'], 'install');
      expect(r.data['session_id'], session);
      posted.add(r.data['fcm_token']);
      return reply({
        'data': {'is_active': false, 'installation_secret': null}
      }, 200);
    });
    await Future.wait([
      api.checkPushRegistration('current'),
      api.checkPushRegistration('current')
    ]);
    expect(gets, 1);
    await api.checkPushRegistration('current');
    expect(posted, ['current']);
    missing = true;
    await api.checkPushRegistration('current');
    missing = false;
    app.fcmToken = 'rotated';
    await api.checkPushRegistration('rotated');
    expect(posted, ['current', 'current', 'rotated']);
    await api.checkPushRegistration('rotated', requiredByServer: true);
    expect(posted.length, 4);
    expect(await app.syncedPushToken(session), 'rotated');
    expect(await app.syncedPushToken(other), isNull);
    expect(app.installationSecret, 'install');
  });
  test('late response cannot replace a new session credential', () async {
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      app.sessionId = other;
      return reply({
        'data': {'installation_secret': 'stale'}
      }, 200);
    });
    await api.checkPushRegistration('current', requiredByServer: true);
    expect(app.installationSecret, 'install');
    expect(await app.syncedPushToken(other), isNull);
  });
  test('login without Firebase continues with stable device identity',
      () async {
    app
      ..isLoggedIn = false
      ..fcmToken = null
      ..installationSecret = null;
    final paths = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      paths.add(r.path);
      expect(r.data['device_id'], 'phone');
      expect(r.data.containsKey('fcm_token'), false);
      return reply({
        'data': {'push_sync_required': true}
      }, 200);
    });
    await api.login('reader@example.org', 'test');
    expect(paths, ['/api/v1/auth/login/']);
  });
  test(
      'public acknowledgements skip legacy, discard invalid and retry transient',
      () async {
    const storage = FlutterSecureStorage();
    final requests = <RequestOptions>[];
    final client = Dio(BaseOptions(baseUrl: 'https://example.invalid'));
    client.httpClientAdapter = ReleaseMockAdapter((r) async {
      requests.add(r);
      if (requests.length == 1) return reply({}, 503);
      if (requests.length == 2) return reply({}, 400);
      return reply({
        'data': {'acknowledged': true}
      }, 200);
    });
    final receipts = NotificationReceipts(client: client, background: true);
    await receipts.enqueue(null, 'received');
    await receipts.enqueue(' ', 'opened');
    await receipts.enqueue('signed', 'received');
    await receipts.enqueue('invalid', 'opened');
    await receipts.flush();
    expect(requests.length, 2);
    final pending = (await storage.readAll())
        .entries
        .where((e) => e.key.startsWith('push_ack_'))
        .single;
    expect(pending.key, isNot(contains('signed')));
    await storage.write(
        key: pending.key,
        value: pending.value.replaceFirst(RegExp(r'"due":[0-9]+'), '"due":0'));
    await NotificationReceipts(client: client, background: true).flush();
    await receipts.enqueue('signed', 'opened');
    expect(requests.map((r) => r.data['event']),
        ['received', 'opened', 'received', 'opened']);
    for (final r in requests) {
      expect(r.path, '/api/v1/notifications/receipts/');
      expect(r.headers.containsKey('Authorization'), false);
      expect(r.data.keys, unorderedEquals(['receipt_token', 'event']));
    }
    expect(
        (await storage.readAll()).keys.where((k) => k.startsWith('push_ack_')),
        isEmpty);
  });
}
