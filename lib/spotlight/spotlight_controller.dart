import 'dart:async';
import '../core/network/api_response.dart';
import '../repositories/ugc_repository.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import '../models/spotlight_item.dart';
import '../widgets/ads/ad_presentation_resolver.dart';
import '../models/ad_banner.dart';
import '../models/news_article.dart';
import '../models/poll.dart';
import '../services/poll_exposure.dart';
import '../services/analytics_queue.dart';
import '../services/api_service.dart';
import '../services/ad_delivery_service.dart';
import '../repositories/ad_repository.dart';
import '../core/ads/ad_host_capabilities.dart';
import '../core/ads/ad_opportunity.dart';
import '../repositories/feed_repository.dart';
import '../repositories/news_article_repository.dart';
import '../repositories/top_stories_repository.dart';
import '../services/notification_service.dart';
import '../state/app_state.dart';
import '../core/errors/app_exception.dart';
import '../core/state/feed_state.dart';
import 'spotlight_state.dart';

class SpotlightController extends ChangeNotifier {
  final FeedRepository _feedRepository;
  final TopStoriesRepository _topStoriesRepository;
  List<TopStory> _topStories = [];
  String? _topQueryKey;
  DateTime? _lastTopAttempt;
  bool _topInvalid = false;
  DateTime? _topRetryAt;
  Timer? _topRetryTimer;

  bool get canRefreshTopStories =>
      !_topInvalid &&
      (_topRetryAt == null || !DateTime.now().isBefore(_topRetryAt!));

  String? topStoryLabel(NewsArticle article) {
    for (final item in _topStories) {
      if (item.article.id != article.id ||
          item.article.contentKind != article.contentKind) {
        continue;
      }
      if (item.highlight && item.reason == 'editorial') {
        return "Editor's pick";
      }
      if (item.highlight) {
        return 'Editorial highlight';
      }
      if (item.reason == 'popular_recent') {
        return 'Popular recently';
      }
      return null;
    }
    return null;
  }

  final String? initialStoryId;

  /// The story a notification opened. Kept as the first card on every feed
  /// build — it may be older than the first page, or outside this tab's
  /// coverage — until the reader changes category, tab or location.
  NewsArticle? _pinned;

  SpotlightState _state;
  SpotlightState get state => _state;

  final List<dynamic> _postersPool = [];
  final List<Poll> _pollsPool = [];
  final List<NewsArticle> _ugcItems = [];
  String? _ugcCursor;
  bool _ugcHasMore = true;
  bool _articleHasMore = true;
  final Set<String> _dismissedSlots = {};
  late final AdOpportunity _adOpportunities;
  int _lastAdProbeIndex = 0;
  // Pagination only appends. A refresh replaces the entire set of slots.
  bool _refreshingStories = false;

  // Count only article and citizen news pages, never ads or utility cards.
  static const _quoteInterval = 7;
  int _nextQuote = _quoteInterval;
  int _furthestStory = 0;
  Future<Map<String, dynamic>?>? _pendingQuote;
  Timer? _overlayTimer;
  int _requestGeneration = 0;
  bool _disposed = false;
  int _paginationSequence = 0;

  // Performance caches & debouncers
  final Map<String, NewsArticle> _detailCache = {};
  DateTime? _lastPrefetchTime;
  static const Duration _prefetchDebounce = Duration(milliseconds: 600);

  NewsArticle? getCachedDetail(String key) => _detailCache[key];
  void cacheDetail(String key, NewsArticle article) {
    _detailCache[key] = article;
  }

  late String _preferencesIdentity;
  String get _currentPreferencesIdentity => [
        ApiService.pollContextKey,
        AppState.instance.contentLanguage,
        AppState.instance.stateName,
        AppState.instance.district,
        AppState.instance.city,
        AppState.instance.subdistrict,
        AppState.instance.village,
        AppState.instance.isLoggedIn,
        AppState.instance.userId,
        AppState.instance.hasValidLocation,
      ].join('|');

  void _onPreferencesChanged() {
    final identity = _currentPreferencesIdentity;
    if (identity == _preferencesIdentity || _disposed) {
      return;
    }
    _preferencesIdentity = identity;
    _pollsPool.clear();
    _postersPool.clear();
    updateLocation();
  }

