import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../core/navigation/notification_deep_link_resolver.dart';
import '../core/navigation/notification_navigation_gate.dart';
import '../models/notification_target.dart';
import 'notification_service.dart';
import '../features/growth/growth_api.dart';
import '../features/growth/referral.dart';

class DeepLinkService {
  DeepLinkService._();

  static final DeepLinkService instance = DeepLinkService._();
  static const MethodChannel _channel =
      MethodChannel('com.vaaradhi.vaaradhi/deep_links');

  bool _initialized = false;

  Future<void> init() async {
    if (_initialized || kIsWeb) return;
    _initialized = true;

    _channel.setMethodCallHandler((call) async {
      if (call.method == 'onDeepLink') {
        await handleUri(call.arguments?.toString());
      }
    });

    try {
      // A cold platform channel can stall rather than throw, and this runs
      // before the first frame — an unbounded wait here is a black app.
      final initialUri = await _channel
          .invokeMethod<String>('getInitialLink')
          .timeout(const Duration(seconds: 2));
      await handleUri(initialUri);
    } on PlatformException catch (e) {
      debugPrint('[DeepLinkService] Could not read initial link: $e');
    } on TimeoutException {
      // Must be caught here: escaping, it aborted the rest of
      // _initBackgroundServices (FCM token upload, role sync).
      debugPrint('[DeepLinkService] Initial link timed out');
    } on MissingPluginException {
      // Expected in widget tests and on platforms without the Android bridge.
    }
  }

  @visibleForTesting
  Future<void> handleUri(String? rawUri) async {
    final uri = Uri.tryParse(rawUri ?? '');
    final story = publicStory(uri);
    final tracked = story != null && validId(uri?.queryParameters['ref']);
    if (story != null) Referral.instance.noteIncomingStory();
    final target = tracked
        ? NotificationTarget.ugc(submissionId: story, action: 'growth')
        : NotificationDeepLinkResolver.resolveFromUri(rawUri);
    if (target.type == NotificationTargetType.unknown) {
      // A real link opened the app but names nothing we can show: say so
      // instead of silently staying on Home. No link at all → nothing.
      if (rawUri != null && rawUri.trim().isNotEmpty) {
        unawaited(NotificationService.instance.showContentUnavailable());
      }
      return;
    }

    if (!NotificationNavigationGate.instance.isNavigationReady) {
      NotificationNavigationGate.instance.setPendingTarget(target);
      return;
    }

    await NotificationService.instance.navigateToTarget(target);
  }
}
