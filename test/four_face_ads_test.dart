import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_event_queue.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/services/ad_manager.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/four_face_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/sponsored_spotlight_ad_card.dart';

const _front = 'https://example.test/front.png';
const _right = 'https://example.test/right.png';
const _back = 'https://example.test/back.png';
const _left = 'https://example.test/left.png';
const _fallback = 'https://example.test/fallback.png';
const _device = 'fixture-installation';
final _pixel = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==');

Map<String, dynamic> _offer(
        {String exposure = 'fixture-offer', String revision = '1'}) =>
    {
      'id': 'fixture-creative',
      'ad_type': 'three_d',
      'placement_zone': 'feed',
      'presentation_mode': 'four_faces',
      'image_url': _fallback,
      'destination_url': '',
      'faces': {'back': _back, 'left': _left, 'front': _front, 'right': _right},
      'tracking': {
        'tracking_version': 2,
        'exposure_id': exposure,
        'exposure_expires_at':
            DateTime.now().add(const Duration(minutes: 3)).toIso8601String(),
        'creative': {'revision': revision, 'fixture': true},
      },
    };

AdBanner _parse(Map<String, dynamic> row) =>
    AdBanner.fromJson(row, deviceId: _device);

class _PendingFace extends ImageProvider<_PendingFace> {
  @override
  Future<_PendingFace> obtainKey(ImageConfiguration configuration) =>
      Completer<_PendingFace>().future;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  setUp(() {
    app.deviceId = _device;
    AdEventQueue.instance.reset();
    AdManager.instance.resetSession();
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });

  test('maps the named faces and keeps the original revision and exposure', () {
    final ad = _parse(_offer());
    expect(ad.isFourFace, isTrue);
    expect(ad.hasCompleteFaces, isTrue);
    expect(ad.orderedFaces, [_front, _right, _back, _left]);
    expect(ad.exposure?.creative, {'revision': '1', 'fixture': true});
    expect(ad.copyWith(title: 'Updated').exposure, same(ad.exposure));
    expect(ad.copyWith().faces, ad.faces);
    expect(ad.webDestination, isNull);
  });

  test('legacy single-image 3D and invalid face URLs parse safely', () {
    final legacy = _parse(_offer()
      ..remove('presentation_mode')
      ..remove('faces')
      ..remove('tracking'));
    expect(legacy.isThreeD, isTrue);
    expect(legacy.isFourFace, isFalse);
    expect(legacy.hasCompleteFaces, isFalse);
    expect(legacy.imageUrl, _fallback);
    final invalid =
        _parse(_offer()..['faces'] = {'front': 'javascript:alert(1)'});
    expect(invalid.orderedFaces, ['', '', '', '']);
    expect(invalid.hasCompleteFaces, isFalse);
    expect(_parse(_offer()..['image_url'] = 42).imageUrl, isEmpty);
  });

