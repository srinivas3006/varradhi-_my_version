import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/ads/unified_ad_widget.dart';

import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final size in [
    const Size(320, 568),
    const Size(768, 900),
    const Size(800, 1280),
  ]) {
    for (final type in ['banner', 'breaking_strip']) {
      for (final legacy in [false, true]) {
        testWidgets('$type $size legacy=$legacy leaves news visible',
            (t) async {
          AppState.instance.deviceId = 'final-rail-fixture';
          AppState.instance.authToken = null;
          VisibilityDetectorController.instance.updateInterval = Duration.zero;
          await t.binding.setSurfaceSize(size);
          addTearDown(() => t.binding.setSurfaceSize(null));
          final width = legacy ? 600 : 1200;
          final height = legacy ? 750 : (type == 'banner' ? 300 : 150);
          final ad = fixture.offer(type, 'feed', destination: '').copyWith(
              imageUrl:
                  await cacheAuditArtwork('rail-$type-$legacy', width, height));
          var closes = 0;
          await t.pumpWidget(MaterialApp(
              home: MediaQuery(
                  data: MediaQueryData(
                      size: size,
                      padding: const EdgeInsets.only(top: 24, bottom: 24),
                      textScaler: const TextScaler.linear(2)),
                  child: Scaffold(
                      body: SpotlightAdPage(
                          ad: ad,
                          active: false,
                          exposureKey: ad.offerKey,
                          onClose: () => closes++,
                          content: const SizedBox.expand(
                              key: Key('reading-context')))))));
          await t.pump();
          await t.pump();
          await t.pump();
          expect(t.takeException(), isNull);
          final rail = t.getRect(find.byType(UnifiedAdWidget));
          expect(rail.height, lessThanOrEqualTo(size.height * .4 + .1));
          expect(t.getSize(find.byKey(const Key('reading-context'))).height,
              greaterThanOrEqualTo(size.height * .6 - .1));
          final image = t.renderObject<RenderImage>(find.descendant(
              of: find.byType(AdPaintedCreative),
              matching: find.byType(RawImage)));
          expect([image.image!.width, image.image!.height], [width, height]);
          expect(image.fit, BoxFit.contain);
          final fitted = applyBoxFit(image.fit!,
              Size(width.toDouble(), height.toDouble()), image.size);
          expect(fitted.source, Size(width.toDouble(), height.toDouble()));
          expect(
              fitted.destination.aspectRatio, closeTo(width / height, .00001));
          if (!legacy) {
            expect(fitted.destination.width, closeTo(image.size.width, .1));
          }
          final close = find.byType(IconButton);
          expect(t.getSize(close).height, greaterThanOrEqualTo(48));
          await t.tap(close);
          await t.pump();
          expect(closes, 1);
          await t.pumpWidget(const SizedBox.shrink());
          await t.pump();
        });
      }
    }
  }
}
