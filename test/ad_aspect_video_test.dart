import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player/video_player.dart' show VideoPlayer;
import 'package:video_player_platform_interface/video_player_platform_interface.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/core/media/video_player_widget.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/video_ad_card.dart';
import 'ad_phase2_video_test.dart' show ControlledPlayer;
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => Directory.systemTemp.path);
  });
  final rows = <Map<String, dynamic>>[];
  tearDownAll(() {
    final output = Directory('build/reports/final-immersive-viewport')
      ..createSync(recursive: true);
    File('${output.path}/video-geometry.json')
        .writeAsStringSync(jsonEncode(rows));
  });
  const viewport = Size(393, 852);
  for (final source in [
    const Size(1080, 1920),
    viewport,
    const Size(1080, 1080),
    const Size(1920, 1080),
  ]) {
    for (final full in [true, false]) {
      testWidgets('decoded video $source full=$full retains source geometry',
          (t) async {
        final previous = VideoPlayerPlatform.instance;
        final adapter = ApiClient.instance.dio.httpClientAdapter;
        final platformPlayer = ControlledPlayer(source);
        VideoPlayerPlatform.instance = platformPlayer;
        ApiClient.instance.dio.httpClientAdapter = fixture.TraceApi();
        addTearDown(() {
          VideoPlayerPlatform.instance = previous;
          ApiClient.instance.dio.httpClientAdapter = adapter;
        });
        AppState.instance.deviceId = 'aspect-video-fixture';
        AppState.instance.authToken = null;
        VisibilityDetectorController.instance.updateInterval = Duration.zero;
        await t.binding.setSurfaceSize(viewport);
        addTearDown(() => t.binding.setSurfaceSize(null));
        final ad = fixture.offer('video', 'feed', destination: '').copyWith(
            imageUrl: '', videoUrl: 'https://fixture.invalid/aspect.mp4');
        final card = AdActivityScope(
            active: true,
            child: VideoAdCard(ad: ad, fullScreen: full, showDetails: false));
        await t.pumpWidget(MaterialApp(
            home: Scaffold(
                body: full ? card : SingleChildScrollView(child: card))));
        for (var i = 0; i < 10; i++) {
          await t.pump(const Duration(milliseconds: 100));
        }
        final player = find.byType(VideoPlayerWidget);
        final texture = find.byType(VideoPlayer);
        expect(player, findsOneWidget);
        expect(texture, findsOneWidget);
        final textureState = t.state(texture);
        final widget = t.widget<VideoPlayerWidget>(player);
        final box = t.getSize(player);
        final standardVideo = source == const Size(1080, 1920);
        final fills = full && (source == viewport || standardVideo);
        expect(widget.fit, fills ? BoxFit.cover : BoxFit.contain);
        expect(widget.controller.value.aspectRatio,
            closeTo(source.aspectRatio, .00001));
        // The outer inline frame remains 16:9; only the fitted foreground
        // counts toward creative visibility.
        expect(box.aspectRatio,
            closeTo(fills ? viewport.aspectRatio : source.aspectRatio, .00001));
        if (full) {
          final surface = find.byKey(const Key('video_ad_media_viewport'));
          expect(t.getRect(surface), Offset.zero & viewport);
          final expected = fills
              ? viewport
              : applyBoxFit(BoxFit.contain, source, viewport).destination;
          expect(box.width, closeTo(expected.width, .00001));
          expect(box.height, closeTo(expected.height, .00001));
          for (final aspect in [16.0, 18.0, 19.5, 20.0, 21.0]) {
            final resized = Size(viewport.width, viewport.width * aspect / 9);
            await t.binding.setSurfaceSize(resized);
            await t.pump();
            expect(t.getSize(surface), resized);
            expect(texture, findsOneWidget);
            expect(t.state(texture), same(textureState));
            expect(t.widget<VideoPlayerWidget>(player).controller,
                same(widget.controller));
            final expectedSize =
                standardVideo || (source == viewport && aspect >= 20)
                    ? resized
                    : applyBoxFit(BoxFit.contain, source, resized).destination;
            final visible = t.getRect(player);
            expect(visible.width, closeTo(expectedSize.width, .00001));
            expect(visible.height, closeTo(expectedSize.height, .00001));
            expect(visible.center.dx, closeTo(resized.width / 2, .00001));
            expect(visible.center.dy, closeTo(resized.height / 2, .00001));
          }
        }
        expect(platformPlayer.events.keys, [0]);
        rows.add({
          'source': [source.width, source.height],
          'full_screen': full,
          'viewport': [viewport.width, viewport.height],
          'box': [box.width, box.height],
          'fit': widget.fit.toString(),
          'rendered_video_surfaces': texture.evaluate().length,
          'platform_players': platformPlayer.events.length,
          'native_playback': false,
          'inline_portrait_limitation': !full && source.aspectRatio < 1
        });
        await t.pumpWidget(const SizedBox.shrink());
        await t.pumpAndSettle(const Duration(milliseconds: 100));
        await t.runAsync(() async {
          await Future<void>.delayed(const Duration(milliseconds: 50));
        });
        expect(platformPlayer.disposed, [0]);
      });
    }
  }
}
