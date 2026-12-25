import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/immersive_ad_page.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';

import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final traces = <String, dynamic>{};
  late fixture.TraceApi api;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'stabilization-controlled-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    api = fixture.TraceApi();
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'),
            (_) async => true);
  });
  tearDownAll(() {
    final file = File(
        'build/reports/ad-stabilization-20261126/commercial-controlled-traces.json');
    file.parent.createSync(recursive: true);
    file.writeAsStringSync(jsonEncode(traces));
  });

  Future<void> advance(WidgetTester t) async {
    await t.pump();
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 10; i++) {
      await t.pump(const Duration(milliseconds: 25));
    }
  }

  int events(String type) =>
      api.calls.where((c) => c.data['event_type'] == type).length;
  int getClicks() =>
      api.calls.where((c) => c.path == '/api/v1/ads/click-through/').length;
  void save(String name) => traces[name] =
      api.calls.map((c) => {'path': c.path, 'payload': c.data}).toList();

  testWidgets('3D rotation and reversal keep one exposure and never click',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final ad = fixture.offer('three_d', 'feed').copyWith(
        imageUrl: await cacheAuditArtwork('stabilization-cube', 1080, 2340));
    expect(api.calls, isEmpty, reason: 'Creative caching is not an impression');
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ImmersiveAdPage(
                ad: ad,
                active: true,
                exposureKey: ad.offerKey,
                onClose: () {},
                billboard: true))));
    await advance(t);
    final cube = find.byType(CubeAdSurface);
    final state = t.state<CubeAdSurfaceState>(cube);
    final initial = state.angle;
    final gesture = await t.startGesture(t.getCenter(cube));
    // Cross touch slop before measuring movement: the recognizer's initial
    // accepted sample starts the drag and is not a rotation update.
    await gesture.moveBy(const Offset(24, 0));
    await t.pump();
    await gesture.moveBy(const Offset(120, 0));
    await t.pump(const Duration(milliseconds: 50));
    final right = state.angle;
    expect(right, greaterThan(initial));
    await gesture.moveBy(const Offset(-220, 0));
    await t.pump(const Duration(milliseconds: 50));
    expect(state.angle, lessThan(right));
    expect(CubeAdSurface.billboardFaces(state.angle).length, 2);
    await gesture.up();
    await t.pump(const Duration(milliseconds: 500));
    for (var i = 0; i < 3; i++) {
      await t.pump(const Duration(seconds: 3));
      await t.pump(const Duration(milliseconds: 500));
    }
    expect(events('impression'), 1);
    expect(events('viewability'), 1);
    expect(getClicks(), 0,
        reason: 'Drag/adjacent faces must not become clicks');
    save('3d_after_rotation_before_tap');
    await t.tap(cube);
    await t.tap(cube);
    await advance(t);
    expect(getClicks(), 1);
    expect(events('impression'), 1);
    save('3d_after_rapid_taps');
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 4));
    expect(t.takeException(), isNull);
  });

  testWidgets('Spotlight legacy rail resize preserves event sequence',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final ad = fixture.offer('banner', 'feed').copyWith(
        imageUrl: await cacheAuditArtwork('stabilization-legacy', 600, 750));
    var closes = 0;
    Widget host(Brightness brightness) => MaterialApp(
        theme: ThemeData(brightness: brightness),
        home: Scaffold(
            body: SpotlightAdPage(
                ad: ad,
                active: true,
                exposureKey: ad.offerKey,
                onClose: () => closes++,
                content:
                    const Center(child: Text('Existing reading context')))));
    await t.pumpWidget(host(Brightness.light));
    await advance(t);
    final before = api.calls.length;
    expect(events('impression'), 1);
    expect(events('viewability'), 1);
    await t.binding.setSurfaceSize(const Size(768, 900));
    await t.pumpWidget(host(Brightness.dark));
    await advance(t);
    expect(api.calls.length, before);
    expect(getClicks(), 0);
    expect(t.takeException(), isNull);
    await t.tap(find.byType(IconButton));
    await advance(t);
    expect(closes, 1);
    expect(events('impression'), 1);
    expect(getClicks(), 0);
    save('spotlight_legacy_resize_and_close');
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 2));
  });

  testWidgets('sticky cache resize and close do not add impressions or clicks',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final ad = fixture.offer('bottom_sticky', 'feed').copyWith(
        imageUrl: await cacheAuditArtwork('stabilization-sticky', 1200, 240));
    expect(api.calls, isEmpty);
    var closes = 0;
    Widget host(Brightness brightness) => MaterialApp(
        theme: ThemeData(brightness: brightness),
        home: Scaffold(
            body: Column(children: [
          const Expanded(child: Center(child: Text('Existing news'))),
          BottomStickyAdBanner(
              ad: ad,
              placementZone: 'feed',
              exposureKey: ad.offerKey,
              onDismiss: () => closes++)
        ])));
    await t.pumpWidget(host(Brightness.light));
    await advance(t);
    expect(events('impression'), 1);
    expect(events('viewability'), 1);
    final before = api.calls.length;
    await t.binding.setSurfaceSize(const Size(800, 1280));
    await t.pumpWidget(host(Brightness.dark));
    await advance(t);
    expect(api.calls.length, before);
    await t.tap(find.byType(IconButton));
    await advance(t);
    expect(closes, 1);
    expect(events('impression'), 1);
    expect(getClicks(), 0);
    save('sticky_resize_and_close');
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 2));
    expect(t.takeException(), isNull);
  });
}
