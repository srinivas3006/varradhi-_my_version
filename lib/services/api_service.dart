import 'dart:async';
import 'dart:convert';
import '../repositories/ad_repository.dart';
import '../core/ads/ad_placement.dart';
import 'dart:io' show File, Platform;
import 'package:flutter/foundation.dart'
    show debugPrint, kDebugMode, kIsWeb, visibleForTesting;
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:dio/dio.dart';
import 'package:package_info_plus/package_info_plus.dart';
import '../models/api_response.dart';
import '../models/news_article.dart';
import '../models/saved_item.dart';
import '../localization/location_translations.dart';
import '../models/search_result.dart';
import '../models/submission_status.dart';
export '../models/submission_status.dart';
export '../models/search_result.dart';
import '../models/live_news.dart';
import '../models/video_item.dart';
import '../models/category.dart';
import '../models/unified_feed_item.dart';
import '../models/ad_banner.dart';
import '../models/reporter_post.dart';
import '../models/poll.dart';
import '../models/app_notification.dart';
import '../models/notification_preference_write.dart';
import '../models/account_deletion_request.dart';
import 'dio_client.dart';
import 'location_service.dart';
import 'poll_context.dart';
import '../state/app_state.dart';
import '../core/utils/date_parser.dart';
import '../core/errors/app_exception.dart';
import '../core/network/retry_after.dart';

class ApiService {
  ApiService._internal();
  static final ApiService instance = ApiService._internal();

  final Dio _dio = DioClient().dio;

  static String get deviceType {
    if (kIsWeb) return 'web';
    return Platform.isIOS ? 'ios' : 'android';
  }

