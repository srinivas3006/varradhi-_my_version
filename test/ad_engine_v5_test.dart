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
import 'ad_engine_v4_test.dart' as artwork;

List<Offset> corners(Size size, Matrix4 matrix) => [
      Offset(-size.width / 2, -size.height / 2),
      Offset(size.width / 2, -size.height / 2),
      Offset(size.width / 2, size.height / 2),
      Offset(-size.width / 2, size.height / 2)
    ]
        .map((p) =>
            MatrixUtils.transformPoint(matrix, p) +
            Offset(size.width / 2, size.height / 2))
        .toList();

double area(List<Offset> p) {
  if (p.length < 3) return 0;
  var sum = 0.0;
  for (var i = 0; i < p.length; i++) {
    final a = p[i], b = p[(i + 1) % p.length];
    sum += a.dx * b.dy - b.dx * a.dy;
  }
  return sum.abs() / 2;
}

List<Offset> clip(List<Offset> polygon, Size size) {
  var result = polygon;
  for (var edge = 0; edge < 4; edge++) {
    final input = result;
    result = [];
    if (input.isEmpty) break;
    double distance(Offset p) => switch (edge) {
          0 => p.dx,
          1 => size.width - p.dx,
          2 => p.dy,
          _ => size.height - p.dy
        };
    for (var i = 0; i < input.length; i++) {
      final a = input[i], b = input[(i + 1) % input.length];
      final da = distance(a), db = distance(b);
      if (da >= 0) result.add(a);
      if ((da >= 0) != (db >= 0)) result.add(a + (b - a) * (da / (da - db)));
    }
  }
  return result;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
  });
  const directory = 'build/reports/ad-engine-v5';
  test('actual polygon coverage and shared edges across viewports', () {
    final rows = <Map<String, dynamic>>[];
    for (final width in [320.0, 360.0, 393.0, 412.0, 480.0]) {
      for (final aspect in [1.6, 2.0, 2.4]) {
        final size = Size(width, width * aspect);
        for (var degree = 0; degree <= 360; degree++) {
          final angle = degree * math.pi / 180;
          final next = CubeAdSurface.billboardFaces(angle)
              .map((f) => corners(
                  size, CubeAdSurface.billboardFaceTransform(size, angle, f)))
              .toList();
          final coverage =
              next.fold<double>(0, (s, p) => s + area(clip(p, size))) /
                  (size.width * size.height);
          expect(coverage, inInclusiveRange(.5, 1 + 1e-8),
              reason: '$width $aspect $degree');
          if (degree % 90 == 0) expect(coverage, closeTo(1, 1e-8));
          for (final polygon in next) {
            for (final p in polygon) {
              expect(p.dx.isFinite && p.dy.isFinite, isTrue);
            }
          }
          if (next.length == 2) {
            final matches = next[0]
                .where((a) => next[1].any((b) => (a - b).distance < 1e-6))
                .length;
            expect(matches, 2, reason: 'shared hinge at $degree');
          }
          if (width == 393 &&
              aspect == 2 &&
              [0, 15, 30, 45, 60, 75, 90, 135, 180, 225, 270, 315, 360]
                  .contains(degree)) {
            rows.add({
              'degrees': degree,
              'viewport': [size.width, size.height],
              'polygon_coverage': coverage,
              'corners':
                  next.map((p) => p.map((v) => [v.dx, v.dy]).toList()).toList()
            });
          }
        }
      }
    }
    File('$directory/geometry.json')
        .writeAsStringSync(const JsonEncoder.withIndent('  ').convert(rows));
  });
  testWidgets('deterministic actual Flutter renders at acceptance angles',
      (t) async {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    await t.binding.setSurfaceSize(const Size(393, 786));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final url = await artwork.cacheArtwork(1080, 2160);
    for (final degree in [
      0,
      15,
      30,
      45,
      60,
      75,
      90,
      135,
      180,
      225,
      270,
      315,
      360
    ]) {
      await t.pumpWidget(MaterialApp(
          home: MediaQuery(
              data: const MediaQueryData(size: Size(393, 786)),
              child: RepaintBoundary(
                  key: const Key('v5-capture'),
                  child: CubeAdSurface(
                      key: ValueKey(degree),
                      imageUrl: url,
                      immersive: true,
                      initialAngle: degree * math.pi / 180)))));
      await t.pump();
      final boundary = t.renderObject<RenderRepaintBoundary>(
          find.byKey(const Key('v5-capture')));
      await t.runAsync(() async {
        final image = await boundary.toImage();
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        File('$directory/angle-$degree.png')
            .writeAsBytesSync(bytes!.buffer.asUint8List());
        image.dispose();
      });
      expect(t.takeException(), isNull);
    }
    await t.pumpWidget(const SizedBox());
    await t.pump();
  });
}
