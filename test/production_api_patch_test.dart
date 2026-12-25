import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/services/analytics_queue.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'production_reliability_test.dart' show ReleaseMockAdapter;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  final api = ApiService.instance;
  final dio = ApiClient.instance.dio;
  const row = '11111111-1111-4111-8111-111111111111';
  const parent = '22222222-2222-4222-8222-222222222222';
  const queue = 'analytics_event_queue_v1';
  const json = ReleaseMockAdapter.jsonResponse;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    app
      ..isLoggedIn = true
      ..authToken = 'old'
      ..refreshToken = 'refresh'
      ..sessionId = row
      ..deviceId = 'installation'
      ..notifications = []
      ..pushNotificationsEnabled = true
      ..installationSecret = null;
  });
  test('bulk event names exactly match production handover', () {
    expect(
        AnalyticsQueue.supportedEventTypes,
        unorderedEquals([
          'article_impression',
          'article_open',
          'scroll_depth',
          'read_completion',
          'bookmark',
          'share',
          'reaction',
          'comment_created',
          'comment_published',
          'comment_deleted',
          'comment_reported',
          'comment_reply_created',
          'notification_delivered',
          'notification_opened',
          'notification_dismissed',
          'search_query',
          'feed_refresh',
          'recommendation_impression',
          'recommendation_click',
          'recommendation_dwell',
          'ad_impression',
          'ad_viewability',
          'ad_click',
          'ad_dismiss',
          'ad_skip',
          'ad_hide',
          'video_start',
          'video_progress',
          'video_complete'
        ]));
  });
  test('Retry-After survives an immediate second flush', () async {
    var calls = 0;
    final isolated = Dio(BaseOptions(baseUrl: 'https://test.invalid'))
      ..httpClientAdapter = ReleaseMockAdapter((r) async {
        calls++;
        return ResponseBody.fromString('', 429, headers: {
          'retry-after': ['90']
        });
      });
    final q = AnalyticsQueue.forTesting(isolated);
    await q.track('feed_refresh');
    await q.flush();
    await q.flush();
    expect(calls, 1);
    expect(q.pending, hasLength(1));
  });
  for (final bad in [false, true]) {
    test('50 offline events, five invalid indexes = $bad', () async {
      SharedPreferences.setMockInitialValues({
        queue: jsonEncode(List.generate(
            50,
            (i) => {
                  'event_type': 'feed_refresh',
                  'scroll_depth': 135,
                  'dwell_seconds': -10,
                  'category_id': ''
                }))
      });
      final batches = <List>[];
      dio.httpClientAdapter = ReleaseMockAdapter((r) async {
        final events = r.data['events'] as List;
        batches.add(events);
        if (bad && batches.length == 1) {
          return json({
            'errors': {
              'details': {
                'error_code': 'INVALID_ANALYTICS_BATCH',
                'invalid_indexes': [0, 7, 31, 37, 49]
              }
            }
          }, 400);
        }
        return json({
          'data': {'status': 'accepted', 'accepted_count': events.length}
        }, 202);
      });
      final q = AnalyticsQueue.forTesting(dio);
      await Future.wait([q.flush(), q.flush()]);
      expect(batches.map((b) => b.length), bad ? [50, 45] : [50]);
      final first = batches.first;
      expect(first.map((e) => e['event_id']).toSet(), hasLength(50));
      expect(first.first['scroll_depth'], 100);
      expect(first.first['dwell_seconds'], 0);
      expect(first.first.containsKey('category_id'), false);
      if (bad) {
        final prefs = await SharedPreferences.getInstance();
        expect(jsonDecode(prefs.getString(AnalyticsQueue.quarantineKey)!),
            hasLength(5));
        expect(batches.last.map((e) => e['event_id']), [
          for (int i = 0; i < 50; i++)
            if (![0, 7, 31, 37, 49].contains(i)) first[i]['event_id']
        ]);
      }
      expect(q.pending, isEmpty);
    });
  }
  test(
      'legacy queue isolates unknown names, deduplicates, keeps IDs across restart',
      () async {
    SharedPreferences.setMockInitialValues({
      queue: jsonEncode([
        {'event_type': 'obsolete_test'},
        {'event_type': 'feed_refresh', 'event_id': row},
        {'event_type': 'feed_refresh', 'event_id': row},
        {'event_type': 'search_query'},
        {
          'event_type': 'article_open',
          'article_id': row,
          'submission_id': parent
        }
      ])
    });
    final attempts = <List>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      attempts.add(r.data['events']);
      return json({}, attempts.length == 1 ? 503 : 202);
    });
    await AnalyticsQueue.forTesting(dio).flush();
    await AnalyticsQueue.forTesting(dio).flush();
    expect(attempts.first, hasLength(2));
    expect(attempts.last, attempts.first);
    expect(
        (await SharedPreferences.getInstance())
            .getString(AnalyticsQueue.quarantineKey),
        contains('obsolete_test'));
  });
  test('concurrent expiry refreshes once and queues new requests', () async {
    var refresh = 0;
    final started = Completer<void>(), finish = Completer<void>();
    final auth = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.path.contains('token/refresh')) {
        refresh++;
        expect(r.data['refresh'], 'refresh');
        expect(r.data['device_id'], 'installation');
        expect(r.data['notification_integration_version'], 2);
        started.complete();
        await finish.future;
        return json({
          'data': {'access': 'new', 'refresh': 'rotated'}
        }, 200);
      }
      auth.add(r.headers['Authorization']);
      return json({}, auth.last == 'Bearer new' ? 200 : 401);
    });
    final calls = [
      dio.get('/api/v1/auth/me/'),
      dio.get('/api/v1/notifications/inbox/')
    ];
    await started.future;
    calls.add(dio.get('/api/v1/ads/'));
    await Future<void>.delayed(Duration.zero);
    finish.complete();
    await Future.wait(calls);
    expect(refresh, 1);
    expect(auth.where((s) => s == 'Bearer new'), hasLength(3));
    expect(app.refreshToken, 'rotated');
    expect(await const FlutterSecureStorage().read(key: 'refreshToken'),
        'rotated');
  });
  for (final code in [401, 503, 200]) {
    test('refresh $code with repeated API 401, bounded retry', () async {
      var refresh = 0, calls = 0;
      dio.httpClientAdapter = ReleaseMockAdapter((r) async {
        if (r.path.contains('token/refresh')) {
          refresh++;
          return json({
            'data': {'access': 'other'}
          }, code);
        }
        calls++;
        return json({
          'errors': {
            'details': {'error_code': 'AUTH_EXPIRED'}
          }
        }, 401);
      });
      await expectLater(
          dio.get('/api/v1/auth/me/'), throwsA(isA<DioException>()));
      expect(app.isLoggedIn, code != 401);
      expect(refresh, 1);
      expect(calls, code == 200 ? 2 : 1);
    });
  }
  test('guests skip protected APIs and ads omit stale tokens', () async {
    app.isLoggedIn = false;
    final paths = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      paths.add(r.path);
      expect(r.headers.containsKey('Authorization'), false);
      return json({}, 200);
    });
    await api.handoffDeviceToken(fcmToken: 'guest');
    await api.getNotifications();
    await api.markNotificationRead(row);
    await expectLater(
        dio.get('/api/v1/auth/me/'), throwsA(isA<DioException>()));
    await dio.get('/api/v1/ads/');
    expect(paths, ['/api/v1/ads/']);
  });
  test('a network error refreshing the JWT preserves the session', () async {
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.path.contains('token/refresh')) {
        throw DioException(
            requestOptions: r, type: DioExceptionType.connectionError);
      }
      return json({'detail': 'Token is expired'}, 401);
    });
    await expectLater(
        dio.get('/api/v1/auth/me/'), throwsA(isA<DioException>()));
    expect(app.hasAccess, true);
    expect(app.refreshToken, 'refresh');
  });
  test(
      'registration conflict rotates FCM without changing installation identity',
      () async {
    app.isLoggedIn = false;
    ApiService.fcmTokenRefresher = () async => 'renewed';
    addTearDown(() => ApiService.fcmTokenRefresher = null);
    final tokens = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      tokens.add(r.data['fcm_token']);
      expect(r.data['device_id'], 'installation');
      if (tokens.length == 1) {
        return json({
          'errors': {
            'details': {'error_code': 'DEVICE_TOKEN_CONFLICT'}
          }
        }, 403);
      }
      return json({
        'data': {'installation_secret': 'saved'}
      }, 201);
    });
    await api.updateFcmToken('conflict');
    expect(tokens, ['conflict', 'renewed']);
    expect(await app.storedCredential(), 'saved');
    expect(app.deviceId, 'installation');
  });
  test('guest registration, handoff and rotated token', () async {
    app.isLoggedIn = false;
    final sent = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      sent.add(r.data['fcm_token']);
      if (r.path.endsWith('guest-device/')) {
        expect(r.headers['Authorization'], isNull);
        return json({
          'data': {'installation_secret': 'credential'}
        }, 201);
      }
      expect(r.headers['Authorization'], 'Bearer old');
      expect(r.data['session_id'], row);
      expect(r.data['installation_secret'], 'credential');
      return json({'data': {}}, 200);
    });
    await Future.wait(
        [api.updateFcmToken('token1'), api.updateFcmToken('token1')]);
    app.isLoggedIn = true;
    await api.updateFcmToken('token1');
    await api.updateFcmToken('token1');
    await api.updateFcmToken('token2');
    expect(sent, ['token1', 'token1', 'token2']);
  });
  test('push ID resolves via inbox and only row id is posted once even on 404',
      () async {
    final sent = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.method == 'GET') {
        return json({
          'data': [
            {'notification_id': parent},
            {
              'id': row,
              'notification_id': parent,
              'title': 'News',
              'body': 'article'
            }
          ]
        }, 200);
      }
      sent.add(r.path);
      expect(r.data, isEmpty);
      return json({}, 404);
    });
    app.markNotificationReadByNotificationId(parent);
    app.markNotificationReadByNotificationId(parent);
    await app.fetchNotifications();
    await Future<void>.delayed(const Duration(milliseconds: 20));
    expect(sent, ['/api/v1/notifications/inbox/$row/read/']);
    expect(app.notifications.single.isRead, true);
  });
}
