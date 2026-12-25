import 'dart:io' show HttpDate;
import 'package:dio/dio.dart';

Duration? retryAfter(Response<dynamic>? response) {
  final value = response?.headers['retry-after']?.firstOrNull?.trim();
  if (value == null) return null;
  final seconds = int.tryParse(value);
  if (seconds != null && seconds >= 0 && seconds <= 2147483647) {
    return Duration(seconds: seconds);
  }
  try {
    final remaining = HttpDate.parse(value).difference(DateTime.now());
    if (remaining > Duration.zero) {
      return Duration(seconds: (remaining.inMilliseconds / 1000).ceil());
    }
  } catch (_) {}
  return null;
}
