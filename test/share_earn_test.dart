import 'dart:async';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/features/growth/growth_api.dart';
import 'package:vaaradhi/features/growth/growth_screen.dart';
import 'package:vaaradhi/features/growth/referral.dart';
import 'package:vaaradhi/features/growth/reader_bar.dart';
import 'package:vaaradhi/models/redeem_request.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/core/ads/ad_presentation_ownership.dart';

const reader = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
const story = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';
const rid = 'cccccccc-cccc-cccc-cccc-cccccccccccc';
const tracked = 'https://vaaradhinews.com/ugc/$story/?ref=$rid';
const raw = 'utm_source=share&growth=A%252B%2BZ&submission_id=$story';

Json record(String state) => {
      'referral_id': rid,
      'submission_id': story,
      'state': state,
      'minimum_seconds': 15,
      'campaign_enabled': true,
      'expired': false,
      'mobile_verification_required': true,
      'mobile_verified': true,
      'expires_at':
          DateTime.now().toUtc().add(const Duration(days: 1)).toIso8601String()
    };

class Store extends PlayGrowth {
  Json memory = {};
  int reads = 0, issued = 0;
  @override
  Future<Json> read() async => Json.from(memory);
  @override
  Future<void> save(Json data) async {
    memory = Json.from(data);
  }

  @override
  Future<String> referrer() async {
    reads++;
    return raw;
  }

  @override
  Future<String> evidence(String hash) async {
    issued++;
    return 'test-proof-$issued';
  }
}

class Fake extends GrowthApi {
  Fake() : super(client: Dio());
  int statusCalls = 0;
  bool conflict = false;
  int minimum = 15;
  String? state;
  @override
  Future<Json> dashboard() async => {
        'campaign': {
          'month': '2026-12-01',
          'enabled': true,
          'tiers': [
            {'readers': 10, 'percent': 6},
            {'readers': 30, 'percent': 15}
          ],
          'minimum_seconds': 17,
          'delay_hours': 3,
          'reporter_cap': 60,
          'window_days': 8
        },
        'qualified_readers': 23,
        'in_review': 9,
        'credited_bonus_coins': 4
      };
  int installs = 0, opens = 0, events = 0;
  bool lost = false, unverified = false;
  String account = reader;
  Json? sent;
  @override
  Future<Json> me() async => {'id': account, 'mobile_verified': !unverified};
  @override
  Future<Json> status() async {
    statusCalls++;
    if (state == null) {
      throw const GrowthError('REFERRAL_NOT_FOUND', status: 404);
    }
    return record(state!)..['minimum_seconds'] = minimum;
  }

  @override
  Future<Json> install(Json data) async {
    installs++;
    if (conflict) throw const GrowthError('ALREADY_ATTRIBUTED', status: 400);
    sent = data;
    state = 'installed';
    if (lost) throw const GrowthError('NETWORK');
    return record(state!);
  }

