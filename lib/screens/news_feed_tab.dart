import '../core/navigation/poll_route_observer.dart';
import '../core/ads/ad_opportunity.dart';
import '../core/ads/ad_host_capabilities.dart';
import '../widgets/ads/indexed_ad_boundary.dart';
import 'dart:async';
import 'dart:convert';
import 'package:crypto/crypto.dart' show sha256;
import 'package:uuid/uuid.dart';
import 'dart:ui' as dart_ui;
import 'package:flutter/material.dart';
import '../core/navigation/app_navigator.dart';
import '../models/news_article.dart';
import '../theme/article_typography.dart';
import '../theme/app_theme.dart';
import 'package:flutter/services.dart' show HapticFeedback;
import '../localization/app_translations.dart';
import '../state/app_state.dart';
import 'news_detail_screen.dart';
import 'search_screen.dart';
import 'live_news_screen.dart';
import '../services/api_service.dart';
import '../services/news_connection.dart';
import '../services/dio_client.dart';
import 'package:dio/dio.dart' show DioException;
import 'package:cached_network_image/cached_network_image.dart';
import '../models/ad_banner.dart';
import '../widgets/ads/unified_ad_widget.dart';
import '../widgets/ads/rotating_breaking_strip.dart';
import '../widgets/ads/home_top_ad_strip.dart';
import '../core/ads/ad_placement.dart';
import '../core/ads/zone_ads.dart';
import '../services/ad_delivery_service.dart';
import '../services/ad_manager.dart';
import '../repositories/ad_repository.dart';
import '../services/notification_service.dart';
import '../widgets/feed/daily_greeting_widget.dart';
import '../models/category.dart';
import '../models/poll.dart';
import '../widgets/poll_card.dart';
import '../services/poll_exposure.dart';
import '../repositories/home_feed_repository.dart';
import '../repositories/most_viewed_repository.dart';
import '../core/ads/home_ads.dart';
import '../services/analytics_queue.dart';
import '../services/content_analytics.dart';
import 'profile_tab.dart';
import 'poster_detail_screen.dart';
import '../models/poster_images.dart';
import '../models/video_item.dart';
import '../repositories/video_repository.dart';
import 'video_player_screen.dart';
import 'notifications_screen.dart';

class NewsFeedTab extends StatefulWidget {
  const NewsFeedTab({super.key});

  @override
  State<NewsFeedTab> createState() => _NewsFeedTabState();
}

