import 'dart:async';
import 'package:in_app_review/in_app_review.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'app_update_service.dart';

enum RatingPrompt { invitation, native }

/// Local to this installation. Neither a store visit nor a completed
/// ReviewManager call tells us whether the reader left a review.
class AppRatingService {
  AppRatingService(
      {DateTime Function()? clock, Future<bool> Function()? launch})
      : _clock = clock ?? DateTime.now,
        _launch = launch ?? AppUpdateService.instance.openPlayStore;

  static final instance = AppRatingService();
  static const _prefix = 'rating.v1.';
  static const _first = '${_prefix}first';
  static const _launches = '${_prefix}launches';
  static const _stories = '${_prefix}stories';
  static const _enough = '${_prefix}enough';
  static const _until = '${_prefix}until';
  static const _native = '${_prefix}native';

  final DateTime Function() _clock;
  final Future<bool> Function() _launch;
  Future<void>? _starting;
  SharedPreferences? _prefs;
  final _seen = <String>{};
  bool _used = false;
  bool _enoughReads = false;
  bool _opening = false;

  Future<void> start() => _starting ??= _init();

  Future<void> _init() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (!prefs.containsKey(_first)) {
        await prefs.setInt(_first, _clock().millisecondsSinceEpoch);
      }
      await prefs.setInt(_launches, (prefs.getInt(_launches) ?? 0) + 1);
      _seen.addAll(prefs.getStringList(_stories) ?? const []);
      _enoughReads = prefs.getBool(_enough) == true || _seen.length >= 30;
      _prefs = prefs;
    } catch (_) {
      // Optional prompts must never prevent startup.
    }
  }

  Future<void> read(String id) async {
    if (_starting == null || id.trim().isEmpty) return;
    await _starting;
    final prefs = _prefs;
    if (prefs == null || _enoughReads || !_seen.add(id)) return;
    _enoughReads = _seen.length >= 30;
    try {
      if (_enoughReads) {
        if (await prefs.setBool(_enough, true)) await prefs.remove(_stories);
        _seen.clear();
      } else {
        await prefs.setStringList(_stories, _seen.toList());
      }
    } catch (_) {}
  }

  RatingPrompt? get due {
    final prefs = _prefs;
    if (prefs == null || _used || _opening || !_enoughReads) return null;
    final now = _clock().millisecondsSinceEpoch;
    if ((prefs.getInt(_launches) ?? 0) < 3 ||
        now - (prefs.getInt(_first) ?? now) <
            const Duration(days: 3).inMilliseconds ||
        now < (prefs.getInt(_until) ?? 0)) {
      return null;
    }
    return prefs.getBool(_native) == true
        ? RatingPrompt.native
        : RatingPrompt.invitation;
  }

  Future<void> _cooldown(int days) async {
    _used = true;
    try {
      final until = _clock().add(Duration(days: days)).millisecondsSinceEpoch;
      final prefs = _prefs;
      if (prefs != null && until > (prefs.getInt(_until) ?? 0)) {
        await prefs.setInt(_until, until);
      }
    } catch (_) {}
  }

  Future<bool> openListing() async {
    if (_opening) return false;
    _opening = true;
    try {
      await _starting;
      if (!await _launch()) return false;
      await _cooldown(90);
      return true;
    } catch (_) {
      return false;
    } finally {
      _opening = false;
    }
  }

  Future<void> offer({
    required bool Function() visible,
    required Future<void> Function() invite,
    Future<bool> Function()? available,
    Future<void> Function()? request,
  }) async {
    final kind = due;
    if (kind == null || !visible()) return;
    _used = true;
    try {
      // Reserve before awaiting Play. A suppressed dialog must never cause
      // a second request or a store redirect on the same visit.
      if (kind == RatingPrompt.native) {
        final supported =
            await (available ?? InAppReview.instance.isAvailable)()
                .timeout(const Duration(seconds: 5));
        if (!visible()) {
          _used = false;
          return;
        }
        await _cooldown(30);
        await _prefs!.setBool(_native, false);
        if (supported && visible()) {
          await (request ?? InAppReview.instance.requestReview)();
        }
      } else {
        final shown = invite();
        await _cooldown(30);
        await _prefs!.setBool(_native, true);
        await shown;
      }
    } catch (_) {
      await _cooldown(30);
    }
  }
}
