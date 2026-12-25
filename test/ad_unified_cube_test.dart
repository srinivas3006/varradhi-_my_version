import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/ads/ad_edge_extension.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_artwork.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';

import '../tools/ad_aspect_fixtures.dart';
import 'ad_aspect_cube_coverage_test.dart' show clippedArea;

const output = String.fromEnvironment('ADS_UNIFIED_OUTPUT',
    defaultValue: 'build/reports/unified-immersive-cube');
const standard = Size(1080, 2340);
const angles = [0, 15, 30, 45, 60, 75, 90, 135, 180, 225, 270, 315, 360];
const rootKey = Key('unified-cube-capture');
const matchedSingle = String.fromEnvironment('ADS_UNIFIED_LOCAL_SINGLE');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
  });
  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });

  testWidgets('an idle immersive surface reports a failed decode once',
      (t) async {
    const url = 'https://fixture.invalid/unified-cube/failed.png';
    final decode = Completer<ImageInfo>();
    PaintingBinding.instance.imageCache.putIfAbsent(
      const CachedNetworkImageProvider(url),
      () => OneFrameImageStreamCompleter(decode.future),
    );
    var failures = 0;
    await t.pumpWidget(MaterialApp(
      home: AdActivityScope(
        active: false,
        child: CubeAdSurface(
          imageUrl: url,
          immersive: true,
          onFailed: () => failures++,
        ),
      ),
    ));
    await t.pumpAndSettle();
    expect(t.binding.hasScheduledFrame, isFalse);
    decode.completeError(StateError('Fixture failed to decode'));
    await t.idle();
    expect(t.binding.hasScheduledFrame, isTrue);
    await t.pumpAndSettle();
    expect(failures, 1);
    expect(find.byIcon(Icons.broken_image_outlined), findsOneWidget);
  });

  testWidgets('single-image rotation waits for decoded pixels', (t) async {
    const url = 'https://fixture.invalid/unified-cube/pending.png';
    final decode = Completer<ImageInfo>();
    final key = GlobalKey<CubeAdSurfaceState>();
    PaintingBinding.instance.imageCache.putIfAbsent(
      const CachedNetworkImageProvider(url),
      () => OneFrameImageStreamCompleter(decode.future),
    );
    final image = await t.runAsync(() => auditArtwork('DECODE', 108, 234));
    await t.pumpWidget(MaterialApp(
      home: CubeAdSurface(key: key, imageUrl: url, immersive: true),
    ));
    await t.pump();
    await t.pump(const Duration(seconds: 2));
    expect(key.currentState!.angle, 0);
    expect(find.byType(AdPaintedCreative), findsNothing);
    decode.complete(ImageInfo(image: image!));
    await t.idle();
    await t.pump();
    expect(find.byType(AdPaintedCreative), findsOneWidget);
    await t.pump();
    await t.pump(const Duration(milliseconds: 300));
    expect(key.currentState!.angle, lessThan(0));
  });

  for (final (scenario, sizes) in [
    ('single-standard', <Size>[]),
    ('four-standard', List.filled(4, standard)),
    (
      'four-legacy',
      const [standard, Size(1080, 1920), Size(852, 1846), Size(1080, 1080)]
    ),
    if (matchedSingle.isNotEmpty) ('single-matched', <Size>[]),
  ]) {
    for (final viewport in [
      if (scenario == 'single-matched')
        const Size(384, 794)
      else ...[
        const Size(390, 845),
        for (final height in [640.0, 720.0, 800.0, 840.0]) Size(360, height),
      ]
    ]) {
      final label = viewport.width == 360
          ? '$scenario-${viewport.height.toInt()}'
          : scenario;
      testWidgets('$label uses one viewport and keeps all source pixels',
          (t) async {
        final matched = label == 'single-matched';
        await t.binding.setSurfaceSize(viewport);
        addTearDown(() => t.binding.setSurfaceSize(null));
        final single = sizes.isEmpty;
        final textures = <CubeAdArtwork>[];
        final materials = <Gradient?>[];
        var url = '';
        await t.runAsync(() async {
          if (matched) {
            url = 'https://fixture.invalid/unified-cube/matched-single.png';
            final codec = await ui
                .instantiateImageCodec(await File(matchedSingle).readAsBytes());
            final frame = await codec.getNextFrame();
            codec.dispose();
            PaintingBinding.instance.imageCache.putIfAbsent(
              CachedNetworkImageProvider(url),
              () => OneFrameImageStreamCompleter(
                  Future<ImageInfo>.value(ImageInfo(image: frame.image))),
            );
          } else if (single) {
            url = await cacheAuditArtwork('SINGLE 1080 x 2340', 1080, 2340);
          } else {
            for (var i = 0; i < sizes.length; i++) {
              final texture = CubeAdArtwork(
                image: await auditArtwork(
                    const ['FRONT', 'LEFT', 'BACK', 'RIGHT'][i],
                    sizes[i].width.toInt(),
                    sizes[i].height.toInt()),
              );
              textures.add(texture);
              materials.add(await CubeAdArtwork.sampleMaterial(texture.image));
            }
          }
        });
        addTearDown(() {
          for (final texture in textures) {
            texture.image.dispose();
          }
        });
        final dir = Directory('$output/$label')..createSync(recursive: true);
        final rows = <Map<String, Object>>[];

        for (final degrees in angles) {
          final angle = degrees * math.pi / 180;
          final pumpTime = Stopwatch()..start();
          await t.pumpWidget(MaterialApp(
            home: AdActivityScope(
              active: false,
              child: RepaintBoundary(
                key: rootKey,
                child: ColoredBox(
                  color: const Color(0xff101820),
                  child: CubeAdSurface(
                    key: ValueKey(degrees),
                    imageUrl: url,
                    immersive: true,
                    initialAngle: angle,
                    faceArtworks: single ? null : textures,
                    faceMaterials: single ? null : materials,
                  ),
                ),
              ),
            ),
          ));
          pumpTime.stop();
          for (var attempt = 0; attempt < 30; attempt++) {
            await t.pump();
            if (find.byType(RawImage).evaluate().isNotEmpty) break;
            await t.runAsync(
                () => Future<void>.delayed(const Duration(milliseconds: 10)));
          }
          expect(find.byType(RawImage), findsWidgets);
          expect(find.byType(AdEdgeExtension), findsNothing);
          expect(t.getSize(find.byType(CubeAdSurface)), viewport);
          if (single) {
            final images = t
                .widgetList<RawImage>(find.byType(RawImage))
                .map((raw) => raw.image)
                .toSet();
            expect(images, hasLength(1));
            expect(images.single!.width, 1080);
            expect(images.single!.height, 2340);
          }

          final bounds = Offset.zero & viewport;
          final center = bounds.center;
          var artArea = 0.0;
          var faceArea = 0.0;
          Rect? faceBounds;
          for (final face in CubeAdSurface.viewportFaces(angle)) {
            final expected =
                CubeAdSurface.viewportFaceTransform(viewport, angle, face);
            final key = ValueKey('cube-face-$face');
            final actual = t.widget<Transform>(find.byKey(key)).transform;
            expect(actual.storage, orderedEquals(expected.storage));
            expect(t.getSize(find.byKey(key)), viewport);
            expect(actual.entry(1, 1), 1);
            List<Offset> polygon(Rect local) => [
                  local.topLeft,
                  local.topRight,
                  local.bottomRight,
                  local.bottomLeft
                ]
                    .map((point) =>
                        MatrixUtils.transformPoint(actual, point) + center)
                    .toList();
            final faceQuad = polygon(bounds.shift(-center));
            for (final point in faceQuad) {
              final corner = Rect.fromPoints(point, point);
              faceBounds = faceBounds?.expandToInclude(corner) ?? corner;
            }
            faceArea += clippedArea(faceQuad, viewport);
            final artwork = CubeAdSurface.viewportArtworkBounds(
                viewport, single ? standard : sizes[face]);
            if (artwork.isEmpty) continue;
            final vertices = polygon(artwork);
            expect(vertices[0].dx, lessThan(vertices[1].dx));
            for (final point in vertices) {
              expect(point.dx, inInclusiveRange(-1e-7, viewport.width + 1e-7));
              expect(point.dy, inInclusiveRange(-1e-7, viewport.height + 1e-7));
            }
            artArea += clippedArea(vertices, viewport);
          }
          final area = viewport.width * viewport.height;
          final visibleBounds = faceBounds!.intersect(bounds);
          if (degrees % 90 == 0 && scenario != 'four-legacy') {
            final fitted = applyBoxFit(BoxFit.contain, standard, viewport);
            expect(
                artArea / area,
                closeTo(
                    fitted.destination.width * fitted.destination.height / area,
                    1e-7));
          }
          expect(faceArea / area, greaterThan(.965));
          if (viewport.width == 390 && scenario != 'four-legacy') {
            expect(artArea, closeTo(faceArea, 1e-6));
          }
          final row = <String, Object>{
            'angle': degrees,
            'viewport': [viewport.width, viewport.height],
            'physical_face': [viewport.width, viewport.height],
            'visible_face_bounds': [
              visibleBounds.left,
              visibleBounds.top,
              visibleBounds.right,
              visibleBounds.bottom
            ],
            'visible_face_fraction': faceArea / area,
            'visible_artwork_fraction': artArea / area,
            'top_exposed': visibleBounds.top,
            'bottom_exposed': viewport.height - visibleBounds.bottom,
            'background_fraction_each_vertical_half': (1 - faceArea / area) / 2,
            'creative_clipping': false,
            'scale': 1,
            'harness_widget_pump_us': pumpTime.elapsedMicroseconds,
          };
          rows.add(row);
          await t.runAsync(() async {
            final captureTime = Stopwatch()..start();
            final shot = await t
                .renderObject<RenderRepaintBoundary>(find.byKey(rootKey))
                .toImage();
            captureTime.stop();
            row['harness_to_image_us'] = captureTime.elapsedMicroseconds;
            try {
              final png = await shot.toByteData(format: ui.ImageByteFormat.png);
              await File('${dir.path}/$degrees.png')
                  .writeAsBytes(png!.buffer.asUint8List());
            } finally {
              shot.dispose();
            }
          });
        }
        File('${dir.path}/coverage.json').writeAsStringSync(
            const JsonEncoder.withIndent('  ').convert(rows));
        await t.pumpWidget(const SizedBox());
        await t.pump();
      });
    }
  }
}
