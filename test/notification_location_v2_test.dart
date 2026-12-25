import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/news_home.dart';
import 'package:vaaradhi/models/location_model.dart';
import 'package:vaaradhi/services/location_confirmation_service.dart';
import 'package:vaaradhi/services/app_build_metadata.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/providers/location_provider.dart';
import 'package:vaaradhi/repositories/location_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'polls_backend_contract_test.dart' show Adapter, reply;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const guest = NewsHome({
    'state': 'Telangana',
    'district': 'Hyderabad',
    'district_id': 'h',
    'confirmed': true,
    'source': 'manual'
  });
  const account = NewsHome({
    'state': 'Telangana',
    'district': 'Vikarabad',
    'district_id': 'v',
    'confirmed': true,
    'source': 'manual'
  });
  const legacy = NewsHome({'state': 'Telangana', 'district': 'Hyderabad'});
  const stateOnly =
      NewsHome({'state': 'Telangana', 'state_id': 's', 'confirmed': true});
  final app = AppState.instance;
  final api = ApiService.instance;
  final dio = ApiClient.instance.dio;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    PackageInfo.setMockInitialValues(
        appName: 'Test',
        packageName: 'com.varadhi',
        version: '2.4.6',
        buildNumber: '39',
        buildSignature: '');
    api.stopRegistration();
    app
      ..deviceId = 'test'
      ..installationSecret = 'fixture'
      ..isLoggedIn = false
      ..authToken = null
      ..userId = null
      ..sessionId = null
      ..accountHome = null
      ..hasValidLocation = false
      ..revocationPending = false
      ..guestLocationPending = false
      ..pushNotificationsEnabled = true
      ..fcmToken = 'fake';
    final previous = dio.httpClientAdapter;
    addTearDown(() {
      dio.httpClientAdapter = previous;
      api.stopRegistration();
    });
  });
  test('healthy session on previous build reports real metadata once',
      () async {
    const session = '11111111-2222-4333-8444-555555555555';
    app
      ..isLoggedIn = true
      ..sessionId = session
      ..authToken = 'test-access';
    await app.rememberPushSession(session, 'fake');
    final adapter = Adapter((r) {
      if (r.path.endsWith('profile/')) return reply({'data': {}});
      if (r.method == 'GET') {
        return reply({
          'data': {
            'session_id': session,
            'app_build_number': 1,
            'push_sync_required': false
          }
        });
      }
      return reply({
        'data': {'is_active': false}
      });
    });
    dio.httpClientAdapter = adapter;
    await api.checkPushRegistration('fake');
    final body = adapter.requests.singleWhere((r) => r.method == 'POST').data;
    expect(body['app_build_number'], 39);
    expect(body['notification_integration_version'], 2);
    expect(body['app_version'], '2.4.6');
    await Future<void>.delayed(Duration.zero);
  });
  test(
      'directory follows same-origin pages and rejects an external continuation',
      () async {
    final adapter = Adapter((r) {
      final second = r.uri.queryParameters['page'] == '2';
      return reply({
        'data': [
          {'id': second ? 'second' : 'first'}
        ],
        'meta': {
          'next': second
              ? 'https://invalid.example/api/v1/locations/states/'
              : '?page=2'
        }
      });
    });
    dio.httpClientAdapter = adapter;
    final rows = await api.getStates();
    expect(rows.map((r) => r['id']), ['first', 'second']);
    expect(adapter.requests.length, 2);
  });
  test('only user confirmation can promote a legacy name', () {
    expect(decideHome(null, legacy), HomeDecision.confirm);
    expect(decideHome(account, guest), HomeDecision.choose);
    expect(decideHome(account, const NewsHome()), HomeDecision.restore);
    expect(decideHome(account, account), HomeDecision.restore);
    expect(decideHome(stateOnly, guest), HomeDecision.restore);
    expect(decideHome(const NewsHome(), guest), HomeDecision.confirm);
    expect(decideHome(const NewsHome(), const NewsHome()), HomeDecision.select);
  });
  test('only verified acknowledgements for the requested scope clear pending',
      () {
    final req = {'district_id': 'v'};
    final ok = {'canonical_district': 'v', 'location_confirmed': true};
    expect(matchesGuestConfirmation(201, req, ok), true);
    expect(matchesGuestConfirmation(200, req, ok), false);
    expect(
        matchesGuestConfirmation(
            201, req, {...ok, 'canonical_village': 'stale'}),
        false);
    expect(
        matchesGuestConfirmation(
            201, req, {...ok, 'location_confirmed': false}),
        false);
    expect(
        matchesGuestConfirmation(201, req, {...ok, 'canonical_district': 'h'}),
        false);
    expect(
        matchesGuestConfirmation(
            201, {'state_id': 's'}, {...ok, 'canonical_state': 's'}),
        false);
  });
  test(
      'pending survives wrong canonical response, then clears on correct retry',
      () async {
    app.useHome(const NewsHome({...accountFields, 'pending': true}));
    var district = 'h';
    dio.httpClientAdapter = Adapter((r) => reply({
          'data': {'canonical_district': district, 'location_confirmed': true}
        }, status: 201));
    await api.registerGuestDevice();
    expect(app.guestLocationPending, true);
    district = 'v';
    await api.registerGuestDevice();
    expect(app.guestLocationPending, false);
  });
  test('guest without credential or token retains GPS choice for registration',
      () async {
    app
      ..installationSecret = null
      ..fcmToken = null;
    final provider = LocationProvider(repository: LocationRepository());
    addTearDown(provider.dispose);
    final adapter = Adapter((r) => reply({
          'data': {
            'canonical_district': 'v',
            'location_confirmed': true,
            'installation_secret': 'issued'
          }
        }, status: 201));
    dio.httpClientAdapter = adapter;
    expect(
        await provider.apply(
            const LocationSearchResult(
                id: 'v',
                type: LocationLevel.district,
                nameEn: 'Vikarabad',
                state: 'Telangana'),
            source: 'gps'),
        true);
    expect(adapter.requests, isEmpty);
    expect(app.guestLocationPending, true);
    app.fcmToken = 'now-ready';
    await api.updateFcmToken('now-ready');
    final request = adapter.requests.single;
    expect(request.data['location_source'], 'gps');
    expect(request.data['location_confirmed'], true);
    expect(request.data['app_build_number'], 39);
    expect(request.data['app_version'], '2.4.6');
    expect(app.guestLocationPending, false);
    expect(app.installationSecret, 'issued');
  });
  test(
      'legacy credential and saved choice survive upgrade without invented confirmation',
      () async {
    SharedPreferences.setMockInitialValues({
      'installation_secret': 'old',
      'deviceId': 'stable',
      'hasValidLocation': true,
      'district': 'Hyderabad',
      'stateName': 'Telangana',
      'pushNotificationsEnabled': false
    });
    await app.init();
    expect(app.deviceId, 'stable');
    expect(app.pushNotificationsEnabled, false);
    expect(app.locationConfirmed, false);
    expect(app.activeHome.label, legacy.label);
    expect(await app.storedCredential(), 'old');
    expect(
        (await SharedPreferences.getInstance())
            .containsKey('installation_secret'),
        false);
  });
  test('structured error and legacy details both parse', () {
    expect(
        installationError({
          'errors': {'error_code': 'SESSION_NOT_FOUND'}
        }),
        'SESSION_NOT_FOUND');
    expect(
        installationError({
          'errors': {
            'details': {'error_code': 'DEVICE_LOGIN_REQUIRED'}
          }
        }),
        'DEVICE_LOGIN_REQUIRED');
  });
  testWidgets(
      'account choice keeps separate guest home and suppresses same pair',
      (tester) async {
    app.useHome(guest);
    await tester.runAsync(() async {
      await app.setAuthToken('synthetic', session: 'test-session');
    });
    app
      ..accountHome = account
      ..userId = 'account-A';
    late BuildContext page;
    await tester.pumpWidget(MaterialApp(home: Builder(builder: (context) {
      page = context;
      return const Scaffold();
    })));
    final first = LocationConfirmationService.offer(page);
    await tester.pumpAndSettle();
    expect(find.textContaining('Vikarabad'), findsOneWidget);
    await tester.tap(find.textContaining('Vikarabad'));
    await tester.pumpAndSettle();
    expect(await first, true);
    expect(app.district, 'Vikarabad');
    expect(app.guestHome.value('district'), 'Hyderabad');
    expect(await LocationConfirmationService.offer(page), false);
    await tester.runAsync(() async {
      app.pushNotificationsEnabled = false;
      await app.logout();
    });
    expect(app.district, 'Hyderabad');
  });
}

const accountFields = {
  'state': 'Telangana',
  'district': 'Vikarabad',
  'district_id': 'v',
  'confirmed': true,
  'source': 'manual'
};
