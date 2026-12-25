import 'dart:io';
import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/ads/ad_edge_extension.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/immersive_ad_page.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'ad_experience_test.dart' as fixture;

Future<String> source() async {
  const url = 'https://fixture.invalid/edge-final-90x160.png';
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  canvas.drawColor(Colors.white, BlendMode.src);
  canvas.drawRect(
      const Rect.fromLTWH(0, 0, 90, 10), Paint()..color = Colors.red);
  canvas.drawRect(
      const Rect.fromLTWH(0, 150, 90, 10), Paint()..color = Colors.green);
  canvas.drawRect(
      const Rect.fromLTWH(0, 10, 10, 140), Paint()..color = Colors.blue);
  canvas.drawRect(
      const Rect.fromLTWH(80, 10, 10, 140), Paint()..color = Colors.orange);
  final picture = recorder.endRecording();
  final image = await picture.toImage(90, 160);
  picture.dispose();
  PaintingBinding.instance.imageCache.putIfAbsent(
      const CachedNetworkImageProvider(url),
      () => OneFrameImageStreamCompleter(
          Future.value(ImageInfo(image: image.clone()))));
  image.dispose();
  return url;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('decorative disclosure passes horizontal drag to actual creative',
      (t) async {
    await t.binding.setSurfaceSize(const Size(393, 786));
    addTearDown(() => t.binding.setSurfaceSize(null));
    AppState.instance.deviceId = 'edge-hit-test-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = fixture.TraceApi();
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    final ad =
        fixture.offer('three_d', 'feed').copyWith(imageUrl: await source());
    await t.pumpWidget(MaterialApp(
        home: ImmersiveAdPage(
            ad: ad,
            active: true,
            exposureKey: ad.exposureId,
            onClose: () {},
            billboard: true)));
    await t.pump();
    await t.pump(const Duration(milliseconds: 10));
    final gesture = await t.startGesture(t.getCenter(find.text('Sponsored')));
    await gesture.moveBy(const Offset(25, 0));
    await t.pump();
    await gesture.moveBy(const Offset(90, 0));
    await t.pump();
    final matrix = t
        .widget<Transform>(find.byKey(const ValueKey('cube-face-0')))
        .transform;
    expect(MatrixUtils.transformPoint(matrix, Offset.zero).dx, greaterThan(0));
    await gesture.cancel();
    await t.pump();
    await t.pump(const Duration(milliseconds: 700));
    await t.pumpWidget(const SizedBox());
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(t.takeException(), isNull);
  });
  for (final size in [
    const Size(180, 400),
    const Size(360, 200),
    const Size(180, 320)
  ]) {
    testWidgets('actual edge pixels extend without changing foreground $size',
        (t) async {
      await t.binding.setSurfaceSize(size);
      addTearDown(() => t.binding.setSurfaceSize(null));
      final url = await source();
      await t.pumpWidget(MaterialApp(
          home: RepaintBoundary(
              key: const Key('capture-edge'),
              child: AdEdgeExtension(
                  imageUrl: url,
                  child:
                      AdCreativeImage(imageUrl: url, fit: BoxFit.contain)))));
      await t.pump();
      await t.pump();
      final boundary = t.renderObject<RenderRepaintBoundary>(
          find.byKey(const Key('capture-edge')));
      await t.runAsync(() async {
        final image = await boundary.toImage();
        final raw = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
        Color pixel(int x, int y) {
          final i = (y * image.width + x) * 4;
          return Color.fromARGB(raw!.getUint8(i + 3), raw.getUint8(i),
              raw.getUint8(i + 1), raw.getUint8(i + 2));
        }

        final fitted = applyBoxFit(BoxFit.contain, const Size(90, 160), size);
        final rect =
            Alignment.center.inscribe(fitted.destination, Offset.zero & size);
        expect(
            pixel((size.width / 2).floor(), (size.height / 2).floor())
                .toARGB32(),
            Colors.white.toARGB32(),
            reason: 'foreground center preserved');
        if (rect.top > 0) {
          expect(pixel((size.width / 2).floor(), 1).toARGB32(),
              Colors.red.toARGB32());
          expect(pixel((size.width / 2).floor(), image.height - 2).toARGB32(),
              Colors.green.toARGB32());
        }
        if (rect.left > 0) {
          expect(pixel(1, (size.height / 2).floor()).toARGB32(),
              Colors.blue.toARGB32());
          expect(pixel(image.width - 2, (size.height / 2).floor()).toARGB32(),
              Colors.orange.toARGB32());
        }
        final png = await image.toByteData(format: ui.ImageByteFormat.png);
        File('build/reports/ad-edge-final/edge-${image.width}x${image.height}.png')
            .writeAsBytesSync(png!.buffer.asUint8List());
        image.dispose();
      });
      await t.pumpWidget(const SizedBox());
      await t.pump();
      expect(t.takeException(), isNull);
    });
  }
}
