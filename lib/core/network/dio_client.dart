import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import '../config/network_config.dart';
import '../errors/app_exception.dart';
import 'network_logger_interceptor.dart';
import 'retry_after.dart';
import '../../models/notification_preference_write.dart';
import '../../state/app_state.dart';
import '../../services/poll_context.dart';

/// Central API Client for VARADHI.
/// Consolidates all network requests, interceptors, timeouts, authentication,
/// atomic token refresh, logging, in-flight deduplication, and structured exceptions.
class ApiClient {
  static final ApiClient _instance = ApiClient._internal();
  factory ApiClient() => _instance;
  static ApiClient get instance => _instance;

  late final Dio dio;
  VoidCallback? onSessionExpired;
  CancelToken? _refreshCancel;
  final _cooldowns = <(int, String, String), DateTime>{};

  void _rememberCooldown(DioException error, int epoch) {
    if (error.response?.statusCode != 429) return;
    final request = error.requestOptions;
    final delay = retryAfter(error.response) ?? const Duration(seconds: 60);
    final key = (epoch, request.method, request.uri.path);
    final until = DateTime.now().add(delay);
    if (_cooldowns[key]?.isAfter(until) != true) _cooldowns[key] = until;
  }

  void cancelRefresh() {
    _refreshCancel?.cancel();
    _refreshInFlight = null;
  }

  static bool accessExpired(String? token) {
    if (token == null || token.trim().isEmpty) return true;
    final parts = token.split('.');
    if (parts.length != 3) return false;
    try {
      final payload = jsonDecode(
          utf8.decode(base64Url.decode(base64Url.normalize(parts[1]))));
      final expiry = payload['exp'];
      return expiry is num &&
          expiry <= DateTime.now().millisecondsSinceEpoch ~/ 1000 + 5;
    } catch (_) {
      return false;
    }
  }

  Future<void> _expireSession() async {
    final app = AppState.instance;
    if (!app.isLoggedIn || app.notificationLogoutInProgress) return;
    await app.logout();
    if (!app.isLoggedIn) onSessionExpired?.call();
  }

  late NetworkConfig _config;

  // Serializes concurrent refresh attempts: refresh token rotation means the
  // old refresh token is blacklisted the moment it's used, so two 401s
  // firing at once must not both try to consume it.
  (String, Future<({String? access, bool rejected})>)? _refreshInFlight;

  // In-flight request deduplication map to prevent redundant concurrent requests
  // triggered by tab switches, widget rebuilds, or rapid navigation.
  final Map<String, Future<Response<dynamic>>> _inFlightRequests = {};

  ApiClient._internal({NetworkConfig? config}) {
    _config = config ?? NetworkConfig();
    _initDio();
  }

  /// Reconfigure the client with a custom NetworkConfig if needed.
  void configure(NetworkConfig config) {
    _config = config;
    _initDio();
  }

