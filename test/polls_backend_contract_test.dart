import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/navigation/poll_route_observer.dart';
import 'package:vaaradhi/models/poll.dart';
import 'package:vaaradhi/models/location_model.dart';
import 'package:vaaradhi/providers/location_provider.dart';
import 'package:vaaradhi/repositories/location_repository.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/poll_card.dart';
import 'package:vaaradhi/widgets/search/universal_search_view.dart';
import 'package:vaaradhi/screens/poll_detail_screen.dart';
import 'package:vaaradhi/screens/search_screen.dart';

Map<String, dynamic> poll({String? vote, bool expired = false}) => {
      'id': 'p1',
      'question': 'Choose improvement',
      'coverage_level': 'village',
      'village_id': 'v1',
      'subdistrict_id': 'm1',
      'region_id': null,
      'total_votes': 10,
      'user_vote': vote,
      'is_expired': expired,
      'options': [
        {
          'id': 'o3',
          'label': 'Schools',
          'sort_order': 2,
          'vote_count': 1,
          'percentage': 10
        },
        {
          'id': 'o1',
          'label': 'Roads',
          'sort_order': 0,
          'vote_count': 6,
          'percentage': 60
        },
        {
          'id': 'o2',
          'label': 'Water',
          'sort_order': 1,
          'vote_count': 3,
          'percentage': 30
        },
      ],
    };
ResponseBody reply(dynamic data,
        {int status = 200, Map<String, List<String>> headers = const {}}) =>
    ResponseBody.fromString(jsonEncode(data), status, headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
      ...headers,
    });

