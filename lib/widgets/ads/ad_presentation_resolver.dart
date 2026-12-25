import '../../core/ads/ad_type_resolver.dart';
import '../../models/ad_banner.dart';

/// Layout only. This does not select, admit, move or reorder offers.
enum AdPresentationMode { inline, anchored, paged, immersive, startup }

class AdPresentationResolver {
  static AdPresentationMode resolve(AdBanner ad, {bool spotlight = false}) {
    if (ad.placementZone == 'splash') return AdPresentationMode.startup;
    final type = AdTypeResolver.resolve(ad);
    if (type == AdPresentationType.bottomSticky ||
        (spotlight &&
            (type == AdPresentationType.banner ||
                type == AdPresentationType.breakingStrip))) {
      return AdPresentationMode.anchored;
    }
    if (spotlight &&
        (type == AdPresentationType.fullScreen ||
            type == AdPresentationType.interstitial ||
            type == AdPresentationType.videoCard)) {
      return AdPresentationMode.immersive;
    }
    return spotlight ? AdPresentationMode.paged : AdPresentationMode.inline;
  }
}
