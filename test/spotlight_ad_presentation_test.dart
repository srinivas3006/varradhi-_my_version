import 'ad_experience_test.dart' as fixture;
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/ads/full_screen_ad_image.dart';
import 'package:vaaradhi/core/ads/ad_event_queue.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/widgets/ads/sponsored_spotlight_ad_card.dart';

AdBanner _ad({String image = 'https://cdn.example.com/creative.jpg'}) =>
    fixture.offer('full_screen', 'feed').copyWith(imageUrl: image);

Future<void> _pump(WidgetTester tester, AdBanner ad) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: SponsoredSpotlightAdCard(
          ad: ad,
          active: true,
          placementZone: 'feed',
          onClose: () {},
        ),
      ),
    ),
  );
  await tester.pump();
}

Future<void> _teardown(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  for (var i = 0; i < 6; i++) {
    AdEventQueue.instance.reset();
    await tester.pump(const Duration(seconds: 5));
  }
  AdEventQueue.instance.reset();
  await tester.pump();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    AppState.instance.deviceId = 'isolated-ad-test';
    SharedPreferences.setMockInitialValues({});
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = fixture.TraceApi();
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
  });
  group('the creative fills the screen without losing its edges', () {
    testWidgets('a full-screen ad uses the adaptive fill', (tester) async {
      await _pump(
          tester, _ad(image: await cacheAuditArtwork('poster', 400, 600)));

      // Fills edge to edge when the creative is near the phone's ratio,
      // otherwise shown whole over a blurred copy (full_screen_ad_test).
      expect(find.byType(FullScreenAdImage), findsOneWidget);
      final fits = tester
          .widgetList<Image>(find.byType(Image))
          .map((i) => i.fit)
          .toList();
      expect(fits, contains(BoxFit.cover),
          reason: 'the blurred backdrop covers the whole page');

      await _teardown(tester);
    });

    testWidgets('no backdrop is drawn when there is no creative',
        (tester) async {
      await _pump(tester, _ad(image: ''));
      expect(find.byType(ImageFiltered), findsNothing);
      await _teardown(tester);
    });
  });

  group('ad disclosure', () {
    testWidgets('is present and reads "Sponsored"', (tester) async {
      await _pump(
          tester, _ad(image: await cacheAuditArtwork('poster', 400, 600)));
      expect(find.text('Sponsored'), findsOneWidget);
      await _teardown(tester);
    });

    testWidgets('survives a creative that fails to load', (tester) async {
      // A broken image must not take the disclosure with it.
      await _pump(tester, _ad(image: 'https://cdn.example.com/missing.jpg'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Sponsored'), findsOneWidget);
      await _teardown(tester);
    });

    testWidgets('sits above the creative in paint order', (tester) async {
      await _pump(
          tester, _ad(image: await cacheAuditArtwork('poster', 400, 600)));

      final stack = tester.widget<Stack>(find
          .descendant(
              of: find.byType(SponsoredSpotlightAdCard),
              matching: find.byType(Stack))
          .first);
      final labelIndex = stack.children.indexWhere(
        (w) => find
            .descendant(of: find.byWidget(w), matching: find.text('Sponsored'))
            .evaluate()
            .isNotEmpty,
      );
      expect(labelIndex, greaterThan(0),
          reason: 'a creative must never be able to paint over the label');

      await _teardown(tester);
    });
  });
}
