import 'dart:async';
import '../core/ads/ad_insertion.dart';
import '../core/network/api_response.dart';
import '../repositories/ugc_repository.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import '../models/spotlight_item.dart';
import '../models/ad_banner.dart';
import '../models/news_article.dart';
import '../models/poll.dart';
import '../services/poll_exposure.dart';
import '../services/ad_delivery_service.dart';
import '../services/ad_manager.dart';
import '../services/poll_context.dart';
import '../services/analytics_queue.dart';
import '../services/api_service.dart';
import '../repositories/ad_repository.dart';
import '../repositories/feed_repository.dart';
import '../repositories/news_article_repository.dart';
import '../services/notification_service.dart';
import '../state/app_state.dart';
import '../core/errors/app_exception.dart';
import '../core/state/feed_state.dart';
import 'spotlight_state.dart';

class SpotlightController extends ChangeNotifier {
  final FeedRepository _feedRepository;
  final String? initialStoryId;

  /// The story a notification opened. Kept as the first card on every feed
  /// build — it may be older than the first page, or outside this tab's
  /// coverage — until the reader changes category, tab or location.
  NewsArticle? _pinned;

  SpotlightState _state;
  SpotlightState get state => _state;

  final List<dynamic> _postersPool = [];
  final List<Poll> _pollsPool = [];
  PollReader _pollReader = currentPollReader;
  int _pollRequest = 0;
  final List<NewsArticle> _ugcItems = [];
  String? _ugcCursor;
  bool _ugcHasMore = true;
  bool _articleHasMore = true;
  final Set<String> _dismissedSlots = {};
  final List<AdBanner> _adsPool = [];
  int? _adCatalogGeneration;
  DateTime? _adCatalogRetryAt;
  (int, Future<void>)? _manualRefresh;
  AdInsertionProgress _adInsertionProgress = AdInsertionProgress();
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
        AppState.instance.contentLanguage,
        AppState.instance.stateName,
        AppState.instance.district,
        AppState.instance.city,
        AppState.instance.subdistrict,
        AppState.instance.village,
        AppState.instance.isLoggedIn,
        AppState.instance.sessionId ?? AppState.instance.userId,
      ].join('|');

  void _onPreferencesChanged() {
    if (_disposed) return;
    final identity = _currentPreferencesIdentity;
    final reader = currentPollReader;
    final pollReaderChanged = reader != _pollReader;
    if (pollReaderChanged) {
      _pollReader = reader;
      _pollsPool.clear();
    }
    if (identity == _preferencesIdentity) {
      if (pollReaderChanged) unawaited(_reloadPollPool());
      return;
    }
    _preferencesIdentity = identity;
    updateLocation();
  }

  SpotlightController({
    FeedRepository? feedRepository,
    String? initialCategory,
    bool isLocal = false,
    this.initialStoryId,
    NewsArticle? pinnedArticle,
  })  : _feedRepository = feedRepository ?? FeedRepository.instance,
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
    AppState.instance.addListener(_onPreferencesChanged);
    startOverlayTimer();
    loadFeed(refresh: true);
  }

  @override
  void dispose() {
    AppState.instance.removeListener(_onPreferencesChanged);
    _disposed = true;
    ++_requestGeneration;
    _overlayTimer?.cancel();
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
    if (_state.showOverlays) return;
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
    if (_disposed) return;
    if (_state.isFetching && !refresh) {
      await _currentFetchCompleter?.future;
      return;
    }
    if (!_state.hasMore && !refresh) return;

    final gen = refresh ? ++_requestGeneration : _requestGeneration;
    final seq = ++_paginationSequence;
    final completer = Completer<void>();
    _currentFetchCompleter = completer;

    if (refresh) {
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
      final pollReader = currentPollReader;
      final pollRequest = ++_pollRequest;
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
      if (_adCatalogGeneration != gen &&
          _adCatalogRetryAt?.isAfter(DateTime.now()) != true) {
        _adCatalogGeneration = gen;
        final targeting = AdRepository.targetingKey;
        unawaited(() async {
          final ads = await AdRepository.instance.getAds(
            placementZone: 'feed',
            scope: scope,
            state: selectedState,
            district: district,
            city: city,
            subdistrict: subdistrict,
            village: village,
            lang: lang,
            forceRefresh: refresh,
          );
          if (_disposed ||
              gen != _requestGeneration ||
              targeting != AdRepository.targetingKey) {
            return;
          }
          if (ads.hasErrors) {
            _adCatalogGeneration = null;
            _adCatalogRetryAt = DateTime.now().add(const Duration(seconds: 5));
            return;
          }
          _adsPool
            ..clear()
            ..addAll(ads.data ?? []);
        }());
      }
      final results = await Future.wait<dynamic>([
        primary,
        community,
        _postersPool.isEmpty
            ? ApiService.instance.getPosters(pageSize: 10, lang: lang)
            : Future.value(List<dynamic>.from(_postersPool)),
        refresh || _pollsPool.isEmpty
            ? ApiService.instance.getPolls()
            : Future.value(List<Poll>.from(_pollsPool)),
      ]);
      if (_disposed ||
          gen != _requestGeneration ||
          seq != _paginationSequence) {
        return;
      }
      final feedState = results[0] as FeedState<NewsArticle>;
      final ugc = results[1] as ApiResponse<List<NewsArticle>>;
      await PollExposure.instance.ready();
      if (_disposed ||
          gen != _requestGeneration ||
          seq != _paginationSequence) {
        return;
      }
      final failure = feedState.errorMessage ?? feedState.refreshErrorMessage;
      if (refresh && failure != null && _state.feed.isNotEmpty) {
        _state = _state.copyWith(isLoading: false, errorMessage: failure);
        return;
      }
      if (refresh) _dismissedSlots.clear();
      if (!ugc.hasErrors) {
        // A refreshed page one replaces the list; a failed one leaves it.
        if (refresh) _ugcItems.clear();
        final ids = _ugcItems.map((item) => item.id).toSet();
        _ugcItems.addAll((ugc.data ?? []).where((item) => ids.add(item.id)));
        _ugcCursor = ugc.nextCursor;
        _ugcHasMore = ugc.nextCursor != null;
      }
      _postersPool
        ..clear()
        ..addAll(results[2] as List);
      if (pollReader == currentPollReader && pollRequest == _pollRequest) {
        _pollsPool
          ..clear()
          ..addAll(results[3] as List<Poll>);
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
      final posterIds = <String>{};
      // expand, not map: a multi-image poster becomes one page per image.
      final posters = _postersPool
          .whereType<Map>()
          .expand((json) =>
              SpotlightItem.posterPages(Map<String, dynamic>.from(json)))
          .where((item) => posterIds.add(item.id))
          .toList();
      // Each poll appears once in the feed, and only while the reader has
      // not voted on it or seen it [PollExposure.maxViews] times. Cycling the
      // same poll every 8 stories showed one poll over and over.
      final polls = PollExposure.instance.eligible(_pollsPool);
      final content = <SpotlightItem>[];
      var posterIndex = 0;
      var pollIndex = 0;
      for (var index = 0; index < stories.length; index++) {
        // Content type comes from the backend; media stays within this parent.
        content.add(SpotlightItem.standard(stories[index]));
        final position = index + 1;
        if (position % 5 == 0 && posterIndex < posters.length) {
          content.add(posters[posterIndex++]);
        }
        if (position % 8 == 0 && pollIndex < polls.length) {
          content.add(SpotlightItem.poll(polls[pollIndex++]));
        }
      }
      content.addAll(posters.skip(posterIndex));
      if (pinned != null) content.insert(0, SpotlightItem.standard(pinned));
      final run = insertAdsIntoFeed<SpotlightItem>(
        contentItems: content,
        eligibleAds: _adsPool,
        allowTimed: true,
        policy: AdFrequencyPolicy.spotlight,
        progress: _adInsertionProgress,
        // Count each article/UGC once, regardless of its media count. Posters
        // are promotional pages: retain them without advancing this interval.
        isEligibleContent: (item) => item.article != null,
        eligibleContentKey: (item) => item.article == null
            ? null
            : '${item.article!.contentKind}:${item.article!.id}',
        isPromotion: (item) => item.type == SpotlightType.poster,
        contentKey: (item) => '${item.type.name}:${item.id}',
      );
      final rebuilt = run
          .where((entry) => !_dismissedSlots.contains(entry.stableKey))
          .map((entry) => entry.isAd
              ? SpotlightItem(
                  id: entry.stableKey,
                  type: SpotlightType.ad,
                  adBanner: entry.ad)
              : entry.content!)
          .toList();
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
      if (stories.isNotEmpty) {
        NotificationService.instance.requestPermissionAfterArticlesLoaded();
      }
      // A page whose stories all belong to the other tab adds nothing
      // visible; fetch on (a few pages at most) so the feed never stalls.
      final grew = stories.length > _visibleStoryCount;
      _visibleStoryCount = stories.length;
      if (failure == null &&
          !ugc.hasErrors &&
          (refresh ? stories.length < 3 : !grew) &&
          hasMore &&
          _emptyPageStreak < 3) {
        _emptyPageStreak++;
        _autoLoadMore = true;
      } else {
        _emptyPageStreak = 0;
      }
    } catch (e) {
      if (gen != _requestGeneration) return;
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
        _state = _state.copyWith(isFetching: false);
      }
      if (identical(_currentFetchCompleter, completer)) {
        _currentFetchCompleter = null;
      }
      if (!completer.isCompleted) {
        completer.complete();
      }
      if (!_disposed && gen == _requestGeneration) notifyListeners();
      if (_autoLoadMore && !_disposed && gen == _requestGeneration) {
        _autoLoadMore = false;
        unawaited(loadFeed());
      }
    }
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
    for (final item in rebuilt) {
      if (item.type == SpotlightType.shimmer) continue;
      final articleKey = story(item);
      if (keys.contains(key(item)) ||
          (articleKey != null && !stories.add(articleKey))) {
        continue;
      }
      keys.add(key(item));
      kept.add(item);
    }
    return kept;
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
    if (!local) return _mainLevels.contains(level);
    if (!_localLevels.contains(level)) return false;
    final mine = district.trim().toLowerCase();
    final theirs = (a.district ?? '').trim().toLowerCase();
    return mine.isEmpty || theirs.isEmpty || theirs == mine;
  }

  /// Placement is computed from parent content, never from elapsed swipe time.
  bool evaluateAndInjectAdAfter(int currentIndex) => false;

  final _managedAnchors = <(String, String)>{};
  final _usedManagedExposures = <String>{};
  bool _managedDecisionPending = false;
  int _nextManagedIndex = 0;

  /// Counts only unique parent stories, including citizen reports.
  /// Promotional positions and media inside articles do not advance it.
  @visibleForTesting
  static int? managedContentIndex(List<SpotlightItem> feed, int page) {
    if (page < 0 || page >= feed.length || feed[page].article == null) {
      return null;
    }
    final stories = <(String, String)>{};
    for (var i = 0; i <= page; i++) {
      final article = feed[i].article;
      if (article == null) continue;
      if (!stories.add((article.contentKind, article.id)) && i == page) {
        return null;
      }
    }
    return stories.length - 1;
  }

  Future<void> requestManagedAdAfter(
    int page, {
    required bool Function() stillReading,
  }) async {
    if (!AdRepository.spotlightFourFaceEnabled ||
        _disposed ||
        _managedDecisionPending ||
        !stillReading()) {
      return;
    }
    final feed = _state.feed;
    final index = managedContentIndex(feed, page);
    bool hasRoom(List<SpotlightItem> cards) =>
        page + 1 < cards.length &&
        cards[page + 1].article != null &&
        (page == 0 || cards[page - 1].type != SpotlightType.ad);
    final delivery = AdDeliveryService.instance;
    if (index == null ||
        index < _nextManagedIndex ||
        !hasRoom(feed) ||
        _adInsertionProgress.contentSinceLastAd <
            AdDeliveryService.minCooldownArticles ||
        !delivery.canShowSpotlightAd(
            targetIndex: index, isSwipingBack: false)) {
      return;
    }
    final anchor = feed[page];
    final reader = AdRepository.targetingKey;
    final key = (reader, anchor.id);
    if (!_managedAnchors.add(key)) return;
    final generation = _requestGeneration;
    _managedDecisionPending = true;
    try {
      final decision = await AdRepository.instance.decideOpportunity(
        owner: this,
        opportunity: key,
        placementZone: 'feed',
        host: AdDecisionHost.spotlight,
        contentIndex: index,
        language: AppState.instance.contentLanguage,
        category: _state.selectedCategory,
      );
      final ad = decision.ad;
      final exposure = ad?.exposure;
      final current = _state.feed;
      if (_disposed ||
          !stillReading() ||
          generation != _requestGeneration ||
          reader != AdRepository.targetingKey ||
          !hasRoom(current) ||
          current[page].id != anchor.id ||
          ad == null ||
          exposure == null ||
          !AdManager.instance.canDisplay(ad) ||
          !_usedManagedExposures.add(exposure.id)) {
        return;
      }

      final cards = List<SpotlightItem>.of(current)
        ..insert(
            page + 1,
            SpotlightItem(
                id: 'managed_${exposure.id}',
                type: SpotlightType.ad,
                adBanner: ad));
      _nextManagedIndex = index + ad.displayFrequency;
      delivery.markAdShown(adId: ad.id, position: index);
      _state = _state.copyWith(feed: cards);
      notifyListeners();
    } finally {
      _managedDecisionPending = false;
    }
  }

  void removeAdById(String id) {
    removeAdAt(_state.feed.indexWhere((item) => item.id == id));
  }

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

  Future<void> _reloadPollPool({String? excludedId}) async {
    final request = ++_pollRequest;
    final reader = currentPollReader;
    final polls = await ApiService.instance.getPolls();
    if (_disposed || request != _pollRequest || reader != currentPollReader) {
      return;
    }
    _pollsPool
      ..clear()
      ..addAll(polls.where((poll) => poll.id != excludedId));
  }

  int? removeUnavailablePoll(String pollId) {
    final index = _state.feed.indexWhere((item) => item.poll?.id == pollId);
    if (index < 0) return null;
    final feed = List<SpotlightItem>.of(_state.feed)..removeAt(index);
    _pollsPool.removeWhere((poll) => poll.id == pollId);
    _state = _state.copyWith(feed: feed);
    notifyListeners();
    unawaited(_reloadPollPool(excludedId: pollId));
    return index;
  }

  /// Records a unique news card or ad reached by the reader.
  void recordPageConsumed(int index) {
    if (index < 0 || index >= _state.feed.length) return;
    final item = _state.feed[index];
    if (item.article != null) {
      _adInsertionProgress.recordContentConsumed(
          '${item.article!.contentKind}:${item.article!.id}');
    } else if (item.type == SpotlightType.ad && item.adBanner != null) {
      _adInsertionProgress.recordAdShown(item.adBanner!.id);
    }
  }

  void _resetAdInsertionProgress() {
    _adInsertionProgress = AdInsertionProgress();
    _nextManagedIndex = 0;
    _adsPool.clear();
    _adCatalogRetryAt = null;
  }

  /// Switches category filter, cancels stale requests, resets cursor, and reloads.
  Future<void> selectCategory(String? category) async {
    final trimmed = category?.trim();
    final cat =
        (trimmed == null || trimmed.isEmpty || trimmed.toLowerCase() == 'all')
            ? null
            : trimmed;
    if (_state.selectedCategory == cat) return;

    HapticFeedback.selectionClick();
    ++_requestGeneration;
    _resetAdInsertionProgress();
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
    if (_state.isLocalNews == isLocal) return;
    HapticFeedback.selectionClick();
    ++_requestGeneration;
    _resetAdInsertionProgress();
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

  /// Refreshes feed for newly selected location, purging any stale location data.
  Future<void> updateLocation() async {
    HapticFeedback.lightImpact();
    ++_requestGeneration;
    _resetAdInsertionProgress();
    _pinned = null;
    _state = _state.copyWith(
      locationName: AppState.instance.displayLocation,
      feed: const [],
      isLoading: true,
      hasMore: true,
      clearCursor: true,
    );
    notifyListeners();
    await loadFeed(refresh: true);
  }

  /// Locates the story index for [storyId], or 0 if not found.
  int findInitialIndex(String? storyId) {
    if (storyId == null || storyId.isEmpty) return 0;
    final index = _state.feed.indexWhere(
        (item) => item.id == storyId || (item.article?.slug == storyId));
    return index >= 0 ? index : 0;
  }

  Future<void> refreshFeed() async {
    final active = _manualRefresh;
    if (active != null && active.$1 == _requestGeneration) return active.$2;
    // A refresh shows each story as it is now — new images included — not
    // the full-article copies fetched earlier.
    NewsArticleRepository.instance.clearCache();
    unawaited(AnalyticsQueue.instance.track('feed_refresh', metadata: {
      'surface': 'spotlight',
      'scope': _state.isLocalNews ? 'local' : 'main',
    }));
    final refresh = loadFeed(refresh: true);
    final request = (_requestGeneration, refresh);
    _manualRefresh = request;
    try {
      await refresh;
    } finally {
      if (_manualRefresh == request) _manualRefresh = null;
    }
  }

  /// Debounced prefetch ensuring network requests are never fired in bursts on rapid flings.
  void prefetchNextPageIfNeeded(int currentIndex) {
    if (currentIndex < _state.feed.length - 6) return;
    if (_state.isFetching || !_state.hasMore) return;

    final now = DateTime.now();
    if (_lastPrefetchTime != null &&
        now.difference(_lastPrefetchTime!) < _prefetchDebounce) {
      return;
    }
    _lastPrefetchTime = now;
    loadFeed();
  }
}