  SpotlightController({
    FeedRepository? feedRepository,
    TopStoriesRepository? topStoriesRepository,
    AdRepository? adRepository,
    DateTime Function()? adNow,
    Future<void> Function(Duration)? adWait,
    String? initialCategory,
    bool isLocal = false,
    this.initialStoryId,
    NewsArticle? pinnedArticle,
  })  : _feedRepository = feedRepository ?? FeedRepository.instance,
        _topStoriesRepository =
            topStoriesRepository ?? TopStoriesRepository.instance,
        _pinned = pinnedArticle,
        _state = SpotlightState.initial(
          category: initialCategory,
          locationName: AppState.instance.displayLocation,
        ).copyWith(
          isLocalNews: isLocal,
          // Shown at once, before the feed request returns.
          feed: pinnedArticle == null
              ? null
              : [SpotlightItem.standard(pinnedArticle)],
          isLoading: pinnedArticle == null ? null : false,
        ) {
    _preferencesIdentity = _currentPreferencesIdentity;
    _adOpportunities = AdOpportunity(AdHostCapabilities.spotlight,
        repository: adRepository, now: adNow, wait: adWait);
    _adOpportunities.addListener(_acceptAdOffers);
    AppState.instance.addListener(_onPreferencesChanged);
    startOverlayTimer();
    loadFeed(refresh: true);
  }

  @override
  void dispose() {
    AppState.instance.removeListener(_onPreferencesChanged);
    _disposed = true;
    _adOpportunities.removeListener(_acceptAdOffers);
    _adOpportunities.dispose();
    ++_requestGeneration;
    _overlayTimer?.cancel();
    _topRetryTimer?.cancel();
    overlayVisible.dispose();
    super.dispose();
  }

  /// How long the chrome stays up before fading.
  ///
  /// Four seconds was not enough to notice the controls and reach the ones in
  /// the far corners, so taps aimed at the + and refresh buttons landed after
  /// IgnorePointer had already engaged and did nothing at all.
  static const Duration _overlayDwell = Duration(seconds: 6);

  /// Chrome visibility, deliberately kept off [notifyListeners].
  ///
  /// The feed PageView is built inside an AnimatedBuilder on this controller,
  /// so notifying for a chrome toggle rebuilt every visible card — and since
  /// the chrome is toggled on every page change, that rebuild landed exactly
  /// as the pager was settling. That is the stutter on ad and poster pages,
  /// which are the heaviest to rebuild. A separate notifier lets the overlays
  /// repaint without touching the feed.
  final ValueNotifier<bool> overlayVisible = ValueNotifier<bool>(true);

  void _setOverlayVisible(bool visible) {
    _state = _state.copyWith(showOverlays: visible);
    overlayVisible.value = visible;
  }

  void startOverlayTimer() {
    _overlayTimer?.cancel();
    _setOverlayVisible(true);
    _overlayTimer = Timer(_overlayDwell, () => _setOverlayVisible(false));
  }

  /// Shows the chrome and leaves it up, with no hide timer running.
  ///
  /// For the utility cards (poll, poster, ad, info): their controls are the
  /// point of the card, so they must not fade out from under the reader.
  void showOverlayPersistently() {
    _overlayTimer?.cancel();
    if (_state.showOverlays) {
      return;
    }
    _setOverlayVisible(true);
  }

  void toggleOverlay() {
    HapticFeedback.selectionClick();
    if (_state.showOverlays) {
      hideOverlay();
    } else {
      startOverlayTimer();
    }
  }

  void hideOverlay() {
    _overlayTimer?.cancel();
    _setOverlayVisible(false);
  }

  void resetOverlayTimer() {
    startOverlayTimer();
  }

  void showOverlayWithTimer() {
    startOverlayTimer();
  }

  Completer<void>? _currentFetchCompleter;

