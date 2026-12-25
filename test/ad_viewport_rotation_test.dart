import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_artwork.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';

import 'ad_aspect_cube_coverage_test.dart' show clippedArea;

const output = String.fromEnvironment('ADS_CMR_OUTPUT',
    defaultValue: 'build/reports/cmr-immersive-projection');
const syntheticFourth = 'build/reports/cmr-immersive-projection/'
    'synthetic-fourth-1080x2340.png';
const poses = [0, 15, 30, 45, 60, 75, 90, 135, 180, 225, 270, 315, 360];

Iterable<Matrix4> _previousProjection(Size size, double angle) sync* {
  final faces = <Matrix4>[
    for (var face = 0; face < 4; face++)
      if (math.cos(angle + face * math.pi / 2) > 1 / 9)
        Matrix4.identity()
          ..setEntry(3, 2, -1 / (4 * size.width))
          ..translateByDouble(0, 0, -size.width / 2, 1)
          ..rotateY(angle + face * math.pi / 2)
          ..translateByDouble(0, 0, size.width / 2, 1)
  ];
  var extent = 1.0;
  for (final face in faces) {
    for (final x in [-size.width / 2, size.width / 2]) {
      final point =
          MatrixUtils.transformPoint(face, Offset(x, size.height / 2));
      extent = math.max(extent, 2 * point.dx.abs() / size.width);
      extent = math.max(extent, 2 * point.dy.abs() / size.height);
    }
  }
  for (final face in faces) {
    yield Matrix4.identity()
      ..scaleByDouble(1 / extent, 1 / extent, 1, 1)
      ..multiply(face);
  }
}

