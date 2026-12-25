import 'ad_offer_gate.dart';
import '../../core/ads/ad_presentation_ownership.dart';
import 'package:flutter/material.dart';

import '../../core/ads/ad_placement.dart';
import '../../core/ads/ad_host_capabilities.dart';
import '../../core/ads/ad_type_resolver.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'unified_ad_widget.dart';
import 'video_ad_card.dart';

/// Keep server-selected boundaries. Only video ads consume a swipe.
class VideoFeedLayout {
  final pages = <Object>[];
  final banners = <int, AdBanner>{};

  VideoFeedLayout(Iterable<FeedPresentationItem<Object>> items) {
    for (final item in items) {
      if (!item.isAd) {
        pages.add(item.content!);
      } else if (item.ad!.isBanner) {
        banners[pages.length - 1] = item.ad!;
      } else {
        pages.add(item.ad!);
      }
    }
  }
}

/// Keep the player mounted when a decision arrives, expires or is dismissed.
class VideoFeedContent extends StatefulWidget {
  const VideoFeedContent(
      {super.key,
      required this.banner,
      required this.active,
      required this.child,
      required this.exposureKey});
  final AdBanner? banner;
  final bool active;
  final Widget child;
  final String exposureKey;
  @override
  State<VideoFeedContent> createState() => _VideoFeedContentState();
}

class _VideoFeedContentState extends State<VideoFeedContent> {
  String? _closed;
  @override
  Widget build(BuildContext context) {
    final ad = widget.banner;
    return Stack(fit: StackFit.expand, children: [
      widget.child,
      if (ad != null &&
          ad.isBanner &&
          ad.offerKey != _closed &&
          AdHostCapabilities.reels.accepts(ad))
        SafeArea(
            bottom: false,
            child: Align(
              alignment: Alignment.topCenter,
              child: AdOfferGate(
                key: ValueKey(ad.offerKey),
                ad: ad,
                active: widget.active,
                onUnavailable: () => setState(() => _closed = ad.offerKey),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4),
                  child: Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        // Reserve equal space for Back and Close.
                        const SizedBox(width: 52),
                        Flexible(
                            child: ConstrainedBox(
                          constraints: BoxConstraints(
                              maxWidth: 360,
                              maxHeight:
                                  (MediaQuery.sizeOf(context).height * .17)
                                      .clamp(72.0, 136.0)),
                          child: UnifiedAdWidget(
                            ad: ad,
                            active: widget.active,
                            placementZone: AdPlacement.videoFeed,
                            exposureKey: '${widget.exposureKey}_${ad.offerKey}',
                          ),
                        )),
                        SizedBox(
                            width: 52,
                            child: IconButton(
                              key: const Key('video_feed_banner_close'),
                              tooltip: MaterialLocalizations.of(context)
                                  .closeButtonTooltip,
                              style: IconButton.styleFrom(
                                  backgroundColor: Colors.black54),
                              icon: const Icon(Icons.close,
                                  size: 20, color: Colors.white),
                              onPressed: () =>
                                  setState(() => _closed = ad.offerKey),
                            )),
                      ]),
                ),
              ),
            )),
    ]);
  }
}

/// Only a video creative occupies a full page and supports skipping.
class VideoFeedAdPage extends StatelessWidget {
  const VideoFeedAdPage({
    super.key,
    required this.ad,
    required this.active,
    required this.onSkip,
    this.exposureKey,
  });

  final AdBanner ad;
  final bool active;
  final VoidCallback onSkip;
  final String? exposureKey;

  /// A video ad of a type meant to take a whole page. Other types keep their
  /// own layout (ad_type decides, not a video_url alone).
  bool get _fullScreenVideo =>
      ad.videoUrl.trim().isNotEmpty &&
      AdTypeResolver.resolve(ad) == AdPresentationType.videoCard;

  void _skip() {
    if (ad.isVideo) {
      AdManager.instance.recordSkip(ad, placementZone: AdPlacement.videoFeed);
    }
    onSkip();
  }

  @override
  Widget build(BuildContext context) => !_fullScreenVideo ||
          !AdHostCapabilities.reels.accepts(ad)
      ? const SizedBox.shrink()
      : AdOfferGate(
          ad: ad,
          active: active,
          onUnavailable: onSkip,
          child: AdImmersiveScope(active: active, child: _buildHost(context)));

  Widget _buildHost(BuildContext context) {
    return ColoredBox(
      key: Key('video_feed_ad_${ad.id}'),
      color: Colors.black,
      child: Stack(
        fit: StackFit.expand,
        children: [
          AdActivityScope(
            active: active,
            child: VideoAdCard(
              ad: ad,
              placementZone: AdPlacement.videoFeed,
              exposureKey: exposureKey,
              fullScreen: true,
            ),
          ),
          // Top right, as on the Spotlight ad: the bottom of the page holds
          // the ad's title and call to action.
          Positioned(
            right: 12,
            top: MediaQuery.paddingOf(context).top + 12,
            child: TextButton.icon(
              key: const Key('video_feed_ad_skip'),
              onPressed: _skip,
              style: TextButton.styleFrom(
                backgroundColor: Colors.black54,
                foregroundColor: Colors.white,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(18)),
              ),
              icon: const Icon(Icons.skip_next_rounded, size: 18),
              label: const Text('Skip'),
            ),
          ),
        ],
      ),
    );
  }
}
