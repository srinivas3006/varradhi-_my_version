import 'dart:io';

import 'package:dio/dio.dart';
import 'package:package_info_plus/package_info_plus.dart';

import '../core/network/dio_client.dart';
import '../state/app_state.dart';

class FeedbackResult {
  const FeedbackResult(
      {this.reference, this.message, this.fields = const {}, this.statusCode});
  final String? reference;
  final String? message;
  final Map<String, String> fields;
  final int? statusCode;
  bool get submitted => statusCode == 201 && reference != null;
}

/// Public feedback uses normal reader authentication/refresh, never an anonymous retry.
class FeedbackRepository {
  FeedbackRepository(
      {Dio? dio,
      Future<String?> Function()? appVersion,
      DateTime Function()? now})
      : _dio = dio ?? ApiClient.instance.dio,
        _appVersion = appVersion ?? _installedVersion,
        _now = now ?? DateTime.now;
  static final instance = FeedbackRepository();
  static const types = [
    'general',
    'bug',
    'suggestion',
    'content_report',
    'ad_report',
    'account'
  ];
  static const contentTypes = [
    'article',
    'ugc',
    'ad',
    'poster',
    'quote',
    'poll',
    'video'
  ];
  final Dio _dio;
  final Future<String?> Function() _appVersion;
  final DateTime Function() _now;
  DateTime? _retryAt;

  Duration get retryIn {
    final remaining = _retryAt?.difference(_now()) ?? Duration.zero;
    return remaining.isNegative ? Duration.zero : remaining;
  }

  static Future<String?> _installedVersion() async {
    try {
      final info = await PackageInfo.fromPlatform();
      final version = info.buildNumber.isEmpty
          ? info.version
          : '${info.version}+${info.buildNumber}';
      return version.isNotEmpty && version.length <= 50 ? version : null;
    } catch (_) {
      return null; // Optional metadata: never substitute a hardcoded version.
    }
  }

  static String _text(dynamic value) {
    if (value is List) {
      return value.map(_text).where((s) => s.isNotEmpty).join('\n');
    }
    if (value is Map) {
      return value.values.map(_text).where((s) => s.isNotEmpty).join('\n');
    }
    return value?.toString().trim() ?? '';
  }

  FeedbackResult _failure(dynamic body, int? status) {
    final errors = body is Map ? body['errors'] : null;
    final details = errors is Map ? errors['details'] : null;
    final fields = <String, String>{};
    if (details is Map) {
      for (final entry in details.entries) {
        final message = _text(entry.value);
        if (message.isNotEmpty) fields[entry.key.toString()] = message;
      }
    }
    final detail = _text(details);
    final fallback = _text(errors is Map ? errors['message'] : errors);
    return FeedbackResult(
        statusCode: status,
        fields: fields,
        message: detail.isNotEmpty
            ? detail
            : fallback.isNotEmpty
                ? fallback
                : status == 429
                    ? 'Too many requests. Please try again later.'
                    : status == 401
                        ? 'Please sign in again to submit your feedback.'
                        : 'Could not submit feedback. Your text is still here; please try again.');
  }

  Future<FeedbackResult> submit(
      {String type = 'general',
      required String subject,
      required String message,
      String? contentType,
      String? contentId}) async {
    final fields = <String, String>{};
    subject = subject.trim();
    message = message.trim();
    if (!types.contains(type)) fields['type'] = 'Choose a feedback type.';
    if (subject.isEmpty || subject.runes.length > 200) {
      fields['subject'] = 'Enter a subject of 1–200 characters.';
    }
    if (message.isEmpty || message.runes.length > 2000) {
      fields['message'] = 'Enter a message of 1–2,000 characters.';
    }
    if ((contentType == null) != (contentId == null)) {
      fields['content_id'] = 'Provide content_type and content_id together.';
    } else if (contentType != null &&
        (!contentTypes.contains(contentType) ||
            !RegExp(r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$')
                .hasMatch(contentId!))) {
      fields['content_id'] = 'Select valid content using its UUID.';
    }
    final device = AppState.instance.deviceId;
    if (device.isEmpty || device.length > 255) {
      fields['device_id'] =
          'Installation ID is unavailable. Please reopen the app and try again.';
    }
    if (fields.isNotEmpty) {
      return FeedbackResult(
          statusCode: 400, fields: fields, message: fields.values.first);
    }
    if (retryIn > Duration.zero) return _failure(null, 429);
    try {
      final version = await _appVersion();
      if (device != AppState.instance.deviceId) {
        return const FeedbackResult(
            message: 'Installation changed. Please try again.');
      }
      final response = await _dio.post('/api/v1/feedback/',
          data: {
            'type': type,
            'subject': subject,
            'message': message,
            if (version != null && version.isNotEmpty && version.length <= 50)
              'app_version': version,
            if (contentType != null) 'content_type': contentType,
            if (contentId != null) 'content_id': contentId,
          },
          options: Options(headers: {'X-Device-ID': device}));
      final body = response.data;
      final data = body is Map ? body['data'] : null;
      final id = data is Map ? data['id'] : null;
      if (response.statusCode == 201 &&
          body is Map &&
          body['errors'] == null &&
          id is String &&
          id.isNotEmpty) {
        return FeedbackResult(reference: id, statusCode: 201);
      }
      return _failure(body, response.statusCode);
    } on DioException catch (error) {
      final response = error.response;
      if (response?.statusCode == 429) {
        final header = response?.headers.value('retry-after');
        final seconds = int.tryParse(header ?? '');
        DateTime? retryAt;
        if (seconds != null && seconds >= 0) {
          retryAt = _now().add(Duration(seconds: seconds));
        }
        if (retryAt == null && header != null) {
          try {
            retryAt = HttpDate.parse(header);
          } catch (_) {}
        }
        _retryAt = retryAt ?? _now().add(const Duration(seconds: 60));
      }
      return _failure(response?.data, response?.statusCode);
    } catch (_) {
      return _failure(null, null);
    }
  }
}
