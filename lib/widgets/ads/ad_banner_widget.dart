import 'ad_presentation.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';

/// Banner Ad Widget (Aspect ratio: 16:5, height ~90-120dp)
/// Renders a banner ad in feed or banner sections with fixed aspect ratio,
/// BoxFit.cover, Sponsored pill, and error fallback.
class AdBannerWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;

  const AdBannerWidget({
    super.key,
    required this.ad,
    this.placementZone = 'banner',
    this.exposureKey,
  });

  @override
  State<AdBannerWidget> createState() => _AdBannerWidgetState();
}

class _AdBannerWidgetState extends State<AdBannerWidget> {
  bool _hasError = false;

  @override
  void didUpdateWidget(covariant AdBannerWidget oldWidget) {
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
        margin: const EdgeInsets.symmetric(vertical: 8),
        child: InkWell(
          onTap: widget.ad.hasDestination ? _handleTap : null,
          child: AdArtwork(
              imageUrl: widget.ad.imageUrl,
              ratio: 4,
              onError: () {
                if (mounted && !_hasError) setState(() => _hasError = true);
              }),
        ),
      ),
    );
  }
}
