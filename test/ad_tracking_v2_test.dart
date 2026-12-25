import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/core/ads/ad_video_measurement.dart';
import 'package:vaaradhi/core/ads/ad_insertion.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';

int _nextOffer = 0;
Map<String, dynamic> _offer(
        {String id = 'ad-1',
        String? exposure,
        String type = 'banner',
        String zone = 'feed',
        DateTime? expires}) =>
    {
      'id': id,
      'ad_type': type,
      'placement_zone': zone,
      'image_url': 'https://cdn.test/selected-variant.jpg',
      'video_url': type == 'video' ? 'https://cdn.test/selected.mp4' : null,
      'destination_url': 'https://advertiser.test/selected',
      'display_frequency': 5,
      'tracking': {
        'tracking_version': 2,
        'exposure_id': exposure ?? 'offer-${_nextOffer++}',
        'exposure_expires_at':
            (expires ?? DateTime.now().add(const Duration(minutes: 4)))
                .toIso8601String(),
        'variant_id': 'variant-a',
        'creative': {'image_url': 'https://cdn.test/base-should-not-win.jpg'},
      },
    };
AdBanner _ad(
        {String type = 'banner', String zone = 'feed', DateTime? expires}) =>
    AdBanner.fromJson(_offer(type: type, zone: zone, expires: expires))
        .copyWith(
            deliveryDeviceId: AppState.instance.deviceId,
            deliveryContextKey: AdRequestContext.key);

