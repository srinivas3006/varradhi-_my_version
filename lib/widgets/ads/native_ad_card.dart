import 'ad_presentation.dart';
import 'spotlight_artwork_card.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'video_ad_card.dart';

import 'box_ad_widget.dart';
import 'three_d_ad_widget.dart';
import 'poster_ad_widget.dart';
import 'ad_banner_widget.dart';
import 'breaking_strip_ad_widget.dart';
import 'local_listing_ad_widget.dart';
import 'bottom_sticky_ad_banner.dart';

/// Backend-driven native in-feed ad card styled identically to regular news cards.
/// Displays an ad with a "Sponsored" label, consistent typography, action buttons,
/// and automatic dwell-based viewability and click tracking via [AdManager].
class NativeAdCard extends StatefulWidget {
  final AdBanner? ad;
  final String placementZone;
  final String? exposureKey;
  final bool spotlight;
  final VoidCallback? onUnavailable;

  const NativeAdCard({
    super.key,
    this.ad,
    this.placementZone = 'feed',
    this.exposureKey,
    this.spotlight = false,
    this.onUnavailable,
  });

  @override
  State<NativeAdCard> createState() => _NativeAdCardState();
}

class _NativeAdCardState extends State<NativeAdCard> {
  (String, String)? _failed;

  void _notifyUnavailable() {
    final ad = widget.ad;
    if (ad == null ||
        widget.onUnavailable == null ||
        !(ModalRoute.of(context)?.isCurrent ?? true)) {
      return;
    }
    final key = (ad.offerKey, ad.imageUrl);
    if (_failed == key) return;
    _failed = key;
    widget.onUnavailable!();
  }

  Future<void> _handleTap() async {
    if (widget.ad == null) return;
    await AdManager.instance
        .openAd(widget.ad!, placementZone: widget.placementZone);
  }

  @override
  Widget build(BuildContext context) {
    final ad = widget.ad;

    if (ad == null) {
      return const SizedBox.shrink();
    }

    // Delegate to specialized fixed aspect ratio widgets per ad_type
    if (ad.adType.trim().toLowerCase() == 'video') {
      return VideoAdCard(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isBox) {
      return BoxAdWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isThreeD) {
      return ThreeDAdWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isPoster) {
      return PosterAdWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isBanner) {
      return AdBannerWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isBreakingStrip) {
      return BreakingStripAdWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isLocalListing) {
      return LocalListingAdWidget(
        ad: ad,
        placementZone: widget.placementZone,
        exposureKey: widget.exposureKey,
      );
    }
    if (ad.isBottomSticky) {
      return BottomStickyAdBanner(
        ad: ad,
        placementZone: widget.placementZone,
      );
    }

    return AdViewabilityDetector(
      ad: ad,
      placementZone: widget.placementZone,
      exposureKey: widget.exposureKey,
      child: widget.spotlight && ad.isNative
          ? SpotlightArtworkCard(
              ad: ad, onTap: _handleTap, onUnavailable: _notifyUnavailable)
          : AdSurface(
              radius: ad.isSponsoredCard ? 20 : 16,
              child: InkWell(
                onTap: ad.hasDestination ? _handleTap : null,
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (ad.isSponsoredCard)
                        Padding(
                            padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
                            child: Text('Sponsored',
                                style: Theme.of(context).textTheme.labelLarge)),
                      AdArtwork(
                          imageUrl: ad.imageUrl,
                          ratio: ad.isSponsoredCard ? 4 / 3 : 1200 / 628),
                      AdCardDetails(ad: ad, onTap: _handleTap),
                    ]),
              ),
            ),
    );
  }
}
