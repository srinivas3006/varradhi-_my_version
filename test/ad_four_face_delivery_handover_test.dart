import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/state/app_state.dart';
import '../tools/four_face_test_fixtures.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final snapshot in [true, false]) {
    test('blank destination is displayable with optional snapshot=$snapshot',
        () {
      final raw = fourFaceOffer();
      raw['destination_url'] = '';
      raw['tracking']['creative']['destination_url'] = '';
      if (!snapshot) (raw['tracking'] as Map).remove('creative');
      final ad = AdBanner.fromJson(raw);
      expect(ad.isFresh(), true);
      expect(ad.hasDestination, false);
    });
  }
  test('nonblank unsafe destinations remain rejected', () {
    final raw = fourFaceOffer();
    raw['destination_url'] = 'javascript:alert(1)';
    raw['tracking']['creative']['destination_url'] = raw['destination_url'];
    expect(AdBanner.fromJson(raw).isFresh(), false);
  });
  test(
      'controlled index 15 decision binds own identity and blank-CTA presentation once',
      () async {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'local-phone-identity-fixture';
    AppState.instance.isLoggedIn = false;
    final raw = fourFaceOffer(exposure: 'local-own-exposure-fixture');
    raw['display_frequency'] = 15;
    raw['destination_url'] = '';
    raw['tracking']['creative']['destination_url'] = '';
    final api = FourFaceApi()..offers = [raw];
    final dio = Dio(BaseOptions(baseUrl: 'https://isolated.invalid'))
      ..httpClientAdapter = api;
    final repo = AdRepository.test(
        dio: dio,
        verifiedCapabilityOrigin: 'https://isolated.invalid',
        verifiedFourFaceOrigin: 'https://isolated.invalid');
    final tracker = AdExposureTracker(dio: dio);
    addTearDown(() {
      tracker.dispose();
      dio.close();
    });
    final result = await repo.decision(
        placementZone: 'feed',
        host: AdHostCapabilities.spotlight,
        contentIndex: 15);
    final request = api.calls.single;
    expect(request.method, 'POST');
    expect(request.path, '/api/v1/ads/decision/');
    expect(request.headers['X-Device-ID'], 'local-phone-identity-fixture');
    expect(request.data['tracking_version'], 2);
    expect(request.data['content_index'], 15);
    expect(request.data['supported_ad_types'], contains('three_d'));
    expect(request.data['supports_four_face_3d'], true);
    final ad = result.data!.single;
    expect(ad.displayFrequency, 15);
    expect(ad.hasDestination, false);
    expect(ad.exposureId, 'local-own-exposure-fixture');
    expect(ad.faces!.sameAs(ad.boundCreative.faces), true);
    expect(api.calls, hasLength(1),
        reason: 'Decision/preload emits no impression');
    await Future.wait(List.generate(20, (_) => tracker.rendered(ad)));
    expect(await tracker.click(ad), isNull);
    expect(api.calls.where((r) => r.path.endsWith('/click-through/')), isEmpty);
    final impressions =
        api.calls.where((r) => r.data['event_type'] == 'impression');
    expect(impressions, hasLength(1));
    expect(impressions.single.data['exposure_id'], ad.exposureId);
    AppState.instance.deviceId = 'other-installation-fixture';
    expect(tracker.valid(ad), false);
    expect(await tracker.rendered(ad), false);
    expect(api.calls.where((r) => r.data['event_type'] == 'impression'),
        hasLength(1));
  });
}