  /// Loads feed using the unified FeedRepository data layer.
  /// Enforces request generation IDs to prevent stale or mixed-location stories.
  Future<void> loadFeed({bool refresh = false}) async {
    if (_disposed) {
      return;
    }
    if (_state.isTopStories) {
      // A finite ranked response: never append or request a next page.
      if (refresh) await _loadTopStories();
      return;
    }
    if (_state.isFetching && !refresh) {
      await _currentFetchCompleter?.future;
      return;
    }
    if (!_state.hasMore && !refresh) {
      return;
    }

    final gen = refresh ? ++_requestGeneration : _requestGeneration;
    final seq = ++_paginationSequence;
    final completer = Completer<void>();
    _currentFetchCompleter = completer;

    if (refresh) {
      _refreshingStories = true;
      _pollsPool.clear();
      _adOpportunities.reset();
      _lastAdProbeIndex = 0;
      _nextQuote = _quoteInterval;
      _furthestStory = 0;
      _pendingQuote = null;
      AdDeliveryService.instance.resetSession();
      _state = _state.copyWith(
        isFetching: true,
        clearError: true,
        generation: gen,
      );
      notifyListeners();
    } else {
      _state = _state.copyWith(isFetching: true);
      notifyListeners();
    }

    try {
      final isLocal = _state.isLocalNews;
      final category = _state.selectedCategory;
      final app = AppState.instance;
      // Same rule as Home: the news language only, null = all languages.
      final lang = app.contentLanguage;
      // Backend contract (Oct 2026): after a place is chosen every feed call
      // carries it — state, district, subdistrict and village. Main shows
      // global news plus that state's and place's news; Local stays strict.
      // With no place chosen, main sends none (broad feed) rather than the
      // placeholder state.
      final place = app.feedPlace;
      final selectedState = place.state;
      final district = place.district;
      final city = app.feedCity;
      final subdistrict = place.subdistrict;
      final village = place.village;
      final scope = isLocal ? 'local' : 'main';
      final currentArticles = _state.feed
          .map((item) => item.article)
          .whereType<NewsArticle>()
          .where((article) => !article.isUgc)
          .toList();
      final current = FeedState<NewsArticle>.success(
          items: currentArticles,
          nextCursor: _state.nextCursor,
          hasMore: _articleHasMore);
      // Location is sent in both modes (backend contract, verified live):
      // scope=main returns the broad newest-first feed and never hides other
      // districts; scope=local returns only that place's stories.
      final articleState = selectedState;
      final articleDistrict = district;
      final articleCity = city;
      final primary = refresh
          ? _feedRepository.getInitialFeed(
              scope: scope,
              category: category,
              lang: lang,
              state: articleState,
              district: articleDistrict,
              city: articleCity,
              // Local: the full place. The backend returns the district's
              // news (district + village/mandal) and uses mandal/village only
              // to rank nearby stories first. Main sends none of them.
              subdistrict: subdistrict,
              village: village,
              pageSize: 25,
              forceRefresh: true)
          : _articleHasMore
              ? _feedRepository.loadNextPage(
                  currentState: current,
                  scope: scope,
                  category: category,
                  lang: lang,
                  state: articleState,
                  district: articleDistrict,
                  city: articleCity,
                  subdistrict: subdistrict,
                  village: village,
                  pageSize: 25)
              : Future.value(current);
      final community = (refresh || _ugcHasMore)
          ? UgcRepository.instance
              .getUgcFeed(
                  cursor: refresh ? null : _ugcCursor,
                  scope: scope,
                  // The reader's place in both modes. Citizen posts approved
                  // at village / mandal / district level are shown by the
                  // backend only to readers in that area: without it a guest
                  // missed them, while a logged-in reader got them through
                  // the saved profile location — different news per login.
                  state: selectedState,
                  district: district,
                  subdistrict: subdistrict,
                  village: village)
              .catchError((Object e) =>
                  ApiResponse<List<NewsArticle>>.error(message: e.toString()))
          : Future.value(
              ApiResponse<List<NewsArticle>>.success(<NewsArticle>[]));
      // Polls can span several server pages. Start them alongside news, but
      // never hold the first story or its ad decision for optional cards.
      var published = false;
      Future<void> loadPosters() async {
        final rows =
            await ApiService.instance.getPosters(pageSize: 10, lang: lang);
        if (_disposed || gen != _requestGeneration || rows.isEmpty) return;
        _postersPool
          ..clear()
          ..addAll(rows);
        if (published) _insertLateCards(posters: true);
      }

      Future<void> loadPolls() async {
        final sequence = ++_pollRefreshSequence;
        final identity = ApiService.pollContextKey;
        final polls = await ApiService.instance.getPolls();
        if (polls.isEmpty) return;
        await PollExposure.instance.ready();
        if (_disposed ||
            gen != _requestGeneration ||
            sequence != _pollRefreshSequence ||
            identity != ApiService.pollContextKey) {
          return;
        }
        _pollsPool
          ..clear()
          ..addAll(polls);
        if (published) _insertLateCards(posters: false);
      }

      final extras = Future.wait<void>([
        if (refresh && _postersPool.isEmpty) loadPosters(),
        if (refresh) loadPolls(),
      ]).then<void>((_) {}, onError: (Object error) {
        debugPrint('[Spotlight] Optional cards unavailable: $error');
      });
      final (feedState, ugc) = await (primary, community).wait;
      // Preserve the poster-only fallback when neither source has news.
      if (feedState.items.isEmpty &&
          (ugc.data?.isEmpty ?? true) &&
          _pinned == null) {
        await extras;
      }
      if (_disposed ||
          gen != _requestGeneration ||
          seq != _paginationSequence) {
        return;
      }
      final failure = feedState.errorMessage ?? feedState.refreshErrorMessage;
      if (refresh) _dismissedSlots.clear();
      if (!ugc.hasErrors) {
        // A refreshed page one replaces the list; a failed one leaves it.
        if (refresh) _ugcItems.clear();
        final ids = _ugcItems.map((item) => item.id).toSet();
        _ugcItems.addAll((ugc.data ?? []).where((item) => ids.add(item.id)));
        _ugcCursor = ugc.nextCursor;
        _ugcHasMore = ugc.nextCursor != null;
      }
      if (failure != null &&
          feedState.items.isEmpty &&
          _ugcItems.isEmpty &&
          _postersPool.isEmpty &&
          _pollsPool.isEmpty) {
        throw ApiException(failure);
      }
      _articleHasMore = feedState.hasMore;
      final seen = <String>{};
      // Main: global and state news only. Local: district, mandal and
      // village news of the reader's own district.
      final stories = [
        ...feedState.items,
        ..._ugcItems,
      ]
          .where(
              (item) => belongsToTab(item, local: isLocal, district: district))
          .where((item) => seen.add('${item.contentKind}:${item.id}'))
          .toList()
        ..sort((a, b) => b.publishedAt.compareTo(a.publishedAt));
      final pinned = _pinned;
      if (pinned != null) {
        stories.removeWhere((item) =>
            item.contentKind == pinned.contentKind && item.id == pinned.id);
      }
      final rebuilt = _composeCards([
        if (pinned != null) SpotlightItem.standard(pinned),
        for (final story in stories) SpotlightItem.standard(story),
      ]);
      // A further page only adds to the end. Rebuilt from scratch, the list
      // re-sorted stories by date and re-spaced posters, polls and ads, so
      // items already shown moved: the next card, already loaded, turned
      // into another story and reloaded — the blink while scrolling.
      final updatedFeed = refresh ? rebuilt : appendOnly(_state.feed, rebuilt);
      final hasMore = _articleHasMore || _ugcHasMore;
      if (updatedFeed.isNotEmpty && hasMore) {
        updatedFeed.add(SpotlightItem.shimmer());
      }
      _state = _state.copyWith(
          feed: updatedFeed,
          nextCursor: feedState.nextCursor,
          clearCursor: feedState.nextCursor == null,
          hasMore: hasMore,
          isLoading: false,
          isFetching: false,
          errorMessage: failure,
          clearError: failure == null);
      published = true;
      if (stories.isNotEmpty) {
        NotificationService.instance.requestPermissionAfterArticlesLoaded();
      }
      // A page whose stories all belong to the other tab adds nothing
      // visible; fetch on (a few pages at most) so the feed never stalls.
      final grew = stories.length > _visibleStoryCount;
      _visibleStoryCount = stories.length;
      if ((refresh ? stories.length < 3 : !grew) &&
          hasMore &&
          _emptyPageStreak < 3) {
        _emptyPageStreak++;
        _autoLoadMore = true;
      } else {
        _emptyPageStreak = 0;
      }
    } catch (e) {
      if (gen != _requestGeneration) {
        return;
      }
      debugPrint('[SpotlightController] feed load error: $e');
      _state = _state.copyWith(
        isLoading: false,
        isFetching: false,
        errorMessage: e is AppException
            ? e.message
            : 'కంటెంట్ లోడ్ చేయడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.',
      );
    } finally {
      if (gen == _requestGeneration) {
        _refreshingStories = false;
        _state = _state.copyWith(isFetching: false);
      }
      if (identical(_currentFetchCompleter, completer)) {
        _currentFetchCompleter = null;
      }
      if (!completer.isCompleted) {
        completer.complete();
      }
      if (!_disposed) notifyListeners();
      if (!_disposed && gen == _requestGeneration) {
        _acceptAdOffers();
        unawaited(_requestNearbyAd(_lastAdProbeIndex));
      }
      if (_autoLoadMore && !_disposed && gen == _requestGeneration) {
        _autoLoadMore = false;
        unawaited(loadFeed());
      }
    }
  }

