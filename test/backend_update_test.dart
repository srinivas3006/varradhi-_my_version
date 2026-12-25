import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/controllers/ugc_phone_verification_controller.dart';
import 'package:vaaradhi/core/errors/ugc_error.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/services/analytics_queue.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'production_reliability_test.dart' show ReleaseMockAdapter;
import 'ugc_phone_verification_test.dart' show FakeGateway, FakeApi;

DioException failure(String code, String message, int status) {
  final req = RequestOptions(path: '/api/v1/ugc/send-otp/');
  return DioException(
      requestOptions: req,
      type: DioExceptionType.badResponse,
      response: Response(
          requestOptions: req,
          statusCode: status,
          headers: Headers.fromMap({
            'Retry-After': ['72']
          }),
          data: {
            'errors': {
              'message': message,
              'details': {'error_code': code}
            }
          }));
}

class Limited extends FakeApi {
  int calls = 0;
  @override
  Future<bool> sendOtp(String mobile) async {
    calls++;
    throw failure('OTP_RATE_LIMITED', 'Wait', 429);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final app = AppState.instance;
  final dio = ApiClient.instance.dio;
  final api = ApiService.instance;
  const reply = ReleaseMockAdapter.jsonResponse;
  const session = '11111111-2222-4333-8444-555555555555';
  const prefsKey = 'analytics_event_queue_v1';
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    SharedPreferences.setMockInitialValues({});
    api.stopRegistration();
    app
      ..deviceId = 'phone'
      ..authToken = 'a'
      ..refreshToken = 'ra'
      ..isLoggedIn = true
      ..sessionId = session
      ..installationSecret = 'install'
      ..pushNotificationsEnabled = false
      ..ugcMobileVerified = false
      ..fcmToken = null;
  });
  for (final guest in [true, false]) {
    test('partial acceptance never replays committed rows, guest=$guest',
        () async {
      app.isLoggedIn = !guest;
      SharedPreferences.setMockInitialValues({
        prefsKey:
            jsonEncode(List.generate(55, (i) => {'event_type': 'search_query'}))
      });
      final rows = <List>[];
      dio.httpClientAdapter = ReleaseMockAdapter((r) async {
        expect(r.data['allow_partial'], true);
        expect(r.headers['Authorization'], guest ? null : 'Bearer a');
        final batch = r.data['events'] as List;
        rows.add(batch);
        expect(batch.first['session_id'], guest ? 'phone' : session);
        if (rows.length == 1) {
          return reply({
            'data': {
              'status': 'partially_accepted',
              'accepted_count': 48,
              'rejected_count': 2,
              'invalid_indexes': [0, 49]
            }
          }, 202);
        }
        return reply({
          'data': {
            'status': 'accepted',
            'accepted_count': 5,
            'rejected_count': 0,
            'invalid_indexes': []
          }
        }, 202);
      });
      await AnalyticsQueue.forTesting(dio).flush();
      await AnalyticsQueue.forTesting(dio).flush();
      expect(rows.map((b) => b.length), [50, 5]);
      final prefs = await SharedPreferences.getInstance();
      final held =
          jsonDecode(prefs.getString(AnalyticsQueue.quarantineKey)!) as List;
      expect(held.map((r) => r['event']['event_id']),
          [rows.first.first['event_id'], rows.first.last['event_id']]);
      expect(prefs.getString(prefsKey), '[]');
    });
  }
  test('logout captures credentials, revokes once and keeps installation',
      () async {
    final sent = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      sent.add(r.path);
      expect(app.authToken, 'a');
      expect(r.headers['Authorization'], 'Bearer a');
      expect(r.data, {'refresh': 'ra', 'logout_all_devices': false});
      return reply({}, 200);
    });
    await Future.wait([app.logout(), app.logout()]);
    expect(sent, ['/api/v1/auth/logout/']);
    expect(app.authToken, isNull);
    expect(app.sessionId, isNull);
    expect(app.installationSecret, 'install');
    await app.setAuthToken('b', refresh: 'rb');
    app.pushNotificationsEnabled = true;
    await api.handoffDeviceToken(sessionId: session, fcmToken: 'current');
    expect(sent, hasLength(1));
    expect(app.sessionId, isNull);
  });
  test('failed logout is revoked using its own pair after connectivity returns',
      () async {
    var calls = 0;
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      calls++;
      expect(r.data['logout_all_devices'], true);
      expect(r.headers['Authorization'], 'Bearer a');
      return reply({}, calls == 1 ? 503 : 200);
    });
    await app.logoutAllDevices();
    expect(app.isLoggedIn, false);
    const storage = FlutterSecureStorage();
    expect(await storage.read(key: 'pending_logout_v1'), isNotNull);
    await app.retryRevocations();
    expect(calls, 2);
    expect(await storage.read(key: 'pending_logout_v1'), isNull);
  });
  test('logout cancels in-flight refresh without reviving previous user',
      () async {
    final started = Completer<void>();
    final release = Completer<void>();
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.path.endsWith('/auth/logout/')) return reply({}, 200);
      if (r.path.endsWith('/token/refresh/')) {
        started.complete();
        await release.future;
        return reply({
          'data': {'access': 'old-user', 'refresh': 'old-refresh'}
        }, 200);
      }
      return reply({}, 401);
    });
    final call =
        expectLater(dio.get('/api/v1/auth/me/'), throwsA(isA<DioException>()));
    await started.future;
    await app.logout();
    await app.setAuthToken('new-user', refresh: 'new-refresh');
    release.complete();
    await call;
    expect(app.authToken, 'new-user');
    expect(app.refreshToken, 'new-refresh');
  });
  test('expired JWT refreshed before token registration', () async {
    app.authToken =
        'header.${base64Url.encode(utf8.encode(jsonEncode({'exp': 1})))}.sig';
    app.pushNotificationsEnabled = true;
    final paths = <String>[];
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      paths.add(r.path);
      if (r.path.endsWith('/token/refresh/')) {
        return reply({
          'data': {'access': 'fresh'}
        }, 200);
      }
      expect(r.headers['Authorization'], 'Bearer fresh');
      return reply({'data': {}}, 200);
    });
    await api.updateFcmToken('rotated');
    expect(paths,
        ['/api/v1/auth/token/refresh/', '/api/v1/notifications/device-token/']);
  });
  test('401 refresh never replays news creation, 201 returns submission ID',
      () async {
    var calls = 0;
    dio.httpClientAdapter = ReleaseMockAdapter((r) async {
      if (r.path.endsWith('/token/refresh/')) {
        return reply({
          'data': {'access': 'fresh'}
        }, 200);
      }
      expect(r.receiveTimeout, const Duration(seconds: 60));
      calls++;
      return reply({
        'data': {'submission_id': 'saved'}
      }, calls == 1 ? 401 : 201);
    });
    await expectLater(api.submitUgc({}), throwsA(isA<DioException>()));
    expect(calls, 1);
    expect((await api.submitUgc({}))['submission_id'], 'saved');
  });
  test('rate limit disables OTP send and repeated taps', () async {
    final fake = Limited();
    final controller = UgcPhoneVerificationController(
        gateway: FakeGateway(),
        api: fake,
        initialMode: UgcVerifyMode.backendSms,
        initialMobile: '9876543210');
    addTearDown(controller.dispose);
    await Future.wait([controller.sendCode(), controller.sendCode()]);
    await controller.resendCode();
    expect(fake.calls, 1);
    expect(controller.resendSecondsLeft, 72);
    expect(controller.canResend, false);
  });
  test('OTP and submission errors use structured codes', () {
    for (final msg in ['Invalid OTP', 'OTP has expired', 'OTP already used']) {
      final error =
          UgcApiError.from(failure('OTP_VERIFICATION_FAILED', msg, 400));
      expect(error.kind, UgcErrorKind.invalidOtp);
      expect(error.message, msg);
    }
    expect(UgcApiError.from(failure('OTP_UNAVAILABLE', 'Offline', 503)).kind,
        UgcErrorKind.server);
    expect(UgcApiError.from(failure('MOBILE_MISMATCH', 'Invalid', 400)).kind,
        UgcErrorKind.mobileMismatch);
    expect(
        UgcApiError.from(
                failure('MOBILE_VERIFICATION_REQUIRED', 'Invalid', 400))
            .kind,
        UgcErrorKind.mobileNotVerified);
  });
}
