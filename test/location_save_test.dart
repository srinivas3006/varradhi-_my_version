import 'dart:async';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/location_model.dart';
import 'package:vaaradhi/providers/location_provider.dart';
import 'package:vaaradhi/repositories/location_repository.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'polls_backend_contract_test.dart' show Adapter, reply;

class _Search extends LocationRepository {
  final old = Completer<List<LocationSearchResult>>();
  @override
  Future<List<LocationSearchResult>> search(String query,
      {int limit = 20}) async {
    if (query == 'su') return old.future;
    return [district];
  }
}

const district = LocationSearchResult(
    type: LocationLevel.district,
    id: 'd1',
    nameEn: 'Suryapet',
    state: 'Telangana');
const mandal = LocationSearchResult(
    type: LocationLevel.subdistrict,
    id: 'm1',
    nameEn: 'Suryapet',
    district: 'Suryapet',
    state: 'Telangana');
const tree = {
  'state': {'id': 's1', 'name_en': 'Telangana'},
  'district': {'id': 'd1', 'name_en': 'Suryapet'},
};
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  final dio = ApiClient.instance.dio;
  late LocationProvider provider;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    app
      ..isLoggedIn = false
      ..deviceId = 'test'
      ..installationSecret = 'secret'
      ..fcmToken = null
      ..guestLocationPending = false
      ..stateName = 'Old'
      ..district = 'Old'
      ..pushNotificationsEnabled = true;
    provider = LocationProvider(repository: _Search());
    final previous = dio.httpClientAdapter;
    addTearDown(() {
      dio.httpClientAdapter = previous;
      provider.dispose();
    });
  });
  test(
      'district confirmed without push token, next registration clears old mandal',
      () async {
    final adapter = Adapter((r) => reply({
          'data': r.method == 'PATCH'
              ? tree
              : {
                  'id': 'ok',
                  'canonical_state': 's1',
                  'canonical_district': 'd1',
                  'location_confirmed': true
                }
        }, status: r.method == 'PATCH' ? 200 : 201));
    dio.httpClientAdapter = adapter;
    expect(await provider.apply(district), isTrue);
    expect(adapter.requests.single.data['district_id'], 'd1');
    expect(adapter.requests.single.data['location_confirmed'], true);
    expect(app.district, 'Suryapet');
    expect(app.stateId, 's1');
    expect(app.subdistrictId, isNull);
    expect(app.guestLocationPending, isTrue);
    await ApiService.instance.registerGuestDevice(fcmToken: 'restored');
    expect(adapter.requests.last.data['district_id'], 'd1');
    expect(adapter.requests.last.data['subdistrict_id'], isNull);
    expect(app.guestLocationPending, isFalse);
  });
  test(
      'failed guest registration keeps confirmed mandal, polls wait for device sync',
      () async {
    app.fcmToken = 'token';
    bool offline = true;
    final adapter = Adapter((r) {
      if (r.method == 'PATCH') {
        return reply({
          ...tree,
          'subdistrict': {'id': 'm1', 'name_en': 'Suryapet'}
        });
      }
      if (r.method == 'POST') {
        return offline
            ? reply({}, status: 503)
            : reply({
                'data': {
                  'id': 'ok',
                  'canonical_state': 's1',
                  'canonical_district': 'd1',
                  'canonical_subdistrict': 'm1',
                  'location_confirmed': true
                }
              }, status: 201);
      }
      return reply({'data': []});
    });
    dio.httpClientAdapter = adapter;
    expect(await provider.apply(mandal), isTrue);
    expect(adapter.requests.first.data['subdistrict_id'], 'm1');
    expect(adapter.requests.first.data['location_source'], 'manual');
    expect(app.districtId, 'd1');
    expect(app.subdistrictId, 'm1');
    expect(app.guestLocationPending, isTrue);
    expect(await ApiService.instance.getPolls(), isEmpty);
    expect(adapter.requests.any((r) => r.method == 'GET'), isFalse);
    offline = false;
    await ApiService.instance.getPolls();
    expect(app.guestLocationPending, isFalse);
    expect(adapter.requests.last.method, 'GET');
  });
  test('account retries temporary failure once, ignores duplicate tap',
      () async {
    app.isLoggedIn = true;
    var calls = 0;
    dio.httpClientAdapter = Adapter((r) => ++calls == 1
        ? reply({}, status: 503)
        : reply({
            'data': {...tree, 'location_confirmed': true}
          }));
    final saving = provider.apply(district);
    expect(await provider.apply(mandal), isFalse);
    expect(await saving, isTrue);
    expect(app.district, 'Suryapet');
    expect(calls, 2);
  });
  test('rejected and mismatched profiles keep previous location', () async {
    final adapter = Adapter((r) => reply({}, status: 400));
    dio.httpClientAdapter = adapter;
    expect(await provider.apply(district), isFalse);
    expect(adapter.requests.length, 1);
    dio.httpClientAdapter = Adapter((r) => reply({'data': tree}));
    expect(await provider.apply(mandal), isFalse);
    expect(app.district, 'Old');
  });
  testWidgets('late search cannot replace sur results', (t) async {
    provider.onQueryChanged('su');
    await t.pump(const Duration(milliseconds: 310));
    provider.onQueryChanged('sur');
    await t.pump(const Duration(milliseconds: 310));
    (provider.repository as _Search).old.complete([mandal]);
    await t.pump();
    expect(provider.results.single, district);
  });
}
