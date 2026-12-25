import '../core/utils/url_normalizer.dart';
import 'ad_three_d_creative.dart';
export 'ad_three_d_creative.dart';

int _toInt(dynamic val, [int fallback = 0]) {
  if (val == null) return fallback;
  if (val is int) return val;
  if (val is num) return val.toInt();
  return int.tryParse(val.toString().trim()) ?? fallback;
}

double _toDouble(dynamic val, [double fallback = 0.0]) {
  if (val == null) return fallback;
  if (val is double) return val;
  if (val is num) return val.toDouble();
  return double.tryParse(val.toString().trim()) ?? fallback;
}

class AdBanner {
  final String id;
  final String title;
  final String imageUrl;
  final String videoUrl;
  final String destinationUrl;
  final String adType;
  final String placementZone;
  final String targetScope;
  final String? area;
  final String? areaId;
  final int displayFrequency;
  final int durationSeconds;
  final int dailyMaxImpressionsPerUser;
  final double ctr;

  /// 3D ads: which 3D format to play (cube, prism, pillar, corner
  /// billboard, showcase) when the backend names one; empty = take turns.
  final String displayStyle;
  final int trackingVersion;
  final String exposureId;
  final DateTime? exposureExpiresAt;
  final String? variantId;
  final String deliveryDeviceId;
  final String deliveryContextKey;
  final int? decisionContentIndex;
  final Map<String, dynamic> creativeTracking;
  final AdCreativePresentation presentation;
  final ThreeDFaceAssets? faces;
  late final AdBoundCreative boundCreative = AdBoundCreative(creativeTracking);

  bool get isFourFace => presentation == AdCreativePresentation.fourFaces;
  bool get validPresentation {
    if (presentation == AdCreativePresentation.unsupported) return false;
    if (!isFourFace) {
      return boundCreative.presentation == AdCreativePresentation.singleImage;
    }
    return isThreeD &&
        trackingVersion == 2 &&
        (variantId == null || variantId!.isEmpty) &&
        faces != null &&
        safeAdFaceUrl(imageUrl).isNotEmpty &&
        (destinationUrl.isEmpty || hasDestination) &&
        boundCreative.presentation == AdCreativePresentation.fourFaces &&
        faces!.sameAs(boundCreative.faces) &&
        imageUrl == boundCreative.imageUrl &&
        destinationUrl == boundCreative.destinationUrl;
  }

  String get offerKey => exposureId.isEmpty ? id : exposureId;
  bool get hasDestination {
    final uri = Uri.tryParse(destinationUrl.trim());
    return uri != null &&
        const {'http', 'https'}.contains(uri.scheme) &&
        uri.host.isNotEmpty;
  }

  bool isFresh([DateTime? now]) =>
      validPresentation &&
      id.trim().isNotEmpty &&
      trackingVersion == 2 &&
      exposureId.isNotEmpty &&
      exposureExpiresAt != null &&
      exposureExpiresAt!
          .isAfter((now ?? DateTime.now()).add(const Duration(seconds: 5)));

  AdBanner({
    required this.id,
    this.title = 'Sponsored',
    required this.imageUrl,
    this.videoUrl = '',
    required this.destinationUrl,
    required this.adType,
    required this.placementZone,
    required this.targetScope,
    this.area,
    this.areaId,
    required this.displayFrequency,
    this.durationSeconds = 0,
    this.dailyMaxImpressionsPerUser = 0,
    required this.ctr,
    this.displayStyle = '',
    this.trackingVersion = 0,
    this.exposureId = '',
    this.exposureExpiresAt,
    this.variantId,
    this.deliveryDeviceId = '',
    this.deliveryContextKey = '',
    this.decisionContentIndex,
    Map<String, dynamic> creativeTracking = const {},
    this.presentation = AdCreativePresentation.singleImage,
    this.faces,
  }) : creativeTracking = freezeAdCreative(creativeTracking);

  int get displayDurationSeconds => durationSeconds;

  bool get isVideo =>
      !isFourFace &&
      (adType.toLowerCase() == 'video' || videoUrl.trim().isNotEmpty);

  bool get isBanner => adType.toLowerCase() == 'banner';
  bool get isBox => adType.toLowerCase() == 'box';
  bool get isThreeD =>
      adType.toLowerCase() == 'three_d' || adType.toLowerCase() == '3d';
  bool get isInterstitial => adType.toLowerCase() == 'interstitial';
  bool get isNative => adType.toLowerCase() == 'native';
  bool get isPoster => adType.toLowerCase() == 'poster';
  bool get isSponsoredCard => adType.toLowerCase() == 'sponsored_card';
  bool get isBreakingStrip => adType.toLowerCase() == 'breaking_strip';
  bool get isLocalListing => adType.toLowerCase() == 'local_listing';
  bool get isFullScreen => adType.toLowerCase() == 'full_screen';
  bool get isBottomSticky => adType.toLowerCase() == 'bottom_sticky';