class _Api implements HttpClientAdapter {
  final calls = <RequestOptions>[];
  int status = 200;
  bool recorded = true;
  String? retryAfter;
  List<dynamic> offers = [];
  bool show = true;
  Completer<void>? impressionGate;
  ResponseBody body(dynamic data, {int? code}) => ResponseBody.fromString(
          jsonEncode({
            'data': data,
            'meta': {},
            'errors': status >= 400
                ? {
                    'message': 'An error occurred.',
                    'details': {
                      'exposure_id': ['Exposure expired or placement changed.']
                    }
                  }
                : null
          }),
          code ?? status,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
            if (retryAfter != null) 'retry-after': [retryAfter!]
          });
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? request,
      Future<void>? cancel) async {
    calls.add(o);
    if (o.path.endsWith('/decision/')) {
      return body({
        'should_show': show,
        'ads': offers,
        'tracking': {'impression_endpoint': '/api/v1/ads/event/'},
        'fallback': {'enabled': false, 'provider': null, 'ad_unit': null}
      });
    }
    if (o.path == '/api/v1/ads/') return body(offers);
    if (o.data is Map && o.data['event_type'] == 'impression') {
      await impressionGate?.future;
    }
    return body({
      'recorded': recorded,
      'destination_url': 'https://advertiser.test/BOUND'
    });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Api api;
  late Dio dio;
  late HttpClientAdapter previous;
  final app = AppState.instance;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    app.deviceId = 'stable-installation';
    app.hasValidLocation = false;
    app.authToken = null;
    app.isLoggedIn = false;
    await app.setContentLanguage(null);
    api = _Api();
    dio = Dio(BaseOptions(baseUrl: 'https://test.invalid'))
      ..httpClientAdapter = api;
    previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = previous;
    dio.close();
  });

  test(
      'decision v2 uses stable installation, real location and content context',
      () async {
    app.hasValidLocation = true;
    app.stateName = 'Telangana';
    app.district = 'Suryapet';
    app.city = 'unknown';
    app.subdistrict = 'null';
    app.village = 'all';
    api.offers = [_offer()];
    final result = await AdRepository.test(dio: dio).decision(
        placementZone: 'feed',
        slot: 'spotlight_inline',
        contentIndex: 5,
        lang: 'te',
        category: 'sports');
    final r = api.calls.single;
    expect(r.headers['X-Device-ID'], 'stable-installation');
    expect(r.data, {
      'tracking_version': 2,
      'placement_zone': 'feed',
      'limit': 1,
      'slot': 'spotlight_inline',
      'content_index': 5,
      'language': 'te',
      'category': 'sports',
      'state': 'Telangana',
      'district': 'Suryapet'
    });
    expect(result.data!.single.exposureId, isNotEmpty);
    expect(
        result.data!.single.imageUrl, 'https://cdn.test/selected-variant.jpg');
    expect(result.data!.single.decisionContentIndex, 5);
  });
  test(
      'unknown language/category/location omitted; decision and list parse separately',
      () async {
    api.offers = [_offer()];
    final repo = AdRepository.test(dio: dio);
    await repo.decision(
        placementZone: 'feed', lang: 'all', category: 'Unknown category');
    expect(api.calls.single.data.keys,
        unorderedEquals(['tracking_version', 'placement_zone', 'limit']));
    final listed = await repo.getAds();
    expect(listed.data, hasLength(1));
    expect(api.calls.last.queryParameters['tracking_version'], 2);
    expect(api.calls.last.queryParameters.containsKey('lang'), isFalse);
  });
  test('no-store: later requests get new offers, not a cached ID/base creative',
      () async {
    final repo = AdRepository.test(dio: dio);
    api.offers = [_offer(exposure: 'one')];
    expect((await repo.getAds()).data!.single.exposureId, 'one');
    api.offers = [_offer(exposure: 'two')];
    expect((await repo.getAds()).data!.single.exposureId, 'two');
    expect(api.calls, hasLength(2));
    expect((await SharedPreferences.getInstance()).getKeys(),
        isNot(contains('ad_offers')));
  });
  test('malformed offers cannot borrow legacy format or zone defaults',
      () async {
    final repo = AdRepository.test(dio: dio);
    for (final raw in [
      _offer()..remove('ad_type'),
      _offer()..remove('placement_zone'),
      _offer()..['id'] = '',
      _offer()..['id'] = '   ',
    ]) {
      api.offers = [raw];
      expect((await repo.decision(placementZone: 'feed')).data, isEmpty);
      expect((await repo.getAds()).data, isEmpty);
    }
  });
  test('unknown targeting placeholders are omitted, not campaign context',
      () async {
    final repo = AdRepository.test(dio: dio);
    for (final placeholder in ['any', 'none', 'null', 'unknown', 'all']) {
      await repo.decision(
          placementZone: 'feed', lang: 'und', category: placeholder);
      expect(api.calls.last.data.containsKey('category'), isFalse);
      expect(api.calls.last.data.containsKey('language'), isFalse);
    }
  });
  test('slot decisions never infer content language from reader preference',
      () async {
    await app.setContentLanguage('te');
    final repo = AdRepository.test(dio: dio);
    await repo.decision(
        placementZone: 'video_feed', slot: 'reels_inline', contentIndex: 5);
    expect(api.calls.last.data.containsKey('language'), isFalse);
    await repo.decision(placementZone: 'feed', lang: '', contentIndex: 5);
    expect(api.calls.last.data.containsKey('language'), isFalse);
    await repo.decision(placementZone: 'feed', lang: 'en', contentIndex: 5);
    expect(api.calls.last.data['language'], 'en');
  });
  test('changing language away and back cannot revive an old offer', () async {
    final offer = _ad();
    final tracker = AdExposureTracker(dio: dio);
    expect(tracker.valid(offer), isTrue);
    await app.setContentLanguage('te');
    expect(tracker.valid(offer), isFalse);
    await app.setContentLanguage(null);
    expect(tracker.valid(offer), isFalse);
  });
  test('expired optional reader token uses guest delivery', () async {
    final payload = base64Url.encode(utf8.encode(jsonEncode({
      'exp': DateTime.now()
              .subtract(const Duration(minutes: 1))
              .millisecondsSinceEpoch ~/
          1000
    })));
    app.authToken = 'header.$payload.signature';
    await AdRepository.test(dio: dio).decision(placementZone: 'feed');
    expect(api.calls.single.extra['ads_guest'], isTrue);
    expect(api.calls.single.headers['X-Device-ID'], 'stable-installation');
  });
  test(
      'empty, unsupported, wrong-zone, missing-v2 and expired offers hide the slot',
      () async {
    final repo = AdRepository.test(dio: dio);
    for (final raw in [
      _offer(type: 'future_scene'),
      _offer(zone: 'article'),
      _offer()..remove('tracking'),
      _offer(expires: DateTime.now().subtract(const Duration(seconds: 1)))
    ]) {
      api.offers = [raw];
      expect((await repo.decision(placementZone: 'feed')).data, isEmpty);
    }
    api.offers = [_offer()];
    api.show = false;
    expect((await repo.decision(placementZone: 'feed')).data, isEmpty);
  });
  test(
      '400 details are readable and no downgrade/automatic unchanged retry occurs',
      () async {
    api.status = 400;
    final result =
        await AdRepository.test(dio: dio).decision(placementZone: 'feed');
    expect(result.errorMessage, contains('Exposure expired'));
    expect(api.calls, hasLength(1));
    expect(api.calls.single.data['tracking_version'], 2);
  });
  test('list/decision 429 respects Retry-After', () async {
    api.status = 429;
    api.retryAfter = '90';
    final repo = AdRepository.test(dio: dio);
    await repo.getAds();
    await repo.decision(placementZone: 'feed');
    expect(api.calls, hasLength(1));
  });
  test(
      'click waits for impression acknowledgement; rapid taps do not duplicate',
      () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad();
    api.impressionGate = Completer<void>();
    final impression = tracker.rendered(ad);
    final firstClick = tracker.click(ad);
    final rapidClick = tracker.click(ad);
    await Future<void>.delayed(Duration.zero);
    expect(api.calls.where((r) => r.path.endsWith('click-through/')), isEmpty);
    api.impressionGate!.complete();
    expect(await impression, isTrue);
    expect((await firstClick)!.path, '/BOUND');
    expect(await rapidClick, isNull);
    expect(api.calls.map((r) => r.data['event_type'] ?? 'click-through'),
        ['impression', 'click-through']);
    expect(api.calls.last.data, {'exposure_id': ad.exposureId});
  });
  test(
      'recorded false acknowledges; rebuilding same exposure does not add impressions',
      () async {
    api.recorded = false;
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad();
    expect(await tracker.rendered(ad), isTrue);
    expect(await tracker.rendered(ad.copyWith()), isTrue);
    expect(await tracker.click(ad), isNotNull);
    expect(api.calls.where((r) => r.data['event_type'] == 'impression'),
        hasLength(1));
    final fresh = _ad();
    await tracker.rendered(fresh);
    expect(api.calls.where((r) => r.data['event_type'] == 'impression'),
        hasLength(2));
  });
  test('click before render and changed-variant substitution fail closed',
      () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad();
    expect(await tracker.click(ad), isNull);
    await tracker.rendered(ad);
    expect(
        await tracker
            .rendered(ad.copyWith(imageUrl: 'https://cdn.test/OTHER.jpg')),
        isFalse);
    expect(
        await tracker.click(ad.copyWith(destinationUrl: 'https://evil.test')),
        isNull);
    expect(api.calls, hasLength(1));
  });
  test(
      'expired offers or changed device/location/context do not send telemetry',
      () async {
    var time = DateTime.now();
    final tracker = AdExposureTracker(dio: dio, now: () => time);
    final ad = _ad(expires: time.add(const Duration(seconds: 20)));
    time = time.add(const Duration(seconds: 16));
    expect(await tracker.rendered(ad), isFalse);
    final current = _ad();
    app.deviceId = 'different';
    expect(await tracker.rendered(current), isFalse);
    app.deviceId = 'stable-installation';
    app.hasValidLocation = true;
    expect(await tracker.rendered(current), isFalse);
    expect(api.calls, isEmpty);
  });
  test('login/logout keeps installation identity during an exposure', () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad();
    await tracker.rendered(ad);
    app.isLoggedIn = true;
    app.isLoggedIn = false;
    await tracker.event(ad, 'skip');
    expect(api.calls.map((r) => r.headers['X-Device-ID']).toSet(),
        {'stable-installation'});
  });
  test('transient same-event retries are bounded; validation failures terminal',
      () async {
    final delays = <Duration>[];
    final tracker = AdExposureTracker(
        dio: dio,
        wait: (d) async {
          delays.add(d);
        });
    api.status = 503;
    final ad = _ad();
    expect(await tracker.rendered(ad), isFalse);
    // Approved recovery policy: three bounded transport rounds, same exposure
    // and immutable payload, rather than permanently latching after round one.
    expect(api.calls, hasLength(AdExposureTracker.maxAutomaticEventAttempts));
    expect(api.calls.map((r) => jsonEncode(r.data)).toSet(), hasLength(1));
    expect(
        api.calls.map((r) => r.data['exposure_id']).toSet(), {ad.exposureId});
    expect(delays, hasLength(AdExposureTracker.maxAutomaticEventAttempts - 1));
    api.calls.clear();
    api.status = 400;
    final invalid = _ad();
    await tracker.rendered(invalid);
    await tracker.click(invalid);
    expect(api.calls, hasLength(1));
  });
  test('expired retries stop instead of generating a replacement exposure',
      () async {
    var time = DateTime.now();
    final tracker = AdExposureTracker(
        dio: dio,
        now: () => time,
        wait: (d) async {
          time = time.add(const Duration(minutes: 10));
        });
    api.status = 503;
    await tracker.rendered(_ad());
    expect(api.calls, hasLength(1));
  });
  test('video seek to the end, paused and background time cannot complete',
      () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad(type: 'video');
    await tracker.rendered(ad);
    final m = AdVideoMeasurement(ad, tracker: tracker);
    final t = DateTime.now();
    m.update(
        duration: const Duration(seconds: 20),
        position: Duration.zero,
        playing: true,
        active: true,
        at: t);
    m.update(
        duration: const Duration(seconds: 20),
        position: const Duration(seconds: 1),
        playing: true,
        active: true,
        at: t.add(const Duration(seconds: 1)));
    m.update(
        duration: const Duration(seconds: 20),
        position: const Duration(seconds: 20),
        playing: true,
        active: true,
        at: t.add(const Duration(seconds: 2)));
    m.update(
        duration: const Duration(seconds: 20),
        position: const Duration(seconds: 20),
        playing: false,
        active: false,
        at: t.add(const Duration(minutes: 2)));
    m.finish();
    m.finish();
    await tracker.flush();
    expect(m.watchTimeMs, 1000);
    expect(api.calls.any((r) => r.data['event_type'] == 'video_complete'),
        isFalse);
    expect(api.calls.where((r) => r.data['event_type'] == 'video_watch'),
        hasLength(1));
  });
  test(
      'real video progression sends ordered, monotonic milestones and one final watch',
      () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad(type: 'video');
    await tracker.rendered(ad);
    final m = AdVideoMeasurement(ad, tracker: tracker);
    final t = DateTime.now();
    for (var i = 0; i <= 80; i++) {
      m.update(
          duration: const Duration(seconds: 20),
          position: Duration(milliseconds: i * 250),
          playing: true,
          active: true,
          at: t.add(Duration(milliseconds: i * 250)));
    }
    m.finish();
    m.finish();
    await tracker.flush();
    final video = api.calls
        .where((r) => '${r.data['event_type']}'.startsWith('video_'))
        .toList();
    expect(video.map((r) => r.data['event_type']), [
      'video_start',
      'video_25',
      'video_50',
      'video_75',
      'video_complete',
      'video_watch'
    ]);
    final watch = video.map((r) => r.data['watch_time_ms'] as int).toList();
    expect(watch, orderedEquals([...watch]..sort()));
    expect(watch.last, 20000);
    expect(video.every((r) => r.data['video_duration_ms'] == 20000), isTrue);
  });
  test('actual failure can report video_error before an impression', () async {
    final tracker = AdExposureTracker(dio: dio);
    final ad = _ad(type: 'video');
    AdVideoMeasurement(ad, tracker: tracker).failed();
    await tracker.flush();
    expect(api.calls.single.data['event_type'], 'video_error');
  });
  test(
      'one v2 list offer occupies one slot; positive decisions do not double-space',
      () {
    final offered = _ad();
    final list = insertAdsIntoFeed(
        contentItems: List.generate(30, (i) => i), eligibleAds: [offered]);
    expect(list.where((i) => i.isAd), hasLength(1));
    final decision =
        offered.copyWith(decisionContentIndex: 3, displayFrequency: 100);
    final placed = insertAdsIntoFeed(
        contentItems: List.generate(8, (i) => i), eligibleAds: [decision]);
    expect(placed.indexWhere((i) => i.isAd), 3);
  });

  Future<void> frames(WidgetTester tester) async {
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 20));
    }
  }

  testWidgets(
      'placeholder visibility is not a render; painted creative qualifies once',
      (tester) async {
    final ad = _ad();
    Widget host(bool painted) => MaterialApp(
            home: Scaffold(
                body: AdViewabilityDetector(
          ad: ad,
          child: SizedBox(
              width: 200,
              height: 100,
              child: painted
                  ? const AdPaintedCreative(
                      child: ColoredBox(color: Colors.green))
                  : const ColoredBox(color: Colors.grey)),
        )));
    await tester.pumpWidget(host(false));
    await frames(tester);
    await tester.pump(const Duration(seconds: 3));
    await frames(tester);
    expect(api.calls, isEmpty);
    await tester.pumpWidget(host(true));
    await frames(tester);
    await tester.pump(const Duration(milliseconds: 1100));
    await frames(tester);
    expect(api.calls.where((r) => r.data['event_type'] == 'impression'),
        hasLength(1));
    expect(api.calls.where((r) => r.data['event_type'] == 'viewability'),
        hasLength(1));
    await tester.pumpWidget(host(true));
    await frames(tester);
    expect(api.calls.where((r) => r.data['event_type'] == 'impression'),
        hasLength(1));
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 1));
  });
  testWidgets('video viewability needs two continuous foreground seconds',
      (tester) async {
    final ad = _ad(type: 'video');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: AdViewabilityDetector(
      ad: ad,
      child: const SizedBox(
          width: 200,
          height: 100,
          child: AdPaintedCreative(child: ColoredBox(color: Colors.green))),
    ))));
    await frames(tester);
    await tester.pump(const Duration(milliseconds: 1100));
    expect(
        api.calls.any((r) => r.data['event_type'] == 'viewability'), isFalse);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump(const Duration(seconds: 3));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump(const Duration(milliseconds: 1100));
    await frames(tester);
    expect(
        api.calls.any((r) => r.data['event_type'] == 'viewability'), isFalse);
    await tester.pump(const Duration(milliseconds: 1000));
    await frames(tester);
    expect(api.calls.where((r) => r.data['event_type'] == 'viewability'),
        hasLength(1));
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 1));
  });
}
