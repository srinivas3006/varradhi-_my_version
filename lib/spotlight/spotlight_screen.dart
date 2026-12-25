import '../services/location_confirmation_service.dart';
import '../core/navigation/poll_route_observer.dart';
import '../services/content_analytics.dart';
import '../services/app_rating_service.dart';
import '../screens/rating_invitation.dart';
import '../core/ads/ad_presentation_ownership.dart';
import '../core/ads/ad_pacer.dart';
import 'dart:async';
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/feed/ugc_feed_freshness.dart';
import '../core/navigation/app_navigator.dart';
import '../models/spotlight_item.dart';
import '../models/news_article.dart';
import 'package:cached_network_image/cached_network_image.dart';
import '../widgets/ads/ad_video_preloader.dart';
import '../widgets/ads/four_face_ad_surface.dart';
import '../widgets/ads/spotlight_ad_page.dart';
import '../services/ad_delivery_service.dart';
import '../core/widgets/arc_flex.dart';
import '../core/widgets/flip_page_view.dart';
import '../widgets/spotlight/spotlight_news_card.dart';
import '../widgets/spotlight/spotlight_shimmer_card.dart';
import '../widgets/spotlight/news_language_sheet.dart';
import '../services/location_permission_coordinator.dart';
import '../widgets/poster_card.dart';
import '../widgets/info_card.dart';
import '../widgets/feed/daily_greeting_widget.dart';
import '../widgets/smart_fit_image.dart';
import '../widgets/poll_card.dart';
import '../core/widgets/fit_or_scroll.dart';
import '../widgets/spotlight/spotlight_trending_strip.dart';
import '../screens/news_detail_screen.dart';
import '../repositories/news_article_repository.dart';
import '../utils/share_service.dart';
import '../theme/app_theme.dart';
import '../state/app_state.dart';
import '../localization/app_translations.dart';
import '../screens/home_screen.dart';
import '../screens/location_selection_screen.dart';
import '../screens/create_post_screen.dart';
import '../screens/profile_tab.dart';
import '../services/tts_service.dart';

import 'spotlight_controller.dart';
import 'spotlight_state.dart';
import 'spotlight_media_coordinator.dart';
import '../widgets/ads/paced_ads_overlay.dart';

class SpotlightScreenView extends StatefulWidget {
  final String? initialStoryId;
  final int? initialStoryIndex;
  final String? initialCategory;
  final bool isLocal;
  final bool startup;

  /// A story opened from a notification: shown as the first card at once,
  /// and kept there when the feed arrives.
  final NewsArticle? pinnedArticle;

  /// True when this is Home's persistent tab content rather than a pushed
  /// route. Suppresses the internal back-button handling and redirects the
  /// header's Profile/Post buttons through [onOpenProfile]/[onOpenPost]
  /// instead of pushing duplicate screens — HomeScreen owns both concerns
  /// when embedded.
  final bool embedded;
  final VoidCallback? onOpenProfile;
  final VoidCallback? onOpenPost;

  const SpotlightScreenView({
    super.key,
    this.initialStoryId,
    this.initialStoryIndex,
    this.initialCategory,
    this.isLocal = false,
    this.startup = false,
    this.pinnedArticle,
    this.embedded = false,
    this.onOpenProfile,
    this.onOpenPost,
  });

  @override
  State<SpotlightScreenView> createState() => _SpotlightScreenViewState();
}

