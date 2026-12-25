import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/ads/ad_delivery_diagnostics.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/widgets/ads/ad_advertiser_details.dart';
import 'package:vaaradhi/widgets/ads/box_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/local_listing_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/ad_presentation.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:visibility_detector/visibility_detector.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

AdBanner ad(
        {String title = 'Sponsored',
        String area = 'unknown',
        String url = ''}) =>
    AdBanner.fromJson({
      'id': 'local-fixture',
      'title': title,
      'area': area,
      'destination_url': url,
      'ad_type': 'local'
    });

void main() {
  for (final local in [false, true]) {
    testWidgets(
        'changed ${local ? "Local" : "Box"} artwork recovers after media failure',
        (t) async {
      AppState.instance.deviceId = 'stability-media-fixture';
      final dio = ApiClient.instance.dio,
          old = ApiClient.instance.dio.httpClientAdapter;
      dio.httpClientAdapter = fixture.TraceApi();
      addTearDown(() => dio.httpClientAdapter = old);
      var failures = 0;
      final valid =
          await cacheAuditArtwork('stability-replacement-$local', 600, 500);
      final original =
          await cacheAuditArtwork('stability-original-$local', 500, 600);
      VisibilityDetectorController.instance.updateInterval = Duration.zero;
      Widget tree(String url) {
        final current = fixture
            .offer(local ? 'local_listing' : 'box', 'feed', destination: '')
            .copyWith(imageUrl: url);
        return MaterialApp(
            home: Scaffold(
                body: SingleChildScrollView(
                    child: local
                        ? LocalListingAdWidget(
                            ad: current, onUnavailable: () => failures++)
                        : BoxAdWidget(
                            ad: current, onUnavailable: () => failures++))));
      }

      await t.pumpWidget(tree(original));
      // Controlled decoder/network failure signal at the artwork boundary.
      // Native failed-media transport is a separate acceptance case.
      t.widget<AdArtwork>(find.byType(AdArtwork)).onError!();
      for (var i = 0; i < 30; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
      expect(failures, 1);
      expect(find.byType(AdArtwork), findsNothing);
      await t.pumpWidget(tree(valid));
      for (var i = 0; i < 15; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
      expect(find.byType(AdArtwork), findsOneWidget);
      expect(failures, 1);
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 1));
    });
  }
  test('breadcrumbs are bounded and exclude arbitrary server text', () {
    AdDeliveryDiagnostics.clear();
    for (var i = 0; i < 230; i++) {
      AdDeliveryDiagnostics.record(
          stage: 'decision',
          reason: 'secret https://private.invalid/token',
          outcome: 'server_no_fill',
          returned: 0);
    }
    expect(AdDeliveryDiagnostics.snapshot.length, 200);
    expect(AdDeliveryDiagnostics.snapshot.last.containsKey('server_reason'),
        false);
    expect(AdDeliveryDiagnostics.snapshot.toString(),
        isNot(contains('private.invalid')));
    expect(
        () => AdDeliveryDiagnostics.snapshot.add({}), throwsUnsupportedError);
    AdDeliveryDiagnostics.clear();
  });
  testWidgets('missing business details do not invent an advertiser identity',
      (t) async {
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: AdAdvertiserDetails(ad: ad(), local: true, onTap: () {}))));
    expect(find.text('Sponsored'), findsNothing);
    expect(find.byType(TextButton), findsNothing);
    expect(find.byIcon(Icons.storefront_outlined), findsNothing);
  });
  for (final local in [true, false]) {
    for (final size in [const Size(360, 800), const Size(800, 360)]) {
      testWidgets(
          '${local ? "Local" : "Box"} real identity, large text, ${size.width}',
          (t) async {
        t.view.physicalSize = size;
        t.view.devicePixelRatio = 1;
        addTearDown(t.view.reset);
        var taps = 0;
        await t.pumpWidget(MaterialApp(
            home: MediaQuery(
                data: MediaQueryData(
                    size: size, textScaler: const TextScaler.linear(2)),
                child: Scaffold(
                    body: AdAdvertiserDetails(
                        ad: ad(
                            title: 'Real advertiser with a long business name',
                            area: 'Hyderabad',
                            url: 'https://example.com/offer'),
                        local: local,
                        immersive: true,
                        onTap: () => taps++)))));
        expect(t.takeException(), isNull);
        expect(find.byIcon(Icons.storefront_outlined),
            local ? findsOneWidget : findsNothing);
        expect(find.text('Hyderabad'), local ? findsOneWidget : findsNothing);
        expect(find.textContaining('Learn more'), findsNothing);
        await t.tap(find.byType(TextButton));
        expect(taps, 1);
      });
    }
  }
}
