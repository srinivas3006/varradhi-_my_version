import 'dart:async';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'spotlight_ad_decision_frequency_test.dart' show DecisionApi;
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/spotlight_item.dart';
import 'package:vaaradhi/repositories/feed_repository.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/state/app_state.dart';

class _FeedAdapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];
  Completer<void>? oldRequest;
  Completer<void>? oldStarted;
  bool mixed = false;
  Completer<void>? heldPosters;
  Completer<void>? heldPolls;
  Completer<void>? heldPage;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancel) async {
    requests.add(options);
    final district = options.queryParameters['district'];
    var data = <Map<String, dynamic>>[];
    final meta = <String, dynamic>{};
    if (options.path.endsWith('/polls/')) await heldPolls?.future;
    if (options.path.endsWith('/posters/')) await heldPosters?.future;
    if (options.path.contains('/articles/feed/') &&
        options.queryParameters['cursor'] != null) {
      await heldPage?.future;
      data = [
        {
          'id': 'next-article',
          'title': 'Later',
          'coverage_level': 'state',
          'published_at': '2026-09-11T09:00:00Z'
        }
      ];
    } else if (options.path.contains('/articles/feed/')) {
      if (heldPage != null) meta['next'] = 'cursor-next';
      if (district == 'Old' && oldRequest != null) {
        if (!oldStarted!.isCompleted) oldStarted!.complete();
        await oldRequest!.future;
      }
      data = [
        {
          'id': 'article-$district',
          'title': 'Article $district',
          'district': district,
          // As the backend sends it: local feed = district news, main =
          // state news.
          'coverage_level': options.queryParameters['scope'] == 'local'
              ? 'district'
              : 'state',
          'published_at': '2026-09-14T12:00:00Z',
          'media_items': [
            {'media_type': 'image', 'url': 'https://example.com/1.jpg'},
            {'media_type': 'video', 'url': 'https://example.com/2.mp4'},
            {'media_type': 'image', 'url': 'https://example.com/3.jpg'},
          ],
        },
        if (mixed)
          for (final hour in ['10', '09'])
            {
              'id': 'article-$district-$hour',
              'title': 'Story $hour',
              'coverage_level': 'state',
              'district': district,
              'published_at': '2026-09-14T$hour:00:00Z',
            }
      ];
    } else if (mixed && options.path.contains('/ugc/feed/')) {
      data = [
        {
          'id': 'ugc-1',
          'title': 'Citizen report',
          'content_type': 'ugc',
          'created_at': '2026-09-14T11:00:00Z',
          'published_at': '2026-09-14T11:00:00Z',
          'media_items': [
            {'media_type': 'image', 'url': 'https://example.com/ugc.jpg'},
            {'media_type': 'video', 'url': 'https://example.com/ugc.mp4'},
          ]
        }
      ];
    } else if (mixed && options.path.contains('/posters/')) {
      data = [
        for (final id in ['poster-a', 'poster-b'])
          {
            'id': id,
            'images': [
              'https://example.com/$id.jpg',
              'https://example.com/$id-2.jpg'
            ]
          }
      ];
    } else if (options.path.endsWith('/ads/decision/')) {
      return DecisionApi(4, format: 'box').fetch(options, body, cancel);
    }
    return ResponseBody.fromString(
        jsonEncode({'data': data, 'meta': meta, 'errors': null}), 200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late HttpClientAdapter previous;
  late _FeedAdapter adapter;
  tearDown(() => AppState.instance.hasValidLocation = false);
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'fixture';
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    // A reader who has chosen a place: feeds carry it (backend contract).
    AppState.instance.hasValidLocation = true;
    // The first-run news-language sheet is onboarding, not the
    // behaviour under test here.
    AppState.instance.contentLanguagePrompted = true;
    previous = ApiClient.instance.dio.httpClientAdapter;
    adapter = _FeedAdapter();
    ApiClient.instance.dio.httpClientAdapter = adapter;
    FeedRepository.instance.clearCache();
    AppState.instance.district = 'Selected';
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = previous;
  });

  test('ad stays after story four when the next page finishes late', () async {
    adapter.mixed = true;
    final page = adapter.heldPage = Completer<void>();
    final controller = SpotlightController(feedRepository: FeedRepository());
    addTearDown(() {
      controller.dispose();
      if (!page.isCompleted) page.complete();
    });
    await controller.loadFeed();
    final ids = controller.state.feed.take(4).map((e) => e.id).toList();
    final pending = controller.loadFeed();
    controller.prefetchNextPageIfNeeded(3);
    for (var i = 0;
        i < 100 && !controller.state.feed.any((e) => e.adBanner != null);
        i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(controller.state.isFetching, isTrue);
    expect(controller.state.feed[4].adBanner?.id, 'ad-4');
    page.complete();
    await pending;
    expect(controller.state.feed.take(4).map((e) => e.id), ids);
    expect(controller.state.feed[4].adBanner?.id, 'ad-4');
    expect(
        controller.state.feed.where((e) => e.adBanner != null), hasLength(1));
    expect(controller.state.feed.map((e) => e.id), contains('next-article'));
  });

  test('stories and server ad slots are usable before polls and posters finish',
      () async {
    adapter.mixed = true;
    final posters = adapter.heldPosters = Completer<void>();
    final polls = adapter.heldPolls = Completer<void>();
    final controller = SpotlightController(feedRepository: FeedRepository());
    addTearDown(() {
      controller.dispose();
      if (!posters.isCompleted) posters.complete();
      if (!polls.isCompleted) polls.complete();
    });
    await controller.loadFeed().timeout(const Duration(seconds: 4));
    expect(controller.state.isLoading, isFalse);
    final ids = controller.state.feed.map((e) => e.id).toList();
    expect(ids, hasLength(4));
    controller.prefetchNextPageIfNeeded(3);
    for (var i = 0;
        i < 100 && !controller.state.feed.any((e) => e.adBanner != null);
        i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(controller.state.feed[4].adBanner?.id, 'ad-4');
    posters.complete();
    for (var i = 0; i < 100 && controller.state.feed.length < 7; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    expect(controller.state.feed.take(4).map((e) => e.id), ids);
    expect(controller.state.feed[4].adBanner?.id, 'ad-4');
    expect(controller.state.feed.last.id, 'poster-b');
    expect(polls.isCompleted, isFalse);
    polls.complete();
  });

  test(
      'Spotlight composes four parents without splitting mixed media; the ad after the 4th, as set',
      () async {
    adapter.mixed = true;
    final controller = SpotlightController();
    addTearDown(controller.dispose);
    await controller.loadFeed();
    controller.prefetchNextPageIfNeeded(3);
    for (var i = 0;
        i < 50 &&
            !controller.state.feed.any((item) => item.type == SpotlightType.ad);
        i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    final items = controller.state.feed;
    expect(items.map((item) => item.type), [
      SpotlightType.standard,
      SpotlightType.ugc,
      SpotlightType.standard,
      SpotlightType.standard,
      SpotlightType.ad,
      SpotlightType.poster,
      SpotlightType.poster,
    ]);
    expect(items.first.article!.orderedMedia.length, 3);
    expect(items[1].article!.orderedMedia.length, 2);
    expect(items[5].imageUrls!.length, 2);
    expect(items[6].id, 'poster-b');
    final adRequest = adapter.requests.singleWhere((r) =>
        r.path.endsWith('/ads/decision/') && r.data['content_index'] == 4);
    // placement_zone only; the backend asked for one parameter, not both.
    expect(adRequest.data['placement_zone'], 'feed');
    expect(adRequest.data.containsKey('zone'), isFalse);
    expect(adRequest.data['district'], 'Selected');
  });

  test(
      'location switch clears content and rejects a late old-location response',
      () async {
    AppState.instance.district = 'Old';
    adapter.oldRequest = Completer<void>();
    adapter.oldStarted = Completer<void>();
    final controller = SpotlightController(isLocal: true);
    addTearDown(controller.dispose);
    final oldLoad = controller.loadFeed();
    await adapter.oldStarted!.future;
    AppState.instance.district = 'New';
    final newLoad = controller.updateLocation();
    expect(controller.state.feed, isEmpty);
    await newLoad;
    expect(controller.state.feed.single.article!.id, 'article-New');
    adapter.oldRequest!.complete();
    await oldLoad;
    expect(controller.state.feed.single.article!.id, 'article-New');
  });

  test('main and local both send the place; scope decides the filtering',
      () async {
    // With `state` set, /articles/feed/ filled page 1 with that state's
    // older stories, so Spotlight never opened on today's news.
    AppState.instance
      ..stateName = 'Telangana'
      ..district = 'Hyderabad'
      ..subdistrict = 'Khairatabad';
    final main = SpotlightController();
    addTearDown(main.dispose);
    await main.loadFeed(refresh: true);
    final mainArticles =
        adapter.requests.lastWhere((r) => r.path.contains('/articles/feed/'));
    expect(mainArticles.queryParameters['scope'], 'main');
    // Backend: scope=main is the broad newest-first feed; location only
    // ranks within it and never hides other districts, so it is sent.
    expect(mainArticles.queryParameters['state'], 'Telangana');
    expect(mainArticles.queryParameters['district'], 'Hyderabad');
    // Citizen posts and ads keep the reader's location.
    for (var i = 0;
        i < 50 &&
            !adapter.requests.any((r) => r.path.endsWith('/ads/decision/'));
        i++) {
      await Future<void>.delayed(const Duration(milliseconds: 10));
    }
    final ads =
        adapter.requests.lastWhere((r) => r.path.endsWith('/ads/decision/'));
    expect(ads.data['district'], 'Hyderabad');
    // Citizen posts too, in main mode: area-level posts are shown only to
    // readers in that area, so a guest without it missed them while a
    // logged-in reader (profile location) saw them.
    final ugc =
        adapter.requests.lastWhere((r) => r.path.contains('/ugc/feed/'));
    expect(ugc.queryParameters['scope'], 'main');
    expect(ugc.queryParameters['state'], 'Telangana');
    expect(ugc.queryParameters['district'], 'Hyderabad');

    final local = SpotlightController(isLocal: true);
    addTearDown(local.dispose);
    await local.loadFeed(refresh: true);
    final localArticles = adapter.requests.lastWhere((r) =>
        r.path.contains('/articles/feed/') &&
        r.queryParameters['scope'] == 'local');
    expect(localArticles.queryParameters['state'], 'Telangana');
    expect(localArticles.queryParameters['district'], 'Hyderabad');
    // Backend contract: Local takes the full place; the mandal ranks nearby
    // stories first and never narrows the feed to that mandal.
    expect(localArticles.queryParameters['subdistrict'], 'Khairatabad');
    // One request per load — no extra broad-feed call any more.
    expect(
        adapter.requests.where((r) =>
            r.path.contains('/articles/feed/') &&
            '${r.queryParameters['page_size']}' == '50'),
        isEmpty);
  });
}
