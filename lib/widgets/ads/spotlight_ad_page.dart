import 'ad_offer_gate.dart';
import '../../core/ads/ad_presentation_ownership.dart';
import '../../core/ads/ad_host_capabilities.dart';
import 'package:flutter/material.dart';

import '../../core/ads/ad_type_resolver.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';
import 'sponsored_spotlight_ad_card.dart';
import 'unified_ad_widget.dart';
import 'ad_presentation_resolver.dart';
import 'immersive_ad_page.dart';
import 'box_ad_widget.dart';
import 'local_listing_ad_widget.dart';
import 'ad_badge.dart';

/// Hosts the delivered format without changing its placement or exposure.
class SpotlightAdPage extends StatelessWidget {
  const SpotlightAdPage({
    super.key,
    required this.ad,
    required this.active,
    required this.exposureKey,
    required this.onClose,
    this.content,
  });

  final AdBanner ad;
  final bool active;
  final String exposureKey;
  final VoidCallback onClose;

  /// Already loaded reading context; never hydrated or qualified by this host.
  final Widget? content;

  @override
  Widget build(BuildContext context) {
    if (!ad.isBottomSticky &&
        AdHostCapabilities.spotlight.accepts(ad) &&
        AdPresentationResolver.resolve(ad, spotlight: true) ==
            AdPresentationMode.anchored) {
      if (content == null) return const SizedBox.shrink();
      return SpotlightStoryHost(
          content: content!,
          ad: ad,
          active: active,
          exposureKey: exposureKey,
          onClose: onClose);
    }
    return ad.isBottomSticky
        ? (content ?? const SizedBox.shrink())
        : !AdHostCapabilities.spotlight.accepts(ad)
            ? (content ?? const SizedBox.shrink())
            : AdOfferGate(
                ad: ad,
                active: active,
                onUnavailable: onClose,
                child: AdImmersiveScope(
                    active: active, child: _buildHost(context)));
  }

  Widget _buildHost(BuildContext context) {
    final type = AdTypeResolver.resolve(ad);
    // Defense for restored/previously constructed feeds: retain the story
    // without mounting a sticky creative or emitting its tracking events.
    if (type == AdPresentationType.bottomSticky) {
      return content ?? const SizedBox.shrink();
    }
    final mode = AdPresentationResolver.resolve(ad, spotlight: true);
    if (type == AdPresentationType.box ||
        type == AdPresentationType.localListing ||
        type == AdPresentationType.nativeCard) {
      return AdActivityScope(
          active: active,
          child: ColoredBox(
              key: const Key('spotlight_artwork_background'),
              color: const Color(0xff13212b),
              child: SafeArea(
                  child: Stack(children: [
                Positioned.fill(
                    top: 56,
                    child: Center(
                        child: ConstrainedBox(
                            constraints: const BoxConstraints(maxWidth: 760),
                            child: switch (type) {
                              AdPresentationType.nativeCard => UnifiedAdWidget(
                                  active: active,
                                  ad: ad,
                                  exposureKey: exposureKey,
                                  spotlight: true,
                                  onUnavailable: active ? onClose : null,
                                ),
                              AdPresentationType.box => BoxAdWidget(
                                  ad: ad,
                                  exposureKey: exposureKey,
                                  immersive: true,
                                  onUnavailable: onClose),
                              _ => LocalListingAdWidget(
                                  ad: ad,
                                  placementZone: 'feed',
                                  exposureKey: exposureKey,
                                  immersive: true,
                                  onUnavailable: onClose),
                            }))),
                const Positioned(
                    top: 12, left: 16, child: AdBadge(label: 'Sponsored')),
                Positioned(
                    top: 0,
                    right: 12,
                    child: TextButton.icon(
                        onPressed: () {
                          AdManager.instance
                              .recordDismiss(ad, placementZone: 'feed');
                          onClose();
                        },
                        style: TextButton.styleFrom(
                            foregroundColor: Colors.white,
                            minimumSize: const Size(48, 48)),
                        icon: const Icon(Icons.close_rounded, size: 16),
                        label: const Text('Skip'))),
              ]))));
    }
    if (type == AdPresentationType.threeD ||
        type == AdPresentationType.poster) {
      return ImmersiveAdPage(
          ad: ad,
          active: active,
          exposureKey: exposureKey,
          onClose: onClose,
          billboard: type == AdPresentationType.threeD);
    }
    if (mode == AdPresentationMode.immersive) {
      return SponsoredSpotlightAdCard(
        ad: ad,
        active: active,
        exposureKey: exposureKey,
        onClose: onClose,
        durationSeconds: ad.displayDurationSeconds > 0
            ? ad.displayDurationSeconds
            : (type == AdPresentationType.videoCard ? 0 : 5),
        placementZone: 'feed',
      );
    }
    if (type == AdPresentationType.unsupported) {
      return const SizedBox.shrink();
    }
    return AdActivityScope(
      active: active,
      child: ColoredBox(
        color: Theme.of(context).colorScheme.surface,
        child: SafeArea(
          child: Stack(children: [
            Positioned.fill(
              top: 64,
              child: LayoutBuilder(builder: (context, constraints) {
                return SingleChildScrollView(
                  child: ConstrainedBox(
                    constraints: BoxConstraints(minWidth: constraints.maxWidth),
                    child: Align(
                      alignment: Alignment.topCenter,
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 600),
                        child: UnifiedAdWidget(
                          ad: ad,
                          active: active,
                          placementZone: 'feed',
                          exposureKey: exposureKey,
                        ),
                      ),
                    ),
                  ),
                );
              }),
            ),
            Positioned(
              top: 4,
              right: 12,
              child: TextButton.icon(
                onPressed: () {
                  AdManager.instance.recordDismiss(ad, placementZone: 'feed');
                  onClose();
                },
                style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
                icon: const Icon(Icons.close_rounded, size: 16),
                label: const Text('Skip'),
              ),
            ),
          ]),
        ),
      ),
    );
  }
}

