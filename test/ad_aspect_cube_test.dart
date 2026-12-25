import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import '../tools/ad_aspect_fixtures.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() =>
      VisibilityDetectorController.instance.updateInterval = Duration.zero);
  for (final degrees in [0, 30, 45, 60, 90, 180, 270, 360]) {
    testWidgets('6:13 immersive solid framing at $degrees degrees', (t) async {
      const size = Size(393, 852);
      await t.binding.setSurfaceSize(size);
      addTearDown(() => t.binding.setSurfaceSize(null));
      final url = await cacheAuditArtwork('three_d', 1080, 2340);
      await t.pumpWidget(MaterialApp(
          home: AdActivityScope(
              active: false,
              child: RepaintBoundary(
                  key: const Key('capture'),
                  child: CubeAdSurface(
                      imageUrl: url,
                      immersive: true,
                      initialAngle: degrees * math.pi / 180)))));
      await t.pump();
      await t.pump();
      final polygons = <Path>[];
      for (final face
          in CubeAdSurface.billboardFaces(degrees * math.pi / 180)) {
        final transform = t
            .widget<Transform>(find.byKey(ValueKey('cube-face-$face')))
            .transform;
        final corners = [
          Offset.zero,
          Offset(size.width, 0),
          Offset(size.width, size.height),
          Offset(0, size.height)
        ];
        final points = corners
            .map((p) =>
                MatrixUtils.transformPoint(
                    transform, p - size.center(Offset.zero)) +
                size.center(Offset.zero))
            .toList();
        polygons.add(Path()..addPolygon(points, true));
        for (final p in points) {
          expect(p.dx, inInclusiveRange(-1e-7, size.width + 1e-7));
          expect(p.dy, inInclusiveRange(-1e-7, size.height + 1e-7));
        }
      }
      expect(polygons, isNotEmpty);
      await t.runAsync(() async {
        final image = await t
            .renderObject<RenderRepaintBoundary>(
                find.byKey(const Key('capture')))
            .toImage();
        final data = await image.toByteData(format: ui.ImageByteFormat.png);
        Directory(
                'build/reports/ads-continuous-reliability-20261130/aspect-angles')
            .createSync(recursive: true);
        File('build/reports/ads-continuous-reliability-20261130/aspect-angles/$degrees.png')
            .writeAsBytesSync(data!.buffer.asUint8List());
        image.dispose();
      });
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump();
    });
  }
}
