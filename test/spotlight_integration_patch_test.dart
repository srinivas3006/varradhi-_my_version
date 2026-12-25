import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/spotlight_item.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/repositories/feed_repository.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/services/ad_delivery_service.dart';

class _FeedAdapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];
  Completer<void>? oldRequest;
  Completer<void>? oldStarted;
  Completer<void>? adResponse;
  final adStarted = Completer<void>();
  bool mixed = false;
  int additionalStories = 0;
  int? offerFrom;
  int? outageAt;
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancel) async {
    requests.add(options);
    if (options.path == '/api/v1/ads/decision/') {
      final index = options.data['content_index'] as int;
      if (index == outageAt) {
        return ResponseBody.fromString('', 502, headers: {
          'retry-after': ['1']
        });
      }
      if (offerFrom != null && index < offerFrom!) {
        return ResponseBody.fromString(
            jsonEncode({
              'data': {'should_show': false},
              'errors': null
            }),
            200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType]
            });
      }
      return ResponseBody.fromString(
          jsonEncode({
            'data': {
              'should_show': true,
              'ads': [
                {
                  'id': 'fixture-creative',
                  'ad_type': 'three_d',
                  'placement_zone': 'feed',
                  'display_frequency': 7,
                  'image_url': 'https://example.test/fallback.png',
                  'presentation_mode': 'four_faces',
                  'faces': {
                    for (final face in ['front', 'right', 'back', 'left'])
                      face: 'https://example.test/$face.png',
                  },
                  'tracking': {
                    'tracking_version': 2,
                    'exposure_id': 'fixture-exposure',
                    'exposure_expires_at': DateTime.now()
                        .add(const Duration(minutes: 2))
                        .toIso8601String(),
                  },
                },
              ],
            },
            'errors': null,
          }),
          200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType]
          });
    }
    final district = options.queryParameters['district'];
    var data = <Map<String, dynamic>>[];
    if (options.path.contains('/articles/feed/')) {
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
        }
      ];
      data.addAll(List.generate(
          additionalStories,
          (index) => {
                ...data.first,
                'id': 'additional-$index',
                'published_at':
                    DateTime.utc(2026, 9, 14, 11, 59 - index).toIso8601String(),
              }));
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
    } else if (options.path.endsWith('/ads/') && adResponse != null) {
      adStarted.complete();
      await adResponse!.future;
      return ResponseBody.fromString('', 502);
    } else if (mixed && options.path.endsWith('/ads/')) {
      data = [
        {
          'id': 'ad-a',
          'ad_type': 'banner',
          'placement_zone': 'feed',
          'display_frequency': 4,
          'image_url': 'https://example.com/ad.jpg'
        }
      ];
    }
    return ResponseBody.fromString(
        jsonEncode({'data': data, 'meta': {}, 'errors': null}), 200,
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

  test('Spotlight displays news while the ad catalog is still pending',
      () async {
    adapter.adResponse = Completer<void>();
    final controller = SpotlightController();
    addTearDown(controller.dispose);
    try {
      await adapter.adStarted.future.timeout(const Duration(seconds: 5));
      await controller.loadFeed().timeout(const Duration(seconds: 5));
      expect(controller.state.feed.single.article?.id, 'article-Selected');
      expect(adapter.adResponse!.isCompleted, isFalse);
    } finally {
      adapter.adResponse!.complete();
    }
  });

  test('100 stories tolerate rebuilds, refresh, empty decisions and a 502',
      () async {
    final app = AppState.instance;
    final original = app.deviceId;
    app.deviceId = 'fixture-installation';
    addTearDown(() => app.deviceId = original);
    final pacing = AdDeliveryService.instance..resetSession();
    addTearDown(pacing.resetSession);
    pacing.onPageSelected(0);
    for (var i = 0; i < AdDeliveryService.spotlightSwipesThreshold; i++) {
      pacing.recordContentInteraction(0);
    }
    adapter
      ..additionalStories = 100
      ..outageAt = 96
      ..offerFrom = 99;
    final controller = SpotlightController();
    addTearDown(controller.dispose);
    await controller.loadFeed();
    Future<void> visit(int page) async {
      controller.recordPageConsumed(page);
      Future<void> request() =>
          controller.requestManagedAdAfter(page, stillReading: () => true);
      await Future.wait([request(), request(), request()]);
      await request();
    }

    for (var i = 0; i < 100; i++) {
      if (i == 50) {
        await Future.wait([controller.refreshFeed(), controller.refreshFeed()]);
        for (var j = 0; j < 50; j++) {
          await visit(j);
        }
      }
      if (i == 98) {
        await Future<void>.delayed(const Duration(milliseconds: 1100));
      }
      await visit(i);
    }
    final posts =
        adapter.requests.where((r) => r.path == '/api/v1/ads/decision/');
    final indices = posts.map((r) => r.data['content_index'] as int).toList();
    expect(indices.toSet(), hasLength(indices.length));
    expect(indices, containsAllInOrder([6, 49, 50, 96, 98, 99]));
    expect(indices, isNot(contains(97)));
    expect(
        posts.every((r) => r.headers['X-Device-ID'] == app.deviceId), isTrue);
    expect(
        controller.state.feed[100].adBanner?.exposure?.id, 'fixture-exposure');
  }, skip: !AdRepository.spotlightFourFaceEnabled);

  for (final (local, loggedIn) in [
    (false, false),
    (true, false),
    (false, true),
    (true, true),
  ]) {
    test(
        'Managed Spotlight uses the parent index (local=$local, signed in=$loggedIn)',
        () async {
      final app = AppState.instance;
      final originalDevice = app.deviceId;
      final originalLogin = app.isLoggedIn;
      final originalToken = app.authToken;
      app.deviceId = 'fixture-reader';
      app.isLoggedIn = loggedIn;
      app.authToken = loggedIn ? 'fixture-auth' : null;
      addTearDown(() {
        app.deviceId = originalDevice;
        app.isLoggedIn = originalLogin;
        app.authToken = originalToken;
      });
      final pacing = AdDeliveryService.instance..resetSession();
      addTearDown(pacing.resetSession);
      pacing.onPageSelected(0);
      for (var i = 0; i < AdDeliveryService.spotlightSwipesThreshold; i++) {
        pacing.recordContentInteraction(0);
      }
      adapter.additionalStories = 8;
      final controller = SpotlightController(isLocal: local);
      addTearDown(controller.dispose);
      await controller.loadFeed();
      for (var i = 0; i <= 6; i++) {
        controller.recordPageConsumed(i);
      }
      await Future.wait([
        controller.requestManagedAdAfter(6, stillReading: () => true),
        controller.requestManagedAdAfter(6, stillReading: () => true),
      ]);
      final posts =
          adapter.requests.where((r) => r.path == '/api/v1/ads/decision/');
      if (AdRepository.spotlightFourFaceEnabled) {
        expect(posts.single.data, containsPair('content_index', 6));
        expect(posts.single.data, containsPair('supports_four_face_3d', true));
        expect(posts.single.headers['X-Device-ID'], 'fixture-reader');
        expect(posts.single.headers['Authorization'],
            loggedIn ? 'Bearer fixture-auth' : isNull);
        expect(controller.state.feed[7].adBanner?.exposure?.id,
            'fixture-exposure');
      } else {
        expect(posts, isEmpty);
        expect(controller.state.feed[7].article, isNotNull);
      }
    });
  }

  test(
      'Spotlight preserves four parents without counting promotional posters as news',
      () async {
    adapter.mixed = true;
    final controller = SpotlightController();
    addTearDown(controller.dispose);
    await controller.loadFeed();
    final items = controller.state.feed;
    expect(items.map((item) => item.type), [
      SpotlightType.standard,
      SpotlightType.ugc,
      SpotlightType.poster,
      SpotlightType.poster,
      // Only two unique news stories have been counted. Promotional posters
      // keep their own pages and do not advance the news-only ad interval.
    ]);
    expect(items.first.article!.orderedMedia.length, 3);
    expect(items[1].article!.orderedMedia.length, 2);
    expect(items[2].imageUrls!.length, 2);
    expect(items[3].id, 'poster-b');
    final adRequest =
        adapter.requests.singleWhere((r) => r.path.endsWith('/ads/'));
    // placement_zone only; the backend asked for one parameter, not both.
    expect(adRequest.queryParameters['placement_zone'], 'feed');
    expect(adRequest.queryParameters.containsKey('zone'), isFalse);
    expect(adRequest.queryParameters['district'], 'Selected');
  });

  test(
      'Spotlight inserts an ad after four unique stories and preserves posters',
      () async {
    adapter.mixed = true;
    adapter.additionalStories = 4;
    final controller = SpotlightController();
    addTearDown(controller.dispose);
    await controller.loadFeed();
    final items = controller.state.feed;
    expect(items.map((item) => item.type), [
      SpotlightType.standard,
      SpotlightType.standard,
      SpotlightType.standard,
      SpotlightType.standard,
      SpotlightType.ad,
      SpotlightType.standard,
      SpotlightType.poster,
      SpotlightType.ugc,
      SpotlightType.poster,
    ]);
    final adIndex = items.indexWhere((item) => item.type == SpotlightType.ad);
    expect(items[adIndex].adBanner!.displayFrequency, 4);
    expect(items.take(adIndex).where((item) => item.article != null),
        hasLength(4));
    expect(items.first.article!.orderedMedia, hasLength(3));
    expect(
        items
            .singleWhere((item) => item.type == SpotlightType.ugc)
            .article!
            .orderedMedia,
        hasLength(2));
    expect(
        items
            .where((item) => item.type == SpotlightType.poster)
            .map((item) => item.id),
        ['poster-a', 'poster-b']);
    for (var i = 1; i < items.length; i++) {
      final previousIsPromotion = items[i - 1].type == SpotlightType.ad ||
          items[i - 1].type == SpotlightType.poster;
      if (items[i].type == SpotlightType.ad) {
        expect(previousIsPromotion, isFalse);
      }
    }
  });

  test(
      'location switch clears content and rejects a late old-location response',
      () async {
    AppState.instance.district = 'Old';
    adapter.oldRequest = Completer<void>();
    adapter.oldStarted = Completer<void>();
    // Local mode: its article requests carry the location (the main feed's
    // do not — see the test below).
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
    final ads = adapter.requests.lastWhere((r) => r.path.endsWith('/ads/'));
    expect(ads.queryParameters['district'], 'Hyderabad');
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