  void _initDio() {
    dio = Dio(
      BaseOptions(
        baseUrl: _config.baseUrl,
        connectTimeout: _config.connectTimeout,
        sendTimeout: _config.sendTimeout,
        receiveTimeout: _config.receiveTimeout,
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
      ),
    );

    // 1. Authentication & Device Interceptor
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          final app = AppState.instance;
          final route = options.uri.path;
          if (route == '/api/v1/auth/logout/') {
            // Only the explicitly captured session can authorize revocation.
            return handler.next(options);
          }
          if (options.extra['pollReader'] case final PollReader reader?) {
            if (reader != currentPollReader ||
                (reader.authenticated &&
                    (!app.isLoggedIn ||
                        reader.account != app.userId ||
                        reader.session != app.sessionId)) ||
                (!reader.authenticated && app.isLoggedIn)) {
              return handler.reject(DioException(
                  requestOptions: options, type: DioExceptionType.cancel));
            }
          }
          final epoch = app.authEpoch;
          if (app.notificationLogoutInProgress ||
              options.extra.putIfAbsent('authEpoch', () => epoch) != epoch) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final scope =
              (app.isLoggedIn, app.userId, app.sessionId, app.deviceId);
          final now = DateTime.now();
          _cooldowns.removeWhere(
              (key, until) => key.$1 != epoch || !until.isAfter(now));
          final until = _cooldowns[(epoch, options.method, route)];
          if (until != null) {
            final seconds =
                (until.difference(now).inMilliseconds / 1000).ceil();
            return handler.reject(DioException(
                requestOptions: options,
                type: DioExceptionType.badResponse,
                response: Response(
                    requestOptions: options,
                    statusCode: 429,
                    headers: Headers.fromMap({
                      'retry-after': ['$seconds']
                    }))));
          }
          final active = _refreshInFlight;
          if (active != null &&
              active.$1 == app.refreshToken &&
              app.isLoggedIn) {
            final result = await active.$2;
            if (result.access == null ||
                scope !=
                    (app.isLoggedIn, app.userId, app.sessionId, app.deviceId)) {
              return handler.reject(DioException(
                  requestOptions: options, type: DioExceptionType.cancel));
            }
          }
          if (active == null &&
              app.isLoggedIn &&
              accessExpired(app.authToken) &&
              route != '/api/v1/notifications/guest-device/' &&
              !route.startsWith('/api/v1/auth/login/') &&
              !route.startsWith('/api/v1/auth/register/') &&
              !route.contains('/auth/token/refresh/') &&
              (app.refreshToken?.isNotEmpty ?? false) &&
              options.extra['authRetried'] != true) {
            final refresh = app.refreshToken!;
            final result = await _refreshAccessToken(refresh);
            if (result.rejected &&
                epoch == app.authEpoch &&
                refresh == app.refreshToken) {
              await _expireSession();
            }
            if (result.access == null || accessExpired(result.access)) {
              return handler.reject(DioException(
                  requestOptions: options, type: DioExceptionType.cancel));
            }
          }
          if (app.notificationLogoutInProgress ||
              epoch != app.authEpoch ||
              options.extra.putIfAbsent('authScope', () => scope) != scope) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final notificationContext =
              options.extra['notificationContext'] as bool Function()?;
          if (notificationContext != null && !notificationContext()) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final pollReader = options.extra['pollReader'] as PollReader?;
          if (pollReader != null && pollReader != currentPollReader) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final path = options.uri.path;
          if ((path.startsWith('/api/v1/notifications/') ||
                  path.startsWith('/admin/api/notifications/')) &&
              options.data is Map<String, dynamic>) {
            options.data = NotificationPreferenceWrite.withoutDeliveryLimits(
                options.data as Map<String, dynamic>);
          }
          final guestRegistration =
              path == '/api/v1/notifications/guest-device/';
          final pollRequest = path.startsWith('/api/v1/polls/') &&
              options.uri.origin == Uri.parse(_config.baseUrl).origin;
          final token = guestRegistration || !app.isLoggedIn
              ? null
              : app.authToken?.trim();
          final protected = path == '/api/v1/auth/me/' ||
              path == '/api/v1/notifications/device-token/' ||
              path.startsWith('/api/v1/notifications/inbox/');
          options.headers
              .removeWhere((name, _) => name.toLowerCase() == 'authorization');
          if (token != null && !accessExpired(token)) {
            options.headers['Authorization'] = 'Bearer $token';
          } else if (protected ||
              (pollRequest && app.isLoggedIn) ||
              (app.isLoggedIn &&
                  token != null &&
                  token.isNotEmpty &&
                  !route.contains('/auth/'))) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }

          final deviceId = pollReader?.device ?? AppState.instance.deviceId;
          if (deviceId.isNotEmpty &&
              !options.headers.containsKey('X-Device-ID')) {
            options.headers['X-Device-ID'] = deviceId;
          }
          if ((pollRequest || path == '/api/v1/auth/locations/guest/') &&
              options.uri.origin == Uri.parse(_config.baseUrl).origin) {
            if (pollRequest && pollReader != null) {
              options.headers.remove('X-Installation-Secret');
              options.headers.remove('X-Session-ID');
              if (!pollReader.authenticated) {
                if (pollReader.secret case final secret?
                    when secret.isNotEmpty) {
                  options.headers['X-Installation-Secret'] = secret;
                }
              } else {
                if (pollReader.session case final session?) {
                  options.headers['X-Session-ID'] = session;
                }
              }
            } else if (!app.isLoggedIn) {
              options.headers.remove('Authorization');
              final secret = app.installationSecret;
              if (secret != null && secret.isNotEmpty) {
                options.headers['X-Installation-Secret'] = secret;
              }
            }
          }