/// The article remains the first child even when the offer gate hides a rail.
class SpotlightStoryHost extends StatelessWidget {
  const SpotlightStoryHost(
      {super.key,
      required this.content,
      required this.ad,
      required this.active,
      required this.exposureKey,
      required this.onClose});
  final Widget content;
  final AdBanner? ad;
  final bool active;
  final String exposureKey;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final ad = this.ad;
    final hasRail = ad != null &&
        !ad.isBottomSticky &&
        AdHostCapabilities.spotlight.accepts(ad) &&
        AdPresentationResolver.resolve(ad, spotlight: true) ==
            AdPresentationMode.anchored;
    final navigationHeight = MediaQuery.paddingOf(context).bottom;
    // The news action bar normally handles the navigation inset. With an ad
    // below it, reserve that inset once beneath the entire story instead.
    return LayoutBuilder(
        builder: (context, constraints) => SafeArea(
            top: false,
            left: false,
            right: false,
            bottom: hasRail,
            child: Column(children: [
              Expanded(child: content),
              if (hasRail)
                AdOfferGate(
                    key: ValueKey(ad.exposureId),
                    ad: ad,
                    active: active,
                    onUnavailable: onClose,
                    child: AdImmersiveScope(
                        active: active,
                        child: AdActivityScope(
                            active: active,
                            child: ConstrainedBox(
                              constraints: BoxConstraints(
                                  // Include system navigation in the 40% cap.
                                  // Keep a usable close target on short screens.
                                  maxHeight: (constraints.maxHeight * .4 -
                                          navigationHeight)
                                      .clamp(kMinInteractiveDimension,
                                          double.infinity)
                                      .toDouble()),
                              child: SafeArea(
                                  top: false,
                                  bottom: false,
                                  child: Material(
                                    color:
                                        Theme.of(context).colorScheme.surface,
                                    child: Row(children: [
                                      Expanded(
                                          child: UnifiedAdWidget(
                                              ad: ad,
                                              active: active,
                                              placementZone: 'feed',
                                              exposureKey: exposureKey)),
                                      IconButton(
                                          tooltip:
                                              MaterialLocalizations.of(context)
                                                  .closeButtonTooltip,
                                          onPressed: () {
                                            AdManager.instance.recordDismiss(ad,
                                                placementZone: 'feed');
                                            onClose();
                                          },
                                          icon: const Icon(Icons.close_rounded,
                                              size: 16)),
                                    ]),
                                  )),
                            )))),
            ])));
  }
}
