import 'ad_placement.dart';
import 'ad_type_resolver.dart';
import '../../models/ad_banner.dart';

/// Actual APK renderers. Host capability v1 selection is enabled only for an
/// explicitly verified backend origin; the default build keeps it disabled.
class AdHostCapabilities {
  const AdHostCapabilities(this.id, this.zone, this.formats,
      {this.indexed = false,
      this.adType,
      this.mode = 'inline',
      this.supportsFourFace3D = false});
  final bool supportsFourFace3D;
  final String id, zone, mode;
  final Set<String> formats;
  final bool indexed;
  final String? adType;
  static const recognizedFormats = {
    'banner',
    'box',
    'three_d',
    'interstitial',
    'native',
    'video',
    'poster',
    'sponsored_card',
    'breaking_strip',
    'local_listing',
    'full_screen',
    'bottom_sticky'
  };

  static AdHostCapabilities? fixedZone(String zone) {
    switch (zone) {
      case 'splash':
        return splash;
      case 'home_top':
        return homeTop;
      case 'article':
        return article;
      case 'article_end':
        return articleEnd;
      default:
        return null;
    }
  }

  String get contextSource => indexed
      ? 'actual adjacent parent metadata + saved geography'
      : 'known host metadata + saved geography; omit unknown';
  String get lifecycle => indexed
      ? 'parent feed generation / active route'
      : 'mounted fixed slot / active route';
  String get visibility =>
      'painted foreground creative rectangle, continuous 50% qualification';
  String get dismissal => mode == 'immersive' || mode == 'paged'
      ? 'existing Skip/close/navigation'
      : 'existing host controls';
  String get concurrency => mode == 'immersive' || mode == 'paged'
      ? 'suppresses global corner; modal lease for exit'
      : 'inline independent; no global route ownership';
  Set<String> get mediaTypes =>
      formats.contains('video') ? const {'image', 'video'} : const {'image'};

  bool accepts(AdBanner ad) =>
      (!ad.isFourFace || supportsFourFace3D) &&
      ad.placementZone == AdPlacement.canonical(zone) &&
      formats.contains(ad.adType.toLowerCase()) &&
      AdTypeResolver.isSupported(ad);

  static const article = AdHostCapabilities('article_single', 'article', {
    'banner',
    'box',
    'native',
    'video',
    'poster',
    'sponsored_card',
    'local_listing'
  });
  static const banner =
      AdHostCapabilities('banner', 'article', {'banner'}, adType: 'banner');
  static const utility = AdHostCapabilities(
      'utility_banner', 'feed', {'banner'},
      adType: 'banner');
  static const exit = AdHostCapabilities(
      'article_exit', 'feed', {'interstitial'},
      adType: 'interstitial', mode: 'immersive');
  static const reels = AdHostCapabilities(
      'reels_inline', 'video_feed', {'video', 'banner'},
      indexed: true, mode: 'paged');
  static const shorts = AdHostCapabilities(
      'shorts_inline', 'video_feed', {'video', 'banner'},
      indexed: true, mode: 'paged');
  static const category = AdHostCapabilities(
      'category_inline', 'category', {'banner', 'box', 'native', 'video'},
      indexed: true);
  static const ugc = AdHostCapabilities(
      'ugc_inline', 'ugc_feed', {'banner', 'box', 'native'},
      indexed: true);
  static const search = AdHostCapabilities(
      'search_inline',
      'search',
      {
        'banner',
        'box',
        'native',
        'video',
        'poster',
        'three_d',
        'sponsored_card',
        'breaking_strip',
        'local_listing'
      },
      indexed: true,
      supportsFourFace3D: true);
  static const home = AdHostCapabilities(
      'home_inline',
      'feed',
      {
        'banner',
        'box',
        'native',
        'video',
        'poster',
        'sponsored_card',
        'local_listing'
      },
      indexed: true);
  static const spotlight = AdHostCapabilities(
      'spotlight_inline',
      'feed',
      {
        'banner',
        'box',
        'three_d',
        'interstitial',
        'native',
        'video',
        'poster',
        'sponsored_card',
        'breaking_strip',
        'local_listing',
        'full_screen'
      },
      indexed: true,
      mode: 'paged',
      supportsFourFace3D: true);
  static const splash = AdHostCapabilities('splash_single', 'splash',
      {'full_screen', 'interstitial', 'video', 'poster', 'three_d'},
      mode: 'immersive', supportsFourFace3D: true);
  static const homeTop = AdHostCapabilities(
      'home_top_single', 'home_top', {'banner', 'breaking_strip'},
      mode: 'anchored');
  static const sticky = AdHostCapabilities(
      'home_bottom_sticky', 'feed', {'bottom_sticky'},
      adType: 'bottom_sticky', mode: 'anchored');
  static const articleEnd = AdHostCapabilities(
      'article_end_single', 'article_end', {'banner', 'box', 'native'});
  static const corner = AdHostCapabilities('global_corner', 'feed', {'three_d'},
      adType: 'three_d', mode: 'floating');
  static const all = [
    article,
    banner,
    utility,
    exit,
    reels,
    shorts,
    category,
    ugc,
    search,
    home,
    spotlight,
    splash,
    homeTop,
    sticky,
    articleEnd,
    corner
  ];
}
