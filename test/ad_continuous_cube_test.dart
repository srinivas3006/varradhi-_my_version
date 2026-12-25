import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import '../tools/ad_aspect_fixtures.dart';

const output = String.fromEnvironment('ADS_CONTINUOUS_ROTATION_DIR',
    defaultValue: 'build/reports/immersive-ad-correction/rotation');
const angles = [0, 30, 45, 60, 90, 135, 180, 225, 270, 315, 360];
Future<void> capture(WidgetTester t, String path) async {
  await t.runAsync(() async {
    final image = await t
        .renderObject<RenderRepaintBoundary>(
            find.byKey(const Key('solid-capture')))
        .toImage();
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    File(path).writeAsBytesSync(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
  });
  setUp(() =>
      VisibilityDetectorController.instance.updateInterval = Duration.zero);
  test('solid shared-coordinate edges remain connected over720 degrees', () {
    const viewport = Size(393, 852);
    final rows = <Map<String, dynamic>>[];
    for (var d = -360; d <= 720; d++) {
      final angle = d * math.pi / 180;
      final faces = CubeAdSurface.billboardFaces(angle);
      expect(faces.length, inInclusiveRange(1, 2));
      for (var f = 0; f < 4; f++) {
        final first = CubeAdSurface.billboardFaceTransform(viewport, angle, f);
        final radius = viewport.width / 2;
        final axisW = first.entry(3, 3) - radius * first.entry(3, 2);
        final axisX = (first.entry(0, 3) - radius * first.entry(0, 2)) / axisW;
        final axisY = (first.entry(1, 3) - radius * first.entry(1, 2)) / axisW;
        expect(axisX.abs(), lessThan(1e-7),
            reason: 'Stable projected rotation axis at$d');
        expect(axisY.abs(), lessThan(1e-7));
        final next =
            CubeAdSurface.billboardFaceTransform(viewport, angle, (f + 1) % 4);
        for (final y in [-viewport.height / 2, viewport.height / 2]) {
          final a =
              MatrixUtils.transformPoint(first, Offset(viewport.width / 2, y));
          final b =
              MatrixUtils.transformPoint(next, Offset(-viewport.width / 2, y));
          expect((a - b).distance, lessThan(1e-7),
              reason: 'Shared edge $f at$d');
        }
        expect(first.storage.every((n) => n.isFinite), true);
      }
      for (final f in faces) {
        final matrix = CubeAdSurface.billboardFaceTransform(viewport, angle, f);
        for (final x in [-viewport.width / 2, viewport.width / 2]) {
          for (final y in [-viewport.height / 2, viewport.height / 2]) {
            final p = MatrixUtils.transformPoint(matrix, Offset(x, y));
            expect(p.dx.abs(), lessThanOrEqualTo(viewport.width / 2 + 1e-7));
            expect(p.dy.abs(), lessThanOrEqualTo(viewport.height / 2 + 1e-7));
          }
        }
      }
      if (angles.contains(d)) {
        rows.add({
          'degrees': d,
          'visible_faces': faces,
          'shared_edges': 'coincident',
          'projected_corners': 'finite and contained'
        });
      }
    }
    Directory(output).createSync(recursive: true);
    File('$output/projection.json').writeAsStringSync(jsonEncode({
      'geometry':
          'P * ViewTranslation * GlobalYRotation * FaceYRotation * FaceTranslation',
      'dimensions': [393, 852, 393],
      'camera_distance': 1572,
      'mode': 'SINGLE-CREATIVE 360 MODE',
      'tested_degrees': 1081,
      'top_bottom':
          'camera Y=0 lies within cuboid height; both cap outward normals face away',
      'note':
          'Geometry fitting exposes some background at diagonal angles; no all-pixel coverage claim',
      'rows': rows
    }));
  });
  testWidgets(
      'two revolutions retain unbounded angle and pause/resume continuity',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final url =
        await cacheAuditArtwork('SYNTHETIC SINGLE CREATIVE 360', 1080, 2340);
    final key = GlobalKey<CubeAdSurfaceState>();
    Widget scene({bool active = true, bool reduced = false}) => MaterialApp(
        home: MediaQuery(
            data: MediaQueryData(
                size: const Size(393, 852), disableAnimations: reduced),
            child: AdActivityScope(
                active: active,
                child:
                    CubeAdSurface(key: key, imageUrl: url, immersive: true))));
    await t.pumpWidget(scene());
    await t.pump();
    await t.pump();
    for (var frame = 0; frame < 300; frame++) {
      await t.pump(const Duration(milliseconds: 100));
    }
    expect(key.currentState!.angle, lessThan(-4 * math.pi));
    final angle = key.currentState!.angle;
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.pump(const Duration(seconds: 10));
    expect(key.currentState!.angle, angle);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pump();
    expect(key.currentState!.angle, angle);
    await t.pump(const Duration(milliseconds: 100));
    expect(key.currentState!.angle, lessThan(angle));
    expect(key.currentState!.angle, greaterThan(angle - math.pi / 60));
    await t.pumpWidget(scene(active: false));
    final inactive = key.currentState!.angle;
    await t.pump(const Duration(seconds: 5));
    expect(key.currentState!.angle, inactive);
    await t.pumpWidget(scene(reduced: true));
    final still = key.currentState!.angle;
    expect(still, inactive);
    await t.pump(const Duration(seconds: 5));
    expect(key.currentState!.angle, still);
    await t.pumpWidget(const SizedBox());
    await t.pump();
    expect(t.takeException(), isNull);
  });

  testWidgets('immersive cruise speed can change without jumping', (t) async {
    final key = GlobalKey<CubeAdSurfaceState>();
    Widget scene(double seconds) => MaterialApp(
          home: CubeAdSurface(
            key: key,
            imageUrl: '',
            immersive: true,
            revolutionSeconds: seconds,
            faceArtworks: List.filled(4, const ColoredBox(color: Colors.blue)),
          ),
        );
    await t.pumpWidget(scene(12));
    await t.pump();
    await t.pump(const Duration(seconds: 2));
    final before = key.currentState!.angle;
    await t.pumpWidget(scene(10));
    expect(key.currentState!.angle, before);
    await t.pump();
    await t.pump(const Duration(seconds: 3));
    final cruising = key.currentState!.angle;
    await t.pump(const Duration(seconds: 1));
    expect(key.currentState!.angle - cruising, closeTo(-math.pi / 5, 1e-4));
  });

  testWidgets('rightward fling decays into leftward automatic motion', (t) async {
    final key = GlobalKey<CubeAdSurfaceState>();
    await t.pumpWidget(MaterialApp(
      home: CubeAdSurface(
        key: key,
        imageUrl: '',
        immersive: true,
        faceArtworks: List.filled(4, const ColoredBox(color: Colors.blue)),
      ),
    ));
    await t.pump();
    await t.fling(find.byKey(key), const Offset(200, 0), 1400);
    await t.pump();
    final release = key.currentState!.angle;
    await t.pump(const Duration(milliseconds: 80));
    final momentum = key.currentState!.angle;
    expect(momentum, greaterThan(release));
    await t.pump(const Duration(seconds: 2));
    expect(key.currentState!.angle, lessThan(momentum));
  });
  testWidgets('drag follows finger in the projected solid and never clicks',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 852));
    addTearDown(() => t.binding.setSurfaceSize(null));
    var clicks = 0;
    final key = GlobalKey<CubeAdSurfaceState>();
    final url = await cacheAuditArtwork('SYNTHETIC GESTURE', 1080, 2340);
    await t.pumpWidget(MaterialApp(
        home: CubeAdSurface(
            key: key, imageUrl: url, immersive: true, onTap: () => clicks++)));
    await t.pump();
    await t.pump();
    final g = await t.startGesture(const Offset(150, 350));
    await g.moveBy(const Offset(20, 0));
    await t.pump();
    final start = key.currentState!.angle;
    await g.moveBy(const Offset(60, 0));
    await t.pump();
    final right = key.currentState!.angle;
    expect(right, greaterThan(start));
    final projected = MatrixUtils.transformPoint(
        CubeAdSurface.billboardFaceTransform(const Size(393, 852), right, 0),
        Offset.zero);
    expect(projected.dx, greaterThan(0));
    await g.moveBy(const Offset(-120, 0));
    await t.pump();
    expect(key.currentState!.angle, lessThan(right));
    await g.up();
    await t.pump(const Duration(milliseconds: 400));
    expect(clicks, 0);
    await t.pumpWidget(const SizedBox());
    await t.pump();
  });
  if (const bool.fromEnvironment('CAPTURE_360')) {
    testWidgets(
        'capture11 rendered angles and two complete continuous revolutions',
        (t) async {
      Directory('$output/angles').createSync(recursive: true);
      Directory('$output/frames').createSync(recursive: true);
      await t.binding.setSurfaceSize(const Size(393, 852));
      addTearDown(() => t.binding.setSurfaceSize(null));
      const labels = ['FRONT', 'LEFT', 'BACK', 'RIGHT'];
      const colors = [
        Color(0xffa8343d),
        Color(0xffa16c12),
        Color(0xff22714d),
        Color(0xff205d93)
      ];
      Widget scene(double angle, bool active,
              {GlobalKey<CubeAdSurfaceState>? key}) =>
          MaterialApp(
              home: RepaintBoundary(
                  key: const Key('solid-capture'),
                  child: ColoredBox(
                      color: const Color(0xff101820),
                      child: AdActivityScope(
                          active: active,
                          child: CubeAdSurface(
                              key: key ?? UniqueKey(),
                              imageUrl: '',
                              faceArtworks: [
                                for (var i = 0; i < labels.length; i++)
                                  ColoredBox(
                                    color: colors[i],
                                    child: Center(
                                        child: Text(labels[i],
                                            style: const TextStyle(
                                                fontFamily: 'Mandali',
                                                decoration: TextDecoration.none,
                                                color: Colors.white,
                                                fontSize: 50))),
                                  ),
                              ],
                              initialAngle: angle,
                              immersive: true)))));
      for (final degrees in angles) {
        await t.pumpWidget(scene(degrees * math.pi / 180, false));
        await t.pump();
        await t.pump();
        await capture(t, '$output/angles/$degrees.png');
      }
      final key = GlobalKey<CubeAdSurfaceState>();
      await t.pumpWidget(scene(0, true, key: key));
      await t.pump();
      await t.pump();
      final timeline = <Map<String, dynamic>>[];
      var previousAngle = double.infinity;
      for (var frame = 0; frame <= 300; frame++) {
        if (frame > 0) await t.pump(const Duration(microseconds: 83333));
        final angle = key.currentState!.angle;
        expect(angle, lessThan(previousAngle));
        previousAngle = angle;
        timeline.add(
            {'frame': frame, 'seconds': frame / 12, 'angle_radians': angle});
        await capture(
            t, '$output/frames/${frame.toString().padLeft(4, '0')}.png');
      }
      expect(key.currentState!.angle, lessThan(-4 * math.pi));
      File('$output/timeline.json').writeAsStringSync(jsonEncode({
        'scope':
            'actual Flutter test raster frames; not native Android playback/performance',
        'frames_per_second': 12,
        'duration_seconds': 25,
        'revolutions': -previousAngle / (2 * math.pi),
        'timeline': timeline
      }));
      await t.pumpWidget(const SizedBox());
      await t.pump();
    });
  }
}
