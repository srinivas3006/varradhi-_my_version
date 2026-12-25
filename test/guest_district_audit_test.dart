import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/utils/location_detector.dart';
import 'package:vaaradhi/models/location_model.dart';
import 'package:vaaradhi/providers/location_provider.dart';
import 'package:vaaradhi/repositories/location_repository.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'polls_backend_contract_test.dart' show Adapter, reply;

class _FailedGps extends LocationDetector {
  LocationDetectFailure reason = LocationDetectFailure.permissionDenied;

  @override
  Future<LocationDetectResult> detect({bool requestPermission = true}) async =>
      LocationDetectResult.failed(reason);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('fresh guest denies GPS, selects Ranga Reddy, then changes district',
      () async {
    // Public directory IDs. All registration and profile responses are fixtures.
    const state = 'aed82347-d058-479e-8a65-3c5ef3e0b09a';
    const district = '0c43f4ad-07ca-4d44-bc36-95869c8f4314';
    const other = '46f36c51-22dc-4313-9bf2-5af0e99ebc9a';
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    final app = AppState.instance;
    final api = ApiService.instance;
    final dio = ApiClient.instance.dio;
    final previous = dio.httpClientAdapter;
    final gps = _FailedGps();
    final provider =
        LocationProvider(repository: LocationRepository(), detector: gps);
    final sent = <Map<String, dynamic>>[];
    final replies = <Map<String, dynamic>>[];
    final adapter = Adapter((r) {
      if (r.path == '/api/v1/auth/locations/guest/' && r.method == 'PATCH') {
        expect(r.headers['X-Installation-Secret'], 'test-only');
        expect(r.headers.containsKey('Authorization'), false);
        expect(r.data['location_confirmed'], true);
        expect(r.data['location_source'], 'manual');
        final id = r.data['district_id'];
        return reply({
          'data': {
            'location_type': 'district',
            'location_id': id,
            'state': {'id': state, 'name_en': 'Telangana'},
            'district': {
              'id': id,
              'name_en': id == district ? 'Ranga Reddy' : 'Vikarabad'
            },
          }
        });
      }
      if (r.path != '/api/v1/notifications/guest-device/' ||
          r.method != 'POST') {
        return reply({}, status: 404);
      }
      sent.add(Map<String, dynamic>.from(r.data as Map));
      final response = <String, dynamic>{
        'location_confirmed': r.data['location_confirmed'] == true,
        'canonical_state': r.data['state_id'],
        'canonical_district': r.data['district_id'],
        'is_active': true,
      };
      replies.add(response);
      return reply({
        'data': {
          ...response,
          if (sent.length == 1) 'installation_secret': 'test-only'
        }
      }, status: 201);
    });
    dio.httpClientAdapter = adapter;
    addTearDown(() {
      provider.dispose();
      api.stopRegistration();
      dio.httpClientAdapter = previous;
    });
    await app.init();
    expect(app.hasValidLocation, false);
    expect(app.isLoggedIn, false);
    await provider.detectLocation();
    expect(app.locationPermissionDeniedAtMs, isNotNull);
    app.fcmToken = 'synthetic';
    await api.updateFcmToken(app.fcmToken!);
    expect(sent, hasLength(1));
    for (final key in [
      'state',
      'district',
      'city',
      'state_id',
      'district_id',
      'subdistrict_id',
      'village_id'
    ]) {
      expect(sent.first.containsKey(key), false, reason: key);
    }
    expect(
        await provider.apply(const LocationSearchResult(
            type: LocationLevel.district,
            id: district,
            nameEn: 'Ranga Reddy',
            state: 'Telangana')),
        true);
    expect(sent, hasLength(2));
    expect(sent.last['state_id'], state);
    expect(sent.last['district_id'], district);
    expect(sent.last['installation_secret'], 'test-only');
    expect(sent.last['device_id'], sent.first['device_id']);
    expect(app.guestLocationPending, false);
    final safe = {
      for (final key in [
        'device_type',
        'notification_integration_version',
        'app_build_number',
        'location_source',
        'location_confirmed',
        'app_version',
        'state',
        'district',
        'state_id',
        'district_id',
        'country'
      ])
        if (sent.last.containsKey(key)) key: sent.last[key]
    };
    debugPrint('SANITIZED MOCK POST ${jsonEncode(safe)}');
    debugPrint('SANITIZED MOCK HTTP 201 ${jsonEncode({'data': replies.last})}');
    gps.reason = LocationDetectFailure.timeout;
    await provider.detectLocation();
    expect(app.districtId, district);
    app.fcmToken = 'rotated-test';
    await api.updateFcmToken(app.fcmToken!);
    for (final key in [
      'district_id',
      'state_id',
      'district',
      'state',
      'country',
      'location_confirmed',
      'location_source'
    ]) {
      expect(sent.last.containsKey(key), isFalse, reason: key);
    }
    expect(app.districtId, district);
    expect(
        await provider.apply(const LocationSearchResult(
            type: LocationLevel.district,
            id: other,
            nameEn: 'Vikarabad',
            state: 'Telangana')),
        true);
    expect(sent.last['district_id'], other);
    expect(sent.last['district'], 'Vikarabad');
    expect(sent.length, 4);
    for (final r
        in adapter.requests.where((r) => r.path.endsWith('guest-device/'))) {
      expect(r.headers.containsKey('Authorization'), false);
      expect(r.data.toString().contains('Hyderabad'), false);
    }
  });
}
