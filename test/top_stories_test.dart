import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/repositories/news_article_repository.dart';
import 'package:vaaradhi/repositories/top_stories_repository.dart';
import 'package:vaaradhi/services/analytics_queue.dart';
import 'package:vaaradhi/services/content_analytics.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';

const articleId = '11111111-1111-4111-8111-111111111111';
const ugcId = '22222222-2222-4222-8222-222222222222';
Map<String, dynamic> story(String type, String id, {bool editorial = false}) =>
    {
      'id': id,
      'type': type,
      'title': '$type headline',
      'summary': type == 'article' ? '' : 'Citizen description',
      'view_count': 0,
      'created_at': '2026-11-21T15:46:48+05:30',
      'metadata': {
        if (type == 'article') 'slug': 'article-slug',
        'is_top_story': editorial,
        'top_story_reason': editorial ? 'editorial' : 'popular_recent',
        'top_story_score': 999999,
      },
    };

class _Api implements HttpClientAdapter {
  final calls = <RequestOptions>[];
  List<dynamic> items = [
    story('ugc', ugcId, editorial: true),
    story('article', articleId)
  ];
  int status = 200;
  dynamic errors;
  String? retryAfter;
  Future<ResponseBody> Function(RequestOptions)? delayed;

  ResponseBody response(dynamic data, {int code = 200, dynamic error}) =>
      ResponseBody.fromString(
          jsonEncode({'data': data, 'meta': {}, 'errors': error}), code,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
            if (retryAfter != null) 'retry-after': [retryAfter!]
          });

  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    calls.add(o);
    if (o.path == TopStoriesRepository.endpoint) {
      if (delayed != null) return delayed!(o);
      return response(items, code: status, error: errors);
    }
    if (o.path == '/api/v1/articles/article-slug/') {
      return response({
        'id': articleId,
        'slug': 'article-slug',
        'title': 'article headline',
        'content': 'Full article text from repository',
        'media_items': [
          {'media_type': 'IMAGE', 'url': 'https://cdn.test/a.jpg'},
          {'media_type': 'IMAGE', 'url': 'https://cdn.test/b.jpg'},
        ],
      });
    }
    if (o.path == '/api/v1/ugc/$ugcId/') {
      return response({
        'id': ugcId,
        'title': 'ugc headline',
        'summary': 'Full citizen text',
        'media_items': [
          {'media_type': 'IMAGE', 'url': 'https://cdn.test/u.jpg'},
          {'media_type': 'IMAGE', 'url': 'https://cdn.test/v.jpg'},
        ],
      });
    }
    return response([]);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Api api;
  late Dio dio;
  late TopStoriesRepository repo;
  late HttpClientAdapter oldAdapter;
  final app = AppState.instance;
  late Directory imageCache;
  setUpAll(() {
    imageCache = Directory.systemTemp.createTempSync('top_stories_images_');
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => imageCache.path);
  });
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    app.contentLanguagePrompted = true;
    app.hasValidLocation = false;
    app.isLoggedIn = false;
    app.deviceId = 'test-device';
    await app.setContentLanguage('te');
    api = _Api();
    dio = Dio(BaseOptions(baseUrl: 'https://test.invalid'))
      ..httpClientAdapter = api;
    repo = TopStoriesRepository(dio: dio);
    oldAdapter = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    NewsArticleRepository.instance.clearCache();
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = oldAdapter;
    dio.close();
  });

  test('query omits placeholders and default locations; limit stays in range',
      () {
    expect(TopStoriesQuery.current().params, {'lang': 'te', 'limit': '10'});
    final q = TopStoriesQuery(
        viewer: 'a',
        lang: null,
        limit: 100,
        state: ' Telangana ',
        district: 'unknown',
        city: 'null',
        village: 'all');
    expect(q.params, {'lang': 'all', 'limit': '20', 'state': 'Telangana'});
    expect(TopStoriesQuery(viewer: 'a', limit: 0).params['limit'], '1');
  });

  test(
      'mixed records keep backend order, zero views and non-highlight fallbacks',
      () async {
    api.items.addAll([
      {'id': 'x', 'type': 'poll'},
      story('article', 'no-slug')..['metadata'] = {}
    ]);
    final result = await repo.fetch(TopStoriesQuery.current());
    expect(result.items.map((i) => i.article.id), [ugcId, articleId]);
    expect(result.items.first.highlight, isTrue);
    expect(result.items.last.highlight, isFalse);
    expect(result.items.last.article.slug, 'article-slug');
    expect(result.items.last.article.viewCount, 0);
    expect(api.calls.single.queryParameters.containsKey('period'), isFalse);
    expect(api.calls.single.queryParameters.containsKey('cursor'), isFalse);
  });

  test(
      'disk cache is isolated by language, location and viewer; empty clears it',
      () async {
    final query = TopStoriesQuery.current();
    await repo.fetch(query);
    final restarted = TopStoriesRepository(dio: dio);
    expect(await restarted.cached(query), hasLength(2));
    expect(
        await restarted
            .cached(TopStoriesQuery(viewer: query.viewer, lang: 'en')),
        isEmpty);
    expect(
        await restarted.cached(TopStoriesQuery(
            viewer: query.viewer, lang: 'te', state: 'Telangana')),
        isEmpty);
    expect(await restarted.cached(TopStoriesQuery(viewer: 'other', lang: 'te')),
        isEmpty);
    api.status = 503;
    expect((await restarted.fetch(query)).items, hasLength(2));
    api.status = 200;
    api.items = [];
    expect((await restarted.fetch(query)).items, isEmpty);
    expect(await restarted.cached(query), isEmpty);
  });

  test('400 shows field errors and never retries unchanged parameters',
      () async {
    api.status = 400;
    api.errors = {
      'details': {
        'lang': ['Unsupported language.']
      }
    };
    final query = TopStoriesQuery.current();
    final result = await repo.fetch(query);
    expect(result.invalid, isTrue);
    expect(result.error, contains('lang: Unsupported language.'));
    await repo.fetch(query);
    expect(api.calls, hasLength(1));
    await repo.fetch(TopStoriesQuery(viewer: query.viewer, lang: 'en'));
    expect(api.calls, hasLength(2));
  });

  test('429 respects Retry-After across filters then allows a later request',
      () async {
    var time = DateTime.utc(2026, 11, 24);
    final timed = TopStoriesRepository(dio: dio, now: () => time);
    api.status = 429;
    api.retryAfter = '90';
    final result = await timed.fetch(TopStoriesQuery.current());
    expect(result.retryAt, time.add(const Duration(seconds: 90)));
    time = time.add(const Duration(seconds: 60));
    await timed.fetch(TopStoriesQuery(viewer: 'test', lang: 'en'));
    expect(api.calls, hasLength(1));
    time = time.add(const Duration(seconds: 31));
    api.status = 200;
    await timed.fetch(TopStoriesQuery.current());
    expect(api.calls, hasLength(2));
  });

  test('controller is finite and keeps order; returning restores normal feed',
      () async {
    final c = SpotlightController(topStoriesRepository: repo);
    addTearDown(c.dispose);
    await c.setTopStories(true);
    expect(c.state.feed.map((i) => i.id), [ugcId, articleId]);
    expect(c.state.hasMore, isFalse);
    expect(c.topStoryLabel(c.state.feed.first.article!), "Editor's pick");
    final before =
        api.calls.where((r) => r.path == TopStoriesRepository.endpoint).length;
    c.prefetchNextPageIfNeeded(1);
    await c.loadFeed();
    c.refreshTopStoriesIfStale();
    expect(api.calls.where((r) => r.path == TopStoriesRepository.endpoint),
        hasLength(before));
    await c.setTopStories(false);
    expect(c.state.isTopStories, isFalse);
    expect(api.calls.any((r) => r.path.contains('/articles/feed/')), isTrue);
  });

  test('stale language/location responses cannot replace the current mode',
      () async {
    final pending = Completer<ResponseBody>();
    api.delayed = (o) => o.queryParameters['lang'] == 'te'
        ? pending.future
        : Future.value(api.response([story('article', articleId)]));
    final c = SpotlightController(topStoriesRepository: repo);
    addTearDown(c.dispose);
    final old = c.setTopStories(true);
    await Future<void>.delayed(Duration.zero);
    await app.setContentLanguage('en');
    await Future<void>.delayed(const Duration(milliseconds: 20));
    pending.complete(api.response([story('ugc', ugcId)]));
    await old;
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(c.state.feed.map((i) => i.id), [articleId]);
    expect(c.state.isFetching, isFalse);
  });

  test(
      're-entering checks live editorial expiry instead of reusing cached order',
      () async {
    final c = SpotlightController(topStoriesRepository: repo);
    addTearDown(c.dispose);
    await c.setTopStories(true);
    await c.setTopStories(false);
    api.items = [story('article', articleId)]; // expired editorial UGC removed
    await c.setTopStories(true);
    expect(c.state.feed.map((i) => i.id), [articleId]);
  });

  testWidgets(
      'empty article summary loads body and media without opening analytics',
      (tester) async {
    tester.view.physicalSize = const Size(1176, 2460);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    final article =
        TopStory.parse([story('article', articleId)]).single.article;
    final before = AnalyticsQueue.instance.pending
        .where((e) => e['event_type'] == 'article_open')
        .length;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SpotlightNewsCard(
      article: article,
      isCurrent: false,
      hydrateUgc: true,
      discoveryLabel: 'Popular recently',
      onTap: () {},
      onShare: () {},
      onClose: () {},
    ))));
    for (var frame = 0; frame < 4; frame++) {
      await tester.pump(const Duration(milliseconds: 100));
      await tester.runAsync(() async {
        await Future<void>.delayed(const Duration(milliseconds: 20));
      });
    }
    await tester.pump();
    expect(find.textContaining('Full article text', findRichText: true),
        findsWidgets);
    expect(
        NewsArticleRepository.instance.peekDetail('article-slug')!.mediaItems,
        hasLength(2));
    expect(find.text('999999'), findsNothing);
    expect(
        AnalyticsQueue.instance.pending
            .where((e) => e['event_type'] == 'article_open'),
        hasLength(before));
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(minutes: 1));
  });

  testWidgets('UGC cards hydrate media by submission ID', (tester) async {
    tester.view.physicalSize = const Size(1176, 2460);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    final article = TopStory.parse([story('ugc', ugcId)]).single.article;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SpotlightNewsCard(
      article: article,
      isCurrent: false,
      hydrateUgc: true,
      onTap: () {},
      onShare: () {},
      onClose: () {},
    ))));
    for (var frame = 0; frame < 4; frame++) {
      await tester.pump(const Duration(milliseconds: 100));
      await tester.runAsync(() async {
        await Future<void>.delayed(const Duration(milliseconds: 20));
      });
    }
    await tester.pump();
    expect(api.calls.any((r) => r.path == '/api/v1/ugc/$ugcId/'), isTrue);
    expect(find.textContaining('Full citizen text', findRichText: true),
        findsWidgets);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(minutes: 1));
  });

  testWidgets('Top Stories empty state gives access back to Spotlight',
      (tester) async {
    tester.view.physicalSize = const Size(1176, 2460);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    api.items = [];
    await tester.pumpWidget(const MaterialApp(home: SpotlightScreenView()));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.tap(find.byKey(const Key('spotlight_top_stories_btn')));
    for (var frame = 0; frame < 4; frame++) {
      await tester.pump(const Duration(milliseconds: 100));
      await tester.runAsync(() async {
        await Future<void>.delayed(const Duration(milliseconds: 20));
      });
    }
    await tester.pump();
    expect(find.byKey(const Key('top_stories_empty_back')), findsOneWidget);
    await tester.tap(find.byKey(const Key('top_stories_empty_back')));
    for (var frame = 0; frame < 4; frame++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.byKey(const Key('spotlight_mode_toggle')), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(minutes: 1));
    await tester.pump(const Duration(seconds: 1));
  });

  test('location changes discard an in-flight response from the old place',
      () async {
    final pending = Completer<ResponseBody>();
    api.delayed = (o) => o.queryParameters['state'] == 'Andhra Pradesh'
        ? Future.value(api.response([story('article', articleId)]))
        : pending.future;
    final c = SpotlightController(topStoriesRepository: repo);
    addTearDown(c.dispose);
    final old = c.setTopStories(true);
    await Future<void>.delayed(Duration.zero);
    app.hasValidLocation = true;
    app.stateName = 'Andhra Pradesh';
    app.district = 'unknown';
    app.city = 'all';
    app.subdistrict = '';
    app.village = '';
    await c.updateLocation();
    pending.complete(api.response([story('ugc', ugcId)]));
    await old;
    expect(c.state.feed.map((item) => item.id), [articleId]);
    final latest =
        api.calls.lastWhere((r) => r.path == TopStoriesRepository.endpoint);
    expect(latest.queryParameters['state'], 'Andhra Pradesh');
    expect(latest.queryParameters.containsKey('district'), isFalse);
    expect(latest.queryParameters.containsKey('city'), isFalse);
  });

  test('qualification threshold and identifier mapping are unchanged', () {
    expect(CardViewTracker.openAfter, const Duration(seconds: 3));
    final items =
        TopStory.parse([story('article', articleId), story('ugc', ugcId)]);
    expect(AnalyticsQueue.contentIdOf(items.first.article)!.key, 'article_id');
    expect(
        AnalyticsQueue.contentIdOf(items.last.article)!.key, 'submission_id');
  });
}
