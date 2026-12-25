import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_adaptive_artwork.dart';
import 'package:vaaradhi/widgets/ads/ad_banner_widget.dart';
import 'package:vaaradhi/widgets/ads/ad_presentation.dart';
import 'package:vaaradhi/widgets/ads/box_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/breaking_strip_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/local_listing_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/poster_ad_widget.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_revenue_engine_test.dart' show RevenueApi;

class RevisionApi extends RevenueApi {
  int revisions = 0;
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? data,
      Future<void>? cancel) async {
    final response = await super.fetch(o, data, cancel);
    final body = jsonDecode(await utf8.decoder.bind(response.stream).join());
    for (final ad in body['data']['ads']) {
      ad['tracking']['exposure_id'] = 'incident-revision-${++revisions}';
    }
    return ResponseBody.fromString(jsonEncode(body), 200,
        headers: {Headers.contentTypeHeader: [Headers.jsonContentType]});
  }
}

AdBanner offer(String type, String url, String exposure) => AdBanner(
    id: 'same-creative', imageUrl: url, destinationUrl: '', adType: type,
    targetScope: 'global', displayFrequency: 5, ctr: 0,
    placementZone: 'feed', trackingVersion: 2, exposureId: exposure,
    exposureExpiresAt: DateTime.now().add(const Duration(minutes: 5)),
    deliveryDeviceId: AppState.instance.deviceId,
    deliveryContextKey: AdRequestContext.key);

Future<void> frames(WidgetTester t) async {
  for (var i = 0; i < 8; i++) {
    await t.pump(const Duration(milliseconds: 25));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    AppState.instance.deviceId = 'unchanged-disappearance-fixture';
    AppState.instance.authToken = null;
    final dio = ApiClient.instance.dio;
    final previous = dio.httpClientAdapter;
    dio.httpClientAdapter = RevenueApi();
    addTearDown(() => dio.httpClientAdapter = previous);
  });
  final renderers = <String, Widget Function(AdBanner)>{
    'banner': (ad) => AdBannerWidget(ad: ad),
    'box': (ad) => BoxAdWidget(ad: ad),
    'poster': (ad) => PosterAdWidget(ad: ad),
    'breaking_strip': (ad) => BreakingStripAdWidget(ad: ad),
    'local_listing': (ad) => LocalListingAdWidget(ad: ad),
  };
  for (final entry in renderers.entries) {
    testWidgets('${entry.key}: temporary media error does not hide a later server exposure', (t) async {
      final url = await cacheAuditArtwork('recovery-${entry.key}', 320, 80);
      final first = offer(entry.key, url, 'first-${entry.key}');
      Future<void> show(AdBanner ad) async {
        await t.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(
            child: entry.value(ad)))));
        await frames(t);
      }
      await show(first);
      // The same failure callback used by the actual media widget. No failed
      // HTTP request, fabricated impression, or private-state manipulation.
      final fail = entry.key == 'poster'
          ? t.widget<AdAdaptiveArtwork>(find.byType(AdAdaptiveArtwork)).onError!
          : t.widget<AdArtwork>(find.byType(AdArtwork)).onError!;
      fail();
      await frames(t);
      expect(find.byType(AdArtwork), findsNothing);
      expect(find.byType(AdAdaptiveArtwork), findsNothing);
      await show(first);
      expect(find.byType(AdArtwork), findsNothing,
          reason: 'Rebuilds of the same failed exposure must not start retry loops');
      await show(offer(entry.key, url, 'fresh-${entry.key}'));
      expect(entry.key == 'poster' ? find.byType(AdAdaptiveArtwork) : find.byType(AdArtwork), findsOneWidget,
          reason: 'A fresh eligible offer must retry the same creative URL');
      await t.pumpWidget(const SizedBox());
      await t.pump();
    });
  }

  test('server rejection of an unexpired offer releases its attempted boundary', () async {
    final decisionApi = RevisionApi()..sameCreative = true;
    final repo = AdRepository.test(dio: Dio()..httpClientAdapter = decisionApi);
    final controller = AdOpportunity(AdHostCapabilities.home, repository: repo);
    addTearDown(controller.dispose);
    await controller.probe(5, 10, prefetch: false);
    final old = controller.offers[5]!;
    final globalDio = ApiClient.instance.dio;
    final previous = globalDio.httpClientAdapter;
    globalDio.httpClientAdapter = RevenueApi()..failures = 1..status = 400;
    addTearDown(() => globalDio.httpClientAdapter = previous);
    expect(await AdExposureTracker.instance.rendered(old), isFalse);
    expect(AdExposureTracker.instance.valid(old), isFalse);
    expect(old.isFresh(), isTrue, reason: 'Revision rejection can precede TTL expiry');
    decisionApi.calls.clear();
    await controller.probe(5, 10, prefetch: false);
    expect(decisionApi.calls, hasLength(1),
        reason: 'Later genuine opportunity must ask backend again after rejected creative');
    expect(controller.offers[5]!.exposureId, isNot(old.exposureId));
    expect(AdExposureTracker.instance.valid(controller.offers[5]!), isTrue);
  });
}
