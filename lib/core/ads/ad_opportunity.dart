import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/widgets.dart';
import '../../models/ad_banner.dart';
import '../../repositories/ad_repository.dart';
import 'ad_request_context.dart';
import 'ad_host_capabilities.dart';
import 'ad_delivery_diagnostics.dart';
import 'ad_exposure_tracker.dart';

/// One host's organic boundaries. At most one network decision is in flight;
/// the current parent is probed by default. A negative decision
/// is held briefly, while transient failures get one bounded retry. Recovery
/// requires a genuine later opportunity; there is no background polling.
class AdOpportunity extends ChangeNotifier {
  AdOpportunity(this.host,
      {AdRepository? repository,
      Future<void> Function(Duration)? wait,
      DateTime Function()? now,
      bool Function()? active})
      : repository = repository ?? AdRepository.instance,
        _wait = wait,
        _now = now ?? DateTime.now,
        active = active ?? _foreground;
  static bool _foreground() =>
      WidgetsBinding.instance.lifecycleState == null ||
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
  final AdHostCapabilities host;
  final AdRepository repository;
  final Future<void> Function(Duration)? _wait;
  final DateTime Function() _now;
  final Map<Timer, Completer<void>> _timers = {};
  Future<void> _pause(Duration duration) {
    final custom = _wait;
    if (custom != null) return custom(duration);
    final done = Completer<void>();
    late Timer timer;
    timer = Timer(duration, () {
      _timers.remove(timer);
      done.complete();
    });
    _timers[timer] = done;
    return done.future;
  }

  void _cancelTimers() {
    for (final entry in _timers.entries) {
      entry.key.cancel();
      entry.value.complete();
    }
    _timers.clear();
  }

  final bool Function() active;
  final Map<int, AdBanner> offers = {};
  final Set<int> _attempted = {};
  final Map<int, DateTime> _retryable = {};
  final Map<int, int> _failures = {};
  String? _context;
  int _generation = 0, _latest = 0;
  int get generation => _generation;
  int _retiredThrough = 0;
  @visibleForTesting
  int get retainedBoundaryCount => _attempted.length;
  bool _busy = false, _disposed = false;
  Future<void> Function()? _queuedProbe;

  // Several list rows can be visible together. A pager can coalesce to its
  // latest page, but doing that in a list skips server-due content indices.
  final _visible = <int, Future<void> Function()>{};
  bool _draining = false;

  void probeVisible(int index, int total,
      {required bool Function() stillVisible,
      String? language,
      String? category,
      bool revisit = false}) {
    if (_disposed || !active() || !stillVisible()) return;
    if (_context != AdRequestContext.key) reset();
    final generation = _generation;
    _visible[index] = () async {
      if (_disposed ||
          generation != _generation ||
          _context != AdRequestContext.key ||
          !stillVisible()) {
        return;
      }
      await probe(index, total,
          language: language, category: category, revisit: revisit);
    };
    if (!_draining) unawaited(_drainVisible());
  }

  Future<void> _drainVisible() async {
    _draining = true;
    try {
      while (!_disposed && _visible.isNotEmpty) {
        final next = _visible.remove(_visible.keys.first)!;
        await next();
      }
    } finally {
      _draining = false;
    }
  }

  void reset() {
    if (_disposed) return;
    ++_generation;
    _cancelTimers();
    _visible.clear();
    _attempted.clear();
    _retryable.clear();
    _failures.clear();
    offers.clear();
    _context = AdRequestContext.key;
    _latest = 0;
    _retiredThrough = 0;
    _queuedProbe = null;
    AdDeliveryDiagnostics.record(
        stage: 'generation_reset',
        host: host.id,
        placement: host.zone,
        generation: _generation);
    notifyListeners();
  }

