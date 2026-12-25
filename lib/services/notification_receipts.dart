import 'dart:async';
import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import '../core/config/network_config.dart';
import '../core/network/dio_client.dart';

/// Independent of login and AppState, including in the FCM background isolate.
/// One secure key per event avoids rewriting another isolate's pending list.
class NotificationReceipts {
  NotificationReceipts({Dio? client, this.background = false})
      : _client = client ??
            Dio(BaseOptions(
              baseUrl: NetworkConfig().baseUrl,
              followRedirects: false,
              connectTimeout: const Duration(seconds: 5),
              sendTimeout: const Duration(seconds: 5),
              receiveTimeout: const Duration(seconds: 5),
            ));

  static final instance = NotificationReceipts();
  static const _store = FlutterSecureStorage();
  static const _prefix = 'push_ack_';
  static const _delays = [5, 30, 120, 300];
  final Dio _client;
  final bool background;
  final _sending = <String>{};
  Timer? _timer;
  DateTime? _next;

  Future<void> enqueue(Object? token, String event) async {
    if (token is! String ||
        token.trim().isEmpty ||
        (event != 'opened' && event != 'received')) {
      return;
    }
    final key = '$_prefix${event}_${sha256.convert(utf8.encode(token))}';
    if (!_sending.add(key)) return;
    try {
      final row = <String, dynamic>{
        'receipt_token': token,
        'event': event,
        'created': DateTime.now().millisecondsSinceEpoch,
      };
      try {
        final old = await _store.read(key: key);
        if (old != null) {
          row.addAll(jsonDecode(old) as Map<String, dynamic>);
        } else {
          await _store.write(key: key, value: jsonEncode(row));
        }
      } catch (_) {} // Still attempt delivery if secure storage is unavailable.
      await _send(key, row);
    } catch (_) {
      // Never expose signed credentials through logs or disrupt navigation.
    } finally {
      _sending.remove(key);
    }
  }

  Future<void> flush() async {
    try {
      final pending = await _store.readAll();
      for (final entry in pending.entries) {
        if (!entry.key.startsWith(_prefix) || !_sending.add(entry.key)) {
          continue;
        }
        try {
          await _send(
              entry.key, jsonDecode(entry.value) as Map<String, dynamic>);
        } on FormatException {
          await _store.delete(key: entry.key);
        } finally {
          _sending.remove(entry.key);
        }
      }
    } catch (_) {}
  }

  void _schedule(DateTime due) {
    if (background || (_next != null && !_next!.isAfter(due))) return;
    _timer?.cancel();
    _next = due;
    _timer = Timer(due.difference(DateTime.now()), () {
      _next = null;
      unawaited(flush());
    });
  }

  Future<void> _send(String key, Map<String, dynamic> row) async {
    final now = DateTime.now();
    if (now.difference(DateTime.fromMillisecondsSinceEpoch(row['created'])) >=
        const Duration(days: 30)) {
      await _store.delete(key: key);
      return;
    }
    final due = DateTime.fromMillisecondsSinceEpoch(row['due'] ?? 0);
    if (now.isBefore(due)) {
      _schedule(due);
      return;
    }
    Duration? cooldown;
    try {
      final response = await _client.post('/api/v1/notifications/receipts/',
          data: {'receipt_token': row['receipt_token'], 'event': row['event']});
      final body = response.data;
      if (body is Map &&
          body['data'] is Map &&
          body['data']['acknowledged'] == true) {
        await _store.delete(key: key);
        return;
      }
    } on DioException catch (e) {
      final status = e.response?.statusCode;
      if (status == 429) {
        cooldown = ApiClient.retryDelay(e.response!);
      } else if (status != null && status < 500 && status != 408) {
        await _store.delete(key: key);
        return;
      }
    }
    final attempt = row['attempt'] as int? ?? 0;
    final retry = DateTime.now().add(cooldown ??
        Duration(seconds: _delays[attempt.clamp(0, _delays.length - 1)]));
    row['attempt'] = attempt + 1;
    row['due'] = retry.millisecondsSinceEpoch;
    await _store.write(key: key, value: jsonEncode(row));
    if (attempt < _delays.length) _schedule(retry);
  }
}
