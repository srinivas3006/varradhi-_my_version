import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/news_article.dart';
import '../models/unified_feed_item.dart';
import '../services/dio_client.dart';
import '../state/app_state.dart';

/// Snapshot the filters before awaiting anything, including cache reads.
class TopStoriesQuery {
  TopStoriesQuery({
    required this.viewer,
    String? lang,
    int limit = 10,
    String state = '',
    String district = '',
    String city = '',
    String subdistrict = '',
    String village = '',
  }) : params = {
          'lang': lang == null || lang.trim().isEmpty ? 'all' : lang.trim(),
          'limit': '${limit.clamp(1, 20)}',
          for (final entry in {
            'state': state,
            'district': district,
            'city': city,
            'subdistrict': subdistrict,
            'village': village,
          }.entries)
            if (_place(entry.value).isNotEmpty) entry.key: _place(entry.value),
        };

  factory TopStoriesQuery.current() {
    final app = AppState.instance;
    final place = app.feedPlace;
    return TopStoriesQuery(
      viewer: app.isLoggedIn ? 'user:${app.userId}' : 'guest:${app.deviceId}',
      lang: app.feedLang,
      state: place.state,
      district: place.district,
      city: app.feedCity,
      subdistrict: place.subdistrict,
      village: place.village,
    );
  }

  final String viewer;
  final Map<String, String> params;
  String get key => 'spotlight_top_stories_v1:${jsonEncode([viewer, params])}';

  static String _place(String value) {
    final cleaned = AppState.cleanPlace(value);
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
    }.contains(cleaned.toLowerCase())
        ? ''
        : cleaned;
  }
}

class TopStory {
  const TopStory(this.article, {required this.highlight, required this.reason});
  final NewsArticle article;
  final bool highlight;
  final String reason;

  static List<TopStory> parse(List<dynamic> data) {
    final result = <TopStory>[];
    for (final raw in data) {
      if (raw is! Map) continue;
      try {
        final json = Map<String, dynamic>.from(raw);
        final type = json['type']?.toString().trim().toLowerCase();
        if (type != 'article' && type != 'ugc') continue;
        final id = json['id']?.toString().trim() ?? '';
        final metadata = json['metadata'] is Map
            ? Map<String, dynamic>.from(json['metadata'] as Map)
            : <String, dynamic>{};
        final slug = metadata['slug']?.toString().trim() ?? '';
        if (id.isEmpty || (type == 'article' && slug.isEmpty)) continue;
        result.add(TopStory(
          UnifiedFeedItem.fromJson({
            ...json,
            'type': type,
            if (type == 'article') 'slug': slug,
            'metadata': {
              ...metadata,
              if (json['view_count'] != null) 'view_count': json['view_count'],
            },
          }).toArticle(),
          highlight: metadata['is_top_story'] == true,
          reason: metadata['top_story_reason']?.toString() ?? '',
        ));
      } catch (_) {
        // One malformed or unsupported record must not hide the other stories.
      }
    }
    return result;
  }
}

class TopStoriesResult {
  const TopStoriesResult(this.items,
      {this.error, this.fromCache = false, this.invalid = false, this.retryAt});
  final List<TopStory> items;
  final String? error;
  final bool fromCache;
  final bool invalid;
  final DateTime? retryAt;
}

class TopStoriesRepository {
  TopStoriesRepository({Dio? dio, DateTime Function()? now})
      : _dioOverride = dio,
        _now = now ?? DateTime.now;
  static final instance = TopStoriesRepository();
  static const endpoint = '/api/v1/feed/top-stories/';
  final Dio? _dioOverride;
  final DateTime Function() _now;
  Dio get _dio => _dioOverride ?? DioClient().dio;
  final _pending = <String, Future<TopStoriesResult>>{};
  final _invalid = <String, TopStoriesResult>{};
  final _memory = <String, List<dynamic>>{};
  DateTime? _retryAt;

  Future<List<TopStory>> cached(TopStoriesQuery query) async {
    try {
      final raw = _memory[query.key];
      if (raw != null) return TopStory.parse(raw);
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(query.key);
      if (saved == null) return [];
      final data = jsonDecode(saved);
      return data is List ? TopStory.parse(data) : [];
    } catch (_) {
      return [];
    }
  }

  Future<TopStoriesResult> fetch(TopStoriesQuery query) {
    final rejected = _invalid[query.key];
    if (rejected != null) return Future.value(rejected);
    return _pending[query.key] ??= _fetch(query).whenComplete(() {
      _pending.remove(query.key);
    });
  }

  Future<TopStoriesResult> _fetch(TopStoriesQuery query) async {
    if (_retryAt != null && _now().isBefore(_retryAt!)) {
      return TopStoriesResult(await cached(query),
          fromCache: true,
          error: 'Too many requests. Please try again later.',
          retryAt: _retryAt);
    }
    try {
      final response = await _dio.get(endpoint, queryParameters: query.params);
      final body = response.data;
      final data = body is Map ? body['data'] : null;
      if (data is! List) throw const FormatException('Invalid feed response');
      _memory[query.key] = data;
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.setString(query.key, jsonEncode(data));
      } catch (_) {}
      return TopStoriesResult(TopStory.parse(data));
    } on DioException catch (e) {
      if (e.response?.statusCode == 400) {
        final body = e.response?.data;
        final errors = body is Map ? body['errors'] : null;
        final details = errors is Map ? errors['details'] : null;
        final message = details is Map
            ? details.entries
                .map((e) => '${e.key}: ${_messages(e.value)}')
                .join('\n')
            : _messages(details ?? (errors is Map ? errors['message'] : null));
        final result = TopStoriesResult(const [],
            invalid: true,
            error: message.isEmpty
                ? 'Please change the selected filters.'
                : message);
        _invalid[query.key] = result;
        return result;
      }
      if (e.response?.statusCode == 429) {
        final value = e.response?.headers.value('retry-after');
        final seconds = int.tryParse(value ?? '');
        DateTime? date;
        if (seconds != null) {
          date = _now().add(Duration(seconds: seconds));
        } else if (value != null) {
          try {
            date = HttpDate.parse(value);
          } catch (_) {}
        }
        _retryAt = date != null && date.isAfter(_now())
            ? date
            : _now().add(const Duration(seconds: 60));
      }
      return TopStoriesResult(await cached(query),
          fromCache: true,
          error: e.response?.statusCode == 429
              ? 'Too many requests. Please try again later.'
              : 'Could not refresh Top Stories. Check your connection and retry.',
          retryAt: _retryAt);
    } catch (_) {
      return TopStoriesResult(await cached(query),
          fromCache: true,
          error:
              'Could not refresh Top Stories. Check your connection and retry.');
    }
  }

  static String _messages(dynamic value) {
    if (value is List) return value.map(_messages).join(', ');
    if (value is Map) return value.values.map(_messages).join(', ');
    return value?.toString() ?? '';
  }
}
