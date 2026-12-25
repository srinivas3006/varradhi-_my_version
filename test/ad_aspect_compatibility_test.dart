import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/unified_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const phase = String.fromEnvironment('AUDIT_PHASE', defaultValue: 'after');
  final results = <Map<String, dynamic>>[];
  const dir = 'build/reports/ad-aspect-audit-20261126';
  setUpAll(() async {
    AppState.instance.deviceId = 'aspect-audit-installation';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
  });
  testWidgets('write all thirteen controlled source fixtures', (t) async {
    await t.runAsync(() async {
      Directory('$dir/fixtures').createSync(recursive: true);
      for (final spec in auditFormats) {
        final image = await auditArtwork(spec.$1, spec.$2, spec.$3);
        final data = await image.toByteData(format: ui.ImageByteFormat.png);
        File('$dir/fixtures/${spec.$1}.png')
            .writeAsBytesSync(data!.buffer.asUint8List());
        image.dispose();
      }
    });
  });
  tearDownAll(() {
    Directory('$dir/$phase').createSync(recursive: true);
    File('$dir/$phase/measurements.json')
        .writeAsStringSync(jsonEncode(results));
  });
  for (final legacy in [
    (1080, 1920),
    (1080, 2220),
    (1080, 2400),
    (1080, 1350),
    (1080, 1080),
    (1200, 800),
    (1920, 1080),
    (1200, 200),
    (1200, 240)
  ]) {
    testWidgets('legacy contain geometry ${legacy.$1}x${legacy.$2}', (t) async {
      await t.binding.setSurfaceSize(const Size(393, 852));
      addTearDown(() => t.binding.setSurfaceSize(null));
      final ad = fixture.offer('poster', 'feed').copyWith(
          imageUrl: await cacheAuditArtwork('legacy', legacy.$1, legacy.$2));
      await t.pumpWidget(MaterialApp(
          home: SpotlightAdPage(
              ad: ad,
              active: false,
              exposureKey: ad.exposureId,
              onClose: () {})));
      await t.pump();
      await t.pump();
      await t.pump();
      final media = find.descendant(
          of: find.byType(AdPaintedCreative), matching: find.byType(RawImage));
      expect(media, findsOneWidget);
      final image = t.renderObject<RenderImage>(media);
      expect(image.fit, BoxFit.contain);
      final fitted = applyBoxFit(image.fit!,
          Size(legacy.$1.toDouble(), legacy.$2.toDouble()), image.size);
      expect(fitted.source.width, legacy.$1);
      expect(fitted.source.height, legacy.$2);
      expect(fitted.destination.aspectRatio,
          closeTo(legacy.$1 / legacy.$2, .00001));
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox.shrink());
      await t.pump();
    });
  }
  for (final spec in auditFormats.where((e) => !e.$1.startsWith('video'))) {
    for (final size in [
      const Size(320, 568),
      const Size(360, 640),
      const Size(360, 800),
      const Size(393, 852),
      const Size(412, 915),
      const Size(480, 1040),
      const Size(800, 1280),
      const Size(640, 360)
    ]) {
      testWidgets('$phase ${spec.$1} $size decoded artwork geometry',
          (t) async {
        await t.binding.setSurfaceSize(size);
        addTearDown(() => t.binding.setSurfaceSize(null));
        final url = await cacheAuditArtwork(spec.$1, spec.$2, spec.$3);
        final ad = fixture.offer(spec.$1, 'feed').copyWith(imageUrl: url);
        final immersive = ['three_d', 'poster', 'interstitial', 'full_screen']
            .contains(spec.$1);
        final host = immersive
            ? SpotlightAdPage(
                ad: ad,
                active: false,
                exposureKey: ad.exposureId,
                onClose: () {})
            : spec.$1 == 'bottom_sticky'
                ? BottomStickyAdBanner(ad: ad, placementZone: 'feed')
                : UnifiedAdWidget(ad: ad, placementZone: 'feed', active: false);
        await t.pumpWidget(MaterialApp(
            theme: ThemeData(
                brightness:
                    size.width == 412 ? Brightness.dark : Brightness.light),
            home: MediaQuery(
                data: MediaQueryData(
                    size: size,
                    padding: const EdgeInsets.only(top: 24, bottom: 24),
                    disableAnimations: true),
                child: AdActivityScope(
                    active: false,
                    child: RepaintBoundary(
                        key: const Key('audit-capture'),
                        child: Scaffold(
                            body: immersive
                                ? host
                                : SingleChildScrollView(child: host)))))));
        await t.pump();
        await t.pump(const Duration(milliseconds: 25));
        await t.pump();
        final errors = <String>[];
        dynamic error;
        while ((error = t.takeException()) != null) {
          errors.add(error.toString());
        }
        final rendered = find.descendant(
            of: find.byType(AdPaintedCreative),
            matching: find.byType(RawImage));
        final boxes = <Map<String, dynamic>>[];
        for (final e in rendered.evaluate()) {
          final ro = e.renderObject! as RenderImage;
          final image = ro.image!;
          final fitted = applyBoxFit(ro.fit ?? BoxFit.scaleDown,
              Size(image.width.toDouble(), image.height.toDouble()), ro.size);
          boxes.add({
            'box': [ro.size.width, ro.size.height],
            'source': [image.width, image.height],
            'artwork': [fitted.destination.width, fitted.destination.height],
            'fit': ro.fit.toString(),
            'coverage': fitted.destination.width *
                fitted.destination.height /
                (ro.size.width * ro.size.height),
            'crop_fraction': 1 -
                fitted.source.width *
                    fitted.source.height /
                    (image.width * image.height)
          });
        }
        results.add({
          'format': spec.$1,
          'creative': [spec.$2, spec.$3],
          'screen': [size.width, size.height],
          'errors': errors,
          'media': boxes
        });
        if (size == const Size(393, 852)) {
          await t.runAsync(() async {
            final boundary = t.renderObject<RenderRepaintBoundary>(
                find.byKey(const Key('audit-capture')));
            final image = await boundary.toImage();
            final data = await image.toByteData(format: ui.ImageByteFormat.png);
            Directory('$dir/$phase').createSync(recursive: true);
            File('$dir/$phase/${spec.$1}.png')
                .writeAsBytesSync(data!.buffer.asUint8List());
            image.dispose();
          });
        }
        if (phase != 'before') {
          expect(errors, isEmpty);
          expect(boxes, isNotEmpty);
          for (final box in boxes) {
            expect(box['crop_fraction'] as double, closeTo(0, .00001));
          }
          if (!immersive) {
            final box = boxes.first;
            if (spec.$1 != 'bottom_sticky' &&
                !(spec.$1 == 'breaking_strip' && size.width < 384)) {
              expect(box['coverage'] as double, closeTo(1, .0001));
            }
            expect((box['artwork'] as List)[0],
                closeTo((box['box'] as List)[0], .1));
          }
        }
        await t.pumpWidget(const SizedBox.shrink());
        await t.pump();
      });
    }
  }
}
