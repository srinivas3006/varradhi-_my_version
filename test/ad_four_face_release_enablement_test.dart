import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/config/app_config.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import '../tools/four_face_test_fixtures.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const multiFormat = bool.fromEnvironment('ADS_HOST_CAPABILITY_V1_VERIFIED') &&
      String.fromEnvironment('ADS_HOST_CAPABILITY_V1_ORIGIN') ==
          AppConfig.awsProductionUrl;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'release-opt-in-fixture-device';
    AppState.instance.authToken = null;
    AppState.instance.isLoggedIn = false;
  });

  for (final host in [
    AdHostCapabilities.spotlight,
    AdHostCapabilities.search,
    AdHostCapabilities.splash
  ]) {
    test(
        'normal production configuration enables four faces only in ${host.id}',
        () async {
      final api = FourFaceApi()..offers = [fourFaceOffer(zone: host.zone)];
      // All traffic is intercepted by a fixture adapter; no production call.
      final dio = Dio(BaseOptions(baseUrl: AppConfig.awsProductionUrl))
        ..httpClientAdapter = api;
      final repo = AdRepository.test(dio: dio);
      addTearDown(() => dio.close());
      // Release contract: enabled unless the build explicitly rolls it back.
      const enabled =
          bool.fromEnvironment('ADS_FOUR_FACE_3D_VERIFIED', defaultValue: true);
      expect(AppConfig.fourFaceAdsEnabled, enabled);
      expect(repo.fourFaceEnabled, enabled);
      expect(repo.hostCapabilityV1Enabled, multiFormat);
      final response = await repo.decision(
          placementZone: host.zone,
          host: host,
          contentIndex: host.indexed ? 15 : null);
      expect(api.calls.single.data['supports_four_face_3d'],
          enabled ? true : null);
      expect(api.calls.single.data['supported_ad_types'],
          enabled || multiFormat ? unorderedEquals(host.formats) : isNull);
      expect(api.calls.single.data.containsKey('ad_type'), false);
      expect(api.calls.single.headers['X-Device-ID'],
          'release-opt-in-fixture-device');
      expect(response.data, hasLength(enabled ? 1 : 0));
      if (enabled) {
        expect(response.data!.single.deliveryDeviceId,
            'release-opt-in-fixture-device');
        expect(
            response.data!.single.faces!
                .sameAs(response.data!.single.boundCreative.faces),
            true);
      }
    });
  }

  test('other hosts only negotiate their own supported formats', () async {
    final api = FourFaceApi();
    final dio = Dio(BaseOptions(baseUrl: AppConfig.awsProductionUrl))
      ..httpClientAdapter = api;
    final repo = AdRepository.test(dio: dio);
    addTearDown(() => dio.close());
    for (final host
        in AdHostCapabilities.all.where((h) => !h.supportsFourFace3D)) {
      await repo.decision(placementZone: host.zone, host: host);
      expect(api.calls.last.data.containsKey('supports_four_face_3d'), false);
      final listFormats =
          multiFormat && host.adType == null && host.formats.length > 1;
      expect(api.calls.last.data['supported_ad_types'],
          listFormats ? unorderedEquals(host.formats) : isNull);
    }
  });

  test('explicit legacy-only override keeps the opt-in off', () async {
    final api = FourFaceApi()..offers = [fourFaceOffer()];
    final dio = Dio(BaseOptions(baseUrl: AppConfig.awsProductionUrl))
      ..httpClientAdapter = api;
    final repo = AdRepository.test(dio: dio, verifiedFourFaceOrigin: '');
    addTearDown(() => dio.close());
    expect(repo.fourFaceEnabled, false);
    final result = await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.spotlight);
    expect(result.data, isEmpty);
    expect(api.calls.single.data.containsKey('supports_four_face_3d'), false);
  });

  test('unrelated origins stay off and GET inventory never opts in', () async {
    final api = FourFaceApi();
    final dio = Dio(BaseOptions(baseUrl: 'https://unverified.invalid'))
      ..httpClientAdapter = api;
    final repo = AdRepository.test(dio: dio);
    addTearDown(() => dio.close());
    expect(repo.fourFaceEnabled, false);
    await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.spotlight);
    expect(api.calls.last.data.containsKey('supports_four_face_3d'), false);
    dio.options.baseUrl = AppConfig.awsProductionUrl;
    await repo.getAds();
    expect(api.calls.last.method, 'GET');
    expect(api.calls.last.queryParameters.containsKey('supports_four_face_3d'),
        false);
    expect(api.calls.last.queryParameters.containsKey('supported_ad_types'),
        false);
  });
}
