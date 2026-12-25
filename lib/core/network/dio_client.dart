import '../../services/app_build_metadata.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:io' show HttpDate;
import 'package:dio/dio.dart';
import '../config/network_config.dart';
import '../errors/app_exception.dart';
import 'network_logger_interceptor.dart';
import '../../state/app_state.dart';
import '../../services/notification_service.dart';

/// Central API Client for VARADHI.
/// Consolidates all network requests, interceptors, timeouts, authentication,
/// atomic token refresh, logging, in-flight deduplication, and structured exceptions.
class ApiClient {
  static final ApiClient _instance = ApiClient._internal();
  factory ApiClient() => _instance;
  static ApiClient get instance => _instance;

  late final Dio dio;
  late NetworkConfig _config;

  // Serializes concurrent refresh attempts: refresh token rotation means the
  // old refresh token is blacklisted the moment it's used, so two 401s
  // firing at once must not both try to consume it.
  Future<String?>? _refreshInFlight;
  CancelToken? _refreshCancel;
  void cancelRefresh() {
    _refreshCancel?.cancel();
    _refreshInFlight = null;
  }

  static bool expired(String token) {
    try {
      final payload = jsonDecode(utf8
          .decode(base64Url.decode(base64Url.normalize(token.split('.')[1]))));
      final exp = payload['exp'];
      return exp is num &&
          exp * 1000 <= DateTime.now().millisecondsSinceEpoch + 5000;
    } catch (_) {
      return false;
    }
  }

  // Only replay reads, idempotent writes, and explicitly deduplicated posts.
  static bool _canReplay(RequestOptions request) {
    final path = request.uri.path;
    if (_onceOnly(path)) return false;
    if (const {'GET', 'HEAD', 'OPTIONS', 'DELETE', 'PUT'}
        .contains(request.method)) {
      return true;
    }
    if (request.headers['Idempotency-Key']?.toString().trim().isNotEmpty ==
        true) {
      return true;
    }
    if (path == '/api/v1/notifications/device-token/' ||
        (path.startsWith('/api/v1/notifications/inbox/') &&
            path.endsWith('/read/'))) {
      return true;
    }
    final body = request.data;
    if (body is! Map) return false;
    if (path == '/api/v1/analytics/events/bulk/') {
      final events = body['events'];
      return events is List &&
          events.every((e) => e is Map && e['event_id'] != null);
    }
    return (path == '/api/v1/analytics/events/' && body['event_id'] != null) ||
        (path.startsWith('/api/v1/ads/') && body['exposure_id'] != null);
  }

  static bool _onceOnly(String path) => const {
        '/api/v1/ugc/send-otp/',
        '/api/v1/ugc/verify-otp/',
        '/api/v1/ugc/submit/',
        '/api/v1/ugc/upload-media/'
      }.contains(path);
  final _cooldowns = <String, DateTime>{};

  static Duration retryDelay(Response response) {
    final values = response.headers['retry-after'];
    if (values != null && values.isNotEmpty) {
      final value = values.first;
      try {
        final seconds = int.tryParse(value);
        final delay = seconds == null
            ? HttpDate.parse(value).difference(DateTime.now())
            : Duration(seconds: seconds);
        if (delay > Duration.zero) return delay;
      } catch (_) {}
    }
    return const Duration(minutes: 1);
  }

