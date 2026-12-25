import '../core/utils/url_normalizer.dart';

enum AdCreativePresentation { singleImage, fourFaces, unsupported }

AdCreativePresentation parseAdPresentation(Object? value) {
  if (value == null || value == 'single_image') {
    return AdCreativePresentation.singleImage;
  }
  return value == 'four_faces'
      ? AdCreativePresentation.fourFaces
      : AdCreativePresentation.unsupported;
}

/// Same HTTP media policy as existing images, without accepting arbitrary
/// scheme-less strings as backend-relative four-face assets.
String safeAdFaceUrl(Object? value) {
  if (value is! String || value.trim().isEmpty) return '';
  final raw = value.trim();
  final parsed = Uri.tryParse(raw);
  if (parsed == null || parsed.userInfo.isNotEmpty) return '';
  if (parsed.hasScheme && !const {'http', 'https'}.contains(parsed.scheme)) {
    return '';
  }
  if (!parsed.hasScheme && !raw.startsWith('/') && !raw.startsWith('media/')) {
    return '';
  }
  final normalized = UrlNormalizer.normalize(raw);
  final uri = Uri.tryParse(normalized);
  return uri != null &&
          const {'http', 'https'}.contains(uri.scheme) &&
          uri.host.isNotEmpty &&
          uri.userInfo.isEmpty
      ? normalized
      : '';
}

class ThreeDFaceAssets {
  const ThreeDFaceAssets(
      {required this.front,
      required this.right,
      required this.back,
      required this.left});
  final String front, right, back, left;

  static ThreeDFaceAssets? parse(Object? value) {
    if (value is! Map) return null;
    final front = safeAdFaceUrl(value['front']);
    final right = safeAdFaceUrl(value['right']);
    final back = safeAdFaceUrl(value['back']);
    final left = safeAdFaceUrl(value['left']);
    if ([front, right, back, left].any((v) => v.isEmpty)) return null;
    return ThreeDFaceAssets(front: front, right: right, back: back, left: left);
  }

  Map<String, String> toJson() => Map.unmodifiable({
        'front': front,
        'right': right,
        'back': back,
        'left': left,
      });

  /// Existing positive global Y rotation moves the front towards screen-right.
  /// Transform indices turn oppositely to the visible global pose: index 3
  /// faces the camera at +90 degrees, index 1 at +270 degrees.
  List<String> get transformOrder =>
      List.unmodifiable([front, left, back, right]);
  bool sameAs(ThreeDFaceAssets? other) =>
      other != null &&
      front == other.front &&
      right == other.right &&
      back == other.back &&
      left == other.left;
}

Map<String, dynamic> freezeAdCreative(Map<String, dynamic> source) {
  Object? freeze(Object? value) {
    if (value is Map) {
      return Map<String, dynamic>.unmodifiable({
        for (final entry in value.entries)
          entry.key.toString(): freeze(entry.value),
      });
    }
    if (value is List) return List<Object?>.unmodifiable(value.map(freeze));
    return value;
  }

  return freeze(source) as Map<String, dynamic>;
}

/// Immutable selected creative, from tracking.creative when supplied or the
/// public fields in the same decision response when omitted. No new
/// exposure, revision, destination or per-face tracking identity is invented.
class AdBoundCreative {
  AdBoundCreative(Map<String, dynamic> snapshot)
      : presentation = parseAdPresentation(snapshot['presentation_mode']),
        faces = ThreeDFaceAssets.parse(snapshot['faces']),
        imageUrl = safeAdFaceUrl(snapshot['image_url']),
        destinationUrl = snapshot['destination_url']?.toString().trim() ?? '';
  final AdCreativePresentation presentation;
  final ThreeDFaceAssets? faces;
  final String imageUrl, destinationUrl;
}
