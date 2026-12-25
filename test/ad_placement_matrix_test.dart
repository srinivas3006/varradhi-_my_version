import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/config/network_config.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';

import '../tools/four_face_test_fixtures.dart';

// Independent expectations from docs/vaaradhi_ad_placements.md.
const slots = {
  'article_single':
      'article banner box native video poster sponsored_card local_listing',
  'banner': 'article banner',
  'utility_banner': 'feed banner',
  'article_exit': 'feed interstitial',
  'reels_inline': 'video_feed video banner',
  'shorts_inline': 'video_feed video banner',
  'category_inline': 'category banner box native video',
  'ugc_inline': 'ugc_feed banner box native',
  'search_inline':
      'search banner box native video poster three_d sponsored_card breaking_strip local_listing',
  'home_inline':
      'feed banner box native video poster sponsored_card local_listing',
  'spotlight_inline':
      'feed banner box three_d interstitial native video poster sponsored_card breaking_strip local_listing full_screen',
  'splash_single': 'splash full_screen interstitial video poster three_d',
  'home_top_single': 'home_top banner breaking_strip',
  'home_bottom_sticky': 'feed bottom_sticky',
  'article_end_single': 'article_end banner box native',
  'global_corner': 'feed three_d',
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const origin = 'https://controlled.invalid';
  const hosts = AdHostCapabilities.all;
  if (const bool.fromEnvironment('ADS_HOST_CAPABILITY_V1_VERIFIED')) {
    test('release sends one exact selector per host on the verified origin',
        () async {
      SharedPreferences.setMockInitialValues({});
      AppState.instance.deviceId = 'synthetic-release-check';
      final api = FourFaceApi();
      final repo = AdRepository.test(
          dio: Dio(BaseOptions(baseUrl: NetworkConfig().baseUrl))
            ..httpClientAdapter = api);
      expect(repo.hostCapabilityV1Enabled, isTrue);
      expect(repo.fourFaceEnabled, isTrue);
      for (final host in hosts) {
        await repo.decision(
            placementZone: host.zone,
            host: host,
            slot: host.id,
            contentIndex: host.indexed ? 3 : null);
        final body = api.calls.last.data as Map;
        expect(body['placement_zone'], host.zone);
        expect(body['content_index'], host.indexed ? 3 : null);
        expect(body['limit'], 1);
        expect(body['supports_four_face_3d'] == true, host.supportsFourFace3D);
        if (host.formats.length == 1) {
          expect(body['ad_type'], host.formats.single);
          expect(body.containsKey('supported_ad_types'), isFalse);
        } else {
          expect(body.containsKey('ad_type'), isFalse);
          expect(body['supported_ad_types'], unorderedEquals(host.formats));
        }
      }
      expect(api.calls, hasLength(hosts.length));
      expect(
          AdRepository.test(dio: Dio(BaseOptions(baseUrl: origin)))
              .hostCapabilityV1Enabled,
          isFalse);
    });
  }
  test('documented coverage includes all 12 formats and nine zones', () {
    expect(hosts.map((h) => h.id), unorderedEquals(slots.keys));
    expect(hosts.map((h) => h.zone).toSet(), hasLength(9));
    expect(AdHostCapabilities.recognizedFormats, hasLength(12));
  });
  for (final host in hosts) {
    test('${host.id} admits only documented ads and rejects wrong zones',
        () async {
      SharedPreferences.setMockInitialValues({});
      AppState.instance.deviceId = 'placement-matrix-test';
      final api = FourFaceApi();
      final repo = AdRepository.test(
          dio: Dio(BaseOptions(baseUrl: origin))..httpClientAdapter = api,
          verifiedCapabilityOrigin: '',
          verifiedFourFaceOrigin: origin);
      final spec = slots[host.id]!.split(' ');
      expect(host.zone, spec.first);
      final allowed = spec.skip(1).toSet();
      expect(host.formats, unorderedEquals(allowed));
      Future<bool> accepts(Map<String, dynamic> offer) async {
        api.offers = [offer];
        final result = await repo.decision(
            placementZone: host.zone,
            slot: host.id,
            host: host,
            contentIndex: host.indexed ? 1 : null);
        expect(result.hasErrors, isFalse);
        return result.data!.isNotEmpty;
      }

      for (final type in AdHostCapabilities.recognizedFormats) {
        final offer = <String, dynamic>{
          'id': 'test-$type',
          'ad_type': type,
          'placement_zone': host.zone,
          'image_url': 'https://controlled.invalid/poster.png',
          if (type == 'video')
            'video_url': 'https://controlled.invalid/video.mp4',
          'tracking': fourFaceOffer()['tracking']..remove('creative'),
        };
        expect(await accepts(offer), allowed.contains(type), reason: type);
        offer['placement_zone'] = host.zone == 'feed' ? 'search' : 'feed';
        expect(await accepts(offer), isFalse, reason: 'wrong zone for $type');
      }
      expect(
          await accepts(fourFaceOffer(zone: host.zone)),
          {'spotlight_inline', 'search_inline', 'splash_single'}
              .contains(host.id));
      expect(api.calls, hasLength(25));
      final params = api.calls.first.data as Map;
      expect(params['limit'], 1);
      if (params.containsKey('supported_ad_types')) {
        expect(params['supported_ad_types'], unorderedEquals(allowed));
      } else if (allowed.length == 1) {
        expect(params['ad_type'], allowed.single);
      }
    });
  }
}
