import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/home_bottom_sticky_ad.dart';
import 'package:vaaradhi/widgets/ads/bottom_sticky_ad_banner.dart';

class StickyApi implements HttpClientAdapter {
  bool show = true;
  String type = 'bottom_sticky';
  final calls = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    calls.add(o);
    return ResponseBody.fromString(
        jsonEncode({
          'data': {
            'should_show': show,
            'ads': [
              {
                'id': 'home-ad',
                'ad_type': type,
                'placement_zone': 'feed',
                'tracking': {
                  'tracking_version': 2,
                  'exposure_id': 'home-offer',
                  'exposure_expires_at': DateTime.now()
                      .add(const Duration(minutes: 4))
                      .toIso8601String()
                },
              }
            ]
          },
          'meta': {},
          'errors': null
        }),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
            (_) async => null);
    AppState.instance.deviceId = 'home-sticky-test';
    AppState.instance.isLoggedIn = false;
    AppState.instance.hasValidLocation = false;
  });
  for (final show in [true, false]) {
    testWidgets(
        'Home sticky respects should_show=$show without waiting for pacer',
        (tester) async {
      final api = StickyApi()..show = show;
      final dio = Dio(BaseOptions(baseUrl: 'https://test.invalid'))
        ..httpClientAdapter = api;
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: Align(
                  alignment: Alignment.bottomCenter,
                  child: HomeBottomStickyAd(
                      repository: AdRepository.test(dio: dio))))));
      await tester.pumpAndSettle();
      expect(api.calls.length, 1);
      expect(api.calls.single.data, containsPair('ad_type', 'bottom_sticky'));
      expect(api.calls.single.data, containsPair('slot', 'home_bottom_sticky'));
      expect((api.calls.single.data as Map).containsKey('lang'), isFalse);
      expect(find.byType(BottomStickyAdBanner),
          show ? findsOneWidget : findsNothing);
      await tester.pump();
      expect(api.calls.length, 1);
      if (show) {
        // Invoke the host callback without generating a fixture dismiss event.
        tester
            .widget<BottomStickyAdBanner>(find.byType(BottomStickyAdBanner))
            .onDismiss!();
        await tester.pump();
        expect(find.byType(BottomStickyAdBanner), findsNothing);
      }
      await tester.pumpWidget(const SizedBox.shrink());
      dio.close();
    });
  }
}
