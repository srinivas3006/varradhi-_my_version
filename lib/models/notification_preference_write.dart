import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

/// Fields a reader can change. Delivery limits belong to the server response.
abstract final class NotificationPreferenceWrite {
  static const _switches = {
    'enabled',
    'articles',
    'posters',
    'quotes',
    'ugc',
    'breaking_news',
    'live_news',
    'local_news',
    'sports',
    'politics',
    'entertainment',
    'business',
  };
  static const _times = {
    'quiet_hours_start',
    'quiet_hours_end',
    'snoozed_until'
  };

  static Map<String, dynamic> serialize(Map<String, dynamic> changes) => {
        for (final entry in changes.entries)
          if (_switches.contains(entry.key) && entry.value is bool ||
              entry.key == 'content_language' &&
                  (entry.value == 'en' || entry.value == 'te') ||
              (entry.key == 'timezone' || _times.contains(entry.key)) &&
                  entry.value is String &&
                  (entry.value as String).trim().isNotEmpty ||
              _times.contains(entry.key) && entry.value == null)
            entry.key: entry.value,
      };

  static const _legacyLimits = {
    'max_per_hour',
    'max_per_day',
    'maxPerHour',
    'maxPerDay',
  };

  /// Final safeguard for notification requests, including legacy payloads
  /// handed directly to the shared transport.
  static Map<String, dynamic> withoutDeliveryLimits(
          Map<String, dynamic> body) =>
      _copyWithoutLimits(body) as Map<String, dynamic>;

  static dynamic _copyWithoutLimits(dynamic value) {
    if (value is Map<String, dynamic>) {
      return <String, dynamic>{
        for (final entry in value.entries)
          if (!_legacyLimits.contains(entry.key))
            entry.key: _copyWithoutLimits(entry.value),
      };
    }
    if (value is List) return value.map(_copyWithoutLimits).toList();
    return value;
  }

  /// Clean legacy preference-shaped storage in place, including nested
  /// registration bodies. Preserve other fields and ignore malformed records.
  static Future<void> migrate(SharedPreferences prefs) async {
    for (final key in prefs.getKeys()) {
      if (_legacyLimits.contains(key)) {
        await prefs.remove(key);
        continue;
      }
      final name = key.toLowerCase().replaceAll('_', '');
      if (!(name.startsWith('notificationpreference') ||
          name.startsWith('guestdeviceregistration') ||
          name.startsWith('pendingnotificationpreference'))) {
        continue;
      }
      final raw = prefs.get(key);
      if (raw is String) {
        final clean = _cleanJson(raw);
        if (clean != raw) await prefs.setString(key, clean);
      } else if (raw is List<String>) {
        final clean = raw.map(_cleanJson).toList();
        if (raw.indexed.any((entry) => entry.$2 != clean[entry.$1])) {
          await prefs.setStringList(key, clean);
        }
      }
    }
  }

  static String _cleanJson(String raw) {
    if (!_legacyLimits.any(raw.contains)) return raw;
    try {
      return jsonEncode(_copyWithoutLimits(jsonDecode(raw)));
    } on FormatException {
      return raw;
    }
  }

}
