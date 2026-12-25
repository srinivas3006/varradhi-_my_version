enum Environment { dev, staging, prod }

class AppConfig {
  /// =========================================================================
  /// BACKEND ENVIRONMENT TOGGLE:
  /// Set [useRenderTestBackend] to `true` for testing with Render backend.
  /// Set [useRenderTestBackend] to `false` to switch back to AWS production backend.
  /// =========================================================================
  static const bool useRenderTestBackend = false;

  /// Render Testing Backend (available for test builds)
  static const String renderTestingUrl = 'https://incite-backend.onrender.com';

  /// Original Production Backend (AWS)
  static const String awsProductionUrl = 'https://api.vaaradhinews.com';

  /// Four-face delivery is enabled only for this exact, deployed API origin.
  /// Explicit false remains available for rollback and legacy-only builds.
  static const fourFaceAdsEnabled =
      bool.fromEnvironment('ADS_FOUR_FACE_3D_VERIFIED', defaultValue: true);
  static const fourFaceAdsOrigin = String.fromEnvironment(
      'ADS_FOUR_FACE_3D_ORIGIN',
      defaultValue: awsProductionUrl);

  static Environment environment = Environment.dev;

  /// A separate acceptance build must never silently fall back to production.
  static const adAcceptanceBuild = bool.fromEnvironment('ADS_ACCEPTANCE_BUILD');
  static const adAcceptanceApiOrigin =
      String.fromEnvironment('ADS_ACCEPTANCE_API_ORIGIN');

  static String validateAcceptanceOrigin(String value) {
    final uri = Uri.tryParse(value);
    if (uri == null ||
        uri.scheme != 'https' ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment ||
        (uri.path.isNotEmpty && uri.path != '/') ||
        uri.host.toLowerCase().replaceFirst(RegExp(r'\.+$'), '') ==
            Uri.parse(awsProductionUrl).host) {
      throw StateError('Acceptance requires an approved isolated HTTPS origin; '
          'production and implicit fallback are not allowed.');
    }
    return uri.origin;
  }

  static String get baseUrl {
    if (adAcceptanceBuild) {
      final origin = validateAcceptanceOrigin(adAcceptanceApiOrigin);
      if (!const bool.fromEnvironment('ADS_FOUR_FACE_3D_VERIFIED') ||
          const String.fromEnvironment('ADS_FOUR_FACE_3D_ORIGIN') != origin ||
          const bool.fromEnvironment('ADS_HOST_CAPABILITY_V1_VERIFIED')) {
        throw StateError('Acceptance requires matching four-face capability '
            'origin and Capability V1 disabled.');
      }
      return origin;
    }
    if (useRenderTestBackend) {
      return renderTestingUrl;
    }
    switch (environment) {
      case Environment.dev:
      case Environment.staging:
      case Environment.prod:
        return awsProductionUrl;
    }
  }

  static const Duration connectTimeout = Duration(seconds: 15);
  static const Duration sendTimeout = Duration(seconds: 30);
  static const Duration receiveTimeout = Duration(seconds: 30);
  static const int maxRetries = 2;
}
