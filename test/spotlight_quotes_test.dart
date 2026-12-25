import 'dart:async';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/widgets/fit_or_scroll.dart';
import 'package:vaaradhi/core/widgets/flip_page_view.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/models/spotlight_item.dart';
import 'package:vaaradhi/repositories/feed_repository.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/feed/daily_greeting_widget.dart';
import 'spotlight_ad_decision_frequency_test.dart' show DecisionApi;

class QuoteApi extends DecisionApi {
  QuoteApi(super.frequency, {this.local = false});
  final bool local;
  int requests = 0;
  bool repeat = false;
  bool empty = false;
  Completer<void>? delay;
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    ResponseBody response(Object data) => ResponseBody.fromString(
            jsonEncode({'data': data, 'meta': {}, 'errors': null}), 200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType]
            });
    if (o.path == '/api/v1/quotes/random/') {
      requests++;
      if (delay != null) await delay!.future;
      final n = repeat ? 1 : requests;
      return response(
          {'id': '$n', 'text': empty ? '  ' : 'Quote $n', 'author': 'Writer'});
    }
    if (o.path == '/api/v1/articles/feed/') {
      return response(List.generate(
          18,
          (i) => {
                'id': 'story-$i',
                'title': 'Story $i',
                'coverage_level': local ? 'district' : 'global',
                'published_at': DateTime(2026, 11, 25)
                    .subtract(Duration(minutes: i))
                    .toIso8601String(),
              }));
    }
    return super.fetch(o, body, cancel);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'quote-test';
    AppState.instance.hasValidLocation = false;
    final dio = ApiClient.instance.dio;
    final previous = dio.httpClientAdapter;
    addTearDown(() => dio.httpClientAdapter = previous);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
  });

  Future<SpotlightController> load(QuoteApi api) async {
    ApiClient.instance.dio.httpClientAdapter = api;
    final c = SpotlightController(
        feedRepository: FeedRepository(), isLocal: api.local);
    addTearDown(c.dispose);
    await c.loadFeed();
    expect(api.requests, 0);
    return c;
  }

  Future<void> land(SpotlightController c, int n) async {
    final index =
        c.state.feed.indexWhere((e) => e.article?.id == 'story-${n - 1}');
    expect(index, greaterThanOrEqualTo(0));
    c.prefetchNextPageIfNeeded(index);
    for (var i = 0; i < 12; i++) {
      await Future<void>.delayed(Duration.zero);
    }
  }

  List<int> positions(SpotlightController c, SpotlightType type) {
    int n = 0;
    final result = <int>[];
    for (final item in c.state.feed) {
      if (item.article != null) n++;
      if (type == SpotlightType.ad
          ? item.adBanner != null
          : item.type == type) {
        result.add(n);
      }
    }
    return result;
  }

  for (final local in [false, true]) {
    test('quotes appear after seven stories, local=$local', () async {
      final api = QuoteApi(100, local: local);
      final c = await load(api);
      for (var n = 1; n <= 15; n++) {
        await land(c, n);
      }
      expect(positions(c, SpotlightType.quote), [7, 14]);
      expect(api.requests, 2);
      expect(
          c.state.feed
              .firstWhere((e) => e.type == SpotlightType.quote)
              .quoteText,
          'Quote 1');
      await land(c, 7);
      expect(positions(c, SpotlightType.quote), [7, 14]);
    });
  }

  test('ads keep their server indices and repeated quotes are skipped',
      () async {
    final api = QuoteApi(7)..repeat = true;
    final c = await load(api);
    for (var n = 1; n <= 16; n++) {
      await land(c, n);
    }
    expect(positions(c, SpotlightType.ad), [7, 14]);
    expect(positions(c, SpotlightType.quote), [8]);
    expect(api.requests, 2);
  });

  test('empty and delayed responses never create a blank or stale card',
      () async {
    final api = QuoteApi(100)..empty = true;
    final c = await load(api);
    await land(c, 7);
    expect(positions(c, SpotlightType.quote), isEmpty);
    api.empty = false;
    api.delay = Completer<void>();
    await land(c, 14);
    await c.loadFeed(refresh: true);
    api.delay!.complete();
    await Future<void>.delayed(Duration.zero);
    expect(positions(c, SpotlightType.quote), isEmpty);
  });

  testWidgets('reader swipes from news to the quote and on to the next story',
      (t) async {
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
    pager.jumpToPage(2);
    await frames();
    pager.jumpToPage(6);
    await frames();
    expect(api.requests, 1);
    await t.flingFrom(const Offset(170, 530), const Offset(0, -420), 1100);
    await frames();
    expect(pager.page, closeTo(7, .01));
    final quoteText = find.byKey(const Key('daily_quote_text'));
    expect(quoteText, findsOneWidget);
    expect(t.getCenter(quoteText).dy, inInclusiveRange(60, 740));
    expect(find.text('— Writer'), findsOneWidget);
    await t.flingFrom(const Offset(170, 530), const Offset(0, -420), 1100);
    await frames();
    expect(pager.page, closeTo(8, .01));
    expect(
        find.byWidgetPredicate((w) =>
            w is SpotlightNewsCard && w.isCurrent && w.article.id == 'story-7'),
        findsOneWidget);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 8));
  });

  testWidgets('Spotlight shows full quote, author and Share at large text',
      (t) async {
    await t.binding.setSurfaceSize(const Size(320, 568));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final quote = 'ప్రతిరోజూ కొత్త విషయాలను నేర్చుకోండి. ' * 12;
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
                data: const MediaQueryData(textScaler: TextScaler.linear(1.7)),
                child: FitOrScroll(
                    child: DailyGreetingWidget(
                        imageUrl: '',
                        title: 'Writer',
                        quote: quote,
                        spotlight: true))))));
    expect(find.text('— Writer'), findsOneWidget);
    expect(find.text('Share'), findsOneWidget);
    expect(t.widget<Text>(find.byKey(const Key('daily_quote_text'))).maxLines,
        isNull);
    expect(t.takeException(), isNull);
  });
}
