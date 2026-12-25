import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:uuid/uuid.dart';

import 'package:dio/dio.dart';
import 'package:flutter/widgets.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/news_article.dart';
import '../core/network/retry_after.dart';
import '../state/app_state.dart';
import 'api_service.dart';
import 'dio_client.dart';

/// Persistent, single-flight delivery. Rejected rows are kept separately
/// so they cannot block later batches or be retried on every resume.
class AnalyticsQueue with WidgetsBindingObserver {
  AnalyticsQueue._({Dio? dio}) : _dioOverride = dio;
  static final AnalyticsQueue instance = AnalyticsQueue._();

  @visibleForTesting
  factory AnalyticsQueue.forTesting(Dio dio) => AnalyticsQueue._(dio: dio);

  static const defaultEndpoint = '/api/v1/analytics/events/bulk/';
  static const _prefsKey = 'analytics_event_queue_v1';
  static const _maxQueued = 500;
  static const maxBatch = 50;
  static const _flushAt = 20;

  /// Sent shortly after an event so it reaches the dashboard soon, while
  /// still batching a burst of them (backend: flush every 15–30 s).
  static const _flushDelay = Duration(seconds: 15);

  static const retryDelays = [
    Duration(seconds: 5),
    Duration(seconds: 15),
    Duration(seconds: 60),
  ];

  /// The content events the backend accepts. Anything else is not queued:
  /// one unknown event made the backend reject (400) its whole batch.
  static const contentEvents = {
    'article_impression',
    'article_open',
    'scroll_depth',
    'read_completion',
    'bookmark',
    'share',
    'reaction',
    'video_start',
    'video_progress',
    'video_complete',
    // Sent only after the comment API succeeded.
    'comment_published',
    'comment_created',
    'comment_reply_created',
    'comment_deleted',
    'comment_reported',
  };

  /// Events about the app rather than one story: no article_id or
  /// submission_id (backend analytics handover, Oct 2026).
  static const appEvents = {
    'notification_delivered',
    'notification_opened',
    'notification_dismissed',
    'recommendation_impression',
    'recommendation_click',
    'recommendation_dwell',
    'ad_impression',
    'ad_viewability',
    'ad_click',
    'ad_dismiss',
    'ad_skip',
    'ad_hide',
    'search_query',
    'feed_refresh',
  };

  static const maxDwellSeconds = 86400;

  final Dio? _dioOverride;
  Dio get _dio => _dioOverride ?? DioClient().dio;

  final List<Map<String, dynamic>> _queue = [];
  bool _loaded = false;
  bool _started = false;
  Future<void>? _loading;
  final _rejected = <Map<String, dynamic>>[];
  static const quarantineKey = 'analytics_quarantine_v1';
  DateTime? _retryAfter;
  bool _paused = false;
  static const _retryKey = 'analytics_retry_after_v1';

  void networkAvailable() {
    if (_paused && _failures >= retryDelays.length) {
      _paused = false;
      _failures = 0;
      unawaited(flush());
    }
  }

  static String _newId() => const Uuid().v4();

  static final _anonymousSession = _newId();
  int _failures = 0;
  Timer? _timer;

  /// The home bootstrap may advertise where to send events
  /// (`offline_support.analytics_bulk_endpoint`).
  String endpoint = defaultEndpoint;

  @visibleForTesting
  List<Map<String, dynamic>> get pending => List.unmodifiable(_queue);