  // During late delivery the existing page keys, active story and ad
  // boundaries must stay in place. Only insert after the reader's index.
  void _insertLateCards({required bool posters}) {
    final before = _state.feed;
    final after = _composeCards(before,
        afterIndex: _lastAdProbeIndex,
        includePosters: posters,
        includePolls: !posters);
    if (after.length == before.length) return;
    _state = _state.copyWith(feed: after);
    notifyListeners();
  }

  List<SpotlightItem> _composeCards(List<SpotlightItem> pages,
      {int afterIndex = -1,
      bool includePosters = true,
      bool includePolls = true}) {
    final posterIds = <String>{};
    final posters = includePosters
        ? _postersPool
            .whereType<Map>()
            .expand((json) =>
                SpotlightItem.posterPages(Map<String, dynamic>.from(json)))
            .where((item) => posterIds.add(item.id))
            .toList()
        : const <SpotlightItem>[];
    final polls = includePolls && _pollsPool.isNotEmpty
        ? PollExposure.instance.eligible(_pollsPool)
        : const <Poll>[];
    if (posters.isEmpty && polls.isEmpty) return pages;
    final content = <SpotlightItem>[];
    var position = 0;
    var posterIndex = 0;
    var pollIndex = 0;
    for (var i = 0; i < pages.length; i++) {
      final page = pages[i];
      if (page.type == SpotlightType.shimmer) continue;
      content.add(page);
      if (page.article == null || identical(page.article, _pinned)) continue;
      position++;
      if (i < afterIndex) continue;
      // An existing ad owns this exact story boundary.
      if (i + 1 < pages.length && pages[i + 1].type == SpotlightType.ad) {
        content.add(pages[++i]);
      }
      if (position % 5 == 0 && posterIndex < posters.length) {
        content.add(posters[posterIndex++]);
      }
      if (position % 8 == 0 && pollIndex < polls.length) {
        content.add(SpotlightItem.poll(polls[pollIndex++]));
      }
    }
    content.addAll(posters.skip(posterIndex));
    if (pages.isNotEmpty && pages.last.type == SpotlightType.shimmer) {
      content.add(pages.last);
    }
    return content;
  }

