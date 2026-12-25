import '../core/ads/ad_opportunity.dart';
import '../core/ads/ad_host_capabilities.dart';
import '../widgets/ads/indexed_ad_boundary.dart';
import '../services/analytics_queue.dart';
import 'dart:async';
import 'package:dio/dio.dart';
import '../widgets/search/universal_search_view.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../state/app_state.dart';
import 'package:flutter/material.dart';
import '../localization/app_translations.dart';
import '../models/news_article.dart';
import '../services/api_service.dart';
import '../theme/app_theme.dart';
import '../core/ads/ad_insertion.dart';
import '../widgets/ads/unified_ad_widget.dart';

class SearchScreen extends StatefulWidget {
  const SearchScreen({super.key});

  @override
  State<SearchScreen> createState() => _SearchScreenState();
}

class _SearchScreenState extends State<SearchScreen> {
  final _adOpportunities = AdOpportunity(AdHostCapabilities.search);
  final _controller = TextEditingController();
  final _focusNode = FocusNode();
  List<NewsArticle> _results = [];

  /// Backend keyword suggestions, shown when a search finds nothing.
  List<String> _suggestions = [];
  List<FeedPresentationItem<NewsArticle>> _presentedResults = [];
  List<String> _recent = [];
  List<String> _trending = [];
  int _queryGeneration = 0;
  static const _recentKey = 'recent_searches';

  Future<void> _loadRecent() async {
    final prefs = await SharedPreferences.getInstance();
    if (mounted && _queryGeneration == 0) {
      setState(() => _recent = prefs.getStringList(_recentKey) ?? []);
    }
  }

