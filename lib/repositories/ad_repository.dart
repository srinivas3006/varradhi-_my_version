import 'package:dio/dio.dart';
import '../core/ads/ad_placement.dart';
import '../core/ads/ad_host_capabilities.dart';
import '../core/ads/ad_request_context.dart';
import '../core/ads/ad_exposure_tracker.dart';
import '../core/ads/ad_delivery_diagnostics.dart';
import '../core/config/app_config.dart';
import '../core/network/api_response.dart';
import '../core/network/dio_client.dart';
import '../models/ad_banner.dart';
import '../state/app_state.dart';

/// Private/no-store v2 offers. Only identical in-flight requests coalesce.
class AdRepository {
  AdRepository._internal(
      {Dio? dio,
      String? verifiedCapabilityOrigin,
      String? verifiedFourFaceOrigin,
      this.requestDeadline = const Duration(seconds: 45)})
      : _dio = dio ?? ApiClient.instance.dio,
        _verifiedCapabilityOrigin = verifiedCapabilityOrigin ??
            (const bool.fromEnvironment('ADS_HOST_CAPABILITY_V1_VERIFIED')
                ? const String.fromEnvironment('ADS_HOST_CAPABILITY_V1_ORIGIN')
                : ''),
        _verifiedFourFaceOrigin = verifiedFourFaceOrigin ??
            (AppConfig.fourFaceAdsEnabled ? AppConfig.fourFaceAdsOrigin : '');
  static final instance = AdRepository._internal();
  factory AdRepository.test(
          {required Dio dio,
          String? verifiedCapabilityOrigin,
          String? verifiedFourFaceOrigin,
          Duration requestDeadline = const Duration(seconds: 45)}) =>
      AdRepository._internal(
          dio: dio,
          verifiedCapabilityOrigin: verifiedCapabilityOrigin,
          verifiedFourFaceOrigin: verifiedFourFaceOrigin,
          requestDeadline: requestDeadline);
  final Dio _dio;
  final Duration requestDeadline;
  final String _verifiedCapabilityOrigin;
  final String _verifiedFourFaceOrigin;

  /// Exact-origin delivery opt-in, independent of general Capability V1.
  bool get fourFaceEnabled => _verifiedOrigin(_verifiedFourFaceOrigin);

  bool _verifiedOrigin(String origin) {
    final verified = Uri.tryParse(origin);
    final actual = Uri.tryParse(_dio.options.baseUrl);
    return verified != null &&
        actual != null &&
        verified.scheme == 'https' &&
        verified.host.isNotEmpty &&
        verified.userInfo.isEmpty &&
        verified.query.isEmpty &&
        verified.fragment.isEmpty &&
        (verified.path.isEmpty || verified.path == '/') &&
        actual.scheme == verified.scheme &&
        actual.host == verified.host &&
        actual.port == verified.port;
  }

  /// Explicit build-time attestation for one exact backend origin. A dev or
  /// staging label and a successful HTTP 200 never activate the contract.
  bool get hostCapabilityV1Enabled {
    final verified = Uri.tryParse(_verifiedCapabilityOrigin);
    final actual = Uri.tryParse(_dio.options.baseUrl);
    return verified != null &&
        actual != null &&
        verified.scheme == 'https' &&
        verified.host.isNotEmpty &&
        verified.userInfo.isEmpty &&
        verified.query.isEmpty &&
        verified.fragment.isEmpty &&
        (verified.path.isEmpty || verified.path == '/') &&
        actual.scheme == verified.scheme &&
        actual.host == verified.host &&
        actual.port == verified.port;
  }

  Duration cacheTtl =
      Duration.zero; // legacy configuration; deliberately unused
  final _pending = <String, Future<ApiResponse<List<AdBanner>>>>{};
  DateTime? _retryAt;
  DateTime? get retryAt => _retryAt;
  int _generation = 0;
  void clearCache() {
    ++_generation;
  }

  Future<ApiResponse<List<AdBanner>>> getAds({
    String placementZone = 'feed',
    String? scope,
    String? areaId,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
    String? lang,
    String? category,
    bool forceRefresh = false,
  }) =>
      _request(false,
          placementZone: placementZone,
          scope: scope,
          areaId: areaId,
          state: state,
          district: district,
          city: city,
          subdistrict: subdistrict,
          village: village,
          lang: lang,
          category: category);

  Future<ApiResponse<List<AdBanner>>> decision({
    required String placementZone,
    AdHostCapabilities? host,
    String? slot,
    int? contentIndex,
    String? lang,
    String? category,
    String? scope,
    String? adType,
  }) =>
      _request(true,
          placementZone: placementZone,
          host: host,
          slot: slot,
          contentIndex: contentIndex,
          lang: lang,
          category: category,
          scope: scope,
          adType: adType);

