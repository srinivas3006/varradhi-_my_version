import 'dart:async';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/widgets.dart';
import '../../models/ad_banner.dart';
import '../network/dio_client.dart';
import '../../state/app_state.dart';
import 'ad_request_context.dart';

class _Exposure {
  _Exposure(this.ad);
  final AdBanner ad;
  Future<void> tail = Future.value();
  Future<bool>? impression;
  bool rendered = false,
      acknowledged = false,
      invalid = false,
      clicking = false;
  int inFlight = 0;
  DateTime? retryAt;
  final payloads = <String, Map<String, dynamic>>{};
  Uri? clickedDestination;
  final queued = <String>{};
  final sent = <String>{};
}

/// Private in-memory offers; each exposure owns one serial event/click queue.
class AdExposureTracker extends ChangeNotifier with WidgetsBindingObserver {
  static const maxTransportAttempts = 3;
  static const maxRecoveryRounds = 3;
  static const maxAutomaticEventAttempts =
      maxTransportAttempts * maxRecoveryRounds;
  AdExposureTracker(
      {Dio? dio,
      DateTime Function()? now,
      Future<void> Function(Duration)? wait})
      : _dio = dio,
        now = now ?? DateTime.now,
        _wait = wait ?? ((d) => Future<void>.delayed(d));
  static final instance = AdExposureTracker().._observe();
  void _observe() => WidgetsBinding.instance.addObserver(this);
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(flush());
  }

  final Dio? _dio;
  final DateTime Function() now;
  final Future<void> Function(Duration) _wait;
  final _offers = <String, _Exposure>{};
  bool valid(AdBanner ad, [String? zone]) =>
      ad.isFresh(now()) &&
      ad.deliveryDeviceId.isNotEmpty &&
      ad.deliveryDeviceId == AppState.instance.deviceId &&
      ad.deliveryContextKey == AdRequestContext.key &&
      (zone == null || ad.placementZone == zone) &&
      (_offers[ad.exposureId] == null || _same(_offers[ad.exposureId]!.ad, ad)) &&
      !(_offers[ad.exposureId]?.invalid ?? false);
  bool acknowledged(AdBanner ad) =>
      _offers[ad.exposureId]?.acknowledged ?? false;
  bool hasRendered(AdBanner ad) => _offers[ad.exposureId]?.rendered ?? false;
  /// A terminal event rejection can precede the offer's advertised expiry.
  bool isRejected(AdBanner ad) => _offers[ad.exposureId]?.invalid ?? false;
  @visibleForTesting
  int get retainedCount => _offers.length;
  void prune() {
    _offers.removeWhere((_, e) =>
        e.inFlight == 0 &&
        (!e.ad.isFresh(now()) ||
            e.ad.deliveryDeviceId != AppState.instance.deviceId ||
            e.ad.deliveryContextKey != AdRequestContext.key));
  }

  _Exposure _entry(AdBanner ad) {
    prune();
    return _offers.putIfAbsent(ad.exposureId, () => _Exposure(ad));
  }

  bool _same(AdBanner a, AdBanner b) =>
      a.id == b.id &&
      a.presentation == b.presentation &&
      (a.faces == null ? b.faces == null : a.faces!.sameAs(b.faces)) &&
      a.imageUrl == b.imageUrl &&
      a.videoUrl == b.videoUrl &&
      a.destinationUrl == b.destinationUrl &&
      a.placementZone == b.placementZone &&
      a.deliveryDeviceId == b.deliveryDeviceId &&
      a.variantId == b.variantId &&
      a.exposureExpiresAt == b.exposureExpiresAt &&
      a.deliveryContextKey == b.deliveryContextKey;

  Future<bool> rendered(AdBanner ad) {
    if (!valid(ad)) {
      return Future.value(false);
    }
    final e = _entry(ad);
    if (!_same(e.ad, ad)) {
      return Future.value(false);
    }
    e.rendered = true;
    final pending = e.impression ??= _enqueue(e, 'impression', const {});
    // Recover retained immutable dependents after the same real render, never
    // by inventing another impression or replacing the exposure.
    for (final item in e.payloads.entries.toList()) {
      if (item.key != 'impression' && !e.sent.contains(item.key)) {
        _enqueue(e, item.key, item.value);
      }
    }
    return pending;
  }

  Future<bool> event(AdBanner ad, String type,
      {Map<String, dynamic> values = const {}}) {
    if (!valid(ad)) {
      return Future.value(false);
    }
    final e = _entry(ad);
    if (!_same(e.ad, ad)) {
      return Future.value(false);
    }
    if (type == 'impression') {
      return rendered(ad);
    }
    if (!const {
      'viewability',
      'skip',
      'dismiss',
      'hide',
      'video_start',
      'video_25',
      'video_50',
      'video_75',
      'video_complete',
      'video_error',
      'video_watch'
    }.contains(type)) {
      return Future.value(false);
    }
    if (type.startsWith('video_') && ad.adType.toLowerCase() != 'video') {
      return Future.value(false);
    }
    if (type != 'video_error' && !e.rendered) {
      return Future.value(false);
    }
    if (e.rendered && !e.acknowledged && e.impression == null) rendered(ad);
    for (final pending in e.payloads.entries.toList()) {
      if (!e.sent.contains(pending.key)) {
        _enqueue(e, pending.key, pending.value);
      }
    }
    return _enqueue(e, type, Map.unmodifiable(values));
  }

  Future<bool> _enqueue(_Exposure e, String type, Map<String, dynamic> values) {
    if (!e.queued.add(type)) {
      return Future.value(e.sent.contains(type));
    }
    final result = Completer<bool>();
    final payload = e.payloads.putIfAbsent(
        type,
        () => Map<String, dynamic>.unmodifiable({
              'tracking_version': 2,
              'ad_id': e.ad.id,
              'exposure_id': e.ad.exposureId,
              'placement_zone': e.ad.placementZone,
              'event_type': type,
              ...values,
            }));
    e.inFlight++;
    e.tail = e.tail.then((_) async {
      var accepted = false;
      try {
        final earlierPending = e.payloads.keys
            .takeWhile((key) => key != type)
            .any((key) => key != 'video_error' && !e.sent.contains(key));
        if (valid(e.ad) &&
            (type == 'impression' ||
                type == 'video_error' ||
                (e.acknowledged && !earlierPending))) {
          Map? data;
          // Three bounded send rounds; a round has three transport attempts.
          // Dependents stay behind the impression throughout recovery.
          for (var round = 0; round < maxRecoveryRounds; round++) {
            data = await _send(e, '/api/v1/ads/event/', payload);
            if (data?['recorded'] is bool || !valid(e.ad)) break;
            final delay = Duration(
                milliseconds:
                    (4000 << round) + e.ad.exposureId.hashCode.abs() % 251);
            if (round == maxRecoveryRounds - 1 ||
                !now()
                    .add(delay + const Duration(seconds: 5))
                    .isBefore(e.ad.exposureExpiresAt!)) {
              break;
            }
            await _wait(delay);
          }
          accepted = data?['recorded'] is bool;
          if (accepted) {
            e.sent.add(type);
            if (type == 'impression') e.acknowledged = true;
          }
        }
      } finally {
        --e.inFlight;
        if (!accepted && !e.invalid) {
          e.queued.remove(type);
          if (type == 'impression') e.impression = null;
        }
        result.complete(accepted);
      }
    });
    return result.future;
  }

  Future<Uri?> click(AdBanner ad) async {
    if (!valid(ad) || !ad.hasDestination) {
      return null;
    }
    final e = _entry(ad);
    if (!_same(e.ad, ad) || e.clicking || !e.rendered) {
      return null;
    }
    if (e.clickedDestination != null) {
      return e.clickedDestination;
    }
    e.clicking = true;
    if (!e.acknowledged && e.impression == null) rendered(ad);
    final done = Completer<Uri?>();
    e.tail = e.tail.then((_) async {
      Uri? destination;
      try {
        if (valid(ad) && e.acknowledged) {
          final data = await _send(
              e, '/api/v1/ads/click-through/', {'exposure_id': ad.exposureId});
          if (data?['recorded'] is bool) {
            final uri =
                Uri.tryParse(data?['destination_url']?.toString() ?? '');
            if (uri != null &&
                const {'http', 'https'}.contains(uri.scheme) &&
                uri.host.isNotEmpty) {
              destination = uri;
              e.clickedDestination = uri;
            }
          }
        }
      } finally {
        e.clicking = false;
        done.complete(destination);
      }
    });
    return done.future;
  }

  Future<Map?> _send(
      _Exposure e, String endpoint, Map<String, dynamic> body) async {
    var guest = AdRequestContext.useGuest;
    for (var attempt = 0; attempt < maxTransportAttempts; attempt++) {
      if (!valid(e.ad)) {
        return null;
      }
      final retryAt = e.retryAt;
      if (retryAt != null && retryAt.isAfter(now())) {
        final delay = retryAt.difference(now());
        if (!retryAt
            .add(const Duration(seconds: 5))
            .isBefore(e.ad.exposureExpiresAt!)) {
          return null;
        }
        await _wait(delay);
        e.retryAt = null;
        if (!valid(e.ad)) return null;
      }
      try {
        final r = await (_dio ?? ApiClient.instance.dio).post(endpoint,
            data: body,
            options: Options(headers: {
              'X-Device-ID': e.ad.deliveryDeviceId
            }, extra: {
              'ads_device_id': e.ad.deliveryDeviceId,
              'ads_guest': guest
            }));
        if (!valid(e.ad)) {
          return null;
        }
        final raw = r.data;
        final data = raw is Map ? raw['data'] : null;
        return data is Map ? data : null;
      } on DioException catch (error) {
        final status = error.response?.statusCode;
        if (status == 429) {
          e.retryAt = now().add(
              retryAfter(error.response?.headers.value('retry-after'), now()) ??
                  const Duration(seconds: 60));
        }
        if (status == 401 && !guest) {
          guest = true;
          continue;
        }
        if (status != null && status != 429 && status < 500) {
          e.invalid =
              true; // invalid/expired/changed offers and invalid measurements are terminal
          notifyListeners();
          return null;
        }
        if (error.type == DioExceptionType.cancel ||
            attempt == maxTransportAttempts - 1) {
          return null;
        }
        var delay = Duration(seconds: 1 << attempt);
        if (status == 429) {
          delay =
              retryAfter(error.response?.headers.value('retry-after'), now()) ??
                  const Duration(seconds: 60);
        }
        if (!now()
            .add(delay + const Duration(seconds: 5))
            .isBefore(e.ad.exposureExpiresAt!)) {
          return null;
        }
        await _wait(delay);
        e.retryAt = null;
      } catch (_) {
        return null;
      }
    }
    return null;
  }

  static Duration? retryAfter(String? value, DateTime now) {
    final seconds = int.tryParse(value ?? '');
    if (seconds != null && seconds >= 0) {
      return Duration(seconds: seconds);
    }
    try {
      final d = HttpDate.parse(value!).difference(now);
      return d.isNegative ? Duration.zero : d;
    } catch (_) {
      return null;
    }
  }

  Future<void> flush() async {
    for (final offer in _offers.values.toList()) {
      if (valid(offer.ad) && offer.rendered && !offer.acknowledged) {
        rendered(offer.ad);
      }
      for (final item in offer.payloads.entries.toList()) {
        if (!offer.sent.contains(item.key)) {
          _enqueue(offer, item.key, item.value);
        }
      }
      await offer.tail;
    }
    prune();
  }
}
