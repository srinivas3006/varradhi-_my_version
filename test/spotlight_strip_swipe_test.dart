import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/navigation/poll_route_observer.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/widgets/arc_flex.dart';
import 'package:vaaradhi/core/widgets/flip_page_view.dart';
import 'package:vaaradhi/widgets/ads/breaking_strip_ad_widget.dart';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'spotlight_ad_decision_frequency_test.dart' show DecisionApi;

void main() {
  testWidgets('breaking strip and story occupy one page in both directions',
      (t) async {
    SharedPreferences.setMockInitialValues({});
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final old = ApiClient.instance.dio.httpClientAdapter;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = old);
    AppState.instance.deviceId = 'test-only';
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    final previous = VisibilityDetectorController.instance.updateInterval;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    addTearDown(
        () => VisibilityDetectorController.instance.updateInterval = previous);
    AppState.instance.contentLanguagePrompted = true;
    AppState.instance.hasValidLocation = true;
    t.view.devicePixelRatio = 2;
    t.view.physicalSize = const Size(720, 1600);
    addTearDown(t.view.resetDevicePixelRatio);
    addTearDown(t.view.resetPhysicalSize);
    final api = DecisionApi(2,
        format: 'breaking_strip',
        imageUrl: await cacheAuditArtwork('strip-swipe', 1200, 150));
    ApiClient.instance.dio.httpClientAdapter = api;
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
    await t.pumpWidget(MaterialApp(
        theme: ThemeData(fontFamily: 'Mandali'),
        builder: (context, child) {
          final width = MediaQuery.sizeOf(context).width;
          final navigation = EdgeInsets.only(
              bottom: width < 360 ? 0 : (width == 360 ? 44 : 24));
          return MediaQuery(
              data: MediaQuery.of(context).copyWith(
                  padding: navigation,
                  viewPadding: navigation,
                  textScaler: TextScaler.linear(width == 412 ? 1.5 : 1)),
              child: child!);
        },
        navigatorObservers: [pollRouteObserver],
        home: const SpotlightScreenView()));
    Future<void> frames() async {
      for (var i = 0; i < 10; i++) {
        await t.pump(const Duration(milliseconds: 60));
      }
    }

    for (var attempt = 0;
        attempt < 40 && find.byType(FlipPageView).evaluate().isEmpty;
        attempt++) {
      await t.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 25)));
      await t.pump(const Duration(milliseconds: 60));
    }
    await frames();
    final pager = t.widget<FlipPageView>(find.byType(FlipPageView)).controller;

    final initialCount =
        t.widget<FlipPageView>(find.byType(FlipPageView)).itemCount;
    String currentId() => t
        .widgetList<SpotlightNewsCard>(find.byType(SpotlightNewsCard))
        .singleWhere((c) => c.isCurrent)
        .article
        .id;
    if (ArcFlex.enabled) {
      final initialId = currentId();
      // Start on the article, above the raised Share control and navigation bar.
      final drag = await t.startGesture(const Offset(170, 610));
      await drag.moveBy(const Offset(0, -32));
      await t.pump();
      await drag.moveBy(const Offset(0, -540));
      await frames();
      expect(pager.page, greaterThan(.5));
      expect(currentId(), initialId);
      expect(api.events.where((event) => event == 'impression'), isEmpty);
      await drag.moveBy(const Offset(0, 510));
      await t.pump(const Duration(milliseconds: 200));
      await drag.up();
      await frames();
      expect(pager.page, closeTo(0, .001));
      expect(currentId(), initialId);
      expect(api.events.where((event) => event == 'impression'), isEmpty);
    }
    pager.jumpToPage(1);
    await frames();
    expect(currentId(), 'story-1');
    expect(find.byType(BreakingStripAdWidget), findsOneWidget);
    final currentCard = find.byWidgetPredicate(
        (widget) => widget is SpotlightNewsCard && widget.isCurrent);
    expect(MediaQuery.paddingOf(t.element(currentCard)).bottom, 0);
    final rail = find
        .ancestor(
            of: find.byType(BreakingStripAdWidget), matching: find.byType(Row))
        .first;
    expect(t.getBottomLeft(currentCard).dy, closeTo(t.getTopLeft(rail).dy, 1));
    expect(t.getBottomLeft(rail).dy, closeTo(800 - 44, 1));
    // Keep the same story mounted while display size and system insets change.
    for (final (size, bottom) in const [
      (Size(320, 568), 0),
      (Size(393, 852), 24),
      (Size(412, 915), 24),
      (Size(600, 960), 24),
      (Size(360, 800), 44),
    ]) {
      t.view.physicalSize = size * t.view.devicePixelRatio;
      await t.pump();
      await t.pump(const Duration(milliseconds: 60));
      expect(currentId(), 'story-1');
      expect(
          t.getBottomLeft(currentCard).dy, closeTo(t.getTopLeft(rail).dy, 1));
      expect(t.getBottomLeft(rail).dy, closeTo(size.height - bottom, 1));
      expect(t.takeException(), isNull, reason: '$size');
    }
    expect(t.widget<FlipPageView>(find.byType(FlipPageView)).itemCount,
        initialCount);
    await t.flingFrom(const Offset(170, 530), const Offset(0, -420), 1100);
    await frames();
    expect(currentId(), 'story-2');
    await t.flingFrom(const Offset(170, 250), const Offset(0, 420), 1100);
    await frames();
    expect(currentId(), 'story-1');
    // PageView ignores taps while its reverse fling is still settling.
    for (var i = 0; i < 30 && pager.position.isScrollingNotifier.value; i++) {
      await t.pump(const Duration(milliseconds: 50));
    }
    expect(pager.page, closeTo(1, .001));
    final close = find.byIcon(Icons.close_rounded).hitTestable();
    expect(close, findsOneWidget);
    await t.tap(close);
    await frames();
    expect(currentId(), 'story-1');
    expect(find.byType(BreakingStripAdWidget), findsNothing);
    expect(MediaQuery.paddingOf(t.element(currentCard)).bottom, 44);
    expect(pager.page, closeTo(1, .01));
    expect(api.events.where((event) => event == 'impression'), hasLength(1));
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 8));
  });
}
