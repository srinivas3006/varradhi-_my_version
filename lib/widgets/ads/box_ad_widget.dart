import 'ad_presentation.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'ad_advertiser_details.dart';
import 'full_screen_ad_image.dart';

/// A contained creative with a compact payload-backed advertiser caption.
class BoxAdWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;
  final bool immersive;
  final VoidCallback? onUnavailable;

  const BoxAdWidget({
    super.key,
    required this.ad,
    this.placementZone = 'feed',
    this.exposureKey,
    this.immersive = false,
    this.onUnavailable,
  });

  @override
  State<BoxAdWidget> createState() => _BoxAdWidgetState();
}

class _BoxAdWidgetState extends State<BoxAdWidget> {
  bool _hasError = false;
  @override
  void didUpdateWidget(covariant BoxAdWidget oldWidget) {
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
          ? InkWell(
              onTap: widget.ad.hasDestination ? _handleTap : null,
              child: Column(children: [
                Expanded(
                    child: FullScreenAdImage(
                        imageUrl: widget.ad.imageUrl,
                        errorBuilder: (_) {
                          WidgetsBinding.instance
                              .addPostFrameCallback((_) => _failed());
                          return const SizedBox.shrink();
                        })),
                AdAdvertiserDetails(
                    ad: widget.ad, onTap: _handleTap, immersive: true),
              ]))
          : AdSurface(
              child: InkWell(
                onTap: widget.ad.hasDestination ? _handleTap : null,
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      AdArtwork(
                          imageUrl: widget.ad.imageUrl,
                          ratio: 6 / 5,
                          onError: _failed),
                      AdAdvertiserDetails(ad: widget.ad, onTap: _handleTap),
                    ]),
              ),
            ),
    );
  }
}
