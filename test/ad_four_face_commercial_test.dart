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
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'commercial-four-face-device';
    AppState.instance.isLoggedIn = false;
  });
  test('one immutable exposure, one impression and one rapid click across repeated renders', () async {
    final api = FourFaceApi();
    final dio = Dio(BaseOptions(baseUrl: 'https://isolated.invalid'))..httpClientAdapter = api;
    final tracker = AdExposureTracker(dio: dio);
    final ad = boundFourFaceAd(exposure: 'four-commercial');
    expect(await tracker.click(ad), isNull);
    expect(api.calls, isEmpty);
    await Future.wait(List.generate(30, (_) => tracker.rendered(ad)));
    await Future.wait(List.generate(30, (_) => tracker.click(ad)));
    expect(api.calls.where((r) => r.data is Map && r.data['event_type'] == 'impression').length, 1);
    expect(api.calls.where((r) => r.path.endsWith('/click-through/')).length, 1);
    expect(api.calls.every((r) => r.data['exposure_id'] == ad.exposureId), isTrue);
    expect(ad.isVideo, isFalse);
    final raw = fourFaceOffer(exposure: ad.exposureId);
    raw['faces']['front'] = 'https://art.test/replaced.png';
    raw['tracking']['creative']['faces']['front'] = raw['faces']['front'];
    final swapped = AdBanner.fromJson(raw).copyWith(deliveryDeviceId: ad.deliveryDeviceId,
      deliveryContextKey: ad.deliveryContextKey);
    expect(tracker.valid(swapped), isFalse);
    expect(await tracker.rendered(swapped), isFalse);
    dio.close(); tracker.dispose();
  });
  test('100 repository refreshes and 30 reconstructed clients preserve identity and independent exposures', () async {
    final api = FourFaceApi();
    final dio = Dio(BaseOptions(baseUrl: 'https://isolated.invalid'))..httpClientAdapter = api;
    var repo = AdRepository.test(dio: dio, verifiedFourFaceOrigin: 'https://isolated.invalid');
    var tracker = AdExposureTracker(dio: dio);
    for (var cycle = 0; cycle < 130; cycle++) {
      if (cycle >= 100) {
        tracker.dispose();
        repo = AdRepository.test(dio: dio, verifiedFourFaceOrigin: 'https://isolated.invalid');
        tracker = AdExposureTracker(dio: dio);
      }
      api.offers = [fourFaceOffer(exposure: 'endurance-$cycle')];
      final response = await repo.decision(placementZone: 'feed',
        host: AdHostCapabilities.spotlight, contentIndex: (cycle+1)*5);
      expect(response.data, hasLength(1));
      final ad = response.data!.single;
      expect(await tracker.rendered(ad), isTrue);
      expect(await tracker.rendered(ad), isTrue);
      expect(AppState.instance.deviceId, 'commercial-four-face-device');
    }
    final events=api.calls.where((r) => r.path == '/api/v1/ads/event/').toList();
    expect(api.calls.where((r) => r.path == '/api/v1/ads/decision/').length, 130);
    expect(events.length, 130);
    expect(events.map((r) => r.data['exposure_id']).toSet().length, 130);
    dio.close(); tracker.dispose();
  });
}