  test('malformed four-face offer requires a valid bound fallback', () async {
    final row = _offer()..['faces'] = {'front': _front};
    final dio = Dio()
      ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        h.resolve(Response(requestOptions: o, statusCode: 200, data: {
          'errors': null,
          'data': {
            'should_show': true,
            'ads': [row],
          },
        }));
      }));
    final repo = AdRepository.test(dio: dio);
    Future<AdDecision> request() => repo.decideOpportunity(
          owner: Object(),
          opportunity: 8,
          placementZone: 'feed',
          host: AdDecisionHost.spotlight,
          contentIndex: 8,
        );
    final fallback = await request();
    if (AdRepository.spotlightFourFaceEnabled) {
      expect(fallback.ad?.imageUrl, _fallback);
      row['image_url'] = '';
      expect((await request()).outcome, AdDecisionOutcome.unsupported);
    } else {
      expect(fallback.outcome, AdDecisionOutcome.restricted);
    }
  });

  test('catalog and ordinary decision hosts decline Four-Face responses',
      () async {
    final requests = <RequestOptions>[];
    final dio = Dio()
      ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        requests.add(o);
        h.resolve(Response(requestOptions: o, statusCode: 200, data: {
          'errors': null,
          'data': o.method == 'GET'
              ? [_offer()]
              : {
                  'should_show': true,
                  'ads': [_offer()]
                },
        }));
      }));
    final repo = AdRepository.test(dio: dio);
    expect(await repo.decide(placementZone: 'feed'), isNull);
    expect((await repo.getAds(placementZone: 'feed', trackingV2: true)).data,
        isEmpty);
    expect((requests.first.data as Map).containsKey('supports_four_face_3d'),
        isFalse);
    expect(requests.last.queryParameters.containsKey('supports_four_face_3d'),
        isFalse);
  });

  test('only the opt-in Spotlight host sends capability and actual index',
      () async {
    final requests = <RequestOptions>[];
    final dio = Dio()
      ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        requests.add(o);
        h.resolve(Response(requestOptions: o, statusCode: 200, data: {
          'errors': null,
          'data': {
            'should_show': true,
            'ads': [_offer()]
          },
        }));
      }));
    final repo = AdRepository.test(dio: dio);
    final route = Object();
    Future<AdDecision> request(String zone) => repo.decideOpportunity(
          owner: route,
          opportunity: 'fixture-parent',
          placementZone: zone,
          host: AdDecisionHost.spotlight,
          contentIndex: 8,
        );
    expect(
        (await request('article_end')).outcome, AdDecisionOutcome.restricted);
    final decisions = await Future.wait([request('feed'), request('feed')]);
    if (AdRepository.spotlightFourFaceEnabled) {
      expect(decisions.map((d) => d.ad?.exposure?.id),
          ['fixture-offer', 'fixture-offer']);
      expect(requests.single.data, {
        'tracking_version': 2,
        'placement_zone': 'feed',
        'limit': 1,
        'supported_ad_types': ['three_d'],
        'supports_four_face_3d': true,
        'content_index': 8,
      });
      expect(requests.single.headers['X-Device-ID'], _device);
    } else {
      expect(decisions.every((d) => d.outcome == AdDecisionOutcome.restricted),
          isTrue);
      expect(requests, isEmpty);
    }
  });

  test('Spotlight rejects a conflicting creative snapshot or variant',
      () async {
    final row = _offer();
    final tracking = row['tracking'] as Map;
    final creative = tracking['creative'] as Map;
    final dio = Dio()
      ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        h.resolve(Response(requestOptions: o, statusCode: 200, data: {
          'errors': null,
          'data': {
            'should_show': true,
            'ads': [row]
          },
        }));
      }));
    final repo = AdRepository.test(dio: dio);
    Future<AdDecision> request() => repo.decideOpportunity(
          owner: Object(),
          opportunity: 8,
          placementZone: 'feed',
          host: AdDecisionHost.spotlight,
          contentIndex: 8,
        );
    creative['faces'] = {...row['faces'] as Map, 'left': _right};
    expect((await request()).ad, isNull);
    creative['faces'] = row['faces'];
    creative['destination_url'] = 'https://example.test/other';
    expect((await request()).ad, isNull);
    creative['destination_url'] = '';
    tracking['variant_id'] = 'unsupported';
    expect((await request()).ad, isNull);
    tracking.remove('variant_id');
    expect((await request()).ad?.orderedFaces, [_front, _right, _back, _left]);
  }, skip: !AdRepository.spotlightFourFaceEnabled);

  test('revision rejection discards only the rejected exposure', () async {
    final requests = <String>[];
    final dio = Dio()
      ..interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        final id = (o.data as Map)['exposure_id'] as String;
        requests.add(id);
        if (id == 'old-offer') {
          h.reject(DioException(
            requestOptions: o,
            type: DioExceptionType.badResponse,
            response: Response(
              requestOptions: o,
              statusCode: 409,
              data: {
                'errors': {
                  'details': {'creative_revision': 'changed'}
                }
              },
            ),
          ));
          return;
        }
        h.resolve(Response(requestOptions: o, statusCode: 200, data: {
          'data': {'recorded': true},
          'errors': null
        }));
      }));
    final queue = AdEventQueue(dio: dio);
    final old = _parse(_offer(exposure: 'old-offer'));
    final revised = _parse(_offer(exposure: 'new-offer', revision: '2'));
    Future<Map?> track(AdBanner ad) => queue.enqueue(
        adId: ad.id,
        eventType: 'impression',
        placementZone: 'feed',
        exposure: ad.exposure);
    expect(await track(old), isNull);
    expect(queue.isInvalid(old.exposure), isTrue);
    expect(await track(old), isNull);
    expect(await track(revised), {'recorded': true});
    expect(requests, ['old-offer', 'new-offer']);
  });

  Future<void> advanceUntil(WidgetTester tester, bool Function() done) async {
    for (var i = 0; i < 100 && !done(); i++) {
      await tester.pump(const Duration(milliseconds: 16));
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 5)));
    }
    expect(done(), isTrue);
  }

  Widget host(AdBanner ad, ImageProvider Function(String) provider,
          {VoidCallback? unavailable, bool active = true}) =>
      MaterialApp(
          home: Center(
              child: SizedBox(
        width: 320,
        height: 240,
        child: FourFaceAdWidget(
          ad: ad,
          placementZone: 'feed',
          active: active,
          rotationDuration: const Duration(seconds: 2),
          imageProvider: provider,
          onUnavailable: unavailable ?? () {},
        ),
      )));

  testWidgets(
      'one painted exposure across turns, blank CTA and background pause',
      (tester) async {
    final events = <Map<String, dynamic>>[];
    final interceptor = InterceptorsWrapper(onRequest: (o, h) {
      if (o.path != '/api/v1/ads/event/') {
        h.next(o);
        return;
      }
      events.add(Map<String, dynamic>.from(o.data as Map));
      h.resolve(Response(requestOptions: o, statusCode: 200, data: {
        'data': {'recorded': true},
        'errors': null
      }));
    });
    final dio = ApiClient.instance.dio;
    dio.interceptors.insert(0, interceptor);
    addTearDown(() => dio.interceptors.remove(interceptor));
    addTearDown(AdEventQueue.instance.reset);
    final urls = <String>[];
    await tester.pumpWidget(host(_parse(_offer()), (url) {
      urls.add(url);
      return MemoryImage(Uint8List.fromList(_pixel));
    }));
    final region = find.byType(FourFaceAdWidget);
    final cube = find.descendant(
        of: region,
        matching: find.ancestor(
            of: find.byType(RawImage), matching: find.byType(AnimatedBuilder)));
    await advanceUntil(tester, () => cube.evaluate().isNotEmpty);
    expect(urls, [_front, _right, _back, _left]);
    final rotation =
        tester.widget<AnimatedBuilder>(cube).animation as AnimationController;
    await advanceUntil(tester, () => rotation.isAnimating);
    await tester.tapAt(tester.getCenter(region));
    await tester.pump(const Duration(milliseconds: 900));
    Future<void> changeLifecycle(AppLifecycleState state) =>
        tester.binding.defaultBinaryMessenger.handlePlatformMessage(
            SystemChannels.lifecycle.name,
            const StringCodec().encodeMessage(state.toString()),
            (_) {});
    await changeLifecycle(AppLifecycleState.paused);
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(WidgetsBinding.instance.lifecycleState, AppLifecycleState.paused);
    expect(rotation.isAnimating, isFalse);
    final pausedAngle = rotation.value;
    await tester.pump(const Duration(seconds: 2));
    expect(rotation.value, pausedAngle);
    expect(
        events.any((event) => event['event_type'] == 'viewability'), isFalse);
    await changeLifecycle(AppLifecycleState.resumed);
    await tester.pump();
    expect(rotation.isAnimating, isTrue);
    await tester.pump(const Duration(milliseconds: 900));
    expect(
        events.any((event) => event['event_type'] == 'viewability'), isFalse);
    await tester.pump(const Duration(seconds: 5));
    await advanceUntil(tester, () => events.length >= 2);
    expect(events.map((event) => event['event_type']),
        ['impression', 'viewability']);
    expect(events.every((event) => event['exposure_id'] == 'fixture-offer'),
        isTrue);
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
    expect(tester.takeException(), isNull);
  });

  for (final tracked in [false, true]) {
    testWidgets('Spotlight routes single-image 3D to the cube (V2=$tracked)',
        (tester) async {
      final row = _offer()
        ..remove('presentation_mode')
        ..remove('faces');
      if (!tracked) row.remove('tracking');
      final ad = _parse(row);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SponsoredSpotlightAdCard(
                  ad: ad, active: false, onClose: () {}))));
      expect(find.byType(FourFaceAdWidget), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets(
        'one texture rotates after activation and pauses off page (V2=$tracked)',
        (tester) async {
      final row = _offer()
        ..remove('presentation_mode')
        ..remove('faces');
      if (!tracked) row.remove('tracking');
      final ad = _parse(row);
      final urls = <String>[];
      ImageProvider provider(String url) {
        urls.add(url);
        return MemoryImage(_pixel);
      }

      await tester.pumpWidget(host(ad, provider, active: false));
      await advanceUntil(
          tester, () => find.byType(RawImage).evaluate().isNotEmpty);
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byKey(const ValueKey(0)), findsOneWidget);
      await tester.pumpWidget(host(ad, provider));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byType(RawImage), findsNWidgets(2));
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byKey(const ValueKey(1)), findsOneWidget);
      await tester.pumpWidget(host(ad, provider, active: false));
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.byKey(const ValueKey(1)), findsOneWidget);
      expect(urls, [_fallback]);
      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets('failed face uses only the same exposure fallback',
      (tester) async {
    final urls = <String>[];
    await tester.pumpWidget(host(_parse(_offer()), (url) {
      urls.add(url);
      return MemoryImage(
          url == _right ? Uint8List(0) : Uint8List.fromList(_pixel));
    }, active: false));
    await advanceUntil(
        tester, () => find.byType(RawImage).evaluate().isNotEmpty);
    expect(urls.last, _fallback);
    expect(find.byType(RawImage), findsOneWidget);
    expect(
        find.descendant(
            of: find.byType(FourFaceAdWidget),
            matching: find.byType(AnimatedBuilder)),
        findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('slow face times out and displays the bound fallback',
      (tester) async {
    final urls = <String>[];
    await tester.pumpWidget(host(_parse(_offer()), (url) {
      urls.add(url);
      if (url == _right) return _PendingFace();
      return MemoryImage(Uint8List.fromList(_pixel));
    }, active: false));
    await tester.pump(const Duration(seconds: 7));
    expect(find.byType(RawImage), findsNothing);
    expect(urls, isNot(contains(_fallback)));
    await tester.pump(const Duration(seconds: 2));
    await advanceUntil(
        tester, () => find.byType(RawImage).evaluate().isNotEmpty);
    expect(urls.last, _fallback);
    expect(find.byType(RawImage), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('quarter turns expose front, right, back, left in order',
      (tester) async {
    await tester.pumpWidget(host(_parse(_offer()), (_) {
      return MemoryImage(Uint8List.fromList(_pixel));
    }, active: false));
    await advanceUntil(
        tester, () => find.byKey(const ValueKey(_front)).evaluate().isNotEmpty);
    final builder = find.descendant(
      of: find.byType(FourFaceAdWidget),
      matching: find.ancestor(
        of: find.byKey(const ValueKey(_front)),
        matching: find.byType(AnimatedBuilder),
      ),
    );
    final rotation = tester.widget<AnimatedBuilder>(builder).animation
        as AnimationController;
    final ordered = [_front, _right, _back, _left];
    for (var i = 0; i < ordered.length; i++) {
      rotation.value = i / 4;
      await tester.pump();
      expect(find.byKey(ValueKey(ordered[i])), findsOneWidget);
      expect(find.byType(RawImage), findsOneWidget);

      rotation.value = (i + 0.5) / 4;
      await tester.pump();
      expect(find.byKey(ValueKey(ordered[i])), findsOneWidget);
      expect(find.byKey(ValueKey(ordered[(i + 1) % ordered.length])),
          findsOneWidget);
      expect(find.byType(RawImage), findsNWidgets(2));
    }
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('missing faces and no fallback skip without painting',
      (tester) async {
    var unavailable = 0;
    final ad = _parse(_offer()
      ..['faces'] = {'front': _front}
      ..['image_url'] = '');
    await tester.pumpWidget(host(ad, (_) {
      fail('Incomplete face assets must not be rendered');
    }, unavailable: () => unavailable++));
    await tester.pump();
    expect(unavailable, 1);
    expect(find.byType(RawImage), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}
