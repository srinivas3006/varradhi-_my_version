import 'dart:async';
import 'dart:io';

import 'package:vaaradhi/core/ads/zone_ads.dart';

class _OfflineTests extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) {
    return super.createHttpClient(context)
      ..connectionFactory = (uri, host, port) async {
        throw const SocketException('External HTTP disabled in offline tests');
      };
  }
}

/// Runs before every test file. The per-screen ad zones (home_top,
/// category, ugc_feed, video_feed, article_end) make no network request in
/// tests unless a test supplies ads itself (ZoneAds.loader).
Future<void> testExecutable(FutureOr<void> Function() testMain) async {
  ZoneAds.loader = (_) async => const [];
  if (const bool.fromEnvironment('OFFLINE_TESTS')) {
    HttpOverrides.global = _OfflineTests();
  }
  await testMain();
}