  Future<ApiResponse<List<AdBanner>>> _request(
    bool decision, {
    required String placementZone,
    AdHostCapabilities? host,
    String? slot,
    int? contentIndex,
    String? lang,
    String? category,
    String? scope,
    String? areaId,
    String? adType,
    String? state,
    String? district,
    String? city,
    String? subdistrict,
    String? village,
  }) async {
    final zone = AdPlacement.canonical(placementZone);
    if (host != null &&
        (host.zone != zone ||
            host.formats.isEmpty ||
            (host.adType != null && !host.formats.contains(host.adType)) ||
            !host.formats
                .every(AdHostCapabilities.recognizedFormats.contains) ||
            (adType != null && !host.formats.contains(adType)))) {
      return ApiResponse.error(
          message: 'Ad host capability mismatch',
          statusCode: 400,
          fallbackData: <AdBanner>[]);
    }
    final exactType = adType ??
        host?.adType ??
        (host?.formats.length == 1 ? host!.formats.single : null);
    final fourFace = decision &&
        fourFaceEnabled &&
        host?.supportsFourFace3D == true &&
        host!.formats.contains('three_d') &&
        (exactType == null || exactType == 'three_d');
    final supported = decision &&
            exactType == null &&
            host != null &&
            (hostCapabilityV1Enabled || fourFace)
        ? host.formats.toList()
        : null;
    final device = AppState.instance.deviceId;
    if (device.isEmpty) {
      AdDeliveryDiagnostics.record(
          stage: 'request_suppressed',
          placement: zone,
          host: host?.id,
          outcome: 'installation_unavailable');
      return ApiResponse.success(<AdBanner>[]);
    }
    if (_retryAt != null && DateTime.now().isBefore(_retryAt!)) {
      AdDeliveryDiagnostics.record(
          stage: 'request_suppressed',
          placement: zone,
          host: host?.id,
          outcome: 'retry_after_gate');
      return ApiResponse.error(
          message: 'Ad requests rate limited',
          statusCode: 429,
          fallbackData: <AdBanner>[]);
    }
    final context = AdRequestContext.key;
    final generation = _generation;
    // A decision describes this slot's content, which may be unfiltered (Reels)
    // or have unknown metadata. A reader preference is not proof of its language.
    final language = AdRequestContext.language(
        lang ?? (decision ? null : AppState.instance.contentLanguage));
    final cat = AdRequestContext.category(category);
    final saved = AdRequestContext.location;
    final params = <String, dynamic>{
      'tracking_version': 2,
      'placement_zone': zone,
      'limit': 1,
      if (slot != null && slot.isNotEmpty)
        'slot': slot.substring(0, slot.length.clamp(0, 80)),
      if (contentIndex != null)
        'content_index': contentIndex < 0 ? 0 : contentIndex,
      if (language != null) 'language': language,
      if (cat != null) 'category': cat,
      if (scope == 'main' || scope == 'local') 'scope': scope,
      if (areaId != null && areaId.isNotEmpty) 'area_id': areaId,
      if (exactType != null) 'ad_type': exactType,
      if (supported != null) 'supported_ad_types': supported,
      if (fourFace) 'supports_four_face_3d': true,
      ...saved,
    };
    final key = '$decision|${host?.id}|$context|$generation|$params';
    if (_pending.containsKey(key)) {
      AdDeliveryDiagnostics.record(
          stage: 'request_pending',
          placement: zone,
          host: host?.id,
          generation: generation,
          coalesced: true);
    }
    final cancellation = CancelToken();
    return _pending[key] ??= _fetch(
            decision, params, device, context, generation, host, cancellation)
        .timeout(requestDeadline, onTimeout: () {
      cancellation.cancel('Advertisement request deadline');
      AdDeliveryDiagnostics.record(
          stage: 'request_timeout',
          placement: zone,
          host: host?.id,
          generation: generation);
      return ApiResponse.error(
          message: 'Ad request timed out', fallbackData: <AdBanner>[]);
    }).whenComplete(() {
      _pending.remove(key);
    });
  }

