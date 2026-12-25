import 'dart:io';
import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/ads/ad_adaptive_artwork.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/poster_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/three_d_ad_widget.dart';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';
import 'package:vaaradhi/models/news_article.dart';
import 'package:vaaradhi/widgets/smart_fit_image.dart';
import 'dart:convert';
import 'dart:math' as math;
import 'ad_experience_test.dart' as fixture;

Future<void> capture(WidgetTester t, String name) async {
  await t.pump();
  final boundary =
      t.renderObject<RenderRepaintBoundary>(find.byKey(const Key('capture')));
  await t.runAsync(() async {
    final image = await boundary.toImage();
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    File('build/reports/ad-engine-v3/$name.png')
      ..parent.createSync(recursive: true)
      ..writeAsBytesSync(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late ui.Image artwork;
  late fixture.TraceApi api;
  setUpAll(() async {
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
    await (FontLoader('Mandali_regular')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
    await (FontLoader('Ramabhadra_regular')
          ..addFont(rootBundle.load('assets/fonts/Ramabhadra-Regular.ttf')))
        .load();
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
  });
  setUp(() async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => Directory.systemTemp.path);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'),
            (_) async => true);
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'v3-controlled-fixture';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    final previous = ApiClient.instance.dio.httpClientAdapter;
    api = fixture.TraceApi();
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final recorder = ui.PictureRecorder();
    final canvas = Canvas(recorder);
    canvas.drawPaint(Paint()..color = const Color(0xff124e56));
    canvas.drawRect(const Rect.fromLTWH(12, 12, 576, 276),
        Paint()..color = const Color(0xffffcc66));
    final text = TextPainter(
        textDirection: TextDirection.ltr,
        text: const TextSpan(
            text:
                'CONTROLLED CREATIVE\nLandscape artwork - 2:1\nNo live campaign',
            style: TextStyle(
                color: Colors.black, fontFamily: 'Mandali', fontSize: 27)))
      ..layout(maxWidth: 540);
    text.paint(canvas, const Offset(30, 70));
    artwork = await recorder.endRecording().toImage(600, 300);
    PaintingBinding.instance.imageCache.putIfAbsent(
        SmartFitImage.providerFor(fixture.fixtureUrl),
        () => OneFrameImageStreamCompleter(
            Future.value(ImageInfo(image: artwork.clone()))));
    PaintingBinding.instance.imageCache.putIfAbsent(
        const CachedNetworkImageProvider(fixture.fixtureUrl),
        () => OneFrameImageStreamCompleter(
            Future.value(ImageInfo(image: artwork.clone()))));
    addTearDown(artwork.dispose);
  });

  testWidgets('restored Spotlight sticky retains content without an ad slot',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    var closes = 0;
    final ad = fixture.offer('bottom_sticky', 'feed');
    await t.pumpWidget(fixture.page(
        SpotlightAdPage(
            ad: ad,
            active: false,
            exposureKey: 'sticky-context',
            onClose: () => closes++,
            content: const Material(
                child: Column(children: [
              Text('Existing news headline', key: Key('news-content')),
              Expanded(
                  child: Center(
                      child: Text('Existing reading content remains visible'))),
              Text('Existing navigation', key: Key('news-navigation')),
            ]))),
        scroll: false));
    await t.pump(const Duration(milliseconds: 200));
    expect(find.byKey(const Key('sticky-ad-bounds')), findsNothing);
    expect(find.text('Skip'), findsNothing);
    expect(find.byIcon(Icons.close_rounded), findsNothing);
    await capture(t, 'after-sticky-content-and-navigation');
    expect(closes, 0);
    expect(find.byKey(const Key('news-content')), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('landscape poster uses source ratio instead of tall wrapper',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await t.pumpWidget(fixture.page(
        PosterAdWidget(ad: fixture.offer('poster', 'feed')),
        scroll: true));
    await t.pump(const Duration(milliseconds: 200));
    final size = t.getSize(find.byType(AdAdaptiveArtwork));
    expect(size.width / size.height, closeTo(2, .01));
    expect(size.height, lessThan(200));
    await capture(t, 'after-poster-landscape');
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('sticky displays actual Spotlight reading card and navigation',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final article = NewsArticle.fromJson({
      'id': 'controlled-article',
      'title': 'à°¸à±à°¥à°¾à°¨à°¿à°• à°µà°¾à°°à±à°¤à°²à± â€” Community news',
      'summary':
          'The existing news story stays visible above this advertisement. Readers can continue reading and use the existing controls.',
      'body':
          'The existing news story stays visible above this advertisement. Readers can continue reading and use the existing controls.',
      'image_url': fixture.fixtureUrl,
      'source': 'Vaaradhi',
      'published_at': DateTime.now().toIso8601String(),
    });
    await t.pumpWidget(fixture.page(
        SpotlightAdPage(
            ad: fixture.offer('bottom_sticky', 'feed'),
            active: false,
            exposureKey: 'actual-news-context',
            onClose: () {},
            content: Column(children: [
              Expanded(
                  child: SpotlightNewsCard(
                      article: article,
                      isCurrent: false,
                      onTap: () {},
                      onShare: () {},
                      onClose: () {})),
              const SizedBox(
                  height: 48,
                  child: Center(child: Text('Existing bottom navigation'))),
            ])),
        scroll: false));
    await t.pump(const Duration(milliseconds: 200));
    expect(find.byType(SpotlightNewsCard), findsOneWidget);
    expect(t.takeException(), isNull);
    await capture(t, 'after-sticky-actual-news-card');
    expect(
        api.calls.where(
            (c) => c.data is Map && c.data['event_type'] == 'article_open'),
        isEmpty);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets(
      'cube rotation, rebuilding and drag do not duplicate commercial events',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 900));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final ad = fixture.offer('three_d', 'feed');
    await t.pumpWidget(fixture.page(ThreeDAdWidget(ad: ad), reduced: false));
    await t.pump();
    await t.pump(const Duration(milliseconds: 10));
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls.where((c) => c.data['event_type'] == 'impression'),
        hasLength(1));
    expect(api.calls.where((c) => c.data['event_type'] == 'viewability'),
        hasLength(1));
    await t.drag(find.byType(CubeAdSurface), const Offset(170, 0));
    await t.pump(const Duration(milliseconds: 400));
    await t.pump(const Duration(seconds: 3));
    await t.pump(const Duration(milliseconds: 400));
    await t.pumpWidget(fixture.page(ThreeDAdWidget(ad: ad),
        reduced: false, brightness: Brightness.dark));
    await t.pump(const Duration(seconds: 1));
    expect(api.calls, hasLength(2));
    await t.tap(find.byType(CubeAdSurface));
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls.map((c) => c.path).toList(), [
      '/api/v1/ads/event/',
      '/api/v1/ads/event/',
      '/api/v1/ads/click-through/'
    ]);
    File('build/reports/ad-engine-v3/cube-commercial-fixture-trace.json')
        .writeAsStringSync(jsonEncode({
      'classification': 'CONTROLLED FIXTURE ONLY - no live billing proof',
      'requests':
          api.calls.map((c) => {'path': c.path, 'body': c.data}).toList(),
    }));
    await t.pumpWidget(const SizedBox());
  });

  test('cube shared edge geometry, visibility, complete and reverse rotation',
      () {
    for (final degrees in [0, 30, 45, 90, 180, 270, 360, -90]) {
      final angle = degrees * math.pi / 180;
      final edgeA = MatrixUtils.transformPoint(
          CubeAdSurface.faceTransform(200, angle, 0), const Offset(-100, 0));
      final edgeB = MatrixUtils.transformPoint(
          CubeAdSurface.faceTransform(200, angle, 3), const Offset(100, 0));
      expect((edgeA - edgeB).distance, lessThan(.0001));
    }
    expect(CubeAdSurface.visibleFaces(math.pi / 4).length, 2);
    expect(CubeAdSurface.visibleFaces(0), [0]);
    expect(CubeAdSurface.visibleFaces(2 * math.pi), [0]);
    expect(CubeAdSurface.snap(.9, 0), closeTo(math.pi / 2, .001));
    expect(CubeAdSurface.snap(-.9, 0), closeTo(-math.pi / 2, .001));
  });

  testWidgets('actual cube rendered at seven angles', (t) async {
    for (final degrees in [0, 30, 45, 90, 180, 270, 360]) {
      await t.pumpWidget(fixture.page(
          CubeAdSurface(
              key: ValueKey(degrees),
              imageUrl: fixture.fixtureUrl,
              initialAngle: degrees * math.pi / 180),
          reduced: false));
      await t.pump(const Duration(milliseconds: 100));
      expect(t.takeException(), isNull);
      await capture(t, 'cube-$degrees');
      await t.pumpWidget(const SizedBox());
    }
  });

  testWidgets('poster landscape square and portrait measured bounds',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    for (final dimensions in [
      const Size(600, 300),
      const Size(500, 500),
      const Size(400, 700)
    ]) {
      final recorder = ui.PictureRecorder();
      Canvas(recorder).drawImageRect(
          artwork,
          const Rect.fromLTWH(0, 0, 600, 300),
          Offset.zero & dimensions,
          Paint());
      final image = await recorder
          .endRecording()
          .toImage(dimensions.width.toInt(), dimensions.height.toInt());
      PaintingBinding.instance.imageCache
          .evict(const CachedNetworkImageProvider(fixture.fixtureUrl));
      PaintingBinding.instance.imageCache.putIfAbsent(
          const CachedNetworkImageProvider(fixture.fixtureUrl),
          () => OneFrameImageStreamCompleter(
              Future.value(ImageInfo(image: image.clone()))));
      await t.pumpWidget(
          fixture.page(PosterAdWidget(ad: fixture.offer('poster', 'feed'))));
      await t.pump(const Duration(milliseconds: 100));
      final bounds = t.getSize(find.byType(AdAdaptiveArtwork));
      expect(
          bounds.width / bounds.height, closeTo(dimensions.aspectRatio, .01));
      expect(t.takeException(), isNull);
      await capture(t,
          'poster-ratio-${dimensions.width.toInt()}x${dimensions.height.toInt()}');
      await t.pumpWidget(const SizedBox());
      image.dispose();
    }
  });

  testWidgets('capture real horizontal cube gesture frames and settlement',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 600));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await t.pumpWidget(fixture.page(
        const CubeAdSurface(imageUrl: fixture.fixtureUrl),
        reduced: false));
    await t.pump(const Duration(milliseconds: 100));
    var frame = 0;
    for (final direction in [1, 1, 1, 1, -1, -1]) {
      final cube = find.byType(CubeAdSurface);
      final gesture = await t.startGesture(t.getCenter(cube));
      for (var step = 0; step < 5; step++) {
        await gesture.moveBy(Offset(direction * 40, 0));
        await t.pump(const Duration(milliseconds: 50));
        await capture(t, 'motion-${(frame++).toString().padLeft(2, '0')}');
      }
      await gesture.up();
      await t.pump(const Duration(milliseconds: 400));
      await capture(t, 'motion-${(frame++).toString().padLeft(2, '0')}');
    }
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets(
      'horizontal drag turns cube; vertical scroll wins; no click on drag',
      (t) async {
    var taps = 0;
    await t.pumpWidget(fixture.page(
        Column(children: [
          CubeAdSurface(imageUrl: fixture.fixtureUrl, onTap: () => taps++),
          const SizedBox(height: 1200),
        ]),
        reduced: false));
    await t.pump(const Duration(milliseconds: 100));
    final cube = find.byType(CubeAdSurface);
    final state = t.state<CubeAdSurfaceState>(cube);
    await t.drag(cube, const Offset(170, 0));
    await t.pump(const Duration(milliseconds: 400));
    expect(state.angle, greaterThan(0));
    expect(taps, 0);
    final beforeScroll = t.getTopLeft(cube).dy;
    await t.drag(cube, const Offset(0, -120));
    await t.pump(const Duration(milliseconds: 200));
    expect(t.getTopLeft(cube).dy, lessThan(beforeScroll));
    expect(taps, 0);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('offscreen, inactive, background and reduced motion stop cube',
      (t) async {
    await t.pumpWidget(fixture.page(
        const CubeAdSurface(imageUrl: fixture.fixtureUrl),
        reduced: false));
    await t.pump(const Duration(milliseconds: 100));
    final state = t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface));
    await t.pump(const Duration(seconds: 3));
    await t.pump(const Duration(milliseconds: 400));
    expect(state.angle, lessThan(0));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    final paused = state.angle;
    await t.pump(const Duration(seconds: 5));
    expect(state.angle, paused);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pumpWidget(fixture.page(
        const AdActivityScope(
            active: false, child: CubeAdSurface(imageUrl: fixture.fixtureUrl)),
        reduced: false));
    await t.pump(const Duration(seconds: 5));
    expect(t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle, 0);
    await t.pumpWidget(fixture.page(
        const CubeAdSurface(imageUrl: fixture.fixtureUrl),
        reduced: true));
    await t.pump(const Duration(seconds: 5));
    expect(t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle, 0);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('all formats render in content context', (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    for (final type in fixture.formats) {
      await t.pumpWidget(fixture.page(
          SpotlightAdPage(
              ad: fixture.offer(type, 'feed'),
              active: false,
              exposureKey: 'after-$type',
              onClose: () {},
              content: const Material(
                  child: Center(child: Text('Existing news reading context')))),
          scroll: false));
      await t.pump(const Duration(milliseconds: 200));
      expect(t.takeException(), isNull);
      await capture(t, 'after-$type');
      await t.pumpWidget(const SizedBox());
    }
  });
}