  Future<void> _saveRecent() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setStringList(_recentKey, List<String>.from(_recent));
  }

  late String _pollIdentity;
  void _onPollIdentityChanged() {
    final identity = ApiService.pollContextKey;
    if (identity == _pollIdentity || !mounted) return;
    _pollIdentity = identity;
    ++_queryGeneration;
    _debounce?.cancel();
    setState(_clearResults);
    if (_place != null ||
        _controller.text.trim().runes.length >= SearchResult.minQueryLength) {
      _runSearch(_controller.text, submitted: false);
    }
  }

  @override
  void initState() {
    super.initState();
    _pollIdentity = ApiService.pollContextKey;
    AppState.instance.addListener(_onPollIdentityChanged);
    _loadTrending();
    _loadRecent();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _focusNode.requestFocus();
    });
  }

  Future<void> _loadTrending() async {
    try {
      final terms = await ApiService.instance.getTrendingSearchKeywords();
      if (mounted && terms.isNotEmpty) {
        setState(() => _trending = terms);
      }
    } catch (_) {
      // Trending is optional; do not present invented server suggestions.
    }
  }

  bool _isLoading = false;
  Timer? _debounce;

  /// The latest completed search (kept on screen while the next one loads).
  SearchResult? _response;
  String _shownQuery = '';

  /// Why the latest search failed; the query stays in the box for Retry.
  SearchErrorKind? _errorKind;

  /// The backend's own words, shown for a query it refused.
  String? _errorMessage;
  CancelToken? _inFlight;
  CancelToken? _autocomplete;
  SearchPlace? _place;
  List<SearchPlace> _matches = const [];
  String? _loadingTerm;
  bool _submitted = false;

  void _selectPlace(SearchPlace? place) {
    _debounce?.cancel();
    _focusNode.unfocus();
    if (place != null) _controller.clear();
    setState(() {
      _place = place;
      _clearResults();
    });
    _runSearch(_controller.text, submitted: false);
  }

  Future<void> _suggestPlaces(String query, int generation) async {
    final cancel = _autocomplete = CancelToken();
    // A slow optional lookup must never hold up content results.
    _debounce = Timer(debounce, () => _runSearch(query, submitted: false));
    final rows = await ApiService.instance
        .searchLocations(query, limit: 10, cancelToken: cancel);
    if (!mounted || generation != _queryGeneration || cancel.isCancelled) {
      return;
    }
    final places = SearchPlace.parse(rows);
    if (places.isEmpty) {
      _runSearch(query, submitted: false);
    } else {
      setState(() => _matches = places);
    }
  }

  /// Typing pause before a live search (search handover: 400-500 ms).
  static const debounce = Duration(milliseconds: 450);

  void _clearResults() {
    _autocomplete?.cancel();
    _loadingTerm = null;
    _matches = const [];
    _suggestions = [];

    _inFlight?.cancel();
    _results = [];
    _presentedResults = [];
    _response = null;
    _errorKind = null;
    _errorMessage = null;
    _isLoading = false;
  }

  void _onQueryChanged(String query) {
    _debounce?.cancel();
    final generation = ++_queryGeneration;
    _autocomplete?.cancel();
    _inFlight?.cancel();
    _loadingTerm = null;
    _matches = const [];
    final term = query.trim();
    if (term.runes.length < SearchResult.minQueryLength) {
      if (_place != null && term.isEmpty) {
        _runSearch('', submitted: false);
      } else {
        setState(_clearResults);
      }
      return;
    }
    setState(() => _isLoading = true);
    _debounce = Timer(debounce, () {
      if (_place == null &&
          term.runes.length <= 200 &&
          !RegExp(r'^[0-9]{6}$').hasMatch(term)) {
        _suggestPlaces(term, generation);
      } else {
        _runSearch(term, submitted: false);
      }
    });
  }

  /// Runs [term] as a new search from a chip (suggestion, trend).
  void _searchTerm(String term) {
    _matches = const [];
    _controller.text = term;
    _controller.selection = TextSelection.collapsed(offset: term.length);
    _runSearch(term);
  }

  /// [submitted]: the reader asked for this search (keyboard search, a
  /// recent / trending / suggested term) - only these are reported as
  /// `search_query`, not the live results while typing.
  Future<void> _runSearch(String query,
      {bool submitted = true, bool force = false}) async {
    _debounce?.cancel();
    _autocomplete?.cancel();
    final trimmed = query.trim();
    if (!force && _loadingTerm == trimmed && _inFlight?.isCancelled == false) {
      _submitted = _submitted || submitted;
      return;
    }
    // Keyboard submit often follows an already completed live search.
    if (!force &&
        submitted &&
        !_isLoading &&
        _errorKind == null &&
        _response != null &&
        trimmed == _shownQuery) {
      if (!_submitted) {
        _submitted = true;
        await _recordSearch(trimmed, _response!);
      }
      return;
    }
    final generation = ++_queryGeneration;
    _adOpportunities.reset();
    if (trimmed.runes.length < SearchResult.minQueryLength &&
        !(trimmed.isEmpty && _place != null)) {
      setState(_clearResults);
      return;
    }
    _loadingTerm = trimmed;
    _submitted = submitted;
    // The previous request is dropped; its answer could not replace this
    // one anyway (generation check below).
    _inFlight?.cancel();
    final cancel = _inFlight = CancelToken();
    // Earlier results stay visible under a progress bar until this one is in.
    setState(() {
      _isLoading = true;
      _errorKind = null;
      _errorMessage = null;
    });

    final futureResponse = ApiService.instance.search(
      trimmed,
      lang: AppState.instance.feedLang,
      state: _place?.fields['state'],
      district: _place?.fields['district'],
      subdistrict: _place?.fields['subdistrict'],
      village: _place?.fields['village'],
      cancelToken: cancel,
    );

    final response = await futureResponse;

    if (!mounted || generation != _queryGeneration) return;
    _loadingTerm = null;
    if (cancel.isCancelled) return;
    if (response.errorKind != null) {
      setState(() {
        _isLoading = false;
        _errorKind = response.errorKind;
        _errorMessage = response.error;
      });
      return;
    }

    setState(() {
      _response = response;
      _shownQuery = trimmed;
      // Universal search: the articles section; older backend: results.
      _results = response.articles;
      _suggestions = response.suggestions
          .where((s) => s.toLowerCase() != trimmed.toLowerCase())
          .take(8)
          .toList();
      _presentedResults = [
        for (final article in _results)
          FeedPresentationItem<NewsArticle>.content(article,
              stableKey: 'search:${article.id}')
      ];
      _isLoading = false;
    });
    if (_submitted) await _recordSearch(trimmed, response);
  }

  Future<void> _recordSearch(String trimmed, SearchResult response) async {
    if (trimmed.isEmpty) return;
    unawaited(AnalyticsQueue.instance.track('search_query', metadata: {
      'q': trimmed,
      'result_count': response.universalResultCount,
    }));
    if (!_recent.contains(trimmed)) {
      _recent.insert(0, trimmed);
      if (_recent.length > 6) _recent.removeLast();
      await _saveRecent();
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final telugu = AppState.instance.language == 'Telugu';

    return Scaffold(
      backgroundColor: isDark ? AppColors.backgroundDark : AppColors.background,
      appBar: AppBar(
        titleSpacing: 0,
        backgroundColor:
            isDark ? AppColors.backgroundDark : AppColors.background,
        elevation: 0,
        scrolledUnderElevation: 0,
        iconTheme: IconThemeData(
          color: isDark ? AppColors.textLight : AppColors.textDark,
        ),
        title: Container(
          height: 44,
          margin: const EdgeInsets.only(right: 8),
          decoration: BoxDecoration(
            color: isDark ? AppColors.surfaceElevatedDark : AppColors.chipBg,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(
              color: isDark ? AppColors.borderDark : AppColors.borderLight,
            ),
          ),
          child: TextField(
            controller: _controller,
            focusNode: _focusNode,
            onSubmitted: _runSearch,
            onChanged: (value) {
              setState(() {});
              _onQueryChanged(value);
            },
            style: TextStyle(
              color: isDark ? AppColors.textLight : AppColors.textDark,
              fontSize: 14,
              fontWeight: FontWeight.w500,
            ),
            cursorColor: AppColors.primary,
            decoration: InputDecoration(
              hintText: tr('search_hint'),
              hintStyle: TextStyle(
                color:
                    isDark ? AppColors.textSecondaryDark : AppColors.textMuted,
                fontSize: 13,
              ),
              prefixIcon: Icon(
                Icons.search_rounded,
                color: isDark ? AppColors.iconMutedDark : AppColors.textMuted,
                size: 20,
              ),
              suffixIcon: _controller.text.isNotEmpty
                  ? IconButton(
                      icon: Icon(
                        Icons.clear_rounded,
                        color: isDark
                            ? AppColors.iconMutedDark
                            : AppColors.textMuted,
                        size: 18,
                      ),
                      onPressed: () {
                        _controller.clear();
                        _onQueryChanged('');
                      },
                    )
                  : null,
              border: InputBorder.none,
              contentPadding: const EdgeInsets.symmetric(vertical: 10),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text(
              tr('cancel'),
              style: TextStyle(
                color: isDark ? AppColors.textLight : AppColors.textDark,
                fontWeight: FontWeight.w600,
                fontSize: 13.5,
              ),
            ),
          ),
        ],
      ),
      body: Column(children: [
        if (_place != null)
          Align(
              alignment: Alignment.centerLeft,
              child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: InputChip(
                      key: const Key('search_place_filter'),
                      avatar: const Icon(Icons.place_outlined, size: 18),
                      label: Text(_place!.label(telugu),
                          overflow: TextOverflow.ellipsis),
                      onDeleted: () => _selectPlace(null)))),
        Expanded(
            child: _place == null &&
                    _controller.text.trim().runes.length <
                        SearchResult.minQueryLength
                ? _buildSuggestions(isDark, telugu)
                : _buildBody(isDark)),
      ]),
    );
  }

  Widget _buildSuggestions(bool isDark, bool telugu) {
    return ListView(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      children: [
        if (_recent.isNotEmpty) ...[
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                tr('recent_searches'),
                style: TextStyle(
                  fontWeight: FontWeight.w700,
                  fontSize: 14,
                  color: isDark ? AppColors.textLight : AppColors.textDark,
                ),
              ),
              GestureDetector(
                onTap: () {
                  setState(() => _recent.clear());
                  _saveRecent();
                },
                child: Text(
                  telugu ? 'అన్నీ తీసివేయి' : 'Clear all',
                  style: const TextStyle(
                    fontSize: 12,
                    color: AppColors.primary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          ..._recent.map((q) => ListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                leading: Icon(
                  Icons.history_rounded,
                  color: isDark ? AppColors.iconMutedDark : AppColors.textMuted,
                  size: 20,
                ),
                title: Text(
                  q,
                  style: TextStyle(
                    fontSize: 14,
                    color: isDark ? AppColors.textLight : AppColors.textDark,
                  ),
                ),
                trailing: IconButton(
                  icon: Icon(
                    Icons.close_rounded,
                    size: 18,
                    color:
                        isDark ? AppColors.iconMutedDark : AppColors.textMuted,
                  ),
                  onPressed: () {
                    setState(() => _recent.remove(q));
                    _saveRecent();
                  },
                ),
                onTap: () {
                  _controller.text = q;
                  _runSearch(q);
                },
              )),
          const SizedBox(height: 16),
        ],
        if (_trending.isNotEmpty) ...[
          Text(
            tr('trending_searches'),
            style: TextStyle(
              fontWeight: FontWeight.w700,
              fontSize: 14,
              color: isDark ? AppColors.textLight : AppColors.textDark,
            ),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: _trending
                .map((t) => GestureDetector(
                      onTap: () {
                        _controller.text = t;
                        _runSearch(t);
                      },
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 8),
                        decoration: BoxDecoration(
                          color: isDark
                              ? AppColors.surfaceElevatedDark
                              : AppColors.chipBg,
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(
                            color: isDark
                                ? AppColors.borderDark
                                : AppColors.borderLight,
                          ),
                        ),
                        child: Text(
                          t,
                          style: TextStyle(
                            fontSize: 12.5,
                            fontWeight: FontWeight.w500,
                            color: isDark
                                ? AppColors.textLight
                                : AppColors.textDark,
                          ),
                        ),
                      ),
                    ))
                .toList(),
          ),
        ],
      ],
    );
  }

  Widget _buildBody(bool isDark) {
    final response = _response;
    if (_matches.isNotEmpty && (_isLoading || response == null)) {
      return ListView(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          children: [
            if (_isLoading) const LinearProgressIndicator(),
            SearchPlaces(places: _matches, onSelect: _selectPlace),
            if (_errorKind != null) _buildErrorBanner(isDark),
          ]);
    }
    // Results already on screen stay there, with the message above them.
    if (_errorKind != null && response == null) return _buildError(isDark);
    if (response == null) {
      return _isLoading
          ? const Center(
              child: CircularProgressIndicator(color: AppColors.primary))
          : const SizedBox.shrink();
    }
    final Widget results;
    if (_matches.isEmpty &&
        (response.isEmpty ||
            (!response.hasSections &&
                !response.hasNext &&
                response.locations.isEmpty &&
                response.related.isEmpty &&
                response.suggestions.isEmpty))) {
      // Older backend (articles only), or "No results found".
      results = _buildResults(isDark);
    } else {
      results = UniversalSearchResults(
        key: ObjectKey(response),
        result: response,
        query: _shownQuery,
        fallbackPlaces: _matches,
        placeLabel: _place?.label(AppState.instance.language == 'Telugu'),
        onPlace: _selectPlace,
        adOpportunities: _adOpportunities,
        adRequestsEnabled: !_isLoading,
        presentedArticles: _presentedResults,
        onSearchTerm: _searchTerm,
      );
    }
    return Column(
      children: [
        if (_errorKind != null) _buildErrorBanner(isDark),
        Expanded(
          child: Stack(
            children: [
              Positioned.fill(
                  child: RefreshIndicator(
                      onRefresh: () => _runSearch(_controller.text,
                          submitted: false, force: true),
                      child: results)),
              if (_isLoading)
                const Positioned(
                  top: 0,
                  left: 0,
                  right: 0,
                  child: LinearProgressIndicator(
                      minHeight: 2, color: AppColors.primary),
                ),
            ],
          ),
        ),
      ],
    );
  }

  String get _errorText {
    final kind = _errorKind!;
    if (kind == SearchErrorKind.invalidQuery &&
        (_errorMessage?.isNotEmpty ?? false)) {
      return _errorMessage!;
    }
    return searchErrorMessage(kind);
  }

  Widget _buildErrorBanner(bool isDark) {
    final telugu = AppState.instance.language == 'Telugu';
    return ColoredBox(
      color: isDark ? AppColors.surfaceElevatedDark : AppColors.chipBg,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 6, 8, 6),
        child: Row(
          children: [
            Expanded(
              child: Text(
                _errorText,
                key: const ValueKey('search_error_message'),
                style: TextStyle(
                  fontSize: 13,
                  color: isDark ? AppColors.textLight : AppColors.textDark,
                ),
              ),
            ),
            if (_errorKind == SearchErrorKind.unavailable)
              TextButton(
                key: const ValueKey('search_retry'),
                onPressed:
                    _isLoading ? null : () => _runSearch(_controller.text),
                child: Text(telugu ? 'మళ్లీ ప్రయత్నించండి' : 'Retry'),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildError(bool isDark) {
    final telugu = AppState.instance.language == 'Telugu';
    final kind = _errorKind!;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              kind == SearchErrorKind.unavailable
                  ? Icons.cloud_off_rounded
                  : Icons.error_outline_rounded,
              size: 48,
              color: isDark ? Colors.white38 : Colors.black38,
            ),
            const SizedBox(height: 12),
            Text(
              _errorText,
              key: const ValueKey('search_error_message'),
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 14,
                color: isDark ? AppColors.textLight : AppColors.textDark,
              ),
            ),
            // 429 gets no Retry button: the backend asks not to retry at
            // once; the reader can search again after a moment.
            if (kind == SearchErrorKind.unavailable) ...[
              const SizedBox(height: 12),
              OutlinedButton.icon(
                key: const ValueKey('search_retry'),
                onPressed:
                    _isLoading ? null : () => _runSearch(_controller.text),
                icon: const Icon(Icons.refresh_rounded),
                label: Text(telugu ? 'మళ్లీ ప్రయత్నించండి' : 'Retry'),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildResults(bool isDark) {
    if (_results.isEmpty) {
      final telugu = AppState.instance.language == 'Telugu';
      final muted = isDark ? AppColors.textSecondaryDark : AppColors.textMuted;
      return Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.search_off_rounded,
                size: 56,
                color: isDark ? Colors.white24 : Colors.black26,
              ),
              const SizedBox(height: 12),
              Text(
                tr('no_results'),
                style: TextStyle(
                  color: isDark ? AppColors.textLight : AppColors.textDark,
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                telugu ? 'మరో పదంతో ప్రయత్నించండి' : 'Try another keyword',
                style: TextStyle(color: muted, fontSize: 13),
              ),
              if (_suggestions.isNotEmpty) ...[
                const SizedBox(height: 20),
                Text(
                  telugu ? 'ఇవి ప్రయత్నించండి' : 'Try these',
                  style: TextStyle(
                    color: muted,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.3,
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final s in _suggestions)
                      ActionChip(
                        key: ValueKey('search_suggestion_$s'),
                        avatar: const Icon(Icons.search_rounded, size: 16),
                        label: Text(s),
                        onPressed: () => _searchTerm(s),
                      ),
                  ],
                ),
              ],
            ],
          ),
        ),
      );
    }
    return ListView.separated(
      padding: const EdgeInsets.all(16),
      itemCount: _presentedResults.length,
      separatorBuilder: (_, __) => Divider(
        height: 16,
        color: isDark ? AppColors.borderDark : AppColors.borderLight,
      ),
      itemBuilder: (context, index) {
        final item = _presentedResults[index];
        if (item.isAd) {
          return UnifiedAdWidget(
            ad: item.ad!,
            placementZone: 'search',
            exposureKey: item.stableKey,
          );
        }

        final article = item.content!;
        return IndexedAdBoundary(
            key: ValueKey(
                'search_boundary_${identityHashCode(_response)}_${article.id}'),
            controller: _adOpportunities,
            requestEnabled: !_isLoading,
            index: index + 1,
            total: _results.length,
            language: article.language,
            category: article.category,
            child: SearchArticleTile(article: article));
      },
    );
  }

  @override
  void dispose() {
    AppState.instance.removeListener(_onPollIdentityChanged);
    _debounce?.cancel();
    _inFlight?.cancel();
    _autocomplete?.cancel();
    _adOpportunities.dispose();
    _controller.dispose();
    _focusNode.dispose();
    super.dispose();
  }
}
