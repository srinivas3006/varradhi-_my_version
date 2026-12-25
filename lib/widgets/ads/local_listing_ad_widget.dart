import 'ad_presentation.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'ad_advertiser_details.dart';
import 'spotlight_artwork_card.dart';

/// Local business listing card for local feed, search, and local tabs.
/// Displays business thumbnail, title, location context, and interactive CTA.
class LocalListingAdWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;
  final bool immersive;
  final VoidCallback? onUnavailable;

  const LocalListingAdWidget({
    super.key,
    required this.ad,
    this.placementZone = 'local',
    this.exposureKey,
    this.immersive = false,
    this.onUnavailable,
  });

  @override
  State<LocalListingAdWidget> createState() => _LocalListingAdWidgetState();
}

class _LocalListingAdWidgetState extends State<LocalListingAdWidget> {
  bool _hasError = false;
  @override
  void didUpdateWidget(covariant LocalListingAdWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.offerKey != widget.ad.offerKey ||
        oldWidget.ad.imageUrl != widget.ad.imageUrl) {
      _hasError = false;
    }
  }

  void _failed() {
    if (!mounted || _hasError) return;
    setState(() => _hasError = true);
    widget.onUnavailable?.call();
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
      child: widget.immersive
          ? SpotlightArtworkCard(
              ad: widget.ad,
              local: true,
              onTap: _handleTap,
              onUnavailable: _failed)
          : AdSurface(
              child: InkWell(
                onTap: widget.ad.hasDestination ? _handleTap : null,
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      AdArtwork(
                          imageUrl: widget.ad.imageUrl,
                          ratio: 3 / 2,
                          onError: _failed,
                          disclosure: 'Sponsored local'),
                      AdAdvertiserDetails(
                          ad: widget.ad, onTap: _handleTap, local: true),
                    ]),
              ),
            ),
    );
  }
}