class _SpotlightScreenViewState extends State<SpotlightScreenView>
    with WidgetsBindingObserver, RouteAware {
  ModalRoute<dynamic>? _pollRoute;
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
    if (_promptOwner != AppState.instance.accountEpoch) {
      _promptOwner = AppState.instance.accountEpoch;
      _hasPromptedLocationThisSession = false;
    }
    _checkStartupFeed();
    unawaited(_controller.refreshPolls());
    _watchStory();
  }

  @override
  void didPushNext() {
    _stopRatingTimers();
  }

  /// This Spotlight session's impressions: each story once (analytics).
  final ImpressionLog _impressions = ImpressionLog();

  late final SpotlightController _controller;
  // A real PageController: the feed rides Flutter's own scroll physics
  // (momentum, fling, settle) instead of the hand-rolled vertical drag
  // handlers it used before, which had none of them — that is what made the
  // swipe feel like it caught.
  final PageController _pageController = PageController();
  int _lastPageIndex = 0;

  /// Which page is settled. A notifier rather than setState: only the two
  /// cards whose isCurrent actually flips need to rebuild, not the feed.
  final ValueNotifier<int> _currentPage = ValueNotifier<int>(0);
  Timer? _dwellTimer;
  Timer? _ratingTimer;
  VoidCallback? _afterSwipe;
  String? _watchedId;
  bool _ratingVisible = false;
  bool _readCurrent = false;
  int _promptOwner = AppState.instance.accountEpoch;
  Timer? _locationPromptTimer;
  bool _hasPromptedLocationThisSession = false;
  bool _isLanguageSheetShowing = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _controller = SpotlightController(
      initialCategory: widget.initialCategory,
      isLocal: widget.isLocal,
      initialStoryId: widget.initialStoryId,
      pinnedArticle: widget.pinnedArticle,
    );
    // Ask which news language before anything location-related: it decides
    // what the very first feed request asks for.
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      _isLanguageSheetShowing = true;
      await NewsLanguageSheet.showIfNeeded(context);
      _isLanguageSheetShowing = false;
      _checkStartupFeed();
    });
    // No location prompt on entry — Home/Spotlight load with whatever
    // location is already known. The soft prompt only appears once the
    // reader has actually engaged (see _handlePageChanged).
    // A deep link can ask for a specific story. The feed is empty at this
    // point, so jump once as soon as it arrives.
    _controller.addListener(_checkStartupFeed);
    _controller.addListener(_jumpToInitialStoryOnce);
    // New feed pages: get the photos around the reader ready.
    _controller.addListener(_precacheAroundCurrent);
    UgcFeedFreshness.published.addListener(_refreshIfAtTop);
  }

  bool _startupResolved = false;
  void _checkStartupFeed() {
    if (!mounted || !widget.startup || _startupResolved) return;
    final state = _controller.state;
    if (state.feed.isNotEmpty || state.isLocalNews || state.isTopStories) {
      _startupResolved = true;
      return;
    }
    if (state.isLoading || state.isFetching || _isLanguageSheetShowing) return;
    if (state.errorMessage == null) {
      _startupResolved = true;
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          _startupResolved ||
          _isLanguageSheetShowing ||
          ModalRoute.of(context)?.isCurrent != true) {
        return;
      }
      final latest = _controller.state;
      if (latest.isFetching ||
          latest.errorMessage == null ||
          latest.feed.isNotEmpty) {
        return;
      }
      _startupResolved = true;
      _closeSpotlight();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  int _feedGeneration = -1;
  bool _wasTopStories = false;
  void _precacheAroundCurrent() {
    final state = _controller.state;
    if (_feedGeneration != state.generation &&
        (state.isTopStories || _wasTopStories)) {
      _lastPageIndex = 0;
      _currentPage.value = 0;
      SpotlightMediaCoordinator.instance.stopAll();
      AppTtsService.instance.stop();
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _pageController.hasClients) {
          _pageController.jumpToPage(0);
        }
      });
    }
    if (_feedGeneration != state.generation) _faces.clear();
    _feedGeneration = state.generation;
    _wasTopStories = state.isTopStories;
    _precacheUpcoming(_currentPage.value);
    _watchStory();
  }

  void _setTopStories(bool enabled) {
    _controller.resetOverlayTimer();
    unawaited(_controller.setTopStories(enabled));
  }

  bool _jumpedToInitialStory = false;

  void _jumpToInitialStoryOnce() {
    if (_jumpedToInitialStory) return;
    final feed = _controller.state.feed;
    if (feed.isEmpty) return;

    _jumpedToInitialStory = true;
    _controller.removeListener(_jumpToInitialStoryOnce);

    final target = widget.initialStoryIndex ??
        _controller.findInitialIndex(widget.initialStoryId);
    if (target <= 0 || target >= feed.length) return;

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_pageController.hasClients) return;
      _pageController.jumpToPage(target);
      _lastPageIndex = target;
      _currentPage.value = target;
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      if (_pollRoute?.isCurrent ?? true) unawaited(_controller.refreshPolls());
      _controller.recheckCurrentAd(_currentPage.value);
      _precacheAroundCurrent();
    }
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive) {
      _stopRatingTimers();
      _controller.removeListener(_checkStartupFeed);
      _faces.clear();
      SpotlightMediaCoordinator.instance.stopAll();
    }
    if (state == AppLifecycleState.resumed &&
        UgcFeedFreshness.isStale(_feedLoadedAt)) {
      _refreshIfAtTop();
    }
  }

  /// When the feed last asked for page one on its own.
  DateTime? _feedLoadedAt = DateTime.now();

  /// New citizen posts come only from a new page one. Only on the first
  /// card: a reader further down must not have the story moved under them.
  void _refreshIfAtTop() {
    if (_currentPage.value != 0) return;
    if (_controller.state.isTopStories) {
      _controller.refreshTopStoriesIfStale();
      return;
    }
    _feedLoadedAt = DateTime.now();
    unawaited(_controller.loadFeed(refresh: true));
  }

  @override
  void dispose() {
    pollRouteObserver.unsubscribe(this);
    WidgetsBinding.instance.removeObserver(this);
    UgcFeedFreshness.published.removeListener(_refreshIfAtTop);
    SpotlightMediaCoordinator.instance.stopAll();
    AdVideoPreloader.instance.clear();
    AppTtsService.instance.stop();
    _stopRatingTimers();
    _locationPromptTimer?.cancel();
    _controller.removeListener(_jumpToInitialStoryOnce);
    _faces.clear();
    _controller.removeListener(_precacheAroundCurrent);
    _currentPage.dispose();
    _pageController.dispose();
    _controller.dispose();
    super.dispose();
  }

  /// Moves to the next page, used by cards that dismiss themselves.
  void _advancePage() {
    if (!_pageController.hasClients) return;
    _pageController.nextPage(
      duration: const Duration(milliseconds: 320),
      curve: Curves.easeOutCubic,
    );
  }

  /// Soft-prompts for location once the reader has actually engaged with
  /// Spotlight — never on entry. Gated on the shared cooldown policy so this
  /// can't stack with a prompt already shown elsewhere in the app, and on
  /// there being no TTS/video playing or other sheet open so it never
  /// interrupts something the reader is mid-way through.
  Future<void> _maybeShowGentleLocationPrompt() async {
    if (_hasPromptedLocationThisSession) return;
    if (!_readingVisible || AdPresentationOwnership.instance.blocksAnchored) {
      return;
    }
    if (SpotlightMediaCoordinator.instance.hasActiveMedia) return;
    if (_isLanguageSheetShowing) return;
    final app = AppState.instance;
    if (app.hasValidLocation || app.isLoggedIn) {
      _hasPromptedLocationThisSession = true;
      if (await LocationConfirmationService.offer(context) && mounted) {
        _controller.updateLocation();
      }
      return;
    }
    if (!await LocationPermissionCoordinator.shouldShowAutomaticPrompt()) {
      return;
    }
    if (!mounted) return;

    _hasPromptedLocationThisSession = true;
    final changed = await LocationPermissionCoordinator.requestCurrentLocation(
      context,
      reason: LocationPromptReason.spotlight,
    );
    if (changed && mounted) {
      _controller.updateLocation();
    }
  }

  Future<void> _openLocationSelector() async {
    HapticFeedback.lightImpact();
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const LocationSelectionScreen()),
    );
    if (mounted) {
      _controller.updateLocation();
    }
  }

  void _stopRatingTimers() {
    _afterSwipe = null;
    _ratingTimer?.cancel();
    _dwellTimer?.cancel();
    _watchedId = null;
    _readCurrent = false;
  }

  bool get _readingVisible =>
      mounted &&
      _pollRoute?.isCurrent == true &&
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed &&
      (!widget.embedded || AdPresentationOwnership.instance.homeReading) &&
      !_isLanguageSheetShowing &&
      _pageController.hasClients &&
      !_pageController.position.isScrollingNotifier.value;

  void _watchStory({bool offer = false}) {
    final index = _currentPage.value;
    final state = _controller.state;
    final story = index >= 0 && index < state.feed.length
        ? state.feed[index].article
        : null;
    if (story == null ||
        story.isVideo ||
        _ratingVisible ||
        state.isTopStories) {
      _stopRatingTimers();
      return;
    }
    if (_watchedId == story.id) return;
    _stopRatingTimers();
    _watchedId = story.id;
    final ratings = AppRatingService.instance;
    _dwellTimer = Timer(CardViewTracker.openAfter, () {
      if (!_readingVisible || AdPresentationOwnership.instance.blocksAnchored) {
        _watchedId = null;
        return;
      }
      _readCurrent = true;
      unawaited(ratings.read(story.id));
    });
    if (!offer || ratings.due == null) return;
    // PageChanged fires halfway through a swipe. Wait for the actual
    // scroll end so a slow drag cannot trigger or lose the prompt.
    _afterSwipe = () {
      _ratingTimer = Timer(const Duration(milliseconds: 120), () async {
        bool visible() =>
            _readingVisible &&
            _currentPage.value == index &&
            _controller.state.generation == state.generation &&
            index < _controller.state.feed.length &&
            _controller.state.feed[index].article?.id == story.id &&
            !SpotlightMediaCoordinator.instance.hasActiveMedia &&
            !AppTtsService.instance.isPlaying &&
            !AppTtsService.instance.isLoading &&
            !AdPacer.instance.floatingVisible &&
            _locationPromptTimer?.isActive != true;
        if (!visible() || ratings.due == null) return;
        final ads = AdPresentationOwnership.instance;
        final lease = ads.reserveModal();
        if (lease == null) return;
        _stopRatingTimers();
        setState(() => _ratingVisible = true);
        try {
          await ratings.offer(
              visible: visible,
              invite: () async {
                await Navigator.of(context).push<void>(MaterialPageRoute(
                  settings: const RouteSettings(name: '/rating'),
                  fullscreenDialog: true,
                  builder: (_) => RatingInvitation(
                      telugu: AppState.instance.language == 'Telugu'),
                ));
              });
        } finally {
          ads.releaseModal(lease);
          if (mounted) {
            setState(() => _ratingVisible = false);
            _watchStory();
          }
        }
      });
    };
  }

  bool _onStorySettled(ScrollEndNotification event) {
    if (event.depth == 0 && event.metrics is PageMetrics) {
      final action = _afterSwipe;
      _afterSwipe = null;
      action?.call();
    }
    return false;
  }

  void _handlePageChanged(int index) {
    if (ArcFlex.enabled && index == _currentPage.value) return;
    final offer = _readCurrent && index == _lastPageIndex + 1;
    _stopRatingTimers();
    final bool isSwipingBack = index < _lastPageIndex;
    _lastPageIndex = index;
    _currentPage.value = index;

    // Mutually exclusive playback: stop active TTS/video on swipe. This used
    // to hang off the pager's onSwipeStart, which the PageView has no
    // equivalent for — landing on a new page is the reliable signal.
    SpotlightMediaCoordinator.instance.stopAll();
    AppTtsService.instance.stop();

    // Auto-hide overlays on swipe for clean, immersive reading — but only on
    // story cards. A poll, poster or sponsored card keeps its chrome: those
    // carry the controls the reader needs (vote, save, close), and stripping
    // them left no way to act on the card or leave it.
    // A null type means the index is past the end of the feed — which happens
    // when a dismissed ad was the last item. Default to keeping the chrome
    // there: a blank page with no chrome is the one state with no way out.
    final landedOn = index >= 0 && index < _controller.state.feed.length
        ? _controller.state.feed[index].type
        : null;
    if (landedOn?.isImmersiveStory ?? false) {
      if (_controller.state.showOverlays) {
        _controller.hideOverlay();
      }
    } else if (!_controller.state.showOverlays) {
      _controller.showOverlayPersistently();
    }

    // Track dwell and page selection in AdDeliveryService
    AdDeliveryService.instance.onPageSelected(index);

    // Debounced early prefetch to avoid network burst spikes on rapid swipes
    _watchStory(offer: offer);
    _controller.prefetchNextPageIfNeeded(index);
    _precacheUpcoming(index);

    if (!isSwipingBack &&
        index < _controller.state.feed.length &&
        _afterSwipe == null) {
      // After the reader has actively read past the first few stories,
      // gently offer to personalize with their location.
      if (index >= 2 && !_hasPromptedLocationThisSession) {
        _locationPromptTimer?.cancel();
        _locationPromptTimer = Timer(const Duration(milliseconds: 1800), () {
          _maybeShowGentleLocationPrompt();
        });
      }
    }
  }

  final _faces = FourFacePreloader();

  /// Photos already requested ahead of time (each is fetched once).
  final Set<String> _precachedUrls = {};

  /// Starts downloading the photos of the next few story cards while the
  /// reader is on [index], so a swipe lands on a ready image rather than an
  /// empty frame that fills in later. Uses the card's own cache key
  /// ([SmartFitImage.precache]); video cards load their own player.
  void _precacheUpcoming(int index) {
    if (!mounted) return;
    final feed = _controller.state.feed;
    for (var i = index; i <= index + 3 && i < feed.length; i++) {
      if (i < 0) continue;
      // An ad ahead: its poster and, for a video, its player, so it opens
      // on a picture rather than a black page with a spinner.
      final ad = feed[i].adBanner;
      if (ad != null) {
        if (ad.imageUrl.isNotEmpty && _precachedUrls.add(ad.imageUrl)) {
          unawaited(precacheImage(
              CachedNetworkImageProvider(ad.imageUrl), context,
              onError: (_, __) {}));
        }
        if (i == index + 1 &&
            ad.isFourFace &&
            WidgetsBinding.instance.lifecycleState ==
                AppLifecycleState.resumed) {
          unawaited(_faces.preload(
              ad,
              createLocalImageConfiguration(context),
              MediaQuery.sizeOf(context) *
                  MediaQuery.devicePixelRatioOf(context)));
        }
        // Not the current page: its card opens its own player.
        if (i > index && i <= index + 2) {
          AdVideoPreloader.instance.preload(ad.videoUrl);
        }
      }
      final article = feed[i].article;
      if (article == null) continue;
      // The full story too (the feed has only a summary), so the card is
      // built with its final text and never swaps it in while on screen.
      if (i <= index + 2 && !article.isUgc && article.slug.isNotEmpty) {
        NewsArticleRepository.instance.prefetchDetail(article.slug);
      }
      final String url;
      final media = article.orderedMedia;
      if (media.length > 1) {
        if (media.first.isVideo) continue;
        url = media.first.url;
      } else if (article.isVideo) {
        continue;
      } else {
        url = (article.mediaItems.isNotEmpty &&
                article.mediaItems.first.url.isNotEmpty)
            ? article.mediaItems.first.url
            : article.imageUrl;
      }
      if (url.isEmpty || !_precachedUrls.add(url)) continue;
      unawaited(SmartFitImage.precache(context, url));
    }
    // SpotlightNewsCard warms the next JPEG only after the current one.
  }

  void _closeSpotlight() {
    SpotlightMediaCoordinator.instance.stopAll();
    AdVideoPreloader.instance.clear();
    AppTtsService.instance.stop();

    if (Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
    } else {
      Navigator.of(context).pushReplacement(
        PageRouteBuilder(
          transitionDuration: const Duration(milliseconds: 300),
          pageBuilder: (_, __, ___) => const HomeScreen(),
          transitionsBuilder: (_, anim, __, child) =>
              FadeTransition(opacity: anim, child: child),
        ),
      );
    }
  }

  Future<void> _shareArticle(NewsArticle article) async {
    HapticFeedback.selectionClick();
    await ShareService.shareNow(article);
  }

  void _prepareNextShare(int index) {
    if (!_readingVisible || _currentPage.value != index) return;
    final feed = _controller.state.feed;
    if (index + 1 >= feed.length) return;
    final next = feed[index + 1].article;
    if (next != null) unawaited(ShareService.prepareNextShare(next));
  }

  void _openArticle(NewsArticle article) {
    _controller.resetOverlayTimer();
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => NewsDetailScreen(
          article: article,
          slug: article.slug,
        ),
      ),
    );
  }

  /// Stories to offer alongside a utility card.
  ///
  /// Sourced from the feed already in memory rather than a new request: the
  /// point is to use space the poll or ad leaves empty, which is not worth a
  /// round trip. Skips the card itself and anything without a headline.
  List<NewsArticle> _trendingNear(int index) {
    final feed = _controller.state.feed;
    final picks = <NewsArticle>[];
    final seen = <String>{};
    for (var offset = 1; offset < feed.length && picks.length < 8; offset++) {
      for (final probe in [index + offset, index - offset]) {
        if (probe < 0 || probe >= feed.length || probe == index) continue;
        final article = feed[probe].article;
        if (article == null || article.title.trim().isEmpty) continue;
        if (!seen.add(article.id.isEmpty ? article.slug : article.id)) continue;
        picks.add(article);
        if (picks.length >= 8) break;
      }
    }
    return picks;
  }

  /// Lays a utility card over the space it actually needs and gives the
  /// remainder to the trending strip.
  Widget _withTrending(int index, Widget card) {
    final trending = _trendingNear(index);
    if (trending.isEmpty) return card;
    return Column(
      children: [
        Expanded(child: card),
        SpotlightTrendingStrip(
          articles: trending,
          onOpen: _openArticle,
        ),
        SizedBox(
            height:
                MediaQuery.paddingOf(context).bottom + _bottomBarHeight + 8),
      ],
    );
  }

  /// Keeps a utility card clear of the chrome that now stays on screen for
  /// it — the top bar, the local-location strip, and the bottom capsule.
  EdgeInsets _utilityCardInsets(BuildContext context,
      {bool reserveBottomChrome = true}) {
    final padding = MediaQuery.paddingOf(context);
    final state = _controller.state;
    return EdgeInsets.fromLTRB(
      16,
      padding.top +
          (state.isLocalNews ? _topBarHeight + 46 : _topBarHeight + 8),
      16,
      // When a trending strip sits below, it already owns the bottom of the
      // page. Reserving the chrome height here too double-counted it and
      // squeezed the card enough to give its FitOrScroll real scroll extent
      // — and a vertical scrollable inside a vertical pager wins the drag,
      // which is exactly how a page ends up refusing to advance.
      reserveBottomChrome ? padding.bottom + _bottomBarHeight + 12 : 8,
    );
  }

  /// Builds one page.
  ///
  /// The transition is FlipPageView's job now, so cards are built settled:
  /// no drag offset, no partial opacity, no scale. A card at rest renders
  /// pixel-exact instead of sitting on a transformed layer, which is both
  /// sharper and cheaper than re-laying it out on every frame of a swipe.
  Widget _buildItem(BuildContext context, int index) {
    return ValueListenableBuilder<int>(
      valueListenable: _currentPage,
      builder: (context, currentPage, _) => _buildItemFor(
          context, index, index == currentPage && !_ratingVisible),
    );
  }

  Widget _buildItemFor(BuildContext context, int index, bool isCurrent) {
    const dragDelta = 0.0;
    const dragProgress = 0.0;
    const matchCutProgress = 0.0;

    final state = _controller.state;
    if (index >= state.feed.length) return const SizedBox();

    final item = state.feed[index];

    Widget child;

    switch (item.type) {
      case SpotlightType.standard:
      case SpotlightType.ugc:
        if (item.article == null) return const SizedBox();
        child = SpotlightNewsCard(
          article: item.article!,
          hydrateUgc: state.isTopStories,
          discoveryLabel: state.isTopStories
              ? _controller.topStoryLabel(item.article!)
              : null,
          pageIndex: index,
          pageCount: state.feed.length,
          isCurrent: isCurrent,
          dragDelta: dragDelta,
          dragProgress: dragProgress,
          matchCutProgress: matchCutProgress,
          onTap: _controller.toggleOverlay,
          onShare: () => _shareArticle(item.article!),
          onSharePrepared: () => _prepareNextShare(index),
          onClose: _closeSpotlight,
        );
        break;

      case SpotlightType.carousel:
        if (item.article == null) return const SizedBox();
        child = SpotlightNewsCard(
            article: item.article!,
            pageIndex: index,
            pageCount: state.feed.length,
            isCurrent: isCurrent,
            dragDelta: dragDelta,
            dragProgress: dragProgress,
            matchCutProgress: matchCutProgress,
            onTap: _controller.toggleOverlay,
            onShare: () => _shareArticle(item.article!),
            onSharePrepared: () => _prepareNextShare(index),
            onClose: _closeSpotlight);
        break;

      case SpotlightType.ad:
        if (item.adBanner == null) return const SizedBox();
        child = SpotlightAdPage(
            key: ValueKey(item.id),
            ad: item.adBanner!,
            active: isCurrent,
            exposureKey: 'spotlight_${_controller.state.generation}_${item.id}',
            onClose: () =>
                _controller.removeAdExposure(item.adBanner!.exposureId));
        child = FourFaceScope(preloader: _faces, child: child);
        // Full page: the ad is immersive (chrome hidden), so it gets the whole
        // screen. Wrapping it with the trending strip squeezed the creative
        // into what was left above the strip and a 76pt spacer.
        break;

      case SpotlightType.poster:
        child = PosterCard(
          key: ValueKey('poster_${item.id}'),
          posterId: item.id,
          mediaUrl: item.mediaUrl ?? '',
          imageUrls: item.imageUrls ?? [],
          durationSeconds: 0,
          pageIndex: item.posterPageIndex,
          pageCount: item.posterPageCount,
          title: item.title ?? '',
          onClose: _advancePage,
        );
        break;

      case SpotlightType.quote:
        child = DailyGreetingWidget(
          key: ValueKey(item.id),
          imageUrl: '',
          title: item.title ?? '',
          quote: item.quoteText!,
          spotlight: true,
          insets: _utilityCardInsets(context),
        );
        break;

      case SpotlightType.infoCard:
        child = FitOrScroll(
          padding: _utilityCardInsets(context),
          child: InfoCard(
            key: ValueKey('info_${item.id}'),
            title: item.title ?? 'Did you know?',
          ),
        );
        break;

      case SpotlightType.poll:
        if (item.poll == null) return const SizedBox();
        // FitOrScroll, not Center: a poll builds one row per option, so a
        // long one overflowed the card and put the last options — and the
        // vote button — out of reach. It also keeps the scroll extent at
        // exactly zero when the poll does fit, so the swipe still belongs to
        // the pager rather than being swallowed by an inner scroll view.
        child = Container(
          color: Theme.of(context).scaffoldBackgroundColor,
          child: _withTrending(
            index,
            FitOrScroll(
              padding: _utilityCardInsets(context, reserveBottomChrome: false),
              child: PollCard(
                key: ValueKey('poll_${item.id}'),
                poll: item.poll!,
                active: !ArcFlex.enabled || isCurrent,
                onChanged: _controller.updatePoll,
                onUnavailable: () => _controller.removeUnavailablePoll(item.id),
              ),
            ),
          ),
        );
        break;

      case SpotlightType.shimmer:
        child = const SpotlightShimmerCard();
        break;
    }

    // Keep the same news card mounted through rail arrival, expiry and close.
    if (item.article != null) {
      final rail = item.adBanner;
      child = SpotlightStoryHost(
        active: isCurrent,
        ad: rail,
        exposureKey: 'spotlight_${state.generation}_ad_${rail?.exposureId}',
        onClose: () {
          if (rail != null) _controller.removeAdExposure(rail.exposureId);
        },
        content: child,
      );
    }

    return RepaintBoundary(
      key: ValueKey('spotlight-card-${item.id}-$index'),
      // Tap-to-toggle lives on the wrapper so it covers every card kind, not
      // just the story cards that happen to accept an onTap. Without it a
      // reader who swiped onto a poster, poll or ad had no way to bring the
      // chrome back, and no way out of the card. Children win the gesture
      // arena, so vote buttons and ad click-through still take their taps.
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: _controller.toggleOverlay,
        child: Transform.translate(
          offset: const Offset(0, dragDelta),
          child: child,
        ),
      ),
    );
  }

  Widget _buildLocationFallback() {
    return Container(
      color: Theme.of(context).scaffoldBackgroundColor,
      child: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 28),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  color: AppColors.primary.withValues(alpha: 0.1),
                  shape: BoxShape.circle,
                ),
                child: const Icon(Icons.my_location_rounded,
                    size: 48, color: AppColors.primary),
              ),
              const SizedBox(height: 24),
              Text(
                tr('location_fallback_title'),
                textAlign: TextAlign.center,
                style:
                    const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 12),
              Text(
                tr('location_fallback_desc'),
                textAlign: TextAlign.center,
                style:
                    const TextStyle(color: AppColors.textMuted, fontSize: 14),
              ),
              const SizedBox(height: 28),
              SizedBox(
                width: double.infinity,
                height: 50,
                child: ElevatedButton.icon(
                  icon: const Icon(Icons.location_on_rounded),
                  label: Text(tr('set_location_btn'),
                      style: const TextStyle(fontWeight: FontWeight.bold)),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.primary,
                    foregroundColor: Colors.white,
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(16)),
                  ),
                  onPressed: _openLocationSelector,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildEmptyFeedState(bool isLocal) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      color: Theme.of(context).scaffoldBackgroundColor,
      child: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 32),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  color: AppColors.primary.withValues(alpha: 0.1),
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  isLocal
                      ? Icons.location_city_rounded
                      : Icons.newspaper_rounded,
                  size: 48,
                  color: AppColors.primary,
                ),
              ),
              const SizedBox(height: 24),
              Text(
                _controller.state.errorMessage != null
                    ? tr('retry')
                    : _controller.state.isTopStories
                        ? 'No Top Stories available'
                        : isLocal
                            ? tr('no_local_stories')
                            : tr('no_stories_available'),
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.bold,
                  color: isDark ? Colors.white : Colors.black87,
                ),
              ),
              const SizedBox(height: 10),
              Text(
                _controller.state.errorMessage ??
                    (isLocal
                        ? (AppState.instance.hasValidLocation
                            ? '${AppState.instance.displayLocation} కోసం ప్రస్తుతం స్థానిక వార్తలు అందుబాటులో లేవు. వేరే జిల్లా లేదా మండలాన్ని ఎంచుకోండి.'
                            : 'స్థానిక వార్తల కోసం మీ జిల్లా లేదా మండలాన్ని ఎంచుకోండి.')
                        : 'తాజా బ్రేకింగ్ న్యూస్ మరియు అప్‌డేట్‌ల కోసం మళ్లీ చూడండి.'),
                textAlign: TextAlign.center,
                style: const TextStyle(
                  color: AppColors.textMuted,
                  fontSize: 14.5,
                  height: 1.4,
                ),
              ),
              const SizedBox(height: 28),
              if (_controller.state.isTopStories)
                TextButton.icon(
                  key: const Key('top_stories_empty_back'),
                  onPressed: () => _setTopStories(false),
                  icon: const Icon(Icons.arrow_back),
                  label: const Text('Back to Spotlight'),
                ),
              if (isLocal) ...[
                SizedBox(
                  width: double.infinity,
                  height: 50,
                  child: ElevatedButton.icon(
                    icon: const Icon(Icons.tune_rounded),
                    label: Text(tr('change_location_btn'),
                        style: const TextStyle(fontWeight: FontWeight.w700)),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.primary,
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(16)),
                      elevation: 0,
                    ),
                    onPressed: _openLocationSelector,
                  ),
                ),
                const SizedBox(height: 12),
              ],
              SizedBox(
                width: double.infinity,
                height: 50,
                child: OutlinedButton.icon(
                  icon: const Icon(Icons.refresh_rounded),
                  label: Text(tr('refresh'),
                      style: const TextStyle(fontWeight: FontWeight.w700)),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: AppColors.primary,
                    side: const BorderSide(color: AppColors.primary),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(16)),
                  ),
                  onPressed: () {
                    HapticFeedback.lightImpact();
                    _controller.refreshFeed();
                  },
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  /// Keeps the chrome alive while the reader is reaching for it.
  ///
  /// Resetting on pointer-down, not on a completed tap: every
  /// resetOverlayTimer() call below sits inside an onPressed, which cannot
  /// run when the tap is the thing being lost. IgnorePointer engages the
  /// instant showOverlays flips, while the button is still visibly fading, so
  /// a tap aimed at a control the reader can still see did nothing. This
  /// keeps the controls live for as long as they are actually being used.
  Widget _keepChromeAlive(Widget child) {
    return Listener(
      behavior: HitTestBehavior.translucent,
      onPointerDown: (_) => _controller.resetOverlayTimer(),
      child: child,
    );
  }

  /// Height of the top bar below the status bar: one 48pt row (Android's
  /// minimum touch target) plus 4pt
  /// above and below. Kept slim so it covers as little of the photo as it
  /// can while every control stays easy to hit.
  static const double _topBarHeight = 56;

  /// Height of the bottom bar above the system gesture area.
  static const double _bottomBarHeight = 52;

  Widget _buildTopOverlay(SpotlightState state) {
    return ClipRRect(
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
        child: Container(
          // Lighter than before (0.50) so the photo reads through; the blur
          // keeps the white controls legible on any image.
          color: Colors.black.withValues(alpha: 0.32),
          padding: EdgeInsets.only(
            top: MediaQuery.of(context).padding.top + 4,
            bottom: 4,
            left: 8,
            right: 8,
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              // 1. Profile Icon on Left -> Opens Profile screen
              // Keep the switch centered when possible. On narrow screens
              // reclaim the empty space after Profile before shrinking text.
              SizedBox(
                width: (MediaQuery.sizeOf(context).width - 16 - 96 - 160)
                    .clamp(48.0, 96.0),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: IconButton(
                    key: const Key('spotlight_profile_btn'),
                    padding: EdgeInsets.zero,
                    constraints:
                        const BoxConstraints.tightFor(width: 48, height: 48),
                    onPressed: () {
                      HapticFeedback.lightImpact();
                      _controller.resetOverlayTimer();
                      if (widget.embedded && widget.onOpenProfile != null) {
                        widget.onOpenProfile!();
                        return;
                      }
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (context) => Scaffold(
                            appBar: AppBar(
                              backgroundColor:
                                  Theme.of(context).scaffoldBackgroundColor,
                              elevation: 0,
                              leading: const BackButton(),
                            ),
                            body: const ProfileTab(),
                          ),
                        ),
                      );
                    },
                    icon: const Icon(Icons.person_outline_rounded,
                        color: Colors.white, size: 24),
                    tooltip: 'ప్రొఫైల్',
                  ),
                ),
              ),

              // 2. Animated Sliding Toggle Pill: [ ప్రధాన వార్తలు | స్థానికం ]
              Expanded(
                child: Center(
                  child: state.isTopStories
                      ? TextButton.icon(
                          key: const Key('top_stories_back_to_spotlight'),
                          onPressed: () => _setTopStories(false),
                          icon: const Icon(Icons.arrow_back,
                              color: Colors.white, size: 18),
                          label: const Text('Top Stories',
                              style: TextStyle(
                                  color: Colors.white,
                                  fontWeight: FontWeight.bold)),
                        )
                      : SpotlightModeToggle(
                          mainLabel: tr('tab_main'),
                          localLabel: tr('tab_local'),
                          local: state.isLocalNews,
                          onChanged: (local) {
                            _controller.resetOverlayTimer();
                            _controller.toggleMode(local);
                            if (local && !AppState.instance.hasValidLocation) {
                              // Tapping Local is explicit intent — ask
                              // right away, ignoring the automatic-prompt
                              // cooldown, and skip the later dwell prompt.
                              _hasPromptedLocationThisSession = true;
                              _locationPromptTimer?.cancel();
                              LocationPermissionCoordinator
                                  .requestCurrentLocation(
                                context,
                                reason: LocationPromptReason.localNews,
                              ).then((changed) {
                                if (changed && mounted) {
                                  _controller.updateLocation();
                                }
                              });
                            }
                          },
                        ),
                ),
              ),
              IconButton(
                key: const Key('spotlight_top_stories_btn'),
                constraints:
                    const BoxConstraints.tightFor(width: 48, height: 48),
                tooltip:
                    state.isTopStories ? 'Back to Spotlight' : 'Top Stories',
                isSelected: state.isTopStories,
                onPressed: () => _setTopStories(!state.isTopStories),
                icon:
                    const Icon(Icons.star_outline_rounded, color: Colors.white),
                selectedIcon:
                    const Icon(Icons.star_rounded, color: Colors.amber),
              ),

              // 3. Create Post Action Button (+) in Red Circle — a 36pt disc
              // inside a 48pt touch target.
              SizedBox(
                width: 48,
                height: 48,
                child: Center(
                  child: Container(
                    key: const Key('spotlight_post_btn'),
                    width: 36,
                    height: 36,
                    decoration: const BoxDecoration(
                      color: Color(0xFFFF3B30),
                      shape: BoxShape.circle,
                      boxShadow: [
                        BoxShadow(
                          color: Color(0x40FF3B30),
                          blurRadius: 6,
                          offset: Offset(0, 1),
                        ),
                      ],
                    ),
                    child: IconButton(
                      padding: EdgeInsets.zero,
                      // The whole 48pt square is the target, not just the disc.
                      constraints:
                          const BoxConstraints.tightFor(width: 48, height: 48),
                      tooltip: 'వార్తను పోస్ట్ చేయండి',
                      onPressed: () {
                        HapticFeedback.lightImpact();
                        _controller.resetOverlayTimer();
                        if (widget.embedded && widget.onOpenPost != null) {
                          widget.onOpenPost!();
                          return;
                        }
                        // Opens for guests too: the Post screen shows its own
                        // "log in to post news" page. pushSafe drops a double tap.
                        AppNavigator.pushSafe(
                          context,
                          MaterialPageRoute(
                              builder: (_) => const CreatePostScreen()),
                        );
                      },
                      icon: const Icon(Icons.add_rounded,
                          color: Colors.white, size: 24),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildLocationStrip() {
    final locationName = AppState.instance.displayLocation;

    return GestureDetector(
      onTap: () {
        _controller.resetOverlayTimer();
        _openLocationSelector();
      },
      child: ClipRRect(
        borderRadius: BorderRadius.circular(20),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            decoration: BoxDecoration(
              color: Colors.black.withValues(alpha: 0.55),
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.location_on_rounded,
                    color: AppColors.primary, size: 16),
                const SizedBox(width: 6),
                Text(
                  locationName.isNotEmpty
                      ? locationName
                      : tr('change_location'),
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(width: 4),
                const Icon(Icons.keyboard_arrow_down_rounded,
                    color: Colors.white70, size: 18),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBottomOverlay() {
    final bottomPadding = MediaQuery.paddingOf(context).bottom;
    return ClipRRect(
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
        child: Container(
          key: const Key('spotlight_bottom_bar'),
          // One 48pt row with 2pt above and below, then the system gesture
          // area (or 4pt on phones without one).
          padding: EdgeInsets.only(
            left: 10,
            right: 10,
            top: 2,
            bottom: (bottomPadding > 0 ? bottomPadding : 4) + 2,
          ),
          decoration: BoxDecoration(
            color: Colors.black.withValues(alpha: 0.32),
            border: Border(
              top: BorderSide(
                color: Colors.white.withValues(alpha: 0.15),
                width: 0.5,
              ),
            ),
          ),
          child: Row(
            mainAxisAlignment: widget.embedded
                ? MainAxisAlignment.end
                : MainAxisAlignment.spaceBetween,
            children: [
              // Embedded as Home's own tab content, there is nowhere for
              // this to "close" to — back navigation belongs to HomeScreen.
              if (!widget.embedded)
                IconButton(
                  key: const Key('spotlight_home_btn'),
                  padding: EdgeInsets.zero,
                  constraints:
                      const BoxConstraints.tightFor(width: 48, height: 48),
                  onPressed: () {
                    HapticFeedback.lightImpact();
                    _closeSpotlight();
                  },
                  icon: const Icon(Icons.arrow_back_ios_new_rounded,
                      color: Colors.white, size: 20),
                  tooltip: 'వెనుకకు',
                ),
              IconButton(
                key: const Key('spotlight_refresh_btn'),
                padding: EdgeInsets.zero,
                constraints:
                    const BoxConstraints.tightFor(width: 48, height: 48),
                onPressed: () {
                  HapticFeedback.mediumImpact();
                  _controller.resetOverlayTimer();
                  _controller.refreshFeed();
                },
                icon: const Icon(Icons.refresh_rounded,
                    color: Colors.white, size: 22),
                tooltip: 'తాజాకరించండి',
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final content = AnimatedBuilder(
      animation: _controller,
      builder: (context, _) {
        final state = _controller.state;
        final statusBarHeight = MediaQuery.paddingOf(context).top;

        return Scaffold(
          backgroundColor: Theme.of(context).scaffoldBackgroundColor,
          body: Stack(
            children: [
              // 0. Status bar band — one fixed black strip under the clock
              // and icons. It lives here, not in each card: a band baked
              // into a card showed as a black strip above the image of
              // every card sliding in during a swipe.
              Positioned(
                top: 0,
                left: 0,
                right: 0,
                height: statusBarHeight,
                child: const AnnotatedRegion<SystemUiOverlayStyle>(
                  // Light icons on the black band, in both themes.
                  value: SystemUiOverlayStyle(
                    statusBarColor: Colors.black,
                    statusBarIconBrightness: Brightness.light,
                    statusBarBrightness: Brightness.dark,
                  ),
                  child: ColoredBox(color: Colors.black),
                ),
              ),

              // 1. Swiping Feed — starts exactly below the status bar. Top
              // padding is removed for the pages so they lay out from their
              // own top edge; anything that offset itself by padding.top
              // lands in the same place on screen as before.
              Positioned.fill(
                top: statusBarHeight,
                child: MediaQuery.removePadding(
                  context: context,
                  removeTop: true,
                  child: GestureDetector(
                    onTap: _controller.toggleOverlay,
                    behavior: HitTestBehavior.opaque,
                    child: state.isLoading && state.feed.isEmpty
                        ? const SpotlightShimmerCard()
                        : state.feed.isEmpty
                            ? !state.isTopStories &&
                                    state.isLocalNews &&
                                    !AppState.instance.hasValidLocation &&
                                    state.errorMessage == null
                                ? _buildLocationFallback()
                                : _buildEmptyFeedState(
                                    !state.isTopStories && state.isLocalNews)
                            : ScrollConfiguration(
                                // Android 12+ stretch overscroll swallows the
                                // overscroll notification RefreshIndicator
                                // needs, so the pull did nothing on device
                                // while passing in tests. Drop the indicator
                                // here; the refresh spinner is the feedback.
                                behavior: const MaterialScrollBehavior()
                                    .copyWith(overscroll: false),
                                child: RefreshIndicator(
                                  // refreshFeed() is the same call the
                                  // bottom-bar button already makes.
                                  onRefresh: _controller.refreshFeed,
                                  child: NotificationListener<
                                          ScrollEndNotification>(
                                      onNotification: _onStorySettled,
                                      child: FlipPageView(
                                        arcFlex: ArcFlex.enabled,
                                        key: ValueKey(
                                            'feed_${state.isLocalNews}_${state.locationName}_${state.generation}'),
                                        controller: _pageController,
                                        itemCount: state.feed.length,
                                        onPageChanged: _handlePageChanged,
                                        itemBuilder: _buildItem,
                                      )),
                                ),
                              ),
                  ),
                ),
              ),

              if (state.isTopStories &&
                  state.feed.isNotEmpty &&
                  state.errorMessage != null)
                Positioned(
                  top: statusBarHeight + _topBarHeight + 4,
                  left: 12,
                  right: 12,
                  child: Material(
                    color: Theme.of(context).colorScheme.surface,
                    borderRadius: BorderRadius.circular(12),
                    child: ListTile(
                      dense: true,
                      title: Text(state.errorMessage!),
                      subtitle: const Text('Showing saved Top Stories'),
                      trailing: TextButton(
                        onPressed: _controller.canRefreshTopStories &&
                                !state.isFetching
                            ? _controller.refreshFeed
                            : null,
                        child: const Text('Retry'),
                      ),
                    ),
                  ),
                ),

              // Small floating 3D ad that comes and goes with active use
              // (AdPacer). Above the story's action row, under the chrome.
              // Spotlight has full-page ads already, so no bottom banner.
              Positioned.fill(
                child: PacedAdsOverlay(
                  bottomInset: MediaQuery.paddingOf(context).bottom +
                      _bottomBarHeight +
                      96,
                  showSticky: false,
                  // The 3D ad is the app-wide corner ad (main.dart).
                  showFloating: false,
                  floatingSize: 104,
                ),
              ),

              // 2-4. Chrome. Listens to overlayVisible rather than the
              // controller, so showing or hiding it repaints only these
              // bars and never rebuilds the feed underneath.
              ValueListenableBuilder<bool>(
                valueListenable: _controller.overlayVisible,
                builder: (context, showOverlays, _) => Stack(
                  children: [
                    AnimatedPositioned(
                      duration: const Duration(milliseconds: 280),
                      curve: Curves.easeOutCubic,
                      top: showOverlays ? 0 : -140,
                      left: 0,
                      right: 0,
                      child: AnimatedOpacity(
                        duration: const Duration(milliseconds: 220),
                        curve: Curves.easeOutCubic,
                        opacity: showOverlays ? 1.0 : 0.0,
                        child: IgnorePointer(
                          ignoring: !showOverlays,
                          child: _keepChromeAlive(_buildTopOverlay(state)),
                        ),
                      ),
                    ),

                    // 3. Local Location Strip (Only visible when Local mode is active and overlays shown)
                    AnimatedPositioned(
                      duration: const Duration(milliseconds: 280),
                      curve: Curves.easeOutCubic,
                      top: (showOverlays &&
                              !state.isTopStories &&
                              state.isLocalNews)
                          ? MediaQuery.of(context).padding.top +
                              _topBarHeight +
                              4
                          : -100,
                      left: 0,
                      right: 0,
                      child: Center(
                        child: AnimatedOpacity(
                          duration: const Duration(milliseconds: 220),
                          curve: Curves.easeOutCubic,
                          opacity: (showOverlays &&
                                  !state.isTopStories &&
                                  state.isLocalNews)
                              ? 1.0
                              : 0.0,
                          child: IgnorePointer(
                            ignoring: !(showOverlays &&
                                !state.isTopStories &&
                                state.isLocalNews),
                            child: _keepChromeAlive(_buildLocationStrip()),
                          ),
                        ),
                      ),
                    ),

                    // 4. Bottom Docked Control Bar Overlay (< Back on left, Refresh on right)
                    AnimatedPositioned(
                      duration: const Duration(milliseconds: 280),
                      curve: Curves.easeOutCubic,
                      bottom: showOverlays ? 0 : -140,
                      left: 0,
                      right: 0,
                      child: AnimatedOpacity(
                        duration: const Duration(milliseconds: 220),
                        curve: Curves.easeOutCubic,
                        opacity: showOverlays ? 1.0 : 0.0,
                        child: IgnorePointer(
                          ignoring: !showOverlays,
                          child: _keepChromeAlive(_buildBottomOverlay()),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );

    // Embedded as Home's own tab content, back navigation belongs to
    // HomeScreen's PopScope — a second one here would fire alongside it on
    // every back press instead of instead of it.
    if (widget.embedded) {
      return content;
    }

    final canPop = Navigator.of(context).canPop();
    return ImpressionScope(
        log: _impressions,
        child: PopScope(
          canPop: canPop,
          onPopInvokedWithResult: (didPop, _) {
            AppTtsService.instance.stop();
            if (!didPop) {
              _closeSpotlight();
            }
          },
          child: content,
        ));
  }
}

/// The animated highlight and hit regions use the same measured split.
class SpotlightModeToggle extends StatelessWidget {
  const SpotlightModeToggle({
    super.key,
    required this.mainLabel,
    required this.localLabel,
    required this.local,
    required this.onChanged,
  });

  final String mainLabel, localLabel;
  final bool local;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) {
    final style = DefaultTextStyle.of(context)
        .style
        .copyWith(fontSize: 13, fontWeight: FontWeight.bold);
    final scaler = MediaQuery.textScalerOf(context);
    final direction = Directionality.of(context);
    double measure(String label) {
      final painter = TextPainter(
        text: TextSpan(text: label, style: style),
        textDirection: direction,
        textScaler: scaler,
        maxLines: 1,
      )..layout();
      final width = painter.width;
      painter.dispose();
      return width;
    }

    final main = measure(mainLabel);
    final total = main + measure(localLabel);
    Widget tab(bool isLocal) => Semantics(
          button: true,
          selected: local == isLocal,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => onChanged(isLocal),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  isLocal ? localLabel : mainLabel,
                  maxLines: 1,
                  softWrap: false,
                  style: style.copyWith(
                      color: local == isLocal ? Colors.black : Colors.white70),
                ),
              ),
            ),
          ),
        );

    return Container(
      key: const Key('spotlight_mode_toggle'),
      width: 192,
      height: 36,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.16),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      child: LayoutBuilder(builder: (context, constraints) {
        final width = constraints.maxWidth;
        // Reserve both tabs' insets, then divide the rest by glyph width.
        final usable = (width - 40).clamp(0.0, width);
        final share = total > 0 ? main / total : .5;
        final split =
            (width / 2 + usable * (share - .5)).clamp(width * .38, width * .62);
        return Stack(fit: StackFit.expand, children: [
          AnimatedPositionedDirectional(
            duration: const Duration(milliseconds: 250),
            curve: Curves.easeOutCubic,
            start: local ? split : 0,
            width: local ? width - split : split,
            top: 0,
            bottom: 0,
            child: Container(
              key: const Key('spotlight_mode_highlight'),
              margin: const EdgeInsets.all(3),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(15),
                boxShadow: [
                  BoxShadow(
                      color: Colors.black.withValues(alpha: .25),
                      blurRadius: 4,
                      offset: const Offset(0, 2)),
                ],
              ),
            ),
          ),
          Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            SizedBox(width: split, child: tab(false)),
            Expanded(child: tab(true)),
          ]),
        ]);
      }),
    );
  }
}
