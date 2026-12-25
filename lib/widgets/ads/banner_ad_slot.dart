import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../state/app_state.dart';
import '../../services/ad_manager.dart';
import '../../repositories/ad_repository.dart';
import '../../core/ads/ad_placement.dart';
import 'ad_banner_widget.dart';

/// An anchored banner ad slot that dynamically loads real backend banner ads.
/// If no active banner ads are returned from the backend, it collapses completely
/// (no dummy/placeholder box).
class BannerAdSlot extends StatefulWidget {
  final String placementZone;
  final double maxHeight;
  final String? language, category;

  const BannerAdSlot({
    super.key,
    this.placementZone = 'feed',
    this.maxHeight = 64,
    this.language,
    this.category,
  });

  @override
  State<BannerAdSlot> createState() => _BannerAdSlotState();
}

class _BannerAdSlotState extends State<BannerAdSlot>
    with WidgetsBindingObserver {
  AdBanner? _ad;
  int _generation = 0;
  DateTime _recheckAt = DateTime.fromMillisecondsSinceEpoch(0);

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        (_ad == null || !_ad!.isFresh()) &&
        !DateTime.now().isBefore(_recheckAt) &&
        (ModalRoute.of(context)?.isCurrent ?? true)) {
      _loadBannerAd();
    }
  }

  late String _identity;
  String get _currentIdentity => [
        AppState.instance.contentLanguage,
        AppState.instance.stateName,
        AppState.instance.district,
        AppState.instance.city,
        AppState.instance.subdistrict,
        AppState.instance.village,
        AppState.instance.deviceId,
        AppState.instance.hasValidLocation,
        widget.placementZone,
        widget.language,
        widget.category,
      ].join('|');
  void _onContextChanged() {
    if (_identity == _currentIdentity) return;
    _identity = _currentIdentity;
    setState(() => _ad = null);
    _loadBannerAd();
  }

  @override
  void didUpdateWidget(covariant BannerAdSlot oldWidget) {
    super.didUpdateWidget(oldWidget);
    _onContextChanged();
  }

  @override
  void dispose() {
    ++_generation;
    WidgetsBinding.instance.removeObserver(this);
    AppState.instance.removeListener(_onContextChanged);
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _identity = _currentIdentity;
    AppState.instance.addListener(_onContextChanged);
    _loadBannerAd();
  }

  Future<void> _loadBannerAd() async {
    final generation = ++_generation;
    _recheckAt = DateTime.now().add(const Duration(seconds: 45));
    try {
      final response = await AdRepository.instance.decision(
          placementZone: AdPlacement.canonical(widget.placementZone),
          slot: '${AdPlacement.canonical(widget.placementZone)}_single',
          adType: 'banner',
          lang: widget.language,
          category: widget.category);
      final ads = response.data ?? <AdBanner>[];
      if (generation == _generation) {
        _recheckAt =
            DateTime.now().add(Duration(seconds: response.hasErrors ? 2 : 60));
      }
      if (mounted && generation == _generation && ads.isNotEmpty) {
        final selected = AdManager.instance
            .selectAd(ads.where((ad) => ad.isBanner).toList());
        if (mounted && selected != null) {
          setState(() {
            _ad = selected;
          });
        }
      }
    } catch (_) {
      // Backend unavailable or no banner ad; collapse gracefully
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_ad == null) {
      return const SizedBox.shrink();
    }
    return LayoutBuilder(
        builder: (context, constraints) => ConstrainedBox(
              // Preserve the recommended 4:1 banner plus existing surface margins.
              // maxHeight remains the minimum budget for callers with compact slots.
              constraints: BoxConstraints(
                  maxHeight: math.max(
                      widget.maxHeight, constraints.maxWidth / 4 + 16)),
              child: AdBannerWidget(
                ad: _ad!,
                placementZone: widget.placementZone,
              ),
            ));
  }
}