  /// The feed after a further page: [shown] kept exactly as it is (same
  /// items, same places), then the items of [rebuilt] it does not already
  /// hold, in their order. Stories already in the feed are never added a
  /// second time; the loading placeholder is dropped.
  @visibleForTesting
  static List<SpotlightItem> appendOnly(
      List<SpotlightItem> shown, List<SpotlightItem> rebuilt) {
    String key(SpotlightItem i) => '${i.type.name}:${i.id}';
    String? story(SpotlightItem i) =>
        i.article == null ? null : '${i.article!.contentKind}:${i.article!.id}';
    final kept = shown.where((i) => i.type != SpotlightType.shimmer).toList();
    final keys = {for (final i in kept) key(i)};
    final stories = {for (final i in kept) story(i)}..remove(null);
    return [
      ...kept,
      for (final i in rebuilt)
        if (i.type != SpotlightType.shimmer &&
            !keys.contains(key(i)) &&
            !stories.contains(story(i)))
          i,
    ];
  }

  int _visibleStoryCount = 0;
  int _emptyPageStreak = 0;
  bool _autoLoadMore = false;

  static const _mainLevels = {
    'global',
    'national',
    'international',
    'country',
    'state',
    '',
  };
  static const _localLevels = {
    'district',
    'local',
    'mandal',
    'subdistrict',
    'village',
    'city',
  };

  /// True for a district, mandal or village story — one the Local tab shows.
  static bool isLocalStory(NewsArticle a) =>
      _localLevels.contains(a.coverageLevel.trim().toLowerCase());

  /// Main shows global and state news; Local shows district, mandal and
  /// village news of the reader's district. Uses the story's
  /// coverage_level (citizen posts get it from their place fields).
  @visibleForTesting
  static bool belongsToTab(NewsArticle a,
      {required bool local, required String district}) {
    final level = a.coverageLevel.trim().toLowerCase();
    if (!local) {
      return _mainLevels.contains(level);
    }
    if (!_localLevels.contains(level)) {
      return false;
    }
    final mine = district.trim().toLowerCase();
    final theirs = (a.district ?? '').trim().toLowerCase();
    return mine.isEmpty || theirs.isEmpty || theirs == mine;
  }

  /// Placement is computed from parent content, never from elapsed swipe time.
  bool evaluateAndInjectAdAfter(int currentIndex) => false;

  /// Removes a completed or dismissed ad to ensure NO REPEAT on back-swipe.
  void removeAdAt(int index) {
    if (index >= 0 &&
        index < _state.feed.length &&
        _state.feed[index].type == SpotlightType.ad) {
      _dismissedSlots.add(_state.feed[index].id);
      final updated = List<SpotlightItem>.from(_state.feed);
      updated.removeAt(index);
      _state = _state.copyWith(feed: updated);
      notifyListeners();
      debugPrint(
          '[SpotlightController] Ad at $index removed to prevent repeat on back swipe.');
    }
  }

  void removeAdExposure(String exposureId) {
    final index = _state.feed
        .indexWhere((item) => item.adBanner?.exposureId == exposureId);
    if (index < 0) return;
    final host = _state.feed[index];
    if (host.article == null) {
      removeAdAt(index);
      return;
    }
    _dismissedSlots.add('ad_$exposureId');
    final updated = List<SpotlightItem>.of(_state.feed);
    updated[index] = host.withRail(null);
    _state = _state.copyWith(feed: updated);
    notifyListeners();
  }

  /// Switches category filter, cancels stale requests, resets cursor, and reloads.
  Future<void> setTopStories(bool enabled) async {
    if (_disposed || _state.isTopStories == enabled) {
      return;
    }
    ++_requestGeneration;
    _autoLoadMore = false;
    _topRetryTimer?.cancel();
    _pinned = null;
    _detailCache.clear();
    _state = _state.copyWith(
      isTopStories: enabled,
      feed: const [],
      isLoading: true,
      isFetching: false,
      hasMore: !enabled,
      clearCursor: true,
      clearError: true,
      generation: _requestGeneration,
    );
    notifyListeners();
    startOverlayTimer();
    await loadFeed(refresh: true);
  }

