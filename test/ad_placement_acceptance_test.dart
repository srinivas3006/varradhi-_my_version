import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player_platform_interface/video_player_platform_interface.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/core/ads/ad_insertion.dart';
import 'package:vaaradhi/core/ads/ad_presentation_ownership.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/media/video_player_widget.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/screens/splash_screen.dart';
import 'package:vaaradhi/screens/home_screen.dart';
import 'package:vaaradhi/services/analytics_queue.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_banner_widget.dart';
import 'package:vaaradhi/widgets/ads/ad_edge_extension.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/floating_three_d_ad.dart';
import 'package:vaaradhi/widgets/ads/home_bottom_sticky_ad.dart';
import 'package:vaaradhi/widgets/ads/home_top_ad_strip.dart';
import 'package:vaaradhi/widgets/ads/interstitial_ad_overlay.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/ads/unified_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/video_ad_card.dart';
import 'package:vaaradhi/widgets/ads/video_feed_ad_page.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;
import 'ad_phase2_video_test.dart' show ControlledPlayer;
import 'ad_revenue_engine_test.dart' show RevenueApi;

const out =
    'build/reports/ads-continuous-reliability-20261130/placement-regression';
final geometry = <Map<String, dynamic>>[];
final payloads = <Map<String, dynamic>>[];

