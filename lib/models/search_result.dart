import 'news_article.dart';
import 'unified_feed_item.dart';

/// A temporary search scope, independent of the reader's saved feed place.
class SearchPlace {
  const SearchPlace._(this.type, this.name, this.telugu, this.fields);
  final String type, name, telugu;
  final Map<String, String> fields;
  String label(bool te) => te && telugu.isNotEmpty ? telugu : name;

  static List<SearchPlace> parse(dynamic raw) {
    if (raw is! List) return const [];
    final places = <String, SearchPlace>{};
    for (final row in raw.whereType<Map>()) {
      String value(String key) => row[key]?.toString().trim() ?? '';
      final type = value('type') == 'mandal' ? 'subdistrict' : value('type');
      const levels = ['state', 'district', 'subdistrict', 'village'];
      final depth = levels.indexOf(type);
      final name = value('name_en');
      if (depth < 0 || name.isEmpty) continue;
      final fields = <String, String>{
        for (final parent in levels.take(depth))
          if (value(parent).isNotEmpty) parent: value(parent),
        type: name,
      };
      places[fields.toString()] =
          SearchPlace._(type, name, value('name_te'), Map.unmodifiable(fields));
    }
    return places.values.toList();
  }
}

/// Why a search failed, for the message the screen shows (search handover).
enum SearchErrorKind {
  /// 400: missing or invalid query / filter.
  invalidQuery,

  /// 403.
  forbidden,

  /// 429: too many searches; not retried automatically.
  rateLimited,

  /// 5xx, timeout, no connection.
  unavailable,
}

/// `GET /api/v1/search/` response.
///
/// `results` is the main article list, the one `pagination` describes;
/// Reporter news uses its own cursor in `ugc_pagination`. Everything
/// stays in the backend's order. [hasSections] is false on an older backend,
/// and the screen then shows [results] alone.
class SearchResult {
  const SearchResult({
    required this.results,
    required this.suggestions,
    this.cacheTtlSeconds = 0,
    this.error,
    this.errorKind,
    this.sections = const {},
    this.hasSections = false,
    this.resultCount = 0,
    this.universalResultCount = 0,
    this.sectionKeys = const {},
    this.page = 1,
    this.totalResults = 0,
    this.hasNext = false,
    this.ugcPage = 1,
    this.ugcTotal = 0,
    this.hasMoreUgc = false,
    this.locations = const [],
    this.related = const [],
    this.filters = const {},
  });

  /// The backend answers 400 to anything shorter, so it is never sent.
  static const minQueryLength = 2;

  /// The main article list, across the pages loaded so far.
  final List<NewsArticle> results;
  final List<String> suggestions;
  final int cacheTtlSeconds;
  final String? error;
  final SearchErrorKind? errorKind;

  /// Section key → its items as sent. Only non-empty lists are kept.
  final Map<String, List<Map<String, dynamic>>> sections;

  /// The backend sent `sections` (universal search).
  final bool hasSections;

  /// Matching articles in this response (`result_count`).
  final int resultCount;

  /// The last page loaded (`pagination.page`).
  final int page;

  /// Every matching article (`pagination.total_results`).
  final int totalResults;

  /// More of [results] can be loaded (`pagination.has_next`).
  final bool hasNext;
  final int ugcPage, ugcTotal;
  final bool hasMoreUgc;
  final List<SearchPlace> locations, related;
  // Snapshot of the original query filters for both independent lists.
  final Map<String, String> filters;
  List<NewsArticle> get reporters => section('ugc')
      .map((row) =>
          UnifiedFeedItem.fromJson({...row, 'type': 'ugc'}).toArticle())
      .toList();

  /// Direct matches across every section, recommendations not included.
  final int universalResultCount;

  /// The section keys the backend sent (empty lists included).
  final Set<String> sectionKeys;

  /// Most items a universal section carries (backend, Oct 2026). A full
  /// section may have more, reachable from that content's own screen.
  static const sectionLimit = 8;

  /// The articles to show: `results`, or `sections.articles` when the backend
  /// sends them only there.
  List<NewsArticle> get articles => results.isNotEmpty
      ? results
      : section('articles').map(NewsArticle.fromJson).toList();

  /// This result with the next page of articles added after what is loaded.
  SearchResult appendPage(SearchResult next, {bool ugc = false}) {
    final ids = {for (final a in articles) a.id};
    final added = ugc
        ? const <NewsArticle>[]
        : next.articles.where((a) => a.id.isEmpty || ids.add(a.id)).toList();
    final reports = section('ugc');
    final seen = {for (final r in reports) r['id']?.toString()};
    final more = ugc
        ? next
            .section('ugc')
            .where((r) => r['id'] == null || seen.add(r['id'].toString()))
            .toList()
        : const <Map<String, dynamic>>[];

    return SearchResult(
      results: ugc ? results : [...articles, ...added],
      filters: filters, locations: locations, related: related,
      ugcPage: ugc ? next.ugcPage : ugcPage,
      ugcTotal: ugc && next.ugcTotal > 0 ? next.ugcTotal : ugcTotal,
      hasMoreUgc: ugc ? next.hasMoreUgc && next.ugcPage > ugcPage : hasMoreUgc,
      suggestions: suggestions,
      cacheTtlSeconds: cacheTtlSeconds,
      sections: ugc
          ? {
              ...sections,
              'ugc': [...reports, ...more]
            }
          : sections,
      hasSections: hasSections,
      resultCount: resultCount,
      universalResultCount: universalResultCount,
      sectionKeys: sectionKeys,
      page: ugc ? page : next.page,
      totalResults:
          !ugc && next.totalResults > 0 ? next.totalResults : totalResults,
      // A page with nothing new must not keep asking for more.
      hasNext: ugc ? hasNext : next.hasNext && added.isNotEmpty,
    );
  }