  /// Idempotent. Flushes when the app goes to the background and when it
  /// comes back.
  void start() {
    if (_started) return;
    _started = true;
    WidgetsBinding.instance.addObserver(this);
    unawaited(_ensureLoaded().then((_) => flush()));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      // Back in the foreground: the "later retries" point.
      if (_paused) {
        _paused = false;
        _failures = 0;
      }
      unawaited(flush());
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      unawaited(flush());
    }
  }

  Future<void> _ensureLoaded() => _loading ??= _load();

  void _reject(Map<String, dynamic> event, String reason) {
    _rejected.add({'reason': reason, 'event': event});
    if (_rejected.length > 100) _rejected.removeAt(0);
  }

  Future<void> _load() async {
    if (_loaded) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final retryAt = prefs.getInt(_retryKey);
      if (retryAt != null) {
        _retryAfter = DateTime.fromMillisecondsSinceEpoch(retryAt);
      }
      final previous = prefs.getString(quarantineKey);
      if (previous != null) {
        try {
          _rejected.addAll((jsonDecode(previous) as List)
              .whereType<Map<String, dynamic>>()
              .take(100));
        } catch (_) {}
      }
      final raw = prefs.getString(_prefsKey);
      if (raw == null) return;
      final seen = <String>{};
      for (final event
          in (jsonDecode(raw) as List).whereType<Map<String, dynamic>>()) {
        if (!_normalize(event) ||
            !seen.add(event['event_id'].toString().toLowerCase())) {
          _reject(event, 'invalid_or_duplicate_offline_event');
        } else {
          _queue.add(event);
        }
      }
      await _save();
    } catch (_) {
      debugPrint('[Analytics] Unable to restore offline queue');
    } finally {
      _loaded = true;
    }
  }

  Future<void> _save() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final rejected = jsonEncode(_rejected);
      if (_rejected.isNotEmpty && prefs.getString(quarantineKey) != rejected) {
        await prefs.setString(quarantineKey, rejected);
      }
      await prefs.setString(_prefsKey, jsonEncode(_queue));
    } catch (_) {
      debugPrint('[Analytics] Offline queue persistence failed');
    }
  }

  static String get _sessionId {
    final session = AppState.instance.sessionId;
    if (session != null && session.trim().isNotEmpty) return session.trim();
    final device = AppState.instance.deviceId.trim();
    return device.isEmpty ? _anonymousSession : device;
  }

  static final _uuid = RegExp(
      r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$');

  /// The content id field for [story]: `submission_id` for citizen news,
  /// `article_id` for desk articles — never both, never a slug. Null when
  /// the story has no UUID (nothing is sent for it).
  static MapEntry<String, String>? contentIdOf(NewsArticle story) {
    final id = story.id.trim();
    if (!_uuid.hasMatch(id)) return null;
    if (story.contentKind == 'live') return null;
    return MapEntry(story.isUgc ? 'submission_id' : 'article_id', id);
  }

  /// The story's own language, not the reader's setting. Null when the API
  /// sent none or an unknown value: the reader's language is sent instead,
  /// because one rejected value would fail the whole batch.
  static String? storyLanguageOf(NewsArticle story) {
    final language = story.language.trim().toLowerCase();
    return const {'te', 'en', 'hi', 'ta'}.contains(language) ? language : null;
  }

  static bool _normalize(Map<String, dynamic> e) {
    final type = e['event_type'];
    if (!appEvents.contains(type) && !contentEvents.contains(type)) {
      return false;
    }
    for (final key in [
      'article_id',
      'submission_id',
      'notification_id',
      'ad_id',
      'guest_id'
    ]) {
      if (!_uuid.hasMatch(e[key]?.toString().trim() ?? '')) {
        e.remove(key);
      } else {
        e[key] = e[key].toString().trim();
      }
    }
    final targets =
        [e['article_id'], e['submission_id']].whereType<String>().length;
    if (targets > 1 || (contentEvents.contains(type) && targets != 1)) {
      return false;
    }
    if (!_uuid.hasMatch(e['event_id']?.toString() ?? '')) {
      e['event_id'] = _newId();
    }
    if ((e['session_id']?.toString().trim() ?? '').isEmpty) {
      e['session_id'] = _sessionId;
    }
    for (final key in ['scroll_depth', 'dwell_seconds']) {
      final value = int.tryParse(e[key].toString());
      if (value == null) {
        e.remove(key);
      } else {
        e[key] = value.clamp(0, key == 'scroll_depth' ? 100 : maxDwellSeconds);
      }
    }
    return true;
  }

  Map<String, dynamic> _base(String eventType) {
    final guestId = AppState.instance.deviceId;
    return {
      'event_type': eventType,
      if (guestId.isNotEmpty) 'guest_id': guestId,
      'session_id': _sessionId,
      'language': AppState.instance.contentLanguage ?? 'te',
      'device_type': ApiService.deviceType,
    };
  }

  Future<void> _enqueue(Map<String, dynamic> event) async {
    // Queued at once (before any await) once the stored queue is loaded.
    if (!_loaded) await _ensureLoaded();
    if (!_normalize(event)) return;
    _queue.add(event);
    if (_queue.length > _maxQueued) {
      _queue.removeRange(0, _queue.length - _maxQueued); // drop oldest
    }
    await _save();
    if (_retryAfter != null || _paused) return;
    if (_queue.length >= _flushAt) {
      unawaited(flush());
    } else {
      _schedule(_flushDelay);
    }
  }

  /// Queues one content event for [story]. Never throws, never blocks.
  /// [dwellSeconds] and [scrollDepth] are sent only when given.
  Future<void> trackContent(
    String eventType,
    NewsArticle story, {
    int? dwellSeconds,
    int? scrollDepth,
    Map<String, dynamic> metadata = const {},
  }) async {
    if (!contentEvents.contains(eventType)) return;
    final id = contentIdOf(story);
    if (id == null) return;
    final language = storyLanguageOf(story);
    await _enqueue({
      ..._base(eventType),
      if (language != null) 'language': language,
      id.key: id.value,
      if (dwellSeconds != null)
        'dwell_seconds': dwellSeconds.clamp(0, maxDwellSeconds),
      if (scrollDepth != null) 'scroll_depth': scrollDepth.clamp(0, 100),
      'occurred_at': DateTime.now().toUtc().toIso8601String(),
      'metadata': metadata,
    });
  }

  static const singleEndpoint = '/api/v1/analytics/events/';

  /// `notification_opened`, sent once the tapped notification's screen has
  /// opened — never when a push merely arrives (notification handover).
  /// Its own request to the single-event endpoint, retried after 5 s, 15 s
  /// and 60 s on network trouble or 5xx; never on 4xx.
  ///
  /// [payload] is the notification's data: its content_id goes along as
  /// `submission_id` (citizen news) or `article_id`, so the dashboard can
  /// tie the open to the story.
  Future<void> notificationOpened(String notificationId,
      {Map<String, dynamic>? payload, int attempt = 0, String? eventId}) async {
    final id = notificationId.trim();
    if (!_uuid.hasMatch(id)) return; // device-only ids (push_…) are not sent
    final guestId = AppState.instance.deviceId;
    final content = notificationContentId(payload);
    eventId ??= _newId();
    int? status;
    Duration? rateLimit;
    try {
      final r = await _dio.post(
        singleEndpoint,
        data: {
          'event_type': 'notification_opened',
          'event_id': eventId,
          'notification_id': id,
          if (content != null) content.key: content.value,
          if (_uuid.hasMatch(guestId)) 'guest_id': guestId,
          'session_id': _sessionId,
          'device_type': ApiService.deviceType,
        },
      );
      status = r.statusCode;
      if (status == 429) rateLimit = _retryDelay(r);
    } on DioException catch (e) {
      status = e.response?.statusCode;
      if (status == 429) rateLimit = _retryDelay(e.response);
    } catch (_) {
      status = null;
    }
    final retry = status == null || status >= 500 || status == 429;
    if (retry && attempt < retryDelays.length && timersEnabled) {
      Timer(
          rateLimit ?? retryDelays[attempt],
          () => unawaited(notificationOpened(id,
              payload: payload, eventId: eventId, attempt: attempt + 1)));
    }
  }

  /// The story a notification is about, as the analytics id field:
  /// `submission_id` for UGC, `article_id` otherwise. UUIDs only.
  @visibleForTesting
  static MapEntry<String, String>? notificationContentId(
      Map<String, dynamic>? payload) {
    if (payload == null) return null;
    final id = (payload['content_id'] ?? '').toString().trim();
    if (!_uuid.hasMatch(id)) return null;
    final type = (payload['content_type'] ?? '').toString().toLowerCase();
    if (type == 'ugc') return MapEntry('submission_id', id);
    if (const {'article', 'news', 'breaking', ''}.contains(type)) {
      return MapEntry('article_id', id);
    }
    return null; // posters, polls, videos: not article analytics
  }

  /// An app-level event ([appEvents]: search_query, feed_refresh), not
  /// about one story. Anything else is ignored.
  Future<void> track(String eventType,
      {Map<String, dynamic> metadata = const {}}) async {
    if (!appEvents.contains(eventType)) return;
    await _enqueue({
      ..._base(eventType),
      'occurred_at': DateTime.now().toUtc().toIso8601String(),
      'metadata': metadata,
    });
  }

  /// Off in widget tests: a pending timer at the end of a test fails it.
  @visibleForTesting
  bool timersEnabled = !Platform.environment.containsKey('FLUTTER_TEST');

  void _schedule(Duration delay) {
    if (!timersEnabled) return;
    if (_timer?.isActive ?? false) return;
    _timer = Timer(delay, () => unawaited(flush()));
  }

  /// Sends queued events in batches of up to [maxBatch].
  /// One flush at a time: a call during a flush waits for that one.
  Future<void> flush() => _inFlight ??= _flush().whenComplete(() {
        _inFlight = null;
      });

  Future<void>? _inFlight;

  Future<void> _flush() async {
    await _ensureLoaded();
    if (_paused || _queue.isEmpty) return;
    final remaining = _retryAfter?.difference(DateTime.now());
    if (remaining != null && remaining > Duration.zero) {
      _schedule(remaining);
      return;
    }
    if (_retryAfter != null) {
      _retryAfter = null;
      try {
        await (await SharedPreferences.getInstance()).remove(_retryKey);
      } catch (_) {}
    }
    _timer?.cancel();
    var batch = _queue.take(maxBatch).toList();
    while (batch.isNotEmpty) {
      Response<dynamic>? response;
      try {
        response = await _dio
            .post(endpoint, data: {'allow_partial': true, 'events': batch});
      } on DioException catch (e) {
        response = e.response;
      } catch (_) {
        // Transport unavailable.
      }
      final status = response?.statusCode;
      if (const {200, 201, 202}.contains(status)) {
        // Indexes refer to the posted snapshot, even when more events arrived.
        // A partial 202 is final. Never retry its accepted rows.
        final body = response?.data;
        final data = body is Map ? body['data'] : null;
        if (data is Map) {
          final indexes = data['invalid_indexes'];
          final rejected =
              indexes is List ? indexes.whereType<int>().toSet() : <int>{};
          final inconsistent = rejected
                  .any((i) => i < 0 || i >= batch.length) ||
              (indexes != null &&
                  (indexes is! List || rejected.length != indexes.length)) ||
              (data['status'] == 'partially_accepted' && rejected.isEmpty) ||
              (data['accepted_count'] != null &&
                  data['accepted_count'] != batch.length - rejected.length) ||
              (data['rejected_count'] != null &&
                  data['rejected_count'] != rejected.length);
          if (inconsistent) {
            for (final event in batch) {
              _reject(event, 'ambiguous_acceptance_needs_review');
            }
          } else {
            for (final index in rejected) {
              _reject(batch[index], 'partial_rejection');
            }
          }
        }
        _queue.removeWhere(batch.toSet().contains);
        _failures = 0;
        await _save();
        batch = _queue.take(maxBatch).toList();
        continue;
      }
      if (status == 400 || status == 413 || status == 422) {
        final body = response?.data;
        final errors = body is Map ? body['errors'] : null;
        final details = errors is Map ? errors['details'] : null;
        final raw =
            details is Map && details['error_code'] == 'INVALID_ANALYTICS_BATCH'
                ? details['invalid_indexes']
                : null;
        final indexed = raw is List &&
            raw.isNotEmpty &&
            raw.every((i) => i is int && i >= 0 && i < batch.length);
        final valid = <Map<String, dynamic>>[];
        for (var i = 0; i < batch.length; i++) {
          if (indexed && !raw.contains(i)) {
            valid.add(batch[i]);
          } else {
            _reject(batch[i],
                indexed ? 'invalid_index' : 'batch_${status}_needs_review');
            _queue.remove(batch[i]);
          }
        }
        await _save();
        batch = valid.isEmpty ? _queue.take(maxBatch).toList() : valid;
        continue;
      }
      _timer?.cancel();
      if (status == 429) {
        _defer(_retryDelay(response));
        try {
          await (await SharedPreferences.getInstance())
              .setInt(_retryKey, _retryAfter!.millisecondsSinceEpoch);
        } catch (_) {}
      } else if ((status == null || status >= 500) &&
          _failures < retryDelays.length) {
        _defer(retryDelays[_failures++]);
      } else {
        _paused = true;
      }
      break;
    }
  }

  static Duration _retryDelay(Response<dynamic>? response) {
    final delay = retryAfter(response);
    return delay != null && delay > Duration.zero ? delay : retryDelays.last;
  }

  void _defer(Duration delay) {
    _retryAfter = DateTime.now().add(delay);
    _schedule(delay);
  }

  @visibleForTesting
  void resetForTest() {
    _queue.clear();
    _loaded = true;
    _paused = false;
    _retryAfter = null;
    _rejected.clear();
    _failures = 0;
    _timer?.cancel();
    endpoint = defaultEndpoint;
    _inFlight = null;
  }
}
