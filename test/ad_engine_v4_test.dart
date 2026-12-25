import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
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
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/ad_presentation.dart';
import 'ad_experience_test.dart' as fixture;

const beforeCapture = bool.fromEnvironment('V4_CAPTURE_BEFORE');
const output = 'build/reports/ad-engine-v4';

Widget stickyHost(AdBanner offer) => Column(children: [
      Expanded(child: readingContext()),
      BottomStickyAdBanner(ad: offer, placementZone: offer.placementZone),
    ]);

Future<void> capture(WidgetTester t, String name) async {
  await t.pump();
  final boundary =
      t.renderObject<RenderRepaintBoundary>(find.byKey(const Key('capture')));
  await t.runAsync(() async {
    final image = await boundary.toImage();
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    File('$output/$name.png')
      ..parent.createSync(recursive: true)
      ..writeAsBytesSync(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

Future<String> cacheArtwork(int width, int height) async {
  final url = 'https://fixture.invalid/v4/${width}x$height.png';
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  canvas.drawPaint(Paint()..color = const Color(0xff183a45));
  canvas.drawRect(Rect.fromLTWH(8, 8, width - 16, height - 16),
      Paint()..color = const Color(0xffffc971));
  final text = TextPainter(
      textDirection: TextDirection.ltr,
      text: TextSpan(
          text: height < 200
              ? 'CONTROLLED WIDE BANNER • వారధి\n${width}x$height • No live campaign'
              : 'CONTROLLED ARTWORK\n${width}x$height\nవారధి • Test creative\nNo live campaign',
          style: TextStyle(
              fontFamily: 'Mandali',
              fontSize: height < 200 ? 24 : math.min(width, height) * .09,
              color: const Color(0xff183a45))))
    ..layout(maxWidth: width - 32);
  text.paint(canvas, Offset(16, height * .25));
  final image = await recorder.endRecording().toImage(width, height);
  PaintingBinding.instance.imageCache.putIfAbsent(
      CachedNetworkImageProvider(url),
      () => OneFrameImageStreamCompleter(
          Future.value(ImageInfo(image: image.clone()))));
  image.dispose();
  return url;
}

Widget readingContext() => Material(
        child: Column(children: [
      const SizedBox(
          height: 48, child: Center(child: Text('Existing news header'))),
      Expanded(
          child: ListView(children: const [
        Padding(
            padding: EdgeInsets.all(20),
            child: Text('Existing news story', style: TextStyle(fontSize: 28))),
        Padding(
            padding: EdgeInsets.all(20),
            child: Text(
                'News content and all existing interactions remain visible above the banner.')),
      ])),
      const SizedBox(
          height: 48,
          child:
              Row(mainAxisAlignment: MainAxisAlignment.spaceAround, children: [
            Icon(Icons.thumb_up_outlined),
            Icon(Icons.share_outlined),
            Icon(Icons.comment_outlined)
          ])),
    ]));

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late fixture.TraceApi api;
  setUpAll(() async {
    for (final font in ['Mandali', 'Mandali_regular']) {
      await (FontLoader(font)
            ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
          .load();
    }
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
  });
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'v4-controlled-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    final previous = ApiClient.instance.dio.httpClientAdapter;
    api = fixture.TraceApi();
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'),
            (_) async => true);
  });

  testWidgets('capture composition and measured bounds', (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final url = await cacheArtwork(600, 300);
    final measurements = <String, dynamic>{};
    for (final format in ['bottom_sticky', 'poster', 'three_d']) {
      final ad = fixture.offer(format, 'feed').copyWith(imageUrl: url);
      await t.pumpWidget(fixture.page(
          ad.isBottomSticky
              ? stickyHost(ad)
              : SpotlightAdPage(
                  ad: ad,
                  active: false,
                  exposureKey: ad.exposureId,
                  onClose: () {},
                  content: readingContext()),
          scroll: false));
      await t.pump(const Duration(milliseconds: 100));
      expect(t.takeException(), isNull);
      final media = ad.isBottomSticky
          ? find.byType(AdCreativeImage).first
          : find.byKey(const Key('immersive-ad-viewport'));
      final bounds = t.getRect(media);
      measurements[format] = {
        'media_x': bounds.left,
        'media_y': bounds.top,
        'media_width': bounds.width,
        'media_height': bounds.height
      };
      if (format == 'three_d') {
        final face = t.getSize(find.byKey(const ValueKey('cube-face-0')));
        measurements[format]['face_width'] = face.width;
        measurements[format]['face_height'] = face.height;
      }
      await capture(t, '${beforeCapture ? 'before' : 'after'}-$format');
      await t.pumpWidget(const SizedBox());
    }
    File('$output/${beforeCapture ? 'before' : 'after'}-bounds.json')
        .writeAsStringSync(jsonEncode(measurements));
  });

  testWidgets('equivalent commercial sequence', (t) async {
    await t.binding.setSurfaceSize(const Size(393, 900));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final url = await cacheArtwork(600, 1200);
    final ad = fixture.offer('three_d', 'feed').copyWith(
        id: 'v4-equivalent-ad',
        exposureId: 'v4-equivalent-exposure',
        imageUrl: url);
    await t.pumpWidget(fixture.page(
        SpotlightAdPage(
            ad: ad, active: true, exposureKey: ad.exposureId, onClose: () {}),
        reduced: false,
        scroll: false));
    await t.pump();
    await t.pump(const Duration(milliseconds: 10));
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    await t.drag(find.byType(CubeAdSurface), const Offset(180, 0));
    await t.pump(const Duration(milliseconds: 700));
    await t.pump(const Duration(seconds: 3));
    await t.pump(const Duration(milliseconds: 700));
    await t.pumpWidget(fixture.page(
        SpotlightAdPage(
            ad: ad, active: true, exposureKey: ad.exposureId, onClose: () {}),
        reduced: false,
        scroll: false,
        brightness: Brightness.dark));
    await t.pump();
    expect(api.calls, hasLength(2));
    await t.tap(find.byType(CubeAdSurface));
    await t.tap(find.byType(CubeAdSurface));
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls.map((c) => c.path).toList(), [
      '/api/v1/ads/event/',
      '/api/v1/ads/event/',
      '/api/v1/ads/click-through/'
    ]);
    final requests =
        api.calls.map((c) => {'path': c.path, 'body': c.data}).toList();
    File('$output/${beforeCapture ? 'before' : 'after'}-commercial.json')
        .writeAsStringSync(jsonEncode(requests));
    await t.pumpWidget(const SizedBox());
  });

  if (beforeCapture) return;

  test('viewport cuboid shared edges, culling and bounded projection', () {
    const viewport = Size(393, 700);
    for (final degrees in [0, 30, 45, 60, 90, 180, 270, 360]) {
      final angle = degrees * math.pi / 180;
      final a = CubeAdSurface.billboardFaceTransform(viewport, angle, 0);
      final b = CubeAdSurface.billboardFaceTransform(viewport, angle, 3);
      expect(
          (MatrixUtils.transformPoint(a, const Offset(-196.5, 350)) -
                  MatrixUtils.transformPoint(b, const Offset(196.5, 350)))
              .distance,
          lessThan(.0001));
      for (final face in CubeAdSurface.billboardFaces(angle)) {
        final transform =
            CubeAdSurface.billboardFaceTransform(viewport, angle, face);
        final left =
            MatrixUtils.transformPoint(transform, const Offset(-196.5, 0));
        final right =
            MatrixUtils.transformPoint(transform, const Offset(196.5, 0));
        expect(right.dx, greaterThan(left.dx),
            reason: 'visible artwork must never mirror');
        for (final x in [-196.5, 196.5]) {
          for (final y in [-350.0, 350.0]) {
            final point = MatrixUtils.transformPoint(transform, Offset(x, y));
            expect(point.dx.abs(), lessThanOrEqualTo(196.501));
            expect(point.dy.abs(), lessThanOrEqualTo(350.001));
          }
        }
      }
    }
    expect(CubeAdSurface.billboardFaces(math.pi / 4), hasLength(2));
  });

  for (final width in [320.0, 360.0, 393.0, 412.0]) {
    for (final brightness in Brightness.values) {
      testWidgets(
          'full-width and tall faces ${width.toInt()} ${brightness.name}',
          (t) async {
        await t.binding.setSurfaceSize(Size(width, 852));
        addTearDown(() => t.binding.setSurfaceSize(null));
        final wide = await cacheArtwork(600, 100);
        final sticky = fixture
            .offer('bottom_sticky', 'feed')
            .copyWith(imageUrl: wide, title: 'Sponsored');
        await t.pumpWidget(fixture.page(stickyHost(sticky),
            brightness: brightness, scale: 2, scroll: false));
        await t.pump(const Duration(milliseconds: 100));
        final surface = t.getRect(find.byKey(const Key('sticky-ad-bounds')));
        final media = t.getRect(find.byType(AdCreativeImage).first);
        expect(surface.width, width);
        expect(surface.height, closeTo(width / 6, 1));
        expect(media.left, 0);
        expect(media.width, width);
        final fitted =
            applyBoxFit(BoxFit.contain, const Size(600, 100), media.size);
        expect(fitted.destination.width, closeTo(width, .01));
        expect(find.text('Sponsored'), findsOneWidget);
        expect(t.getRect(find.byIcon(Icons.share_outlined)).bottom,
            lessThanOrEqualTo(surface.top));
        expect(t.takeException(), isNull);
        await capture(t, 'sticky-wide-${width.toInt()}-${brightness.name}');
        await t.pumpWidget(const SizedBox());
        final portrait = await cacheArtwork(600, 1200);
        for (final format in ['poster', 'three_d']) {
          final ad = fixture.offer(format, 'feed').copyWith(imageUrl: portrait);
          await t.pumpWidget(fixture.page(
              SpotlightAdPage(
                  ad: ad,
                  active: false,
                  exposureKey: ad.exposureId,
                  onClose: () {}),
              brightness: brightness,
              scale: 2,
              scroll: false));
          await t.pump(const Duration(milliseconds: 100));
          final viewport =
              t.getSize(find.byKey(const Key('immersive-ad-viewport')));
          expect(viewport.width, width);
          expect(viewport.height, greaterThan(width));
          expect(find.byType(AdSurface), findsNothing);
          if (format == 'three_d') {
            expect(
                t.getSize(find.byKey(const ValueKey('cube-face-0'))), viewport);
          }
          expect(t.takeException(), isNull);
          await capture(
              t, '$format-portrait-${width.toInt()}-${brightness.name}');
          await t.pumpWidget(const SizedBox());
        }
      });
    }
  }

  testWidgets('billboard automatic cycle, gesture reversal and stable close',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final portrait = await cacheArtwork(600, 1200);
    final ad = fixture.offer('three_d', 'feed').copyWith(imageUrl: portrait);
    var closes = 0;
    await t.pumpWidget(fixture.page(
        SpotlightAdPage(
            ad: ad,
            active: true,
            exposureKey: ad.exposureId,
            onClose: () => closes++),
        scroll: false,
        reduced: false));
    await t.pump(const Duration(milliseconds: 100));
    final close = t.getRect(find.byKey(const Key('immersive-ad-close')));
    var frame = 0;
    for (var turn = 0; turn < 4; turn++) {
      await t.pump(const Duration(seconds: 3));
      for (var step = 0; step < 7; step++) {
        await t.pump(const Duration(milliseconds: 100));
        expect(t.getRect(find.byKey(const Key('immersive-ad-close'))), close);
        await capture(t, 'auto-${(frame++).toString().padLeft(2, '0')}');
      }
    }
    double angle() =>
        t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle;
    final automatic = angle();
    // Continuous right-to-left rotation passes a full turn without resetting.
    expect(automatic, lessThan(-2 * math.pi));
    final gesture =
        await t.startGesture(t.getCenter(find.byType(CubeAdSurface)));
    for (var step = 0; step < 6; step++) {
      await gesture.moveBy(const Offset(60, 0));
      await t.pump(const Duration(milliseconds: 80));
      await capture(t, 'manual-$step');
    }
    expect(angle(), greaterThan(automatic));
    await gesture.up();
    await t.pump();
    await t.pump(const Duration(milliseconds: 700));
    final released = angle();
    await t.pump(const Duration(seconds: 3));
    expect(angle(), lessThan(released));
    await capture(t, 'manual-settled');
    await t.tap(find.byKey(const Key('immersive-ad-close')));
    await t.tap(find.byKey(const Key('immersive-ad-close')));
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(closes, 1);
    expect(api.calls.where((c) => c.data['event_type'] == 'dismiss'),
        hasLength(1));
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('portrait billboard exact-angle captures', (t) async {
    await t.binding.setSurfaceSize(const Size(393, 700));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final portrait = await cacheArtwork(600, 1200);
    for (final degrees in [0, 30, 45, 60, 90, 180, 270, 360]) {
      await t.pumpWidget(fixture.page(
          CubeAdSurface(
              key: ValueKey(degrees),
              imageUrl: portrait,
              immersive: true,
              initialAngle: degrees * math.pi / 180),
          scroll: false,
          reduced: false));
      await t.pump(const Duration(milliseconds: 100));
      await capture(t, 'billboard-$degrees');
      await t.pumpWidget(const SizedBox());
    }
  });
}
