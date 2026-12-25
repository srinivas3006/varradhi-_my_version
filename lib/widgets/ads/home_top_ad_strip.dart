import 'ad_presentation.dart';
import 'package:flutter/material.dart';

import '../../core/ads/ad_placement.dart';
import '../../core/ads/ad_host_capabilities.dart';
import '../../core/ads/ad_type_resolver.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'breaking_strip_ad_widget.dart';

/// The `home_top` ad: one thin strip above the Home news list, in the space
/// the breaking strip uses. A breaking_strip creative uses its own widget; a
/// banner uses its decoded source ratio at the available width. The close button hides it
/// for this Home load and sends a `dismiss` event.
class HomeTopAdStrip extends StatelessWidget {
  const HomeTopAdStrip({super.key, required this.ad, required this.onClose});

  static const height = 48.0;

  final AdBanner ad;
  final VoidCallback onClose;

  void _close() {
    AdManager.instance.recordDismiss(ad, placementZone: AdPlacement.homeTop);
    onClose();
  }

  @override
  Widget build(BuildContext context) {
    if (!AdHostCapabilities.homeTop.accepts(ad)) return const SizedBox.shrink();
    final strip = AdTypeResolver.resolve(ad) == AdPresentationType.breakingStrip
        ? BreakingStripAdWidget(
            ad: ad,
            placementZone: AdPlacement.homeTop,
            exposureKey: 'home_top_${ad.id}',
          )
        : _BannerStrip(ad: ad);
    return ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 48),
        child: SizedBox(
          key: const Key('home_top_ad'),
          child: Stack(
            children: [
              strip,
              Positioned(
                right: 0,
                top: 0,
                bottom: 0,
                child: IconButton(
                  key: const Key('home_top_ad_close'),
                  tooltip: MaterialLocalizations.of(context).closeButtonTooltip,
                  constraints:
                      const BoxConstraints(minWidth: 48, minHeight: 48),
                  onPressed: _close,
                  icon: Container(
                    padding: const EdgeInsets.all(3),
                    decoration: const BoxDecoration(
                      color: Colors.black45,
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.close_rounded,
                        size: 14, color: Colors.white),
                  ),
                ),
              ),
            ],
          ),
        ));
  }
}

class _BannerStrip extends StatelessWidget {
  const _BannerStrip({required this.ad});

  final AdBanner ad;

  bool get _clickable => ad.hasDestination;

  Future<void> _open() async {
    await AdManager.instance.openAd(ad, placementZone: AdPlacement.homeTop);
  }

  @override
  Widget build(BuildContext context) {
    return AdViewabilityDetector(
      ad: ad,
      placementZone: AdPlacement.homeTop,
      exposureKey: 'home_top_${ad.id}',
      child: Material(
        color: const Color(0xFFF0F0F0),
        child: InkWell(
          onTap: _clickable ? _open : null,
          child: AdArtwork(imageUrl: ad.imageUrl, ratio: 4, closeOnRight: true),
        ),
      ),
    );
  }
}