  Future<void> _loadTopStories() async {
    final query = TopStoriesQuery.current();
    final sameQuery = _topQueryKey == query.key;
    // Coalesce button taps; automatic refreshes are separately limited to 60s.
    if (sameQuery && _state.isFetching) {
      return;
    }
    if (sameQuery && _topInvalid && !_state.isLoading) {
      return;
    }
    if (sameQuery &&
        !_state.isLoading &&
        _lastTopAttempt != null &&
        DateTime.now().difference(_lastTopAttempt!) <
            const Duration(seconds: 5)) {
      _state = _state.copyWith(isLoading: false, isFetching: false);
      notifyListeners();
      return;
    }
    if (!sameQuery) {
      _topStories = [];
      _topInvalid = false;
      _topRetryAt = null;
    }
    _topQueryKey = query.key;
    _lastTopAttempt = DateTime.now();
    final gen = ++_requestGeneration;
    _state = _state.copyWith(
        isFetching: true,
        clearError: true,
        hasMore: false,
        clearCursor: true,
        generation: gen);
    notifyListeners();
    final result = await _topStoriesRepository.fetch(query);
    if (_disposed ||
        gen != _requestGeneration ||
        !_state.isTopStories ||
        query.key != TopStoriesQuery.current().key) {
      return;
    }
    _topStories = result.items;
    _topInvalid = result.invalid;
    _topRetryAt = result.retryAt;
    _topRetryTimer?.cancel();
    if (_topRetryAt != null && _topRetryAt!.isAfter(DateTime.now())) {
      _topRetryTimer = Timer(_topRetryAt!.difference(DateTime.now()), () {
        if (!_disposed && _state.isTopStories) notifyListeners();
      });
    }
    _state = _state.copyWith(
      feed: result.items
          .map((item) => SpotlightItem.standard(item.article))
          .toList(),
      isLoading: false,
      isFetching: false,
      hasMore: false,
      errorMessage: result.error,
      clearError: result.error == null,
    );
    notifyListeners();
  }

  void refreshTopStoriesIfStale() {
    if (!_state.isTopStories || _state.isFetching || _topInvalid) {
      return;
    }
    if (_lastTopAttempt == null ||
        DateTime.now().difference(_lastTopAttempt!) >=
            const Duration(seconds: 60)) {
      unawaited(loadFeed(refresh: true));
    }
  }

  Future<void> selectCategory(String? category) async {
    if (_state.isTopStories) {
      return;
    }
    final trimmed = category?.trim();
    final cat =
        (trimmed == null || trimmed.isEmpty || trimmed.toLowerCase() == 'all')
            ? null
            : trimmed;
    if (_state.selectedCategory == cat) {
      return;
    }

    HapticFeedback.selectionClick();
    ++_requestGeneration;
    _pinned = null;
    _state = _state.copyWith(
      selectedCategory: cat,
      clearCategory: cat == null,
      feed: const [],
      isLoading: true,
      hasMore: true,
      clearCursor: true,
    );
    notifyListeners();
    await loadFeed(refresh: true);
  }

  /// Toggles between Global and Local news feeds.
  Future<void> toggleMode(bool isLocal) async {
    if (_state.isTopStories) await setTopStories(false);
    if (_state.isLocalNews == isLocal) {
      return;
    }
    HapticFeedback.selectionClick();
    ++_requestGeneration;
    _pinned = null;
    _state = _state.copyWith(
      isLocalNews: isLocal,
      locationName: AppState.instance.displayLocation,
      feed: const [],
      isLoading: true,
      hasMore: true,
      clearCursor: true,
    );
    notifyListeners();
    await loadFeed(refresh: true);
  }

  int _pollRefreshSequence = 0;
  Future<void> refreshPolls() async {
    if (_disposed || _state.isTopStories || _state.isFetching) return;
    final sequence = ++_pollRefreshSequence;
    final generation = _requestGeneration;
    final identity = ApiService.pollContextKey;
    final polls = await ApiService.instance.getPolls();
    await PollExposure.instance.ready();
    if (_disposed ||
        sequence != _pollRefreshSequence ||
        generation != _requestGeneration ||
        identity != ApiService.pollContextKey ||
        _state.isTopStories) {
      return;
    }
    _pollsPool
      ..clear()
      ..addAll(polls);
    final eligible = PollExposure.instance.eligible(polls);
    var index = 0;
    final feed = <SpotlightItem>[];
    for (final item in _state.feed) {
      if (item.type != SpotlightType.poll) {
        feed.add(item);
      } else if (index < eligible.length) {
        feed.add(SpotlightItem.poll(eligible[index++]));
      }
    }
    while (index < eligible.length) {
      feed.add(SpotlightItem.poll(eligible[index++]));
    }
    _state = _state.copyWith(feed: feed);
    notifyListeners();
  }