class PlacementApi implements HttpClientAdapter {
  PlacementApi({this.type, this.zone});
  final String? type, zone;
  String imageUrl = '';
  final calls = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? b, Future<void>? c) async {
    calls.add(o);
    final q = o.data is Map ? o.data as Map : o.queryParameters;
    return ResponseBody.fromString(
        jsonEncode({
          'data': o.path.endsWith('/decision/')
              ? {
                  'should_show': true,
                  'ads': [
                    {
                      'id': 'controlled-ad-${calls.length}',
                      'ad_type': type ??
                          q['ad_type'] ??
                          (q['supported_ad_types'] as List?)?.first ??
                          'banner',
                      'placement_zone': zone ?? q['placement_zone'],
                      'image_url': imageUrl,
                      'tracking': {
                        'tracking_version': 2,
                        'exposure_id': 'controlled-${calls.length}',
                        'exposure_expires_at': DateTime.now()
                            .add(const Duration(minutes: 5))
                            .toIso8601String()
                      }
                    }
                  ]
                }
              : o.path == '/api/v1/ads/event/'
                  ? {'recorded': true}
                  : [],
          'meta': {},
          'errors': null
        }),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

AdRepository repository(PlacementApi api,
        {String? verified, String base = 'https://controlled.invalid'}) =>
    AdRepository.test(
        dio: Dio(BaseOptions(baseUrl: base))..httpClientAdapter = api,
        verifiedCapabilityOrigin: verified);

Widget hostWidget(AdHostCapabilities host, AdBanner ad) {
  switch (host.id) {
    case 'splash_single':
      return SplashAdOverlay(
          ad: ad,
          onTap: () {},
          onSkip: () {},
          onComplete: () {},
          onFailed: () {});
    case 'article_exit':
      return InterstitialAdScreen(ad: ad);
    case 'spotlight_inline':
      return SpotlightAdPage(
          ad: ad,
          active: true,
          exposureKey: ad.exposureId,
          onClose: () {},
          content: const ColoredBox(
              color: Color(0xffeeeeee),
              child: Center(child: Text('Controlled reading context'))));
    case 'reels_inline':
    case 'shorts_inline':
      if (ad.isBanner) {
        return VideoFeedContent(
            banner: ad,
            active: true,
            exposureKey: host.id,
            child: const ColoredBox(color: Colors.blueGrey));
      }
      return VideoFeedAdPage(ad: ad, active: true, onSkip: () {});
    case 'home_top_single':
      return SingleChildScrollView(
          child: HomeTopAdStrip(ad: ad, onClose: () {}));
    case 'home_bottom_sticky':
      return Align(
          alignment: Alignment.bottomCenter,
          child: BottomStickyAdBanner(ad: ad, placementZone: 'feed'));
    case 'global_corner':
      return Align(
          alignment: Alignment.bottomRight,
          child: FloatingThreeDAd(
              ad: ad, onClose: () {}, style: ThreeDAdStyle.cube));
    case 'banner':
    case 'utility_banner':
      return SingleChildScrollView(
          child: AdBannerWidget(ad: ad, placementZone: host.zone));
    default:
      return SingleChildScrollView(
          child: UnifiedAdWidget(ad: ad, placementZone: host.zone));
  }
}

Future<void> capture(WidgetTester t, String name) async {
  await t.runAsync(() async {
    final image = await t
        .renderObject<RenderRepaintBoundary>(find.byKey(const Key('capture')))
        .toImage();
    final data = await image.toByteData(format: ui.ImageByteFormat.png);
    Directory('$out/screenshots').createSync(recursive: true);
    File('$out/screenshots/$name.png')
        .writeAsBytesSync(data!.buffer.asUint8List());
    image.dispose();
  });
}

List<Map<String, dynamic>> paintedImages() => find
        .byType(RawImage)
        .evaluate()
        .where((e) => (e.widget as RawImage).image != null)
        .map((e) {
      final raw = e.widget as RawImage;
      final box = (e.renderObject! as RenderBox).size;
      final source =
          Size(raw.image!.width.toDouble(), raw.image!.height.toDouble());
      final fitted = applyBoxFit(raw.fit ?? BoxFit.scaleDown, source, box);
      return <String, dynamic>{
        'source': [source.width, source.height],
        'box': [box.width, box.height],
        'painted': [fitted.destination.width, fitted.destination.height],
        'fit': raw.fit.toString(),
        'transformed_cube_bounds':
            'local face dimensions; projected polygon requires separate check'
      };
    }).toList();

Future<void> render(WidgetTester t, Widget child, Size size) async {
  await t.binding.setSurfaceSize(size);
  await t.pumpWidget(MaterialApp(
      home: RepaintBoundary(
          key: const Key('capture'),
          child: MediaQuery(
              data: MediaQueryData(
                  size: size,
                  padding: const EdgeInsets.only(top: 28, bottom: 24)),
              child: Scaffold(body: child)))));
  for (var i = 0; i < 4; i++) {
    await t.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late HttpClientAdapter previousApi;
  late VideoPlayerPlatform previousPlayer;
  setUpAll(() async {
    for (final family in [
      'Mandali',
      'Roboto',
      'Mandali_regular',
      'Ramabhadra_regular'
    ]) {
      await (FontLoader(family)
            ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
          .load();
    }
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
  });
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'placement-fixture-install';
    AppState.instance.authToken = null;
    AppState.instance.isLoggedIn = false;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => Directory.systemTemp.path);
    previousApi = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = fixture.TraceApi();
    previousPlayer = VideoPlayerPlatform.instance;
    VideoPlayerPlatform.instance = ControlledPlayer(const Size(1080, 1920));
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = previousApi;
    VideoPlayerPlatform.instance = previousPlayer;
  });
  tearDownAll(() {
    Directory(out).createSync(recursive: true);
    File('$out/responsive-geometry.json').writeAsStringSync(
        const JsonEncoder.withIndent('  ').convert(geometry));
    File('$out/request-payloads.json').writeAsStringSync(
        const JsonEncoder.withIndent('  ').convert(payloads));
  });

  testWidgets('video feed banners stay above playback without adding a swipe',
      (t) async {
    final banner = fixture
        .offer('banner', 'video_feed', destination: '')
        .copyWith(imageUrl: await cacheAuditArtwork('banner', 1200, 400));
    final video = fixture.offer('video', 'video_feed');
    final layout = VideoFeedLayout([
      const FeedPresentationItem.content('first', stableKey: '1'),
      FeedPresentationItem.ad(video, stableKey: 'video'),
      const FeedPresentationItem.content('second', stableKey: '2'),
      FeedPresentationItem.ad(banner, stableKey: 'banner'),
      const FeedPresentationItem.content('third', stableKey: '3'),
    ]);
    expect(layout.pages, ['first', video, 'second', 'third']);
    expect(layout.banners, {2: banner});
    const player = Key('playing_reel');
    await render(
        t,
        VideoFeedContent(
            banner: layout.banners[2],
            active: true,
            exposureKey: 'reel_2',
            child: const ColoredBox(key: player, color: Colors.blue)),
        const Size(360, 800));
    final before = t.element(find.byKey(player));
    final bounds = t.getRect(find.byType(AdBannerWidget));
    expect(bounds.left, greaterThanOrEqualTo(52));
    expect(bounds.bottom, lessThan(180));
    expect(find.byKey(const Key('video_feed_ad_skip')), findsNothing);
    await t.tap(find.byKey(const Key('video_feed_banner_close')));
    await t.pump();
    expect(find.byType(AdBannerWidget), findsNothing);
    expect(t.element(find.byKey(player)), same(before));
    await t.pumpWidget(const SizedBox.shrink());
    await t.binding.setSurfaceSize(null);
  });

  for (final spec in [
    (const Size(361, 800), 1200, 800, false),
    (const Size(320, 568), 1200, 525, true),
    (const Size(412, 915), 900, 1600, true),
    (const Size(800, 360), 1200, 800, true),
  ]) {
    testWidgets('Spotlight listing fits artwork and keeps Skip at ${spec.$1}',
        (t) async {
      final url = await cacheAuditArtwork('listing', spec.$2, spec.$3);
      final ad = fixture
          .offer('local_listing', 'feed',
              destination: spec.$4 ? 'https://example.org' : '')
          .copyWith(
            imageUrl: url,
            title: spec.$4 ? 'Local business' : 'Sponsored',
            area: spec.$4 ? 'Hyderabad' : 'unknown',
          );
      var closed = 0;
      await render(
          t,
          SpotlightAdPage(
              ad: ad,
              active: true,
              exposureKey: ad.exposureId,
              onClose: () => closed++),
          spec.$1);
      expect(find.byType(AdEdgeExtension), findsNothing);
      expect(find.text('Sponsored'), findsOneWidget);
      final card = t.getRect(find.byKey(const Key('spotlight_listing_card')));
      final art = t.getRect(find.byType(RawImage));
      expect(art.width / art.height, closeTo(spec.$2 / spec.$3, .001));
      expect(card.contains(art.topLeft), isTrue);
      expect(card.contains(art.bottomRight), isTrue);
      expect(card.top, greaterThan(t.getBottomLeft(find.text('Skip')).dy));
      expect(card.bottom, lessThan(spec.$1.height - 24));
      if (spec.$4) {
        final info = t.getRect(find.byKey(const Key('local_listing_identity')));
        if (spec.$1.width > spec.$1.height) {
          expect(info.left - art.right, closeTo(6, .1));
          expect(art.height, greaterThan(200));
        } else {
          expect(info.top - art.bottom, closeTo(6, .1));
        }
        expect(find.text('Local business'), findsOneWidget);
      } else {
        expect(card.height - art.height, closeTo(12, .1));
      }
      expect(t.takeException(), isNull);
      await capture(t, 'listing-${spec.$1.width.toInt()}');
      await t.tap(find.text('Skip'));
      await t.pump();
      expect(closed, 1);
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump(const Duration(seconds: 1));
      await t.binding.setSurfaceSize(null);
    });
  }

  for (final spec in [
    (const Size(361, 800), 660, 1262, false),
    (const Size(320, 568), 1200, 628, true),
    (const Size(800, 360), 1200, 628, true),
  ]) {
    testWidgets(
        'Spotlight native keeps dark surround and whole image at ${spec.$1}',
        (t) async {
      final url = await cacheAuditArtwork('native', spec.$2, spec.$3);
      final ad = fixture
          .offer('native', 'feed',
              destination: spec.$4 ? 'https://example.org' : '')
          .copyWith(
            imageUrl: url,
            title: spec.$4 ? 'Example business' : 'Sponsored',
          );
      var closed = 0;
      await render(
          t,
          SpotlightAdPage(
              ad: ad,
              active: true,
              exposureKey: ad.exposureId,
              onClose: () => closed++),
          spec.$1);
      final background = find.byKey(const Key('spotlight_artwork_background'));
      expect(t.widget<ColoredBox>(background).color, const Color(0xff13212b));
      expect(t.getSize(background), spec.$1);
      expect(find.byType(AdEdgeExtension), findsNothing);
      expect(find.text('Sponsored'), findsOneWidget);
      expect(find.byType(AdViewabilityDetector), findsOneWidget);
      final surface = find.byKey(const Key('spotlight_native_card'));
      expect(t.widget<Material>(surface).color, const Color(0xff1c303e));
      final card = t.getRect(surface);
      final art = t.getRect(find.byType(RawImage));
      expect(art.width / art.height, closeTo(spec.$2 / spec.$3, .001));
      expect(card.contains(art.topLeft), isTrue);
      expect(card.contains(art.bottomRight), isTrue);
      expect(card.top, greaterThan(t.getBottomLeft(find.text('Skip')).dy));
      expect(card.bottom, lessThan(spec.$1.height - 24));
      if (spec.$4) {
        expect(find.text('Example business'), findsOneWidget);
        expect(find.text('example.org'), findsOneWidget);
      } else {
        expect(card.height - art.height, closeTo(12, .1));
        expect(art.width, greaterThan(320));
      }
      expect(t.takeException(), isNull);
      await capture(t, 'native-${spec.$1.width.toInt()}');
      await t.tap(find.text('Skip'));
      await t.pump();
      expect(closed, 1);
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump(const Duration(seconds: 1));
      await t.binding.setSurfaceSize(null);
    });
  }

  testWidgets('failed native artwork advances only once after activation',
      (t) async {
    final ad =
        fixture.offer('native', 'feed', destination: '').copyWith(imageUrl: '');
    var closes = 0;
    Widget page(bool active) => SpotlightAdPage(
        ad: ad,
        active: active,
        exposureKey: ad.exposureId,
        onClose: () => closes++);
    await render(t, page(false), const Size(361, 800));
    expect(closes, 0);
    await render(t, page(true), const Size(361, 800));
    await render(t, page(true), const Size(361, 800));
    expect(closes, 1);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });

  for (final host in AdHostCapabilities.all) {
    test('${host.id} exact zone and exclusive host selector', () async {
      final api = PlacementApi();
      final repo = repository(api, verified: 'https://controlled.invalid');
      final result = await repo.decision(
          placementZone: host.zone,
          host: host,
          slot: host.id,
          contentIndex: host.indexed ? 7 : null);
      expect(result.data, hasLength(1));
      expect(api.calls, hasLength(1));
      final q = api.calls.single.data as Map;
      expect(q['placement_zone'], host.zone);
      expect(q['tracking_version'], 2);
      expect(
          api.calls.single.headers['X-Device-ID'], 'placement-fixture-install');
      expect(q.containsKey('language'), false);
      payloads.add({
        'host': host.id,
        'capability_enabled': true,
        'method': 'POST',
        'path': '/api/v1/ads/decision/',
        'body': Map<String, dynamic>.from(q)
      });
      if (host.formats.length == 1) {
        expect(q['ad_type'], host.formats.single);
        expect(q.containsKey('supported_ad_types'), false);
      } else {
        expect(q['supported_ad_types'], host.formats.toList());
        expect(q.containsKey('ad_type'), false);
      }
      for (final type in host.formats) {
        final selectedApi = PlacementApi(type: type);
        final selected = await repository(selectedApi,
                verified: 'https://controlled.invalid')
            .decision(
                placementZone: host.zone,
                host: host,
                slot: host.id,
                contentIndex: host.indexed ? 7 : null);
        expect(selected.data!.single.adType, type);
      }
    });
  }
  for (final verified in <String?>[
    null,
    '',
    'https://other.invalid',
    'http://controlled.invalid',
    'https://controlled.invalid/path',
    'https://controlled.invalid?x=1'
  ]) {
    test('unverified origin $verified never enables capability on HTTP 200',
        () async {
      final api = PlacementApi();
      final repo = repository(api, verified: verified);
      expect(repo.hostCapabilityV1Enabled, false);
      await repo.decision(placementZone: 'feed', host: AdHostCapabilities.home);
      expect((api.calls.single.data as Map).containsKey('supported_ad_types'),
          false);
    });
  }
  test(
      'GET remains unchanged and explicit exact selector overrides multi-format',
      () async {
    final api = PlacementApi();
    final repo = repository(api, verified: 'https://controlled.invalid');
    await repo.getAds();
    expect(api.calls.single.method, 'GET');
    expect(api.calls.single.queryParameters.containsKey('supported_ad_types'),
        false);
    await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.home, adType: 'native');
    expect(api.calls.last.data['ad_type'], 'native');
    expect(
        (api.calls.last.data as Map).containsKey('supported_ad_types'), false);
  });
  for (final host in [
    const AdHostCapabilities('bad', 'feed', {}),
    const AdHostCapabilities('bad', 'feed', {'alien'}),
    AdHostCapabilities.splash
  ]) {
    test('invalid host ${host.formats} ${host.zone} makes no request',
        () async {
      final api = PlacementApi();
      final r =
          await repository(api).decision(placementZone: 'feed', host: host);
      expect(r.data, isEmpty);
      expect(api.calls, isEmpty);
    });
  }
  for (final rejected in [
    ('bottom_sticky', 'video_feed'),
    ('banner', 'article')
  ]) {
    test('reject incompatible response $rejected', () async {
      final api = PlacementApi(type: rejected.$1, zone: rejected.$2);
      final r = await repository(api).decision(
          placementZone: 'video_feed', host: AdHostCapabilities.reels);
      expect(r.data, isEmpty);
      expect(api.calls, hasLength(1));
    });
  }
  for (final host in [
    AdHostCapabilities.home,
    AdHostCapabilities.category,
    AdHostCapabilities.search,
    AdHostCapabilities.ugc
  ]) {
    for (final frequency in [1, 2, 3, 5, 7, 10]) {
      test('${host.id} frequency $frequency pagination reverse refresh',
          () async {
        final api = RevenueApi(frequency: frequency);
        final c = AdOpportunity(host,
            repository: AdRepository.test(dio: Dio()..httpClientAdapter = api),
            wait: (_) async {});
        addTearDown(c.dispose);
        for (var i = 1; i <= 30; i++) {
          await c.probe(i, i <= 10 ? 10 : 30, prefetch: false);
        }
        expect(c.offers.keys.toList(),
            [for (var i = frequency; i <= 30; i += frequency) i]);
        final count = api.calls.length;
        for (var i = 30; i > 0; i--) {
          await c.probe(i, 30, prefetch: false);
        }
        expect(api.calls.length, count);
        c.reset();
        await c.probe(frequency, 30, prefetch: false);
        expect(api.calls.length, count + 1);
      });
    }
  }

  for (final host in AdHostCapabilities.all) {
    for (final type in host.formats) {
      testWidgets('production host ${host.id} renders $type fixture',
          (t) async {
        final spec = auditFormats.firstWhere(
            (s) => s.$1 == (type == 'video' ? 'video_portrait' : type));
        final url = await cacheAuditArtwork(type, spec.$2, spec.$3);
        final ad = fixture.offer(type, host.zone, destination: '').copyWith(
            imageUrl: url,
            videoUrl: type == 'video'
                ? 'https://fixture.invalid/controlled.mp4'
                : '');
        await render(t, hostWidget(host, ad), const Size(393, 852));
        if (type == 'video') {
          expect(find.byType(VideoAdCard), findsOneWidget);
          if (host == AdHostCapabilities.spotlight ||
              host == AdHostCapabilities.splash ||
              host == AdHostCapabilities.reels ||
              host == AdHostCapabilities.shorts) {
            // Measure the transformed player itself, not its outer page.
            final player = find.byWidgetPredicate(
                (w) => w is ColoredBox && w.color == Colors.blue);
            expect(player, findsOneWidget);
            final box = t.renderObject<RenderBox>(player);
            final painted = MatrixUtils.transformRect(
                box.getTransformTo(null), Offset.zero & box.size);
            expect(painted.top, lessThanOrEqualTo(.01));
            expect(painted.bottom, greaterThanOrEqualTo(851.99));
            expect(painted.left, lessThanOrEqualTo(.01));
            expect(painted.right, greaterThanOrEqualTo(392.99));
          }
        }
        if (host == AdHostCapabilities.homeTop ||
            host == AdHostCapabilities.sticky) {
          final badge = t.getRect(find.text('Sponsored'));
          final close = t.getRect(find.byType(IconButton));
          expect(badge.right, lessThanOrEqualTo(close.left));
        }
        if (type == 'three_d' &&
            (host == AdHostCapabilities.splash ||
                host == AdHostCapabilities.spotlight)) {
          expect(find.byType(CubeAdSurface), findsOneWidget);
          expect(t.getSize(find.byType(CubeAdSurface)), const Size(393, 852));
        }
        expect(t.takeException(), isNull);
        await capture(t, '${host.id}-$type');
        geometry.add({
          'host': host.id,
          'zone': host.zone,
          'format': type,
          'viewport': [393, 852],
          'source': [spec.$2, spec.$3],
          'screenshot': 'screenshots/${host.id}-$type.png',
          'images': paintedImages(),
          'evidence':
              'production widget with synthetic artwork; video platform controlled, no native decode'
        });
        await t.pumpWidget(const SizedBox.shrink());
        await t.pump(const Duration(seconds: 1));
        await t.binding.setSurfaceSize(null);
      });
    }
  }

  for (final spec in auditFormats) {
    for (final width in [320.0, 360.0, 393.0, 412.0, 480.0]) {
      testWidgets('responsive ${spec.$1} width $width preserves geometry',
          (t) async {
        final type = spec.$1.startsWith('video_') ? 'video' : spec.$1;
        VideoPlayerPlatform.instance =
            ControlledPlayer(Size(spec.$2.toDouble(), spec.$3.toDouble()));
        final url = await cacheAuditArtwork(spec.$1, spec.$2, spec.$3);
        final host = ['interstitial', 'full_screen'].contains(type)
            ? AdHostCapabilities.splash
            : type == 'bottom_sticky'
                ? AdHostCapabilities.sticky
                : AdHostCapabilities.home;
        final ad = fixture.offer(type, host.zone, destination: '').copyWith(
            imageUrl: url,
            videoUrl: type == 'video'
                ? 'https://fixture.invalid/${spec.$1}.mp4'
                : '');
        final child =
            ['interstitial', 'full_screen', 'bottom_sticky'].contains(type)
                ? hostWidget(host, ad)
                : SingleChildScrollView(
                    child: UnifiedAdWidget(ad: ad, placementZone: host.zone));
        await render(t, child, Size(width, width == 320 ? 568 : 852));
        final images = <Map<String, dynamic>>[];
        for (final e in find.byType(RawImage).evaluate()) {
          final raw = e.widget as RawImage;
          if (raw.image == null) continue;
          final box = (e.renderObject! as RenderBox).size;
          expect(box.width.isFinite && box.height.isFinite, true);
          expect(raw.fit, BoxFit.contain);
          final fitted = applyBoxFit(
              raw.fit!,
              Size(raw.image!.width.toDouble(), raw.image!.height.toDouble()),
              box);
          expect(
              fitted.destination.aspectRatio, closeTo(spec.$2 / spec.$3, .001));
          images.add({
            'box': [box.width, box.height],
            'painted': [fitted.destination.width, fitted.destination.height],
            'fit': 'contain'
          });
        }
        if (type == 'video') {
          final p =
              t.widget<VideoPlayerWidget>(find.byType(VideoPlayerWidget).first);
          expect(p.fit, BoxFit.contain);
          final inlineFrame = find.ancestor(
              of: find.byType(VideoPlayerWidget).first,
              matching: find.byWidgetPredicate(
                  (w) => w is AspectRatio && w.aspectRatio == 16 / 9));
          expect(inlineFrame, findsOneWidget);
          expect(t.getSize(inlineFrame).aspectRatio, closeTo(16 / 9, .001));
          expect(
              p.controller.value.aspectRatio, closeTo(spec.$2 / spec.$3, .001));
        } else {
          expect(images, isNotEmpty);
        }
        expect(t.takeException(), isNull);
        geometry.add({
          'spec': spec.$1,
          'viewport_width': width,
          'images': images,
          'native_decode': false
        });
        await t.pumpWidget(const SizedBox.shrink());
        await t.pump(const Duration(seconds: 1));
        await t.binding.setSurfaceSize(null);
      });
    }
  }

  testWidgets('declared image formats with optional video keep image renderer',
      (t) async {
    final url = await cacheAuditArtwork('optional-video', 1080, 2340);
    for (final type in ['interstitial', 'full_screen', 'poster']) {
      final ad = fixture.offer(type, 'feed', destination: '').copyWith(
          imageUrl: url, videoUrl: 'https://fixture.invalid/optional.mp4');
      await render(t, hostWidget(AdHostCapabilities.spotlight, ad),
          const Size(393, 852));
      expect(find.byType(VideoAdCard), findsNothing);
      expect(find.byType(RawImage), findsWidgets);
      await capture(t, 'declared-$type-optional-video');
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump();
    }
    await t.binding.setSurfaceSize(null);
  });
  testWidgets(
      'wrong-zone direct widgets render no creative or premature impression',
      (t) async {
    final trace = fixture.TraceApi();
    ApiClient.instance.dio.httpClientAdapter = trace;
    for (final child in [
      HomeTopAdStrip(ad: fixture.offer('banner', 'feed'), onClose: () {}),
      VideoFeedAdPage(
          ad: fixture.offer('full_screen', 'video_feed'),
          active: true,
          onSkip: () {}),
      UnifiedAdWidget(
          ad: fixture.offer('native', 'article'), placementZone: 'feed'),
      hostWidget(AdHostCapabilities.splash, fixture.offer('poster', 'feed'))
    ]) {
      await render(t, child, const Size(393, 852));
      expect(find.byType(RawImage), findsNothing);
    }
    expect(trace.calls, isEmpty);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });
  testWidgets(
      'sticky hides for keyboard and immersive owner without new decision',
      (t) async {
    final api = PlacementApi(type: 'bottom_sticky');
    final repo = repository(api);
    final key = GlobalKey();
    Widget page(double keyboard) => MaterialApp(
        home: MediaQuery(
            data: MediaQueryData(viewInsets: EdgeInsets.only(bottom: keyboard)),
            child: Scaffold(
                body: HomeBottomStickyAd(key: key, repository: repo))));
    await t.pumpWidget(page(0));
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 100));
    }
    expect(find.byType(BottomStickyAdBanner), findsOneWidget);
    t.view.viewInsets = const FakeViewPadding(bottom: 300);
    addTearDown(t.view.resetViewInsets);
    await t.pumpWidget(page(300));
    await t.pump();
    expect(find.byType(BottomStickyAdBanner), findsNothing,
        reason: 'physical keyboard must hide sticky');
    t.view.resetViewInsets();
    await t.pumpWidget(page(0));
    await t.pump();
    final lease = Object();
    addTearDown(() => AdPresentationOwnership.instance.immersive(lease, false));
    AdPresentationOwnership.instance.immersive(lease, true);
    expect(AdPresentationOwnership.instance.blocksAnchored, true);
    t.binding.scheduleFrame();
    await t.pump();
    await t.pump();
    expect(find.byType(BottomStickyAdBanner), findsNothing,
        reason: 'immersive ownership must hide sticky');
    AdPresentationOwnership.instance.immersive(lease, false);
    t.binding.scheduleFrame();
    await t.pump();
    await t.pump();
    expect(find.byType(BottomStickyAdBanner), findsOneWidget);
    expect(api.calls, hasLength(1));
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
  });
  testWidgets('actual Home sticky clears Post navigation and keyboard',
      (t) async {
    final api = PlacementApi(type: 'bottom_sticky')
      ..imageUrl = await cacheAuditArtwork('home-sticky', 1200, 240);
    ApiClient.instance.dio.httpClientAdapter = api;
    AppState.instance.contentLanguagePrompted = true;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    await t.binding.setSurfaceSize(const Size(393, 852));
    await t.pumpWidget(const MaterialApp(
        home: RepaintBoundary(key: Key('capture'), child: HomeScreen())));
    for (var i = 0; i < 10; i++) {
      await t.pump(const Duration(milliseconds: 100));
    }
    final ad = t.getRect(find.byType(BottomStickyAdBanner));
    final post = t.getRect(find.byKey(const Key('nav_post_button')));
    expect(ad.width, 393);
    expect(ad.bottom, lessThanOrEqualTo(post.top + .1));
    await capture(t, 'actual-home-sticky-navigation');
    t.view.viewInsets = const FakeViewPadding(bottom: 300);
    await t.pump();
    await t.pump();
    expect(find.byType(BottomStickyAdBanner), findsNothing);
    await capture(t, 'actual-home-keyboard-sticky-hidden');
    t.view.resetViewInsets();
    await t.pumpWidget(const SizedBox.shrink());
    AnalyticsQueue.instance.resetForTest();
    await t.pump(const Duration(seconds: 3));
    AnalyticsQueue.instance.resetForTest();
    await t.binding.setSurfaceSize(null);
  });
  for (final size in [
    const Size(320, 568),
    const Size(480, 960),
    const Size(852, 393)
  ]) {
    testWidgets(
        'legacy tall banner and immersive landscape $size contain artwork',
        (t) async {
      final url = await cacheAuditArtwork('legacy-tall', 600, 1600);
      for (final host in [
        AdHostCapabilities.homeTop,
        AdHostCapabilities.splash
      ]) {
        final type =
            host == AdHostCapabilities.homeTop ? 'banner' : 'full_screen';
        await render(
            t,
            hostWidget(
                host,
                fixture
                    .offer(type, host.zone, destination: '')
                    .copyWith(imageUrl: url)),
            size);
        expect(find.byType(RawImage), findsWidgets);
        expect(t.takeException(), isNull);
        await capture(t,
            'legacy-${host.id}-${size.width.toInt()}x${size.height.toInt()}');
        await t.pumpWidget(const SizedBox.shrink());
        await t.pump();
      }
      await t.binding.setSurfaceSize(null);
    });
  }
  testWidgets('failed prefetched cube advances once only after activation',
      (t) async {
    var closes = 0;
    final url = await cacheAuditArtwork('prefetch-cube', 1080, 2340);
    final ad = fixture
        .offer('three_d', 'feed', destination: '')
        .copyWith(imageUrl: url);
    Widget page(bool active) => SpotlightAdPage(
        ad: ad,
        active: active,
        exposureKey: ad.exposureId,
        onClose: () {
          closes++;
        });
    await render(t, page(false), const Size(393, 852));
    t.widget<CubeAdSurface>(find.byType(CubeAdSurface)).onFailed!();
    expect(closes, 0);
    await render(t, page(true), const Size(393, 852));
    expect(closes, 1);
    await t.pump();
    expect(closes, 1);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });
  for (final degrees in [0, 30, 45, 60, 90, 180, 270, 360]) {
    testWidgets('immersive solid faces fit viewport at $degrees degrees',
        (t) async {
      const size = Size(393, 852);
      final url = await cacheAuditArtwork('cube-coverage', 1080, 2340);
      await render(
          t,
          AdActivityScope(
              active: false,
              child: CubeAdSurface(
                  imageUrl: url,
                  immersive: true,
                  initialAngle: degrees * math.pi / 180)),
          size);
      final polygons = <Path>[];
      for (final face
          in CubeAdSurface.billboardFaces(degrees * math.pi / 180)) {
        final matrix = t
            .widget<Transform>(find.byKey(ValueKey('cube-face-$face')))
            .transform;
        final points = [
          Offset.zero,
          Offset(size.width, 0),
          Offset(size.width, size.height),
          Offset(0, size.height)
        ]
            .map((p) =>
                MatrixUtils.transformPoint(
                    matrix, p - size.center(Offset.zero)) +
                size.center(Offset.zero))
            .toList();
        polygons.add(Path()..addPolygon(points, true));
        for (final p in points) {
          expect(p.dx, inInclusiveRange(-1e-7, size.width + 1e-7));
          expect(p.dy, inInclusiveRange(-1e-7, size.height + 1e-7));
        }
      }
      expect(polygons, isNotEmpty);
      await capture(t, 'cube-angle-$degrees');
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump();
      await t.binding.setSurfaceSize(null);
    });
  }
  testWidgets('cube auto rotates and stops in background', (t) async {
    final key = GlobalKey<CubeAdSurfaceState>();
    final url = await cacheAuditArtwork('auto-cube', 1080, 2340);
    await render(
        t,
        AdActivityScope(
            active: true,
            child: CubeAdSurface(key: key, imageUrl: url, immersive: true)),
        const Size(393, 852));
    await t.pump(const Duration(seconds: 3));
    await t.pump();
    await t.pump(const Duration(milliseconds: 700));
    expect(key.currentState!.angle, lessThan(0));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    final angle = key.currentState!.angle;
    await t.pump(const Duration(seconds: 5));
    expect(key.currentState!.angle, angle);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });
  testWidgets('immersive cube drag direction follows finger without click',
      (t) async {
    var clicks = 0;
    final key = GlobalKey<CubeAdSurfaceState>();
    final url = await cacheAuditArtwork('gesture', 1080, 2340);
    await render(
        t,
        AdActivityScope(
            active: true,
            child: CubeAdSurface(
                key: key,
                imageUrl: url,
                immersive: true,
                onTap: () {
                  clicks++;
                })),
        const Size(393, 852));
    final g = await t.startGesture(const Offset(150, 350));
    await g.moveBy(const Offset(20, 0));
    await t.pump();
    await g.moveBy(const Offset(70, 0));
    await t.pump();
    expect(key.currentState!.angle, greaterThan(0));
    await capture(t, 'cube-right-drag');
    await g.moveBy(const Offset(-140, 0));
    await t.pump();
    expect(key.currentState!.angle, lessThan(0));
    await capture(t, 'cube-left-drag');
    await g.up();
    expect(clicks, 0);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });
}
