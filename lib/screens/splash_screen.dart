import '../core/ads/ad_presentation_ownership.dart';
import '../widgets/ads/cube_ad_surface.dart';
import '../widgets/ads/four_face_ad_surface.dart';
import '../widgets/ads/ad_badge.dart';
import 'dart:async';
import '../core/ads/ad_host_capabilities.dart';
import 'package:flutter/material.dart';
import '../theme/app_theme.dart';
import 'home_screen.dart';
import '../services/news_connection.dart';

import 'package:flutter/services.dart';
import '../services/ad_manager.dart';
import '../models/ad_banner.dart';
import '../widgets/ads/ad_viewability_detector.dart';

import '../widgets/ads/full_screen_ad_image.dart';
import '../widgets/ads/video_ad_card.dart';
import 'package:cached_network_image/cached_network_image.dart';

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});

  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  bool _starting = false;
  bool _navigated = false;
  late final Animation<double> _fadeAnimation;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 500),
    );

    // Clean, elegant fade-in without awkward size expansion jumps
    _fadeAnimation = Tween<double>(begin: 0.0, end: 1.0).animate(
      CurvedAnimation(
        parent: _controller,
        curve: Curves.easeOutCubic,
      ),
    );

    unawaited(NewsConnection.start());
    _bootstrapApp();
  }

  Future<void> _bootstrapApp() async {
    if (_starting || _navigated) {
      return;
    }
    _starting = true;
    await _controller.forward();
    if (!mounted) return;
    try {
      if (NewsConnection.online.value != false) {
        await _trySplashAd();
      }
    } catch (_) {
      // An unavailable ad must never prevent entry to Home.
    }
    if (!mounted || _navigated) return;
    _openHome();
  }

  Future<void> _trySplashAd() async {
    final ads = await AdManager.instance
        .getAdsForZone('splash')
        .timeout(const Duration(seconds: 3), onTimeout: () => <AdBanner>[]);
    if (!mounted || NewsConnection.online.value == false) return;
    // The startup host accepts only its existing immersive formats; each keeps
    // its declared renderer. Capability v1 is separately gated by the repository.
    final ad = AdManager.instance.selectAd(ads
        .where((ad) => const {
              'full_screen',
              'interstitial',
              'video',
              'poster',
              'three_d'
            }.contains(ad.adType))
        .toList());
    if (ad != null && mounted && !_navigated) {
      await _showSplashAd(ad);
    }
  }

  void _openHome() {
    _navigated = true;

    // Home is the root hub; it opens the Main News Spotlight feed on top
    // straight away, so back from Spotlight lands on Home. A pending
    // notification skips that and opens its own target instead.
    Navigator.of(context).pushReplacement(
      PageRouteBuilder(
        transitionDuration: const Duration(milliseconds: 300),
        pageBuilder: (_, __, ___) =>
            const HomeScreen(openSpotlightOnStart: true),
        transitionsBuilder: (_, anim, __, child) =>
            FadeTransition(opacity: anim, child: child),
      ),
    );
  }

  Future<void> _showSplashAd(AdBanner ad) async {
    // The poster in the cache the full-screen image reads from. The
    // impression is not sent here: the ad's viewability detector sends it
    // once the creative is on screen (handover: never on API response).
    if (ad.imageUrl.isNotEmpty && mounted) {
      unawaited(precacheImage(CachedNetworkImageProvider(ad.imageUrl), context,
          onError: (_, __) {}));
    }

    await showGeneralDialog<void>(
      context: context,
      barrierDismissible: false,
      transitionDuration: const Duration(milliseconds: 500),
      pageBuilder: (dialogContext, animation, secondaryAnimation) =>
          FadeTransition(
        opacity: animation,
        child: SplashAdOverlay(
          ad: ad,
          onTap: () async {
            final opened =
                await AdManager.instance.openAd(ad, placementZone: 'splash');
            if (opened && dialogContext.mounted) {
              Navigator.of(dialogContext).pop();
            }
          },
          onSkip: () {
            AdManager.instance.recordSkip(ad, placementZone: 'splash');
            Navigator.of(dialogContext).pop();
          },
          // Ran its full duration: a completed view, not a skip, so it is
          // not recorded as one.
          onComplete: () => Navigator.of(dialogContext).pop(),
          // Nothing renderable — never counted as a view.
          onFailed: () => Navigator.of(dialogContext).pop(),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.white,
      body: Center(
        child: FadeTransition(
          opacity: _fadeAnimation,
          child: Container(
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(28),
              boxShadow: [
                BoxShadow(
                  color: AppColors.primary.withValues(alpha: 0.16),
                  blurRadius: 36,
                  spreadRadius: 2,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(28),
              child: Image.asset(
                'assets/images/logo.png',
                width: 150,
                height: 150,
                fit: BoxFit.contain,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Timing contract for the splash advertisement.
///
/// The ad holds the launch for at most [maxDurationSeconds], and the skip
/// control unlocks at the halfway mark — 15s of a full 30s run.
///
/// Skip is derived from the duration rather than fixed so a shorter creative
/// does not make the reader wait a disproportionate share of it, and it is
/// rounded up and floored at one second so the control is never already live
/// on the first frame.
@immutable
class SplashAdTiming {
  const SplashAdTiming._(this.durationSeconds, this.skipAfterSeconds);

  /// Used when the backend sends no duration.
  static const int defaultDurationSeconds = 30;

  /// Hard ceiling, however large a duration the backend sends.
  static const int maxDurationSeconds = 30;

  factory SplashAdTiming.forConfiguredSeconds(int configured) {
    final duration = configured <= 0
        ? defaultDurationSeconds
        : (configured > maxDurationSeconds ? maxDurationSeconds : configured);
    final half = (duration + 1) ~/ 2;
    return SplashAdTiming._(duration, half < 1 ? 1 : half);
  }

  /// How long the ad stays up before closing itself.
  final int durationSeconds;

  /// When the skip control becomes usable.
  final int skipAfterSeconds;
}

/// The app-open advertisement.
///
/// Two rules this screen must never break, because a reader trapped behind
/// an ad at launch is a reader who uninstalls: the skip control becomes
/// usable on a fixed short timer regardless of how long the creative runs,
/// and a creative that cannot render at all closes itself instead of
/// leaving a black screen.
class SplashAdOverlay extends StatefulWidget {
  final AdBanner ad;
  final VoidCallback onTap;
  final VoidCallback onSkip;

  /// The ad ran its course on its own clock — not a reader-initiated skip.
  final VoidCallback onComplete;

  /// The creative could not be rendered at all (no video, no poster).
  final VoidCallback onFailed;

  const SplashAdOverlay({
    super.key,
    required this.ad,
    required this.onTap,
    required this.onSkip,
    required this.onComplete,
    required this.onFailed,
  });

  @override
  State<SplashAdOverlay> createState() => _SplashAdOverlayState();
}

class _SplashAdOverlayState extends State<SplashAdOverlay>
    with WidgetsBindingObserver {
  Timer? _clock;
  int _elapsed = 0;
  bool _closed = false;

  late final SplashAdTiming _timing =
      SplashAdTiming.forConfiguredSeconds(widget.ad.durationSeconds);

  int get _durationSeconds => _timing.durationSeconds;
  int get _skipAfterSeconds => _timing.skipAfterSeconds;

  bool get _canSkip => _elapsed >= _skipAfterSeconds;

  int get _secondsUntilSkippable {
    final remaining = _skipAfterSeconds - _elapsed;
    return remaining > 0 ? remaining : 0;
  }

  @override
  void initState() {
    super.initState();

    WidgetsBinding.instance.addObserver(this);
    _startClock();
  }

  void _startClock() {
    _clock?.cancel();
    if (_closed) return;
    _clock = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (!mounted) {
        timer.cancel();
        return;
      }
      setState(() => _elapsed++);
      // The ad closes itself when its time is up, so the reader is never
      // left waiting for something to happen.
      if (_elapsed >= _durationSeconds) {
        timer.cancel();
        _close(widget.onComplete);
      }
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _clock?.cancel();
    if (state == AppLifecycleState.resumed) _startClock();
  }

  /// Dismisses once. The clock, a tap and a failed creative can all race to
  /// close the ad; firing two of them would pop the screen underneath.
  void _close(VoidCallback action) {
    if (_closed || !mounted) {
      return;
    }
    _closed = true;
    action();
  }

  /// Nothing renderable is left, so get out of the reader's way rather than
  /// holding the launch behind a black screen.
  ///
  /// Deferred to after the frame: this can be reached synchronously from
  /// [initState] when the video URL does not resolve, and popping a route
  /// mid-build throws.
  @override
  void dispose() {
    _clock?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      AdHostCapabilities.splash.accepts(widget.ad)
          ? AdImmersiveScope(active: true, child: _buildOverlay(context))
          : const SizedBox.shrink();

  Widget _buildOverlay(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(
        fit: StackFit.expand,
        children: [
          // Full-screen Ad Creative (edge-to-edge, no padding)
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {
              HapticFeedback.selectionClick();
              if (widget.ad.destinationUrl.isNotEmpty) widget.onTap();
            },
            child: AdViewabilityDetector(
              ad: widget.ad,
              onUnavailable: () => _close(widget.onFailed),
              placementZone: 'splash',
              exposureKey: 'splash_${widget.ad.id}',
              child: _buildMedia(),
            ),
          ),

          // Sponsored Badge (top-left, safe area aware)
          Positioned(
            top: MediaQuery.paddingOf(context).top + 16,
            left: 16,
            child: const AdBadge(label: 'Advertisement'),
          ),

          // Bottom gradient with title
          if (widget.ad.title.isNotEmpty &&
              widget.ad.adType.toLowerCase() != 'video')
            Positioned(
              bottom: 0,
              left: 0,
              right: 0,
              child: IgnorePointer(
                child: Container(
                  padding: EdgeInsets.fromLTRB(
                    20,
                    60,
                    20,
                    MediaQuery.paddingOf(context).bottom + 24,
                  ),
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.bottomCenter,
                      end: Alignment.topCenter,
                      colors: [
                        Colors.black.withValues(alpha: 0.7),
                        Colors.transparent,
                      ],
                    ),
                  ),
                  child: Text(
                    widget.ad.title,
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 20,
                      fontWeight: FontWeight.bold,
                      shadows: [
                        Shadow(
                          blurRadius: 8,
                          color: Colors.black54,
                        ),
                      ],
                    ),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ),
            ),

          // Skip Ad Button (top-right, safe area aware, with countdown)
          Positioned(
            top: MediaQuery.paddingOf(context).top + 16,
            right: 16,
            child: GestureDetector(
              onTap: _canSkip
                  ? () {
                      HapticFeedback.lightImpact();
                      _close(widget.onSkip);
                    }
                  : null,
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 300),
                padding:
                    const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                decoration: BoxDecoration(
                  color: _canSkip
                      ? Colors.white.withValues(alpha: 0.25)
                      : Colors.black.withValues(alpha: 0.5),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: _canSkip ? Colors.white38 : Colors.white24,
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      _canSkip
                          ? 'Skip Ad'
                          : 'Skip Ad in $_secondsUntilSkippable',
                      style: TextStyle(
                        color: _canSkip
                            ? Colors.white
                            : Colors.white.withValues(alpha: 0.7),
                        fontSize: 13,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    if (_canSkip) ...[
                      const SizedBox(width: 4),
                      const Icon(Icons.skip_next_rounded,
                          color: Colors.white, size: 18),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMedia() {
    if (widget.ad.isFourFace) {
      return FourFaceAdSurface(
          ad: widget.ad,
          immersive: true,
          onFailed: () => _close(widget.onFailed),
          onTap: widget.ad.hasDestination ? widget.onTap : null);
    }
    if (widget.ad.isThreeD) {
      return CubeAdSurface(
          imageUrl: widget.ad.imageUrl,
          immersive: true,
          onFailed: () => _close(widget.onFailed),
          onTap: widget.ad.hasDestination ? widget.onTap : null);
    }
    if (widget.ad.adType.toLowerCase() == 'video') {
      return VideoAdCard(
          ad: widget.ad,
          placementZone: 'splash',
          fullScreen: true,
          showDisclosure: false,
          onFailed: () {
            if (widget.ad.imageUrl.isEmpty) _close(widget.onFailed);
          },
          onCompleted: () => _close(widget.onComplete));
    }

    // Image ad — fills the phone screen when made in (or near) the phone's
    // ratio; a very different creative is shown whole over a blurred copy,
    // so nothing important is cropped (FullScreenAdImage).
    if (widget.ad.imageUrl.isNotEmpty) {
      return FullScreenAdImage(
        imageUrl: widget.ad.imageUrl,
        errorBuilder: (_) {
          // The only creative failed to decode; close rather than show a
          // placeholder icon the reader has to sit through.
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) _close(widget.onFailed);
          });
          return const SizedBox.shrink();
        },
      );
    }

    // No media at all — nothing to advertise, so do not hold the launch.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _close(widget.onFailed);
    });
    return const SizedBox.shrink();
  }
}