  Future<ApiResponse<List<AdBanner>>> _fetch(
      bool decision,
      Map<String, dynamic> params,
      String device,
      String context,
      int generation,
      AdHostCapabilities? host,
      CancelToken cancellation) async {
    final requestId = AdDeliveryDiagnostics.begin(
        placement: params['placement_zone'] as String,
        host: host?.id,
        generation: generation,
        contentIndex: params['content_index'] as int?);
    try {
      Future<Response> send(bool guest) {
        final options = Options(
            headers: {'X-Device-ID': device},
            extra: {'ads_device_id': device, 'ads_guest': guest});
        return decision
            ? _dio.post('/api/v1/ads/decision/',
                data: params, options: options, cancelToken: cancellation)
            : _dio.get('/api/v1/ads/',
                queryParameters: params,
                options: options,
                cancelToken: cancellation);
      }

      Response response;
      try {
        response = await send(AdRequestContext.useGuest);
      } on DioException catch (e) {
        if (e.response?.statusCode != 401 || AdRequestContext.useGuest) rethrow;
        response = await send(true);
      }
      if (cancellation.isCancelled ||
          context != AdRequestContext.key ||
          generation != _generation ||
          device != AppState.instance.deviceId) {
        AdDeliveryDiagnostics.record(
            stage: 'response',
            requestId: requestId,
            outcome: 'stale_response_rejected',
            httpStatus: response.statusCode);
        return ApiResponse.success(<AdBanner>[]);
      }
      final body = response.data;
      final data = body is Map ? body['data'] : null;
      if (decision && (data is! Map || data['should_show'] is! bool)) {
        AdDeliveryDiagnostics.record(
            stage: 'response',
            requestId: requestId,
            outcome: 'contract_error',
            httpStatus: response.statusCode);
        return ApiResponse.error(
            message: 'Invalid advertisement decision response',
            statusCode: response.statusCode,
            fallbackData: <AdBanner>[]);
      }
      final raw = decision
          ? (data is Map && data['should_show'] == true
              ? data['ads']
              : const [])
          : data;
      if (raw is! List) {
        AdDeliveryDiagnostics.record(
            stage: 'response',
            requestId: requestId,
            outcome: 'contract_error',
            httpStatus: response.statusCode);
        return ApiResponse.error(
            message: 'Invalid advertisement media list',
            statusCode: response.statusCode,
            fallbackData: <AdBanner>[]);
      }
      final offers = <AdBanner>[];
      for (final item in raw) {
        if (item is! Map ||
            item['ad_type'] is! String ||
            item['placement_zone'] is! String) {
          continue;
        }
        final ad = AdBanner.fromJson(Map<String, dynamic>.from(item)).copyWith(
            deliveryDeviceId: device,
            deliveryContextKey: context,
            decisionContentIndex:
                decision ? params['content_index'] as int? : null);
        if (ad.isFresh() &&
            (!ad.isFourFace || params['supports_four_face_3d'] == true) &&
            (host == null || host.accepts(ad)) &&
            ad.placementZone == params['placement_zone'] &&
            AdPlacement.supports(ad.placementZone, ad)) {
          offers.add(ad);
        }
        if (offers.isNotEmpty) break;
      }
      AdDeliveryDiagnostics.record(
          stage: 'response',
          requestId: requestId,
          httpStatus: response.statusCode,
          returned: raw.length,
          accepted: offers.length,
          outcome: offers.isNotEmpty
              ? 'available'
              : raw.isNotEmpty
                  ? 'client_filtered'
                  : 'server_no_fill',
          reason: decision && data is Map && data['reason'] is String
              ? data['reason'] as String
              : null);
      return ApiResponse.success(offers, meta: {
        if (decision && data is Map && data['reason'] is String)
          'ad_decision_reason': data['reason'],
        'ad_returned_count': raw.length,
        'ad_accepted_count': offers.length,
      });
    } on DioException catch (e) {
      AdDeliveryDiagnostics.record(
          stage: 'response',
          requestId: requestId,
          outcome:
              e.response?.statusCode == 429 ? 'rate_limited' : 'request_error',
          httpStatus: e.response?.statusCode);
      if (!cancellation.isCancelled && e.response?.statusCode == 429) {
        _retryAt = DateTime.now().add(AdExposureTracker.retryAfter(
                e.response?.headers.value('retry-after'), DateTime.now()) ??
            const Duration(seconds: 60));
      }
      return ApiResponse.error(
          message: _details(e.response?.data),
          statusCode: e.response?.statusCode,
          fallbackData: <AdBanner>[]);
    } catch (_) {
      AdDeliveryDiagnostics.record(
          stage: 'response', requestId: requestId, outcome: 'client_error');
      return ApiResponse.error(
          message: 'Ad slot unavailable', fallbackData: <AdBanner>[]);
    }
  }

  static String _details(dynamic value) {
    if (value is Map) {
      if (value.containsKey('errors')) {
        return _details(value['errors']);
      }
      if (value.containsKey('details')) {
        return _details(value['details']);
      }
      return value.entries
          .map((e) => '${e.key}: ${_details(e.value)}')
          .join(', ');
    }
    if (value is List) {
      return value.map(_details).join(', ');
    }
    return value?.toString() ?? 'Ad slot unavailable';
  }
}