class _NewsFeedTabState extends State<NewsFeedTab>
    with WidgetsBindingObserver, RouteAware {
  ModalRoute<dynamic>? _pollRoute;
  int _pollRequestSequence = 0;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final route = ModalRoute.of(context);
    if (_pollRoute != route) {
      pollRouteObserver.unsubscribe(this);
      _pollRoute = route;
      if (route != null) pollRouteObserver.subscribe(this, route);
    }
  }

  @override
  void didPopNext() {
    unawaited(_loadPoll(_generation));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _homeRecovery.resume();
      _latestRecovery.resume();
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      _homeRecovery.pause();
      _latestRecovery.pause();
    }
    if (state == AppLifecycleState.resumed && (_pollRoute?.isCurrent ?? true)) {
      unawaited(_loadPoll(_generation));
    }
  }

  // Home loads news from exactly two endpoints:
  //   GET /api/v1/feed/home/  — For You, Near You, and the hero's source
  //   GET /api/v1/feed/       — the Latest list, paged by meta.next
  // Everything else on the screen is a widget with its own API: categories,
  // ads (one request, shared through HomeAds), polls, posters, videos and
  // the daily quote. Most Viewed is one of these too, with its own API
  // (/feed/most-viewed/). A widget that fails hides itself; Home stays up.

  /// From `/feed/home/`: `personalized` → For You, `local` → Near You.
  List<NewsArticle> _forYou = [];
  List<NewsArticle> _nearYou = [];
  bool _bootstrapLite = false;

  /// From `/feed/most-viewed/`, in the backend's order. Empty hides the row.
  List<MostViewedItem> _mostViewed = [];
  Timer? _mostViewedRetryTimer;

  /// True once a Home response — cached or fresh — has been applied.
  bool _homeLoaded = false;

  /// The last `/feed/home/` refresh failed; what is shown is the cached copy.
  bool _homeFailed = false;
  late final _homeRecovery =
      NewsRecovery(() => unawaited(_loadHome(_generation, forceRefresh: true)));
  late final _latestRecovery =
      NewsRecovery(() => unawaited(_loadLatest(reset: true)));

  /// From `/feed/`: the Latest list and the exact `meta.next` of its last
  /// page (null = no more).
  List<NewsArticle> _latest = [];
  String? _latestNext;
  bool _latestHasMore = true;
  bool _latestLoading = false;
  bool _latestLoaded = false;
  bool _latestFailed = false;

  List<Category> _categories = [];
  String? _selectedCategory;

  /// This Home screen's impressions: each story once (analytics).
  final ImpressionLog _impressions = ImpressionLog();
  Poll? _poll;
  List<dynamic> _posters = [];

  /// Regular videos for the Home carousel, from /articles/video-feed/.
  /// Thumbnails only — nothing here creates a player or autoplays.
  /// Shorts live in the Reels tab, which reads /shorts-feed/.
  List<VideoItem> _homeVideos = [];
  List<AdBanner> _feedAds = [];

  /// The ticker strip's own pool. It holds a fixed place above the feed and
  /// rotates through these, so they are kept out of the in-feed ad pool.
  final _adOpportunities = AdOpportunity(AdHostCapabilities.home);
  List<AdBanner> get _breakingStripAds => HomeAds.breakingStrip(_feedAds);

  /// The `home_top` ad of this Home load (one; the next load shows the next
  /// eligible one). Null when the zone has none or the reader closed it.
  AdBanner? _homeTopAd;
  static int _homeTopRotation = 0;

  /// A strip sits under the app bar: home_top's, else the breaking strip.
  final _floatingHeaderKey = GlobalKey();
  double? _floatingHeaderHeight;
  void _measureFloatingHeader() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final box = _floatingHeaderKey.currentContext?.findRenderObject();
      if (box is! RenderBox || !box.hasSize) return;
      final height = box.size.height;
      if (_floatingHeaderHeight == null ||
          (height - _floatingHeaderHeight!).abs() > .5) {
        setState(() => _floatingHeaderHeight = height);
      }
    });
  }

  bool get _topStripShown => _homeTopAd != null || _breakingStripAds.isNotEmpty;
  Map<String, dynamic>? _dailyQuote;
  String? get _feedLang => AppState.instance.contentLanguage;
  bool _isProgressivelyHydrated = false;

  /// Bumped when the reader, language or location changes. A response is
  /// applied only if it was requested under the current generation, so a
  /// slow answer for the old place can never land on the new one.
  int _generation = 0;

  /// Bumped whenever the Latest list restarts (refresh, category), so an
  /// older page still in flight is dropped.
  int _latestGeneration = 0;

  final _temporaryViewer = const Uuid().v4();

  /// The session is restored before the profile, even on an offline launch.
  String get _viewer {
    final app = AppState.instance;
    if (!app.isLoggedIn) return 'guest';
    final session = app.sessionId;
    if (session != null && session.isNotEmpty) {
      return 'session:${sha256.convert(utf8.encode(session))}';
    }
    final id = app.userId;
    if (id != null && id.isNotEmpty) return 'user:$id';
    // The account profile may still be loading. Never share a generic
    // authenticated cache between two different sessions.
    return 'temporary:$_temporaryViewer:${app.accountEpoch}';
  }

  String get _homeIdentity => [
        ApiService.pollContextKey,
        _viewer,
        AppState.instance.contentLanguage,
        AppState.instance.stateName,
        AppState.instance.district,
        AppState.instance.city,
        AppState.instance.subdistrict,
        AppState.instance.village,
      ].join('|').toLowerCase();

  final PageController _breakingNewsController = PageController();
  int _currentBreakingIndex = 0;

  late String _identity;

  /// Same story in two lists is one story (see [homeStoryKey]).
  static String _storyKey(NewsArticle a) => homeStoryKey(a);

  void _onAppStateChanged() {
    final identity = _homeIdentity;
    if (identity == _identity) return;
    // New reader, language or place: drop everything in flight, restart
    // pagination and load Home for the new identity.
    _identity = identity;
    final generation = ++_generation;
    ++_latestGeneration;
    _homeRecovery.reset();
    _latestRecovery.reset();
    setState(() {
      _poll = null;
      _forYou = [];
      _nearYou = [];
      _mostViewed = [];
      _homeLoaded = false;
      _homeFailed = false;
      _latest = [];
      _latestNext = null;
      _latestHasMore = true;
      _latestLoading = false;
      _latestLoaded = false;
      _latestFailed = false;
      _currentBreakingIndex = 0;
    });
    _loadHome(generation);
    _loadLatest(reset: true);
    _loadCategories();
    _loadWidgets(generation, forceRefresh: true);
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _identity = _homeIdentity;
    AppState.instance.addListener(_onAppStateChanged);
    AnalyticsQueue.instance.start();

    // First frame: the cached Home at once, then /feed/home/ and categories.
    _loadHome(_generation);
    _loadCategories();
    unawaited(AnalyticsQueue.instance
        .track('feed_refresh', metadata: {'source': 'launch'}));

    // After the first frame, in parallel: the Latest list and the widgets.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      setState(() => _isProgressivelyHydrated = true);
      _loadLatest(reset: true);
      _loadWidgets(_generation);
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    pollRouteObserver.unsubscribe(this);
    AppState.instance.removeListener(_onAppStateChanged);
    _homeRecovery.dispose();
    _latestRecovery.dispose();
    _mostViewedRetryTimer?.cancel();
    _breakingNewsController.dispose();
    _adOpportunities.dispose();
    super.dispose();
  }

  /// `/feed/home/`, stale-while-refresh: the cached copy for this reader and
  /// place is shown first; the network answer replaces it only on success.
  Future<void> _loadHome(int generation, {bool forceRefresh = false}) async {
    final app = AppState.instance;
    _homeRecovery.loading();
    final repo = HomeFeedRepository.instance;
    final viewer = _viewer;

    if (!_homeLoaded) {
      final cached = await repo.cached(
        viewer: viewer,
        lang: _feedLang,
        state: app.feedPlace.state,
        district: app.feedPlace.district,
        subdistrict: app.feedPlace.subdistrict,
        village: app.feedPlace.village,
      );
      if (cached != null && mounted && generation == _generation) {
        setState(() {
          _forYou = cached.personalized;
          _nearYou = cached.local;
          _bootstrapLite = cached.lite;
          _homeLoaded = true;
        });
      }
    }

    if (!mounted || generation != _generation) return;
    final fresh = await repo.fetch(
      viewer: viewer,
      lang: _feedLang,
      state: app.feedPlace.state,
      district: app.feedPlace.district,
      subdistrict: app.feedPlace.subdistrict,
      village: app.feedPlace.village,
      forceRefresh: forceRefresh,
    );
    // A request for an old reader or place: ignore it.
    if (!mounted || generation != _generation) return;

    if (fresh == null) {
      // Keep whatever is on screen (the cached copy).
      setState(() {
        _homeLoaded = true;
        _homeFailed = true;
      });
      final status = repo.lastFailureStatus;
      if (status == null || status >= 500 || status == 429 || status == 408) {
        _homeRecovery.failed(cooldown: repo.retryDelay);
      }
      return;
    }
    _homeRecovery.reset();
    setState(() {
      _forYou = fresh.personalized;
      _nearYou = fresh.local;
      _bootstrapLite = fresh.lite;
      _homeLoaded = true;
      _homeFailed = false;
    });

    final bulk = fresh.analyticsBulkEndpoint;
    if (bulk != null && bulk.isNotEmpty) {
      AnalyticsQueue.instance.endpoint = bulk;
    }
    // The network just answered; a good moment to send what queued offline.
    unawaited(AnalyticsQueue.instance.flush());
  }

  /// `/feed/`: [reset] loads the first page (refresh, category, new place);
  /// otherwise the next page from `meta.next`, exactly as the server sent it.
  Future<void> _loadLatest({bool reset = false}) async {
    if (!reset && (_latestLoading || !_latestHasMore)) return;
    if (reset) _latestRecovery.loading();
    final generation = reset ? ++_latestGeneration : _latestGeneration;
    final next = reset ? null : _latestNext;
    if (mounted) setState(() => _latestLoading = true);

    try {
      // Location is sent again: the backend's scope=main ranking now puts
      // freshness first (today → yesterday → 3 days → older, newest-first
      // inside each band) and uses location only within a band — checked
      // live on /feed/. Before that fix, location pushed today's news off
      // page 1, which is why it was left out.
      final app = AppState.instance;
      final page = await HomeFeedRepository.instance.fetchLatest(
        next: next,
        lang: _feedLang,
        state: app.feedPlace.state,
        district: app.feedPlace.district,
        subdistrict: app.feedPlace.subdistrict,
        village: app.feedPlace.village,
        category: _selectedCategory,
      );
      if (!mounted || generation != _latestGeneration) return;
      _latestRecovery.reset();
      // Newest first within each page. /feed/ is not date-ordered even
      // without location; a later page is sorted on its own and added
      // below, so stories already on screen never jump.
      final pageItems = [...page.items]
        ..sort((a, b) => b.publishedAt.compareTo(a.publishedAt));
      setState(() {
        if (reset) {
          _latest = pageItems;
        } else {
          final seen = _latest.map(_storyKey).toSet();
          _latest = [
            ..._latest,
            ...pageItems.where((a) => seen.add(_storyKey(a))),
          ];
        }
        _latestNext = page.next;
        _latestHasMore = page.next != null;
        _latestLoaded = true;
        _latestFailed = false;
      });
      if (_latest.isNotEmpty) {
        NotificationService.instance.requestPermissionAfterArticlesLoaded();
      }
    } catch (e) {
      debugPrint('[NewsFeedTab] /feed/ failed: $e');
      // Keep the list already shown; a refresh or scroll retries.
      if (mounted && generation == _latestGeneration) {
        setState(() {
          _latestLoaded = true;
          _latestFailed = true;
        });
        final response = e is DioException ? e.response : null;
        final status = response?.statusCode;
        if (reset &&
            (status == null ||
                status >= 500 ||
                status == 429 ||
                status == 408)) {
          _latestRecovery.failed(
              cooldown: status == 429 ? ApiClient.retryDelay(response!) : null);
        }
      }
    } finally {
      if (mounted && generation == _latestGeneration) {
        setState(() => _latestLoading = false);
      }
    }
  }

  /// The non-news widgets, in parallel. Each hides itself on failure.
  void _loadWidgets(int generation, {bool forceRefresh = false}) {
    _adOpportunities.reset();
    _loadHomeTopAd(generation);
    _loadPoll(generation);
    _loadPosters(generation);
    _loadHomeVideos(generation);
    _loadDailyQuote(generation, forceRefresh: forceRefresh);
    _loadMostViewed(generation);
  }

  /// Runs beside the feeds and never waits for them, or they for it. The
  /// kept row shows first; a failure leaves it as it is.
  Future<void> _loadMostViewed(int generation, {bool isRetry = false}) async {
    _mostViewedRetryTimer?.cancel();
    final app = AppState.instance;
    final place = app.feedPlace;
    final repo = MostViewedRepository.instance;
    final viewer = _viewer;
    final lang = app.feedLang;
    final city = app.feedCity;

    if (_mostViewed.isEmpty) {
      final kept = await repo.cached(
        viewer: viewer,
        lang: lang,
        state: place.state,
        district: place.district,
        city: city,
        subdistrict: place.subdistrict,
        village: place.village,
      );
      if (kept.isNotEmpty &&
          _mostViewed.isEmpty &&
          mounted &&
          generation == _generation) {
        setState(() => _mostViewed = kept);
      }
    }

    final answer = await repo.fetch(
      viewer: viewer,
      lang: lang,
      state: place.state,
      district: place.district,
      city: city,
      subdistrict: place.subdistrict,
      village: place.village,
    );
    if (!mounted || generation != _generation) return;
    final items = answer.items;
    if (items != null) {
      setState(() => _mostViewed = items);
    } else if (answer.throttled && !isRetry) {
      _mostViewedRetryTimer = Timer(const Duration(seconds: 60), () {
        if (mounted && generation == _generation) {
          _loadMostViewed(generation, isRetry: true);
        }
      });
    }
  }

  /// Opens a Home card. Articles open by slug (detail is
  /// /api/v1/articles/{slug}/ — never the id). Live streams have no article
  /// page, so they open Live.
  void _openStory(NewsArticle article) {
    AppNavigator.pushSafe(
      context,
      MaterialPageRoute(
        builder: (_) => article.contentKind == 'live'
            ? const LiveNewsScreen()
            : NewsDetailScreen(article: article, slug: article.slug),
      ),
    );
  }

  /// `article_open` is sent by the detail screen once it is actually shown
  /// (analytics handover), not on the tap — that counted taps on stories
  /// that never opened, and put the id where the backend does not read it.
  void _trackOpen(NewsArticle article, String section) {}

  bool _hasLocation(String? value) => value?.trim().isNotEmpty == true;

  bool _coverageIs(NewsArticle article, String level) {
    return article.coverageLevel.trim().toLowerCase() == level;
  }

  Future<void> _loadCategories() async {
    try {
      final lang = AppState.instance.contentLanguage ??
          (AppState.instance.language == 'Telugu' ? 'te' : 'en');
      final cats = await ApiService.instance.getCategories(lang: lang);
      if (mounted) setState(() => _categories = cats);
    } catch (_) {}
  }

  Future<void> _loadPoll(int generation) async {
    final sequence = ++_pollRequestSequence;
    try {
      final polls = await ApiService.instance.getPolls();
      // Only a poll the reader has not voted on or seen too often.
      await PollExposure.instance.ready();
      final eligible = PollExposure.instance.eligible(polls);
      if (mounted &&
          generation == _generation &&
          sequence == _pollRequestSequence) {
        setState(() => _poll = eligible.isNotEmpty ? eligible.first : null);
      }
    } catch (_) {}
  }

  Future<void> _loadHomeVideos(int generation) async {
    try {
      final response = await VideoRepository.instance.getVideoFeed();
      if (!mounted || generation != _generation) return;
      // isShort is the single classification both surfaces use, so a
      // mis-tagged Short cannot leak into the carousel.
      final videos = (response.data ?? []).where((v) => !v.isShort).toList();
      setState(() => _homeVideos = videos);
    } catch (e) {
      debugPrint('[NewsFeedTab] home video load failed: $e');
    }
  }

  Future<void> _loadPosters(int generation) async {
    try {
      final posters = await ApiService.instance.getPosters();
      if (mounted && generation == _generation) {
        setState(() => _posters = posters);
      }
    } catch (_) {}
  }

  Future<void> _loadHomeTopAd(int generation) async {
    final ads = await ZoneAds.load(AdPlacement.homeTop);
    if (!mounted || generation != _generation) return;
    setState(() =>
        _homeTopAd = ads.isEmpty ? null : ads[_homeTopRotation++ % ads.length]);
    if (ads.isEmpty) await _loadFeedAds(generation);
  }

  /// Shared feed inventory for inline slots and the breaking strip.
  /// HomeScreen's sticky banner requests a separate format-specific decision.
  Future<void> _loadFeedAds(int generation) async {
    try {
      final response = await AdRepository.instance.decision(
        slot: 'home_breaking_strip',
        adType: 'breaking_strip',
        placementZone: 'feed',
        scope: 'main',
      );
      if (mounted && generation == _generation && response.data != null) {
        setState(() => _feedAds = response.data!);
        HomeAds.current.value = response.data!;
      }
    } catch (_) {}
  }

  Future<void> _loadDailyQuote(int generation,
      {bool forceRefresh = false}) async {
    try {
      final q =
          await ApiService.instance.getRandomQuote(forceRefresh: forceRefresh);
      if (mounted && generation == _generation && q != null) {
        setState(() => _dailyQuote = q);
      }
    } catch (_) {}
  }

  /// Pull-to-refresh. Nothing is cleared: the old content stays until each
  /// fresh response arrives and replaces it.
  Future<void> _refresh() async {
    final generation = _generation;
    unawaited(AnalyticsQueue.instance.track('feed_refresh', metadata: {
      'source': 'pull',
      'mode': HomeFeedRepository.instance.prefersLite ? 'lite' : 'full',
    }));
    AdDeliveryService.instance.resetSession();
    _homeRecovery.reset();
    _latestRecovery.reset();
    _loadWidgets(generation, forceRefresh: true);
    await Future.wait([
      _loadHome(generation, forceRefresh: true),
      _loadLatest(reset: true),
    ]);
    if (mounted && generation == _generation && _homeFailed && _latestFailed) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content:
              Text('రిఫ్రెష్ చేయడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.'),
          duration: Duration(seconds: 3),
        ),
      );
    }
  }

  /// A category chip shows that category's news only (Home's hero, rails
  /// and extras step aside); "All" brings them back.
  void _selectCategory(String? slug) {
    setState(() {
      _selectedCategory = slug;
      _adOpportunities.reset();
      // Drop the previous list at once: it used to stay on screen until the
      // new page arrived — and for good when that request failed — so the
      // chip was on but the news was still "All" or the last category.
      _latest = [];
      _latestNext = null;
      _latestHasMore = true;
      _latestLoaded = false;
      _latestFailed = false;
    });
    unawaited(AnalyticsQueue.instance
        .track('category_select', metadata: {'category': slug ?? 'all'}));
    _loadLatest(reset: true);
  }

  /// The picture for a story card. Many feed stories carry it only in
  /// `media_items`, so the hero showed a grey card for them while the For
  /// You rail (which already looked there) showed the photo.
  static String _storyImage(NewsArticle a) {
    if (a.imageUrl.isNotEmpty) return a.imageUrl;
    for (final m in a.mediaItems) {
      if (m.thumbnailUrl.isNotEmpty) return m.thumbnailUrl;
      if (m.mediaType != 'video' && m.url.isNotEmpty) return m.url;
    }
    return '';
  }

  /// Behind a story that has no picture at all: deep brand red to near
  /// black, so white headline text reads and the card still looks designed.
  static const _noImageGradient = LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [Color(0xFF9F1239), Color(0xFF3B0A16), Color(0xFF111111)],
    stops: [0.0, 0.55, 1.0],
  );

  /// Card image area for a story with no picture: the brand gradient with
  /// the app logo, faint — reads as intentional, not as a failed load.
  Widget _noImageTile() {
    return DecoratedBox(
      key: const Key('no_image_tile'),
      decoration: const BoxDecoration(gradient: _noImageGradient),
      child: Center(
        child: Opacity(
          opacity: 0.85,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(10),
            child: Image.asset(
              'assets/images/logo.png',
              width: 40,
              height: 40,
              fit: BoxFit.cover,
              filterQuality: FilterQuality.high,
            ),
          ),
        ),
      ),
    );
  }

  /// Hero from the Home response only (see [homeHeroStories]).
  List<NewsArticle> _heroStories() =>
      homeHeroStories(_forYou, _nearYou, latest: _latest);

  Widget _buildCategorySelector() {
    if (_categories.isEmpty) return const SizedBox.shrink();

    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      height: 38,
      margin: const EdgeInsets.only(bottom: 12),
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        itemCount: _categories.length + 1,
        separatorBuilder: (_, __) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final isAll = index == 0;
          final cat = isAll ? null : _categories[index - 1];
          final isSelected = isAll
              ? _selectedCategory == null
              : _selectedCategory == cat?.slug;

          return GestureDetector(
            onTap: () {
              if (isSelected) return;
              _selectCategory(isAll ? null : cat?.slug);
            },
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              decoration: BoxDecoration(
                color: isSelected
                    ? AppColors.primary
                    : (isDark
                        ? Colors.white.withValues(alpha: 0.08)
                        : Colors.black.withValues(alpha: 0.05)),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(
                  color: isSelected
                      ? AppColors.primary
                      : (isDark ? Colors.white12 : Colors.black12),
                ),
              ),
              child: Center(
                child: Text(
                  isAll ? tr('all') : cat!.localizedName,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: isSelected ? FontWeight.bold : FontWeight.w600,
                    color: isSelected
                        ? Colors.white
                        : (isDark ? Colors.white70 : Colors.black87),
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  /// Horizontal carousel of regular videos. Thumbnails only — no controller
  /// is created and nothing plays until the reader taps through.
  ///
  /// 16:9 cards, not the 9:16 the Shorts carousel used: full videos are
  /// landscape and would letterbox badly in a portrait card.
  ///
  /// Hidden entirely when empty, rather than showing a section with nothing
  /// in it.
  Widget _buildHomeVideosStrip() {
    if (_homeVideos.isEmpty) return const SizedBox.shrink();

    final isDark = Theme.of(context).brightness == Brightness.dark;
    final borderColor = isDark
        ? Colors.white.withValues(alpha: 0.1)
        : Colors.black.withValues(alpha: 0.05);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(
            children: [
              Container(
                width: 20,
                height: 20,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(6),
                  gradient: const LinearGradient(
                    colors: [Color(0xFFEF4444), Color(0xFFB91C1C)],
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              const Text(
                'Videos',
                style: TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w900,
                  letterSpacing: -0.5,
                ),
              ),
            ],
          ),
        ),
        SizedBox(
          // 16:9 at 200 wide, plus room for the title beneath.
          height: 176,
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12),
            itemCount: _homeVideos.length,
            itemBuilder: (context, index) {
              final video = _homeVideos[index];
              final thumb = video.thumbnailUrl;

              return GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () {
                  final url = video.youtubeUrl ?? video.videoUrl;
                  if (url == null || url.isEmpty) return;
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => VideoPlayerScreen(
                        videoUrl: url,
                        title: video.title,
                        thumbnailUrl: video.thumbnailUrl,
                      ),
                    ),
                  );
                },
                child: Container(
                  width: 200,
                  margin: const EdgeInsets.symmetric(horizontal: 4),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      AspectRatio(
                        aspectRatio: 16 / 9,
                        child: Container(
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: borderColor),
                            color: isDark
                                ? const Color(0xFF1A1A1A)
                                : const Color(0xFFF3F4F6),
                            image: thumb.isNotEmpty
                                ? DecorationImage(
                                    image: CachedNetworkImageProvider(thumb,
                                        maxWidth: 400),
                                    fit: BoxFit.cover,
                                  )
                                : null,
                          ),
                          child: Align(
                            alignment: Alignment.bottomLeft,
                            child: Padding(
                              padding: const EdgeInsets.all(6),
                              child: Container(
                                padding: const EdgeInsets.all(5),
                                decoration: const BoxDecoration(
                                  color: Colors.black54,
                                  shape: BoxShape.circle,
                                ),
                                child: const Icon(Icons.play_arrow_rounded,
                                    color: Colors.white, size: 16),
                              ),
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(height: 6),
                      Expanded(
                        child: Text(
                          video.title,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontSize: 12,
                            height: 1.3,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildPostersStrip() {
    if (_posters.isEmpty) return const SizedBox.shrink();

    final isDark = Theme.of(context).brightness == Brightness.dark;
    final borderColor = isDark
        ? Colors.white.withValues(alpha: 0.1)
        : Colors.black.withValues(alpha: 0.05);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(
            children: [
              Container(
                width: 20,
                height: 20,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(6),
                  gradient: const LinearGradient(
                    colors: [Color(0xFFF59E0B), Color(0xFFD97706)],
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Text(
                tr('daily_posters'),
                style: const TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w900,
                  letterSpacing: -0.5,
                ),
              ),
            ],
          ),
        ),
        SizedBox(
          height: 180,
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12),
            itemCount: _posters.length,
            itemBuilder: (context, index) {
              final poster = _posters[index] as Map<String, dynamic>;
              // Shared parser, same as the feed and detail view: the raw
              // `a ?? b` this replaced also missed that the API sends empty
              // strings, so a tile could render blank.
              final images = posterImageUrls(poster);
              final imageUrl = images.isEmpty ? '' : images.first;
              final title = poster['title'] ?? 'Greeting';

              // The strip had no tap handler at all — not a blocked pointer
              // or a bad route, the callback was simply never there, so
              // posters on Home were never openable.
              return GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => PosterDetailScreen(poster: poster),
                  ),
                ),
                child: Container(
                  width: 130,
                  margin: const EdgeInsets.symmetric(horizontal: 4),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(color: borderColor),
                    image: imageUrl.isNotEmpty
                        ? DecorationImage(
                            image: CachedNetworkImageProvider(imageUrl,
                                maxWidth: 300),
                            fit: BoxFit.cover,
                          )
                        : null,
                  ),
                  child: Container(
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(16),
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [
                          Colors.transparent,
                          Colors.black.withValues(alpha: 0.7),
                        ],
                      ),
                    ),
                    padding: const EdgeInsets.all(8),
                    alignment: Alignment.bottomCenter,
                    child: Text(
                      title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildTopAppBar() {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return ClipRRect(
      child: BackdropFilter(
        filter: dart_ui.ImageFilter.blur(sigmaX: 16, sigmaY: 16),
        child: Container(
          // 8, not 16: the icon buttons carry their own 12px padding, so
          // their glyphs now line up with the 16–20px content edge below.
          padding: EdgeInsets.only(
            top: MediaQuery.of(context).padding.top + 8,
            bottom: 12,
            left: 8,
            right: 8,
          ),
          decoration: BoxDecoration(
            color: isDark
                ? Colors.black.withValues(alpha: 0.6)
                : Colors.white.withValues(alpha: 0.7),
            border: Border(
              bottom: BorderSide(
                color: isDark
                    ? Colors.white.withValues(alpha: 0.1)
                    : Colors.black.withValues(alpha: 0.05),
              ),
            ),
          ),
          // Profile left, logo centred, Search + Notifications right. The
          // logo sits in its own layer so it is centred on the screen, not
          // between the uneven left and right groups. Location moved to the
          // bottom bar's Local tab.
          child: SizedBox(
            height: 48,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Semantics(
                  image: true,
                  label: 'Vaaradhi',
                  // 36pt, the height of the avatar beside it, decoded at
                  // screen density so the mark stays sharp.
                  child: ClipRRect(
                    key: const Key('home_header_logo'),
                    borderRadius: BorderRadius.circular(10),
                    child: Image.asset(
                      'assets/images/logo.png',
                      width: 36,
                      height: 36,
                      fit: BoxFit.cover,
                      filterQuality: FilterQuality.high,
                      cacheWidth:
                          (36 * MediaQuery.devicePixelRatioOf(context)).round(),
                    ),
                  ),
                ),
                Row(
                  children: [
                    _buildProfileButton(),
                    const Spacer(),
                    ..._buildHeaderActions(),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// Top-left: Profile, in a 48dp target.
  /// - Logged in: the reader's avatar — their photo, else their initial on a
  ///   soft brand tint — a clean 32dp circle with a hairline edge, no glow.
  /// - Guest: the plain outline person icon, matching Search and the bell.
  Widget _buildProfileButton() {
    return AnimatedBuilder(
      animation: AppState.instance,
      builder: (context, _) {
        final state = AppState.instance;
        final isDark = Theme.of(context).brightness == Brightness.dark;
        final photo = state.isLoggedIn ? state.profileAvatar : null;
        final hasPhoto = photo != null;
        final name = state.userName.trim();
        final initial =
            state.isLoggedIn && name.isNotEmpty && name != 'Guest User'
                ? String.fromCharCode(name.runes.first).toUpperCase()
                : '';

        final Widget face;
        if (hasPhoto) {
          face = CircleAvatar(
            key: const Key('home_header_avatar'),
            radius: 16,
            backgroundColor: AppColors.chipBg,
            backgroundImage: photo,
          );
        } else if (initial.isNotEmpty) {
          face = CircleAvatar(
            key: const Key('home_header_avatar'),
            radius: 16,
            backgroundColor:
                AppColors.primary.withValues(alpha: isDark ? 0.25 : 0.12),
            child: Text(
              initial,
              style: const TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.w800,
                color: AppColors.primary,
                height: 1,
              ),
            ),
          );
        } else {
          face = Icon(Icons.person_outline_rounded,
              color: Theme.of(context).iconTheme.color);
        }

        return IconButton(
          key: const Key('home_header_profile'),
          tooltip: tr('nav_profile'),
          onPressed: () {
            HapticFeedback.selectionClick();
            ProfileTab.open(context);
          },
          icon: hasPhoto || initial.isNotEmpty
              // Hairline ring so a photo's edge is crisp on any header.
              ? DecoratedBox(
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: isDark
                          ? Colors.white.withValues(alpha: 0.18)
                          : Colors.black.withValues(alpha: 0.08),
                    ),
                  ),
                  child: face,
                )
              : face,
        );
      },
    );
  }

  /// Top-right: Search and Notifications.
  List<Widget> _buildHeaderActions() {
    return [
      IconButton(
        key: const Key('home_header_search'),
        tooltip: AppState.instance.language == 'Telugu' ? 'వెతకండి' : 'Search',
        icon: Icon(Icons.search_rounded,
            color: Theme.of(context).iconTheme.color),
        onPressed: () {
          Navigator.push(
            context,
            MaterialPageRoute(builder: (_) => const SearchScreen()),
          );
        },
      ),

      // Notifications, badged with whatever is unread. Rebuilt from
      // AppState so the count follows a push arriving or the list
      // being read, without this bar polling anything.
      AnimatedBuilder(
        animation: AppState.instance,
        builder: (context, _) {
          final unread = AppState.instance.unreadNotificationsCount;
          return IconButton(
            tooltip: AppState.instance.language == 'Telugu'
                ? 'నోటిఫికేషన్లు'
                : 'Notifications',
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute(builder: (_) => const NotificationsScreen()),
            ),
            icon: Stack(
              clipBehavior: Clip.none,
              children: [
                Icon(Icons.notifications_none_rounded,
                    color: Theme.of(context).iconTheme.color),
                if (unread > 0)
                  Positioned(
                    right: -3,
                    top: -3,
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 4, vertical: 1),
                      constraints: const BoxConstraints(minWidth: 15),
                      decoration: BoxDecoration(
                        color: AppColors.primary,
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        // Past 99 the badge would widen enough to
                        // push the icons along.
                        unread > 99 ? '99+' : '$unread',
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 9,
                          fontWeight: FontWeight.w800,
                          height: 1.2,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          );
        },
      ),
    ];
  }

  /// The hero carousel, from [_heroStories]: live, breaking, featured.
  Widget _buildBreakingNewsSection(List<NewsArticle> heroItems) {
    if (heroItems.isEmpty) return const SizedBox.shrink();

    final isDark = Theme.of(context).brightness == Brightness.dark;
    final borderColor = isDark
        ? Colors.white.withValues(alpha: 0.1)
        : Colors.black.withValues(alpha: 0.05);
    final clampedIndex = _currentBreakingIndex.clamp(0, heroItems.length - 1);

    return Column(
      children: [
        SizedBox(
          height: 260,
          child: PageView.builder(
            controller: _breakingNewsController,
            onPageChanged: (index) {
              setState(() => _currentBreakingIndex = index);
            },
            itemCount: heroItems.length,
            itemBuilder: (context, index) {
              final NewsArticle article = heroItems[index];
              final isLive = article.contentKind == 'live';
              // Only a recent story the server marked says so on its badge.
              final badge = isLive || !homeIsRecent(article)
                  ? null
                  : article.isBreaking
                      ? 'BREAKING'
                      : article.isFeatured
                          ? 'FEATURED'
                          : null;

              final imageUrl = _storyImage(article);
              final title = article.title;
              final subtitle =
                  isLive ? 'లైవ్ ప్రసారం' : 'Updated ${article.timeAgo}';

              return ImpressionTracker(
                  story: article,
                  child: GestureDetector(
                    onTap: () {
                      AdManager.instance.recordContentInteraction();
                      _trackOpen(article, 'hero');
                      _openStory(article);
                    },
                    child: Container(
                      margin: const EdgeInsets.symmetric(horizontal: 16),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(24),
                        border: Border.all(
                          color: isLive
                              ? Colors.red.withValues(alpha: 0.4)
                              : borderColor,
                          width: isLive ? 1.5 : 1.0,
                        ),
                        boxShadow: [
                          BoxShadow(
                            color: isLive
                                ? Colors.red.withValues(alpha: 0.2)
                                : Colors.black.withValues(alpha: 0.12),
                            blurRadius: 16,
                            offset: const Offset(0, 8),
                          ),
                        ],
                        image: imageUrl.isNotEmpty
                            ? DecorationImage(
                                image: CachedNetworkImageProvider(imageUrl,
                                    maxWidth: 800),
                                fit: BoxFit.cover,
                              )
                            : null,
                        // A story with no picture gets the brand's deep red
                        // instead of a flat grey card.
                        gradient: imageUrl.isEmpty ? _noImageGradient : null,
                      ),
                      child: Container(
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(24),
                          gradient: LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            colors: isLive
                                ? [
                                    Colors.black.withValues(alpha: 0.2),
                                    Colors.black.withValues(alpha: 0.55),
                                    Colors.black.withValues(alpha: 0.95),
                                  ]
                                : [
                                    Colors.transparent,
                                    Colors.black.withValues(alpha: 0.4),
                                    Colors.black.withValues(alpha: 0.9),
                                  ],
                            stops: const [0.4, 0.7, 1.0],
                          ),
                        ),
                        padding: const EdgeInsets.all(20),
                        child: Stack(
                          children: [
                            if (isLive)
                              Center(
                                child: Container(
                                  width: 54,
                                  height: 54,
                                  decoration: BoxDecoration(
                                    color: Colors.black.withValues(alpha: 0.5),
                                    shape: BoxShape.circle,
                                    border: Border.all(
                                      color:
                                          Colors.white.withValues(alpha: 0.35),
                                      width: 1.5,
                                    ),
                                    boxShadow: [
                                      BoxShadow(
                                        color:
                                            Colors.black.withValues(alpha: 0.3),
                                        blurRadius: 10,
                                        offset: const Offset(0, 3),
                                      ),
                                    ],
                                  ),
                                  child: const Icon(
                                    Icons.play_arrow_rounded,
                                    color: Colors.white,
                                    size: 34,
                                  ),
                                ),
                              ),
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Row(
                                  mainAxisAlignment:
                                      MainAxisAlignment.spaceBetween,
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    if (isLive)
                                      ClipRRect(
                                        borderRadius: BorderRadius.circular(8),
                                        child: BackdropFilter(
                                          filter: dart_ui.ImageFilter.blur(
                                              sigmaX: 8, sigmaY: 8),
                                          child: Container(
                                            padding: const EdgeInsets.symmetric(
                                                horizontal: 10, vertical: 6),
                                            decoration: BoxDecoration(
                                              gradient: const LinearGradient(
                                                colors: [
                                                  Color(0xFFDC2626),
                                                  Color(0xFFB91C1C),
                                                ],
                                              ),
                                              borderRadius:
                                                  BorderRadius.circular(8),
                                              boxShadow: [
                                                BoxShadow(
                                                  color: Colors.red
                                                      .withValues(alpha: 0.5),
                                                  blurRadius: 8,
                                                  offset: const Offset(0, 2),
                                                ),
                                              ],
                                            ),
                                            child: Row(
                                              mainAxisSize: MainAxisSize.min,
                                              children: [
                                                Container(
                                                  width: 7,
                                                  height: 7,
                                                  decoration:
                                                      const BoxDecoration(
                                                    color: Colors.white,
                                                    shape: BoxShape.circle,
                                                  ),
                                                ),
                                                const SizedBox(width: 6),
                                                const Text(
                                                  'LIVE',
                                                  style: TextStyle(
                                                    fontSize: 10,
                                                    fontWeight: FontWeight.w900,
                                                    letterSpacing: 1.2,
                                                    color: Colors.white,
                                                  ),
                                                ),
                                              ],
                                            ),
                                          ),
                                        ),
                                      )
                                    else if (badge != null)
                                      ClipRRect(
                                        borderRadius: BorderRadius.circular(6),
                                        child: BackdropFilter(
                                          filter: dart_ui.ImageFilter.blur(
                                              sigmaX: 8, sigmaY: 8),
                                          child: Container(
                                            padding: const EdgeInsets.symmetric(
                                                horizontal: 10, vertical: 6),
                                            // Solid, so it reads on any photo
                                            // (the 30% orange washed out).
                                            color: AppColors.primary,
                                            child: Text(
                                              badge,
                                              style: const TextStyle(
                                                fontSize: 10,
                                                fontWeight: FontWeight.w900,
                                                letterSpacing: 1.2,
                                                color: Colors.white,
                                              ),
                                            ),
                                          ),
                                        ),
                                      ),
                                    if (badge == null && !isLive)
                                      const SizedBox(),
                                    if (!isLive && article.category.isNotEmpty)
                                      ClipRRect(
                                        borderRadius: BorderRadius.circular(16),
                                        child: BackdropFilter(
                                          filter: dart_ui.ImageFilter.blur(
                                              sigmaX: 8, sigmaY: 8),
                                          child: Container(
                                            padding: const EdgeInsets.symmetric(
                                                horizontal: 10, vertical: 6),
                                            decoration: BoxDecoration(
                                              color: Colors.white
                                                  .withValues(alpha: 0.15),
                                              borderRadius:
                                                  BorderRadius.circular(16),
                                              border: Border.all(
                                                color: Colors.white
                                                    .withValues(alpha: 0.2),
                                              ),
                                            ),
                                            child: Text(
                                              article.category.toUpperCase(),
                                              style: const TextStyle(
                                                fontSize: 9,
                                                fontWeight: FontWeight.w700,
                                                letterSpacing: 0.5,
                                                color: Colors.white,
                                              ),
                                            ),
                                          ),
                                        ),
                                      ),
                                  ],
                                ),
                                Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      title,
                                      maxLines: 3,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        fontSize: 22,
                                        fontWeight: FontWeight.w900,
                                        letterSpacing: -0.5,
                                        height: 1.2,
                                        color: Colors.white,
                                      ),
                                    ),
                                    const SizedBox(height: 10),
                                    Text(
                                      subtitle,
                                      style: TextStyle(
                                        fontSize: 12,
                                        fontWeight: FontWeight.w500,
                                        color:
                                            Colors.white.withValues(alpha: 0.8),
                                      ),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                            Positioned(
                              bottom: 0,
                              right: 0,
                              child: ClipRRect(
                                borderRadius: BorderRadius.circular(16),
                                child: BackdropFilter(
                                  filter: dart_ui.ImageFilter.blur(
                                      sigmaX: 8, sigmaY: 8),
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 12, vertical: 6),
                                    color: Colors.white.withValues(alpha: 0.15),
                                    child: Text(
                                      '${(index + 1).toString().padLeft(2, '0')} / ${heroItems.length.toString().padLeft(2, '0')}',
                                      style: const TextStyle(
                                        fontSize: 10,
                                        fontWeight: FontWeight.w800,
                                        letterSpacing: 1.5,
                                        color: Colors.white,
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ));
            },
          ),
        ),
        const SizedBox(height: 14),
        // Pagination Dots
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: List.generate(heroItems.length, (index) {
            final isActive = index == clampedIndex;
            return AnimatedContainer(
              duration: const Duration(milliseconds: 300),
              curve: Curves.easeOutCubic,
              margin: const EdgeInsets.symmetric(horizontal: 3),
              height: 5,
              width: isActive ? 22 : 5,
              decoration: BoxDecoration(
                color: isActive
                    ? AppColors.primary
                    : (isDark ? Colors.white24 : Colors.black26),
                borderRadius: BorderRadius.circular(4),
              ),
            );
          }),
        ),
        const SizedBox(height: 8),
      ],
    );
  }

  /// Latest stories shown before the quote / poll / posters / videos.
  static const _latestLeadCount = 5;

  /// The non-news widgets: daily quote, poll, posters, videos. Each shows
  /// only once loaded; nothing before the first frame is done.
  List<Widget> _homeExtras() {
    if (!_isProgressivelyHydrated) return const [];
    return [
      if (_dailyQuote != null &&
          (_dailyQuote!['text'] != null || _dailyQuote!['quote'] != null)) ...[
        const SizedBox(height: 16),
        DailyGreetingWidget(
          imageUrl: _dailyQuote!['image_url'] ?? _dailyQuote!['imageUrl'] ?? '',
          title: _dailyQuote!['author']?.toString() ?? '',
          quote: _dailyQuote!['text'] ?? _dailyQuote!['quote'] ?? '',
        ),
      ],
      if (_poll != null) ...[
        const SizedBox(height: 16),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: PollCard(
            key: ValueKey('home_poll_${_poll!.id}'),
            poll: _poll!,
            onChanged: (fresh) {
              ++_pollRequestSequence;
              setState(() => _poll = fresh.closed ? null : fresh);
            },
            onUnavailable: () {
              setState(() => _poll = null);
              unawaited(_loadPoll(_generation));
            },
          ),
        ),
      ],
      if (_posters.isNotEmpty) ...[
        const SizedBox(height: 16),
        _buildPostersStrip(),
      ],
      if (_homeVideos.isNotEmpty) ...[
        const SizedBox(height: 16),
        _buildHomeVideosStrip(),
      ],
    ];
  }

  /// A run of the Latest list (stories and inline ads), with an optional
  /// loading spinner at its end.
  Widget _buildLatestSliver(
    List<FeedPresentationItem<NewsArticle>> items, {
    required Color cardColor,
    required Color borderColor,
    required EdgeInsets padding,
    required bool showSpinner,
    int organicOffset = 0,
    int? organicTotal,
  }) {
    return SliverPadding(
      padding: padding,
      sliver: SliverList.separated(
        itemCount: items.length + (showSpinner ? 1 : 0),
        separatorBuilder: (context, index) => const SizedBox(height: 10),
        itemBuilder: (context, index) {
          if (index == items.length) {
            return const Center(
              child: Padding(
                padding: EdgeInsets.all(16.0),
                child: CircularProgressIndicator(),
              ),
            );
          }
          final item = items[index];
          if (item.isAd && item.ad != null) {
            return UnifiedAdWidget(
              key: ValueKey(item.stableKey),
              ad: item.ad!,
              placementZone: 'feed',
              exposureKey:
                  'home_${_identity}_${_latestGeneration}_${item.stableKey}',
            );
          }
          return IndexedAdBoundary(
            key: ValueKey(
                'home_boundary_${_identity}_${_latestGeneration}_${item.stableKey}'),
            controller: _adOpportunities,
            requestEnabled: !_latestLoading,
            index: organicOffset + index + 1,
            total: organicTotal ?? items.length,
            language: item.content!.language,
            category: _selectedCategory ?? item.content!.category,
            child: ImpressionTracker(
                story: item.content!,
                child: _buildFeedArticleCard(item, cardColor, borderColor)),
          );
        },
      ),
    );
  }

  /// Shown over saved content when `/feed/home/` could not be refreshed
  /// (offline, 5xx, or 429 — which also retries on its own shortly).
  Widget _buildOfflineNotice() {
    final telugu = AppState.instance.language == 'Telugu';
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      key: const Key('home_offline_notice'),
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 10),
      padding: const EdgeInsets.fromLTRB(14, 6, 6, 6),
      decoration: BoxDecoration(
        color: isDark
            ? Colors.white.withValues(alpha: 0.06)
            : const Color(0xFFFFF4E5),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(Icons.cloud_off_rounded,
              size: 18,
              color: isDark ? Colors.white70 : const Color(0xFF8A5A00)),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              telugu
                  ? 'సేవ్ చేసిన వార్తలు చూపిస్తున్నాం'
                  : 'Showing saved stories',
              style: TextStyle(
                fontSize: 12.5,
                fontWeight: FontWeight.w600,
                color: isDark ? Colors.white70 : const Color(0xFF6B4600),
              ),
            ),
          ),
          TextButton(
            key: const Key('home_offline_retry'),
            onPressed: _refresh,
            child: Text(telugu ? 'మళ్ళీ ప్రయత్నించండి' : 'Retry'),
          ),
        ],
      ),
    );
  }

  /// Section title with the brand gradient mark. [caption] is a quiet
  /// right-aligned note (e.g. the lite-mode hint).
  Widget _buildSectionTitle(String title, {String? caption}) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
      child: Row(
        children: [
          Container(
            width: 4,
            height: 18,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(2),
              gradient: const LinearGradient(
                colors: [AppColors.primary, AppColors.primaryDark],
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
              ),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                fontSize: 17,
                fontWeight: FontWeight.w900,
                letterSpacing: -0.3,
              ),
            ),
          ),
          if (caption != null)
            Text(
              caption,
              style: const TextStyle(
                fontSize: 11,
                fontWeight: FontWeight.w600,
                color: AppColors.textMuted,
              ),
            ),
        ],
      ),
    );
  }

  /// Header over the paginated latest feed.
  /// A category with no stories yet.
  Widget _buildCategoryFailed() {
    final telugu = AppState.instance.language == 'Telugu';
    return Padding(
      key: const Key('home_category_failed'),
      padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 40),
      child: Column(
        children: [
          Icon(Icons.wifi_off_rounded, size: 44, color: Colors.grey.shade400),
          const SizedBox(height: 12),
          Text(
            telugu
                ? 'ఈ వర్గం వార్తలు లోడ్ కాలేదు.'
                : 'Could not load this category.',
            textAlign: TextAlign.center,
            style: TextStyle(color: Colors.grey.shade600, fontSize: 14),
          ),
          const SizedBox(height: 8),
          TextButton.icon(
            key: const Key('home_category_retry'),
            onPressed: () => _loadLatest(reset: true),
            icon: const Icon(Icons.refresh_rounded),
            label: Text(telugu ? 'మళ్లీ ప్రయత్నించండి' : 'Retry'),
          ),
        ],
      ),
    );
  }

  Widget _buildCategoryEmpty() {
    final telugu = AppState.instance.language == 'Telugu';
    return Padding(
      key: const Key('home_category_empty'),
      padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 48),
      child: Column(
        children: [
          Icon(Icons.article_outlined, size: 44, color: Colors.grey.shade400),
          const SizedBox(height: 12),
          Text(
            telugu
                ? 'ఈ వర్గంలో ప్రస్తుతం వార్తలు లేవు.'
                : 'No news in this category yet.',
            textAlign: TextAlign.center,
            style: TextStyle(color: Colors.grey.shade600, fontSize: 14),
          ),
        ],
      ),
    );
  }

  Widget _buildLatestHeader() => _buildSectionTitle(
        AppState.instance.language == 'Telugu' ? 'తాజా వార్తలు' : 'Latest',
      );

  /// Personalized rail from the home bootstrap: horizontal cards, image on
  /// top, two-line headline.
  Widget _buildForYouRail(List<NewsArticle> items) {
    final telugu = AppState.instance.language == 'Telugu';
    return _buildStoryRail(
      section: 'for_you',
      title: tr('for_you_section'),
      // Slow connection: the bootstrap came in lite mode.
      caption:
          _bootstrapLite ? (telugu ? 'తక్కువ డేటా మోడ్' : 'Data saver') : null,
      items: items,
      footer: (index) => items[index].timeAgo,
    );
  }

  /// Most Viewed, in the backend's order. No category line: this response
  /// names no category for articles.
  Widget _buildMostViewedRail(List<MostViewedItem> items) {
    final telugu = AppState.instance.language == 'Telugu';
    return KeyedSubtree(
      key: const Key('home_most_viewed'),
      child: _buildStoryRail(
        section: 'most_viewed',
        title: telugu ? 'ఎక్కువ మంది చూసినవి' : 'Most Viewed',
        caption: telugu ? 'గత 24 గంటలు' : 'Last 24 hours',
        items: [for (final item in items) item.story],
        showCategory: false,
        footer: (index) {
          final item = items[index];
          return item.periodViews > 0
              ? '${_viewsLabel(item.periodViews, telugu)} · '
                  '${item.story.timeAgo}'
              : item.story.timeAgo;
        },
      ),
    );
  }

  static String _viewsLabel(int views, bool telugu) {
    final count = views < 1000
        ? '$views'
        : '${(views / 1000).toStringAsFixed(1).replaceAll('.0', '')}K';
    if (telugu) return '$count వీక్షణలు';
    return views == 1 ? '1 view' : '$count views';
  }

  Widget _buildStoryRail({
    required String section,
    required String title,
    String? caption,
    required List<NewsArticle> items,
    required String Function(int index) footer,
    bool showCategory = true,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final cardColor =
        isDark ? Colors.white.withValues(alpha: 0.06) : Colors.white;
    final border = isDark
        ? Colors.white.withValues(alpha: 0.1)
        : Colors.black.withValues(alpha: 0.06);

    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _buildSectionTitle(title, caption: caption),
          SizedBox(
            height: 232,
            child: ListView.separated(
              key: PageStorageKey('home_${section}_rail'),
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16),
              itemCount: items.length.clamp(0, 12),
              separatorBuilder: (_, __) => const SizedBox(width: 12),
              itemBuilder: (context, index) {
                final article = items[index];
                final image = _storyImage(article);
                return ImpressionTracker(
                    story: article,
                    child: SizedBox(
                      width: 220,
                      child: Material(
                        color: cardColor,
                        borderRadius: BorderRadius.circular(16),
                        clipBehavior: Clip.antiAlias,
                        child: InkWell(
                          key: ValueKey('${section}_${article.id}'),
                          onTap: () {
                            AdManager.instance.recordContentInteraction();
                            _trackOpen(article, section);
                            _openStory(article);
                          },
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(16),
                              border: Border.all(color: border),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                AspectRatio(
                                  aspectRatio: 16 / 9,
                                  child: image.isEmpty
                                      ? _noImageTile()
                                      : CachedNetworkImage(
                                          imageUrl: image,
                                          fit: BoxFit.cover,
                                          memCacheWidth: 480,
                                          placeholder: (_, __) => Container(
                                              color: AppColors.chipBg),
                                          errorWidget: (_, __, ___) =>
                                              Container(
                                            color: AppColors.chipBg,
                                            child: const Icon(
                                                Icons
                                                    .image_not_supported_outlined,
                                                color: AppColors.textMuted),
                                          ),
                                        ),
                                ),
                                if (showCategory)
                                  Padding(
                                    padding: const EdgeInsets.fromLTRB(
                                        12, 10, 12, 0),
                                    child: Text(
                                      article.category.isNotEmpty
                                          ? article.category.toUpperCase()
                                          : '',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        fontSize: 10.5,
                                        fontWeight: FontWeight.w800,
                                        letterSpacing: 0.4,
                                        color: AppColors.primary,
                                      ),
                                    ),
                                  ),
                                Padding(
                                  padding: EdgeInsets.fromLTRB(
                                      12, showCategory ? 4 : 10, 12, 0),
                                  child: Text(
                                    article.title,
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                    style: ArticleTypography.heading(
                                      fontSize: 14,
                                      height: 1.35,
                                      fontWeight: FontWeight.w700,
                                      color: Theme.of(context)
                                              .textTheme
                                              .bodyLarge
                                              ?.color ??
                                          (Theme.of(context).brightness ==
                                                  Brightness.dark
                                              ? AppColors.readingTitleDark
                                              : AppColors.readingTitleLight),
                                    ),
                                  ),
                                ),
                                const Spacer(),
                                Padding(
                                  padding:
                                      const EdgeInsets.fromLTRB(12, 0, 12, 10),
                                  child: Text(
                                    footer(index),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                      fontSize: 11,
                                      color: AppColors.textMuted,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ));
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFeedArticleCard(
    FeedPresentationItem<NewsArticle> item,
    Color cardColor,
    Color borderColor,
  ) {
    final article = item.content!;
    return Container(
      key: ValueKey(item.stableKey),
      decoration: BoxDecoration(
        color: cardColor,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: borderColor),
      ),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: () {
            AdManager.instance.recordContentInteraction();
            _trackOpen(
                article,
                item.stableKey.startsWith('section-')
                    ? 'location_section'
                    : 'latest');
            _openStory(article);
          },
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(12),
                  child: Container(
                    width: 96,
                    height: 86,
                    color: Colors.grey.withValues(alpha: 0.1),
                    child: article.imageUrl.isNotEmpty
                        ? CachedNetworkImage(
                            imageUrl: article.imageUrl,
                            fit: BoxFit.cover,
                            memCacheWidth: 300,
                            memCacheHeight: 300,
                            placeholder: (_, __) => Container(
                              color: Colors.grey.withValues(alpha: 0.1),
                            ),
                            errorWidget: (_, __, ___) => const Icon(
                              Icons.broken_image_rounded,
                              size: 28,
                              color: Colors.grey,
                            ),
                          )
                        : const Icon(
                            Icons.article_rounded,
                            size: 32,
                            color: Colors.grey,
                          ),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.symmetric(
                                horizontal: 7, vertical: 3),
                            decoration: BoxDecoration(
                              color: AppColors.primary.withValues(alpha: 0.1),
                              borderRadius: BorderRadius.circular(5),
                            ),
                            child: Text(
                              article.category.toUpperCase(),
                              style: const TextStyle(
                                fontSize: 9,
                                fontWeight: FontWeight.w900,
                                color: AppColors.primary,
                                letterSpacing: 0.8,
                              ),
                            ),
                          ),
                          const Spacer(),
                          Icon(
                            Icons.access_time_rounded,
                            size: 11,
                            color: Theme.of(context).textTheme.bodySmall?.color,
                          ),
                          const SizedBox(width: 3),
                          Text(
                            article.timeAgo,
                            style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w500,
                              color:
                                  Theme.of(context).textTheme.bodySmall?.color,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        article.title,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: ArticleTypography.heading(
                          fontSize: 14.5,
                          fontWeight: FontWeight.w800,
                          height: 1.3,
                          letterSpacing: 0.0,
                          color: Theme.of(context).textTheme.bodyLarge?.color ??
                              (Theme.of(context).brightness == Brightness.dark
                                  ? AppColors.readingTitleDark
                                  : AppColors.readingTitleLight),
                        ),
                      ),
                      const SizedBox(height: 6),
                      Row(
                        children: [
                          const Icon(
                            Icons.location_on_outlined,
                            size: 12,
                            color: AppColors.primary,
                          ),
                          const SizedBox(width: 3),
                          Flexible(
                            child: Text(
                              _locationLabelFor(article),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.w600,
                                color: AppColors.primary,
                              ),
                            ),
                          ),
                        ],
                      ),
                      // Publishing source on every card (Play News policy).
                      const SizedBox(height: 3),
                      Text(
                        article.isUgc && article.byline.isNotEmpty
                            ? '${article.sourceLabel(telugu: true)} · ${article.byline}'
                            : article.sourceLabel(telugu: true),
                        key: const Key('home_card_source'),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                          color: Theme.of(context).brightness == Brightness.dark
                              ? AppColors.readingMetaDark
                              : AppColors.readingMetaLight,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  String _locationLabelFor(NewsArticle article) {
    if (_coverageIs(article, 'global')) return 'India / Global';
    if (_coverageIs(article, 'state')) {
      return _hasLocation(article.state)
          ? article.state!.trim()
          : AppState.instance.stateName;
    }
    if (_coverageIs(article, 'district')) {
      final district = _hasLocation(article.district)
          ? article.district!.trim()
          : AppState.instance.district;
      return district.isEmpty ? 'District' : '$district District';
    }
    if (_hasLocation(article.village)) return article.village!.trim();
    if (_hasLocation(article.subdistrict)) return article.subdistrict!.trim();
    if (_hasLocation(article.district)) {
      return '${article.district!.trim()} District';
    }
    return 'Local';
  }

  Widget _buildLocationSection({
    required String title,
    required String location,
    required IconData icon,
    required Color accent,
    required List<NewsArticle> articles,
    required Color cardColor,
    required Color borderColor,
    bool showWhenEmpty = false,
    String emptyMessage = 'ఈ విభాగంలో ఇంకా వార్తలు లేవు.',
  }) {
    if (articles.isEmpty && !showWhenEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            child: Row(
              children: [
                Icon(icon, size: 20, color: accent),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                Text(
                  location,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    color: accent,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 8),
          if (articles.isEmpty)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              padding: const EdgeInsets.symmetric(vertical: 20, horizontal: 16),
              decoration: BoxDecoration(
                color: cardColor,
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: borderColor),
              ),
              child: Text(
                emptyMessage,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontSize: 13,
                  color: Theme.of(context).textTheme.bodySmall?.color,
                ),
              ),
            )
          else
            ...articles.take(5).map(
                  (article) => Padding(
                    padding: const EdgeInsets.fromLTRB(16, 4, 16, 6),
                    child: _buildFeedArticleCard(
                      FeedPresentationItem<NewsArticle>.content(
                        article,
                        stableKey: 'section-${article.id}',
                      ),
                      cardColor,
                      borderColor,
                    ),
                  ),
                ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    _measureFloatingHeader();
    final heroItems = _heroStories();
    // Newest first, fresh-first, and nothing the hero already shows.
    final forYou = homeForYouStories(_forYou, heroItems);
    // Latest is /feed/ itself, so scrolling to the end really loads more.
    // Nothing already shown above — hero, For You, Near You, Most Viewed —
    // repeats here;
    // matched by kind:id, since article and citizen-post ids are separate.
    final shownAbove = {
      ...heroItems.map(_storyKey),
      ...forYou.map(_storyKey),
      ..._nearYou.map(_storyKey),
      ..._mostViewed.map((item) => _storyKey(item.story)),
    };
    // With a category chip on, the sections above are hidden, so every
    // story of that category is listed (none is "already shown above").
    final recommended = _selectedCategory != null
        ? _latest
        : _latest.where((a) => !shownAbove.contains(_storyKey(a))).toList();
    final hasHomeContent = heroItems.isNotEmpty ||
        forYou.isNotEmpty ||
        _nearYou.isNotEmpty ||
        _latest.isNotEmpty;
    // Still waiting for the first answer from either news endpoint.
    final stillLoading = !_homeLoaded || (!_latestLoaded && _latestLoading);
    final bothFailed = _homeFailed && _latestFailed;

    return ImpressionScope(
        log: _impressions,
        child: Scaffold(
          backgroundColor: Theme.of(context).scaffoldBackgroundColor,
          body: Stack(
            children: [
              !hasHomeContent
                  ? (stillLoading
                      ? const Center(child: CircularProgressIndicator())
                      : bothFailed
                          ? Center(
                              child: Padding(
                                padding: const EdgeInsets.all(24.0),
                                child: Column(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    const Icon(Icons.error_outline_rounded,
                                        size: 56, color: AppColors.error),
                                    const SizedBox(height: 16),
                                    const Text(
                                      'కథనాలు లోడ్ చేయడం విఫలమైంది',
                                      style: TextStyle(
                                          fontSize: 16,
                                          fontWeight: FontWeight.w700),
                                    ),
                                    const SizedBox(height: 8),
                                    const Text(
                                      'దయచేసి నెట్‌వర్క్ తనిఖీ చేసి మళ్ళీ ప్రయత్నించండి.',
                                      textAlign: TextAlign.center,
                                      style: TextStyle(
                                          fontSize: 13,
                                          color: AppColors.textMuted),
                                    ),
                                    const SizedBox(height: 16),
                                    ElevatedButton(
                                      key: const Key('home_retry'),
                                      onPressed: _refresh,
                                      style: ElevatedButton.styleFrom(
                                        backgroundColor: AppColors.primary,
                                        foregroundColor: Colors.white,
                                        shape: RoundedRectangleBorder(
                                            borderRadius:
                                                BorderRadius.circular(12)),
                                      ),
                                      child: const Text('మళ్ళీ ప్రయత్నించండి'),
                                    ),
                                  ],
                                ),
                              ),
                            )
                          : Center(
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  Icon(Icons.article_outlined,
                                      size: 56,
                                      color: AppColors.textMuted
                                          .withValues(alpha: 0.5)),
                                  const SizedBox(height: 16),
                                  const Text(
                                    'కథనాలు అందుబాటులో లేవు',
                                    style: TextStyle(
                                        fontSize: 16,
                                        fontWeight: FontWeight.w700,
                                        color: AppColors.textDark),
                                  ),
                                  const SizedBox(height: 6),
                                  const Text(
                                    'తాజా కథనాల కోసం వేచి ఉండండి.',
                                    style: TextStyle(
                                        fontSize: 13,
                                        color: AppColors.textMuted),
                                  ),
                                  const SizedBox(height: 12),
                                  TextButton.icon(
                                    key: const Key('home_empty_refresh'),
                                    onPressed: _refresh,
                                    icon: const Icon(Icons.refresh_rounded),
                                    label: const Text('రిఫ్రెష్ చేయండి'),
                                  ),
                                ],
                              ),
                            ))
                  : RefreshIndicator(
                      key: const Key('home_refresh'),
                      onRefresh: _refresh,
                      color: AppColors.primary,
                      // The header floats over the list, so the spinner starts
                      // below it (and below the breaking strip when shown);
                      // from the very top it appeared hidden behind the header.
                      edgeOffset: _floatingHeaderHeight ??
                          (MediaQuery.of(context).padding.top +
                              (_topStripShown ? 118 : 68)),
                      displacement: 32,
                      child: NotificationListener<ScrollNotification>(
                        onNotification: (ScrollNotification scrollInfo) {
                          if (scrollInfo.metrics.pixels >=
                                  scrollInfo.metrics.maxScrollExtent - 200 &&
                              !_latestLoading &&
                              _latestHasMore) {
                            _loadLatest();
                          }
                          return false;
                        },
                        child: Builder(
                          builder: (context) {
                            final isDark =
                                Theme.of(context).brightness == Brightness.dark;
                            final cardColor = isDark
                                ? Colors.white.withValues(alpha: 0.05)
                                : Colors.black.withValues(alpha: 0.03);
                            final borderColor = isDark
                                ? Colors.white.withValues(alpha: 0.1)
                                : Colors.black.withValues(alpha: 0.05);
                            // Inline slots take what the strip and the bottom
                            // sticky banner do not — all from the one /ads/ call.
                            final presentationItems = [
                              for (final article in recommended)
                                FeedPresentationItem<NewsArticle>.content(
                                    article,
                                    stableKey:
                                        'content_${article.contentKind}:${article.id}')
                            ];

                            // A category chip is on: Home becomes that
                            // category's news only — the hero, rails and extras
                            // step aside, so the choice visibly changes the page.
                            final filtering = _selectedCategory != null;

                            return CustomScrollView(
                              // A pull must always reach the refresh, even when
                              // Home is shorter than the screen.
                              physics: const AlwaysScrollableScrollPhysics(),
                              slivers: [
                                SliverPadding(
                                  padding: EdgeInsets.only(
                                    top: (_floatingHeaderHeight ??
                                            (MediaQuery.of(context)
                                                    .padding
                                                    .top +
                                                (_topStripShown ? 118 : 68))) +
                                        2, // Space for floating app bar & breaking strip
                                  ),
                                  sliver: SliverToBoxAdapter(
                                    child: Column(
                                      children: [
                                        // Showing the saved copy because the
                                        // refresh failed (offline, 5xx, 429).
                                        if (_homeFailed) _buildOfflineNotice(),
                                        RepaintBoundary(
                                          child: _buildCategorySelector(),
                                        ),
                                        if (!filtering)
                                          RepaintBoundary(
                                            child: _buildBreakingNewsSection(
                                                heroItems),
                                          ),
                                        // For You — personalized rail.
                                        if (!filtering && forYou.isNotEmpty)
                                          RepaintBoundary(
                                            child: _buildForYouRail(forYou),
                                          ),
                                        // Near You — the bootstrap's local
                                        // section; hidden when it is empty.
                                        if (!filtering)
                                          _buildLocationSection(
                                            title: AppState.instance.language ==
                                                    'Telugu'
                                                ? 'మీ సమీపంలో'
                                                : 'Near You',
                                            location: AppState
                                                .instance.displayLocation,
                                            icon: Icons.near_me_outlined,
                                            accent: AppColors.primary,
                                            articles: _nearYou,
                                            cardColor: cardColor,
                                            borderColor: borderColor,
                                          ),
                                        // Most Viewed: its own API; hidden
                                        // when it has nothing.
                                        if (!filtering &&
                                            _mostViewed.isNotEmpty)
                                          RepaintBoundary(
                                            child: _buildMostViewedRail(
                                                _mostViewed),
                                          ),
                                        // Village, Mandal, District, State and
                                        // National are not separate sections:
                                        // /feed/home/ returns only For You and
                                        // Near You. Those stories reach the
                                        // reader through Latest (/feed/).
                                        const SizedBox(height: 16),
                                        if (recommended.isNotEmpty)
                                          _buildLatestHeader(),
                                        // No Latest stories yet: the extras show
                                        // here rather than not at all.
                                        if (presentationItems.isEmpty &&
                                            !filtering)
                                          ..._homeExtras(),
                                        // The chosen category is loading.
                                        if (filtering &&
                                            presentationItems.isEmpty &&
                                            !_latestLoaded)
                                          const Padding(
                                            key: Key('home_category_loading'),
                                            padding: EdgeInsets.symmetric(
                                                vertical: 48),
                                            child: Center(
                                                child:
                                                    CircularProgressIndicator()),
                                          ),
                                        // It failed: say so, offer a retry — never
                                        // the previous category's news.
                                        if (filtering &&
                                            presentationItems.isEmpty &&
                                            _latestLoaded &&
                                            _latestFailed &&
                                            !_latestLoading)
                                          _buildCategoryFailed(),
                                        if (filtering &&
                                            presentationItems.isEmpty &&
                                            _latestLoaded &&
                                            !_latestFailed &&
                                            !_latestLoading)
                                          _buildCategoryEmpty(),
                                      ],
                                    ),
                                  ),
                                ),
                                // News first: the opening Latest
                                // stories come straight after the sections, then
                                // the quote / poll / posters / videos, then the
                                // rest of Latest.
                                if (filtering && presentationItems.isNotEmpty)
                                  _buildLatestSliver(
                                    presentationItems,
                                    cardColor: cardColor,
                                    borderColor: borderColor,
                                    padding: const EdgeInsets.only(
                                        left: 16,
                                        right: 16,
                                        top: 8,
                                        bottom: 120),
                                    showSpinner: _latestHasMore,
                                  )
                                else if (presentationItems.isNotEmpty) ...[
                                  _buildLatestSliver(
                                    presentationItems
                                        .take(_latestLeadCount)
                                        .toList(),
                                    cardColor: cardColor,
                                    borderColor: borderColor,
                                    padding: const EdgeInsets.only(
                                        left: 16, right: 16, top: 8),
                                    showSpinner: false,
                                  ),
                                  SliverToBoxAdapter(
                                    child: Column(
                                      key: const Key('home_extras'),
                                      children: [
                                        ..._homeExtras(),
                                        const SizedBox(height: 10),
                                      ],
                                    ),
                                  ),
                                  _buildLatestSliver(
                                    presentationItems
                                        .skip(_latestLeadCount)
                                        .toList(),
                                    organicOffset: _latestLeadCount,
                                    organicTotal: presentationItems.length,
                                    cardColor: cardColor,
                                    borderColor: borderColor,
                                    padding: const EdgeInsets.only(
                                        left: 16, right: 16, bottom: 120),
                                    showSpinner: _latestHasMore,
                                  ),
                                ] else
                                  const SliverToBoxAdapter(
                                    child: SizedBox(height: 120),
                                  ),
                              ],
                            );
                          },
                        ),
                      ),
                    ),

              // Floating Top App Bar Layer
              Positioned(
                top: 0,
                left: 0,
                right: 0,
                child: NotificationListener<SizeChangedLayoutNotification>(
                  onNotification: (_) {
                    _measureFloatingHeader();
                    return false;
                  },
                  child: SizeChangedLayoutNotifier(
                      key: _floatingHeaderKey,
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          _buildTopAppBar(),
                          if (_homeTopAd != null)
                            HomeTopAdStrip(
                              key: ValueKey('home_top_${_homeTopAd!.id}'),
                              ad: _homeTopAd!,
                              onClose: () => setState(() => _homeTopAd = null),
                            )
                          else if (_breakingStripAds.isNotEmpty)
                            RotatingBreakingStrip(
                              ads: _breakingStripAds,
                              placementZone: 'feed',
                            ),
                        ],
                      )),
                ),
              ),
            ],
          ),
        ));
  }
}
