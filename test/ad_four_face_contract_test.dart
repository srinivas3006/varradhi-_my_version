import 'dart:math' as math;
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_type_resolver.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import '../tools/four_face_test_fixtures.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'synthetic-four-face-device';
    AppState.instance.isLoggedIn = false;
  });
  test('named faces and bound snapshot are deep immutable; arbitrary JSON order is irrelevant', () {
    final raw = fourFaceOffer();
    final ad = AdBanner.fromJson(raw);
    expect(ad.isFresh(), isTrue);
    expect(ad.faces!.transformOrder, ['https://art.test/front.png', 'https://art.test/left.png',
      'https://art.test/back.png', 'https://art.test/right.png']);
    (raw['tracking']['creative']['faces'] as Map)['front'] = 'https://art.test/replaced.png';
    (raw['faces'] as Map)['left'] = 'https://art.test/replaced.png';
    expect(ad.validPresentation, isTrue);
    expect(() => (ad.creativeTracking['faces'] as Map)['front'] = 'changed', throwsUnsupportedError);
    expect(ad.copyWith(deliveryDeviceId: 'device').faces!.sameAs(ad.faces), isTrue);
    expect(ad.toJson()['faces'], ad.faces!.toJson());
  });
  test('visible positive global poses are front/right/back/left, never map iteration order', () {
    final names = ['front','left','back','right'];
    for (var i = 0; i < 4; i++) {
      expect(names[CubeAdSurface.billboardFaces(i * math.pi / 2).single], ['front','right','back','left'][i]);
    }
  });
  for (final name in ['front','right','back','left']) {
    test('missing $name is rejected without substituting another image', () {
      final raw = fourFaceOffer(); (raw['faces'] as Map).remove(name);
      expect(AdBanner.fromJson(raw).isFresh(), isFalse);
    });
  }
  final invalid = <String, void Function(Map<String, dynamic>)>{
    'unsafe face scheme': (r) => r['faces']['front'] = 'file:///tmp/face.png',
    'invalid face URL': (r) => r['faces']['front'] = 'not a url',
    'unknown mode': (r) => r['presentation_mode'] = 'future_mode',
    'wrong format': (r) => r['ad_type'] = 'banner',
    'missing public fallback': (r) => r.remove('image_url'),
    'missing public destination': (r) => r.remove('destination_url'),
    'explicit empty snapshot': (r) => r['tracking']['creative'] = {},
    'malformed supplied snapshot': (r) => r['tracking']['creative'] = 'invalid',
    'mismatched snapshot face': (r) => r['tracking']['creative']['faces']['front'] = 'https://art.test/other.png',
    'mismatched fallback': (r) => r['tracking']['creative']['image_url'] = 'https://art.test/other.png',
    'mismatched destination': (r) => r['tracking']['creative']['destination_url'] = 'https://other.test/',
    'tracking v1': (r) => r['tracking']['tracking_version'] = 1,
    'missing exposure': (r) => r['tracking'].remove('exposure_id'),
    'missing expiry': (r) => r['tracking'].remove('exposure_expires_at'),
    'variants forbidden': (r) => r['tracking']['variant_id'] = 'variant',
    'expired offer': (r) => r['tracking']['exposure_expires_at'] = '2000-01-01T00:00:00Z',
  };
  for (final entry in invalid.entries) {
    test('reject ${entry.key} without throwing', () {
      final raw = fourFaceOffer(); entry.value(raw);
      expect(AdBanner.fromJson(raw).isFresh(), isFalse);
    });
  }
  test('optional snapshot omission preserves the immutable selected four-face response', () {
    final raw = fourFaceOffer();
    (raw['tracking'] as Map).remove('creative');
    final ad = AdBanner.fromJson(raw);
    expect(ad.isFresh(), isTrue);
    expect(ad.exposureId, raw['tracking']['exposure_id']);
    expect(ad.boundCreative.faces!.sameAs(ad.faces), isTrue);
    raw['faces']['front'] = 'https://other.test/replaced.png';
    expect(ad.validPresentation, isTrue);
    expect(() => ad.creativeTracking['faces']['front'] = 'changed', throwsUnsupportedError);
    expect(ad.copyWith(imageUrl: 'https://other.test/replaced.png').validPresentation, isFalse);
  });
  for (final format in AdHostCapabilities.recognizedFormats) {
    for (final explicit in [false, true]) {
      test('legacy $format explicit single image=$explicit needs no faces', () {
        final ad = AdBanner.fromJson({'id':'legacy', 'ad_type':format, 'image_url':'https://art.test/base.png',
          if (explicit) 'presentation_mode':'single_image'});
        expect(ad.validPresentation, isTrue);
        expect(AdTypeResolver.isSupported(ad), isTrue);
        expect(ad.isFourFace, isFalse);
      });
    }
  }
  test('unverified and mismatched origins never opt in', () async {
    for (final origin in [null,'https://other.test','http://api.test','https://api.test/unknown']) {
      final api = FourFaceApi()..offers = [fourFaceOffer()];
      final dio = Dio(BaseOptions(baseUrl:'https://api.test'))..httpClientAdapter = api;
      final repo = AdRepository.test(dio:dio, verifiedFourFaceOrigin:origin);
      expect((await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight)).data, isEmpty);
      expect(api.calls.single.data.containsKey('supports_four_face_3d'), isFalse);
      expect(repo.hostCapabilityV1Enabled, isFalse);
    }
  });
  test('verified capable POST opts in independently of Capability V1; GET never does', () async {
    final api = FourFaceApi()..offers = [fourFaceOffer()];
    final dio = Dio(BaseOptions(baseUrl:'https://api.test'))..httpClientAdapter = api;
    final repo = AdRepository.test(dio:dio, verifiedFourFaceOrigin:'https://api.test');
    expect((await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight,contentIndex:17)).data, hasLength(1));
    expect(api.calls.last.data['supports_four_face_3d'], isTrue);
    expect(api.calls.last.data['content_index'], 17);
    expect(api.calls.last.data['tracking_version'], 2);
    expect(repo.hostCapabilityV1Enabled, isFalse);
    expect((await repo.getAds()).data, isEmpty);
    expect(api.calls.last.queryParameters.containsKey('supports_four_face_3d'), isFalse);
    await repo.decision(placementZone:'feed',host:AdHostCapabilities.corner);
    expect(api.calls.last.data.containsKey('supports_four_face_3d'), isFalse);
  });
  test('single selector and supported selectors are exclusive; capable hosts accept legacy', () async {
    final api = FourFaceApi()..offers = [fourFaceOffer()];
    final dio = Dio(BaseOptions(baseUrl:'https://api.test'))..httpClientAdapter = api;
    final repo = AdRepository.test(dio:dio, verifiedFourFaceOrigin:'https://api.test',verifiedCapabilityOrigin:'https://api.test');
    await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight);
    expect(api.calls.last.data['supported_ad_types'], contains('three_d'));
    expect(api.calls.last.data.containsKey('ad_type'), isFalse);
    await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight,adType:'three_d');
    expect(api.calls.last.data['ad_type'], 'three_d');
    expect(api.calls.last.data.containsKey('supported_ad_types'), isFalse);
    final legacy = fourFaceOffer()..remove('presentation_mode')..remove('faces');
    (legacy['tracking'] as Map).remove('creative'); api.offers = [legacy];
    expect((await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight)).data, hasLength(1));
  });
  test('one malformed offer does not poison the next authorized request', () async {
    final api = FourFaceApi()..offers = [fourFaceOffer()..remove('image_url')];
    final dio = Dio(BaseOptions(baseUrl:'https://api.test'))..httpClientAdapter = api;
    final repo = AdRepository.test(dio:dio, verifiedFourFaceOrigin:'https://api.test');
    expect((await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight)).data, isEmpty);
    api.offers = [fourFaceOffer()];
    expect((await repo.decision(placementZone:'feed',host:AdHostCapabilities.spotlight)).data, hasLength(1));
    expect(api.calls, hasLength(2));
  });
}
