import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/navigation/poll_route_observer.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/widgets/flip_page_view.dart';
import 'package:vaaradhi/screens/rating_invitation.dart';
import 'package:vaaradhi/services/app_rating_service.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'spotlight_quotes_test.dart' show QuoteApi;

void main() {
  testWidgets(
      'Spotlight asks after a qualifying read and resumes the intended page on skip',
      (t) async {
    SharedPreferences.setMockInitialValues({
      'rating.v1.first': DateTime.now()
          .subtract(const Duration(days: 4))
          .millisecondsSinceEpoch,
      'rating.v1.launches': 2,
      'rating.v1.stories': List.generate(29, (i) => 'previous-$i'),
    });
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await AppRatingService.instance.start();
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
    await t.binding.setSurfaceSize(const Size(360, 800));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final api = QuoteApi(100);
    ApiClient.instance.dio.httpClientAdapter = api;
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
    await t.pumpWidget(MaterialApp(
        theme: ThemeData(fontFamily: 'Mandali'),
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

    pager.jumpToPage(1);
    await frames();
    expect(find.byType(RatingInvitation), findsNothing);
    await t.pump(const Duration(seconds: 4));
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getInt('rating.v1.launches'), 3);
    expect(prefs.getBool('rating.v1.enough'), true);
    expect(AppRatingService.instance.due, RatingPrompt.invitation);
    await t.flingFrom(const Offset(170, 530), const Offset(0, -420), 1100);
    await frames();
    await frames();
    expect(find.byType(RatingInvitation), findsOneWidget);
    await t.dragFrom(const Offset(130, 730), const Offset(0, -300));
    await frames();
    expect(find.byType(RatingInvitation), findsNothing);
    expect(pager.page, closeTo(2, .01));
    expect(AppRatingService.instance.due, isNull);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 8));
  });
}