  void updatePoll(Poll fresh) {
    ++_pollRefreshSequence;
    final index = _pollsPool.indexWhere((p) => p.id == fresh.id);
    if (index >= 0) _pollsPool[index] = fresh;
    _state = _state.copyWith(feed: [
      for (final item in _state.feed)
        if (item.type != SpotlightType.poll || item.id != fresh.id)
          item
        else if (!fresh.closed)
          SpotlightItem.poll(fresh),
    ]);
    notifyListeners();
  }

  void removeUnavailablePoll(String id) {
    ++_pollRefreshSequence;
    _pollsPool.removeWhere((p) => p.id == id);
    _state = _state.copyWith(
        feed: _state.feed
            .where((i) => i.type != SpotlightType.poll || i.id != id)
            .toList());
    notifyListeners();
    unawaited(refreshPolls());
  }

  /// Refreshes feed for newly selected location, purging any stale location data.
  Future<void> updateLocation() async {
    HapticFeedback.lightImpact();
    ++_requestGeneration;
    _pinned = null;
    _state = _state.copyWith(
      locationName: AppState.instance.displayLocation,
      feed: const [],
      isLoading: true,
      isFetching: _state.isTopStories ? false : _state.isFetching,
      hasMore: true,
      clearCursor: true,
    );
    notifyListeners();
    await loadFeed(refresh: true);
  }

  /// Locates the story index for [storyId], or 0 if not found.
  int findInitialIndex(String? storyId) {
    if (storyId == null || storyId.isEmpty) {
      return 0;
    }
    final index = _state.feed.indexWhere(
        (item) => item.id == storyId || (item.article?.slug == storyId));
    return index >= 0 ? index : 0;
  }

  Future<void> refreshFeed() async {
    if (_state.isTopStories) {
      if (canRefreshTopStories) await loadFeed(refresh: true);
      return;
    }
    // A refresh shows each story as it is now — new images included — not
    // the full-article copies fetched earlier.
    NewsArticleRepository.instance.clearCache();
    unawaited(AnalyticsQueue.instance.track('feed_refresh', metadata: {
      'surface': 'spotlight',
      'scope': _state.isLocalNews ? 'local' : 'main',
    }));
    await loadFeed(refresh: true);
  }

  /// Debounced prefetch ensuring network requests are never fired in bursts on rapid flings.
  void prefetchNextPageIfNeeded(int currentIndex) {
    final changedPage = _lastAdProbeIndex != currentIndex;
    _lastAdProbeIndex = currentIndex;
    unawaited(_requestNearbyAd(currentIndex, revisit: changedPage));
    if (currentIndex < _state.feed.length - 6) {
      return;
    }
    if (_state.isFetching || !_state.hasMore) {
      return;
    }

    final now = DateTime.now();
    if (_lastPrefetchTime != null &&
        now.difference(_lastPrefetchTime!) < _prefetchDebounce) {
      return;
    }
    _lastPrefetchTime = now;
    loadFeed();
  }

  /// Reevaluate the current boundary on foreground/route return without
  /// fetching news or changing the insertion cadence.
  void recheckCurrentAd(int currentIndex) {
    _lastAdProbeIndex = currentIndex;
    unawaited(_requestNearbyAd(currentIndex, revisit: true));
  }

  /// A slow quote must never hold up news or replace a page already read.
  /// Wait for the current ad decision before taking an unused story gap.
  Future<void> _placeQuote(int index, int seen, SpotlightItem story) async {
    final pending = _pendingQuote;
    if (pending == null || seen < _nextQuote || seen < _furthestStory) return;
    final data = await pending;
    final feed = _state.feed;
    if (_disposed ||
        !identical(_pendingQuote, pending) ||
        _state.isTopStories ||
        _state.isFetching ||
        _lastAdProbeIndex != index ||
        seen < _furthestStory ||
        index >= feed.length ||
        feed[index].article != story.article ||
        feed[index].adBanner != null) {
      return;
    }
    if (index + 1 < feed.length &&
        feed[index + 1].article == null &&
        feed[index + 1].type != SpotlightType.shimmer) {
      return;
    }
    _pendingQuote = null;
    _nextQuote = seen + _quoteInterval;
    final value = data?['text'] ?? data?['quote'];
    if (value is! String || value.trim().isEmpty) return;
    final text = value.trim();
    final id = 'quote_${data?['id'] ?? seen}';
    if (feed.any((item) =>
        item.type == SpotlightType.quote &&
        (item.id == id || item.quoteText == text))) {
      return;
    }
    final quote = SpotlightItem(
        type: SpotlightType.quote,
        id: id,
        quoteText: text,
        title: data?['author']?.toString());
    _state = _state.copyWith(
        feed: List<SpotlightItem>.of(feed)..insert(index + 1, quote));
    notifyListeners();
  }

