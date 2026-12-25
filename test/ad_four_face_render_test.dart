import 'dart:async';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/four_face_ad_surface.dart';
import '../tools/four_face_test_fixtures.dart';

const output = String.fromEnvironment('ADS_ACCEPTANCE_ROTATION_DIR',
    defaultValue: 'build/reports/ads-four-face-integration-20261202/rotation');
final assets = <String, Uint8List>{};
Future<void> prepareAssets() async {
  final font = FontLoader('Mandali')
    ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
  await font.load();
  const names = ['front', 'right', 'back', 'left', 'fallback'];
  const colors = [Colors.red, Colors.blue, Colors.green, Colors.amber, Colors.purple];
  Directory('$output/assets').createSync(recursive: true);
  for (var i = 0; i < names.length; i++) {
    final recorder = ui.PictureRecorder();
    final canvas = Canvas(recorder);
    canvas.drawColor(colors[i], BlendMode.src);
    final text = TextPainter(
      text: TextSpan(text: 'TOP  ↑\n${names[i].toUpperCase()}\nSYNTHETIC\nLEFT → RIGHT\nBOTTOM',
        style: const TextStyle(fontFamily: 'Mandali', fontSize: 40, color: Colors.white)),
      textDirection: TextDirection.ltr, textAlign: TextAlign.center)..layout(maxWidth: 360);
    text.paint(canvas, const Offset(0, 170));
    final picture = recorder.endRecording();
    final image = await picture.toImage(360, 780);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    assets[names[i]] = bytes!.buffer.asUint8List();
    File('$output/assets/${names[i]}.png').writeAsBytesSync(assets[names[i]]!);
    image.dispose(); picture.dispose();
  }
}
Future<void> frames(WidgetTester t, [int count = 30]) async {
  for (var i = 0; i < count; i++) {
    await t.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 10)));
    await t.pump(const Duration(milliseconds: 100));
  }
}
Future<void> decodedUntil(WidgetTester t, bool Function() ready) async {
  // Engine codecs run outside fake time. Do not turn a short CPU scheduling
  // delay into a simulated media timeout by advancing animation time here.
  for (var attempt=0; attempt<100 && !ready(); attempt++) {
    await t.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
    await t.pump();
  }
  expect(ready(), isTrue, reason: 'Image decoder did not reach the expected readiness');
}
Future<void> capture(WidgetTester t, String path) async {
  await t.runAsync(() async {
    final image = await t.renderObject<RenderRepaintBoundary>(find.byKey(const Key('capture'))).toImage();
    final data = await image.toByteData(format: ui.ImageByteFormat.png);
    File(path).writeAsBytesSync(data!.buffer.asUint8List()); image.dispose();
  });
}
Widget scene(Widget child) => MaterialApp(home: Scaffold(body: child));
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(prepareAssets);
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'four-face-render-device';
    AppState.instance.isLoggedIn = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });
  testWidgets('two Spotlight offers transfer decoded faces on the first frame without prefetch tracking', (t) async {
    final api = FourFaceApi();
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    final warm = FourFacePreloader();
    addTearDown(warm.clear);
    for (final exposure in ['first-slot', 'second-slot']) {
      final ad = boundFourFaceAd(exposure: exposure).copyWith(id: 'ad-$exposure');
      final keys = <String>[];
      var ready = false;
      final events = api.calls.length;
      unawaited(warm.preload(ad, ImageConfiguration.empty, const Size(1080, 2340),
          imageLoader: (url, key, w, h) async {
        keys.add(key);
        final name = Uri.parse(url).pathSegments.last.split('.').first;
        return MemoryImage(assets[name]!);
      }).then((_) => ready = true));
      await decodedUntil(t, () => ready);
      expect(keys, hasLength(4));
      expect(keys, everyElement(startsWith('four-face:ad-$exposure:$exposure:')));
      expect(api.calls, hasLength(events));
      await t.pumpWidget(scene(FourFaceScope(preloader: warm,
          child: AdViewabilityDetector(ad: ad, child: FourFaceAdSurface(
              ad: ad, immersive: true, imageLoader: (_, __, ___, ____) async {
                fail('The page requested a second decode');
              })))));
      expect(find.byType(CubeAdSurface), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);
      await frames(t, 3);
      await t.pumpWidget(const SizedBox());
      await t.pump();
    }
  });
  testWidgets('refresh cancels pending faces without replacing the next offer', (t) async {
    final warm = FourFacePreloader();
    addTearDown(warm.clear);
    final stale = Completer<ImageProvider>();
    final first = warm.preload(boundFourFaceAd(exposure: 'old'),
        ImageConfiguration.empty, const Size(1080, 2340),
        imageLoader: (_, __, ___, ____) => stale.future);
    warm.clear();
    final next = boundFourFaceAd(exposure: 'fresh');
    var ready = false;
    unawaited(warm.preload(next, ImageConfiguration.empty, const Size(1080, 2340),
        imageLoader: (_, __, ___, ____) async => MemoryImage(assets['front']!))
        .then((_) => ready = true));
    await decodedUntil(t, () => ready);
    stale.complete(MemoryImage(assets['back']!));
    await first;
    await t.pumpWidget(scene(FourFaceScope(preloader: warm,
        child: FourFaceAdSurface(ad: next, immersive: true))));
    expect(find.byType(CubeAdSurface), findsOneWidget);
    await t.pumpWidget(const SizedBox());
    await t.pump();
  });
  testWidgets('atomic decode uses two workers and paints only after all four complete', (t) async {
    final gates = <Completer<ImageProvider>>[];
    final ad = boundFourFaceAd(exposure: 'atomic');
    await t.pumpWidget(scene(FourFaceAdSurface(ad: ad, imageLoader: (url, key, w, h) {
      final gate = Completer<ImageProvider>(); gates.add(gate); return gate.future;
    })));
    await frames(t, 2);
    expect(gates.length, 2);
    expect(find.byType(RawImage), findsNothing);
    gates[0].complete(MemoryImage(assets['front']!));
    gates[1].complete(MemoryImage(assets['right']!));
    await decodedUntil(t, () => gates.length == 4);
    expect(gates.length, 4);
    expect(find.byType(RawImage), findsNothing);
    gates[2].complete(MemoryImage(assets['back']!));
    gates[3].complete(MemoryImage(assets['left']!));
    await decodedUntil(t, () => find.byKey(const ValueKey(FourFaceReadiness.faces)).evaluate().isNotEmpty);
    expect(find.byKey(const ValueKey(FourFaceReadiness.faces)), findsOneWidget);
    expect(find.byType(CubeAdSurface), findsOneWidget);
    await t.pumpWidget(const SizedBox()); await t.pump();
  });
  for (final immersive in [false, true]) {
    testWidgets('decoded rotations qualify one exposure, immersive=$immersive',
        (t) async {
      final api = FourFaceApi();
      final previous = ApiClient.instance.dio.httpClientAdapter;
      ApiClient.instance.dio.httpClientAdapter = api;
      addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
      final gate = Completer<ImageProvider>();
      final ad = boundFourFaceAd(exposure: 'actual-paint-event-$immersive');
      Widget host() => scene(AdViewabilityDetector(
          ad: ad,
          child: FourFaceAdSurface(
              ad: ad, immersive: immersive, imageLoader: (_, __, ___, ____) => gate.future)));
      await t.pumpWidget(host());
      await frames(t, 5);
      expect(api.calls, isEmpty);
      gate.complete(MemoryImage(assets['front']!));
      await decodedUntil(t, () => find.byType(CubeAdSurface).evaluate().isNotEmpty);
      await frames(t, 40);
      await t.pumpWidget(host());
      await frames(t, 10);
      await t.runAsync(() => Future.wait(
          List.generate(20, (_) => AdExposureTracker.instance.click(ad))));
      final eventNames = api.calls
          .where((request) => request.data is Map && request.data['event_type'] != null)
          .map((request) => request.data['event_type'])
          .toList();
      expect(eventNames.where((event) => event == 'impression').length, 1);
      expect(eventNames.where((event) => event == 'viewability').length, 1);
      expect(api.calls.where((request) => request.path.endsWith('/click-through/')).length, 1);
      expect(eventNames.any((event) => event.toString().startsWith('video')), isFalse);
      await t.pumpWidget(const SizedBox());
      await t.pump();
    });
  }
  for (final failed in ['front', 'right', 'back', 'left']) {
    testWidgets('$failed failure uses only same-offer fallback', (t) async {
      final requested = <String>[];
      await t.pumpWidget(scene(FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'failure-$failed'),
        imageLoader: (url, key, w, h) async {
          final name = Uri.parse(url).pathSegments.last.split('.').first;
          requested.add(name);
          if (name == failed) throw StateError('synthetic failure');
          return MemoryImage(assets[name]!);
        })));
      await frames(t);
      expect(find.byKey(const ValueKey(FourFaceReadiness.fallback)), findsOneWidget);
      expect(find.byType(CubeAdSurface), findsNothing);
      expect(requested.where((n) => n == 'fallback').length, 1);
      await t.pumpWidget(const SizedBox()); await t.pump();
    });
  }
  testWidgets('texture release preserves the continuous angle across background and resume', (t) async {
    await t.pumpWidget(scene(FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'resume-angle'),
      imageLoader: (u,k,w,h) async => MemoryImage(assets['front']!))));
    await frames(t, 35);
    final before=t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle;
    expect(before, lessThan(-1));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.pump();
    expect(find.byType(CubeAdSurface), findsNothing);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    for (var attempt=0; attempt<30 && find.byType(CubeAdSurface).evaluate().isEmpty; attempt++) {
      await frames(t, 1);
    }
    expect(find.byType(CubeAdSurface), findsOneWidget);
    final after=t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle;
    expect(after, inInclusiveRange(before-.12,before+.01));
    await t.pumpWidget(const SizedBox()); await t.pump();
  });
  testWidgets('failed fallback reports once and paints no creative', (t) async {
    var failures = 0;
    await t.pumpWidget(scene(FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'all-failed'),
      onFailed: () => failures++, imageLoader: (u, k, w, h) async => throw StateError('offline'))));
    await frames(t);
    expect(failures, 1); expect(find.byType(RawImage), findsNothing);
    await t.pumpWidget(const SizedBox()); await t.pump();
  });
  testWidgets('late old-exposure downloads cannot replace a new exposure', (t) async {
    final gate = Completer<ImageProvider>();
    await t.pumpWidget(scene(FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'old-pending'),
      imageLoader: (u, k, w, h) => gate.future)));
    await frames(t, 2);
    await t.pumpWidget(scene(FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'new-ready'),
      imageLoader: (u, k, w, h) async => MemoryImage(assets['front']!))));
    await frames(t);
    gate.complete(MemoryImage(assets['back']!)); await frames(t, 3);
    expect(find.byKey(const ValueKey(FourFaceReadiness.faces)), findsOneWidget);
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox()); await t.pump();
  });
  testWidgets('four distinct textures rasterize requested poses and two continuous turns', (t) async {
    await t.binding.setSurfaceSize(const Size(360, 780));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final art = <String, ui.Image>{};
    await t.runAsync(() async {
      for (final name in ['front', 'right', 'back', 'left']) {
        final codec = await ui.instantiateImageCodec(assets[name]!);
        art[name] = (await codec.getNextFrame()).image; codec.dispose();
      }
    });
    Widget cube(double angle, bool active, {GlobalKey<CubeAdSurfaceState>? key}) => scene(
      AdActivityScope(active: active, child: RepaintBoundary(key: const Key('capture'),
        child: CubeAdSurface(key: key, imageUrl: '', initialAngle: angle, immersive: true,
          faceArtworks: [for (final name in ['front','left','back','right']) RawImage(image: art[name], fit: BoxFit.contain)]))));
    for (final degree in [0,30,45,60,90,135,180,225,270,315,360]) {
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(cube(degree * math.pi / 180, false)); await t.pump();
      await capture(t, '$output/pose-$degree.png');
    }
    final key = GlobalKey<CubeAdSurfaceState>();
    await t.pumpWidget(const SizedBox()); await t.pumpWidget(cube(0, true, key: key)); await t.pump();
    Directory('$output/frames').createSync(recursive: true);
    for (var frame = 0; frame < 301; frame++) {
      await t.pump(const Duration(microseconds: 83333));
      await capture(t, '$output/frames/${frame.toString().padLeft(4, '0')}.png');
    }
    expect(key.currentState!.angle, lessThan(-4 * math.pi));
    final angle = key.currentState!.angle;
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.pump(const Duration(seconds: 5)); expect(key.currentState!.angle, angle);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pump(); await t.pump(const Duration(milliseconds: 100));
    expect(key.currentState!.angle, lessThan(angle));
    await t.pumpWidget(const SizedBox()); await t.pump();
    for (final image in art.values) { image.dispose(); }
  });
}
