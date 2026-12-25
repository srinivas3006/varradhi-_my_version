import 'dart:async';
import 'package:flutter/material.dart';
import '../../core/ads/ad_request_context.dart';
import '../../core/ads/ad_host_capabilities.dart';
import '../../core/ads/ad_presentation_ownership.dart';
import '../../models/ad_banner.dart';
import '../../repositories/ad_repository.dart';
import '../../state/app_state.dart';
import 'bottom_sticky_ad_banner.dart';

/// A fresh, server-approved Home offer. Never reuses the general feed pool.
class HomeBottomStickyAd extends StatefulWidget {
  const HomeBottomStickyAd({super.key, this.repository});
  final AdRepository? repository;

  @override
  State<HomeBottomStickyAd> createState() => _HomeBottomStickyAdState();
}

class _HomeBottomStickyAdState extends State<HomeBottomStickyAd>
    with WidgetsBindingObserver {
  AdBanner? _ad;
  String? _context;
  int _generation = 0;
  Timer? _expiry;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    AppState.instance.addListener(_preferencesChanged);
    unawaited(_load());
  }

  void _preferencesChanged() {
    if (_context != AdRequestContext.key) unawaited(_load());
  }

  @override
  void didChangeMetrics() {
    if (mounted) setState(() {});
  }

  Future<void> _load() async {
    final generation = ++_generation;
    final context = _context = AdRequestContext.key;
    _expiry?.cancel();
    if (mounted) setState(() => _ad = null);
    final response =
        await (widget.repository ?? AdRepository.instance).decision(
      placementZone: 'feed',
      host: AdHostCapabilities.sticky,
      slot: 'home_bottom_sticky',
      scope: 'main',
      adType: 'bottom_sticky',
    );
    if (!mounted ||
        generation != _generation ||
        context != AdRequestContext.key) {
      return;
    }
    final offers = response.data ?? <AdBanner>[];
    final offer =
        offers.where((ad) => ad.isBottomSticky && ad.isFresh()).firstOrNull;
    if (offer == null) return;
    setState(() => _ad = offer);
    _expiry = Timer(offer.exposureExpiresAt!.difference(DateTime.now()), () {
      if (mounted) setState(() => _ad = null);
    });
  }

  @override
  void dispose() {
    ++_generation;
    WidgetsBinding.instance.removeObserver(this);
    _expiry?.cancel();
    AppState.instance.removeListener(_preferencesChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
        animation: AdPresentationOwnership.instance,
        builder: (context, _) {
          if (AdPresentationOwnership.instance.blocksAnchored ||
              View.of(context).viewInsets.bottom > 0 ||
              !(ModalRoute.of(context)?.isCurrent ?? true) ||
              MediaQuery.viewInsetsOf(context).bottom > 0) {
            return const SizedBox.shrink();
          }
          return _buildAd();
        });
  }

  Widget _buildAd() {
    final ad = _ad;
    if (ad == null) return const SizedBox.shrink();
    return BottomStickyAdBanner(
      key: ValueKey(ad.exposureId),
      ad: ad,
      placementZone: 'feed',
      exposureKey: 'home_sticky_${ad.exposureId}',
      onDismiss: () {
        _expiry?.cancel();
        setState(() => _ad = null);
      },
    );
  }
}
