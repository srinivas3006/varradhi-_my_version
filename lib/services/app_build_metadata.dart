import 'package:package_info_plus/package_info_plus.dart';

Future<Map<String, dynamic>> appBuildMetadata() async {
  final fields = <String, dynamic>{'notification_integration_version': 2};
  try {
    final info =
        await PackageInfo.fromPlatform().timeout(const Duration(seconds: 2));
    final build = int.tryParse(info.buildNumber);
    if (info.version.trim().isNotEmpty) fields['app_version'] = info.version;
    if (build != null && build > 0) fields['app_build_number'] = build;
  } catch (_) {
    // Leave unavailable fields absent and try again on the next call.
  }
  return fields;
}

String? installationError(dynamic body) {
  final errors = body is Map ? body['errors'] : null;
  if (errors is! Map) return null;
  final details = errors['details'];
  for (final value in [
    errors['error_code'],
    if (details is Map) details['error_code']
  ]) {
    if (value is String && value.trim().isNotEmpty) return value.trim();
  }
  return null;
}
