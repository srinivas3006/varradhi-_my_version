import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player_platform_interface/video_player_platform_interface.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/box_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/floating_three_d_ad.dart';
import 'package:vaaradhi/widgets/ads/native_ad_card.dart';
import 'package:vaaradhi/widgets/ads/video_ad_card.dart';

import 'ad_experience_test.dart' as fixtures;
import 'ad_phase2_video_test.dart' show ControlledPlayer;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });

  testWidgets('native host preserves declared format despite attached video',
      (t) async {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'handover-routing';
    for (final format in ['native', 'box']) {
      final ad = fixtures.offer(format, 'feed', destination: '').copyWith(
          imageUrl: '', videoUrl: 'https://fixture.invalid/attached.mp4');
      await t.pumpWidget(MaterialApp(
          home: Scaffold(
              body: AdActivityScope(
                  active: false,
                  child: SingleChildScrollView(child: NativeAdCard(ad: ad))))));
      await t.pump();
      expect(find.byType(VideoAdCard), findsNothing);
      if (format == 'box') expect(find.byType(BoxAdWidget), findsOneWidget);
      await t.pumpWidget(const SizedBox());
      await t.pump();
    }
  });

  testWidgets(
      'floating video pauses when inactive, hidden or backgrounded and never loops',
      (t) async {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'handover-floating';
    final previousPlayer = VideoPlayerPlatform.instance;
    final previousApi = ApiClient.instance.dio.httpClientAdapter;
    final player = ControlledPlayer(const Size(1080, 1920));
    final api = fixtures.TraceApi();
    VideoPlayerPlatform.instance = player;
    ApiClient.instance.dio.httpClientAdapter = api;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    addTearDown(() {
      VideoPlayerPlatform.instance = previousPlayer;
      ApiClient.instance.dio.httpClientAdapter = previousApi;
    });
    final ad = fixtures.offer('three_d', 'feed', destination: '').copyWith(
        imageUrl: '', videoUrl: 'https://fixture.invalid/creative.mp4');
    Widget host({required bool active, bool hidden = false}) {
      return MaterialApp(
        home: Builder(builder: (context) {
          return MediaQuery(
            data: MediaQuery.of(context).copyWith(disableAnimations: true),
            child: Scaffold(
              body: AdActivityScope(
                active: active,
                child: Offstage(
                  offstage: hidden,
                  child:
                      Center(child: FloatingThreeDAd(ad: ad, onClose: () {})),
                ),
              ),
            ),
          );
        }),
      );
    }

    Future<void> frames() async {
      for (var i = 0; i < 8; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
    }

    await t.pumpWidget(host(active: false));
    await frames();
    expect(player.played, isEmpty);
    expect(api.calls, isEmpty, reason: 'preload is not an impression');
    expect(player.loops, contains(false));
    expect(player.loops, isNot(contains(true)));
    await t.pumpWidget(host(active: true));
    await frames();
    expect(player.played, isNotEmpty);
    final pauseCount = player.paused.length;
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await t.pump();
    expect(player.paused.length, greaterThan(pauseCount));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pump();
    final beforeHide = player.paused.length;
    await t.pumpWidget(host(active: true, hidden: true));
    await frames();
    expect(player.paused.length, greaterThan(beforeHide));
    await t.pumpWidget(const SizedBox());
    await t.pumpAndSettle();
    await t
        .runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
    expect(player.disposed, [0]);
  });
}
