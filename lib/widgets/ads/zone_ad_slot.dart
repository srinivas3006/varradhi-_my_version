import 'dart:async';
import 'package:flutter/material.dart';

import '../../core/ads/zone_ads.dart';
import '../../core/ads/ad_host_capabilities.dart';
import '../../repositories/ad_repository.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import '../../core/ads/ad_request_context.dart';
import '../../state/app_state.dart';
import 'unified_ad_widget.dart';

/// One ad for a single-slot zone (Inside Article or Article End), any format the
/// zone takes, nothing at all when the zone has no ad.
class ZoneAdSlot extends StatefulWidget {
  const ZoneAdSlot({
    super.key,
    required this.placementZone,
    this.padding = EdgeInsets.zero,
    this.exposureKey,
    this.language,
    this.category,
  });

  final String placementZone;
  final EdgeInsets padding;

  /// One impression per exposure (e.g. per article).
  final String? exposureKey;
  final String? language, category;

  @override
  State<ZoneAdSlot> createState() => _ZoneAdSlotState();
}

class _ZoneAdSlotState extends State<ZoneAdSlot> with WidgetsBindingObserver {
  AdBanner? _ad;
  int _generation = 0;
  Timer? _retry;
  DateTime _recheckAt = DateTime.fromMillisecondsSinceEpoch(0);

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        (_ad == null || !_ad!.isFresh()) &&
        !DateTime.now().isBefore(_recheckAt) &&
        (ModalRoute.of(context)?.isCurrent ?? true)) {
      _load();
    }
  }

  late String _identity;
  String get _currentIdentity =>
      '${AdRequestContext.key}|${widget.placementZone}|${widget.language}|${widget.category}|${widget.exposureKey}';

  void _contextChanged() {
    if (_identity == _currentIdentity) return;
    _identity = _currentIdentity;
    setState(() => _ad = null);
    _load();
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _identity = _currentIdentity;
    AppState.instance.addListener(_contextChanged);
    _load();
  }

  @override
  void didUpdateWidget(covariant ZoneAdSlot oldWidget) {
    super.didUpdateWidget(oldWidget);
    _contextChanged();
  }

  @override
  void dispose() {
    ++_generation;
    _retry?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    AppState.instance.removeListener(_contextChanged);
    super.dispose();
  }

  Future<void> _load({bool retry = true}) async {
    _retry?.cancel();
    final generation = ++_generation;
    _recheckAt = DateTime.now().add(const Duration(seconds: 60));
    final identity = _identity;
    final List<AdBanner> ads;
    if (widget.language == null && widget.category == null) {
      ads = await ZoneAds.load(widget.placementZone);
    } else {
      final repository = AdRepository.instance;
      final host = AdHostCapabilities.fixedZone(widget.placementZone);
      final response = await repository.decision(
          placementZone: widget.placementZone,
          host: host == AdHostCapabilities.article &&
                  !repository.hostCapabilityV1Enabled
              ? AdHostCapabilities.banner
              : host,
          slot: '${widget.placementZone}_single',
          lang: widget.language,
          category: widget.category);
      if (!mounted ||
          generation != _generation ||
          identity != _currentIdentity) {
        return;
      }
      final status = response.statusCode;
      if (response.hasErrors &&
          (status == null || status == 408 || status >= 500)) {
        _recheckAt = DateTime.now().add(const Duration(seconds: 2));
        if (retry) {
          _retry = Timer(const Duration(seconds: 1), () {
            if (mounted &&
                generation == _generation &&
                identity == _currentIdentity &&
                (ModalRoute.of(context)?.isCurrent ?? true) &&
                WidgetsBinding.instance.lifecycleState ==
                    AppLifecycleState.resumed) {
              unawaited(_load(retry: false));
            }
          });
        }
        return;
      }
      ads = response.data ?? const [];
    }
    final ad = AdManager.instance.selectAd(ads);
    if (mounted &&
        generation == _generation &&
        identity == _currentIdentity &&
        ad != null &&
        ad.isFresh()) {
      setState(() => _ad = ad);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ad = _ad;
    if (ad == null) return const SizedBox.shrink();
    return Padding(
      padding: widget.padding,
      child: UnifiedAdWidget(
        key: ValueKey('zone_ad_${widget.placementZone}_${ad.id}'),
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      ),
    );
  }
}
