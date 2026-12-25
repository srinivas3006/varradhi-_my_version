import 'dart:async';
import 'package:flutter/material.dart';
import 'package:visibility_detector/visibility_detector.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import '../../state/app_state.dart';
import '../../core/ads/ad_exposure_tracker.dart';
import '../../core/ads/ad_placement.dart';
import '../../core/widgets/arc_flex.dart';
import 'ad_creative_image.dart';

class AdActivityScope extends InheritedWidget {
  final bool active;
  const AdActivityScope(
      {super.key, required this.active, required super.child});
  static bool isActive(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AdActivityScope>()?.active ??
      true;
  @override
  bool updateShouldNotify(AdActivityScope oldWidget) =>
      active != oldWidget.active;
}

class AdViewabilityDetector extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;
  final Widget child;
  final bool active;
  final double minVisibilityFraction;
  final Duration impressionDwell;
  final Duration viewabilityDwell;
  final VoidCallback? onUnavailable;
  const AdViewabilityDetector(
      {super.key,
      required this.ad,
      this.placementZone = 'feed',
      this.exposureKey,
      required this.child,
      this.active = true,
      this.minVisibilityFraction = .5,
      this.impressionDwell = Duration.zero,
      this.viewabilityDwell = const Duration(seconds: 1),
      this.onUnavailable});
  @override
  State<AdViewabilityDetector> createState() => _AdViewabilityDetectorState();
}

class _AdViewabilityDetectorState extends State<AdViewabilityDetector>
    with WidgetsBindingObserver {
  Timer? _impressionTimer, _viewTimer, _expiryTimer;
  bool _painted = false, _impression = false, _viewed = false;
  bool _scopeActive = true, _foreground = true, _routeVisible = true;
  double _fraction = 0, _minimumFraction = 1;
  final _creativeFractions = <Object, double>{};
  DateTime? _since;
  bool _unavailableNotified = false;
  bool get _valid => AdExposureTracker.instance
      .valid(widget.ad, AdPlacement.canonical(widget.placementZone));
  bool get _eligible =>
      mounted &&
      _valid &&
      widget.active &&
      _scopeActive &&
      _foreground &&
      _routeVisible &&
      _painted &&
      _fraction >= widget.minVisibilityFraction.clamp(.5, 1.0);
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    AppState.instance.addListener(_contextChanged);
    AdExposureTracker.instance.addListener(_contextChanged);
    _foreground = WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    _scheduleExpiry();
  }

  void _scheduleExpiry() {
    _expiryTimer?.cancel();
    final until =
        widget.ad.exposureExpiresAt?.subtract(const Duration(seconds: 5));
    if (until != null) {
      _expiryTimer = Timer(until.difference(DateTime.now()), _contextChanged);
    }
  }

  void _contextChanged() {
    if (!mounted) {
      return;
    }
    _sync();
    setState(() {});
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _scopeActive =
        AdActivityScope.isActive(context) && ArcPageVisibility.flatOf(context);
    _routeVisible = ModalRoute.of(context)?.isCurrent ?? true;
    _sync();
  }

  @override
  void didUpdateWidget(covariant AdViewabilityDetector oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.exposureId != widget.ad.exposureId) {
      _cancelQualification();
      _painted = false;
      _impression = false;
      _viewed = false;
      _fraction = 0;
      _creativeFractions.clear();
      _unavailableNotified = false;
      _scheduleExpiry();
    }
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _sync();
  }

  void _cancelQualification() {
    _impressionTimer?.cancel();
    _viewTimer?.cancel();
    _impressionTimer = null;
    _viewTimer = null;
    _since = null;
    _minimumFraction = 1;
  }

  void _sync() {
    if (!_eligible) {
      _cancelQualification();
      return;
    }
    _since ??= DateTime.now();
    if (_fraction < _minimumFraction) _minimumFraction = _fraction;
    if (!_impression && _impressionTimer == null) {
      _impressionTimer = Timer(Duration.zero, () {
        if (!_eligible) {
          return;
        }
        _impression = true;
        AdManager.instance
            .recordImpression(widget.ad, placementZone: widget.placementZone);
      });
    }
    final required = widget.ad.adType.toLowerCase() == 'video'
        ? const Duration(seconds: 2)
        : const Duration(seconds: 1);
    final dwell =
        widget.viewabilityDwell > required ? widget.viewabilityDwell : required;
    if (!_viewed && _viewTimer == null) {
      _viewTimer = Timer(dwell, () {
        if (!_eligible || _since == null) {
          return;
        }
        _viewed = true;
        AdManager.instance.recordViewability(widget.ad,
            placementZone: widget.placementZone,
            visibleFraction: _minimumFraction,
            visibleDurationMs: dwell.inMilliseconds);
      });
    }
  }

  void _paintedCreative() {
    if (!mounted || !_valid) {
      return;
    }
    _painted = true;
    _sync();
  }

  @override
  void dispose() {
    _cancelQualification();
    _expiryTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    AppState.instance.removeListener(_contextChanged);
    AdExposureTracker.instance.removeListener(_contextChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!_valid) {
      if (!_unavailableNotified &&
          widget.active &&
          _scopeActive &&
          _routeVisible) {
        _unavailableNotified = true;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) widget.onUnavailable?.call();
        });
      }
      return const SizedBox.shrink();
    }
    return VisibilityDetector(
      key: ValueKey(
          'ad_offer_${widget.ad.exposureId}_${identityHashCode(this)}'),
      onVisibilityChanged: (info) {
        if (info.visibleFraction == 0) _fraction = 0;
        _sync();
      },
      child: KeyedSubtree(
          key: ValueKey(widget.ad.exposureId),
          child: AdRenderSignal(
              onPaint: _paintedCreative,
              onVisibility: (key, fraction) {
                if (!mounted) return;
                _creativeFractions[key] = fraction;
                _fraction = _creativeFractions.values.fold<double>(
                    0, (largest, value) => value > largest ? value : largest);
                _sync();
              },
              child: widget.child)),
    );
  }
}
