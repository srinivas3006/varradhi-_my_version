import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/banner_ad_slot.dart';
import 'package:vaaradhi/widgets/ads/unified_ad_widget.dart';
import 'package:vaaradhi/models/news_article.dart';
import 'package:vaaradhi/screens/news_detail_screen.dart';
import 'package:vaaradhi/widgets/ads/indexed_ad_boundary.dart';
import 'package:vaaradhi/widgets/ads/zone_ad_slot.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_revenue_engine_test.dart' show RevenueApi;

Future<void> frames(WidgetTester t) async {
  for (var i = 0; i < 12; i++) {
    await t.pump(const Duration(milliseconds: 20));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'stable-recovery-fixture';
    AppState.instance.authToken = null;
    AppState.instance.userId = null;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });

  for (final host in [
    AdHostCapabilities.search,
    AdHostCapabilities.home,
    AdHostCapabilities.category,
    AdHostCapabilities.ugc
  ]) {
    testWidgets(
        '${host.id} retains due middle result while first decision is pending',
        (t) async {
      final dio = ApiClient.instance.dio;
      final previous = dio.httpClientAdapter;
      dio.httpClientAdapter = RevenueApi();
      addTearDown(() => dio.httpClientAdapter = previous);
      final hold = Completer<void>();
      final api = RevenueApi(frequency: 2)
        ..hold = hold
        ..imageUrl = await cacheAuditArtwork('middle', 1200, 300);
      final c = AdOpportunity(host,
          repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
      addTearDown(c.dispose);
      await t.pumpWidget(MaterialApp(
          home: Scaffold(
              body: ListView(children: [
        for (int i = 1; i <= 3; i++)
          IndexedAdBoundary(
              controller: c,
              index: i,
              total: 3,
              category: 'category-$i',
              child: SizedBox(height: 45, child: Text('Result $i'))),
      ]))));
      await frames(t);
      expect(api.calls, hasLength(1));
      hold.complete();
      await frames(t);
      expect(api.calls.map((r) => r.data['content_index']),
          unorderedEquals([1, 2, 3]));
      expect(api.calls.every((r) => r.data['placement_zone'] == host.zone),
          isTrue);
      expect(
          api.calls
              .singleWhere((r) => r.data['content_index'] == 2)
              .data['category'],
          'category-2');
      expect(c.offers.keys, [2]);
      final ad = find.byType(UnifiedAdWidget);
      expect(ad, findsOneWidget);
      expect(t.getTopLeft(ad).dy,
          greaterThan(t.getTopLeft(find.text('Result 2')).dy));
      expect(t.getBottomLeft(ad).dy,
          lessThanOrEqualTo(t.getTopLeft(find.text('Result 3')).dy));
      await t.pumpWidget(const SizedBox());
      await frames(t);
    });
  }

  for (final status in [503, 200, 400]) {
    testWidgets('article slot retries transient failures only ($status)',
        (t) async {
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      final api = RevenueApi(frequency: status == 200 ? 100 : 1)
        ..failures = status == 200 ? 0 : 1
        ..status = status
        ..imageUrl = await cacheAuditArtwork('article-retry', 1200, 300);
      final dio = ApiClient.instance.dio;
      final previous = dio.httpClientAdapter;
      dio.httpClientAdapter = api;
      addTearDown(() => dio.httpClientAdapter = previous);
      await t.pumpWidget(const MaterialApp(
          home: Scaffold(
              body: ZoneAdSlot(placementZone: 'article', language: 'te'))));
      await frames(t);
      await t.pump(const Duration(seconds: 2));
      await frames(t);
      final decisions = api.calls.where((r) => r.path.endsWith('/decision/'));
      expect(decisions.length, status == 503 ? 2 : 1);
      expect(find.byType(UnifiedAdWidget),
          status == 503 ? findsOneWidget : findsNothing);
      await t.pumpWidget(const SizedBox());
      await frames(t);
    });
  }

  for (final paragraphs in [1, 2, 4]) {
    testWidgets(
        'reader requests separate article and end once for $paragraphs paragraphs',
        (t) async {
      final api = RevenueApi()
        ..preferredFormat = 'local_listing'
        ..imageUrl = await cacheAuditArtwork('article-test', 1200, 800);
      final dio = ApiClient.instance.dio;
      final previous = dio.httpClientAdapter;
      dio.httpClientAdapter = api;
      addTearDown(() => dio.httpClientAdapter = previous);
      final story = NewsArticle.fromJson({
        'id': 'story-$paragraphs',
        'slug': '',
        'title': 'Example story',
        'body': List.generate(paragraphs, (i) => 'Paragraph $i').join('\n\n'),
        'category': 'sports',
        'language': 'te'
      });
      await t.pumpWidget(MaterialApp(home: NewsDetailScreen(article: story)));
      await frames(t);
      final calls =
          api.calls.where((r) => r.path.endsWith('/decision/')).toList();
      expect(calls.map((r) => r.data['placement_zone']),
          unorderedEquals(['article', 'article_end']));
      expect(calls.every((r) => !r.data.containsKey('content_index')), isTrue);
      expect(find.byType(ZoneAdSlot), findsNWidgets(2));
      final rendered =
          t.widgetList<UnifiedAdWidget>(find.byType(UnifiedAdWidget));
      expect(rendered.map((w) => w.placementZone), ['article', 'article_end']);
      expect(
          rendered.first.ad.adType,
          AdRepository.instance.hostCapabilityV1Enabled
              ? 'local_listing'
              : 'banner');
      expect(rendered.last.ad.adType, 'banner');
      expect(t.getTopLeft(find.byType(ZoneAdSlot).first).dy,
          lessThan(t.getTopLeft(find.byType(ZoneAdSlot).last).dy));
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 3));
    });
  }

  test('visible queue drops departed rows and stale generations', () async {
    final pending = Completer<void>();
    final started = Completer<void>();
    final api = RevenueApi()
      ..hold = pending
      ..entered = started;
    final c = AdOpportunity(AdHostCapabilities.search,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    var visible = true;
    c.probeVisible(1, 4, stillVisible: () => true);
    await started.future;
    c.probeVisible(2, 4, stillVisible: () => visible);
    c.probeVisible(3, 4, stillVisible: () => true);
    c.probeVisible(3, 4, stillVisible: () => true);
    visible = false;
    final ready = Completer<void>();
    c.addListener(() {
      if (c.offers.containsKey(3) && !ready.isCompleted) ready.complete();
    });
    pending.complete();
    await ready.future;
    expect(api.calls.map((r) => r.data['content_index']), [1, 3]);
    c.probeVisible(4, 4, stillVisible: () => true);
    c.reset();
    await Future<void>.delayed(Duration.zero);
    expect(c.offers, isEmpty);
  });

  test('metadata change rejects an older in-flight decision', () async {
    final api = RevenueApi()
      ..hold = Completer<void>()
      ..entered = Completer<void>();
    final hold = api.hold!, entered = api.entered!;
    final c = AdOpportunity(AdHostCapabilities.home,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    final first =
        c.probe(1, 5, language: 'en', category: 'sports', prefetch: false);
    await entered.future;
    c.reset(); // The owning feed replaces its result set.
    await c.probe(1, 5, language: 'te', category: 'health', prefetch: false);
    hold.complete();
    await first;
    for (var i = 0; i < 30; i++) {
      await Future<void>.delayed(Duration.zero);
    }
    expect(api.calls.length, 2);
    expect(api.calls.last.data['language'], 'te');
    expect(api.calls.last.data['category'], 'health');
  });

  testWidgets('20 navigation mount/dispose cycles retain installation identity',
      (t) async {
    final api = RevenueApi(frequency: 1000);
    final repo = AdRepository.test(dio: Dio()..httpClientAdapter = api);
    for (var i = 0; i < 20; i++) {
      final c = AdOpportunity(AdHostCapabilities.search, repository: repo);
      await t.pumpWidget(MaterialApp(
          home: IndexedAdBoundary(
              controller: c,
              index: 1,
              total: 10,
              child:
                  const SizedBox(height: 100, child: Text('Search results')))));
      await frames(t);
      expect(api.calls.length, i + 1);
      await t.pumpWidget(const SizedBox());
      c.dispose();
      await frames(t);
      expect(AppState.instance.deviceId, 'stable-recovery-fixture');
    }
  });

  testWidgets('50 refresh generations re-probe a continuously visible boundary',
      (t) async {
    // No-fill avoids manufacturing rendered impressions in a lifecycle test.
    final api = RevenueApi(frequency: 1000);
    final c = AdOpportunity(AdHostCapabilities.home,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    final boundary = IndexedAdBoundary(
        controller: c,
        index: 1,
        total: 5,
        child:
            const SizedBox(height: 100, child: Text('News remains readable')));
    await t.pumpWidget(MaterialApp(home: Scaffold(body: boundary)));
    await frames(t);
    expect(api.calls.length, 1);
    for (var refresh = 1; refresh <= 50; refresh++) {
      c.reset();
      await t.pumpWidget(MaterialApp(home: Scaffold(body: boundary)));
      await frames(t);
      expect(api.calls.length, refresh + 1,
          reason: 'Visible parent must get one decision in refresh $refresh');
      expect(find.text('News remains readable'), findsOneWidget);
      expect(AppState.instance.deviceId, 'stable-recovery-fixture');
    }
    await t.pumpWidget(const SizedBox());
    c.dispose();
    await frames(t);
  });

  for (final articleEnd in [false, true]) {
    testWidgets(
        '${articleEnd ? 'article end' : 'inside article'} reloads changed content context',
        (t) async {
      final api = RevenueApi()
        ..imageUrl = await cacheAuditArtwork('recovery-article', 1200, 300);
      final dio = ApiClient.instance.dio;
      final previous = dio.httpClientAdapter;
      dio.httpClientAdapter = api;
      addTearDown(() => dio.httpClientAdapter = previous);
      Widget slot(String language, String category) => MaterialApp(
          home: Scaffold(
              body: articleEnd
                  ? ZoneAdSlot(
                      placementZone: 'article_end',
                      language: language,
                      category: category)
                  : BannerAdSlot(
                      placementZone: 'article',
                      language: language,
                      category: category)));
      await t.pumpWidget(slot('en', 'sports'));
      await frames(t);
      await t.pumpWidget(slot('te', 'health'));
      await frames(t);
      final calls =
          api.calls.where((r) => r.path.endsWith('/decision/')).toList();
      expect(calls.length, 2);
      expect(calls.last.data['language'], 'te');
      expect(calls.last.data['category'], 'health');
      expect(calls.last.data['placement_zone'],
          articleEnd ? 'article_end' : 'article');
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
      await frames(t);
    });
  }

  testWidgets('inside article reloads when placeholder place becomes saved',
      (t) async {
    final api = RevenueApi()
      ..imageUrl = await cacheAuditArtwork('location-validity', 1200, 300);
    final dio = ApiClient.instance.dio,
        old = ApiClient.instance.dio.httpClientAdapter;
    dio.httpClientAdapter = api;
    addTearDown(() => dio.httpClientAdapter = old);
    final app = AppState.instance;
    app.hasValidLocation = false;
    app.stateName = 'Telangana';
    app.district = 'Ranga Reddy';
    app.fcmToken = null;
    app.isLoggedIn = false;
    await t.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: BannerAdSlot(placementZone: 'article', language: 'te'))));
    await frames(t);
    expect(api.calls.first.data.containsKey('state'), false);
    // Same text as the initial placeholder; validity is the actual change.
    app.setLocation(app.stateName, app.district,
        city: app.city, subdistrict: app.subdistrict, village: app.village);
    await frames(t);
    final calls =
        api.calls.where((r) => r.path.endsWith('/decision/')).toList();
    expect(calls.length, 2);
    expect(calls.last.data['state'], app.stateName);
    await t.pumpWidget(const SizedBox());
    await frames(t);
  });

  test('exhausted temporary failure recovers on a later opportunity trigger',
      () async {
    var now = DateTime.now();
    final api = RevenueApi()..failures = 2;
    final c = AdOpportunity(AdHostCapabilities.home,
        now: () => now,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api),
        wait: (_) async {});
    addTearDown(c.dispose);
    await c.probe(1, 5, prefetch: false);
    expect(api.calls.length, 2);
    expect(c.offers, isEmpty);
    await c.probe(1, 5, prefetch: false);
    expect(api.calls.length, 2,
        reason: 'No request storm before backoff expires');
    now = now.add(const Duration(minutes: 2));
    await c.probe(1, 5, prefetch: false);
    expect(api.calls.length, 3,
        reason: 'A transport failure must not become permanent no-fill');
    expect(c.offers.keys, [1]);
    expect(AppState.instance.deviceId, 'stable-recovery-fixture');
  });

  testWidgets(
      'replacement results wait for committed content before requesting',
      (t) async {
    final api = RevenueApi(frequency: 1000);
    final c = AdOpportunity(AdHostCapabilities.search,
        repository: AdRepository.test(dio: Dio()..httpClientAdapter = api));
    addTearDown(c.dispose);
    Widget view(bool enabled, String language) => MaterialApp(
        home: Scaffold(
            body: IndexedAdBoundary(
                controller: c,
                index: 1,
                total: 5,
                requestEnabled: enabled,
                language: language,
                child: const SizedBox(
                    height: 100, child: Text('Search results')))));
    await t.pumpWidget(view(true, 'en'));
    await frames(t);
    await t.pumpWidget(view(false, 'en'));
    c.reset();
    await frames(t);
    expect(api.calls.length, 1);
    await t.pumpWidget(view(true, 'te'));
    await frames(t);
    expect(api.calls.length, 2);
    expect(api.calls.last.data['language'], 'te');
    await t.pumpWidget(const SizedBox());
    await frames(t);
  });
}