  // --- System Bootstrap & Guest Device ---
  Future<bool> checkHealth() async {
    try {
      final response = await _dio.get('/api/v1/health/');
      return response.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  String? _extractInstallationSecret(dynamic responseData) {
    if (responseData is Map<String, dynamic>) {
      if (responseData['installation_secret'] != null) {
        return responseData['installation_secret'].toString();
      }
      if (responseData['data'] is Map<String, dynamic> &&
          responseData['data']['installation_secret'] != null) {
        return responseData['data']['installation_secret'].toString();
      }
    }
    return null;
  }

  Future<PackageInfo?> _installedPackage() async {
    try {
      final info = await PackageInfo.fromPlatform();
      if (info.version.trim().isNotEmpty &&
          info.buildNumber.trim().isNotEmpty &&
          info.packageName.trim().isNotEmpty) {
        return info;
      }
    } catch (_) {}
    if (kDebugMode) {
      debugPrint('[ApiService] Installed package metadata unavailable');
    }
    return null;
  }

  // --- Auth ---
  Future<Map<String, dynamic>> login(String email, String password,
      {String? fcmToken}) async {
    var token = fcmToken ?? AppState.instance.fcmToken;

    // 1. Resolve FCM token if not yet cached in AppState. Not while the reader
    // has notifications off: a new token would bring pushes back.
    if ((token == null || token.isEmpty) &&
        AppState.instance.pushNotificationsEnabled) {
      if (!kIsWeb) {
        try {
          token = await FirebaseMessaging.instance.getToken();
          if (token != null && token.isNotEmpty) {
            AppState.instance.fcmToken = token;
          }
        } catch (_) {}
      }
    }

    // Recover credentials with the same installation identity.
    if (AppState.instance.installationSecret == null ||
        AppState.instance.installationSecret!.isEmpty) {
      try {
        token = await recoverInstallation(token);
      } catch (_) {
        debugPrint('[ApiService] Pre-login guest registration attempt failed');
      }
    }

    final info = await _installedPackage();
    Map<String, dynamic> buildPayload() => {
          'email': email,
          'password': password,
          'device_id': AppState.instance.deviceId,
          'device_name': 'Mobile Device',
          'device_type': deviceType,
          if (info != null) 'app_version': info.version,
          if (AppState.instance.pushNotificationsEnabled &&
              token != null &&
              token.isNotEmpty)
            'fcm_token': token,
          if (AppState.instance.installationSecret != null &&
              AppState.instance.installationSecret!.isNotEmpty)
            'installation_secret': AppState.instance.installationSecret,
        };

    try {
      final response =
          await _dio.post('/api/v1/auth/login/', data: buildPayload());
      final data = (response.data['data'] as Map<String, dynamic>?) ??
          (response.data as Map<String, dynamic>);
      final secret = _extractInstallationSecret(response.data);
      if (secret != null && secret.isNotEmpty) {
        await AppState.instance.setInstallationSecret(secret);
      }
      return data;
    } on DioException catch (dioErr) {
      if (kDebugMode) {
        debugPrint(
            '[ApiService] Login failed: status=${dioErr.response?.statusCode}, type=${dioErr.type}');
      }

      if (_isInstallationRejection(dioErr)) {
        final before = AppState.instance.installationSecret;
        if (before == null || before.isEmpty) rethrow;
        token = await recoverInstallation(token);
        if (AppState.instance.installationSecret == before) rethrow;

        final retryResponse =
            await _dio.post('/api/v1/auth/login/', data: buildPayload());
        final data = (retryResponse.data['data'] as Map<String, dynamic>?) ??
            (retryResponse.data as Map<String, dynamic>);
        final secret = _extractInstallationSecret(retryResponse.data);
        if (secret != null && secret.isNotEmpty) {
          await AppState.instance.setInstallationSecret(secret);
        }
        return data;
      }
      rethrow;
    }
  }

  Future<String?> recoverInstallation(String? token) async {
    final app = AppState.instance;
    final stored = await app.storedInstallationSecret();
    if (stored != null && stored != app.installationSecret) {
      await app.setInstallationSecret(stored);
      return token;
    }
    await _registerGuestDevice(
        fcmToken: token, forCredential: true, reportCredentialRejection: true);
    return app.fcmToken ?? token;
  }

  String? _registrationCode(DioException error) {
    final body = error.response?.data;
    final errors = body is Map ? body['errors'] : null;
    final details = errors is Map ? errors['details'] : null;
    return details is Map ? details['error_code']?.toString() : null;
  }

  bool _isInstallationRejection(DioException error) =>
      error.response?.statusCode == 403 &&
      (error.response?.data.toString().toLowerCase().contains('installation') ??
          false);

  @visibleForTesting
  static Future<String?> Function()? fcmTokenRefresher;

  Future<String?> _freshFcmToken() async {
    if (fcmTokenRefresher != null) return fcmTokenRefresher!();
    if (kIsWeb) return null;
    try {
      final messaging = FirebaseMessaging.instance;
      await messaging.deleteToken().timeout(const Duration(seconds: 10));
      return await messaging.getToken().timeout(const Duration(seconds: 10));
    } catch (_) {
      return null;
    }
  }

  /// Replaceable in tests.
  @visibleForTesting
  static Future<void> Function()? fcmTokenDropper;

  /// Removes this phone's FCM token: with notifications off nothing can reach
  /// it, including the pushes Android shows by itself while the app is closed.
  Future<bool> dropFcmToken() async {
    AppState.instance.fcmToken = null;
    final dropper = fcmTokenDropper;
    if (dropper != null) {
      await dropper();
      return true;
    }
    if (kIsWeb) return true;
    try {
      await FirebaseMessaging.instance
          .deleteToken()
          .timeout(const Duration(seconds: 10));
      return true;
    } catch (_) {
      debugPrint('[ApiService] Could not remove the FCM token');
      return false;
    }
  }

  static final _sessionUuid = RegExp(
      r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$');
  Timer? _registrationRetry;
  DateTime? _registrationDeadline;
  String? _retryToken;
  int _registrationFailures = 0;
  bool _registrationDelayed(String token) =>
      _retryToken == token &&
      (_registrationDeadline?.isAfter(DateTime.now()) ?? false);

  void _resetRetry() {
    _registrationRetry?.cancel();
    _registrationDeadline = null;
    _registrationFailures = 0;
    _retryToken = null;
  }

  void _deferRegistration(DioException e, String token) {
    final app = AppState.instance;
    final status = e.response?.statusCode;
    if (e.type == DioExceptionType.cancel ||
        !app.pushNotificationsEnabled ||
        app.fcmToken != token ||
        app.notificationLogoutInProgress ||
        (status != null && status != 429 && status < 500)) {
      return;
    }
    if (_retryToken != token) _resetRetry();
    final epoch = app.authEpoch;
    final delay = retryAfter(e.response) ??
        (status == 429
            ? const Duration(minutes: 1)
            : Duration(seconds: 5 << _registrationFailures.clamp(0, 5)));
    _retryToken = token;
    _registrationDeadline = DateTime.now().add(delay);
    _registrationRetry?.cancel();
    if (++_registrationFailures > 3) return;
    _registrationRetry = Timer(delay, () {
      if (epoch == app.authEpoch &&
          app.fcmToken == token &&
          _retryToken == token) {
        unawaited(updateFcmToken(token));
      }
    });
  }

  Future<void> _registrationTail = Future<void>.value();
  String? _registeredGuest;
  String? _registeredGuestSecret;
  ({
    String device,
    String? session,
    String token,
    String? secret,
    String? user
  })? _registeredAccount;
  Map<String, dynamic>? _guestResponse;
  Map<String, dynamic>? _accountResponse;

  Future<T> _queueRegistration<T>(Future<T> Function() send) {
    final result = _registrationTail.then((_) => send());
    _registrationTail = result.then<void>((_) {}, onError: (Object _) {});
    return result;
  }

  /// POST /api/v1/notifications/guest-device/
  Future<Map<String, dynamic>?> registerGuestDevice({
    String? deviceId,
    String? fcmToken,
    String? installationSecret,
    bool forCredential = false,
  }) =>
      _registerGuestDevice(
        deviceId: deviceId,
        fcmToken: fcmToken,
        installationSecret: installationSecret,
        forCredential: forCredential,
      );

  Future<Map<String, dynamic>?> _registerGuestDevice({
    String? deviceId,
    String? fcmToken,
    String? installationSecret,
    bool forCredential = false,
    bool reportCredentialRejection = false,
  }) {
    final app = AppState.instance;
    final device = deviceId ?? app.deviceId;
    final account = app.isLoggedIn;
    final session = app.sessionId;
    final queuedToken = app.fcmToken;
    final force = forCredential &&
        ((app.installationSecret ?? installationSecret)?.isNotEmpty ?? false);
    return _queueRegistration(() async {
      if (device.isEmpty ||
          app.deviceId != device ||
          app.isLoggedIn != account ||
          app.sessionId != session ||
          app.notificationLogoutInProgress ||
          app.notificationTokenNeedsRemoval) {
        return null;
      }
      final secret = app.installationSecret ?? installationSecret;
      final token = app.fcmToken != queuedToken ? app.fcmToken : fcmToken;
      if (app.pushNotificationsEnabled) {
        return _postGuestDevice(device, token, secret,
            force: force, reportCredentialRejection: reportCredentialRejection);
      }
      if (!forCredential && (secret?.isNotEmpty ?? false)) return null;
      try {
        return await _postGuestDevice(device, token, secret,
            force: force, reportCredentialRejection: reportCredentialRejection);
      } finally {
        if (!app.pushNotificationsEnabled && app.deviceId == device) {
          await dropFcmToken();
        }
      }
    });
  }

  Future<Map<String, dynamic>?> _postGuestDevice(
    String device,
    String? requestedToken,
    String? secret, {
    bool force = false,
    bool recovery = true,
    bool reportCredentialRejection = false,
  }) async {
    final app = AppState.instance;
    final account = app.isLoggedIn;
    final session = app.sessionId;
    final previousToken = app.fcmToken;
    final info = await _installedPackage();
    if (info == null) return null;
    var token = app.fcmToken != previousToken
        ? app.fcmToken
        : requestedToken ?? app.fcmToken;
    if ((token?.isEmpty ?? true) && !kIsWeb) {
      try {
        final fetched = await FirebaseMessaging.instance
            .getToken()
            .timeout(const Duration(seconds: 5));
        token = app.fcmToken ?? fetched;
      } catch (_) {}
    }
    if (token == null ||
        token.trim().isEmpty ||
        app.deviceId != device ||
        app.isLoggedIn != account ||
        app.sessionId != session ||
        app.notificationLogoutInProgress ||
        app.notificationTokenNeedsRemoval) {
      return null;
    }
    if (_registrationDelayed(token)) return null;
    app.fcmToken = token;
    final place = app.feedPlace;
    final language = app.contentLanguage;
    final enabled = app.pushNotificationsEnabled;
    final pendingEnabled = account ? null : app.pendingGuestPushEnabled;
    final pendingLanguage = account ? null : app.pendingGuestPushLanguage;
    final preferences = account
        ? <String, dynamic>{}
        : NotificationPreferenceWrite.serialize({
            if (!enabled || pendingEnabled != null) 'enabled': enabled,
            if ((secret?.isEmpty ?? true) && language != null)
              'content_language': language,
            if (pendingLanguage != null) 'content_language': pendingLanguage,
          });
    final fields = {
      'device_id': device,
      'device_name': 'Mobile Device',
      'device_type': deviceType,
      'app_version': info.version,
      'fcm_token': token,
      if (place.state.isNotEmpty) 'state': place.state,
      if (place.district.isNotEmpty) 'district': place.district,
      if (app.feedCity.isNotEmpty) 'city': app.feedCity,
      if (place.subdistrict.isNotEmpty) 'subdistrict': place.subdistrict,
      if (place.village.isNotEmpty) 'village': place.village,
    };
    final signature = jsonEncode(fields);
    if (!force &&
        pendingEnabled == null &&
        pendingLanguage == null &&
        _registeredGuest == signature &&
        _registeredGuestSecret == secret &&
        _registeredAccount == null) {
      return _guestResponse;
    }

    try {
      final response = await _dio.post('/api/v1/notifications/guest-device/',
          data: {
            ...fields,
            if (secret != null && secret.isNotEmpty)
              'installation_secret': secret,
            if (preferences.isNotEmpty) 'preferences': preferences,
          },
          options: Options(headers: {'X-Device-ID': device}));
      final data = _responseData(response.data);
      final secretReturned = _extractInstallationSecret(response.data);
      if (app.deviceId == device &&
          app.isLoggedIn == account &&
          app.sessionId == session &&
          !app.notificationLogoutInProgress) {
        if (secretReturned != null && secretReturned.isNotEmpty) {
          await app.setInstallationSecret(secretReturned);
        }
        _resetRetry();
        _registeredGuest = signature;
        _registeredGuestSecret = app.installationSecret;
        _guestResponse = data;
        _registeredAccount = null;
        await app.confirmGuestPushChanges(pendingEnabled, pendingLanguage);
      }
      return data;
    } on DioException catch (error) {
      _deferRegistration(error, token);
      if (recovery &&
          error.response?.statusCode == 403 &&
          app.deviceId == device &&
          app.sessionId == session &&
          app.isLoggedIn == account &&
          app.fcmToken == token &&
          !app.notificationLogoutInProgress) {
        final code = _registrationCode(error);
        if (code == 'DEVICE_TOKEN_CONFLICT' && enabled) {
          final fresh = await _freshFcmToken();
          if (fresh != null &&
              fresh.isNotEmpty &&
              fresh != token &&
              app.deviceId == device &&
              app.sessionId == session &&
              app.isLoggedIn == account &&
              app.pushNotificationsEnabled &&
              (app.fcmToken == token || app.fcmToken == fresh)) {
            app.fcmToken = fresh;
            return _postGuestDevice(device, fresh, secret, recovery: false);
          }
        } else if (code == 'INSTALLATION_CREDENTIAL_REQUIRED' ||
            code == 'INSTALLATION_UPGRADE_REQUIRED') {
          final stored = await app.storedInstallationSecret();
          if (stored != null &&
              stored != secret &&
              app.deviceId == device &&
              app.sessionId == session &&
              app.isLoggedIn == account) {
            await app.setInstallationSecret(stored);
            return _postGuestDevice(device, token, stored, recovery: false);
          }
        }
      }
      if (reportCredentialRejection && _isInstallationRejection(error)) rethrow;
      debugPrint(
          '[ApiService] Guest registration failed: ${error.response?.statusCode}');
      return null;
    } catch (_) {
      return null;
    }
  }

  Map<String, dynamic> _responseData(dynamic body) =>
      body is Map<String, dynamic>
          ? (body['data'] as Map<String, dynamic>?) ?? body
          : {};

  /// POST /api/v1/notifications/device-token/
  Future<Map<String, dynamic>?> handoffDeviceToken({
    String? sessionId,
    String? fcmToken,
    String? installationSecret,
  }) {
    final app = AppState.instance;
    final device = app.deviceId;
    final epoch = app.authEpoch;
    var session = app.sessionId;
    final user = app.userId;
    final previousToken = app.fcmToken;
    bool sameAccount() =>
        epoch == app.authEpoch &&
        app.isLoggedIn &&
        app.deviceId == device &&
        app.sessionId == session &&
        app.userId == user &&
        app.pushNotificationsEnabled &&
        !app.notificationLogoutInProgress &&
        !app.notificationTokenNeedsRemoval;

    return _queueRegistration(() async {
      if (!sameAccount()) return null;
      var token = (app.fcmToken != previousToken
              ? app.fcmToken
              : fcmToken ?? app.fcmToken) ??
          '';
      if (token.trim().isEmpty ||
          token.trim() != token ||
          _registrationDelayed(token)) {
        return null;
      }
      if (sessionId != null && sessionId != session) return null;
      final secret = app.installationSecret ?? installationSecret;
      var effectiveSession = sessionId ?? session;
      Future<bool> restoreSession() async {
        final sessions = await getDeviceSessions();
        if (!sameAccount()) return false;
        final matches = sessions
            .whereType<Map>()
            .where((s) => s['device_id'] == device && s['is_active'] != false)
            .toList();
        if (matches.length != 1) return false;
        final id = (matches.single['session_id'] ?? matches.single['id'])
            ?.toString()
            .trim();
        if (id == null ||
            !_sessionUuid.hasMatch(id) ||
            id == effectiveSession) {
          return false;
        }
        session = effectiveSession = id;
        await app.setSessionId(id);
        return sameAccount();
      }

      if (app.authToken?.trim().isEmpty ?? true) return null;
      if (!_sessionUuid.hasMatch(effectiveSession ?? '')) {
        try {
          if (!await restoreSession()) return null;
        } catch (_) {
          return null;
        }
      }
      final signature = (
        device: device,
        session: effectiveSession,
        token: token,
        secret: secret,
        user: user
      );
      if (_registeredAccount == signature) return _accountResponse;

      Future<Response<dynamic>> send(String? credential) =>
          _dio.post('/api/v1/notifications/device-token/',
              data: {
                if (effectiveSession?.isNotEmpty ?? false)
                  'session_id': effectiveSession,
                'fcm_token': token,
                if (credential?.isNotEmpty ?? false)
                  'installation_secret': credential,
              },
              options: Options(extra: {'notificationContext': sameAccount}));

      try {
        Response<dynamic> response;
        try {
          response = await send(secret);
        } on DioException catch (error) {
          if (error.response?.statusCode != 403 || !sameAccount()) rethrow;
          final code = _registrationCode(error);
          if (code == 'DEVICE_TOKEN_CONFLICT') {
            final fresh = await _freshFcmToken();
            if (fresh == null ||
                fresh.isEmpty ||
                fresh == token ||
                !sameAccount() ||
                (app.fcmToken != token && app.fcmToken != fresh)) {
              return null;
            }
            app.fcmToken = token = fresh;
          } else if (code == 'ACTIVE_SESSION_REQUIRED' ||
              code == 'DEVICE_LOGIN_REQUIRED') {
            if (!await restoreSession()) return null;
          } else if (code == 'INSTALLATION_UPGRADE_REQUIRED') {
            await _postGuestDevice(device, token, secret, force: true);
            if (app.installationSecret == secret) return null;
          } else if (code == 'INSTALLATION_CREDENTIAL_REQUIRED') {
            final stored = await app.storedInstallationSecret();
            if (stored == null || stored == secret || !sameAccount()) {
              return null;
            }
            await app.setInstallationSecret(stored);
          } else {
            rethrow;
          }
          if (!sameAccount() || app.fcmToken != token) return null;
          response = await send(app.installationSecret);
        }
        final data = _responseData(response.data);
        if (sameAccount()) {
          final returned = _extractInstallationSecret(response.data);
          if (returned != null && returned.isNotEmpty) {
            await app.setInstallationSecret(returned);
          }
          _resetRetry();
          _registeredAccount = (
            device: device,
            session: effectiveSession,
            token: token,
            secret: app.installationSecret,
            user: user
          );
          _accountResponse = data;
          _registeredGuest = null;
        }
        return data;
      } on DioException catch (e) {
        if (sameAccount()) _deferRegistration(e, token);
        return null;
      } catch (_) {
        return null;
      }
    });
  }

  void invalidateNotificationRegistration() {
    _resetRetry();
    _registeredGuest = null;
    _registeredAccount = null;
    _registeredGuestSecret = null;
    _guestResponse = null;
    _accountResponse = null;
  }

  Future<bool> updateFcmToken(String token) async {
    if (token.trim().isEmpty || token.trim() != token) return false;
    if (!AppState.instance.pushNotificationsEnabled ||
        AppState.instance.notificationLogoutInProgress ||
        AppState.instance.notificationTokenNeedsRemoval) {
      return false;
    }
    AppState.instance.fcmToken = token;
    if (AppState.instance.isLoggedIn) {
      return await handoffDeviceToken(fcmToken: token) != null;
    }
    return await registerGuestDevice(fcmToken: token) != null;
  }

  Future<Map<String, dynamic>> register(Map<String, dynamic> data) async {
    final response = await _dio.post('/api/v1/auth/register/', data: data);
    final secret = _extractInstallationSecret(response.data);
    if (secret != null && secret.isNotEmpty) {
      await AppState.instance.setInstallationSecret(secret);
    }
    return (response.data['data'] as Map<String, dynamic>?) ??
        (response.data as Map<String, dynamic>);
  }

  // --- Account Deletion Flow (Play Store Compliance & Backend Contract) ---

  /// 1. Check deletion request status: GET /api/v1/auth/account/deletion-request/
  /// Returns the user's most recent request. If 404, returns null ("no request").
  Future<AccountDeletionRequest?> getAccountDeletionRequest() async {
    try {
      final response = await _dio.get('/api/v1/auth/account/deletion-request/');
      if (response.statusCode == 200 && response.data != null) {
        final data = response.data['data'] as Map<String, dynamic>?;
        if (data != null) {
          return AccountDeletionRequest.fromJson(data);
        }
      }
      return null;
    } on DioException catch (dioErr) {
      if (dioErr.response?.statusCode == 404) {
        // 404 indicates user has never raised a request. Treat as null, not an error.
        return null;
      }
      debugPrint('[ApiService] getAccountDeletionRequest failed: $dioErr');
      rethrow;
    } catch (e) {
      debugPrint('[ApiService] getAccountDeletionRequest unexpected error: $e');
      return null;
    }
  }

  /// 2. Raise a deletion request.
  ///
  /// Backend contract: POST /api/v1/accounts/delete-request/ with
  /// `{reason, feedback}` (reason as readable text). Until that path is
  /// deployed it answers 404, so the request then goes to the existing
  /// POST /api/v1/auth/account/deletion-request/ `{reason, notes, confirm}`.
  /// A 401 is refreshed once (and logged out on failure) by the ApiClient
  /// interceptor.
  Future<AccountDeletionRequest> requestAccountDeletion({
    String reason = 'other',
    String? notes,
    bool confirm = true,
  }) async {
    final feedback = notes?.trim() ?? '';
    try {
      Response<dynamic> response;
      try {
        response = await _dio.post(
          '/api/v1/accounts/delete-request/',
          data: {
            'reason': AccountDeletionRequest.getReasonLabel(reason),
            if (feedback.isNotEmpty) 'feedback': feedback,
          },
        );
      } on DioException catch (e) {
        if (e.response?.statusCode != 404) rethrow;
        response = await _dio.post(
          '/api/v1/auth/account/deletion-request/',
          data: {
            'reason': reason,
            if (feedback.isNotEmpty) 'notes': feedback,
            'confirm': confirm,
          },
        );
      }
      final data = (response.data['data'] as Map<String, dynamic>?) ??
          (response.data as Map<String, dynamic>);
      return AccountDeletionRequest.fromJson(data);
    } on DioException catch (dioErr) {
      final errData = dioErr.response?.data;
      String message = 'ఖాతా తొలగింపు అభ్యర్థన సమర్పించడం విఫలమైంది.';
      if (errData is Map<String, dynamic>) {
        final errors = errData['errors'];
        if (errors is Map<String, dynamic>) {
          if (errors['message'] != null) {
            message = errors['message'].toString();
          } else if (errors['details'] is Map) {
            final details = errors['details'] as Map;
            if (details['detail'] != null) {
              message = details['detail'].toString();
            }
          }
        }
      }
      throw ApiException(message, dioErr.response?.statusCode);
    }
  }

  /// 3. Cancel a pending deletion request: DELETE /api/v1/auth/account/deletion-request/
  Future<bool> cancelAccountDeletionRequest() async {
    try {
      final response =
          await _dio.delete('/api/v1/auth/account/deletion-request/');
      return response.statusCode == 200 || response.statusCode == 204;
    } on DioException catch (dioErr) {
      final errData = dioErr.response?.data;
      String message = 'అభ్యర్థన రద్దు చేయడం విఫలమైంది.';
      if (errData is Map<String, dynamic> && errData['errors'] is Map) {
        final errors = errData['errors'] as Map;
        if (errors['message'] != null) {
          message = errors['message'].toString();
        }
      }
      throw ApiException(message, dioErr.response?.statusCode);
    }
  }

  Future<bool> logout(String refreshToken,
      {bool logoutAllDevices = false, String? accessToken}) async {
    try {
      await _dio.post('/api/v1/auth/logout/',
          options: Options(
              sendTimeout: const Duration(seconds: 10),
              receiveTimeout: const Duration(seconds: 10),
              headers: {
                if (accessToken != null &&
                    !ApiClient.accessExpired(accessToken))
                  'Authorization': 'Bearer $accessToken'
              }),
          data: {
            'refresh': refreshToken,
            'logout_all_devices': logoutAllDevices,
          });
      return true;
    } on DioException catch (e) {
      // An already revoked refresh token needs no more attempts.
      final code = _registrationCode(e);
      return const {'TOKEN_REVOKED', 'REFRESH_EXPIRED', 'TOKEN_BLACKLISTED'}
          .contains(code);
    } catch (_) {
      return false;
    }
  }

  Future<Map<String, dynamic>> getMe() async {
    final response = await _dio.get('/api/v1/auth/me/');
    return response.data['data'] as Map<String, dynamic>;
  }

  /// PATCH /api/v1/auth/me/ — partial profile update.
  ///
  /// Accepts full_name, profile_image, preferred_language, theme, font_size.
  /// Pass [imageFile] to send the avatar as multipart/form-data, which is how
  /// the endpoint takes an actual file; everything else goes as JSON.
  ///
  /// Returns the updated profile, so the caller can take the canonical
  /// profile_image URL the server assigns rather than guessing it.
  Future<Map<String, dynamic>> updateProfile(
    Map<String, dynamic> data, {
    File? imageFile,
  }) async {
    Object payload = data;

    if (imageFile != null) {
      // Same multipart shape the UGC uploads in this file already use.
      payload = FormData.fromMap({
        ...data,
        'profile_image': await MultipartFile.fromFile(
          imageFile.path,
          filename: imageFile.path.split(Platform.pathSeparator).last,
        ),
      });
    }

    final response = await _dio.patch('/api/v1/auth/me/', data: payload);
    final body = response.data;
    if (body is Map && body['data'] is Map<String, dynamic>) {
      return body['data'] as Map<String, dynamic>;
    }
    return body is Map<String, dynamic> ? body : <String, dynamic>{};
  }

  // --- Passwords ---
  Future<void> changePassword(
      String currentPassword, String newPassword) async {
    await _dio.post('/api/v1/auth/password/change/', data: {
      'current_password': currentPassword,
      'new_password': newPassword,
      'new_password_confirm': newPassword,
    });
  }

  Future<void> requestPasswordReset(String email) async {
    await _dio
        .post('/api/v1/auth/password/reset/request/', data: {'email': email});
  }

  Future<void> verifyPasswordReset(String email, String token) async {
    await _dio.post('/api/v1/auth/password/reset/verify/', data: {
      'email': email,
      'token': token,
    });
  }

  Future<void> confirmPasswordReset(
      String email, String token, String newPassword) async {
    await _dio.post('/api/v1/auth/password/reset/confirm/', data: {
      'email': email,
      'token': token,
      'new_password': newPassword,
      'new_password_confirm': newPassword,
    });
  }

  // --- Device Sessions ---
  Future<List<dynamic>> getDeviceSessions() async {
    final response = await _dio.get('/api/v1/auth/sessions/');
    return response.data['data'] as List<dynamic>? ?? [];
  }

  Future<void> revokeDeviceSession(String sessionId) async {
    await _dio.delete('/api/v1/auth/sessions/$sessionId/');
  }

  // --- Location & Preferences ---
  /// Syncs user location with backend if logged in.
  /// If the user is a guest, POST /api/v1/user/location/ MUST NOT be called.
  Future<void> updateUserLocation(Map<String, dynamic> locationData) async {
    if (!AppState.instance.isLoggedIn ||
        AppState.instance.authToken == null ||
        AppState.instance.authToken!.isEmpty) {
      debugPrint('Guest mode: Skipping POST /api/v1/user/location/');
      return;
    }
    await _dio.post('/api/v1/user/location/', data: locationData);
  }

  Future<void> updateUserLocationDevice(DeviceLocation location) async {
    if (!AppState.instance.isLoggedIn ||
        AppState.instance.authToken == null ||
        AppState.instance.authToken!.isEmpty) {
      debugPrint('Guest mode: Skipping POST /api/v1/user/location/');
      return;
    }
    await updateUserLocation({
      'lat': location.latitude,
      'lon': location.longitude,
      if (location.city.trim().isNotEmpty) 'city': location.city.trim(),
      'district': location.district,
      if (location.subdistrict?.trim().isNotEmpty == true)
        'subdistrict': location.subdistrict,
      if (location.village?.trim().isNotEmpty == true)
        'village': location.village,
      'state': location.state,
      'country': location.country,
      'location_source': location.source,
      'accuracy_meters': location.accuracyMeters,
    });
  }

  /// Helper to sync current AppState location to backend for logged-in users.
  Future<void> syncUserLocation() async {
    if (!AppState.instance.isLoggedIn ||
        AppState.instance.authToken == null ||
        AppState.instance.authToken!.isEmpty) {
      debugPrint('Guest mode: Skipping syncUserLocation');
      return;
    }
    // No place chosen yet: nothing to send, not the starting Hyderabad.
    if (!AppState.instance.hasValidLocation) return;
    final place = AppState.instance.feedPlace;
    final city = AppState.instance.feedCity;
    try {
      await updateUserLocation({
        'lat': AppState.instance.latitude,
        'lon': AppState.instance.longitude,
        if (city.isNotEmpty) 'city': city,
        if (place.district.isNotEmpty) 'district': place.district,
        if (place.subdistrict.isNotEmpty) 'subdistrict': place.subdistrict,
        if (place.village.isNotEmpty) 'village': place.village,
        if (place.state.isNotEmpty) 'state': place.state,
        'country': AppState.instance.country,
        'location_source': 'gps',
      });
    } catch (e) {
      debugPrint('Failed to sync location to server: $e');
    }
  }

  Future<CanonicalLocationMatch> resolveCanonicalLocation(
    DeviceLocation location,
  ) async {
    final queryTerms = <String>{
      if (location.village?.trim().isNotEmpty == true) location.village!.trim(),
      if (location.subdistrict?.trim().isNotEmpty == true)
        location.subdistrict!.trim(),
      if (location.city.trim().isNotEmpty) location.city.trim(),
      if (location.district.trim().isNotEmpty) location.district.trim(),
    };

    final searchGroups = await Future.wait(
      queryTerms.map(searchLocations),
    );
    final searchItems = searchGroups
        .expand((items) => items)
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
    final searchMatch = _bestCanonicalSearchMatch(
      searchItems,
      queryTerms,
      location,
    );

    final requestedState = _canonicalField(searchMatch, 'state').isNotEmpty
        ? _canonicalField(searchMatch, 'state')
        : location.state;
    final states = await getStates();
    final stateItem = _findCanonicalItem(states, requestedState);
    if (stateItem == null) {
      return CanonicalLocationMatch(
        detected: location,
        state: '',
        district: '',
        subdistrict: '',
        village: '',
      );
    }

    final state = _canonicalName(stateItem);
    final requestedDistrict =
        _canonicalField(searchMatch, 'district').isNotEmpty
            ? _canonicalField(searchMatch, 'district')
            : location.district;
    final districts = await getDistricts(state);
    final districtItem = _findCanonicalItem(districts, requestedDistrict);
    final district = districtItem == null ? '' : _canonicalName(districtItem);

    final requestedSubdistrict = _canonicalField(searchMatch, 'subdistrict');
    Map<String, dynamic>? subdistrictItem;
    if (district.isNotEmpty && requestedSubdistrict.isNotEmpty) {
      final subdistricts = await getSubdistricts(district, state: state);
      subdistrictItem = _findCanonicalItem(subdistricts, requestedSubdistrict);
    }
    final subdistrict =
        subdistrictItem == null ? '' : _canonicalName(subdistrictItem);

    final requestedVillage =
        searchMatch?['type']?.toString().trim().toLowerCase() == 'village'
            ? _canonicalName(searchMatch!)
            : '';
    Map<String, dynamic>? villageItem;
    if (subdistrict.isNotEmpty && requestedVillage.isNotEmpty) {
      final villages = await getVillages(
        subdistrict,
        state: state,
        district: district,
      );
      villageItem = _findCanonicalItem(villages, requestedVillage);
    }

    return CanonicalLocationMatch(
      detected: location,
      state: state,
      district: district,
      subdistrict: subdistrict,
      village: villageItem == null ? '' : _canonicalName(villageItem),
      stateId: stateItem['id']?.toString(),
      districtId: districtItem?['id']?.toString(),
      subdistrictId: subdistrictItem?['id']?.toString(),
      villageId: villageItem?['id']?.toString(),
    );
  }

  Future<void> applyCanonicalLocation(CanonicalLocationMatch match) async {
    if (!match.isVerified) {
      throw LocationException(
        'We could not match this GPS result to the location database. Please select your location manually.',
      );
    }

    final location = match.canonicalDeviceLocation;
    final patchData = <String, dynamic>{
      if (match.stateId != null) 'state_id': match.stateId,
      if (match.districtId != null) 'district_id': match.districtId,
      if (match.subdistrictId != null) 'subdistrict_id': match.subdistrictId,
      if (match.villageId != null) 'village_id': match.villageId,
    };
    if (patchData.isEmpty || !await updateLocationProfile(patchData)) {
      throw LocationException(
          'Could not save your location. Please try again.');
    }
    AppState.instance.setDeviceLocation(
      location,
      stateId: match.stateId,
      districtId: match.districtId,
      subdistrictId: match.subdistrictId,
      villageId: match.villageId,
    );

    if (AppState.instance.isLoggedIn &&
        AppState.instance.authToken?.isNotEmpty == true) {
      updateUserLocationDevice(location).catchError((error) {
        debugPrint('Failed to send GPS telemetry: $error');
      });
    }
  }

  Future<void> resolveAndSyncCanonicalLocation(DeviceLocation location) async {
    final match = await resolveCanonicalLocation(location);
    await applyCanonicalLocation(match);
  }

  String _canonicalName(Map<String, dynamic> item) {
    final name = (item['name_en'] ?? item['name'] ?? '').toString().trim();
    // A GPS-matched place keeps its Telugu name too, for Telugu display.
    LocationTranslations.learn(name, item['name_te']?.toString());
    return name;
  }

  String _canonicalField(Map<String, dynamic>? item, String field) {
    return item?[field]?.toString().trim() ?? '';
  }

  String _normaliseLocationName(String value) {
    return value
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'\b(state|district|mandal)\b'), '')
        .replaceAll(RegExp(r'[^a-z0-9]+'), ' ')
        .trim();
  }

  Map<String, dynamic>? _findCanonicalItem(
    List<dynamic> items,
    String requestedName,
  ) {
    final requested = _normaliseLocationName(requestedName);
    if (requested.isEmpty) return null;
    for (final rawItem in items) {
      if (rawItem is! Map) continue;
      final item = Map<String, dynamic>.from(rawItem);
      if (_normaliseLocationName(_canonicalName(item)) == requested) {
        return item;
      }
    }
    return null;
  }

  Map<String, dynamic>? _bestCanonicalSearchMatch(
    List<Map<String, dynamic>> items,
    Set<String> queryTerms,
    DeviceLocation location,
  ) {
    final normalisedTerms = queryTerms.map(_normaliseLocationName).toSet();
    final expectedState = _normaliseLocationName(location.state);
    final expectedDistrict = _normaliseLocationName(location.district);
    Map<String, dynamic>? best;
    var bestScore = -1;
    var isAmbiguous = false;

    for (final item in items) {
      if (!normalisedTerms
          .contains(_normaliseLocationName(_canonicalName(item)))) {
        continue;
      }
      final itemState = _normaliseLocationName(_canonicalField(item, 'state'));
      if (expectedState.isNotEmpty &&
          itemState.isNotEmpty &&
          itemState != expectedState) {
        continue;
      }

      final type = item['type']?.toString().toLowerCase() ?? '';
      var score = const {
            'village': 40,
            'subdistrict': 30,
            'district': 20,
            'state': 10,
          }[type] ??
          0;
      if (itemState == expectedState && itemState.isNotEmpty) score += 20;
      final itemDistrict =
          _normaliseLocationName(_canonicalField(item, 'district'));
      if (itemDistrict == expectedDistrict && itemDistrict.isNotEmpty) {
        score += 20;
      }
      if (score > bestScore) {
        best = item;
        bestScore = score;
        isAmbiguous = false;
      } else if (score == bestScore &&
          best?['id']?.toString() != item['id']?.toString()) {
        isAmbiguous = true;
      }
    }
    return isAmbiguous ? null : best;
  }

  // --- Canonical Locations (States / Districts / Subdistricts / Villages / Search) ---
  Future<List<dynamic>> searchLocations(String query) async {
    try {
      final response =
          await _dio.get('/api/v1/locations/search/', queryParameters: {
        'q': query,
        'limit': 50,
      });
      return (response.data['data'] as List?) ?? [];
    } catch (_) {
      return [];
    }
  }

  /// `GET /api/v1/locations/nearest/?lat=&lng=` — the mapped village
  /// closest to a GPS fix, with its mandal, district and state. Null when
  /// none is mapped within [maxDistanceKm] (404) or the call fails.
  ///
  /// Kept to 5 km: only villages with coordinates take part, and many have
  /// none yet (Oct 2026: 0 of 15 in Jajireddygudem mandal), so a wider
  /// radius offered a village in another district — 16 km away — as the
  /// reader's own. Villages are a few km apart; beyond 5 km the name
  /// matching is the better guess.
  Future<Map<String, dynamic>?> getNearestLocation(
    double lat,
    double lng, {
    double maxDistanceKm = 5,
  }) async {
    try {
      final response =
          await _dio.get('/api/v1/locations/nearest/', queryParameters: {
        'lat': lat.toStringAsFixed(6),
        'lng': lng.toStringAsFixed(6),
        'max_distance_km': maxDistanceKm,
      });
      final data = response.data is Map ? response.data['data'] : null;
      return data is Map ? Map<String, dynamic>.from(data) : null;
    } catch (_) {
      return null;
    }
  }

  Future<List<dynamic>> getStates() async {
    try {
      final response =
          await _dio.get('/api/v1/locations/states/', queryParameters: {
        'page_size': 100,
      });
      return (response.data['data'] as List?) ?? [];
    } catch (_) {
      return [];
    }
  }

  Future<List<dynamic>> getDistricts(String state) async {
    try {
      final response =
          await _dio.get('/api/v1/locations/districts/', queryParameters: {
        'state': state,
        'page_size': 100,
      });
      return (response.data['data'] as List?) ?? [];
    } catch (_) {
      return [];
    }
  }

  Future<List<dynamic>> getSubdistricts(String district,
      {String? state}) async {
    try {
      final response =
          await _dio.get('/api/v1/locations/subdistricts/', queryParameters: {
        if (state != null && state.isNotEmpty) 'state': state,
        'district': district,
        'page_size': 100,
      });
      return (response.data['data'] as List?) ?? [];
    } catch (_) {
      return [];
    }
  }

  Future<List<dynamic>> getVillages(
    String subdistrict, {
    String? state,
    String? district,
  }) async {
    try {
      final response =
          await _dio.get('/api/v1/locations/villages/', queryParameters: {
        if (state != null && state.isNotEmpty) 'state': state,
        if (district != null && district.isNotEmpty) 'district': district,
        'subdistrict': subdistrict,
        'page_size': 100,
      });
      return (response.data['data'] as List?) ?? [];
    } catch (_) {
      return [];
    }
  }

  Future<Map<String, dynamic>?> getLocationProfile() async {
    try {
      final endpoint = AppState.instance.isLoggedIn
          ? '/api/v1/auth/locations/profile/'
          : '/api/v1/auth/locations/guest/';
      final response = await _dio.get(endpoint);
      return response.data['data'] as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  Future<bool> updateLocationProfile(Map<String, dynamic> data) async {
    final reader = currentPollReader;
    final endpoint = reader.authenticated
        ? '/api/v1/auth/locations/profile/'
        : '/api/v1/auth/locations/guest/';
    try {
      Future<bool> save(PollReader expected) async {
        final response = await _dio.patch(endpoint,
            data: data,
            options: Options(
                followRedirects: false, extra: {'pollReader': expected}));
        final body = response.data;
        return response.statusCode == 200 &&
            (body is! Map || body['errors'] == null);
      }

      final expected = await () async {
        try {
          return await save(reader) ? reader : null;
        } on DioException catch (error) {
          if (reader.authenticated || error.response?.statusCode != 403) {
            rethrow;
          }
          await _repairPollInstallation(reader);
          final recovered = currentPollReader;
          if (recovered.authenticated ||
              recovered.device != reader.device ||
              recovered.secret == reader.secret) {
            rethrow;
          }
          return await save(recovered) ? recovered : null;
        }
      }();
      return expected == currentPollReader;
    } catch (_) {
      return false;
    }
  }

  Future<Map<String, dynamic>> updateCategoryPreferences(
      Map<String, double> categoryWeights) async {
    final response = await _dio.patch('/api/v1/users/me/preferences/',
        data: {'category_weights': categoryWeights});
    return response.data['data'] as Map<String, dynamic>;
  }

  // --- Feeds ---
  Future<NewsArticle> getArticleDetail(String slug) async {
    final response = await _dio.get('/api/v1/articles/$slug/');
    final payload = response.data is Map
        ? ((response.data as Map<String, dynamic>)['data'] ?? response.data)
        : response.data;

    if (payload is! Map<String, dynamic>) {
      throw Exception('Unexpected detail payload format for article $slug');
    }

    return NewsArticle.fromJson(payload);
  }

  Future<List<NewsArticle>> getFeaturedArticles({String? lang}) async {
    final response =
        await _dio.get('/api/v1/articles/featured/', queryParameters: {
      if (lang != null) 'lang': lang,
    });
    return (response.data['data'] as List)
        .map((i) => NewsArticle.fromJson(i))
        .toList();
  }

  Future<List<NewsArticle>> getRecommendations({
    int? limit,
    String? lang,
    String? state,
    String? district,
    String? city,
    String? village,
    String? subdistrict,
    String? category,
  }) async {
    final response =
        await _dio.get('/api/v1/articles/recommendations/', queryParameters: {
      if (limit != null) 'limit': limit,
      if (lang != null) 'lang': lang,
      if (state?.isNotEmpty == true) 'state': state,
      if (district?.isNotEmpty == true) 'district': district,
      if (city?.isNotEmpty == true) 'city': city,
      if (village?.isNotEmpty == true) 'village': village,
      if (subdistrict?.isNotEmpty == true) 'subdistrict': subdistrict,
      if (category != null) 'category': category,
    });
    return (response.data['data'] as List)
        .map((i) => NewsArticle.fromJson(i))
        .toList();
  }

  // --- Recommendation Tracking ---
  Future<void> trackArticleImpression(
      String articleId, String sessionId) async {
    try {
      await _dio.post('/api/v1/articles/recommendation/impression/', data: {
        'article_id': articleId,
        'session_id': sessionId,
      });
    } catch (_) {
      // Fail silently to avoid interrupting user experience
    }
  }

  Future<void> trackArticleClick(String articleId, String sessionId) async {
    try {
      await _dio.post('/api/v1/articles/recommendation/click/', data: {
        'article_id': articleId,
        'session_id': sessionId,
      });
    } catch (_) {
      // Fail silently
    }
  }

  Future<void> trackArticleDwell(
      String articleId, String sessionId, int seconds) async {
    try {
      await _dio.post('/api/v1/articles/recommendation/dwell/', data: {
        'article_id': articleId,
        'session_id': sessionId,
        'seconds': seconds,
      });
    } catch (_) {
      // Fail silently
    }
  }

  /// Set or remove a like/dislike reaction for an article.
  /// Backend contract:
  /// PUT /api/v1/articles/{article_id}/reaction/ with {"reaction_type": "like" | "dislike"}
  /// DELETE /api/v1/articles/{article_id}/reaction/ when reaction is 'none' or empty
  Future<Map<String, dynamic>> postArticleReaction(
      String articleId, Object reaction) async {
    final String r =
        (reaction is String ? reaction : reaction.toString().split('.').last)
            .toLowerCase();
    if (r == 'none' || r.isEmpty) {
      return deleteArticleReaction(articleId);
    }
    final response =
        await _dio.put('/api/v1/articles/$articleId/reaction/', data: {
      'reaction_type': r,
    });
    if (response.data is Map) {
      final map = response.data as Map;
      if (map['data'] is Map<String, dynamic>) {
        return map['data'] as Map<String, dynamic>;
      }
      return Map<String, dynamic>.from(map);
    }
    return <String, dynamic>{};
  }

  /// Remove reaction via DELETE /api/v1/articles/{article_id}/reaction/
  Future<Map<String, dynamic>> deleteArticleReaction(String articleId) async {
    final response = await _dio.delete('/api/v1/articles/$articleId/reaction/');
    if (response.data is Map) {
      final map = response.data as Map;
      if (map['data'] is Map<String, dynamic>) {
        return map['data'] as Map<String, dynamic>;
      }
      return Map<String, dynamic>.from(map);
    }
    return <String, dynamic>{};
  }

  // --- Comments ---
  /// Comment list path: citizen posts (UGC) have their own, an article id
  /// never goes to the UGC one or the other way round.
  static String commentsPath(String id, {bool ugc = false}) =>
      ugc ? '/api/v1/ugc/$id/comments/' : '/api/v1/articles/$id/comments/';

  Future<List<Comment>> getComments(String articleId,
      {String? cursor, int pageSize = 20, bool ugc = false}) async {
    try {
      final response =
          await _dio.get(commentsPath(articleId, ugc: ugc), queryParameters: {
        if (cursor != null && cursor.isNotEmpty) 'cursor': cursor,
        'page_size': pageSize,
      });
      final List data = response.data['data'] as List? ?? [];
      return data
          .map((json) => Comment.fromJson(json as Map<String, dynamic>))
          .toList();
    } catch (e) {
      debugPrint('Failed to fetch comments for article $articleId: $e');
      return [];
    }
  }

  Future<Comment> postComment(String articleId, String content,
      {String? parentId, bool ugc = false}) async {
    final response = await _dio.post(commentsPath(articleId, ugc: ugc), data: {
      'content': content,
      if (parentId != null && parentId.isNotEmpty) 'parent_id': parentId,
    });
    return Comment.fromJson(response.data['data'] as Map<String, dynamic>);
  }

  Future<Comment> editComment(String commentId, String content) async {
    final response =
        await _dio.patch('/api/v1/articles/comments/$commentId/', data: {
      'content': content,
    });
    return Comment.fromJson(response.data['data'] as Map<String, dynamic>);
  }

  Future<bool> deleteComment(String commentId) async {
    final response = await _dio.delete('/api/v1/articles/comments/$commentId/');
    return response.statusCode == 200 || response.statusCode == 204;
  }

  Future<bool> reportComment(String commentId,
      {required String reason, String? notes}) async {
    final response =
        await _dio.post('/api/v1/articles/comments/$commentId/report/', data: {
      'reason': reason,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
    });
    return response.statusCode == 200 || response.statusCode == 201;
  }

  // --- Feeds ---
  Future<ApiResponse<List<UnifiedFeedItem>>> getUnifiedFeed({
    String? cursor,
    int? pageSize,
    String? include,
    String? lang,
    String? category,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
    String scope = 'main',
  }) async {
    // The reader's chosen place unless the caller gave one; never the
    // placeholder, and never an empty value (backend contract).
    final place = AppState.instance.feedPlace;
    state ??= place.state;
    district ??= place.district;
    subdistrict ??= place.subdistrict;
    village ??= place.village;
    final response = await _dio.get('/api/v1/feed/', queryParameters: {
      if (cursor != null) 'cursor': cursor,
      if (pageSize != null) 'page_size': pageSize,
      if (include != null) 'include': include,
      'scope': scope,
      if (lang != null) 'lang': lang,
      if (category != null) 'category': category,
      if (state.isNotEmpty) 'state': state,
      if (district.isNotEmpty) 'district': district,
      if (city != null && city.isNotEmpty) 'city': city,
      if (subdistrict.isNotEmpty) 'subdistrict': subdistrict,
      if (village.isNotEmpty) 'village': village,
    });
    return ApiResponse<List<UnifiedFeedItem>>.fromJson(response.data, (json) {
      if (json is List) {
        return json.map((i) => UnifiedFeedItem.fromJson(i)).toList();
      }
      return <UnifiedFeedItem>[];
    });
  }

  Future<List<LiveNews>> getLiveNews() async {
    try {
      final response = await _dio.get('/api/v1/articles/live/',
          queryParameters: {'lang': AppState.instance.feedLang});
      final List data = response.data['data'] as List? ?? [];
      return data
          .map((i) => LiveNews.fromJson(i as Map<String, dynamic>))
          .toList();
    } catch (_) {
      return [];
    }
  }

  // In-memory feed cache for zero-latency instant article responses
  final Map<String, ApiResponse<List<NewsArticle>>> _feedCache = {};

  void clearFeedCache() {
    _feedCache.clear();
  }

  Future<ApiResponse<List<NewsArticle>>> getNewsFeed({
    String? cursor,
    int? pageSize,
    String? scope,
    String? lang,
    String? category,
    bool? breaking,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
    double? latitude,
    double? longitude,
    bool forceRefresh = false,
  }) async {
    // Generate cache key for initial page
    final isInitial = cursor == null || cursor.isEmpty;
    final cacheKey = [
      scope,
      category,
      lang,
      breaking,
      state,
      district,
      city,
      subdistrict,
      village,
      pageSize,
    ].map((e) => e?.toString() ?? '').join('|');

    // Fast-path: Return cached feed immediately on initial page
    if (isInitial && !forceRefresh && _feedCache.containsKey(cacheKey)) {
      // Fire-and-forget background revalidation
      _fetchFeedFromNetwork(
        cursor: cursor,
        pageSize: pageSize,
        scope: scope,
        lang: lang,
        category: category,
        breaking: breaking,
        state: state,
        district: district,
        city: city,
        subdistrict: subdistrict,
        village: village,
        latitude: latitude,
        longitude: longitude,
      ).then((fresh) {
        _feedCache[cacheKey] = fresh;
      }).catchError((_) {});

      return _feedCache[cacheKey]!;
    }

    final freshResponse = await _fetchFeedFromNetwork(
      cursor: cursor,
      pageSize: pageSize,
      scope: scope,
      lang: lang,
      category: category,
      breaking: breaking,
      state: state,
      district: district,
      city: city,
      subdistrict: subdistrict,
      village: village,
      latitude: latitude,
      longitude: longitude,
    );

    if (isInitial && (freshResponse.data?.isNotEmpty ?? false)) {
      _feedCache[cacheKey] = freshResponse;
    }

    return freshResponse;
  }

  Future<ApiResponse<List<NewsArticle>>> _fetchFeedFromNetwork({
    String? cursor,
    int? pageSize,
    String? scope,
    String? lang,
    String? category,
    bool? breaking,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
    double? latitude,
    double? longitude,
  }) async {
    // Default to a fat response of 25 articles per page for rapid browsing
    //
    // No `?? 'te'`: null must stay null all the way to the query string.
    // Defaulting here is what made every fresh install request Telugu-only
    // and hide English articles before the reader had chosen anything.
    final effectiveLang = lang;
    // Main / no-scope feeds: the reader's chosen place when the caller gave
    // none; empty (not sent) until one is chosen — backend contract.
    final place = AppState.instance.feedPlace;
    final effectiveState =
        state != null ? (state.isNotEmpty ? state : null) : place.state;
    final effectiveDistrict = district != null
        ? (district.isNotEmpty ? district : null)
        : place.district;
    final effectiveCity = city != null
        ? (city.isNotEmpty ? city : null)
        : AppState.instance.feedCity;
    final effectiveSubdistrict = subdistrict != null
        ? (subdistrict.isNotEmpty ? subdistrict : null)
        : place.subdistrict;
    final effectiveVillage =
        village != null ? (village.isNotEmpty ? village : null) : place.village;
    final effectivePageSize = pageSize ?? 25;

    final response = await _dio.get('/api/v1/articles/feed/', queryParameters: {
      if (cursor != null && cursor.isNotEmpty) 'cursor': cursor,
      'page_size': effectivePageSize,
      if (scope != null && scope.isNotEmpty) 'scope': scope,
      // Omitted entirely when null: no lang means all languages, which is
      // what a reader who has not chosen one should get.
      if (effectiveLang != null && effectiveLang.isNotEmpty)
        'lang': effectiveLang,
      if (category != null && category != 'For You' && category != 'Trending')
        'category': category.toLowerCase(),
      if (breaking != null) 'breaking': breaking,
      if (effectiveState != null && effectiveState.isNotEmpty)
        'state': effectiveState,
      if (effectiveDistrict != null && effectiveDistrict.isNotEmpty)
        'district': effectiveDistrict,
      if (effectiveCity != null && effectiveCity.isNotEmpty)
        'city': effectiveCity,
      if (effectiveSubdistrict != null && effectiveSubdistrict.isNotEmpty)
        'subdistrict': effectiveSubdistrict,
      if (effectiveVillage != null && effectiveVillage.isNotEmpty)
        'village': effectiveVillage,
      if (latitude != null) ...{
        'latitude': latitude,
        'lat': latitude,
      },
      if (longitude != null) ...{
        'longitude': longitude,
        'lng': longitude,
        'lon': longitude,
      },
    });
    final parsed =
        ApiResponse<List<NewsArticle>>.fromJson(response.data, (json) {
      if (json is List) {
        return json.map((i) => NewsArticle.fromJson(i)).toList();
      }
      return <NewsArticle>[];
    });

    return parsed;
  }

  Future<ApiResponse<List<NewsArticle>>> getBlogsFeed({String? cursor}) async {
    final response =
        await _dio.get('/api/v1/articles/blogs/', queryParameters: {
      if (cursor != null && cursor.isNotEmpty) 'cursor': cursor,
    });
    return ApiResponse<List<NewsArticle>>.fromJson(response.data, (json) {
      if (json is List) {
        return json.map((i) => NewsArticle.fromJson(i)).toList();
      }
      return <NewsArticle>[];
    });
  }

  // --- TTS (Text to Speech) ---
  Future<Map<String, dynamic>> generateTTS({
    required String content,
    required String language,
    required String objectType,
    required String objectId,
    bool forceRegenerate = false,
  }) async {
    final response = await _dio.post('/api/v1/articles/tts/', data: {
      'content': content,
      'language': language,
      'object_type': objectType,
      'object_id': objectId,
      'force_regenerate': forceRegenerate,
    });
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getTTSStatus(String taskId) async {
    final response = await _dio.get('/api/v1/articles/tts/status/$taskId/');
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<ApiResponse<List<VideoItem>>> getVideoFeed({
    String? cursor,
    int? pageSize,
    String? lang,
    String? scope,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
  }) async {
    final response =
        await _dio.get('/api/v1/articles/video-feed/', queryParameters: {
      if (cursor != null && cursor.isNotEmpty) 'cursor': cursor,
      if (pageSize != null) 'page_size': pageSize,
      if (lang != null) 'lang': lang,
      if (scope != null) 'scope': scope,
      if (state?.isNotEmpty == true) 'state': state,
      if (district?.isNotEmpty == true) 'district': district,
      if (city?.isNotEmpty == true) 'city': city,
      if (subdistrict?.isNotEmpty == true) 'subdistrict': subdistrict,
      if (village?.isNotEmpty == true) 'village': village,
    });
    return ApiResponse<List<VideoItem>>.fromJson(response.data, (json) {
      if (json is List) {
        return json.map((i) => VideoItem.fromJson(i)).toList();
      }
      return <VideoItem>[];
    });
  }

  Future<ApiResponse<List<VideoItem>>> getShortsFeed({
    String? cursor,
    int? pageSize,
    String? lang,
    String? scope,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
  }) async {
    final response =
        await _dio.get('/api/v1/articles/shorts-feed/', queryParameters: {
      if (cursor != null) 'cursor': cursor,
      if (pageSize != null) 'page_size': pageSize,
      if (lang != null) 'lang': lang,
      if (scope != null) 'scope': scope,
      if (state?.isNotEmpty == true) 'state': state,
      if (district?.isNotEmpty == true) 'district': district,
      if (city?.isNotEmpty == true) 'city': city,
      if (subdistrict?.isNotEmpty == true) 'subdistrict': subdistrict,
      if (village?.isNotEmpty == true) 'village': village,
    });
    return ApiResponse<List<VideoItem>>.fromJson(response.data, (json) {
      if (json is List) {
        return json.map((i) => VideoItem.fromJson(i)).toList();
      }
      return <VideoItem>[];
    });
  }

  Future<ApiResponse<List<AdBanner>>> getAds({
    String? zone,
    String? scope,
    String? state,
    String? district,
    String? city,
    String? lang,
    String? areaId,
  }) async {
    return AdRepository.instance.getAds(
      placementZone: zone ?? 'feed',
      scope: scope,
      state: state,
      district: district,
      city: city,
      lang: lang,
      areaId: areaId,
    );
  }

  Future<void> trackAdEvent(String adId, String eventType,
      {String placementZone = 'feed'}) async {
    try {
      await _dio.post('/api/v1/ads/event/', data: {
        'ad_id': adId,
        'event_type': eventType,
        'placement_zone': AdPlacement.canonical(placementZone),
      });
    } catch (e) {
      // Silently fail for analytics tracking
    }
  }

  Future<ApiResponse<List<NewsArticle>>> searchArticles(
    String query, {
    String? lang,
    String? category,
  }) async {
    final r = await search(query, lang: lang, category: category);
    return r.error != null
        ? ApiResponse.error(message: r.error!, fallbackData: <NewsArticle>[])
        : ApiResponse.success(r.results);
  }

  /// `GET /api/v1/search/` — universal, multilingual search: grouped
  /// `sections` plus the legacy article `results` (see [SearchResult]).
  ///
  /// The query goes as typed (Telugu stays UTF-8; Dio URL-encodes it); a
  /// location typed into it is matched by the backend too. Omitting [lang]
  /// searches every language. The location filters are for a reader who
  /// explicitly filters by place, so nothing fills them in by default.
  /// A 401 after the token refresh has already been tried (and failed, so
  /// the reader is now signed out) is retried once as a guest — search
  /// works without login. [cancelToken] drops a request the reader has
  /// already typed past.
  Future<SearchResult> search(
    String query, {
    String? lang,
    String? category,
    int page = 1,
    int pageSize = 20,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
    CancelToken? cancelToken,
  }) async {
    final q = query.trim();
    if (q.length < SearchResult.minQueryLength) {
      return const SearchResult(results: [], suggestions: []);
    }
    for (var attempt = 0;; attempt++) {
      try {
        final response = await _dio.get(
          '/api/v1/search/',
          queryParameters: {
            'q': q,
            // `lang`, not `language` (backend confirmation, Oct 2026).
            if (lang != null && lang.isNotEmpty) 'lang': lang,
            'page': page,
            'page_size': pageSize,
            if (category != null && category.isNotEmpty) 'category': category,
            if (state?.isNotEmpty == true) 'state': state,
            if (district?.isNotEmpty == true) 'district': district,
            if (city?.isNotEmpty == true) 'city': city,
            if (subdistrict?.isNotEmpty == true) 'subdistrict': subdistrict,
            if (village?.isNotEmpty == true) 'village': village,
          },
          cancelToken: cancelToken,
        );
        return SearchResult.parse(response.data);
      } catch (e) {
        final status = _statusOf(e);
        if (status == 401 && attempt == 0) continue;
        return SearchResult(
          results: const [],
          suggestions: const [],
          error: _backendMessage(e) ?? e.toString(),
          errorKind: SearchResult.errorKindFor(status),
        );
      }
    }
  }

  /// HTTP status of a failed call, through the client's error mapping.
  static int? _statusOf(Object e) {
    if (e is DioException) {
      return e.response?.statusCode ??
          (e.error is AppException
              ? (e.error as AppException).statusCode
              : null);
    }
    return e is AppException ? e.statusCode : null;
  }

  /// The backend's own message: `errors`, `errors.detail` or a field error.
  static String? _backendMessage(Object e) {
    final data = e is DioException ? e.response?.data : null;
    if (data is Map && data['errors'] != null) {
      final errors = data['errors'];
      if (errors is String && errors.isNotEmpty) return errors;
      if (errors is Map) {
        for (final key in ['message', 'detail']) {
          final v = errors[key];
          if (v != null && v.toString().isNotEmpty) return v.toString();
        }
        for (final v in errors.values) {
          if (v is List && v.isNotEmpty) return v.first.toString();
          if (v is String && v.isNotEmpty) return v;
        }
      }
    }
    return null;
  }

  Future<List<String>> getTrendingSearches() async {
    try {
      final response = await _dio.get('/api/v1/search/trending/');
      return (response.data['data'] as List).map((e) => e.toString()).toList();
    } catch (_) {
      return [];
    }
  }

  Future<List<String>> getZeroResultsSearches() async {
    try {
      final response = await _dio.get('/api/v1/search/zero-results/');
      return (response.data['data'] as List).map((e) => e.toString()).toList();
    } catch (_) {
      return [];
    }
  }

  // --- Categories ---
  Future<List<Category>> getCategories({String? lang}) async {
    try {
      final effectiveLang = lang ??
          AppState.instance.contentLanguage ??
          (AppState.instance.language == 'Telugu' ? 'te' : 'en');
      final response = await _dio.get('/api/v1/categories/', queryParameters: {
        'lang': effectiveLang,
      });
      return (response.data['data'] as List)
          .map((i) => Category.fromJson(i))
          .toList();
    } catch (_) {
      return [];
    }
  }

  Future<Category> createCategory(Map<String, dynamic> data) async {
    final response = await _dio.post('/api/v1/categories/admin/', data: data);
    return Category.fromJson(response.data['data']);
  }

  Future<Category> updateCategory(
      String slug, Map<String, dynamic> data) async {
    final response =
        await _dio.patch('/api/v1/categories/admin/$slug/', data: data);
    return Category.fromJson(response.data['data']);
  }

  Future<void> deleteCategory(String slug) async {
    await _dio.delete('/api/v1/categories/admin/$slug/');
  }

  // --- Bookmarks ---
  //
  // Bookmark handover: one combined saved list (articles and citizen posts),
  // cursor-paginated by following meta.next exactly, de-duplicated by the
  // bookmark id.

  /// GET /api/v1/bookmarks/ — every page, newest first.
  Future<List<SavedItem>> getBookmarks() async {
    final items = <SavedItem>[];
    final seen = <String>{};
    final visited = <String>{};
    String? next;
    do {
      final response = next == null
          ? await _dio
              .get('/api/v1/bookmarks/', queryParameters: {'page_size': 20})
          : await _dio.get(next);

      final rawData = response.data;
      if (rawData is Map) {
        final rawMap = Map<String, dynamic>.from(rawData);
        if (rawMap['errors'] != null && rawMap['errors'] != false) {
          final parsedError = ApiResponse.fromJson(rawMap, (j) => j);
          if (parsedError.hasErrors) {
            throw ApiException(
                parsedError.errorMessage ?? 'Unable to load saved articles.');
          }
        }
      }

      for (final row in _extractBookmarkList(rawData)) {
        if (row is! Map) continue;
        final item = SavedItem.fromJson(Map<String, dynamic>.from(row));
        final key = item.id.isNotEmpty ? item.id : item.contentId;
        if (key.isNotEmpty && seen.add(key)) items.add(item);
      }

      next = _extractBookmarkNext(rawData);
    } while (next != null && visited.add(next));
    debugPrint('[Bookmark] GET /api/v1/bookmarks/ -> ${items.length} saved '
        '(${items.where((i) => i.isUgc).length} citizen posts)');
    return items;
  }

  static List<dynamic> _extractBookmarkList(dynamic rawData) {
    if (rawData is List) return rawData;
    if (rawData is Map) {
      final map = Map<String, dynamic>.from(rawData);
      final dataField = map['data'];
      if (dataField is List) return dataField;
      if (dataField is Map) {
        final dataMap = Map<String, dynamic>.from(dataField);
        if (dataMap['results'] is List) return dataMap['results'] as List;
        if (dataMap['items'] is List) return dataMap['items'] as List;
        if (dataMap['articles'] is List) return dataMap['articles'] as List;
      }
      if (map['results'] is List) return map['results'] as List;
      if (map['items'] is List) return map['items'] as List;
      if (map['articles'] is List) return map['articles'] as List;
    }
    return const [];
  }

  /// The next page's URL, used exactly as the server sent it (meta.next).
  static String? _extractBookmarkNext(dynamic rawData) {
    if (rawData is! Map) return null;
    final map = Map<String, dynamic>.from(rawData);
    String? next;
    final meta = map['meta'];
    if (meta is Map) next = meta['next']?.toString();
    next ??= map['next']?.toString();
    if (map['data'] is Map) {
      final dataMap = Map<String, dynamic>.from(map['data'] as Map);
      next ??= dataMap['next']?.toString();
    }
    if (next == null || next.trim().isEmpty) return null;
    return next.trim();
  }

  /// POST /api/v1/bookmarks/ — saves an article and never removes one, so it
  /// is safe to repeat (201 new, 200 already saved). Used for every save.
  Future<void> addBookmark(String articleId) async {
    final response =
        await _dio.post('/api/v1/bookmarks/', data: {'article_id': articleId});
    debugPrint('[Bookmark] POST /api/v1/bookmarks/ article_id=$articleId '
        '-> ${response.statusCode}');
    if (response.statusCode != 200 && response.statusCode != 201) {
      throw ApiException('Bookmark failed (${response.statusCode}).');
    }
    final map = response.data;
    if (map is Map && map['errors'] != null && map['errors'] != false) {
      throw ApiException('Bookmark failed.');
    }
  }

  /// DELETE /api/v1/bookmarks/{bookmarkId}/ — the bookmark's own id from the
  /// saved list, not the article or post id. Works for both kinds.
  ///
  /// Returns true on 204, false when the bookmark was already gone (404), so
  /// the caller removes the stale row either way. Throws on anything else.
  Future<bool> deleteBookmark(String bookmarkId) async {
    try {
      final response = await _dio.delete('/api/v1/bookmarks/$bookmarkId/');
      debugPrint('[Bookmark] DELETE /api/v1/bookmarks/$bookmarkId/ '
          '-> ${response.statusCode}');
      return true;
    } on DioException catch (e) {
      if (e.response?.statusCode == 404) {
        debugPrint('[Bookmark] DELETE /api/v1/bookmarks/$bookmarkId/ '
            '-> 404, already gone');
        return false;
      }
      rethrow;
    }
  }

  /// POST /api/v1/bookmarks/toggle/ — flips the server's saved state and
  /// returns what it is now (`data.bookmarked`), or null if an older server
  /// did not say. Throws when the request fails.
  ///
  /// The answer matters: the endpoint is a toggle, so when the app's copy is
  /// stale (already saved on the server) the call *removes* the bookmark.
  /// Ignoring it showed "Saved" for stories missing from the Saved screen.
  Future<bool?> toggleBookmark(String articleId) async {
    final response = await _dio
        .post('/api/v1/bookmarks/toggle/', data: {'article_id': articleId});
    if (response.statusCode != 200 && response.statusCode != 201) {
      throw ApiException('Bookmark toggle failed (${response.statusCode}).');
    }
    if (response.data is Map) {
      final map = response.data as Map;
      if (map['errors'] != null && map['errors'] != false) {
        throw ApiException('Bookmark toggle failed.');
      }
      final data = map['data'];
      if (data is Map && data['bookmarked'] is bool) {
        debugPrint('[Bookmark] POST /api/v1/bookmarks/toggle/ '
            'article_id=$articleId -> ${response.statusCode} '
            'bookmarked=${data['bookmarked']}');
        return data['bookmarked'] as bool;
      }
    }
    debugPrint('[Bookmark] POST /api/v1/bookmarks/toggle/ '
        'article_id=$articleId -> ${response.statusCode}, no bookmarked field');
    return null;
  }

  // --- Contributor / Reporter ---
  Future<Map<String, dynamic>> createArticle(Map<String, dynamic> data,
      {String? thumbnailPath}) async {
    dynamic requestData;

    if (thumbnailPath != null && thumbnailPath.isNotEmpty) {
      // Use Multipart FormData if there's a file upload
      final formDataMap = Map<String, dynamic>.from(data);
      formDataMap['thumbnail_upload'] =
          await MultipartFile.fromFile(thumbnailPath);
      requestData = FormData.fromMap(formDataMap);
    } else {
      // Standard JSON
      requestData = data;
    }

    final response = await _dio.post('/api/v1/articles/', data: requestData);
    return response.data['data'] as Map<String, dynamic>;
  }

  // --- UGC Creation ---

  /// Binds the phone number inside a Firebase ID token to the logged-in
  /// user's UGC profile. The backend verifies the token; the returned
  /// `mobile` (10 digits) is what every later UGC call must send.
  Future<Map<String, dynamic>> verifyFirebasePhone(String idToken) async {
    final response = await _dio.post('/api/v1/ugc/verify-firebase-phone/',
        data: {'id_token': idToken});
    final data = response.data is Map ? response.data['data'] : null;
    return data is Map<String, dynamic> ? data : <String, dynamic>{};
  }

  /// Fallback flow: backend-sent SMS OTP. [phone] must be 10 digits.
  Future<bool> sendOtp(String phone) async {
    final response =
        await _dio.post('/api/v1/ugc/send-otp/', data: {'mobile': phone});
    return response.statusCode == 200;
  }

  /// Fallback flow. True only when the backend reports `verified: true`
  /// (or, for older builds that omit the flag, a 200).
  Future<bool> verifyOtp(String phone, String otp) async {
    final response = await _dio.post('/api/v1/ugc/verify-otp/', data: {
      'mobile': phone,
      'otp': otp,
    });
    final data = response.data is Map ? response.data['data'] : null;
    if (data is Map && data.containsKey('verified')) {
      return data['verified'] == true;
    }
    return response.statusCode == 200;
  }

  Future<ApiResponse<List<UnifiedFeedItem>>> getUgcFeed({
    String? state,
    String? district,
    String? subdistrict,
    String? village,
    String? scope,
    int pageSize = 20,
    String? cursor,
  }) async {
    final Map<String, dynamic> params = {
      'page_size': pageSize,
      // Same language rule as every feed (backend contract): explicit
      // te / en / all, never left to the backend's account default.
      'lang': AppState.instance.feedLang,
      if (cursor != null && cursor.isNotEmpty) 'cursor': cursor,
    };
    // Callers that pass nothing get the reader's chosen place; an empty
    // string means "no location" and is never sent (backend: omitted
    // location = broad feed).
    // Local requests send exactly the level they ask for (a mandal request
    // leaves the village out on purpose), so only main is filled in.
    final place = scope == 'local'
        ? (state: '', district: '', subdistrict: '', village: '')
        : AppState.instance.feedPlace;
    state ??= place.state;
    district ??= place.district;
    subdistrict ??= place.subdistrict;
    village ??= place.village;
    if (state.isNotEmpty) params['state'] = state;
    if (district.isNotEmpty) params['district'] = district;
    if (subdistrict.isNotEmpty) {
      params['subdistrict'] = subdistrict;
    }
    if (village.isNotEmpty) params['village'] = village;
    if (scope != null) params['scope'] = scope;

    // The next page is meta.next, requested exactly as the backend sent it.
    final nextUrl = cursor != null &&
            (cursor.startsWith('http://') ||
                cursor.startsWith('https://') ||
                cursor.startsWith('/'))
        ? cursor
        : null;

    try {
      final response = nextUrl != null
          ? await _dio.get(nextUrl)
          : await _dio.get('/api/v1/ugc/feed/', queryParameters: params);
      final page =
          ApiResponse<List<UnifiedFeedItem>>.fromJson(response.data, (json) {
        if (json is! List) return <UnifiedFeedItem>[];
        return json.map((item) {
          final map = item is Map<String, dynamic> ? item : <String, dynamic>{};
          return UnifiedFeedItem(
            id: map['id']?.toString() ?? '',
            type: map['type']?.toString() ?? 'ugc',
            title: map['title']?.toString() ?? '',
            summary: map['description']?.toString() ?? '',
            thumbnailUrl: map['thumbnail_url']?.toString() ?? '',
            mediaUrl: map['media_url']?.toString() ?? '',
            // The time shown: published_at, so a post approved now does not
            // read "22 hours ago"; created_at only for older records.
            createdAt: DateParser.tryParse(map['published_at']) ??
                DateParser.tryParse(map['created_at']) ??
                DateTime.now(),
            district: map['district']?.toString() ?? '',
            subdistrict: map['subdistrict']?.toString() ?? '',
            village: map['village']?.toString() ?? '',
            state: map['state']?.toString() ?? '',
            priorityScore: map['priority_score'] is num
                ? (map['priority_score'] as num).toInt()
                : 0,
            source: map['source']?.toString() ??
                map['uploader']?.toString() ??
                'UGC',
            trustScore: map['trust_score'] is num
                ? (map['trust_score'] as num).toInt()
                : 50,
            metadata: {
              if (map['metadata'] is Map)
                ...Map<String, dynamic>.from(map['metadata']),
              'media_items': map['media_items'] ?? map['media'],
              'image_urls': map['image_urls'],
              'media_type': map['media_type'],
              'trust_level': map['trust_level'],
              // Engagement state (handover §17.4): counts are global,
              // my_reaction is canonical, is_bookmarked is per account.
              for (final key in const [
                'like_count',
                'dislike_count',
                'my_reaction',
                'is_liked_by_user',
                'is_disliked_by_user',
                'is_bookmarked',
                'share_url',
                'language',
                'uploader_name',
                'author_name',
                // {id, display_name, trust_level}: the uploader shown as
                // the post's name (was dropped here, so Spotlight showed
                // no name).
                'uploader',
              ])
                if (map[key] != null) key: map[key],
            },
          );
        }).toList();
      });
      final next = _extractBookmarkNext(response.data);
      if (next == null) return page;
      return ApiResponse<List<UnifiedFeedItem>>(
        data: page.data,
        meta: page.meta,
        errors: page.errors,
        apiError: page.apiError,
        nextCursor: next,
        statusCode: page.statusCode,
      );
    } catch (e) {
      return ApiResponse.error(
        message: e is AppException ? e.message : e.toString(),
        fallbackData: <UnifiedFeedItem>[],
      );
    }
  }

  /// `GET /api/v1/ugc/{submission_id}/` — one public citizen post (handover
  /// §11), with its engagement state (§17.4). Throws on 404: the post is
  /// missing, unapproved or no longer visible.
  ///
  /// The reader's place goes with it: the backend shows a village, mandal
  /// or district post only to readers in that area, so without it the
  /// detail call answered 404 for posts the feed had just shown.
  Future<NewsArticle> getUgcDetail(String submissionId) async {
    final place = AppState.instance.feedPlace;
    final response =
        await _dio.get('/api/v1/ugc/$submissionId/', queryParameters: {
      'lang': AppState.instance.feedLang,
      if (place.state.isNotEmpty) 'state': place.state,
      if (place.district.isNotEmpty) 'district': place.district,
      if (place.subdistrict.isNotEmpty) 'subdistrict': place.subdistrict,
      if (place.village.isNotEmpty) 'village': place.village,
    });
    final data = response.data is Map ? response.data['data'] : null;
    if (data is! Map) {
      throw ParsingException('Unexpected citizen post payload.');
    }
    return UnifiedFeedItem.fromJson({
      ...Map<String, dynamic>.from(data),
      'type': 'ugc',
    }).toArticle();
  }

  Future<Map<String, dynamic>> submitUgc(Map<String, dynamic> data) async {
    final response = await _dio.post('/api/v1/ugc/submit/',
        data: data,
        options: Options(
            sendTimeout: const Duration(seconds: 60),
            receiveTimeout: const Duration(seconds: 60)));
    return response.data['data'] as Map<String, dynamic>;
  }

  Options _mediaOptions(FormData body) {
    final limit = Duration(seconds: body.length > 10 * 1024 * 1024 ? 180 : 120);
    return Options(sendTimeout: limit, receiveTimeout: limit);
  }

  Future<Map<String, dynamic>> uploadMedia({
    required String submissionId,
    required String mobile,
    required String mediaType,
    required String filePath,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
  }) async {
    final formData = FormData.fromMap({
      'submission_id': submissionId,
      'mobile': mobile,
      'media_type': mediaType,
      'file': await MultipartFile.fromFile(filePath),
    });
    final response = await _dio.post(
      '/api/v1/ugc/upload-media/',
      options: _mediaOptions(formData),
      data: formData,
      onSendProgress: onSendProgress,
      cancelToken: cancelToken,
    );
    return response.data['data'] as Map<String, dynamic>;
  }

  /// Upload multiple media files for one UGC submission in a single request.
  /// Falls back to the single-file `file`/`media_type` shape when there's
  /// only one path, matching the backend contract exactly for both cases.
  Future<Map<String, dynamic>> uploadMediaBatch({
    required String submissionId,
    required String mobile,
    required List<String> filePaths,
    required List<String> mediaTypes,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
  }) async {
    if (filePaths.isEmpty || filePaths.length != mediaTypes.length) {
      throw ArgumentError('Each uploaded file must have a media type.');
    }
    if (filePaths.length == 1) {
      return uploadMedia(
        submissionId: submissionId,
        mobile: mobile,
        mediaType: mediaTypes.first,
        filePath: filePaths.first,
        onSendProgress: onSendProgress,
        cancelToken: cancelToken,
      );
    }
    final files =
        await Future.wait(filePaths.map((p) => MultipartFile.fromFile(p)));
    final formData = FormData.fromMap({
      'submission_id': submissionId,
      'mobile': mobile,
      'media_type': mediaTypes.first,
      'media_types': mediaTypes.join(','),
    });
    // Explicit repeated keys match the backend's getlist('files') contract.
    formData.files.addAll(files.map((file) => MapEntry('files', file)));
    final response = await _dio.post(
      '/api/v1/ugc/upload-media/',
      options: _mediaOptions(formData),
      data: formData,
      onSendProgress: onSendProgress,
      cancelToken: cancelToken,
    );
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getReporterDashboard() async {
    final response = await _dio.get('/api/v1/ugc/reporter/dashboard/');
    return response.data['data'] as Map<String, dynamic>;
  }

  /// `GET /api/v1/ugc/reporter/submissions/{id}/status/` (handover §10).
  Future<SubmissionStatus> getSubmissionStatus(String submissionId) async {
    final response = await _dio
        .get('/api/v1/ugc/reporter/submissions/$submissionId/status/');
    return SubmissionStatus.parse(response.data);
  }

  /// My Submissions, one page. Cursor-paginated (handover §7): the next
  /// page is fetched with the cursor from `meta.next`, never `page=2`.
  /// Throws on failure so callers can tell "none" from "offline".
  Future<({List<ReporterPost> posts, String? nextCursor})>
      getReporterSubmissionsPage({
    String? status,
    String? cursor,
    int pageSize = 20,
    bool requireSubmissionTimestamp = false,
  }) async {
    final query = <String, dynamic>{'page_size': pageSize};
    if (status != null && status.isNotEmpty && status.toLowerCase() != 'all') {
      query['status'] = status.toLowerCase();
    }
    if (cursor != null && cursor.isNotEmpty) query['cursor'] = cursor;
    final response = await _dio.get('/api/v1/ugc/reporter/submissions/',
        queryParameters: query);
    final body = response.data is Map ? response.data as Map : const {};
    final List data = body['data'] is List ? body['data'] as List : const [];
    final meta = body['meta'] is Map ? body['meta'] as Map : const {};
    return (
      posts: data
          .whereType<Map>()
          .where((row) =>
              !requireSubmissionTimestamp ||
              (DateTime.tryParse(row['created_at']?.toString() ?? '') != null &&
                  const {'IMAGE', 'VIDEO'}
                      .contains(row['content_type']?.toString().toUpperCase())))
          .map(_reporterPostFromJson)
          .toList(),
      nextCursor: cursorFrom(meta['next'] ?? meta['next_cursor']),
    );
  }

  /// First page of My Submissions; empty on failure.
  Future<List<ReporterPost>> getReporterSubmissions({
    String? status,
    int pageSize = 20,
  }) async {
    try {
      return (await getReporterSubmissionsPage(
              status: status, pageSize: pageSize))
          .posts;
    } catch (_) {
      return [];
    }
  }

  /// `meta.next` may be a bare cursor or a full URL carrying `?cursor=`.
  static String? cursorFrom(Object? next) {
    final raw = next?.toString().trim() ?? '';
    if (raw.isEmpty || raw == 'null') return null;
    if (raw.startsWith('http') || raw.startsWith('/')) {
      return Uri.tryParse(raw)?.queryParameters['cursor'];
    }
    return raw;
  }

  static ReporterPost reporterPostFromJson(Map json) {
    // reporter_status (pending | published | rejected) is the
    // reporter-facing value; status (PENDING_REVIEW, APPROVED, …) is the
    // fallback for older payloads.
    final raw = (json['reporter_status'] ?? json['status'] ?? '')
        .toString()
        .toLowerCase();
    final postStatus = switch (raw) {
      'approved' => PostStatus.approved,
      'published' => PostStatus.published,
      'rejected' => PostStatus.rejected,
      _ => PostStatus.pending,
    };
    return ReporterPost(
      id: json['id']?.toString() ?? '',
      reporterName: json['uploader']?.toString() ?? 'Me',
      type: json['content_type']?.toString().toUpperCase() == 'VIDEO'
          ? PostType.video
          : PostType.image,
      caption: json['title']?.toString() ?? '',
      category: json['category']?.toString() ?? 'local',
      // Videos get their thumbnail after async processing; until then the
      // thumbnail is "" and the media URL is the better preview.
      mediaUrl: [json['thumbnail_url'], json['media_url']]
          .map((v) => v?.toString() ?? '')
          .firstWhere((v) => v.isNotEmpty, orElse: () => ''),
      status: postStatus,
      submittedAt: DateTime.tryParse(json['created_at']?.toString() ?? '') ??
          DateTime.now(),
      rejectionReason:
          (json['review_note'] ?? json['rejection_reason'])?.toString(),
    );
  }

  static ReporterPost _reporterPostFromJson(Map json) =>
      reporterPostFromJson(json);

  Future<bool> reportUgcSubmission({
    required String submissionId,
    required String reason,
    String? notes,
  }) async {
    final response = await _dio.post('/api/v1/ugc/report/', data: {
      'submission_id': submissionId,
      'reason': reason,
      if (notes != null && notes.isNotEmpty) 'notes': notes,
    });
    return response.statusCode == 200 || response.statusCode == 201;
  }

  // --- Rewards ---
  Future<Map<String, dynamic>> getRewardWallet() async {
    final response = await _dio.get('/api/v1/rewards/wallet/');
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<List<dynamic>> getRewardTransactions({int pageSize = 20}) async {
    final response = await _dio.get('/api/v1/rewards/transactions/',
        queryParameters: {'page_size': pageSize});
    return response.data['data'] as List<dynamic>? ?? [];
  }

  Future<List<dynamic>> getRewardPayouts({int pageSize = 20}) async {
    final response = await _dio.get('/api/v1/rewards/payouts/',
        queryParameters: {'page_size': pageSize});
    return response.data['data'] as List<dynamic>? ?? [];
  }

  /// One cursor page of reward history: pass [nextUrl] (the previous page's
  /// `meta.next`) to continue. Returns the items and the next page's URL,
  /// null when there are no more (meta.count is the page size, not a total).
  Future<({List<dynamic> items, String? next})> getRewardTransactionsPage(
          {String? nextUrl, int pageSize = 20}) =>
      _rewardPage('/api/v1/rewards/transactions/', nextUrl, pageSize);

  /// Cursor page of the user's withdrawal requests; see
  /// [getRewardTransactionsPage].
  Future<({List<dynamic> items, String? next})> getRewardPayoutsPage(
          {String? nextUrl, int pageSize = 20}) =>
      _rewardPage('/api/v1/rewards/payouts/', nextUrl, pageSize);

  Future<({List<dynamic> items, String? next})> _rewardPage(
      String path, String? nextUrl, int pageSize) async {
    final response = nextUrl != null && nextUrl.isNotEmpty
        ? await _dio.get(nextUrl)
        : await _dio.get(path, queryParameters: {'page_size': pageSize});
    final body = response.data;
    final items = body is Map ? body['data'] as List<dynamic>? ?? [] : [];
    final meta = body is Map ? body['meta'] : null;
    final next = meta is Map ? meta['next']?.toString() : null;
    return (items: items, next: (next == null || next.isEmpty) ? null : next);
  }

  Future<Map<String, dynamic>> createRewardPayout(
      Map<String, dynamic> data) async {
    final response = await _dio.post('/api/v1/rewards/payouts/', data: data);
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getRewardPayoutDetails(String payoutId) async {
    final response = await _dio.get('/api/v1/rewards/payouts/$payoutId/');
    return response.data['data'] as Map<String, dynamic>;
  }

  // --- Admin Moderation ---
  // Note: UGC submission moderation (queue/approve/reject/flag/bulk-action/
  // trust/block) now lives entirely in lib/features/admin/ against the
  // real /admin/api/ugc/... endpoints. Only the unrelated article
  // moderation calls below remain here.
  Future<bool> approveArticle(String articleId) async {
    final response = await _dio.post('/admin/api/articles/$articleId/approve/');
    return response.statusCode == 200 || response.statusCode == 201;
  }

  Future<bool> rejectArticle(String articleId, String? reason) async {
    final data = reason != null && reason.isNotEmpty
        ? {'status': 'rejected', 'reason': reason}
        : {'status': 'rejected'};
    final response =
        await _dio.post('/admin/api/articles/$articleId/reject/', data: data);
    return response.statusCode == 200 || response.statusCode == 201;
  }

  // --- Posters ---
  Future<List<dynamic>> getPosters({
    String? category,
    String? lang,
    String? cursor,
    int pageSize = 20,
  }) async {
    final effectiveLang = lang;
    final Map<String, dynamic> params = {
      'page_size': pageSize,
      // Posters match `lang` literally: `all` finds nothing, so "all
      // languages" means no parameter at all (backend confirmed).
      if (effectiveLang != null &&
          effectiveLang.isNotEmpty &&
          effectiveLang.toLowerCase() != 'all')
        'lang': effectiveLang,
    };
    if (category != null) params['category'] = category;
    if (cursor != null) params['cursor'] = cursor;

    try {
      final response =
          await _dio.get('/api/v1/posters/', queryParameters: params);
      return response.data['data'] as List<dynamic>? ?? [];
    } catch (_) {
      return [];
    }
  }

  /// GET /api/v1/posters/{id}/ — a single poster, for deep links and
  /// notification taps. Throws on failure (including 404) so the caller can
  /// tell "gone" from "offline".
  Future<Map<String, dynamic>> getPosterDetail(String posterId) async {
    final response = await _dio.get('/api/v1/posters/$posterId/');
    final payload = response.data is Map
        ? ((response.data as Map)['data'] ?? response.data)
        : response.data;
    if (payload is! Map) {
      throw Exception('Unexpected detail payload format for poster $posterId');
    }
    return Map<String, dynamic>.from(payload);
  }

  // --- Ad Booking ---
  Future<List<dynamic>> getAdAreas() async {
    final response = await _dio.get('/api/v1/ads/areas/');
    return response.data['data'] as List<dynamic>? ?? [];
  }

  Future<Map<String, dynamic>> getAdPricing({
    required String adType,
    String? areaId,
    required int durationDays,
  }) async {
    final response = await _dio.get('/api/v1/ads/pricing/', queryParameters: {
      'ad_type': adType,
      if (areaId != null && areaId.isNotEmpty) 'area_id': areaId,
      'duration_days': durationDays,
    });
    return response.data['data'] as Map<String, dynamic>;
  }

  /// Every bookable package with its price —
  /// `GET /api/v1/ads/pricing/options/`. The booking screen offers exactly
  /// these (no app-side 7/14/30). Returns the raw `data` for
  /// [AdPricingCatalog.parse]; null when the endpoint does not exist (404).
  Future<dynamic> getAdPricingOptions() async {
    try {
      final response = await _dio.get('/api/v1/ads/pricing/options/');
      return response.data is Map ? response.data['data'] : null;
    } on DioException catch (e) {
      if (e.response?.statusCode == 404) return null;
      rethrow;
    }
  }

  Future<Map<String, dynamic>> submitAdBooking(
      Map<String, dynamic> data) async {
    final response = await _dio.post('/api/v1/ads/bookings/', data: data);
    return response.data['data'] as Map<String, dynamic>;
  }

  // --- Notifications ---
  /// GET /api/v1/notifications/inbox/ — cursor-paginated, flat rows
  /// (`id` is the inbox row id, `notification_id` the common one). Follows
  /// `next` for a few pages; the inbox keeps the newest 60 anyway.
  Future<List<AppNotification>> getNotifications({bool? unread}) async {
    final Map<String, dynamic> params = {};
    if (unread != null) params['unread'] = unread;
    final items = <AppNotification>[];
    final seen = <String>{};
    final visited = <String>{};
    try {
      String? next;
      var pages = 0;
      do {
        final response = next == null
            ? await _dio.get('/api/v1/notifications/inbox/',
                queryParameters: params)
            : await _dio.get(next);
        for (final row in _extractBookmarkList(response.data)) {
          if (row is! Map) continue;
          final n = AppNotification.fromJson(Map<String, dynamic>.from(row));
          if (n.id.isNotEmpty && seen.add(n.id)) items.add(n);
        }
        next = _extractBookmarkNext(response.data);
        pages++;
      } while (next != null && visited.add(next) && pages < 3);
    } catch (_) {
      // Keep what loaded; nothing on a failure.
    }
    return items;
  }

  Future<int> getUnreadNotificationCount() async {
    try {
      final response =
          await _dio.get('/api/v1/notifications/inbox/unread-count/');
      return response.data['data']['unread_count'] ?? 0;
    } catch (_) {
      return 0;
    }
  }

  Future<Map<String, dynamic>?> getNotificationDetails(
      String notificationId) async {
    try {
      final response =
          await _dio.get('/api/v1/notifications/inbox/$notificationId/');
      return response.data['data'] as Map<String, dynamic>;
    } catch (_) {
      return null;
    }
  }

  final _readRequests = <(String?, String?, String), Future<bool>>{};
  final _completedReads = <(String?, String?, String)>{};

  Future<bool> markNotificationRead(String inboxId) {
    final app = AppState.instance;
    final key = (app.userId, app.sessionId, inboxId);
    if (!app.isLoggedIn || inboxId.isEmpty || inboxId.startsWith('push_')) {
      return Future.value(false);
    }
    if (_completedReads.contains(key)) return Future.value(true);
    return _readRequests.putIfAbsent(key, () async {
      try {
        await _dio.post(
            '/api/v1/notifications/inbox/${Uri.encodeComponent(inboxId)}/read/',
            data: <String, dynamic>{});
        _completedReads.add(key);
        return true;
      } on DioException catch (e) {
        if (e.response?.statusCode == 404) _completedReads.add(key);
        return false;
      } catch (_) {
        return false;
      } finally {
        _readRequests.remove(key);
        if (_completedReads.length > 200) {
          _completedReads.remove(_completedReads.first);
        }
      }
    });
  }

  // --- Notification Preferences & Subscriptions ---
  Future<Map<String, dynamic>?> getNotificationPreferences() async {
    try {
      final response = await _dio.get('/api/v1/notifications/preferences/');
      return response.data['data'] as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  Future<void> _preferenceTail = Future<void>.value();

  Future<bool> updateNotificationPreferences(Map<String, dynamic> data) {
    final changes = NotificationPreferenceWrite.serialize(data);
    if (changes.isEmpty) return Future.value(true);
    final app = AppState.instance;
    final session = app.sessionId;
    final user = app.userId;
    final device = app.deviceId;
    bool sameAccount() =>
        app.isLoggedIn &&
        app.sessionId == session &&
        app.userId == user &&
        app.deviceId == device &&
        !app.notificationLogoutInProgress;
    final result = _preferenceTail.then((_) async {
      if (!sameAccount()) return false;
      try {
        final response = await _dio.patch('/api/v1/notifications/preferences/',
            data: changes,
            options: Options(extra: {'notificationContext': sameAccount}));
        return sameAccount() &&
            (response.statusCode == 200 || response.statusCode == 204);
      } catch (_) {
        return false;
      }
    });
    _preferenceTail = result.then<void>((_) {});
    return result;
  }

  Future<List<Map<String, dynamic>>> getNotificationSubscriptions() async {
    try {
      final response = await _dio.get('/api/v1/notifications/subscriptions/');
      final List data = response.data['data'] as List? ?? [];
      return data.map((e) => e as Map<String, dynamic>).toList();
    } catch (_) {
      return [];
    }
  }

  Future<bool> createNotificationSubscription(Map<String, dynamic> data) async {
    try {
      final response =
          await _dio.post('/api/v1/notifications/subscriptions/', data: data);
      return response.statusCode == 200 || response.statusCode == 201;
    } catch (_) {
      return false;
    }
  }

  Future<bool> deleteNotificationSubscription(String subscriptionId) async {
    try {
      final response = await _dio
          .delete('/api/v1/notifications/subscriptions/$subscriptionId/');
      return response.statusCode == 200 || response.statusCode == 204;
    } catch (_) {
      return false;
    }
  }

  // --- Admin Notifications (Flow 7) ---
  Future<Map<String, dynamic>> getAdminNotifications({String? status}) async {
    final response =
        await _dio.get('/admin/api/notifications/', queryParameters: {
      if (status != null && status.isNotEmpty) 'status': status,
    });
    return response.data as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> sendAdminNotification(
      Map<String, dynamic> data) async {
    final response =
        await _dio.post('/admin/api/notifications/send/', data: data);
    return response.data as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getAdminNotificationDetail(String id) async {
    final response = await _dio.get('/admin/api/notifications/$id/');
    return response.data['data'] as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> retryAdminNotificationFailed(String id) async {
    final response =
        await _dio.post('/admin/api/notifications/$id/retry-failed/');
    return response.data as Map<String, dynamic>;
  }

  Future<List<dynamic>> getAdminNotificationLogs(
      {required String notificationId, String? status}) async {
    final response =
        await _dio.get('/admin/api/notifications/logs/', queryParameters: {
      'notification': notificationId,
      if (status != null && status.isNotEmpty) 'status': status,
    });
    return (response.data['data'] as List?) ?? [];
  }

  // --- Polls ---
  static const _pollsPath = '/api/v1/polls/';
  final _pollReaders = Expando<PollReader>();
  PollReader? pollReaderOf(Poll poll) => _pollReaders[poll];
  final _pendingVotes = <(PollVoter, String)>{};
  final _unconfirmedVotes = <(PollVoter, String), Object>{};
  final _pollCooldowns = <PollVoter, DateTime>{};
  Future<void>? _installationRepair;

  // Re-register only the existing installation. Polls must not rotate an ID.
  Future<void> _repairPollInstallation(PollReader reader) async {
    if (reader.authenticated ||
        reader.device.isEmpty ||
        reader != currentPollReader) {
      return;
    }
    final repair = _installationRepair ??= () async {
      await registerGuestDevice(deviceId: reader.device, forCredential: true);
    }();
    try {
      await repair;
    } finally {
      if (identical(_installationRepair, repair)) _installationRepair = null;
    }
  }

  Future<Response<dynamic>> _pollRequest(String path, PollReader reader,
      {Map<String, String>? vote}) async {
    if (reader != currentPollReader) {
      throw const PollFailure(PollProblem.readerChanged);
    }
    final now = DateTime.now();
    _pollCooldowns.removeWhere((_, until) => !until.isAfter(now));
    final until = _pollCooldowns[reader.voter];
    if (until != null) {
      throw PollFailure(PollProblem.throttled,
          retryAfter: until.difference(now));
    }
    final options =
        Options(followRedirects: false, extra: {'pollReader': reader});
    try {
      final separator = path.indexOf('?');
      final response = vote == null
          ? await _dio.get(
              separator < 0 ? path : path.substring(0, separator),
              queryParameters: Uri.parse(path).queryParametersAll.map(
                    (key, values) => MapEntry(
                        key, values.length == 1 ? values.single : values),
                  ),
              options: options,
            )
          : await _dio.post(path, options: options, data: vote);
      if (reader != currentPollReader) {
        throw const PollFailure(PollProblem.readerChanged);
      }
      return response;
    } on DioException catch (error) {
      if (reader != currentPollReader) {
        throw const PollFailure(PollProblem.readerChanged);
      }
      final failure = PollFailure.fromDio(error, reader);
      if (failure.retryAfter case final delay?) {
        _pollCooldowns[reader.voter] = DateTime.now().add(delay);
      }
      if (failure.problem == PollProblem.credential && !reader.authenticated) {
        await _repairPollInstallation(reader);
        if (reader != currentPollReader) {
          throw const PollFailure(PollProblem.readerChanged);
        }
      }
      throw failure;
    }
  }

  String? _safePollNext(String? raw) {
    final link = raw == null ? null : Uri.tryParse(raw);
    if (link == null || raw!.trim().isEmpty) return null;
    final base = Uri.parse(_dio.options.baseUrl).resolve(_pollsPath);
    final uri = base.resolveUri(link);
    if (uri.scheme != base.scheme ||
        uri.host != base.host ||
        uri.port != base.port ||
        uri.path != base.path ||
        uri.userInfo.isNotEmpty ||
        uri.hasFragment ||
        uri.queryParametersAll.entries.any((entry) =>
            !const {'page', 'page_size', 'cursor', 'offset', 'limit'}
                .contains(entry.key) ||
            entry.value.length != 1)) {
      return null;
    }
    for (final key in ['page_size', 'limit']) {
      final rawSize = uri.queryParameters[key];
      if (rawSize == null) continue;
      final size = int.tryParse(rawSize);
      if (size == null || size < 1 || size > 100) return null;
    }
    return uri.hasQuery ? '${uri.path}?${uri.query}' : uri.path;
  }

  Future<List<Poll>> getPolls() async {
    final reader = currentPollReader;
    String? next = '$_pollsPath?page_size=20';
    final visited = <String>{};
    final polls = <String, Poll>{};
    try {
      while (next != null && visited.add(next)) {
        final response = await _pollRequest(next, reader);
        final body = response.data;
        final data =
            body is Map && body['errors'] == null ? body['data'] : null;
        if (data is! List) break;
        for (final row in data.whereType<Map<String, dynamic>>()) {
          final poll = Poll.fromJson(row);
          if (poll.id.isNotEmpty && !poll.closed) {
            _pollReaders[poll] = reader;
            polls.putIfAbsent(poll.id, () => poll);
          }
        }
        final meta = body is Map ? body['meta'] : null;
        next = _safePollNext(meta is Map ? meta['next']?.toString() : null);
      }
    } catch (_) {
      // Keep complete pages from this reader when a later page fails.
    }
    return reader == currentPollReader ? polls.values.toList() : const [];
  }

  Future<Poll?> getPollDetails(String pollId) async {
    try {
      return await fetchPollDetail(pollId);
    } on PollFailure {
      return null;
    }
  }

  Future<Poll> fetchPollDetail(String pollId) async {
    final reader = currentPollReader;
    final key = (reader.voter, pollId);
    final unconfirmed = _unconfirmedVotes[key];
    final response = await _pollRequest(
        '$_pollsPath${Uri.encodeComponent(pollId)}/', reader);
    final poll = _pollFromObject(response.data, pollId);
    _pollReaders[poll] = reader;
    if (unconfirmed != null && identical(_unconfirmedVotes[key], unconfirmed)) {
      _unconfirmedVotes.remove(key);
    }
    return poll;
  }

  Poll _pollFromObject(dynamic body, String pollId) {
    final data = body is Map && body['errors'] == null ? body['data'] : null;
    if (data is! Map<String, dynamic> || data['id']?.toString() != pollId) {
      throw const PollFailure(PollProblem.uncertain);
    }
    return Poll.fromJson(data);
  }

  Future<Poll> submitPollVote(String pollId, {required String optionId}) async {
    final legacy = PollOption.isLegacyChoice(optionId);
    if (pollId.isEmpty || (!legacy && !PollOption.isVoteId(optionId))) {
      throw const PollFailure(PollProblem.invalidOption);
    }
    final reader = currentPollReader;
    final key = (reader.voter, pollId);
    if (_unconfirmedVotes.containsKey(key) || !_pendingVotes.add(key)) {
      throw const PollFailure(PollProblem.uncertain);
    }
    var submitted = false;
    try {
      if (!reader.authenticated &&
          (reader.device.isEmpty || reader.secret?.isNotEmpty != true)) {
        await _repairPollInstallation(reader);
        throw PollFailure(reader == currentPollReader
            ? PollProblem.credential
            : PollProblem.readerChanged);
      }
      submitted = true;
      final response = await _pollRequest(
        '$_pollsPath${Uri.encodeComponent(pollId)}/vote/',
        reader,
        vote: {if (legacy) 'choice': optionId else 'option_id': optionId},
      );
      final poll = _pollFromObject(response.data, pollId);
      if (!poll.hasVoted) throw const PollFailure(PollProblem.uncertain);
      _pollReaders[poll] = reader;
      return poll;
    } on PollFailure catch (failure) {
      if (failure.problem == PollProblem.uncertain ||
          failure.problem == PollProblem.duplicate ||
          (submitted && failure.problem == PollProblem.readerChanged)) {
        _unconfirmedVotes[key] = Object();
      }
      rethrow;
    } finally {
      _pendingVotes.remove(key);
    }
  }

  // --- CMS ---
  /// Public CMS page: GET /api/v1/cms/{slug}/ (no login needed).
  ///
  /// Throws on failure (DioException carries the status: 404 = page missing
  /// or inactive, 429 = throttled) so [CmsService] can tell those apart from
  /// being offline. A reply without a data object is treated as not found.
  Future<Map<String, dynamic>> fetchCmsPage(String slug) async {
    final response = await _dio.get('/api/v1/cms/$slug/');
    final body = response.data;
    final data = body is Map ? body['data'] : null;
    if (data is Map<String, dynamic>) return data;
    throw DioException(
      requestOptions: response.requestOptions,
      response: Response(
        requestOptions: response.requestOptions,
        statusCode: 404,
        data: body,
      ),
      type: DioExceptionType.badResponse,
    );
  }

  // --- Quotes / Daily Cards ---
  Future<Map<String, dynamic>?> getRandomQuote(
      {String? lang, bool forceRefresh = false}) async {
    try {
      final effectiveLang = lang;
      final response =
          await _dio.get('/api/v1/quotes/random/', queryParameters: {
        if (effectiveLang != null && effectiveLang.isNotEmpty)
          'lang': effectiveLang,
        if (forceRefresh) 't': DateTime.now().millisecondsSinceEpoch,
      });
      return response.data['data'] as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  // --- Trending Search Keywords ---
  Future<List<String>> getTrendingSearchKeywords({int days = 7}) async {
    try {
      final response = await _dio
          .get('/api/v1/search/trending/', queryParameters: {'days': days});
      final List data =
          response.data['data'] is List ? response.data['data'] : [];
      return data
          .map<String>((item) {
            if (item is Map) {
              return (item['keyword'] ??
                      item['term'] ??
                      item['query'] ??
                      item['title'] ??
                      '')
                  .toString();
            }
            return item.toString();
          })
          .where((k) => k.isNotEmpty)
          .toList();
    } catch (_) {
      return [];
    }
  }
}
