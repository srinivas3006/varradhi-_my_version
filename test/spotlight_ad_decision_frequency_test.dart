import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/feed_repository.dart';
import 'package:vaaradhi/spotlight/spotlight_controller.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';

class DecisionApi implements HttpClientAdapter {
  DecisionApi(this.frequency,
      {this.sticky = false,
      this.format = 'banner',
      this.imageUrl = 'https://cdn.test/ad.jpg'});
  final String format;
  final String imageUrl;
  final int frequency;
  final bool sticky;
  final indices = <int>[];
  final events = <String>[];
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    dynamic data = <dynamic>[];
    if (o.path == '/api/v1/ads/event/') {
      events.add(o.data['event_type'] as String);
      data = {'recorded': true};
    }
    if (o.path == '/api/v1/articles/feed/') {
      data = List.generate(
          15,
          (i) => {
                'id': 'story-$i',
                'slug': 'story-$i',
                'title': 'Story $i',
                'coverage_level': 'global',
                'language': 'te',
                'published_at': DateTime(2026, 11, 25)
                    .subtract(Duration(minutes: i))
                    .toIso8601String(),
              });
    }
    if (o.path == '/api/v1/ads/decision/') {
      final index = (o.data as Map)['content_index'] as int;
      indices.add(index);
      final show = index % frequency == 0;
      data = {
        'should_show': show,
        'ads': [
          if (show)
            {
              'id': 'ad-$index',
              'ad_type': sticky ? 'bottom_sticky' : format,
              'placement_zone': 'feed',
              'image_url': imageUrl,
              'display_frequency': frequency,
              'tracking': {
                'tracking_version': 2,
                'exposure_id': 'exposure-$index',
                'exposure_expires_at': DateTime.now()
                    .add(const Duration(minutes: 5))
                    .toIso8601String()
              },
            }
        ]
      };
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
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    AppState.instance.deviceId = 'frequency-test-installation';
    AppState.instance.isLoggedIn = false;
    AppState.instance.hasValidLocation = false;
    previous = ApiClient.instance.dio.httpClientAdapter;
  });
  tearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
  for (final format in ['breaking_strip', 'banner']) {
    test('$format stays on the same story through swipes and dismissal',
        () async {
      final api = DecisionApi(2, format: format);
      ApiClient.instance.dio.httpClientAdapter = api;
      final controller = SpotlightController(feedRepository: FeedRepository());
      addTearDown(controller.dispose);
      await controller.loadFeed();
      final pages = controller.state.feed.map((e) => e.id).toList();
      final story = controller.state.feed[1].article;
      controller.prefetchNextPageIfNeeded(1);
      for (var n = 0;
          n < 100 && controller.state.feed[1].adBanner == null;
          n++) {
        await Future<void>.delayed(const Duration(milliseconds: 20));
      }
      expect(controller.state.feed[1].adBanner?.adType, format);
      expect(controller.state.feed[1].article, same(story));
      expect(controller.state.feed.map((e) => e.id), pages);
      expect(controller.state.feed[2].article?.id, 'story-2');
      controller.prefetchNextPageIfNeeded(2);
      controller.prefetchNextPageIfNeeded(1);
      controller.removeAdExposure('exposure-2');
      await Future<void>.delayed(const Duration(milliseconds: 50));
      expect(controller.state.feed[1].article, same(story));
      expect(controller.state.feed[1].adBanner, isNull);
      expect(controller.state.feed.map((e) => e.id), pages);
    });
  }
  for (final frequency in [2, 3, 7, 15]) {
    test('Spotlight honors backend decisions every $frequency stories',
        () async {
      final api = DecisionApi(frequency);
      ApiClient.instance.dio.httpClientAdapter = api;
      final controller = SpotlightController(feedRepository: FeedRepository());
      addTearDown(controller.dispose);
      await controller.loadFeed();
      for (var n = 1; n <= 15; n++) {
        final index = controller.state.feed
            .indexWhere((item) => item.article?.id == 'story-${n - 1}');
        expect(index, greaterThanOrEqualTo(0));
        controller.prefetchNextPageIfNeeded(index);
        // Wait for this actual boundary to finish before simulating the
        // next swipe. A fixed 20 ms races Dio on a busy Windows runner.
        for (var attempt = 0; attempt < 100; attempt++) {
          final ads = controller.state.feed
              .where((item) => item.adBanner != null)
              .length;
          if (api.indices.contains(n) && ads >= n ~/ frequency) {
            break;
          }
          await Future<void>.delayed(const Duration(milliseconds: 20));
        }
        expect(api.indices.where((index) => index > n), isEmpty,
            reason: 'Do not reserve an ad for an unread future story');
      }
      expect(api.indices.toSet(), containsAll(List.generate(15, (i) => i + 1)));
      expect(api.indices.length, api.indices.toSet().length);
      var count = 0;
      final boundaries = <int>[];
      for (final item in controller.state.feed) {
        if (item.article != null) count++;
        if (item.adBanner != null) boundaries.add(count);
      }
      expect(boundaries, [for (var n = frequency; n <= 15; n += frequency) n]);
      expect(
          controller.state.feed
              .where((item) => item.adBanner != null)
              .map((item) => item.adBanner!.id),
          [for (final n in boundaries) 'ad-$n']);
    });
  }
  test('Sticky decisions do not create Spotlight pages', () async {
    final api = DecisionApi(1, sticky: true);
    ApiClient.instance.dio.httpClientAdapter = api;
    final controller = SpotlightController(feedRepository: FeedRepository());
    addTearDown(controller.dispose);
    await controller.loadFeed();
    for (var attempt = 0; attempt < 100 && api.indices.isEmpty; attempt++) {
      await Future<void>.delayed(const Duration(milliseconds: 20));
    }
    expect(api.indices, isNotEmpty);
    // Let the synthetic response reach the controller before checking the feed.
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(
        controller.state.feed.where((item) => item.adBanner != null), isEmpty);
    expect(
        controller.state.feed.where((item) => item.article != null).length, 15);
  });
  testWidgets('Restored sticky host preserves reading content', (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: SpotlightAdPage(
            ad: AdBanner.fromJson({
              'id': 'sticky',
              'ad_type': 'bottom_sticky',
              'placement_zone': 'feed'
            }),
            active: true,
            exposureKey: 'sticky',
            onClose: () {},
            content: const Text('Reading story'))));
    expect(find.text('Reading story'), findsOneWidget);
  });
}
