import 'dart:async';
import 'dart:io' show HttpDate;
import 'package:dio/dio.dart';
import '../../core/network/dio_client.dart';
import '../../state/app_state.dart';

typedef Json = Map<String, dynamic>;

final _uuid = RegExp(r'^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$',
    caseSensitive: false);
bool validId(Object? id) => id is String && _uuid.hasMatch(id);
int number(Object? value) => int.tryParse('$value') ?? 0;
String? publicStory(Uri? uri) {
  if (uri == null ||
      uri.scheme != 'https' ||
      uri.port != 443 ||
      uri.userInfo.isNotEmpty ||
      !const {'vaaradhinews.com', 'www.vaaradhinews.com'}.contains(uri.host)) {
    return null;
  }
  final parts = uri.pathSegments;
  if ((parts.length != 2 && !(parts.length == 3 && parts.last.isEmpty)) ||
      parts.first != 'ugc' ||
      !validId(parts[1])) {
    return null;
  }
  return parts[1].toLowerCase();
}

Uri? trustedPage(String base, String path, String? next) {
  if (next == null || next.isEmpty) return null;
  final origin = Uri.parse(base);
  final uri = origin.resolve(path).resolve(next);
  if (uri.scheme != 'https' ||
      uri.origin != origin.origin ||
      uri.path != path ||
      uri.userInfo.isNotEmpty ||
      uri.hasFragment) {
    throw const FormatException('Invalid pagination link');
  }
  return uri;
}

class GrowthError implements Exception {
  final String code;
  final int? status;
  final Duration? retry;
  const GrowthError(this.code, {this.status, this.retry});
  bool get hidden =>
      status == 403 || code == 'GROWTH_DISABLED' || code == 'CAMPAIGN_INACTIVE';
  bool get transient =>
      status == 429 || (status ?? 0) >= 500 || code == 'NETWORK';
  factory GrowthError.from(DioException e) {
    final r = e.response;
    final body = r?.data;
    final errors = body is Map ? body['errors'] : null;
    final details = errors is Map ? errors['details'] : null;
    final code = details is Map ? details['error_code'] : null;
    final header = r?.headers.value('retry-after');
    Duration? wait;
    if (r?.statusCode == 429) {
      wait = Duration(seconds: int.tryParse(header ?? '') ?? 60);
      if (header != null && int.tryParse(header) == null) {
        try {
          wait = HttpDate.parse(header).difference(DateTime.now());
        } catch (_) {}
      }
    }
    return GrowthError(code?.toString() ?? (r == null ? 'NETWORK' : 'HTTP'),
        status: r?.statusCode, retry: wait);
  }
}

class GrowthApi {
  GrowthApi({Dio? client})
      : _dio = client ?? ApiClient.instance.dio,
        epoch = AppState.instance.accountEpoch;
  final Dio _dio;
  final int epoch;
  bool get current =>
      AppState.instance.isLoggedIn && epoch == AppState.instance.accountEpoch;
  static const rewards = '/api/v1/rewards/';
  static const referrals = '/api/v1/referrals/';
  static final _pause = <String, DateTime>{};
  static final _shares = <String>{};

  Future<Json> _call(String path,
      {Json? body, Uri? page, bool list = false}) async {
    final key = '$epoch/$path';
    for (var attempt = 0;; attempt++) {
      if (!current) throw const GrowthError('SESSION');
      final until = _pause[key];
      if (until != null && until.isAfter(DateTime.now())) {
        throw GrowthError('LIMIT',
            status: 429, retry: until.difference(DateTime.now()));
      }
      try {
        final r = await _dio.request(page?.toString() ?? path,
            data: body,
            queryParameters: list && page == null ? {'page_size': 20} : null,
            options: Options(
                method: body == null ? 'GET' : 'POST',
                followRedirects: false,
                extra: {'growthEpoch': epoch}));
        if (!current) throw const GrowthError('SESSION');
        final envelope = r.data;
        if (envelope is! Json ||
            (list ? envelope['data'] is! List : envelope['data'] is! Json)) {
          throw const GrowthError('INVALID_RESPONSE');
        }
        return list ? envelope : envelope['data'] as Json;
      } on DioException catch (e) {
        final error = GrowthError.from(e);
        if (error.retry != null) _pause[key] = DateTime.now().add(error.retry!);
        if (body != null ||
            !error.transient ||
            error.retry != null ||
            attempt >= 1) {
          throw error;
        }
        await Future<void>.delayed(const Duration(milliseconds: 650));
      }
    }
  }

  Future<Json> me() => _call('/api/v1/auth/me/');
  Future<Json> dashboard() => _call('${rewards}growth/');
  Future<Json> progress() => _call('${rewards}growth/progress/');
  Future<Json> rules() => _call('${rewards}growth/rules/');
  Future<bool> available() async {
    if (!current) return false;
    try {
      return (await rules())['enabled'] == true;
    } catch (_) {
      return false;
    }
  }

  Future<String> share(String id) async {
    final key = '$epoch/$id';
    if (!validId(id) || !_shares.add(key)) {
      throw const GrowthError('INVALID_STORY');
    }
    try {
      final data =
          await _call('${rewards}share-links/', body: {'submission_id': id});
      final url = data['share_url'];
      final uri = url is String ? Uri.tryParse(url) : null;
      if (data['submission_id'] != id ||
          uri == null ||
          publicStory(uri) != id.toLowerCase() ||
          !validId(uri.queryParameters['ref']) ||
          uri.queryParametersAll.length != 1 ||
          uri.queryParametersAll['ref']!.length != 1 ||
          uri.hasFragment) {
        throw const GrowthError('INVALID_LINK');
      }
      return url as String;
    } finally {
      _shares.remove(key);
    }
  }

  Future<({List<Json> rows, String? next})> page(
      bool history, String? next) async {
    final path = '${rewards}growth/${history ? 'history' : 'stories'}/';
    final result = await _call(path,
        list: true, page: trustedPage(_dio.options.baseUrl, path, next));
    final meta = result['meta'];
    final cursor = meta is Map ? meta['next']?.toString() : null;
    return (
      rows: (result['data'] as List).whereType<Json>().toList(),
      next: cursor?.isEmpty == true ? null : cursor
    );
  }

  Future<Json> status() => _call('${referrals}status/');
  Future<Json> install(Json data) => _call('${referrals}install/', body: data);
  Future<Json> event(String referral, String story, {int? seconds}) =>
      _call('$referrals${seconds == null ? 'open' : 'engagement'}/', body: {
        'referral_id': referral,
        'submission_id': story,
        if (seconds != null) 'active_seconds': seconds,
      });
}