  Future<void> _requestNearbyAd(int currentIndex,
      {bool revisit = false}) async {
    if (_disposed ||
        _state.isTopStories ||
        _refreshingStories ||
        _state.feed.isEmpty) {
      return;
    }
    if (currentIndex < 0 || currentIndex >= _state.feed.length) return;
    final current = _state.feed[currentIndex];
    if (current.type == SpotlightType.quote) return;
    final stories = _state.feed.where((e) => e.article != null).toList();
    final seen = _state.feed
        .take(currentIndex + 1)
        .where((e) => e.article != null)
        .length;
    // Request only the current genuine story boundary. Fetching the next ad
    // speculatively can reserve managed capacity until expiry even if the
    // reader refreshes or leaves without reaching that story.
    // Ad/poster/poll pages never advance the content index.
    final slot = seen < 1 ? 1 : seen;
    if (current.article != null && seen >= _furthestStory) {
      _furthestStory = seen;
      if (seen >= _nextQuote - 4 && stories.length >= _nextQuote) {
        _pendingQuote ??= ApiService.instance
            .getRandomQuote(lang: AppState.instance.contentLanguage);
      }
    }
    if (slot <= stories.length) await _requestAdAtSlot(slot, stories, revisit);
    if (current.article != null && !_disposed) {
      await _placeQuote(currentIndex, seen, current);
    }
  }

  Future<void> _requestAdAtSlot(
      int slot, List<SpotlightItem> stories, bool revisit) async {
    final story = stories[slot - 1].article!;
    await _adOpportunities.probe(
      slot,
      stories.length,
      revisit: revisit,
      language: story.language,
      category: _state.selectedCategory,
      scope: _state.isLocalNews ? 'local' : 'main',
      prefetch: false,
    );
  }

  void _acceptAdOffers() {
    if (_disposed || _state.isTopStories || _refreshingStories) return;
    if (_adOpportunities.offers.isEmpty) return;
    // Avoid rescanning the feed for every past exposure on every swipe.
    final passed = _state.feed
        .take(_lastAdProbeIndex + 1)
        .where((item) => item.article != null)
        .length;
    for (final entry in _adOpportunities.offers.entries.toList()) {
      if (entry.key < passed) continue;
      _insertAdAtSlot(entry.key, entry.value);
    }
  }

  void _insertAdAtSlot(int slot, AdBanner offer) {
    // Bottom-sticky inventory is intentionally disabled in Spotlight only.
    if (offer.isBottomSticky ||
        _dismissedSlots.contains('ad_${offer.exposureId}') ||
        !offer.isFresh() ||
        _state.feed
            .any((item) => item.adBanner?.exposureId == offer.exposureId)) {
      return;
    }
    var count = 0;
    final items = List<SpotlightItem>.from(_state.feed);
    for (var i = 0; i < items.length; i++) {
      if (items[i].article != null) count++;
      if (count == slot) {
        // Check only this boundary. The next story can carry its own rail.
        final nextIsAd =
            i + 1 < items.length && items[i + 1].type == SpotlightType.ad;
        final rail = items[i].adBanner;
        if (rail?.isFresh() == true ||
            (nextIsAd && items[i + 1].adBanner!.isFresh())) {
          return;
        }
        if (AdPresentationResolver.resolve(offer, spotlight: true) ==
            AdPresentationMode.anchored) {
          // Never remove a page the reader has already reached.
          if (nextIsAd && i < _lastAdProbeIndex) return;
          if (nextIsAd) items.removeAt(i + 1);
          items[i] = items[i].withRail(offer);
          _state = _state.copyWith(feed: items);
          notifyListeners();
          return;
        }
        if (rail != null) items[i] = items[i].withRail(null);
        // The backend already checked this index. No second frequency/UX gate.
        final item = SpotlightItem(
            id: 'ad_${offer.exposureId}',
            type: SpotlightType.ad,
            adBanner: offer);
        // An ad arriving after a rapid swipe must not push the visible
        // quote away. A newly eligible ad takes priority on a story revisit.
        if (i + 1 < items.length && items[i + 1].type == SpotlightType.quote) {
          if (i < _lastAdProbeIndex) return;
          final displaced = items.removeAt(i + 1);
          // Keep the same quote at the next unoccupied gap rather than
          // changing the ad's index or losing the quote on a reverse swipe.
          for (var j = i + 1; j < items.length; j++) {
            if (items[j].article != null &&
                (j + 1 == items.length || items[j + 1].article != null)) {
              items.insert(j + 1, displaced);
              break;
            }
          }
        }
        if (nextIsAd) {
          // An expired slot may be replaced, never doubled beside its parent.
          items[i + 1] = item;
        } else {
          items.insert(i + 1, item);
        }
        _state = _state.copyWith(feed: items);
        notifyListeners();
        return;
      }
    }
  }
}
