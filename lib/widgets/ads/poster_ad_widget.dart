import 'ad_presentation.dart';
import 'ad_adaptive_artwork.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';

/// Poster creative sized from its decoded source dimensions.
/// Ideal for festival, event, and business poster advertisements.
class PosterAdWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;

  const PosterAdWidget({
    super.key,
    required this.ad,
    this.placementZone = 'feed',
    this.exposureKey,
  });

  @override
  State<PosterAdWidget> createState() => _PosterAdWidgetState();
}

class _PosterAdWidgetState extends State<PosterAdWidget> {
  bool _hasError = false;

  @override
  void didUpdateWidget(covariant PosterAdWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.offerKey != widget.ad.offerKey ||
        oldWidget.ad.imageUrl != widget.ad.imageUrl) {
      _hasError = false;
    }
  }

  Future<void> _handleTap() async {
    await AdManager.instance
        .openAd(widget.ad, placementZone: widget.placementZone);
  }

  @override
  Widget build(BuildContext context) {
    if (_hasError) return const SizedBox.shrink();

    return AdViewabilityDetector(
      ad: widget.ad,
      placementZone: widget.placementZone,
      exposureKey: widget.exposureKey,
      child: AdSurface(
        child: InkWell(
          onTap: widget.ad.hasDestination ? _handleTap : null,
          child: AdAdaptiveArtwork(
              imageUrl: widget.ad.imageUrl,
              onError: () {
                if (mounted && !_hasError) setState(() => _hasError = true);
              }),
        ),
      ),
    );
  }
}