class Adapter implements HttpClientAdapter {
  Adapter(this.respond);
  final FutureOr<ResponseBody> Function(RequestOptions) respond;
  final requests = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream,
      Future<void>? cancelFuture) async {
    requests.add(options);
    return await respond(options);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  setUp(() {
    ApiService.instance.resetPollRequestState();
    SharedPreferences.setMockInitialValues({});
    app.deviceId = 'test-device';
    app.installationSecret = 'test-secret';
    app.authToken = null;
    app.isLoggedIn = false;
    app.userId = null;
    app.language = 'English';
  });
  tearDown(() {
    app.language = 'Telugu';
    app.installationSecret = null;
  });
  test('sorts all options and uses UUID vote, total and percentages', () {
    final p = Poll.fromJson(poll(vote: 'o3'));
    expect(p.options, ['Roads', 'Water', 'Schools']);
    expect(p.votes, [6, 3, 1]);
    expect(p.totalVotes, 10);
    expect(p.selectedOption, 2);
    expect(p.hasVoted, isTrue);
    expect(p.percentFor(2), .1);
    expect(p.villageId, 'v1');
    expect(p.subdistrictId, 'm1');
  });
  test('all coverage labels and unknown values avoid UUID labels', () {
    for (final level in [
      'global',
      'state',
      'district',
      'mandal',
      'village',
      'municipality',
      'assembly',
      'future'
    ]) {
      final p = Poll.fromJson(
          {...poll(), 'coverage_level': level, 'region_id': 'raw-uuid'});
      expect(p.coverageLabel, isNot(contains('raw-uuid')));
      expect(p.coverageLabel, isNotEmpty);
    }
  });
  test('nonnull unknown vote prevents another vote; explicit zero stays zero',
      () {
    final data = poll(vote: 'unknown');
    (data['options'] as List)[0]['percentage'] = 0;
    final p = Poll.fromJson(data);
    expect(p.hasVoted, isTrue);
    expect(p.percentFor(2), 0);
  });
  test('follows next despite count being page size, preserves guest headers',
      () async {
    final adapter = Adapter((r) => reply({
          'data': List.generate(
              r.uri.queryParameters['page'] == '2' ? 3 : 20,
              (i) => {
                    ...poll(),
                    'id': '${r.uri.queryParameters['page'] ?? '1'}-$i'
                  }),
          'meta': {
            'count': 20,
            'next': r.uri.queryParameters['page'] == '2'
                ? null
                : '/api/v1/polls/?page=2&page_size=20',
          }
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    final result = await ApiService.instance.getPolls();
    expect(result.length, 23);
    expect(adapter.requests.length, 2);
    for (final r in adapter.requests) {
      expect(r.headers['X-Device-ID'], 'test-device');
      expect(r.headers['X-Installation-Secret'], 'test-secret');
      expect(r.headers.containsKey('Authorization'), isFalse);
      expect(r.queryParameters.keys, isNot(contains('state')));
    }
  });
  test('intentional guest omits stale bearer; account keeps authentication',
      () async {
    final adapter = Adapter((r) => reply({'data': poll()}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    app.authToken = 'stale-token';
    await ApiService.instance.fetchPollDetail('p1');
    expect(adapter.requests.last.headers.containsKey('Authorization'), isFalse);
    app.isLoggedIn = true;
    await ApiService.instance.fetchPollDetail('p1');
    expect(
        adapter.requests.last.headers['Authorization'], 'Bearer stale-token');
  });
  test(
      'guest location save updates installation with canonical IDs and push disabled',
      () async {
    app.pushNotificationsEnabled = false;
    app.fcmToken = 'existing-fcm';
    ApiService.fcmTokenDropper = () async {};
    addTearDown(() {
      ApiService.fcmTokenDropper = null;
      app.pushNotificationsEnabled = true;
    });
    final adapter = Adapter((r) => reply({
          'data': r.method == 'PATCH'
              ? {
                  'state': {'id': 's1', 'name_en': 'Telangana'},
                  'district': {'id': 'd1', 'name_en': 'Suryapet'},
                  'subdistrict': {'id': 'm1', 'name_en': 'Mandal'},
                  'village': {'id': 'v1', 'name_en': 'Village'},
                }
              : {
                  'id': 'installation',
                  'location_confirmed': true,
                  'canonical_state': 's1',
                  'canonical_district': 'd1',
                  'canonical_subdistrict': 'm1',
                  'canonical_village': 'v1'
                }
        }, status: r.method == 'PATCH' ? 200 : 201));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    expect(
        await ApiService.instance.updateLocationProfile({'village_id': 'v1'}),
        isTrue);
    final r = adapter.requests.last;
    expect(r.path, '/api/v1/notifications/guest-device/');
    expect(r.data['village_id'], 'v1');
    expect(r.data['subdistrict_id'], 'm1');
    expect(r.data['device_id'], 'test-device');
    expect(r.data['installation_secret'], 'test-secret');
    expect(r.data['preferences']['enabled'], isFalse);
    expect((r.data['preferences'] as Map).containsKey('max_per_hour'), isFalse);
    expect((r.data['preferences'] as Map).containsKey('max_per_day'), isFalse);
  });
  test('failed guest installation save is not reported as saved', () async {
    app.fcmToken = 'existing-fcm';
    ApiClient.instance.dio.httpClientAdapter =
        Adapter((r) => r.method == 'PATCH'
            ? reply({
                'data': {
                  'state': {'id': 's1', 'name_en': 'Telangana'}
                }
              })
            : reply({
                'errors': {'message': 'Incorrect credential'}
              }, status: 403));
    expect(await ApiService.instance.updateLocationProfile({'state_id': 's1'}),
        isFalse);
    expect(app.deviceId, 'test-device');
    expect(app.installationSecret, 'test-secret');
  });
  test('rejects cross-origin next without leaking credential', () async {
    final adapter = Adapter((r) => reply({
          'data': [poll()],
          'meta': {'next': 'https://invalid.example/api/v1/polls/?page=2'}
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    expect(await ApiService.instance.getPolls(), isEmpty);
    expect(adapter.requests.length, 1);
  });
  test('discards in-flight result after account changes', () async {
    final started = Completer<void>(), release = Completer<void>();
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) async {
      started.complete();
      await release.future;
      return reply({
        'data': [poll()],
        'meta': {}
      });
    });
    final request = ApiService.instance.getPolls();
    await started.future;
    app.userId = 'other';
    release.complete();
    expect(await request, isEmpty);
  });
  test('current vote sends option_id and legacy ids send choice', () async {
    final adapter = Adapter((r) => reply({'data': poll(vote: 'o2')}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    final saved = await ApiService.instance.votePoll('p1', optionId: 'o2');
    expect(saved.totalVotes, 10);
    expect(saved.selectedOption, 1);
    expect(adapter.requests.first.data, {'option_id': 'o2'});
    await ApiService.instance.votePoll('p1', optionId: 'a');
    expect(adapter.requests.last.data, {'choice': 'a'});
    await expectLater(ApiService.instance.votePoll('p1', optionIndex: 2),
        throwsArgumentError);
    expect(adapter.requests.length, 2);
  });
  test(
      'list throttle is honored without another request or credential rotation',
      () async {
    final adapter = Adapter((r) => reply(
        {
          'errors': {'message': 'Wait'}
        },
        status: 429,
        headers: {
          'retry-after': ['120']
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    expect(await ApiService.instance.getPolls(), isEmpty);
    expect(await ApiService.instance.getPolls(), isEmpty);
    expect(adapter.requests.length, 1);
  });
  test('manual selection applies only after saved account location succeeds',
      () async {
    app.isLoggedIn = true;
    app.authToken = 'test-account';
    app.stateName = 'Old';
    final started = Completer<void>(), release = Completer<ResponseBody>();
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) {
      started.complete();
      return release.future;
    });
    final provider = LocationProvider(repository: LocationRepository());
    final future = provider.apply(const LocationSearchResult(
        type: LocationLevel.state,
        id: 's1',
        nameEn: 'Telangana',
        state: 'Telangana'));
    await started.future;
    expect(app.stateName, 'Old');
    release.complete(reply({
      'data': {
        'state': {'id': 's1', 'name_en': 'Telangana'},
        'location_confirmed': true
      }
    }));
    expect(await future, isTrue);
    expect(app.stateName, 'Telangana');
    provider.dispose();
  });
  test('failed location save keeps previous applied location', () async {
    app.isLoggedIn = true;
    app.authToken = 'test-account';
    app.stateName = 'Old';
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) => reply({
          'errors': {'message': 'Unavailable'}
        }, status: 503));
    final provider = LocationProvider(repository: LocationRepository());
    expect(
        await provider.apply(const LocationSearchResult(
            type: LocationLevel.state,
            id: 's1',
            nameEn: 'Telangana',
            state: 'Telangana')),
        isFalse);
    expect(app.stateName, 'Old');
    provider.dispose();
  });
  Future<void> pump(WidgetTester t, Poll p) async {
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: PollCard(poll: p, trackExposure: false)))));
    await t.pumpAndSettle();
  }

  testWidgets('double tap sends once and renders returned totals', (t) async {
    final response = Completer<ResponseBody>();
    final adapter = Adapter((r) => response.future);
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll()));
    await t.tap(find.byKey(const Key('poll_option_2')));
    await t.pump();
    expect(adapter.requests, isEmpty,
        reason: 'selection alone must not submit');
    await t.ensureVisible(find.byKey(const Key('poll_vote_submit')));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pump(const Duration(milliseconds: 100));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pump(const Duration(milliseconds: 100));
    expect(adapter.requests.length, 1);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    response.complete(reply({
      'data': {...poll(vote: 'o3'), 'total_votes': 42}
    }));
    await t.pumpAndSettle();
    expect(find.text('42 votes'), findsOneWidget);
    expect(find.byKey(const Key('poll_voted_note')), findsOneWidget);
  });
  testWidgets('lost vote response reconciles detail before retry', (t) async {
    final adapter = Adapter((r) => r.method == 'POST'
        ? reply({
            'errors': {'message': 'Unavailable'}
          }, status: 503)
        : reply({'data': poll(vote: 'o2')}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll()));
    await t.tap(find.byKey(const Key('poll_option_1')));
    await t.pump();
    await t.ensureVisible(find.byKey(const Key('poll_vote_submit')));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pumpAndSettle();
    expect(adapter.requests.map((r) => r.method), ['POST', 'GET']);
    expect(find.byKey(const Key('poll_voted_note')), findsOneWidget);
    expect(find.byKey(const Key('poll_error')), findsNothing);
  });
  testWidgets('429 nested errors preserve options and throttle refresh',
      (t) async {
    final adapter = Adapter((r) => reply(
        {
          'errors': {
            'message': 'Generic',
            'details': {
              'detail': ['Wait before voting']
            }
          }
        },
        status: 429,
        headers: {
          'retry-after': ['120']
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll()));
    await t.tap(find.byKey(const Key('poll_option_0')));
    await t.pump();
    await t.ensureVisible(find.byKey(const Key('poll_vote_submit')));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pumpAndSettle();
    expect(find.text('Wait before voting'), findsOneWidget);
    await t.tap(find.byTooltip('Refresh poll'));
    await t.pumpAndSettle();
    expect(adapter.requests.length, 1);
  });
  testWidgets('expired polls cannot submit and refresh unlocks admin reset',
      (t) async {
    final adapter = Adapter((r) => reply({'data': poll()}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll(expired: true, vote: 'o1')));
    await t.tap(find.byKey(const Key('poll_option_0')));
    await t.pumpAndSettle();
    expect(adapter.requests, isEmpty);
    await t.tap(find.byTooltip('Refresh poll'));
    await t.pumpAndSettle();
    expect(find.text('Select an option, then tap Vote'), findsOneWidget);
  });
  testWidgets('location/account change removes personalized detail content',
      (t) async {
    await pump(t, Poll.fromJson(poll()));
    expect(find.text('Choose improvement'), findsOneWidget);
    app.userId = 'different-reader';
    app.togglePushNotifications(app.pushNotificationsEnabled);
    await t.pumpAndSettle();
    expect(find.text('Choose improvement'), findsNothing);
    expect(find.textContaining('This poll is unavailable'), findsOneWidget);
  });
  testWidgets('deadline disables options while card remains open', (t) async {
    final adapter = Adapter((r) => reply({'data': poll(expired: true)}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(
        t,
        Poll.fromJson({
          ...poll(),
          'ends_at':
              DateTime.now().add(const Duration(seconds: 2)).toIso8601String()
        }));
    await t.runAsync(() => Future<void>.delayed(const Duration(seconds: 3)));
    await t.pump(const Duration(seconds: 3));
    await t.tap(find.byKey(const Key('poll_option_0')));
    await t.pumpAndSettle();
    expect(adapter.requests.map((r) => r.method), ['GET']);
  });
  test('deduplicates overlapping pages preserving first occurrence order',
      () async {
    final adapter = Adapter((r) => reply({
          'data': r.uri.queryParameters['page'] == '2'
              ? [
                  {...poll(), 'id': 'p2'},
                  {...poll(), 'id': 'p3'}
                ]
              : [
                  poll(),
                  {...poll(), 'id': 'p2'}
                ],
          'meta': {
            'next': r.uri.queryParameters['page'] == '2'
                ? null
                : '/api/v1/polls/?page=2'
          }
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    expect((await ApiService.instance.getPolls()).map((p) => p.id),
        ['p1', 'p2', 'p3']);
  });
  test('legacy map keys and modern map-only percentages remain authoritative',
      () {
    final legacy = Poll.fromJson({
      'id': 'p',
      'option_a': 'A',
      'option_b': 'B',
      'vote_a_count': 1,
      'vote_b_count': 2,
      'total_votes': 3,
      'percentages': {'option_a': 33.3, 'option_b': 66.7}
    });
    expect(legacy.percentFor(0), closeTo(.333, .0001));
    final current = poll();
    for (final o in current['options'] as List) {
      (o as Map).remove('percentage');
    }
    current['percentages'] = {'o1': 33.3, 'o2': 33.3, 'o3': 33.4};
    expect(Poll.fromJson(current).percentFor(2), closeTo(.334, .0001));
  });
  test('phone clock cannot override unexpired server state', () {
    expect(Poll.fromJson({...poll(), 'ends_at': '2000-01-01T00:00:00Z'}).closed,
        isFalse);
  });
  testWidgets(
      'selection can change without POST; Vote stays disabled until selected',
      (t) async {
    final adapter = Adapter((r) => reply({'data': poll(vote: 'o2')}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll()));
    expect(
        t
            .widget<FilledButton>(find.byKey(const Key('poll_vote_submit')))
            .onPressed,
        isNull);
    await t.tap(find.byKey(const Key('poll_option_0')));
    await t.pump();
    await t.tap(find.byKey(const Key('poll_option_1')));
    await t.pump();
    expect(adapter.requests, isEmpty);
    await t.ensureVisible(find.byKey(const Key('poll_vote_submit')));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pumpAndSettle();
    expect(adapter.requests.single.data, {'option_id': 'o2'});
  });
  testWidgets(
      'ten long Telugu options and decimal zero results fit a small phone',
      (t) async {
    t.view.physicalSize = const Size(640, 1280);
    t.view.devicePixelRatio = 2;
    addTearDown(t.view.reset);
    final data = {
      ...poll(vote: 'long-9'),
      'total_votes': 0,
      'options': List.generate(
          10,
          (i) => {
                'id': 'long-$i',
                'label':
                    '$i ప్రజలకు అవసరమైన సౌకర్యాల అభివృద్ధికి ప్రాధాన్యత ఇవ్వాలి ప్రజలకు అవసరమైన సౌకర్యాల అభివృద్ధికి ప్రాధాన్యత ఇవ్వాలి',
                'sort_order': i,
                'vote_count': 0,
                'percentage': 0,
              })
    };
    await pump(t, Poll.fromJson(data));
    expect(find.byKey(const Key('poll_option_9')), findsOneWidget);
    await t.ensureVisible(find.byKey(const Key('poll_option_9')));
    await t.pumpAndSettle();
    expect(find.text('0.0%'), findsNWidgets(10));
    expect(t.takeException(), isNull);
  });
  testWidgets('renders supplied decimal percentages and per-option counts',
      (t) async {
    final data = poll(vote: 'o1');
    (data['options'] as List)[1]['percentage'] = 33.3;
    await pump(t, Poll.fromJson(data));
    expect(find.text('33.3%'), findsOneWidget);
    expect(find.byKey(const ValueKey('poll_count_Roads')), findsOneWidget);
    expect(find.text('10 votes'), findsOneWidget);
  });
  testWidgets('detail resume refresh observes an admin reset', (t) async {
    final adapter = Adapter((r) => reply({'data': poll()}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll(vote: 'o3')));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pumpAndSettle();
    expect(adapter.requests.map((r) => r.method), ['GET']);
    expect(find.byKey(const Key('poll_voted_note')), findsNothing);
    expect(find.byKey(const Key('poll_vote_submit')), findsOneWidget);
  });
  testWidgets('returning to detail reloads via registered route observer',
      (t) async {
    final adapter = Adapter((r) => reply({'data': poll()}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    final nav = GlobalKey<NavigatorState>();
    await t.pumpWidget(MaterialApp(
        navigatorKey: nav,
        navigatorObservers: [pollRouteObserver],
        home: Scaffold(
            body: SingleChildScrollView(
                child: PollCard(
                    poll: Poll.fromJson(poll(vote: 'o3')),
                    trackExposure: false)))));
    await t.pumpAndSettle();
    unawaited(nav.currentState!.push(MaterialPageRoute<void>(
        builder: (_) => const Scaffold(body: Text('Another page')))));
    await t.pumpAndSettle();
    nav.currentState!.pop();
    await t.pumpAndSettle();
    expect(adapter.requests.map((r) => r.method), ['GET']);
    expect(find.byKey(const Key('poll_vote_submit')), findsOneWidget);
  });
  testWidgets(
      'refresh reports full updated object to parent; 404 hides old content',
      (t) async {
    Poll? changed;
    var available = true;
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) => available
        ? reply({
            'data': {...poll(vote: 'o3'), 'total_votes': 51}
          })
        : reply({
            'errors': {'message': 'Poll not found.'}
          }, status: 404));
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: PollCard(
                    poll: Poll.fromJson(poll()),
                    trackExposure: false,
                    onChanged: (p) => changed = p)))));
    await t.pumpAndSettle();
    await t.tap(find.byTooltip('Refresh poll'));
    await t.pumpAndSettle();
    expect(changed?.totalVotes, 51);
    expect(changed?.selectedOptionId, 'o3');
    available = false;
    await t.tap(find.byTooltip('Refresh poll'));
    await t.pumpAndSettle();
    expect(find.text('Choose improvement'), findsNothing);
    expect(find.textContaining('This poll is unavailable'), findsOneWidget);
  });
  test('regional poll search carries the existing guest credential', () async {
    final adapter = Adapter((r) => reply({
          'data': {
            'results': [],
            'sections': {
              'polls': [poll()]
            }
          }
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await ApiService.instance.search('roads');
    expect(adapter.requests.single.headers['X-Installation-Secret'],
        'test-secret');
    expect(adapter.requests.single.headers['X-Device-ID'], 'test-device');
    expect(
        adapter.requests.single.queryParameters
            .containsKey('installation_secret'),
        isFalse);
  });
  testWidgets('search poll navigation fetches current eligible detail',
      (t) async {
    final adapter = Adapter((r) => reply({
          'data': {...poll(vote: 'o2'), 'total_votes': 99}
        }));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Builder(
                builder: (context) => TextButton(
                    onPressed: () => openSearchItem(context, 'polls', poll(),
                        onSearchTerm: (_) {}),
                    child: const Text('Open poll'))))));
    await t.tap(find.text('Open poll'));
    await t.pumpAndSettle();
    expect(adapter.requests.single.path, '/api/v1/polls/p1/');
    expect(find.byType(PollDetailScreen), findsOneWidget);
    expect(find.text('99 votes'), findsOneWidget);
  });
  testWidgets('stale search result cannot display unavailable regional poll',
      (t) async {
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) => reply({
          'errors': {'message': 'Poll not found.'}
        }, status: 404));
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: Builder(
                builder: (context) => TextButton(
                    onPressed: () => openSearchItem(context, 'polls', poll(),
                        onSearchTerm: (_) {}),
                    child: const Text('Open poll'))))));
    await t.tap(find.text('Open poll'));
    await t.pumpAndSettle();
    expect(find.byType(PollDetailScreen), findsNothing);
    expect(find.text('Choose improvement'), findsNothing);
    expect(find.textContaining('Refresh search'), findsOneWidget);
  });
  testWidgets('rejected stale option clears selection before deliberate retry',
      (t) async {
    final fresh = poll();
    (fresh['options'] as List)[1]['id'] = 'replacement-option';
    final adapter = Adapter((r) => r.method == 'POST'
        ? reply({
            'errors': {
              'message': 'An error occurred.',
              'details': {'option_id': 'Invalid poll option.'}
            }
          }, status: 400)
        : reply({'data': fresh}));
    ApiClient.instance.dio.httpClientAdapter = adapter;
    await pump(t, Poll.fromJson(poll()));
    await t.tap(find.byKey(const Key('poll_option_0')));
    await t.pump();
    await t.ensureVisible(find.byKey(const Key('poll_vote_submit')));
    await t.tap(find.byKey(const Key('poll_vote_submit')));
    await t.pumpAndSettle();
    expect(adapter.requests.map((r) => r.method), ['POST', 'GET']);
    expect(find.text('Invalid poll option.'), findsOneWidget);
    expect(
        t
            .widget<FilledButton>(find.byKey(const Key('poll_vote_submit')))
            .onPressed,
        isNull);
  });

  testWidgets('search clears old personalized polls when reader changes',
      (t) async {
    // Deliver search visibility callbacks before the test tears down the page.
    final visibility = VisibilityDetectorController.instance;
    final interval = visibility.updateInterval;
    visibility.updateInterval = Duration.zero;
    addTearDown(() => visibility.updateInterval = interval);
    final next = Completer<ResponseBody>();
    var searches = 0;
    Map<String, dynamic> payload(String title) => {
          'data': {
            'results': [],
            'universal_result_count': 1,
            'sections': {
              'polls': [
                {...poll(), 'question': title}
              ]
            }
          }
        };
    ApiClient.instance.dio.httpClientAdapter = Adapter((r) {
      if (r.uri.path == '/api/v1/search/') {
        searches++;
        if (searches == 1) {
          return reply(payload('Old regional poll'));
        }
        return next.future;
      }
      return reply({'data': []});
    });
    await t.pumpWidget(const MaterialApp(home: SearchScreen()));
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextField), 'roads');
    await t.testTextInput.receiveAction(TextInputAction.search);
    await t.pumpAndSettle();
    expect(find.text('Old regional poll'), findsOneWidget);
    app.userId = 'new-reader';
    app.togglePushNotifications(app.pushNotificationsEnabled);
    await t.pump(const Duration(milliseconds: 100));
    expect(find.text('Old regional poll'), findsNothing);
    next.complete(reply(payload('New regional poll')));
    await t.pumpAndSettle();
    expect(find.text('New regional poll'), findsOneWidget);
  });
}
