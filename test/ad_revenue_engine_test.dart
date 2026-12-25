import 'dart:convert';
import 'dart:async';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/core/ads/ad_video_measurement.dart';
import 'package:vaaradhi/core/ads/ad_presentation_ownership.dart';
import 'package:vaaradhi/core/ads/ad_insertion.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/ad_offer_gate.dart';
import 'package:vaaradhi/widgets/ads/banner_ad_slot.dart';
import 'package:visibility_detector/visibility_detector.dart';
import '../tools/ad_aspect_fixtures.dart';

class RevenueApi implements HttpClientAdapter {
  RevenueApi({this.frequency = 1});
  final int frequency;
  static int _nextExposure = 0;
  int failures = 0, status = 503;
  bool sameCreative = false;
  String? preferredFormat;
  Completer<void>? hold;
  Completer<void>? entered;
  String? retryAfter;
  String imageUrl = 'https://fixture.invalid/image.png';
  final calls = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? data, Future<void>? cancel) async {
    calls.add(o);
    entered?.complete();
    entered = null;
    final pending = hold;
    hold = null;
    if (pending != null) await pending.future;
    if (failures > 0) {
      --failures;
      return ResponseBody.fromString(
          jsonEncode({
            'errors': {'message': 'fixture failure'}
          }),
          status,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
            if (retryAfter != null) 'retry-after': [retryAfter!]
          });
    }
    dynamic body = {
      'recorded': false,
      'destination_url': 'https://advertiser.invalid/bound'
    };
    if (o.path.endsWith('/decision/')) {
      final q = o.data as Map;
      final index = q['content_index'] as int? ?? 1;
      final show = index % frequency == 0;
      body = {
        'should_show': show,
        'ads': [
          if (show)
            {
              'id': sameCreative ? 'same-ad' : 'ad-$index',
              'ad_type': q['ad_type'] ??
                  ((q['supported_ad_types'] as List?)
                              ?.contains(preferredFormat) ==
                          true
                      ? preferredFormat
                      : 'banner'),
              'placement_zone': q['placement_zone'],
              'image_url': imageUrl,
              'destination_url': 'https://advertiser.invalid/base',
              'display_frequency': frequency,
              'tracking': {
                'tracking_version': 2,
                'exposure_id': 'offer-${++_nextExposure}-$index',
                'exposure_expires_at': DateTime.now()
                    .add(const Duration(minutes: 5))
                    .toIso8601String()
              }
            }
        ]
      };
    }
    return ResponseBody.fromString(
        jsonEncode({'data': body, 'meta': {}, 'errors': null}), 200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

AdBanner boundAd({String type = 'video', DateTime? expiry}) =>
    AdBanner.fromJson({
      'id': 'commercial-fixture',
      'ad_type': type,
      'placement_zone': 'feed',
      'image_url': 'https://fixture.invalid/selected.png',
      'destination_url': 'https://advertiser.invalid/selected',
      'tracking': {
        'tracking_version': 2,
        'exposure_id': 'commercial-offer',
        'variant_id': 'selected-variant',
        'creative': {'image_url': 'base-metadata'},
        'exposure_expires_at':
            (expiry ?? DateTime.now().add(const Duration(minutes: 5)))
                .toIso8601String()
      }
    }).copyWith(
        deliveryDeviceId: AppState.instance.deviceId,
        deliveryContextKey: AdRequestContext.key);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'revenue-fixture-install';
    AppState.instance.authToken = null;
    AppState.instance.userId = null;
    AppState.instance.isLoggedIn = false;
    AppState.instance.hasValidLocation = false;
  });

  for (final frequency in [1, 2, 3, 5, 7, 10]) {
    for (final host in [AdHostCapabilities.reels, AdHostCapabilities.shorts]) {
      test(
          '${host.id}: backend frequency $frequency, pagination and reverse dedup',
          () async {
        final api = RevenueApi(frequency: frequency);
        final c = AdOpportunity(host,
            repository: AdRepository.test(dio: Dio()..httpClientAdapter = api),
            wait: (_) async {});
        addTearDown(c.dispose);
        for (var i = 1; i <= 30; i++) {
          await c.probe(i, i <= 10 ? 10 : 30, prefetch: false);
        }
        final expected = [for (var i = frequency; i <= 30; i += frequency) i];
        expect(c.offers.keys.toList(), expected);
        final before = api.calls.length;
        for (var i = 30; i >= 1; i--) {
          await c.probe(i, 30, prefetch: false);
        }
        expect(api.calls.length, before);
        final inserted = insertAdsIntoFeed<int>(
            contentItems: List.generate(30, (i) => i),
            eligibleAds: c.offers.values.toList(),
            placementZone: 'video_feed');
        expect(inserted.where((i) => i.isAd).length, expected.length,
            reason:
                'v2 exact-index approvals are not truncated by the old four-ad ceiling');
        expect(inserted.where((i) => !i.isAd).map((i) => i.content),
            List.generate(30, (i) => i));
      });
    }
  }

  test(
      'negative decisions are final, transport failures retry once, refresh resets',
      () async {
    final api = RevenueApi(frequency: 3)..failures = 1;
    final c = AdOpportunity(AdHostCapabilities.category,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api),
        wait: (_) async {});
    addTearDown(c.dispose);
    await c.probe(1, 10, prefetch: false, category: 'sports', language: 'te');
    expect(api.calls.length, 2);
    await c.probe(1, 10, prefetch: false);
    expect(api.calls.length, 2);
    await c.probe(3, 10, prefetch: false, category: 'sports', language: 'te');
    expect(api.calls.last.data['category'], 'sports');
    expect(api.calls.last.data['language'], 'te');
    expect(api.calls.last.data['placement_zone'], 'category');
    expect(c.offers.keys, [3]);
    c.reset();
    await c.probe(3, 10, prefetch: false);
    expect(api.calls.length, 4);
    expect(api.calls.last.data.containsKey('language'), isFalse);
  });

  test('fresh exposures of the same creative keep all approved boundaries',
      () async {
    final api = RevenueApi()..sameCreative = true;
    final c = AdOpportunity(AdHostCapabilities.reels,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    for (var i = 1; i <= 6; i++) {
      await c.probe(i, 6, prefetch: false);
    }
    final pages = insertAdsIntoFeed<int>(
        contentItems: List.generate(6, (i) => i),
        eligibleAds: c.offers.values.toList(),
        placementZone: 'video_feed');
    expect(
        pages.where((p) => p.isAd).map((p) => p.ad!.exposureId).toSet().length,
        6);
  });

  test('rapid probes backpressure to latest boundary and notify its offer',
      () async {
    final blocked = Completer<void>();
    final started = Completer<void>();
    final api = RevenueApi()
      ..hold = blocked
      ..entered = started;
    final c = AdOpportunity(AdHostCapabilities.reels,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    final notified = Completer<void>();
    c.addListener(() {
      if (c.offers.containsKey(5) && !notified.isCompleted) notified.complete();
    });
    final first = c.probe(1, 10);
    await started.future;
    await c.probe(3, 10);
    await c.probe(5, 10);
    expect(api.calls.length, 1);
    blocked.complete();
    await first;
    await notified.future;
    expect(api.calls.map((r) => r.data['content_index']), [1, 5]);
    expect(c.offers.keys, [5]);
  });

  test(
      'long negative feed bounds memory and reverse never reissues retired indices',
      () async {
    final api = RevenueApi(frequency: 1000);
    final c = AdOpportunity(AdHostCapabilities.reels,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    for (var i = 1; i <= 400; i++) {
      await c.probe(i, 400, prefetch: false);
    }
    expect(c.retainedBoundaryCount, lessThanOrEqualTo(128));
    for (var i = 400; i >= 1; i--) {
      await c.probe(i, 400, prefetch: false);
    }
    expect(api.calls.length, 400);
  });

  test('new context invalidates slots without changing installation identity',
      () async {
    final api = RevenueApi();
    final c = AdOpportunity(AdHostCapabilities.reels,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    await c.probe(1, 3, prefetch: false);
    AppState.instance.hasValidLocation = true;
    AppState.instance.stateName = 'Fixture State';
    AppState.instance.district = 'Fixture District';
    await c.probe(1, 3, prefetch: false);
    expect(api.calls.length, 2);
    expect(api.calls.last.data['state'], 'Fixture State');
    expect(AppState.instance.deviceId, 'revenue-fixture-install');
  });

  test('installation actor stays stable across login, logout and token refresh',
      () {
    String token(String id, int offset) =>
        'header.${base64Url.encode(utf8.encode(jsonEncode({
                  'user_id': id,
                  'exp': DateTime.now().millisecondsSinceEpoch ~/ 1000 + offset,
                }))).replaceAll('=', '')}.signature';
    AppState.instance.authToken = token('account-a', 300);
    final key = AdRequestContext.key;
    AppState.instance.authToken = token('account-a', 600);
    expect(AdRequestContext.key, key);
    AppState.instance.authToken = token('account-b', 600);
    expect(AdRequestContext.key, key);
    AppState.instance.authToken = null;
    expect(AdRequestContext.key, key);
    AppState.instance.deviceId = 'replacement-installation';
    expect(AdRequestContext.key, isNot(key));
  });

  test(
      'same exposure recovers after three transient failures before dependents',
      () async {
    final api = RevenueApi()..failures = 3;
    var now = DateTime.now();
    final tracker = AdExposureTracker(
        dio: Dio()..httpClientAdapter = api,
        now: () => now,
        wait: (delay) async {
          now = now.add(delay);
        });
    final ad = boundAd();
    final render = tracker.rendered(ad);
    final view = tracker.event(ad, 'viewability',
        values: {'visible_fraction': .8, 'visible_duration_ms': 2000});
    expect(await render, isTrue);
    expect(await view, isTrue);
    expect(api.calls.take(4).every((c) => c.data['event_type'] == 'impression'),
        isTrue);
    expect(
        api.calls.map((c) => c.data['exposure_id']).toSet(), {ad.exposureId});
    expect(api.calls.last.data['event_type'], 'viewability');
    final count = api.calls.length;
    await tracker.rendered(ad);
    expect(api.calls.length, count);
  });

  test('exhausted impression can recover on flush with original queued payload',
      () async {
    final api = RevenueApi()..failures = 9;
    var now = DateTime.now();
    final tracker = AdExposureTracker(
        dio: Dio()..httpClientAdapter = api,
        now: () => now,
        wait: (delay) async {
          now = now.add(delay);
        });
    final ad = boundAd();
    final render = tracker.rendered(ad);
    final dependent = tracker.event(ad, 'video_start', values: {
      'video_duration_ms': 10000,
      'position_ms': 100,
      'watch_time_ms': 100
    });
    expect(await render, isFalse);
    expect(await dependent, isFalse);
    await tracker.flush();
    expect(tracker.acknowledged(ad), isTrue);
    expect(api.calls.last.data['watch_time_ms'], 100);
    expect(api.calls.last.data['event_type'], 'video_start');
  });

  test('terminal error is not retried; expired retained state is pruned',
      () async {
    final api = RevenueApi()
      ..failures = 1
      ..status = 400;
    var now = DateTime.now();
    final tracker = AdExposureTracker(
        dio: Dio()..httpClientAdapter = api,
        now: () => now,
        wait: (_) async {});
    final ad = boundAd();
    expect(await tracker.rendered(ad), isFalse);
    await tracker.flush();
    expect(api.calls.length, 1);
    now = now.add(const Duration(minutes: 6));
    tracker.prune();
    expect(tracker.retainedCount, 0);
    expect(await tracker.rendered(ad), isFalse);
  });

  test('Retry-After is preserved across send rounds and expiry ends recovery',
      () async {
    final api = RevenueApi()
      ..failures = 12
      ..status = 429
      ..retryAfter = '60';
    var now = DateTime.now();
    final delays = <Duration>[];
    final tracker = AdExposureTracker(
        dio: Dio()..httpClientAdapter = api,
        now: () => now,
        wait: (d) async {
          delays.add(d);
          now = now.add(d);
        });
    final ad = boundAd(expiry: now.add(const Duration(seconds: 70)));
    expect(await tracker.rendered(ad), isFalse);
    expect(delays.where((d) => d >= const Duration(seconds: 60)), hasLength(1));
    expect(api.calls.length, lessThanOrEqualTo(2));
  });

  test('small explicit seek and buffering cannot earn watched time', () async {
    final api = RevenueApi();
    final tracker = AdExposureTracker(dio: Dio()..httpClientAdapter = api);
    final ad = boundAd();
    await tracker.rendered(ad);
    final m = AdVideoMeasurement(ad, tracker: tracker);
    final t = DateTime.now();
    void update(int wall, int position, {bool seek = false}) => m.update(
        duration: const Duration(seconds: 10),
        position: Duration(milliseconds: position),
        playing: true,
        active: true,
        discontinuity: seek,
        at: t.add(Duration(milliseconds: wall)));
    update(0, 0);
    update(100, 100);
    update(200, 220, seek: true);
    update(300, 320);
    expect(m.watchTimeMs, 100);
    update(400, 420);
    expect(m.watchTimeMs, 200);
    m.finish();
    await tracker.flush();
    expect(api.calls.last.data['event_type'], 'video_watch');
    expect(api.calls.last.data['watch_time_ms'], 200);
  });

  testWidgets(
      'presentation lease blocks concurrent modals and creator route floating',
      (t) async {
    await t.pumpWidget(const MaterialApp(home: SizedBox()));
    final policy = AdPresentationOwnership();
    final home = MaterialPageRoute<void>(builder: (_) => const SizedBox());
    policy.homeChanged(home, true);
    policy.routeChanged(home);
    expect(policy.floatingAllowed, isTrue);
    final lease = policy.reserveModal();
    expect(lease, isNotNull);
    expect(policy.reserveModal(), isNull);
    expect(policy.floatingAllowed, isFalse);
    policy.releaseModal(lease!);
    policy.homeChanged(home, false);
    expect(policy.floatingAllowed, isFalse);
    policy.routeChanged(
        MaterialPageRoute<void>(builder: (_) => const SizedBox()));
    expect(policy.floatingAllowed, isFalse);
    await t.pump();
  });

  test('selected URLs and optional creative metadata survive copyWith', () {
    final ad = boundAd();
    expect(ad.copyWith().imageUrl, 'https://fixture.invalid/selected.png');
    expect(ad.copyWith().creativeTracking['image_url'], 'base-metadata');
    expect(ad.copyWith().variantId, 'selected-variant');
  });

  Future<void> frames(WidgetTester t) async {
    for (var i = 0; i < 10; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
  }

  testWidgets('article banner sends exact format and actual content context',
      (t) async {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final api = RevenueApi()
      ..imageUrl = await cacheAuditArtwork('revenue-banner', 1200, 300);
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    await t.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: BannerAdSlot(
                placementZone: 'article',
                language: 'en',
                category: 'sports'))));
    await frames(t);
    final request = api.calls.firstWhere((c) => c.path.endsWith('/decision/'));
    expect(request.data['ad_type'], 'banner');
    expect(request.data['placement_zone'], 'article');
    expect(request.data['language'], 'en');
    expect(request.data['category'], 'sports');
    expect(request.data.containsKey('content_index'), isFalse);
    expect(find.text('Learn more'), findsNothing);
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox());
    await frames(t);
  });

  testWidgets('metadata and letterbox do not qualify an offscreen creative',
      (t) async {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final api = RevenueApi();
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    final url = await cacheAuditArtwork('revenue-letterbox', 1200, 300);
    final ad = boundAd(type: 'banner').copyWith(imageUrl: url);
    final scroll = ScrollController();
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Align(
      alignment: Alignment.topLeft,
      child: SizedBox(
          width: 200,
          height: 400,
          child: SingleChildScrollView(
            controller: scroll,
            child: AdViewabilityDetector(
                ad: ad,
                child: Column(children: [
                  const SizedBox(
                      height: 450, child: Text('Metadata is not artwork')),
                  SizedBox(
                      width: 200,
                      height: 200,
                      child:
                          AdCreativeImage(imageUrl: url, fit: BoxFit.contain)),
                ])),
          )),
    ))));
    await frames(t);
    await t.pump(const Duration(seconds: 2));
    await frames(t);
    expect(api.calls, isEmpty);
    scroll.jumpTo(scroll.position.maxScrollExtent);
    await frames(t);
    expect(t.getSize(find.byType(AdPaintedCreative)), const Size(200, 50));
    await t.pump(const Duration(milliseconds: 1100));
    await frames(t);
    expect(api.calls.where((c) => c.data['event_type'] == 'impression'),
        hasLength(1));
    expect(api.calls.where((c) => c.data['event_type'] == 'viewability'),
        hasLength(1));
    await t.pumpWidget(const SizedBox());
    await frames(t);
    scroll.dispose();
  });

  testWidgets('expired prefetched page advances once only when active',
      (t) async {
    var advances = 0;
    final ad =
        boundAd(expiry: DateTime.now().subtract(const Duration(seconds: 1)));
    Widget host(bool active) => MaterialApp(
        home: AdOfferGate(
            ad: ad,
            active: active,
            onUnavailable: () => advances++,
            child: const Text('Ad')));
    await t.pumpWidget(host(false));
    await frames(t);
    expect(advances, 0);
    await t.pumpWidget(host(true));
    await frames(t);
    await t.pumpWidget(host(true));
    await frames(t);
    expect(advances, 1);
    await t.pumpWidget(const SizedBox());
  });
}