  /// Display order (search handover). `recommendations` is last and never
  /// counted as a result.
  static const sectionOrder = [
    'articles',
    'ugc',
    'live_news',
    'videos',
    'posters',
    'polls',
    'quotes',
    'categories',
    'blogs',
    'epapers',
    'trends',
    'recommendations',
  ];

  /// Non-empty sections in [sectionOrder]; unknown sections are ignored.
  List<String> get orderedSections => [
        for (final k in sectionOrder)
          if (sections[k]?.isNotEmpty ?? false) k
      ];

  List<Map<String, dynamic>> section(String key) => sections[key] ?? const [];

  /// No direct matches (recommendations do not count).
  bool get noDirectResults =>
      articles.isEmpty && orderedSections.every((k) => k == 'recommendations');
  bool get showEmpty =>
      noDirectResults &&
      locations.isEmpty &&
      related.isEmpty &&
      suggestions.isEmpty;
  bool get isEmpty => showEmpty && section('recommendations').isEmpty;

  static SearchResult parse(dynamic body,
      {Map<String, String> filters = const {}}) {
    dynamic data = body is Map ? (body['data'] ?? body) : body;

    List<NewsArticle> results = const [];
    List<String> suggestions = const [];
    var ttl = 0;
    final sections = <String, List<Map<String, dynamic>>>{};
    var hasSections = false;
    var resultCount = 0;
    var universal = 0;
    final keys = <String>{};
    var page = 1;
    var totalResults = 0;
    var hasNext = false;

    List<NewsArticle> articles(dynamic list) {
      if (list is! List) return const [];
      final ids = <String>{};
      return list
          .whereType<Map>()
          .map((m) => NewsArticle.fromJson(Map<String, dynamic>.from(m)))
          .where((a) => a.id.isEmpty || ids.add(a.id))
          .toList();
    }

    int asInt(dynamic v) =>
        v is num ? v.toInt() : int.tryParse(v?.toString() ?? '') ?? 0;

    if (data is Map) {
      results = articles(
          data['results'] ?? data['articles'] ?? data['items'] ?? data['data']);
      final raw = data['suggestions'];
      if (raw is List) {
        suggestions = raw
            .map((s) => s is Map
                ? (s['text'] ?? s['query'] ?? s['keyword'] ?? s['title'])
                : s)
            .whereType<Object>()
            .map((s) => s.toString().trim())
            .where((s) => s.isNotEmpty)
            .toSet()
            .toList();
      }
      final t = data['cache_ttl_seconds'] ??
          (body is Map ? body['cache_ttl_seconds'] : null);
      if (t is num) ttl = t.toInt();

      final rawSections = data['sections'];
      if (rawSections is Map) {
        hasSections = true;
        rawSections.forEach((key, value) {
          keys.add(key.toString());
          if (value is List) {
            final ids = <String>{};
            final items = value
                .whereType<Map>()
                .map((m) => Map<String, dynamic>.from(m))
                .where((m) {
              final id = m['id']?.toString() ?? '';
              return id.isEmpty || ids.add(id);
            }).toList();
            if (items.isNotEmpty) sections[key.toString()] = items;
          }
        });
      }
      resultCount = asInt(data['result_count'] ?? results.length);
      universal = data['universal_result_count'] != null
          ? asInt(data['universal_result_count'])
          : resultCount;
      totalResults = resultCount;
      final pagination = data['pagination'];
      if (pagination is Map) {
        page = asInt(pagination['page'] ?? 1);
        if (pagination['total_results'] != null) {
          totalResults = asInt(pagination['total_results']);
        }
        hasNext = pagination['has_next'] == true;
      }
    } else if (data is List) {
      results = articles(data);
      resultCount = results.length;
      universal = resultCount;
    }

    final ugc = data is Map ? data['ugc_pagination'] : null;
    return SearchResult(
      filters: Map.unmodifiable(filters),
      locations:
          SearchPlace.parse(data is Map ? data['location_suggestions'] : null),
      related:
          SearchPlace.parse(data is Map ? data['related_locations'] : null),
      ugcPage: ugc is Map ? asInt(ugc['page'] ?? 1) : 1,
      ugcTotal: ugc is Map ? asInt(ugc['total_results']) : 0,
      hasMoreUgc: ugc is Map && ugc['has_next'] == true,
      results: results,
      suggestions: suggestions,
      cacheTtlSeconds: ttl,
      sections: sections,
      hasSections: hasSections,
      resultCount: resultCount,
      universalResultCount: universal,
      sectionKeys: keys,
      page: page,
      totalResults: totalResults,
      hasNext: hasNext,
    );
  }

  /// The failure for an HTTP [status] (null: network or timeout).
  static SearchErrorKind errorKindFor(int? status) {
    if (status == 400 || status == 422) return SearchErrorKind.invalidQuery;
    if (status == 403) return SearchErrorKind.forbidden;
    if (status == 429) return SearchErrorKind.rateLimited;
    return SearchErrorKind.unavailable;
  }
}
