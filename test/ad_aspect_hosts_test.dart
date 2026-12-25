import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_creative_image.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/home_top_ad_strip.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final width in [320.0, 393.0, 800.0]) {
    for (final type in ['banner', 'breaking_strip']) {
      testWidgets('Home Top $type full width $width decoded ratio', (t) async {
        AppState.instance.deviceId = 'aspect-home-top-fixture';
        AppState.instance.authToken = null;
        VisibilityDetectorController.instance.updateInterval = Duration.zero;
        await t.binding.setSurfaceSize(Size(width, 1280));
        addTearDown(() => t.binding.setSurfaceSize(null));
        final spec = auditFormats.firstWhere((s) => s.$1 == type);
        final ad = fixture.offer(type, 'home_top').copyWith(
            imageUrl: await cacheAuditArtwork(type, spec.$2, spec.$3));
        await t.pumpWidget(MaterialApp(
            home: Scaffold(
                body: AdActivityScope(
                    active: false,
                    child: HomeTopAdStrip(ad: ad, onClose: () {})))));
        await t.pump();
        await t.pump();
        await t.pump();
        final f = find.descendant(
            of: find.byType(AdPaintedCreative),
            matching: find.byType(RawImage));
        final image = t.renderObject<RenderImage>(f);
        final fitted = applyBoxFit(image.fit!,
            Size(spec.$2.toDouble(), spec.$3.toDouble()), image.size);
        expect(fitted.destination.width, closeTo(width, .01));
        expect(
            fitted.destination.aspectRatio, closeTo(spec.$2 / spec.$3, .00001));
        expect(t.getSize(find.byKey(const Key('home_top_ad_close'))).height,
            greaterThanOrEqualTo(48));
        expect(t.takeException(), isNull);
        await t.pumpWidget(const SizedBox.shrink());
        await t.pump();
      });
    }
  }
}
