import 'dart:convert';
import '../../state/app_state.dart';

class AdRequestContext {
  static String? _identity;
  static int _revision = 0;
  static bool _listening = false;
  static Map<String, String> get location {
    final app = AppState.instance;
    final p = app.feedPlace;
    return {
      for (final e in {
        'state': p.state,
        'district': p.district,
        'city': app.feedCity,
        'subdistrict': p.subdistrict,
        'village': p.village
      }.entries)
        if (cleanPlace(e.value).isNotEmpty) e.key: cleanPlace(e.value),
    };
  }

  static String cleanPlace(String? value) {
    final clean = AppState.cleanPlace(value);
    return const {
      'any',
      'none',
      'n/a',
      'not set',
      'select location',
      'select state',
      'select district',
      'select city',
      'select village',
      'select subdistrict'
    }.contains(clean.toLowerCase())
        ? ''
        : clean;
  }

  // Authentication may change while the installation identity stays the same.
  static void _observe() {
    final current = jsonEncode(
        [AppState.instance.deviceId, AppState.instance.feedLang, location]);
    if (_identity != current) {
      _identity = current;
      ++_revision;
    }
  }

  static String get key {
    if (!_listening) {
      _listening = true;
      AppState.instance.addListener(_observe);
    }
    _observe();
    return jsonEncode([_identity, _revision]);
  }

  static String? language(String? value) {
    final v = value?.trim().toLowerCase();
    return v != null &&
            RegExp(r'^[a-z]{2,3}(-[a-z]{2,4})?$').hasMatch(v) &&
            !const {'all', 'any', 'und', 'mul', 'zxx'}.contains(v)
        ? v
        : null;
  }

  static String? category(String? value) {
    final v = value?.trim().toLowerCase();
    return v != null &&
            !const {'all', 'unknown', 'null', 'none', 'any'}.contains(v) &&
            RegExp(r'^[a-z0-9]+(?:[-_][a-z0-9]+)*$').hasMatch(v)
        ? v
        : null;
  }

  static bool get useGuest {
    final token = AppState.instance.authToken;
    if (!AppState.instance.hasAccess || token == null) return true;
    try {
      final payload = jsonDecode(utf8
          .decode(base64Url.decode(base64Url.normalize(token.split('.')[1]))));
      final exp = payload['exp'];
      return exp is num &&
          DateTime.now().millisecondsSinceEpoch >= exp * 1000 - 5000;
    } catch (_) {
      return false;
    }
  }
}