({Rect bounds, double coverage, double scale, double eye}) _measure(
    Size size, List<Matrix4> faces) {
  final viewport = Offset.zero & size;
  Rect? bounds;
  var coverage = 0.0;
  for (final face in faces) {
    final corners = [
      for (final point in [
        viewport.topLeft,
        viewport.topRight,
        viewport.bottomRight,
        viewport.bottomLeft
      ])
        MatrixUtils.transformPoint(face, point - viewport.center) +
            viewport.center,
    ];
    coverage += clippedArea(corners, size) / (size.width * size.height);
    for (final corner in corners) {
      final point = Rect.fromPoints(corner, corner);
      bounds = bounds?.expandToInclude(point) ?? point;
    }
  }
  final m = faces.first;
  final u = m.entry(3, 0), v = m.entry(3, 2);
  return (
    bounds: bounds!,
    coverage: coverage,
    scale: m.entry(1, 1),
    eye: (m.entry(3, 3) - v * size.width / 2) /
        (size.width * math.sqrt(u * u + v * v)),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() =>
      VisibilityDetectorController.instance.updateInterval = Duration.zero);

  test(
      'fixed camera fills the viewport while contained mixed artwork stays safe',
      () {
    final rows = <Map<String, Object>>[];
    for (final size in [
      for (final height in [640.0, 720.0, 780.0, 800.0, 840.0])
        Size(360, height),
      const Size(384, 794),
      const Size(320, 680),
      const Size(412, 940),
    ]) {
      final center = size.center(Offset.zero);
      const mixed = [
        Size(1080, 2340),
        Size(720, 1280),
        Size(1080, 2340),
        Size(1080, 1920)
      ];
      for (var degrees = 0; degrees <= 360; degrees++) {
        final angle = degrees * math.pi / 180;
        final faces = CubeAdSurface.viewportFaces(angle);
        Matrix4 matrix(int face) =>
            CubeAdSurface.viewportFaceTransform(size, angle, face);
        Offset project(Matrix4 transform, Offset point) =>
            MatrixUtils.transformPoint(transform, point) + center;
        final measured = _measure(size, faces.map(matrix).toList());
        expect(measured.eye, closeTo(10.5, 1e-8));
        expect(measured.scale, 1);
        expect(measured.coverage, greaterThan(.965));
        if (degrees % 90 == 0) expect(measured.coverage, closeTo(1, 1e-8));
        for (var face = 0; face < 4; face++) {
          for (final y in [-center.dy, center.dy]) {
            expect(
              (project(matrix(face), Offset(center.dx, y)) -
                      project(matrix((face + 1) % 4), Offset(-center.dx, y)))
                  .distance,
              lessThan(1e-7),
            );
          }
        }
        final artCoverage = <double>[];
        for (final sources in [List.filled(4, size), mixed]) {
          var area = 0.0;
          for (final face in faces) {
            final transform = matrix(face);
            final art =
                CubeAdSurface.viewportArtworkBounds(size, sources[face]);
            if (art.isEmpty) continue;
            expect(art.width / art.height,
                closeTo(sources[face].aspectRatio, 1e-8));
            final quad = [
              art.topLeft,
              art.topRight,
              art.bottomRight,
              art.bottomLeft
            ].map((point) => project(transform, point)).toList();
            expect(quad[0].dx, lessThan(quad[1].dx));
            expect(quad[0].dy, lessThan(quad[3].dy));
            for (final point in quad) {
              expect(point.dx, inInclusiveRange(-1e-7, size.width + 1e-7));
              expect(point.dy, inInclusiveRange(-1e-7, size.height + 1e-7));
            }
            area += clippedArea(quad, size);
          }
          artCoverage.add(area / (size.width * size.height));
        }
        if (poses.contains(degrees)) {
          final old = _measure(size, [
            for (final face in CubeAdSurface.billboardFaces(angle))
              CubeAdSurface.billboardFaceTransform(size, angle, face),
          ]);
          final bounds = measured.bounds.intersect(Offset.zero & size);
          rows.add({
            'angle': degrees,
            'viewport': [size.width, size.height],
            'before_face_polygon': old.coverage,
            'after_face_polygon': measured.coverage,
            'after_matched_artwork_polygon': artCoverage.first,
            'after_mixed_artwork_polygon': artCoverage.last,
            'visible_bounds': [
              bounds.left,
              bounds.top,
              bounds.right,
              bounds.bottom
            ],
            'top_gap': bounds.top,
            'bottom_gap': size.height - bounds.bottom,
            'left_gap': bounds.left,
            'right_gap': size.width - bounds.right,
            'eye_distance_in_widths': measured.eye,
            'scale': measured.scale,
          });
        }
      }
    }
    Directory(output).createSync(recursive: true);
    File('$output/cmr-angular-coverage.json')
        .writeAsStringSync(const JsonEncoder.withIndent('  ').convert(rows));
  });

  test('adaptive framing increases oblique coverage without clipping', () {
    final rows = <Map<String, Object>>[];
    for (final (width, aspect) in [
      (320.0, 16.0),
      (360.0, 18.0),
      (393.0, 19.5),
      (412.0, 20.0),
      (480.0, 21.0)
    ]) {
      final size = Size(width, width * aspect / 9);
      double? previousScale;
      for (var degrees = 0; degrees <= 360; degrees++) {
        final angle = degrees * math.pi / 180;
        final after = _measure(size, [
          for (final face in CubeAdSurface.billboardFaces(angle))
            CubeAdSurface.billboardFaceTransform(size, angle, face),
        ]);
        final bounds = after.bounds;
        expect(bounds.left, greaterThanOrEqualTo(-1e-7));
        expect(bounds.top, greaterThanOrEqualTo(-1e-7));
        expect(bounds.right, lessThanOrEqualTo(size.width + 1e-7));
        expect(bounds.bottom, lessThanOrEqualTo(size.height + 1e-7));
        expect(after.eye, inInclusiveRange(1 + math.sqrt2 - 1e-7, 4.5 + 1e-7));
        if (previousScale != null) {
          expect((after.scale - previousScale).abs(), lessThan(.02));
        }
        previousScale = after.scale;
        if (!poses.contains(degrees)) continue;
        final before =
            _measure(size, _previousProjection(size, angle).toList());
        if (degrees % 90 == 0) {
          expect(after.coverage, closeTo(1, 1e-7));
        } else if (degrees % 90 == 15 || degrees % 90 == 75) {
          expect(after.coverage, closeTo(before.coverage, 1e-7));
        } else {
          expect(after.coverage - before.coverage, greaterThan(.005));
          expect(after.bounds.height - before.bounds.height,
              greaterThan(.04 * size.height));
        }
        Map<String, Object> entry(
                ({Rect bounds, double coverage, double scale, double eye}) m) =>
            {
              'bounds': [
                m.bounds.left,
                m.bounds.top,
                m.bounds.right,
                m.bounds.bottom
              ],
              'coverage': m.coverage,
              'top_gap': m.bounds.top,
              'bottom_gap': size.height - m.bounds.bottom,
              'scale': m.scale,
              'camera_distance_in_widths': m.eye,
            };
        rows.add({
          'angle': degrees,
          'size': [size.width, size.height],
          'before': entry(before),
          'after': entry(after),
        });
      }
    }
    Directory(output).createSync(recursive: true);
    File('$output/angular-coverage.json')
        .writeAsStringSync(const JsonEncoder.withIndent('  ').convert(rows));
  });

  test(
      'solid uses the full viewport at cardinal poses and keeps artwork upright',
      () {
    for (final size in [
      const Size(360, 780),
      const Size(393, 852),
      const Size(780, 360)
    ]) {
      for (var degrees = -360; degrees <= 720; degrees++) {
        final angle = degrees * math.pi / 180;
        final faces = CubeAdSurface.billboardFaces(angle);
        if (degrees % 90 == 0) {
          expect(faces, [(-degrees ~/ 90) % 4]);
        }
        for (final face in faces) {
          final matrix =
              CubeAdSurface.billboardFaceTransform(size, angle, face);
          expect(matrix.storage.every((v) => v.isFinite), true);
          final points = [
            Offset(-size.width / 2, -size.height / 2),
            Offset(size.width / 2, -size.height / 2),
            Offset(size.width / 2, size.height / 2),
            Offset(-size.width / 2, size.height / 2),
          ]
              .map((p) =>
                  MatrixUtils.transformPoint(matrix, p) +
                  size.center(Offset.zero))
              .toList();
          expect(points[1].dx, greaterThan(points[0].dx));
          expect(points[3].dy, greaterThan(points[0].dy));
          for (final point in points) {
            expect(point.dx, inInclusiveRange(-1e-7, size.width + 1e-7));
            expect(point.dy, inInclusiveRange(-1e-7, size.height + 1e-7));
          }
          if (degrees % 90 == 0) {
            expect(points[0].distance, lessThan(1e-7));
            expect((points[2] - size.bottomRight(Offset.zero)).distance,
                lessThan(1e-7));
          }
        }
      }
    }
  });

  testWidgets('production immersive widget paints the projected labeled faces',
      (tester) async {
    const size = Size(360, 780);
    await tester.binding.setSurfaceSize(size);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final dir = Directory('$output/poses')..createSync(recursive: true);
    const names = ['FRONT', 'LEFT', 'BACK', 'RIGHT'];
    const colors = [Colors.red, Colors.amber, Colors.green, Colors.blue];
    for (final degrees in poses) {
      final angle = degrees * math.pi / 180;
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(MaterialApp(
          home: AdActivityScope(
              active: false,
              child: RepaintBoundary(
                  key: const Key('viewport-capture'),
                  child: CubeAdSurface(
                    imageUrl: '',
                    immersive: true,
                    initialAngle: angle,
                    faceMaterials: [
                      for (final color in colors)
                        LinearGradient(colors: [color, color])
                    ],
                    faceArtworks: [
                      for (var i = 0; i < names.length; i++)
                        ColoredBox(
                            color: colors[i],
                            child: Center(
                                child: Text(names[i],
                                    style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 20,
                                        decoration: TextDecoration.none),
                                    textDirection: TextDirection.ltr)))
                    ],
                  )))));
      await tester.pump();
      expect(tester.getSize(find.byType(CubeAdSurface)), size);
      for (final face in CubeAdSurface.viewportFaces(angle)) {
        final expected = CubeAdSurface.viewportFaceTransform(size, angle, face);
        final art = CubeAdSurface.viewportArtworkBounds(size, size);
        expect(find.text(names[face]),
            art.isEmpty ? findsNothing : findsOneWidget);
        final transform =
            tester.widget<Transform>(find.byKey(ValueKey('cube-face-$face')));
        expect(transform.transform.storage, orderedEquals(expected.storage));
      }
      if (degrees == 45) {
        await expectLater(find.byKey(const Key('viewport-capture')),
            matchesGoldenFile('goldens/cmr-immersive-45.png'));
      }
      await tester.runAsync(() async {
        final image = await tester
            .renderObject<RenderRepaintBoundary>(
                find.byKey(const Key('viewport-capture')))
            .toImage();
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        File('${dir.path}/pose-$degrees.png')
            .writeAsBytesSync(bytes!.buffer.asUint8List());
        image.dispose();
      });
    }
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
    expect(tester.takeException(), isNull);
  });

  const localArt = String.fromEnvironment('ADS_CMR_LOCAL_ART');
  if (localArt.isNotEmpty) {
    testWidgets(
        'render the three locally matched creatives with a labeled fourth fixture',
        (tester) async {
      const size = Size(384, 794);
      await tester.binding.setSurfaceSize(size);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final images = <ui.Image>[];
      final materials = <Gradient?>[];
      final names = [
        '$localArt/ATC_3D_Ad_1080x2340.png',
        '$localArt/ATC_Poster_Ad_1080x2340.png',
        '$localArt/ATC_Interstitial_Ad_1080x2340.png',
        syntheticFourth,
      ];
      await tester.runAsync(() async {
        for (final name in names) {
          final bytes = await File(name).readAsBytes();
          final codec = await ui.instantiateImageCodec(bytes);
          try {
            final image = (await codec.getNextFrame()).image;
            images.add(image);
            expect(image.width, 1080);
            expect(image.height, 2340);
            materials.add(await CubeAdArtwork.sampleMaterial(image));
          } finally {
            codec.dispose();
          }
        }
      });
      addTearDown(() {
        for (final image in images) {
          image.dispose();
        }
      });
      final directory = Directory('$output/matched-artwork')
        ..createSync(recursive: true);
      const captureKey = Key('local-art-capture');
      for (final degrees in poses) {
        await tester.pumpWidget(MaterialApp(
          home: AdActivityScope(
            active: false,
            child: RepaintBoundary(
              key: captureKey,
              child: ColoredBox(
                color: const Color(0xff18252c),
                child: CubeAdSurface(
                  key: ValueKey(degrees),
                  imageUrl: '',
                  immersive: true,
                  initialAngle: degrees * math.pi / 180,
                  faceArtworks: [
                    for (final image in images) CubeAdArtwork(image: image),
                  ],
                  faceMaterials: materials,
                ),
              ),
            ),
          ),
        ));
        await tester.pump();
        await tester.runAsync(() async {
          final image = await tester
              .renderObject<RenderRepaintBoundary>(find.byKey(captureKey))
              .toImage();
          try {
            final bytes =
                await image.toByteData(format: ui.ImageByteFormat.png);
            File('${directory.path}/$degrees.png')
                .writeAsBytesSync(bytes!.buffer.asUint8List());
          } finally {
            image.dispose();
          }
        });
      }
      await tester.pumpWidget(const SizedBox());
      await tester.pump();
    });
  }

  testWidgets(
      'viewport rotation follows both drag directions without activating the ad',
      (tester) async {
    var clicks = 0;
    await tester.binding.setSurfaceSize(const Size(360, 780));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(
        home: CubeAdSurface(
      imageUrl: '',
      immersive: true,
      onTap: () => clicks++,
      faceArtworks:
          List.generate(4, (_) => const ColoredBox(color: Colors.blue)),
    )));
    await tester.pump();
    await tester.pump();
    double projectedX() => MatrixUtils.transformPoint(
            tester
                .widget<Transform>(find.byKey(const ValueKey('cube-face-0')))
                .transform,
            Offset.zero)
        .dx;
    await tester.pump(const Duration(milliseconds: 300));
    final automaticX = projectedX();
    expect(automaticX, lessThan(0));
    final gesture = await tester.startGesture(const Offset(150, 350));
    await tester.pump(const Duration(milliseconds: 250));
    expect(projectedX(), automaticX);
    await gesture.moveBy(const Offset(30, 0));
    await tester.pump();
    final beforeX = projectedX();
    await gesture.moveBy(const Offset(60, 0));
    await tester.pump();
    final rightX = projectedX();
    expect(rightX, greaterThan(beforeX));
    await gesture.moveBy(const Offset(-110, 0));
    await tester.pump();
    final leftX = projectedX();
    expect(leftX, lessThan(rightX));
    expect(clicks, 0);
    await gesture.cancel();
    await tester.pump();
    expect(projectedX(), leftX);
    await tester.pump(const Duration(milliseconds: 300));
    expect(projectedX(), lessThan(leftX));
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
  });
}