  factory AdBanner.fromJson(Map<String, dynamic> json) {
    final tracking =
        json['tracking'] is Map ? json['tracking'] as Map : const {};
    final suppliedCreative =
        tracking['creative'] is Map ? tracking['creative'] as Map : const {};
    final fourFace = json['presentation_mode'] == 'four_faces';
    // The public selected creative is sufficient when tracking.creative is
    // omitted. Freeze that same response's fields; never look up another ad or
    // invent exposure identity. A supplied snapshot must still match strictly.
    final creative = fourFace && !tracking.containsKey('creative')
        ? <String, dynamic>{
            'presentation_mode': json['presentation_mode'],
            'faces': json['faces'],
            'image_url': json['image_url'],
            'destination_url': json['destination_url'],
          }
        : suppliedCreative;
    final rawImg = (fourFace ? json['image_url'] : (json['image_url'] ??
            creative['image_url'] ??
            json['thumbnail_url'] ??
            json['banner_url']))
        ?.toString();
    final rawVideo =
        (json['video_url'] ?? creative['video_url'] ?? json['video'])
            ?.toString();
    final rawDest = (fourFace ? json['destination_url'] : (json['destination_url'] ??
            creative['destination_url'] ??
            json['target_url'] ??
            json['click_url']))
        ?.toString();

    return AdBanner(
      id: json['id']?.toString() ?? '',
      title: json['title']?.toString() ??
          json['headline']?.toString() ??
          'Sponsored',
      imageUrl: fourFace ? safeAdFaceUrl(rawImg) : UrlNormalizer.normalize(rawImg),
      videoUrl: UrlNormalizer.normalize(rawVideo),
      destinationUrl: rawDest?.trim() ?? '',
      adType: json['ad_type']?.toString() ?? 'banner',
      placementZone: json['placement_zone']?.toString() ?? 'feed',
      targetScope: json['target_scope']?.toString() ?? 'global',
      area: json['area'] is Map
          ? json['area']['name']?.toString()
          : json['area']?.toString(),
      areaId:
          (json['area_id'] ?? (json['area'] is Map ? json['area']['id'] : null))
              ?.toString(),
      trackingVersion: _toInt(tracking['tracking_version']),
      exposureId: tracking['exposure_id']?.toString() ?? '',
      exposureExpiresAt:
          DateTime.tryParse(tracking['exposure_expires_at']?.toString() ?? ''),
      variantId: tracking['variant_id']?.toString(),
      creativeTracking: Map<String, dynamic>.unmodifiable(
          Map<String, dynamic>.from(creative)),
      presentation: parseAdPresentation(json['presentation_mode']),
      faces: ThreeDFaceAssets.parse(json['faces']),
      displayFrequency: _toInt(json['display_frequency'], 5),
      durationSeconds: _toInt(
        json['display_duration_seconds'] ??
            json['duration_seconds'] ??
            json['display_seconds'] ??
            json['duration'],
        0,
      ).clamp(0, 2147483647),
      dailyMaxImpressionsPerUser:
          _toInt(json['daily_max_impressions_per_user'], 0),
      ctr: _toDouble(json['ctr'], 0.0),
      displayStyle: (json['three_d_style'] ??
              json['animation_style'] ??
              json['display_style'] ??
              '')
          .toString(),
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'title': title,
      'image_url': imageUrl,
      'video_url': videoUrl,
      'destination_url': destinationUrl,
      'ad_type': isThreeD ? 'three_d' : adType,
      'placement_zone': placementZone,
      'target_scope': targetScope,
      if (area != null) 'area': area,
      if (areaId != null) 'area_id': areaId,
      'display_frequency': displayFrequency,
      'display_duration_seconds': durationSeconds,
      'daily_max_impressions_per_user': dailyMaxImpressionsPerUser,
      'ctr': ctr,
      if (displayStyle.isNotEmpty) 'three_d_style': displayStyle,
      if (isFourFace) 'presentation_mode': 'four_faces',
      if (isFourFace && faces != null) 'faces': faces!.toJson(),
    };
  }

  AdBanner copyWith({
    String? id,
    String? title,
    String? imageUrl,
    String? videoUrl,
    String? destinationUrl,
    String? adType,
    String? placementZone,
    String? targetScope,
    String? area,
    String? areaId,
    int? displayFrequency,
    int? durationSeconds,
    int? dailyMaxImpressionsPerUser,
    double? ctr,
    String? displayStyle,
    int? trackingVersion,
    String? exposureId,
    DateTime? exposureExpiresAt,
    String? variantId,
    String? deliveryDeviceId,
    String? deliveryContextKey,
    int? decisionContentIndex,
  }) {
    return AdBanner(
      id: id ?? this.id,
      title: title ?? this.title,
      imageUrl: imageUrl ?? this.imageUrl,
      videoUrl: videoUrl ?? this.videoUrl,
      destinationUrl: destinationUrl ?? this.destinationUrl,
      adType: adType ?? this.adType,
      placementZone: placementZone ?? this.placementZone,
      targetScope: targetScope ?? this.targetScope,
      area: area ?? this.area,
      areaId: areaId ?? this.areaId,
      displayFrequency: displayFrequency ?? this.displayFrequency,
      durationSeconds: durationSeconds ?? this.durationSeconds,
      dailyMaxImpressionsPerUser:
          dailyMaxImpressionsPerUser ?? this.dailyMaxImpressionsPerUser,
      ctr: ctr ?? this.ctr,
      displayStyle: displayStyle ?? this.displayStyle,
      trackingVersion: trackingVersion ?? this.trackingVersion,
      exposureId: exposureId ?? this.exposureId,
      exposureExpiresAt: exposureExpiresAt ?? this.exposureExpiresAt,
      variantId: variantId ?? this.variantId,
      deliveryDeviceId: deliveryDeviceId ?? this.deliveryDeviceId,
      deliveryContextKey: deliveryContextKey ?? this.deliveryContextKey,
      decisionContentIndex: decisionContentIndex ?? this.decisionContentIndex,
      creativeTracking: creativeTracking,
      presentation: presentation,
      faces: faces,
    );
  }
}
