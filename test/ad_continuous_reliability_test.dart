import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/repositories/feed_repository.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/banner_ad_slot.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_revenue_engine_test.dart' show RevenueApi;
import 'spotlight_ad_decision_frequency_test.dart' show DecisionApi;

class IncidentApi implements HttpClientAdapter {
  final decisions = RevenueApi()..sameCreative = true;
  final feed = DecisionApi(1);
  bool empty = false, failing = false;
  int failureStatus = 503;
  DateTime Function() serverNow = DateTime.now;
  int requests = 0;
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? stream, Future<void>? cancel) async {
    if (!o.path.endsWith('/ads/decision/')) {
      if (o.path.endsWith('/ads/event/')) {
        return ResponseBody.fromString(
            jsonEncode({
              'data': {'recorded': true},
              'meta': {},
              'errors': null
            }),
            200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType]
            });
      }
      return feed.fetch(o, stream, cancel);
    }
    requests++;
    if (empty || failing) {
      return ResponseBody.fromString(
          jsonEncode({
            'data': failing
                ? null
                : {
                    'should_show': false,
                    'ads': [],
                    'reason': 'no_eligible_ads'
                  },
            'meta': {},
            'errors': failing ? {'message': 'isolated outage'} : null
          }),
          failing ? failureStatus : 200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType]
          });
    }
    final response = await decisions.fetch(o, stream, cancel);
    final body =
        jsonDecode(await utf8.decoder.bind(response.stream).join()) as Map;
    for (final ad in body['data']['ads'] as List) {
      ad['tracking']['exposure_id'] = 'fixture-offer-$requests';
      ad['tracking']['exposure_expires_at'] =
          serverNow().add(const Duration(minutes: 5)).toIso8601String();
    }
    return ResponseBody.fromString(jsonEncode(body), 200, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType]
    });
  }

  @override
  void close({bool force = false}) {}
}

Future<void> drain() async {
  for (var i = 0; i < 80; i++) {
    await Future<void>.delayed(Duration.zero);
  }
}

