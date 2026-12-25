import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:uuid/uuid.dart';
import 'package:dio/dio.dart';
import 'package:flutter/widgets.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/news_article.dart';
import '../state/app_state.dart';
import 'api_service.dart';
import 'dio_client.dart';

/// Content analytics for desk articles and citizen (UGC) news — Vaaradhi APK
/// analytics handover.
///
/// Events are written to a small queue on the phone and sent in bulk to
/// `POST /api/v1/analytics/events/bulk/` (at most 100 per request) without
/// ever blocking the screen:
/// Rejected rows are isolated by their index in the submitted snapshot.
/// Unindexed client errors are parked separately for inspection.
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
    'comment_created',
    'comment_published',
    'comment_reply_created',
    'comment_deleted',
    'comment_reported',
  };

  /// Events about the app rather than one story: no article_id or
  /// submission_id (backend analytics handover, Oct 2026).
  static const appEvents = {
    'search_query',
    'feed_refresh',
  };

  static const supportedEventTypes = {
    ...contentEvents,
    ...appEvents,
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
  };
  static const maxDwellSeconds = 86400;

  final Dio? _dioOverride;
  Dio get _dio => _dioOverride ?? DioClient().dio;

  final List<Map<String, dynamic>> _queue = [];
  bool _loaded = false;
  bool _started = false;
  bool _flushing = false;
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
      _failures = 0;
      unawaited(flush());
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      unawaited(flush());
    }
  }

  static const quarantineKey = 'analytics_quarantine_v1';
  final _held = <Map<String, dynamic>>[];
  Future<void>? _loading;
  DateTime? _resumeAt;
  static const _ids = Uuid();
  static final _anonymousSession = _ids.v4();

  Future<void> _ensureLoaded() =>
      _loaded ? Future.value() : (_loading ??= _load());

  void _hold(Map<String, dynamic> event, String reason) {
    _held.add({'reason': reason, 'event': event});
    if (_held.length > _maxQueued) _held.removeAt(0);
  }

  Future<void> _load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      List<Map<String, dynamic>> rows(String key) {
        try {
          final data = jsonDecode(prefs.getString(key) ?? '[]');
          if (data is List) {
            return data
                .whereType<Map>()
                .map((e) => Map<String, dynamic>.from(e))
                .toList();
          }
        } catch (_) {}
        return [];
      }

      _held.addAll(rows(quarantineKey));
      final seen = {
        for (final row in _held)
          if (row['event'] is Map) row['event']['event_id']
      };
      for (final event in rows(_prefsKey)) {
        final reason = _normalize(event);
        if (!seen.add(event['event_id'])) continue;
        if (reason != null) {
          _hold(event, reason);
        } else {
          _queue.add(event);
        }
      }
      await _save();
    } catch (_) {
    } finally {
      _loaded = true;
    }
  }

  Future<void> _writes = Future.value();
  Future<void> _save() => _writes = _writes.then((_) async {
        try {
          final prefs = await SharedPreferences.getInstance();
          if (_held.isNotEmpty) {
            await prefs.setString(quarantineKey, jsonEncode(_held));
          }
          await prefs.setString(_prefsKey, jsonEncode(_queue));
        } catch (_) {}
      });

  static String get _sessionId {
    final session = AppState.instance.sessionId;
    if (AppState.instance.hasAccess &&
        session != null &&
        session.trim().isNotEmpty) {
      return session.trim();
    }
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

  static String? _normalize(Map<String, dynamic> e) {
    for (final key in e.keys.where((k) => k.endsWith('_id')).toList()) {
      final value = e[key]?.toString().trim() ?? '';
      if (value.isEmpty ||
          (!const {'guest_id', 'session_id'}.contains(key) &&
              !_uuid.hasMatch(value))) {
        e.remove(key);
      } else {
        e[key] = value;
      }
    }
    e['event_id'] ??= _ids.v4();
    e['event_id'] = (e['event_id'] as String).toLowerCase();
    e['session_id'] ??= _sessionId;
    for (final entry in const {
      'scroll_depth': 100,
      'dwell_seconds': maxDwellSeconds
    }.entries) {
      final n = num.tryParse(e[entry.key].toString());
      if (n == null || !n.isFinite) {
        e.remove(entry.key);
      } else {
        e[entry.key] = n.clamp(0, entry.value).toInt();
      }
    }
    final type = e['event_type'];
    if (!supportedEventTypes.contains(type)) return 'unsupported_event_type';
    final count =
        [e['article_id'], e['submission_id']].whereType<String>().length;
    if (count > 1 ||
        (contentEvents.contains(type) && count != 1) ||
        (appEvents.contains(type) && count != 0)) {
      return 'content_reference';
    }
    return null;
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
    if (_normalize(event) != null) return;
    _queue.add(event);
    if (_queue.length > _maxQueued) {
      // Preserve the submitted snapshot while its response is pending.
      _queue.removeAt(_flushing ? maxBatch : 0);
    }
    await _save();
    if (_failures > 0) return;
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
      {Map<String, dynamic>? payload, String? eventId, int attempt = 0}) async {
    eventId ??= _ids.v4();
    final id = notificationId.trim();
    if (!_uuid.hasMatch(id)) return; // device-only ids (push_…) are not sent
    final guestId = AppState.instance.deviceId;
    final content = notificationContentId(payload);
    int? status;
    Response? result;
    try {
      final r = await _dio.post(
        singleEndpoint,
        data: {
          'event_type': 'notification_opened',
          'event_id': eventId,
          'notification_id': id,
          if (content != null) content.key: content.value,
          if (guestId.isNotEmpty) 'guest_id': guestId,
          'session_id': _sessionId,
          'device_type': ApiService.deviceType,
        },
        options: Options(validateStatus: (_) => true),
      );
      result = r;
      status = r.statusCode;
    } catch (_) {
      status = null;
    }
    final retry = status == null || status >= 500 || status == 429;
    if (retry && attempt < retryDelays.length && timersEnabled) {
      Timer(
          retryAfter(result, retryDelays[attempt]),
          () => unawaited(notificationOpened(id,
              eventId: eventId, payload: payload, attempt: attempt + 1)));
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

  static Duration retryAfter(Response? response, Duration fallback) {
    final values = response?.headers['retry-after'];
    final value = values == null || values.isEmpty ? null : values.first;
    if (value == null) return fallback;
    try {
      final seconds = int.tryParse(value);
      final delay = seconds == null
          ? HttpDate.parse(value).difference(DateTime.now())
          : Duration(seconds: seconds);
      if (delay > Duration.zero) return delay;
    } catch (_) {}
    return fallback;
  }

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
    if (_flushing || _queue.isEmpty) return;
    final wait = _resumeAt?.difference(DateTime.now());
    if (wait != null && wait > Duration.zero) {
      _schedule(wait);
      return;
    }
    _flushing = true;
    _timer?.cancel();
    try {
      var limit = maxBatch;
      while (_queue.isNotEmpty) {
        final batch = _queue.take(limit).toList();
        limit = maxBatch;
        Response? response;
        try {
          response = await _dio
              .post(endpoint, data: {'allow_partial': true, 'events': batch});
        } on DioException catch (e) {
          response = e.response;
        } catch (_) {}
        final status = response?.statusCode;
        final body = response?.data;
        final errors = body is Map ? body['errors'] : null;
        final details = errors is Map ? errors['details'] : null;
        final data = body is Map ? body['data'] : null;
        final count = data is Map ? data['accepted_count'] : null;
        if (status == 202 || status == 200 || status == 201) {
          final rejected = data is Map ? data['rejected_count'] : null;
          final raw = data is Map ? data['invalid_indexes'] : null;
          final partial = data is Map && data['status'] == 'partially_accepted';
          if (partial ||
              (rejected != null && rejected != 0) ||
              (raw is List && raw.isNotEmpty) ||
              (count != null && count != batch.length)) {
            final indexes = raw is List
                ? raw
                    .whereType<int>()
                    .where((i) => i >= 0 && i < batch.length)
                    .toSet()
                : <int>{};
            final consistent = raw is List &&
                indexes.isNotEmpty &&
                indexes.length == raw.length &&
                (rejected == null || rejected == indexes.length) &&
                count == batch.length - indexes.length;
            // Ambiguous receipts may have committed rows. Never replay them.
            if (consistent) {
              for (final index in indexes) {
                _hold(batch[index], 'invalid_row');
              }
            } else {
              for (final event in batch) {
                _hold(event, 'ambiguous_receipt');
              }
            }
          }
          _queue.removeWhere(batch.toSet().contains);
          _failures = 0;
          await _save();
          continue;
        }
        if (status == 400 || status == 413 || status == 422) {
          final raw = details is Map &&
                  details['error_code'] == 'INVALID_ANALYTICS_BATCH'
              ? details['invalid_indexes']
              : null;
          final indexes = raw is List
              ? raw
                  .whereType<int>()
                  .where((i) => i >= 0 && i < batch.length)
                  .toSet()
              : <int>{};
          final rejected =
              indexes.isEmpty ? batch : [for (final i in indexes) batch[i]];
          if (rejected.length < batch.length) {
            limit = batch.length - rejected.length;
          }
          for (final event in rejected) {
            _hold(event,
                indexes.isEmpty ? 'batch_review_$status' : 'invalid_row');
          }
          _queue.removeWhere(rejected.toSet().contains);
          await _save();
          continue;
        }
        if (status == 403) {
          _failures = retryDelays.length;
          // Not until authorization changes (next app start).
          break;
        }
        if (status == 429) {
          final delay = retryAfter(response, retryDelays.last);
          _resumeAt = DateTime.now().add(delay);
          _schedule(delay);
          break;
        }
        // Network, 401 (the client refreshes the token), 5xx: back off.
        if (_failures < retryDelays.length) {
          _schedule(retryDelays[_failures]);
        }
        _failures++;
        break;
      }
    } finally {
      _flushing = false;
    }
  }

  @visibleForTesting
  void resetForTest() {
    _held.clear();
    _resumeAt = null;
    _queue.clear();
    _loaded = true;
    _flushing = false;
    _failures = 0;
    _timer?.cancel();
    endpoint = defaultEndpoint;
    _inFlight = null;
  }
}
