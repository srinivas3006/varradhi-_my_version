import 'dart:math' as math;
import '../../models/ad_banner.dart';
import 'ad_exposure_tracker.dart';

/// Only normal, visible forward playback contributes to actual watch time.
class AdVideoMeasurement {
  AdVideoMeasurement(this.ad, {AdExposureTracker? tracker})
      : tracker = tracker ?? AdExposureTracker.instance;
  final AdBanner ad;
  final AdExposureTracker tracker;
  int? _duration;
  int _watch = 0, _position = 0, _lastPosition = 0;
  DateTime? _lastAt, _creditAt;
  int _availableWall = 0;
  bool _playing = false, _mismatch = false, _finished = false;
  final _sent = <String>{};
  int get watchTimeMs => _watch;

  void update(
      {required Duration duration,
      required Duration position,
      required bool playing,
      required bool active,
      bool discontinuity = false,
      DateTime? at}) {
    final now = at ?? DateTime.now();
    final d = duration.inMilliseconds;
    if (ad.adType.toLowerCase() != 'video' ||
        d <= 0 ||
        d > 86400000 ||
        _mismatch) {
      return;
    }
    if (_duration != null && _duration != d) {
      _mismatch = true;
      return;
    }
    _duration = d;
    final p = position.inMilliseconds.clamp(0, d);
    if (discontinuity) {
      _lastAt = now;
      _creditAt = now;
      _availableWall = 0;
      _lastPosition = _position = p;
      _playing = false;
      return;
    }
    final wall = _lastAt == null ? 0 : now.difference(_lastAt!).inMilliseconds;
    final forward = p - _lastPosition;
    final elapsed =
        _creditAt == null ? 0 : now.difference(_creditAt!).inMilliseconds;
    _creditAt = now;
    final duplicatePlayingPosition =
        _playing && playing && active && forward == 0 && wall >= 0;
    if (!_playing ||
        !active ||
        elapsed < 0 ||
        wall < 0 ||
        forward < 0 ||
        forward > wall * 2 + 250) {
      _availableWall = 0;
    } else {
      // Delayed position callbacks can arrive close together. Keep unused
      // active elapsed time, but consume it only for normal forward progress.
      // A still position alone never earns watch time.
      _availableWall = math.min(d - _watch, _availableWall + elapsed);
      final credit = math.min(_availableWall, forward);
      _watch += credit;
      _availableWall -= credit;
    }
    _position = p;
    // Player state notifications can repeat a position between progress ticks.
    // Keep the last progress anchor so these callbacks do not erase elapsed
    // playback time. Pauses, inactivity and discontinuities still reset it.
    if (!duplicatePlayingPosition) _lastAt = now;
    _lastPosition = p;
    _playing = playing && active;
    if (!_playing) _availableWall = 0;
    if (_finished || !tracker.valid(ad)) {
      return;
    }
    if (_watch > 0 && playing && active) _emit('video_start');
    for (final m in {
      25: 'video_25',
      50: 'video_50',
      75: 'video_75',
      90: 'video_complete'
    }.entries) {
      if (p * 100 >= d * m.key && _watch * 100 >= d * m.key) _emit(m.value);
    }
  }

  void _emit(String type) {
    if (!tracker.hasRendered(ad)) {
      return;
    }
    if (!_sent.add(type)) {
      return;
    }
    tracker.event(ad, type, values: {
      'video_duration_ms': _duration,
      'position_ms': _position,
      'watch_time_ms': _watch
    });
  }

  void failed() {
    tracker.event(ad, 'video_error');
  }

  void finish() {
    if (_finished) {
      return;
    }
    _finished = true;
    if (_duration != null && !_mismatch) _emit('video_watch');
  }
}