  Future<void> probe(int seen, int total,
      {String? language,
      String? category,
      String? scope,
      bool prefetch = false,
      bool revisit = false}) async {
    if (_disposed || !active() || seen < 1 || seen > total) return;
    if (_context != AdRequestContext.key) reset();
    if (seen <= _retiredThrough) return;
    offers.removeWhere((index, ad) {
      final fresh = ad.isFresh(_now());
      if (fresh && !AdExposureTracker.instance.isRejected(ad)) return false;
      _attempted.remove(index);
      _retryable.remove(index);
      _failures.remove(index);
      AdDeliveryDiagnostics.record(
          stage: fresh ? 'offer_invalidated' : 'offer_expired',
          host: host.id,
          placement: host.zone,
          generation: _generation,
          contentIndex: index);
      return true;
    });
    // A compact high-water mark preserves reverse dedup without retaining an
    // unbounded set for a long feed. Retired boundaries cannot be reissued.
    if (seen - 128 > _retiredThrough) {
      _retiredThrough = seen - 128;
      _attempted.removeWhere((index) => index <= _retiredThrough);
      _retryable.removeWhere((index, _) => index <= _retiredThrough);
      _failures.removeWhere((index, _) => index <= _retiredThrough);
      offers.removeWhere((index, _) => index <= _retiredThrough);
    }
    _latest = seen;
    // A reader returning to an empty slot can ask the server immediately.
    // Never invalidate a delivered exposure or a transport backoff here.
    if (revisit &&
        !_failures.containsKey(seen) &&
        _retryable.remove(seen) != null) {
      _attempted.remove(seen);
    }
    if (_busy) {
      _queuedProbe = () => probe(seen, total,
          language: language,
          category: category,
          scope: scope,
          prefetch: prefetch);
      return;
    }
    _busy = true;
    final generation = _generation;
    final context = _context;
    try {
      for (var index = seen;
          index <= seen + (prefetch ? 1 : 0) && index <= total;
          index++) {
        if (_disposed ||
            generation != _generation ||
            context != AdRequestContext.key ||
            _latest > index) {
          return;
        }
        final retryAt = _retryable[index];
        if (retryAt != null) {
          if (_now().isBefore(retryAt)) continue;
          _retryable.remove(index);
          _attempted.remove(index);
        }
        if (!_attempted.add(index)) continue;
        bool abandoned() {
          if (_disposed ||
              generation != _generation ||
              context != AdRequestContext.key) {
            return true;
          }
          if (active() && _latest <= index) return false;
          // A response discarded while scrolling has never filled this slot.
          _attempted.remove(index);
          return true;
        }

        for (var attempt = 0; attempt < 2; attempt++) {
          if (abandoned()) return;
          final response = await repository.decision(
              host: host,
              placementZone: host.zone,
              slot: host.id,
              contentIndex: index,
              lang: language,
              category: category,
              scope: scope,
              adType: host.adType);
          if (abandoned()) return;
          final status = response.statusCode;
          final transient = response.hasErrors &&
              (status == null || status == 429 || status >= 500);
          if (transient && attempt == 0) {
            // Repository also honors the server-wide Retry-After gate.
            await _pause(const Duration(seconds: 1));
            continue;
          }
          if (transient) {
            AdDeliveryDiagnostics.record(
                stage: 'retry_waiting_for_trigger',
                host: host.id,
                placement: host.zone,
                generation: generation,
                contentIndex: index,
                httpStatus: status);
            // No polling timer: only another genuine visibility/resume/refresh
            // trigger may retry after backoff.
            final failures = (_failures[index] ?? 0) + 1;
            _failures[index] = failures;
            var until = _now().add(
                Duration(seconds: math.min(30, 1 << math.min(failures, 5))));
            final serverUntil = repository.retryAt;
            if (serverUntil != null && serverUntil.isAfter(until)) {
              until = serverUntil;
            }
            _retryable[index] = until;
          } else {
            _retryable.remove(index);
            _failures.remove(index);
          }
          final ad = response.data?.firstOrNull;
          if (ad != null &&
              ad.isFresh(_now()) &&
              host.accepts(ad) &&
              !AdExposureTracker.instance.isRejected(ad)) {
            offers[index] = ad;
            notifyListeners();
          } else if (!transient) {
            // Inventory/caps can change while the reader remains in this feed.
            // A successful empty decision is not permanent eligibility state.
            _retryable[index] = _now().add(const Duration(seconds: 60));
          }
          break;
        }
      }
    } finally {
      _busy = false;
      final next = _queuedProbe;
      _queuedProbe = null;
      if (!_disposed && next != null) unawaited(next());
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _visible.clear();
    _queuedProbe = null;
    ++_generation;
    _cancelTimers();
    super.dispose();
  }
}
