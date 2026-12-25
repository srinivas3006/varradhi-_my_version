import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/state/app_state.dart';

Map<String, dynamic> fourFaceOffer({String exposure = 'synthetic-four-face-exposure',
    String zone = 'feed', DateTime? expires}) {
  final faces = {'left': 'https://art.test/left.png', 'back': 'https://art.test/back.png',
    'right': 'https://art.test/right.png', 'front': 'https://art.test/front.png'};
  return {
    'id': 'synthetic-four-face-ad', 'ad_type': 'three_d', 'placement_zone': zone,
    'presentation_mode': 'four_faces', 'image_url': 'https://art.test/fallback.png',
    'destination_url': 'https://advertiser.test/shared', 'display_frequency': 5,
    'faces': Map<String, String>.from(faces),
    'tracking': {'tracking_version': 2, 'exposure_id': exposure,
      'exposure_expires_at': (expires ?? DateTime.now().add(const Duration(minutes: 4))).toIso8601String(),
      'variant_id': null, 'creative': {'presentation_mode': 'four_faces',
        'image_url': 'https://art.test/fallback.png', 'video_url': null,
        'destination_url': 'https://advertiser.test/shared', 'faces': Map<String, String>.from(faces)}},
  };
}

AdBanner boundFourFaceAd({String exposure = 'synthetic-four-face-exposure', DateTime? expires}) =>
  AdBanner.fromJson(fourFaceOffer(exposure: exposure, expires: expires)).copyWith(
    deliveryDeviceId: AppState.instance.deviceId, deliveryContextKey: AdRequestContext.key);

class FourFaceApi implements HttpClientAdapter {
  List<Map<String, dynamic>> offers = [];
  final calls = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream, Future<void>? cancelFuture) async {
    calls.add(options);
    final data = options.path == '/api/v1/ads/decision/'
        ? {'should_show': true, 'ads': offers}
        : options.path == '/api/v1/ads/' ? offers
        : {'recorded': true, 'destination_url': 'https://advertiser.test/shared'};
    return ResponseBody.fromString(jsonEncode({'data': data, 'meta': {}, 'errors': null}), 200,
      headers: {Headers.contentTypeHeader: [Headers.jsonContentType]});
  }
  @override
  void close({bool force = false}) {}
}