  @override
  Future<Json> event(String referral, String id, {int? seconds}) async {
    if (seconds == null) {
      opens++;
      state = 'opened';
    } else {
      events++;
      state = 'review';
    }
    return record(state!);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  late Fake fake;
  late Store store;
  late Referral controller;
  late List<String> routes;
  setUp(() {
    app.isLoggedIn = true;
    store = Store();
    fake = Fake();
    routes = [];
    controller = Referral(
        play: store,
        api: () {
          if (fake.epoch != app.accountEpoch) {
            // Production creates a new authenticated API client after login.
            fake = Fake()..state = fake.state;
          }
          return fake;
        },
        navigate: routes.add);
  });
  tearDown(() {
    controller.dispose();
    app.isLoggedIn = false;
  });
  test('public link is never a signed token, decoded exactly once', () {
    expect(publicStory(Uri.parse(tracked)), story);
    expect(
        publicStory(Uri.parse(tracked.replaceFirst('https', 'http'))), isNull);
    expect(
        publicStory(Uri.parse(tracked.replaceFirst(
            'vaaradhinews.com', 'vaaradhinews.com.evil.org'))),
        isNull);
    expect(parseInstall('ref=$rid'), isEmpty);
    expect(parseInstall(raw), {'token': 'A%2B+Z', 'hint': story});
    expect(parseInstall('growth=%E0'), isEmpty);
    expect(requestHash(reader.toUpperCase(), story, 'A%2B+Z'),
        'dab02040ba7a856a63ebaff3bcd509cee213aa8058af6e68655d92cd28dcd88b');
  });
  test('only authenticated same-origin cursors for the same path', () {
    const base = 'https://api.vaaradhinews.com';
    const path = '/api/v1/rewards/growth/history/';
    expect(trustedPage(base, path, '?cursor=abc')!.query, 'cursor=abc');
    for (final bad in [
      'https://evil.org$path',
      'http://api.vaaradhinews.com$path',
      '/api/v1/auth/me/'
    ]) {
      expect(() => trustedPage(base, path, bad), throwsFormatException);
    }
  });
  test('share calls server each time, preserves ref, rejects wrong story',
      () async {
    final dio = Dio(BaseOptions(baseUrl: 'https://api.vaaradhinews.com'));
    final requests = <RequestOptions>[];
    dio.interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
      requests.add(o);
      h.resolve(Response(requestOptions: o, statusCode: 200, data: {
        'data': {
          'submission_id': story,
          'share_url': requests.length > 2
              ? tracked.replaceFirst(story, reader)
              : tracked
        }
      }));
    }));
    final api = GrowthApi(client: dio);
    expect(await api.share(story), tracked);
    expect(await api.share(story), tracked);
    expect(requests.first.path, '/api/v1/rewards/share-links/');
    expect(requests.first.data, {'submission_id': story});
    await expectLater(api.share(story), throwsA(isA<GrowthError>()));
  });
  test('claim state and original minimum govern eligibility', () {
    for (final state in ['pending', 'review', 'qualified', 'rejected']) {
      expect(ReaderClaim(reader, record(state), true).active, isFalse);
    }
    expect(ReaderClaim(reader, record('opened'), false).needsPhone, isTrue);
    expect(ReaderClaim(reader, record('opened'), true).minimum, 15);
    expect(
        ReaderClaim(
                reader, record('opened')..['campaign_enabled'] = false, true)
            .active,
        isFalse);
    expect(
        ReaderClaim(reader, record('installed')..['expired'] = true, true)
            .active,
        isFalse);
  });
  test('direct link wins for its session and does not block a later login',
      () async {
    SharedPreferences.setMockInitialValues({});
    controller.noteIncomingStory();
    controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(routes, isEmpty);
    expect(fake.installs, 1);
    addTearDown(() => app.authToken = null);
    await app.setAuthToken('test-only');
    await Future<void>.delayed(Duration.zero);
    expect(routes, [story]);
    expect(fake.installs, 0);
    expect(store.issued, 1);
  });
  test('already attributed rechecks status once without another install',
      () async {
    fake.conflict = true;
    controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(fake.statusCalls, 2);
    expect(fake.installs, 1);
    expect(store.memory.containsKey('token'), isFalse);
    expect(routes, [story]);
    expect(controller.claim, isNull);
  });
  test('stored other account is never replayed', () async {
    store.memory = {
      'captured': true,
      'owner': rid,
      'installation': story,
      'token': 'sensitive',
      'hint': story
    };
    controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(fake.installs, 0);
    expect(store.memory['installation'], story);
    expect(store.memory.containsKey('token'), isFalse);
  });
  test('lost response recovers, no duplicate install or wrong story open',
      () async {
    fake.lost = true;
    controller.start();
    await Future<void>.delayed(Duration.zero);
    expect(store.memory['token'], 'A%2B+Z');
    await controller.refresh();
    expect(fake.installs, 1);
    expect(store.issued, 1);
    expect(store.reads, 1);
    expect(fake.sent!['integrity_token'], 'test-proof-1');
    expect(store.memory.containsKey('token'), isFalse);
    expect(routes, [story]);
    expect(controller.claim!.id, rid);
    await controller.submit(reader, () => true);
    await controller.submit(story, () => false);
    expect(fake.opens, 0);
  });
  test('concurrent callbacks serialize and pending verification blocks events',
      () async {
    fake.unverified = true;
    controller.start();
    await controller.refresh();
    await Future<void>.delayed(Duration.zero);
    await Future.wait([
      controller.submit(story, () => true),
      controller.submit(story, () => true)
    ]);
    expect(fake.installs, 1);
    expect(fake.opens, 1);
    expect(controller.claim!.needsPhone, isTrue);
    expect(fake.events, 0);
  });
  testWidgets(
      'loaded matching route only, pause behind overlay, dialog and background',
      (t) async {
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    controller.start();
    await t.pumpAndSettle();
    expect(controller.claim?.story, story);
    expect(fake.opens, 0);
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ReaderBar(
                story: story,
                referral: controller,
                child: const Text('UGC')))));
    await t.pumpAndSettle();
    final route = ModalRoute.of(t.element(find.text('UGC')))!;
    expect(fake.opens, 1,
        reason:
            '${route.isCurrent} ${route.animation?.status} ${route.secondaryAnimation?.status} ${controller.busy} ${t.binding.lifecycleState}');
    expect(controller.watch.isRunning, isTrue);
    final ads = AdPresentationOwnership.instance;
    final lease = ads.reserveModal()!;
    expect(controller.watch.isRunning, isFalse);
    ads.releaseModal(lease);
    await t.pump();
    expect(controller.watch.isRunning, isTrue);
    final context = t.element(find.text('UGC'));
    unawaited(showDialog<void>(
        context: context,
        builder: (_) => const AlertDialog(title: Text('Overlay'))));
    await t.pumpAndSettle();
    expect(controller.watch.isRunning, isFalse);
    Navigator.of(context).pop();
    await t.pumpAndSettle();
    expect(controller.watch.isRunning, isTrue);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.pump();
    expect(controller.watch.isRunning, isFalse);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pumpAndSettle();
    expect(fake.events, 0);
    await t.pumpWidget(const SizedBox());
    expect(controller.watch.isRunning, isFalse);
  });
  test('engagement waits for the original minimum and stops at review',
      () async {
    fake.state = 'opened';
    fake.minimum = 1;
    controller.start();
    await Future<void>.delayed(Duration.zero);
    await controller.submit(story, () => true);
    expect(fake.events, 0);
    controller.watch.start();
    await Future<void>.delayed(const Duration(milliseconds: 1050));
    await Future.wait([
      controller.submit(story, () => true),
      controller.submit(story, () => true)
    ]);
    expect(fake.events, 1);
    expect(store.memory['claim']['state'], 'review');
    expect(controller.claim, isNull);
    expect(controller.watch.isRunning, isFalse);
  });
  testWidgets('dashboard uses current milestones at narrow width', (t) async {
    final lang = app.language;
    app.language = 'English';
    addTearDown(() {
      app.language = lang;
    });
    t.view.physicalSize = const Size(320, 800);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(MaterialApp(home: GrowthScreen(client: fake)));
    await t.pumpAndSettle();
    expect(find.text('7 more qualified readers to reach 15%'), findsOneWidget);
    expect(find.text('23'), findsOneWidget);
    expect(find.text('In review'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
  test('tier order and incremental wallet credit are backend values', () {
    expect(
        tiers({
          'tiers': [
            {'readers': 80},
            {'readers': 30}
          ]
        }).first['readers'],
        30);
    final tx = RewardTransaction.fromJson({
      'transaction_type': 'EARN_REPORTER_GROWTH_BONUS',
      'coins': 7,
      'value_rupees': '35.00',
      'metadata': {'month': '2027-01-01', 'percent': 20}
    });
    expect(tx.isGrowthBonus, isTrue);
    expect(tx.recordedValue, '35.00');
    expect(tx.growthPercent, '20');
  });
}