  static String _key(RequestOptions req) =>
      '${req.extra['authEpoch']}:${req.method}:${req.uri.path}';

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
          final path = options.uri.path;
          final guestHome = path.endsWith('/auth/locations/guest/');
          if (guestHome && app.isLoggedIn) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final public = guestHome ||
              path.endsWith('/notifications/guest-device/') ||
              path.endsWith('/auth/token/refresh/') ||
              path.endsWith('/auth/login/') ||
              path.endsWith('/auth/register/') ||
              options.extra['ads_guest'] == true;
          final epoch = options.extra['authEpoch'] ??= app.accountEpoch;
          if (!public &&
              app.isLoggedIn &&
              _refreshInFlight != null &&
              !path.endsWith('/auth/logout/')) {
            final fresh = await _refreshInFlight;
            if (fresh == null || epoch != app.accountEpoch) {
              return handler.reject(DioException(
                  requestOptions: options, type: DioExceptionType.cancel));
            }
          }
          if (app.loggingOut || epoch != app.accountEpoch) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          if (!public && app.hasAccess && expired(app.authToken!)) {
            final refresh = app.refreshToken;
            if (refresh == null || refresh.isEmpty) {
              await app.expireSession();
            } else {
              await _refreshAccessToken(refresh);
            }
            if (!app.hasAccess ||
                epoch != app.accountEpoch ||
                expired(app.authToken!)) {
              return handler.reject(DioException(
                  requestOptions: options,
                  type: DioExceptionType.connectionError));
            }
            options.extra['authRetried'] = true;
          }
          if (path.endsWith('/notifications/device-token/')) {
            final requested = options.method == 'GET'
                ? options.queryParameters['session_id']
                : (options.data is Map ? options.data['session_id'] : null);
            if (requested != null && requested != app.sessionId) {
              return handler.reject(DioException(
                  requestOptions: options, type: DioExceptionType.cancel));
            }
          }
          final protected = path.contains('/notifications/inbox/') ||
              path.endsWith('/notifications/device-token/') ||
              path.endsWith('/auth/me/');
          final authenticated =
              app.hasAccess && !public && epoch == app.accountEpoch;
          if ((protected && !authenticated) ||
              (options.extra['authRetried'] == true && !authenticated)) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }

          final cooldown = _cooldowns[_key(options)];
          if (cooldown != null && cooldown.isAfter(DateTime.now())) {
            return handler.reject(DioException(
                requestOptions: options,
                type: DioExceptionType.badResponse,
                response: Response(
                    requestOptions: options,
                    statusCode: 429,
                    headers: Headers.fromMap({
                      "retry-after": [
                        "${cooldown.difference(DateTime.now()).inSeconds + 1}"
                      ]
                    }))));
          }
          _cooldowns.removeWhere((_, entry) => !entry.isAfter(DateTime.now()));
          final owner = options.extra['growthEpoch'];
          if (owner != null &&
              (!AppState.instance.isLoggedIn ||
                  owner != AppState.instance.accountEpoch)) {
            return handler.reject(DioException(
                requestOptions: options, type: DioExceptionType.cancel));
          }
          final adDevice = options.extra['ads_device_id'];
          if (adDevice != null && adDevice != AppState.instance.deviceId) {
            return handler.reject(DioException(
                requestOptions: options,
                type: DioExceptionType.cancel,
                message: 'Ad installation changed'));
          }
          final token = AppState.instance.authToken;
          final usesPollIdentity =
              options.uri.path.startsWith('/api/v1/polls/') ||
                  options.uri.path == '/api/v1/search/';
          final pollGuest = usesPollIdentity && !AppState.instance.isLoggedIn;
          options.extra['poll_guest'] = pollGuest;
          if (authenticated &&
              !pollGuest &&
              token != null &&
              token.isNotEmpty) {
            options.headers['Authorization'] = 'Bearer ${token.trim()}';
            // Some clients accept every HTTP status and inspect it directly.
            final validate = options.validateStatus;
            if (validate(401)) {
              options.extra['return401'] = true;
              options.validateStatus = (code) => code != 401 && validate(code);
            }
          } else {
            options.headers.remove('Authorization');
          }

          final deviceId = AppState.instance.deviceId;
          if (deviceId.isNotEmpty) {
            options.headers['X-Device-ID'] = deviceId;
          }

          // Poll eligibility must use the existing installation credential.
          if (usesPollIdentity || guestHome) {
            final secret = AppState.instance.installationSecret;
            if (secret != null && secret.isNotEmpty) {
              options.headers['X-Installation-Secret'] = secret;
            } else {
              options.headers.remove('X-Installation-Secret');
            }
          }
          final sessionId = AppState.instance.sessionId;
          if (authenticated && sessionId != null && sessionId.isNotEmpty) {
            options.headers['X-Session-ID'] = sessionId;
          } else {
            options.headers.remove('X-Session-ID');
          }
          return handler.next(options);
        },
        onResponse: (response, handler) {
          final req = response.requestOptions;
          if (req.headers.containsKey('Authorization') &&
              req.extra['authEpoch'] != AppState.instance.accountEpoch) {
            return handler.reject(DioException(
                requestOptions: req, type: DioExceptionType.cancel));
          }
          return handler.next(response);
        },
        onError: (DioException e, handler) async {
          final path = e.requestOptions.path;
          final req = e.requestOptions;
          final app = AppState.instance;
          final auth = req.headers['Authorization'];
          final epoch = req.extra['authEpoch'];
          final status = e.response?.statusCode;
          if (status == 429 &&
              (req.uri.path.startsWith('/api/v1/notifications/') ||
                  _onceOnly(req.uri.path) ||
                  req.uri.path.startsWith('/api/v1/analytics/') ||
                  req.uri.path == '/api/v1/auth/me/')) {
            _cooldowns[_key(req)] = DateTime.now().add(retryDelay(e.response!));
          }
          // Only idempotent reads. Never replay an ad auction or a write here.
          final attempts = req.extra['readRetry'] as int? ?? 0;
          if (req.method == 'GET' &&
              (req.uri.path == '/api/v1/auth/me/' ||
                  req.uri.path == '/api/v1/notifications/inbox/') &&
              const {500, 502, 503, 504}.contains(status) &&
              attempts < 2 &&
              req.extra['authRetried'] != true) {
            await Future<void>.delayed(Duration(milliseconds: 500 << attempts));
            if (app.accountEpoch == epoch &&
                app.hasAccess &&
                req.cancelToken?.isCancelled != true) {
              req.extra['readRetry'] = attempts + 1;
              try {
                return handler.resolve(await dio.fetch(req));
              } on DioException catch (retry) {
                return handler.next(retry);
              } catch (_) {
                return handler.next(e);
              }
            }
          }
          if (e.response?.statusCode == 401 &&
              req.extra['authRetried'] != true &&
              epoch == app.accountEpoch &&
              app.hasAccess &&
              auth != null &&
              !path.contains('/auth/logout/') &&
              !path.contains('/auth/token/refresh/') &&
              !(path.contains('/ugc/verify-firebase-phone/') &&
                  _isFirebaseTokenMessage(e.response?.data))) {
            final refresh = app.refreshToken?.trim();
            String? access;
            if (auth != 'Bearer ${app.authToken?.trim()}') {
              access = app.authToken;
            } else if (refresh != null && refresh.isNotEmpty) {
              access = await _refreshAccessToken(refresh);
            } else {
              await app.expireSession();
            }
            if (_canReplay(req) &&
                access != null &&
                app.hasAccess &&
                epoch == app.accountEpoch) {
              req.extra['authRetried'] = true;
              if (req.extra['growthEpoch'] != null) {
                req.extra['growthRetried'] = true;
              }
              if (req.data is FormData) {
                req.data = (req.data as FormData).clone();
              }
              try {
                return handler.resolve(await dio.fetch(req));
              } on DioException catch (retry) {
                return handler.next(retry);
              } catch (_) {
                return handler.next(e);
              }
            }
          }
          if (e.response?.statusCode == 401 && req.extra['return401'] == true) {
            return handler.resolve(e.response!);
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

  /// Upgrades can retain valid tokens from before session IDs were persisted.
  Future<void> restorePushSession() async {
    final app = AppState.instance;
    final refresh = app.refreshToken;
    if (!app.hasAccess ||
        !app.isLoggedIn ||
        app.loggingOut ||
        refresh == null ||
        refresh.isEmpty) {
      return;
    }
    await _refreshAccessToken(refresh);
  }

  /// Exchanges the stored refresh token for a new access token.
  /// Uses an independent Dio instance to avoid recursive interceptor loops.
  Future<String?> _refreshAccessToken(String refreshToken) {
    if (_refreshInFlight != null) return _refreshInFlight!;

    final app = AppState.instance;
    final epoch = app.accountEpoch;
    bool owns() =>
        epoch == app.accountEpoch &&
        app.isLoggedIn &&
        app.refreshToken == refreshToken;
    final cancel = _refreshCancel = CancelToken();
    final future = () async {
      try {
        final rawDio = Dio(
          BaseOptions(
            baseUrl: _config.baseUrl,
            headers: const {
              'Accept': 'application/json',
              'Content-Type': 'application/json'
            },
            connectTimeout: _config.connectTimeout,
            receiveTimeout: _config.receiveTimeout,
          ),
        );
        rawDio.httpClientAdapter = dio.httpClientAdapter;
        final response = await rawDio
            .post('/api/v1/auth/token/refresh/', cancelToken: cancel, data: {
          ...await appBuildMetadata(),
          'refresh': refreshToken,
          'device_id': AppState.instance.deviceId,
        });
        final data =
            (response.data['data'] ?? response.data) as Map<String, dynamic>;
        final newAccess = data['access'] as String?;
        final newRefresh = data['refresh'] as String?;
        if (newAccess == null || newAccess.trim().isEmpty || !owns()) {
          return null;
        }
        await AppState.instance.updateTokensAfterRefresh(newAccess, newRefresh);
        if (epoch != app.accountEpoch || app.loggingOut) return null;
        final session = data['session_id']?.toString().trim();
        final changed =
            session != null && session.isNotEmpty && session != app.sessionId;
        if (changed) await app.setSessionId(session);
        final credential = data['installation_secret'];
        if (epoch == app.accountEpoch &&
            credential is String &&
            credential.trim().isNotEmpty) {
          await app.setInstallationSecret(credential);
        }
        if (epoch != app.accountEpoch || app.loggingOut) return null;
        if (changed || data['push_sync_required'] == true) {
          // Schedule after the shared refresh completes, never await a nested authenticated call.
          Timer.run(() {
            if (epoch == app.accountEpoch && !app.loggingOut) {
              unawaited(NotificationService.instance.recoverPush(
                  requiredByServer: data['push_sync_required'] == true));
            }
          });
        }
        return newAccess;
      } on DioException catch (e) {
        final status = e.response?.statusCode;
        final payload = e.response?.data;
        final body = payload?.toString().toLowerCase() ?? '';
        final errors = payload is Map ? payload['errors'] : null;
        final message = errors is Map
            ? errors['message']
            : payload is Map
                ? payload['message'] ?? payload['detail']
                : payload;
        final invalidRefresh = message is String &&
            RegExp(r'^invalid refresh token\.?$', caseSensitive: false)
                .hasMatch(message.trim());
        if (owns() &&
            (status == 401 ||
                ((status == 400 || status == 403) &&
                    (invalidRefresh ||
                        body.contains('token_not_valid') ||
                        body.contains('auth_expired') ||
                        body.contains('auth_invalid') ||
                        body.contains('blacklisted') ||
                        body.contains('token is invalid') ||
                        body.contains('token is expired'))))) {
          await app.expireSession();
        }
        return null;
      } catch (_) {
        return null;
      }
    }();

    _refreshInFlight = future;
    return future.whenComplete(() {
      if (identical(future, _refreshInFlight)) {
        _refreshInFlight = null;
        _refreshCancel = null;
      }
    });
  }

  // --- Canonical In-flight Request Deduplication ---

  String _generateDeduplicationKey(
      String method, String path, Map<String, dynamic>? queryParams) {
    method = '${AppState.instance.accountEpoch}:$method';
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
    final key = _generateDeduplicationKey('GET', path, queryParameters);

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
