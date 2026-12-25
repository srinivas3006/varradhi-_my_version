import 'dart:io';
import 'dart:convert';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/immersive_ad_page.dart';
import 'package:vaaradhi/widgets/ads/full_screen_ad_image.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'ad_engine_v4_test.dart' as art;
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    AppState.instance.deviceId = 'v6-controlled-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
  });
  Future<void> mount(WidgetTester t,
      {double angle = 0, VoidCallback? onTap}) async {
    await t.binding.setSurfaceSize(const Size(393, 786));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final url = await art.cacheArtwork(1080, 2160);
    await t.pumpWidget(MaterialApp(
        home: CubeAdSurface(
            imageUrl: url,
            immersive: true,
            initialAngle: angle,
            onTap: onTap)));
    await t.pump();
    await t.pump(const Duration(milliseconds: 10));
  }

  double anchor(WidgetTester t, int face) => MatrixUtils.transformPoint(
          t
              .widget<Transform>(find.byKey(ValueKey('cube-face-$face')))
              .transform,
          Offset.zero)
      .dx;
  for (final direction in [1.0, -1.0]) {
    testWidgets(
        '${direction > 0 ? 'right' : 'left'} drag follows finger in projected screen space',
        (t) async {
      var clicks = 0;
      await mount(t, onTap: () => clicks++);
      final start = anchor(t, 0);
      final g = await t.startGesture(const Offset(190, 390));
      await g.moveBy(Offset(direction * 25, 0));
      await t.pump();
      await g.moveBy(Offset(direction * 100, 0));
      await t.pump();
      expect((anchor(t, 0) - start) * direction, greaterThan(0));
      final moved = anchor(t, 0);
      final incoming = direction > 0 ? 3 : 1;
      expect(find.byKey(ValueKey('cube-face-$incoming')), findsOneWidget);
      final projected = anchor(t, incoming);
      expect(projected * direction, lessThan(0),
          reason: 'incoming face enters opposite side');
      await g.moveBy(Offset(-direction * 40, 0));
      await t.pump();
      expect((anchor(t, 0) - start) * direction, greaterThan(0));
      expect((anchor(t, 0) - moved) * direction, lessThan(0));
      Directory('build/reports/ads-continuous-reliability-20261130/gesture')
          .createSync(recursive: true);
      File('build/reports/ads-continuous-reliability-20261130/gesture/${direction > 0 ? 'right' : 'left'}.json')
          .writeAsStringSync(jsonEncode({
        'start_center_x': start,
        'dragged_center_x': moved,
        'reversed_center_x': anchor(t, 0),
        'incoming_center_x': projected
      }));
      await g.cancel();
      await t.pump();
      await t.pump(const Duration(milliseconds: 700));
      expect(clicks, 0);
      await t.tap(find.byType(CubeAdSurface));
      expect(clicks, 1);
      await t.pumpWidget(const SizedBox());
      await t.pump();
    });
    testWidgets(
        '${direction > 0 ? 'right' : 'left'} fling keeps momentum before resuming rotation',
        (t) async {
      await mount(t);
      await t.fling(
          find.byType(CubeAdSurface), Offset(direction * 220, 0), 1200);
      await t.pump();
      final state = t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface));
      final released = state.angle;
      await t.pump(const Duration(milliseconds: 100));
      expect((state.angle - released) * direction, greaterThan(0));
      expect((state.angle - released).abs(), lessThan(.4));
      await t.pump(const Duration(seconds: 2));
      final cruising = state.angle;
      await t.pump(const Duration(milliseconds: 100));
      expect(state.angle - cruising, closeTo(-math.pi / 60, .001));
      await t.pumpWidget(const SizedBox());
      await t.pump();
    });
  }
  testWidgets(
      'automatic interruption preserves displayed geometry and reverses immediately',
      (t) async {
    await mount(t);
    await t.pump(const Duration(milliseconds: 500));
    await t.pump(const Duration(milliseconds: 250));
    final displayed =
        t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle;
    final g = await t.startGesture(const Offset(190, 390));
    await g.moveBy(const Offset(25, 0));
    await t.pump();
    expect(
        t.state<CubeAdSurfaceState>(find.byType(CubeAdSurface)).angle,
        // Recognition also delivers this initial displacement. It must apply
        // to the actual interpolated angle, never the previous settled face.
        closeTo(displayed + 25 / 393 * math.pi / 2, 1e-8));
    final current = anchor(t, 0);
    await g.moveBy(const Offset(35, 0));
    await t.pump();
    final right = anchor(t, 0);
    expect(right, greaterThan(current));
    await g.moveBy(const Offset(-35, 0));
    await t.pump();
    expect(anchor(t, 0), closeTo(current, 1e-6));
    await g.cancel();
    await t.pump();
    await t.pump(const Duration(milliseconds: 700));
    await t.pumpWidget(const SizedBox());
    await t.pump();
  });
  testWidgets(
      '3D host uses full safe viewport with stable overlays and static coverage',
      (t) async {
    final rows = <Map<String, dynamic>>[];
    for (final width in [320.0, 360.0, 393.0, 412.0, 480.0]) {
      final height = width * 2;
      await t.binding.setSurfaceSize(Size(width, height));
      final artworkSize = Size(width * 3, height * 3);
      final url = await art.cacheArtwork(
          artworkSize.width.round(), artworkSize.height.round());
      final ad = fixture.offer('three_d', 'feed').copyWith(imageUrl: url);
      for (final scale in [1.0, 2.0]) {
        await t.pumpWidget(MaterialApp(
            home: MediaQuery(
                data: MediaQueryData(
                    size: Size(width, height),
                    padding: const EdgeInsets.only(top: 24, bottom: 24),
                    textScaler: TextScaler.linear(scale),
                    disableAnimations: true),
                child: ImmersiveAdPage(
                    ad: ad,
                    active: false,
                    exposureKey: ad.exposureId,
                    onClose: () {},
                    billboard: true))));
        await t.pump();
        final viewport =
            t.getRect(find.byKey(const Key('immersive-ad-viewport')));
        expect(viewport, Rect.fromLTWH(0, 0, width, height));
        final close = t.getRect(find.byKey(const Key('immersive-ad-close')));
        expect(Rect.fromLTWH(0, 24, width, height - 48).contains(close.center),
            isTrue);
        expect(close.height, greaterThanOrEqualTo(48));
        expect(find.text('Sponsored'), findsOneWidget);
        final fit = applyBoxFit(BoxFit.contain, artworkSize, viewport.size);
        expect(fit.destination, viewport.size);
        rows.add({
          'width': width,
          'text_scale': scale,
          'creative_viewport': [viewport.width, viewport.height],
          'portrait_contain_pixel_coverage': fit.destination.width *
              fit.destination.height /
              (viewport.width * viewport.height)
        });
        expect(t.takeException(), isNull);
      }
      await t.pumpWidget(MaterialApp(
          home: MediaQuery(
              data: MediaQueryData(
                  size: Size(width, height),
                  padding: const EdgeInsets.only(top: 24, bottom: 24)),
              child: FullScreenAdImage(imageUrl: url))));
      await t.pump();
      await t.pump();
      expect(t.getSize(find.byType(FullScreenAdImage)), Size(width, height));
      expect(find.byType(AdCreativeImage), findsOneWidget);
    }
    File('build/reports/ads-continuous-reliability-20261130/viewport.json')
        .writeAsStringSync(jsonEncode(rows));
    await t.pumpWidget(const SizedBox());
    await t.pump();
    await t.binding.setSurfaceSize(null);
  });
  test('wraparound geometry remains equivalent for both angular directions',
      () {
    for (final degree in [0, 15, 30, 45, 60, 75, 90, 180, 270, 360]) {
      final a = degree * math.pi / 180;
      for (final f in CubeAdSurface.billboardFaces(a)) {
        final p = MatrixUtils.transformPoint(
            CubeAdSurface.billboardFaceTransform(const Size(393, 786), a, f),
            Offset.zero);
        final q = MatrixUtils.transformPoint(
            CubeAdSurface.billboardFaceTransform(
                const Size(393, 786), a - 2 * math.pi, f),
            Offset.zero);
        expect((p - q).distance, lessThan(1e-6));
      }
    }
  });
}