          if (!pollRequest || pollReader == null) {
            final sessionId =
                guestRegistration || !app.isLoggedIn ? null : app.sessionId;
            if (sessionId != null && sessionId.isNotEmpty) {
              options.headers['X-Session-ID'] = sessionId;
            } else {
              options.headers.remove('X-Session-ID');
            }
          }
          return handler.next(options);
        },
        onResponse: (response, handler) {
          final request = response.requestOptions;
          if (!request.uri.path.startsWith('/api/v1/analytics/events/') &&
              request.extra.containsKey('authEpoch') &&
              request.extra['authEpoch'] != AppState.instance.authEpoch) {
            return handler.reject(DioException(
                requestOptions: request, type: DioExceptionType.cancel));
          }
          return handler.next(response);
        },
        onError: (DioException e, handler) async {
          final epoch = e.requestOptions.extra['authEpoch'];
          if (epoch is int) _rememberCooldown(e, epoch);
          final notificationContext =
              e.requestOptions.extra['notificationContext'] as bool Function()?;
          if (notificationContext != null && !notificationContext()) {
            return handler.reject(DioException(
                requestOptions: e.requestOptions,
                type: DioExceptionType.cancel));
          }
          final pollReader = e.requestOptions.extra['pollReader'];
          if (pollReader != null && pollReader != currentPollReader) {
            return handler.reject(DioException(
                requestOptions: e.requestOptions,
                type: DioExceptionType.cancel));
          }
          final path = e.requestOptions.path;
          final isAuthEndpoint = path.contains('/auth/login/') ||
              path.contains('/auth/register/') ||
              path.contains('/auth/token/refresh/') ||
              path.contains('/auth/logout/') ||
              path == '/api/v1/notifications/guest-device/';
          // verify-firebase-phone answers 401 when the *Firebase* ID token is
          // bad or from another project. That says nothing about the backend
          // session, so it must not trigger a refresh or — worse — a logout.
          final isFirebaseTokenRejection =
              path.contains('/ugc/verify-firebase-phone/') &&
                  _isFirebaseTokenMessage(e.response?.data);
          final uriPath = e.requestOptions.uri.path;
          final canReplay = const {'GET', 'HEAD', 'OPTIONS', 'PUT', 'DELETE'}
                  .contains(e.requestOptions.method) ||
              uriPath == '/api/v1/notifications/device-token/' ||
              (uriPath.startsWith('/api/v1/notifications/inbox/') &&
                  uriPath.endsWith('/read/')) ||
              uriPath == '/api/v1/analytics/events/bulk/' ||
              uriPath == '/api/v1/analytics/events/';
          final refreshToken = AppState.instance.refreshToken;

          final current = AppState.instance;
          final original = e.requestOptions;
          if (isFirebaseTokenRejection ||
              current.notificationLogoutInProgress ||
              original.extra['authEpoch'] != current.authEpoch ||
              !current.isLoggedIn ||
              original.extra['authRetried'] == true ||
              original.headers['Authorization'] == null ||
              original.extra['authScope'] !=
                  (
                    current.isLoggedIn,
                    current.userId,
                    current.sessionId,
                    current.deviceId
                  )) {
            // fall through to the standard error mapping below
          } else if (e.response?.statusCode == 401 &&
              !isAuthEndpoint &&
              refreshToken != null &&
              refreshToken.isNotEmpty) {
            final app = AppState.instance;
            // A late 401 may refer to the token another request already rotated.
            final refresh =
                original.headers['Authorization'] != 'Bearer ${app.authToken}'
                    ? (access: app.authToken, rejected: false)
                    : await _refreshAccessToken(refreshToken);
            final newAccessToken = refresh.access;
            final sameSession = !app.notificationLogoutInProgress &&
                original.extra['authEpoch'] == app.authEpoch &&
                original.extra['authScope'] ==
                    (app.isLoggedIn, app.userId, app.sessionId, app.deviceId);
            if (notificationContext != null && !notificationContext()) {
              return handler.reject(DioException(
                  requestOptions: e.requestOptions,
                  type: DioExceptionType.cancel));
            }
            if (sameSession &&
                newAccessToken != null &&
                app.authToken == newAccessToken &&
                canReplay) {
              try {
                original.extra['authRetried'] = true;
                final body = original.data;
                if (body is FormData) original.data = body.clone();
                final response = await dio.fetch(original);
                return handler.resolve(response);
              } on DioException catch (retryError) {
                return handler.reject(retryError);
              }
            } else if (sameSession &&
                refresh.rejected &&
                app.refreshToken == refreshToken) {
              debugPrint(
                  'Token refresh failed for ${e.requestOptions.path}. Logging out.');
              await _expireSession();
            }
          } else if (e.response?.statusCode == 401 && !isAuthEndpoint) {
            if (AppState.instance.isLoggedIn) {
              debugPrint(
                  '401 Unauthorized encountered with no refresh token. Logging out.');
              await _expireSession();
            }
          }

          final appError = _mapDioErrorToAppException(e);
          return handler.reject(
            DioException(
              requestOptions: e.requestOptions,
              error: appError,
              type: e.type,
              response: e.response,
              message: appError.message,
            ),
          );
        },
      ),
    );

    // 2. Logging Interceptor (Development Only)
    if (_config.enableLogging) {
      dio.interceptors.add(NetworkLoggerInterceptor());
    }
  }

  /// Exchanges the stored refresh token for a new access token.
  /// Uses an independent Dio instance to avoid recursive interceptor loops.
  Future<({String? access, bool rejected})> _refreshAccessToken(
      String refreshToken) {
    final active = _refreshInFlight;
    if (active != null && active.$1 == refreshToken) return active.$2;
    final app = AppState.instance;
    final scope = (app.isLoggedIn, app.sessionId, app.deviceId);
    final epoch = app.authEpoch;
    final deadline = _cooldowns[(epoch, 'POST', '/api/v1/auth/token/refresh/')];
    if (deadline?.isAfter(DateTime.now()) == true) {
      return Future.value((access: null, rejected: false));
    }
    final cancel = _refreshCancel = CancelToken();

    final Future<({String? access, bool rejected})> future = () async {
      try {
        final rawDio = Dio(
          BaseOptions(
            baseUrl: _config.baseUrl,
            connectTimeout: _config.connectTimeout,
            receiveTimeout: _config.receiveTimeout,
          ),
        );
        rawDio.httpClientAdapter = dio.httpClientAdapter;
        final response = await rawDio
            .post('/api/v1/auth/token/refresh/', cancelToken: cancel, data: {
          'refresh': refreshToken,
          'device_id': scope.$3,
        });
        final data = response.data['data'] as Map<String, dynamic>;
        final newAccess = data['access'] as String?;
        final newRefresh = data['refresh'] as String?;
        if (cancel.isCancelled ||
            app.notificationLogoutInProgress ||
            epoch != app.authEpoch ||
            newAccess == null ||
            newAccess.trim().isEmpty ||
            app.refreshToken != refreshToken ||
            scope != (app.isLoggedIn, app.sessionId, app.deviceId)) {
          return (access: null, rejected: false);
        }
        await app.updateTokensAfterRefresh(newAccess,
            (newRefresh?.trim().isEmpty ?? true) ? null : newRefresh);
        return (access: newAccess, rejected: false);
      } on DioException catch (error) {
        _rememberCooldown(error, epoch);
        final status = error.response?.statusCode;
        return (access: null, rejected: const {400, 401, 403}.contains(status));
      } catch (_) {
        return (access: null, rejected: false);
      }
    }();

    final request = (refreshToken, future);
    _refreshInFlight = request;
    return future.whenComplete(() {
      if (_refreshCancel == cancel) _refreshCancel = null;
      if (_refreshInFlight == request) _refreshInFlight = null;
    });
  }

  // --- Canonical In-flight Request Deduplication ---

  String _generateDeduplicationKey(
      String method, String path, Map<String, dynamic>? queryParams) {
    if (queryParams == null || queryParams.isEmpty) {
      return '$method:$path';
    }
    final sortedKeys = queryParams.keys.toList()..sort();
    final queryString = sortedKeys.map((k) => '$k=${queryParams[k]}').join('&');
    return '$method:$path?$queryString';
  }

  // --- High-Level HTTP Methods With Structured Error Handling ---

  /// Performs a GET request with in-flight deduplication.
  Future<Response<T>> get<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    Options? options,
    CancelToken? cancelToken,
    bool deduplicate = true,
  }) {
    final key =
        '${AppState.instance.authEpoch}:${_generateDeduplicationKey('GET', path, queryParameters)}';

    if (deduplicate && _inFlightRequests.containsKey(key)) {
      final cachedFuture = _inFlightRequests[key]! as Future<Response<T>>;
      return cachedFuture;
    }

    Future<Response<T>> execute() async {
      try {
        return await dio.get<T>(
          path,
          queryParameters: queryParameters,
          options: options,
          cancelToken: cancelToken,
        );
      } on DioException catch (e) {
        throw _unwrapDioException(e);
      }
    }

    final future = execute();

    if (deduplicate) {
      _inFlightRequests[key] = future;
      future.whenComplete(() => _inFlightRequests.remove(key)).ignore();
    }

    return future;
  }

  Future<Response<T>> post<T>(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Options? options,
    CancelToken? cancelToken,
    ProgressCallback? onSendProgress,
  }) async {
    try {
      return await dio.post<T>(
        path,
        data: data,
        queryParameters: queryParameters,
        options: options,
        cancelToken: cancelToken,
        onSendProgress: onSendProgress,
      );
    } on DioException catch (e) {
      throw _unwrapDioException(e);
    }
  }

  Future<Response<T>> put<T>(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Options? options,
    CancelToken? cancelToken,
  }) async {
    try {
      return await dio.put<T>(
        path,
        data: data,
        queryParameters: queryParameters,
        options: options,
        cancelToken: cancelToken,
      );
    } on DioException catch (e) {
      throw _unwrapDioException(e);
    }
  }

  Future<Response<T>> patch<T>(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Options? options,
    CancelToken? cancelToken,
  }) async {
    try {
      return await dio.patch<T>(
        path,
        data: data,
        queryParameters: queryParameters,
        options: options,
        cancelToken: cancelToken,
      );
    } on DioException catch (e) {
      throw _unwrapDioException(e);
    }
  }

  Future<Response<T>> delete<T>(
    String path, {
    dynamic data,
    Map<String, dynamic>? queryParameters,
    Options? options,
    CancelToken? cancelToken,
  }) async {
    try {
      return await dio.delete<T>(
        path,
        data: data,
        queryParameters: queryParameters,
        options: options,
        cancelToken: cancelToken,
      );
    } on DioException catch (e) {
      throw _unwrapDioException(e);
    }
  }

  // --- Exception Mapping Helpers ---

  static bool _isFirebaseTokenMessage(dynamic data) {
    if (data is! Map) return false;
    final errors = data['errors'];
    final message = (errors is Map
            ? (errors['message'] ?? errors['detail'])
            : (data['detail'] ?? data['message']))
        ?.toString()
        .toLowerCase();
    return message != null && message.contains('firebase');
  }

  static AppException _unwrapDioException(DioException e) {
    if (e.error is AppException) {
      return e.error as AppException;
    }
    return _mapDioErrorToAppException(e);
  }

  static AppException _mapDioErrorToAppException(DioException e) {
    switch (e.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.receiveTimeout:
      case DioExceptionType.sendTimeout:
        return TimeoutException();
      case DioExceptionType.connectionError:
        return NetworkException();
      case DioExceptionType.badResponse:
        final code = e.response?.statusCode;
        final data = e.response?.data;
        String? message;
        dynamic details;

        if (data is Map<String, dynamic>) {
          if (data['errors'] is Map) {
            message = data['errors']['message']?.toString() ??
                data['errors']['detail']?.toString();
            details = data['errors'];
          } else if (data['errors'] is List &&
              (data['errors'] as List).isNotEmpty) {
            message = (data['errors'] as List).first.toString();
            details = data['errors'];
          } else if (data['message'] != null) {
            message = data['message'].toString();
          } else if (data['detail'] != null) {
            message = data['detail'].toString();
          }
        }

        if (code == 401) {
          return UnauthorizedException(
              message ?? 'సెషన్ గడువు ముగిసింది. దయచేసి మళ్లీ లాగిన్ అవ్వండి.',
              code,
              details);
        } else if (code == 403) {
          return ForbiddenException(
              message ?? 'ఈ విభాగాన్ని యాక్సెస్ చేయడానికి మీకు అనుమతి లేదు.',
              code,
              details);
        } else if (code == 404) {
          return NotFoundException(
              message ?? 'అభ్యర్థించిన కంటెంట్ కనుగొనబడలేదు.', code, details);
        } else if (code == 422 || (code == 400 && details is Map)) {
          return ValidationException(
            message ?? 'చెల్లని అభ్యర్థన సమాచారం.',
            code ?? 400,
            details is Map<String, dynamic> ? details : null,
            data,
          );
        } else if (code != null && code >= 500) {
          return ServerException(
              message ??
                  'సర్వర్ లోపం సంభవించింది. దయచేసి కాసేపటి తర్వాత ప్రయత్నించండి.',
              code,
              details);
        }

        return ApiException(
            message ?? 'నెట్‌వర్క్ అభ్యర్థన విఫలమైంది.', code, details);

      case DioExceptionType.cancel:
        return ApiException('అభ్యర్థన రద్దు చేయబడింది.');

      default:
        return NetworkException('నెట్‌వర్క్ కనెక్షన్ లోపం సంభవించింది.');
    }
  }
}

/// Backward compatibility alias
typedef CoreDioClient = ApiClient;
