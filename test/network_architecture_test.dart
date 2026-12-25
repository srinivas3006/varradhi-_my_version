import 'dart:async' hide TimeoutException;
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/errors/app_exception.dart';
import 'package:vaaradhi/core/network/api_response.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/repositories/news_article_repository.dart';
import 'package:vaaradhi/state/app_state.dart';

/// Lightweight mock adapter for Dio without third-party dependencies.
class TestMockAdapter implements HttpClientAdapter {
  final Future<ResponseBody> Function(RequestOptions options) handler;

  TestMockAdapter(this.handler);

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) {
    return handler(options);
  }

  @override
  void close({bool force = false}) {}

  static ResponseBody jsonResponse(dynamic body, int statusCode) {
    return ResponseBody.fromString(
      jsonEncode(body),
      statusCode,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  const MethodChannel secureStorageChannel =
      MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  final Map<String, String> mockSecureStorage = {};

  setUpAll(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(secureStorageChannel,
            (MethodCall methodCall) async {
      if (methodCall.method == 'read') {
        return mockSecureStorage[methodCall.arguments?['key']];
      } else if (methodCall.method == 'write') {
        final key = methodCall.arguments?['key'] as String?;
        final value = methodCall.arguments?['value'] as String?;
        if (key != null && value != null) {
          mockSecureStorage[key] = value;
        }
        return null;
      } else if (methodCall.method == 'delete') {
        mockSecureStorage.remove(methodCall.arguments?['key']);
        return null;
      } else if (methodCall.method == 'deleteAll') {
        mockSecureStorage.clear();
        return null;
      } else if (methodCall.method == 'containsKey') {
        return mockSecureStorage.containsKey(methodCall.arguments?['key']);
      }
      return null;
    });
  });

  setUp(() async {
    mockSecureStorage.clear();
    SharedPreferences.setMockInitialValues({});
    await AppState.instance.init();
  });

  group('1. API Response Parsing', () {
    test('parses successful list with cursor', () {
      final json = {
        'data': [
          {'id': '1', 'title': 'Item 1'},
          {'id': '2', 'title': 'Item 2'},
        ],
        'meta': {'next': 'https://api.varadhi.com/feed/?cursor=next_token_123'},
        'errors': null,
      };

      final response = ApiResponse<List<String>>.fromJson(
        json,
        (data) =>
            (data as List).map((e) => (e as Map)['title'].toString()).toList(),
      );

      expect(response.isSuccess, isTrue);
      expect(response.hasErrors, isFalse);
      expect(response.data?.length, 2);
      expect(response.data?.first, 'Item 1');
      expect(response.nextCursor, 'next_token_123');
    });

    test('parses successful object data', () {
      final json = {
        'data': {'id': '42', 'name': 'Telangana News'},
        'meta': null,
        'errors': null,
      };

      final response = ApiResponse<Map<String, dynamic>>.fromJson(
        json,
        (data) => data as Map<String, dynamic>,
      );

      expect(response.isSuccess, isTrue);
      expect(response.data?['name'], 'Telangana News');
    });

    test('parses empty data list safely', () {
      final json = {
        'data': [],
        'meta': {'count': 0},
        'errors': null,
      };

      final response = ApiResponse<List<dynamic>>.fromJson(
        json,
        (data) => data as List<dynamic>,
      );

      expect(response.isSuccess, isTrue);
      expect(response.data, isEmpty);
    });

    test('parses null data safely', () {
      final json = {
        'data': null,
        'meta': null,
        'errors': null,
      };

      final response = ApiResponse<String>.fromJson(
        json,
        (data) => data.toString(),
      );

      expect(response.data, isNull);
      expect(response.isSuccess, isFalse);
      expect(response.hasErrors, isFalse);
    });

    test('parses error object safely without throwing cast exception', () {
      final json = {
        'data': null,
        'meta': {},
        'errors': {
          'code': 400,
          'message': 'Invalid category requested',
          'details': {'category': 'Not recognized'},
        },
      };

      final response = ApiResponse<dynamic>.fromJson(
        json,
        (data) => data,
      );

      expect(response.isSuccess, isFalse);
      expect(response.hasErrors, isTrue);
      expect(response.errorMessage, 'Invalid category requested');
    });

    test('parses malformed errors field (string or list) safely', () {
      final jsonListError = {
        'data': null,
        'errors': ['First error message', 'Second error message'],
      };

      final response1 = ApiResponse<dynamic>.fromJson(jsonListError, (d) => d);
      expect(response1.hasErrors, isTrue);
      expect(response1.errorMessage, 'First error message');

      final jsonStrError = {
        'data': null,
        'errors': 'Simple string error',
      };
      final response2 = ApiResponse<dynamic>.fromJson(jsonStrError, (d) => d);
      expect(response2.errorMessage, 'Simple string error');
    });
  });

  group('2. Network Error Mapping', () {
    late ApiClient client;

    setUp(() {
      client = ApiClient();
    });

    test('maps connection timeout to TimeoutException', () async {
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.connectionTimeout,
        );
      });

      await expectLater(
        client.get('/test-timeout'),
        throwsA(isA<TimeoutException>()),
      );
    });

    test('maps connection error to NetworkException', () async {
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.connectionError,
        );
      });

      await expectLater(
        client.get('/test-network-error'),
        throwsA(isA<NetworkException>()),
      );
    });

    test('maps 401 without refresh to UnauthorizedException', () async {
      // Clear tokens
      AppState.instance.authToken = null;
      AppState.instance.refreshToken = null;

      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        return TestMockAdapter.jsonResponse({
          'data': null,
          'errors': {'code': 401, 'message': 'Token expired'},
        }, 401);
      });

      await expectLater(
        client.get('/test-401'),
        throwsA(isA<UnauthorizedException>()),
      );
    });

    test('maps 403 to ForbiddenException', () async {
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        return TestMockAdapter.jsonResponse({
          'data': null,
          'errors': {'code': 403, 'message': 'Access denied'},
        }, 403);
      });

      await expectLater(
        client.get('/test-403'),
        throwsA(isA<ForbiddenException>()),
      );
    });

    test('maps 404 to NotFoundException', () async {
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        return TestMockAdapter.jsonResponse({
          'data': null,
          'errors': {'code': 404, 'message': 'Article not found'},
        }, 404);
      });

      await expectLater(
        client.get('/test-404'),
        throwsA(isA<NotFoundException>()),
      );
    });

    test('maps 500 to ServerException', () async {
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        return TestMockAdapter.jsonResponse({
          'data': null,
          'errors': {'code': 500, 'message': 'Internal Server Error'},
        }, 500);
      });

      await expectLater(
        client.get('/test-500'),
        throwsA(isA<ServerException>()),
      );
    });
  });

  group('3. Authentication & Refresh Flow', () {
    late ApiClient client;

    setUp(() {
      client = ApiClient();
    });

    test('guest drops stale tokens and never sends protected requests',
        () async {
      AppState.instance
        ..isLoggedIn = false
        ..authToken = 'stale';
      final sent = <String>[];
      client.dio.httpClientAdapter = TestMockAdapter((o) async {
        expect(o.headers['Authorization'], isNull);
        sent.add(o.path);
        return TestMockAdapter.jsonResponse({}, 200);
      });
      for (final path in [
        '/api/v1/auth/me/',
        '/api/v1/notifications/inbox/',
        '/api/v1/notifications/device-token/'
      ]) {
        await expectLater(client.dio.get(path), throwsA(isA<DioException>()));
      }
      await client.dio.get('/api/v1/ads/');
      expect(sent, ['/api/v1/ads/']);
    });

    test('parallel 401s rotate once and each replay stops at a second 401',
        () async {
      AppState.instance
        ..isLoggedIn = true
        ..authToken = 'expired'
        ..refreshToken = 'refresh';
      var refreshes = 0;
      var calls = 0;
      client.dio.httpClientAdapter = TestMockAdapter((o) async {
        if (o.path.endsWith('/refresh/')) {
          refreshes++;
          await Future<void>.delayed(const Duration(milliseconds: 10));
          return TestMockAdapter.jsonResponse({
            'data': {'access': 'new', 'refresh': 'rotated'}
          }, 200);
        }
        calls++;
        return TestMockAdapter.jsonResponse({
          'errors': {
            'details': {'error_code': 'AUTH_EXPIRED'}
          }
        }, 401);
      });
      await Future.wait([
        for (var i = 0; i < 5; i++)
          expectLater(client.dio.get('/test/$i'), throwsA(isA<DioException>()))
      ]);
      expect(refreshes, 1);
      expect(calls, 10);
    });

    test('expired JWT refreshes before the first protected call', () async {
      final expired = base64Url.encode(utf8.encode('{"exp":100}'));
      AppState.instance
        ..isLoggedIn = true
        ..authToken = 'jwt.$expired.sig'
        ..refreshToken = 'stored';
      final calls = <RequestOptions>[];
      client.dio.httpClientAdapter = TestMockAdapter((o) async {
        calls.add(o);
        return TestMockAdapter.jsonResponse({
          'data': {'access': 'rotated-access'}
        }, 200);
      });
      await client.dio.get('/api/v1/auth/me/');
      expect(calls.map((o) => o.path),
          ['/api/v1/auth/token/refresh/', '/api/v1/auth/me/']);
      expect(calls.last.headers['Authorization'], 'Bearer rotated-access');
    });

    test('Retry-After blocks repeated transport sends', () async {
      var sent = 0;
      client.dio.httpClientAdapter = TestMockAdapter((o) async {
        sent++;
        return ResponseBody.fromString('{}', 429, headers: {
          'retry-after': ['60']
        });
      });
      for (var i = 0; i < 2; i++) {
        await expectLater(
            client.dio.get('/limited'),
            throwsA(isA<DioException>()
                .having((e) => e.response?.statusCode, 'status', 429)));
      }
      expect(sent, 1);
    });

    test('logout cancels an active refresh and ignores its late response',
        () async {
      final app = AppState.instance
        ..isLoggedIn = true
        ..authToken = 'expired'
        ..refreshToken = 'old';
      final started = Completer<void>();
      final release = Completer<void>();
      client.dio.httpClientAdapter = TestMockAdapter((o) async {
        if (o.path.endsWith('/refresh/')) {
          started.complete();
          await release.future;
          return TestMockAdapter.jsonResponse({
            'data': {'access': 'stale', 'refresh': 'stale'}
          }, 200);
        }
        return TestMockAdapter.jsonResponse(
            {}, o.path.endsWith('/logout/') ? 200 : 401);
      });
      final call = expectLater(
          client.dio.get('/old-session'), throwsA(isA<DioException>()));
      await started.future;
      await app.logout();
      release.complete();
      await call;
      expect(app.authToken, isNull);
      expect(app.refreshToken, isNull);
    });

    test('a delayed refresh rejection cannot sign out a restored login',
        () async {
      final app = AppState.instance
        ..isLoggedIn = true
        ..authToken = 'first-access'
        ..refreshToken = 'stored-refresh';
      final started = Completer<void>();
      final release = Completer<void>();
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        if (options.path.endsWith('/refresh/')) {
          started.complete();
          await release.future;
        }
        return TestMockAdapter.jsonResponse({}, 401);
      });
      final call = expectLater(
          client.dio.get('/old-session'), throwsA(isA<DioException>()));
      await started.future;
      app.authEpoch++;
      app.authToken = 'restored-access';
      release.complete();
      await call;
      expect(app.isLoggedIn, isTrue);
      expect(app.authToken, 'restored-access');
    });

    test('attaches Bearer token and X-Device-ID on requests', () async {
      AppState.instance
        ..isLoggedIn = true
        ..authToken = 'valid_access_token_123';
      AppState.instance.deviceId = 'device_xyz_789';

      String? sentAuth;
      String? sentDevice;

      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        sentAuth = options.headers['Authorization']?.toString();
        sentDevice = options.headers['X-Device-ID']?.toString();
        return TestMockAdapter.jsonResponse({'data': 'ok'}, 200);
      });

      await client.get('/test-auth-headers');

      expect(sentAuth, 'Bearer valid_access_token_123');
      expect(sentDevice, 'device_xyz_789');
    });

    test('refreshes token on 401 and retries original request', () async {
      AppState.instance
        ..isLoggedIn = true
        ..authToken = 'expired_token';
      AppState.instance.refreshToken = 'valid_refresh_token';

      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        if (options.path.contains('/auth/token/refresh/')) {
          return TestMockAdapter.jsonResponse({
            'data': {
              'access': 'newly_minted_access_token',
              'refresh': 'new_refresh_token',
            }
          }, 200);
        }

        if (options.headers['Authorization'] ==
            'Bearer newly_minted_access_token') {
          return TestMockAdapter.jsonResponse(
              {'data': 'success_after_refresh'}, 200);
        }

        // Return 401 for old token
        return TestMockAdapter.jsonResponse({
          'errors': {'code': 401, 'message': 'Expired'}
        }, 401);
      });

      final response = await client.get('/protected-resource');
      expect(response.data['data'], 'success_after_refresh');
      expect(AppState.instance.authToken, 'newly_minted_access_token');
    });

    test('clears auth on failed refresh without navigation loop', () async {
      AppState.instance
        ..isLoggedIn = true
        ..authToken = 'expired_token';
      AppState.instance.refreshToken = 'invalid_refresh_token';

      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        if (options.path.contains('/auth/token/refresh/')) {
          return TestMockAdapter.jsonResponse({
            'errors': {'code': 400, 'message': 'Invalid refresh token'}
          }, 400);
        }
        return TestMockAdapter.jsonResponse({
          'errors': {'code': 401, 'message': 'Unauthorized'}
        }, 401);
      });

      await expectLater(
        client.get('/protected-resource-fail'),
        throwsA(isA<UnauthorizedException>()),
      );

      expect(AppState.instance.isLoggedIn, isFalse);
      expect(AppState.instance.authToken, isNull);
    });

    test('deduplicates concurrent in-flight GET requests', () async {
      int serverCalls = 0;
      final completer = Completer<ResponseBody>();

      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        serverCalls++;
        return completer.future;
      });

      // Fire two identical GET requests concurrently
      final f1 =
          client.get('/dedup-endpoint', queryParameters: {'tag': 'news'});
      final f2 =
          client.get('/dedup-endpoint', queryParameters: {'tag': 'news'});

      completer.complete(
          TestMockAdapter.jsonResponse({'data': 'dedup_result'}, 200));

      final r1 = await f1;
      final r2 = await f2;

      expect(
          serverCalls, 1); // Verified only one request dispatched to network!
      expect(r1.data['data'], 'dedup_result');
      expect(r2.data['data'], 'dedup_result');
    });

    test('a gateway failure refreshing auth preserves the session', () async {
      final app = AppState.instance;
      app
        ..isLoggedIn = true
        ..authToken = 'old-access'
        ..refreshToken = 'old-refresh';
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        final refresh = options.path == '/api/v1/auth/token/refresh/';
        return TestMockAdapter.jsonResponse({}, refresh ? 502 : 401);
      });

      await expectLater(client.get('/protected-failure'),
          throwsA(isA<UnauthorizedException>()));
      expect(app.isLoggedIn, isTrue);
      expect(app.refreshToken, 'old-refresh');
    });

    test('auth refresh does not replay a submission POST', () async {
      final app = AppState.instance;
      app
        ..isLoggedIn = true
        ..authToken = 'old-access'
        ..refreshToken = 'old-refresh';
      var submissions = 0;
      client.dio.httpClientAdapter = TestMockAdapter((options) async {
        if (options.path == '/api/v1/auth/token/refresh/') {
          return TestMockAdapter.jsonResponse({
            'data': {'access': 'fresh-access', 'refresh': 'fresh-refresh'},
          }, 200);
        }
        submissions++;
        return TestMockAdapter.jsonResponse({}, 401);
      });

      await expectLater(client.post('/api/v1/ugc/submit/', data: {}),
          throwsA(isA<UnauthorizedException>()));
      expect(submissions, 1);
      expect(app.authToken, 'fresh-access');
    });
  });

  group('4. Repository (NewsArticleRepository)', () {
    setUp(() {
      NewsArticleRepository.instance.clearCache();
    });

    test('remote success populates repository cache', () async {
      ApiClient.instance.dio.httpClientAdapter =
          TestMockAdapter((options) async {
        return TestMockAdapter.jsonResponse({
          'data': {
            'id': 'art-1',
            'title': 'Telangana Tech Summit',
            'slug': 'telangana-tech-summit',
            'content': '<p>Full rich-text body</p>',
            'summary': 'Short summary',
            'category': 'Tech',
            'published_at': '2026-09-10T12:00:00Z',
          }
        }, 200);
      });

      final article = await NewsArticleRepository.instance
          .getDetail('telangana-tech-summit');
      expect(article.slug, 'telangana-tech-summit');
      expect(article.title, 'Telangana Tech Summit');

      // Subsequent call should hit cache without network
      int networkHits = 0;
      ApiClient.instance.dio.httpClientAdapter =
          TestMockAdapter((options) async {
        networkHits++;
        throw DioException(
            requestOptions: options, type: DioExceptionType.badResponse);
      });

      final cached = await NewsArticleRepository.instance
          .getDetail('telangana-tech-summit');
      expect(cached.title, 'Telangana Tech Summit');
      expect(networkHits, 0); // Cache hit!
    });
  });
}