class HungIncidentApi extends IncidentApi {
  final release = Completer<void>();
  bool first = true;
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? stream, Future<void>? cancel) async {
    if (first) {
      first = false;
      await release.future;
    }
    return super.fetch(o, stream, cancel);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    SharedPreferences.setMockInitialValues({
      'deviceId': 'unchanged-installation',
      'bookmarkedItemIds': ['reader-bookmark']
    });
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    AppState.instance.deviceId = 'unchanged-installation';
    AppState.instance.authToken = null;
    AppState.instance.isLoggedIn = false;
    AppState.instance.hasValidLocation = false;
  });

  test('502 retries are bounded and recover only on a later valid trigger',
      () async {
    var now = DateTime.now();
    final api = IncidentApi()
      ..failing = true
      ..failureStatus = 502;
    final c = AdOpportunity(AdHostCapabilities.home,
        now: () => now,
        wait: (_) async {},
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    await c.probe(5, 10);
    expect(api.requests, 2,
        reason: 'Only the initial call and one bounded retry');
    for (var i = 0; i < 20; i++) {
      await c.probe(5, 10);
    }
    expect(api.requests, 2, reason: 'Rebuild triggers cannot bypass backoff');
    api.failing = false;
    now = now.add(const Duration(seconds: 35));
    expect(api.requests, 2, reason: 'No autonomous polling');
    await c.probe(5, 10);
    expect(api.requests, 3);
    expect(c.offers[5]!.exposureId, 'fixture-offer-3');
    expect(AppState.instance.deviceId, 'unchanged-installation');
  });

  test('a new visit rechecks empty inventory and retains accepted offers',
      () async {
    final api = IncidentApi()..empty = true;
    final c = AdOpportunity(AdHostCapabilities.home,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    await c.probe(5, 10);
    expect(c.offers, isEmpty);
    api.empty = false;
    await c.probe(5, 10, revisit: true);
    final exposure = c.offers[5]!.exposureId;
    await c.probe(5, 10, revisit: true);
    expect(api.requests, 2);
    expect(c.offers[5]!.exposureId, exposure);
  });

  test('discarded response releases the story for a later visit', () async {
    final api = HungIncidentApi();
    final c = AdOpportunity(AdHostCapabilities.home,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    final pending = c.probe(5, 10);
    await drain();
    await c.probe(6, 10);
    api.release.complete();
    await pending;
    await drain();
    expect(c.offers.containsKey(5), isFalse);
    expect(c.offers[6], isNotNull);
    await c.probe(5, 10);
    expect(c.offers[5], isNotNull);
  });

  test('no-fill is bounded and reevaluated on a later genuine opportunity',
      () async {
    var now = DateTime.now();
    final api = IncidentApi()..empty = true;
    final c = AdOpportunity(AdHostCapabilities.search,
        now: () => now,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    await c.probe(5, 10, prefetch: false);
    api.empty = false;
    await c.probe(5, 10, prefetch: false);
    expect(api.requests, 1, reason: 'No rapid polling of legitimate no-fill');
    now = now.add(const Duration(minutes: 2));
    await c.probe(5, 10, prefetch: false);
    expect(api.requests, 2,
        reason: 'Earlier no-fill must not suppress restored inventory forever');
    expect(c.offers[5], isNotNull);
  });

  test(
      'total request deadline releases single-flight ownership and rejects late completion',
      () async {
    final api = HungIncidentApi();
    final repo = AdRepository.test(
        dio: Dio()..httpClientAdapter = api,
        requestDeadline: const Duration(milliseconds: 500));
    final failed = await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.home, contentIndex: 5);
    expect(failed.hasErrors, true);
    final restored = await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.home, contentIndex: 5);
    expect(restored.data, hasLength(1));
    api.release.complete();
    await drain();
    expect(restored.data!.single.exposureId, 'fixture-offer-1');
  });

  test('expired offer permits a new server exposure without a generation reset',
      () async {
    var now = DateTime.now();
    final api = IncidentApi()..serverNow = () => now;
    final c = AdOpportunity(AdHostCapabilities.home,
        now: () => now,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    await c.probe(5, 10, prefetch: false);
    now = now.add(const Duration(minutes: 6));
    await c.probe(5, 10, prefetch: false);
    expect(api.requests, 2);
    expect(c.offers[5]!.exposureId, 'fixture-offer-2');
  });

  testWidgets(
      'inside article retries a temporary failure on later foreground without losing reader state',
      (t) async {
    final api = IncidentApi()
      ..failing = true
      ..failureStatus = 502;
    api.decisions.imageUrl =
        await cacheAuditArtwork('article-resume', 1200, 300);
    final dio = ApiClient.instance.dio,
        previous = ApiClient.instance.dio.httpClientAdapter;
    dio.httpClientAdapter = api;
    addTearDown(() => dio.httpClientAdapter = previous);
    await t.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: BannerAdSlot(placementZone: 'article', language: 'te'))));
    for (var i = 0; i < 12; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.requests, 1);
    api.failing = false;
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 2100)));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    for (var i = 0; i < 12; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.requests, 2);
    expect(AppState.instance.deviceId, 'unchanged-installation');
    await t.pumpWidget(const SizedBox());
    await t.pump();
  });

  test(
      'Spotlight request failure does not permanently consume a story boundary',
      () async {
    var now = DateTime.now();
    final api = IncidentApi()..failing = true;
    final dio = ApiClient.instance.dio,
        previous = ApiClient.instance.dio.httpClientAdapter;
    dio.httpClientAdapter = api;
    addTearDown(() => dio.httpClientAdapter = previous);
    final c = SpotlightController(
        feedRepository: FeedRepository(),
        adNow: () => now,
        adWait: (_) async {});
    addTearDown(c.dispose);
    await c.loadFeed();
    await drain();
    final before = api.requests;
    api.failing = false;
    // Existing retry policy may wait; return after its bounded window.
    now = now.add(const Duration(seconds: 35));
    c.prefetchNextPageIfNeeded(0);
    await drain();
    expect(api.requests, greaterThan(before));
    expect(c.state.feed.any((item) => item.adBanner != null), true);
  });

  test(
      '100 refreshes and30 controller recreations preserve preferences and independent placements',
      () async {
    var now = DateTime.now();
    final api = IncidentApi()..serverNow = () => now;
    final repo = AdRepository.test(dio: Dio()..httpClientAdapter = api);
    final prefs = await SharedPreferences.getInstance();
    final before = {for (final k in prefs.getKeys()) k: prefs.get(k)};
    var eligible = 0, suppressed = 0;
    for (final host in [AdHostCapabilities.home, AdHostCapabilities.search]) {
      final c = AdOpportunity(host,
          repository: repo, now: () => now, wait: (_) async {});
      for (var cycle = 0; cycle < 100; cycle++) {
        api.empty = cycle % 5 == 0;
        c.reset();
        await c.probe(5, 25, prefetch: false);
        if (api.empty) {
          expect(c.offers, isEmpty);
          suppressed++;
          api.empty = false;
          final count = api.requests;
          await c.probe(5, 25, prefetch: false);
          expect(api.requests, count);
          now = now.add(const Duration(seconds: 61));
          await c.probe(5, 25, prefetch: false);
        }
        expect(c.offers[5], isNotNull);
        eligible++;
        expect(c.retainedBoundaryCount, lessThanOrEqualTo(128));
      }
      c.dispose();
    }
    for (var cycle = 0; cycle < 30; cycle++) {
      // Controller recreation, explicitly not an Android process restart.
      final c = AdOpportunity(AdHostCapabilities.home,
          repository: repo, now: () => now);
      await c.probe(5, 25, prefetch: false);
      expect(c.offers[5], isNotNull);
      c.dispose();
      eligible++;
    }
    final after = {for (final k in prefs.getKeys()) k: prefs.get(k)};
    expect(after, before);
    expect(AppState.instance.deviceId, 'unchanged-installation');
    final result = {
      'scope':
          'controlled Flutter controllers/adapter; not native or real backend delivery',
      'refresh_cycles_per_host': 100,
      'hosts': ['home_inline', 'search_inline'],
      'controller_recreations': 30,
      'eligible_offers': eligible,
      'controlled_no_fill': suppressed,
      'recovered_no_fill': 40,
      'unexpected_suppression': 0,
      'preferences_unchanged': true,
      'installation_unchanged': true,
      'backend_requests': api.requests
    };
    final dir = Directory(const String.fromEnvironment(
        'ADS_ACCEPTANCE_REPORT_DIR',
        defaultValue: 'build/reports/ads-continuous-reliability-20261130'));
    dir.createSync(recursive: true);
    File('${dir.path}/flutter-long-cycles.json')
        .writeAsStringSync(jsonEncode(result));
  });
}
