import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/home_screen.dart';
import 'package:vaaradhi/services/analytics_queue.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';

class _Api implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? b, Future<void>? c) async {
    dynamic data = [];
    if (o.path == '/api/v1/ads/decision/') {
      data = {
        'should_show': true,
        'ads': [
          {
            'id': 'home-ad',
            'ad_type': 'bottom_sticky',
            'placement_zone': 'feed',
            'tracking': {
              'tracking_version': 2,
              'exposure_id': 'home-layout-offer',
              'exposure_expires_at': DateTime.now()
                  .add(const Duration(minutes: 5))
                  .toIso8601String()
            }
          }
        ]
      };
    }
    return ResponseBody.fromString(
        jsonEncode({'data': data, 'meta': {}, 'errors': null}), 200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final size in [
    const Size(320, 568),
    const Size(393, 852),
    const Size(800, 1280)
  ]) {
    testWidgets('actual Home sticky clears raised Post button $size',
        (t) async {
      SharedPreferences.setMockInitialValues({});
      AppState.instance.deviceId = 'home-layout-fixture';
      AppState.instance.authToken = null;
      AppState.instance.hasValidLocation = false;
      AppState.instance.contentLanguagePrompted = true;
      VisibilityDetectorController.instance.updateInterval = Duration.zero;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(
              const MethodChannel(
                  'plugins.it_nomads.com/flutter_secure_storage'),
              (_) async => null);
      final dio = ApiClient.instance.dio;
      final previous = dio.httpClientAdapter;
      dio.httpClientAdapter = _Api();
      addTearDown(() => dio.httpClientAdapter = previous);
      await t.binding.setSurfaceSize(size);
      addTearDown(() => t.binding.setSurfaceSize(null));
      await t.pumpWidget(const MaterialApp(home: HomeScreen()));
      for (var i = 0; i < 8; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
      final ad = t.getRect(find.byType(BottomStickyAdBanner));
      final post = t.getRect(find.byKey(const Key('nav_post_button')));
      expect(ad.bottom, lessThanOrEqualTo(post.top + .1));
      expect(ad.width, closeTo(size.width, .1));
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox.shrink());
      AnalyticsQueue.instance.resetForTest();
      await t.pump(const Duration(seconds: 3));
      AnalyticsQueue.instance.resetForTest();
    });
  }
}
