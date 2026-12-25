import 'dart:async';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:plugin_platform_interface/plugin_platform_interface.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player_platform_interface/video_player_platform_interface.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/video_ad_card.dart';

import 'ad_experience_test.dart' as fixtures;

class ControlledPlayer extends VideoPlayerPlatform
    with MockPlatformInterfaceMixin {
  ControlledPlayer(this.size);
  final Size size;
  final events = <int, StreamController<VideoEvent>>{};
  final volumes = <double>[];
  final loops = <bool>[];
  final played = <int>[];
  final paused = <int>[];
  final disposed = <int>[];
  @override
  Future<void> init() async {}
  @override
  Future<int?> createWithOptions(VideoCreationOptions options) async {
    final id = events.length;
    events[id] = StreamController<VideoEvent>();
    scheduleMicrotask(() => events[id]!.add(VideoEvent(
        eventType: VideoEventType.initialized,
        duration: const Duration(seconds: 20),
        size: size)));
    return id;
  }

  @override
  Stream<VideoEvent> videoEventsFor(int playerId) => events[playerId]!.stream;
  @override
  Future<void> dispose(int playerId) async {
    disposed.add(playerId);
  }

  @override
  Future<void> play(int playerId) async {
    played.add(playerId);
  }

  @override
  Future<void> pause(int playerId) async {
    paused.add(playerId);
  }

  @override
  Future<void> setLooping(int playerId, bool looping) async {
    loops.add(looping);
  }

  @override
  Future<void> setVolume(int playerId, double volume) async {
    volumes.add(volume);
  }

  @override
  Future<void> setPlaybackSpeed(int playerId, double speed) async {}
  @override
  Future<void> seekTo(int playerId, Duration position) async {}
  @override
  Future<Duration> getPosition(int playerId) async => played.contains(playerId)
      ? const Duration(milliseconds: 200)
      : Duration.zero;
  @override
  Future<void> setMixWithOthers(bool mixWithOthers) async {}
  @override
  Widget buildViewWithOptions(VideoViewOptions options) =>
      const ColoredBox(color: Colors.blue);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late VideoPlayerPlatform previousPlayer;
  late HttpClientAdapter previousAdapter;
  setUp(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => Directory.systemTemp.path);
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'phase2-controlled-video';
    AppState.instance.authToken = null;
    previousPlayer = VideoPlayerPlatform.instance;
    previousAdapter = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = fixtures.TraceApi();
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
  });
  tearDown(() {
    VideoPlayerPlatform.instance = previousPlayer;
    ApiClient.instance.dio.httpClientAdapter = previousAdapter;
  });
  for (final size in [
    const Size(1080, 1920),
    const Size(1920, 1080),
    const Size(1080, 1080)
  ]) {
    for (final full in [false, true]) {
      testWidgets(
          'valid v2 video $size fullScreen=$full lifecycle and ownership',
          (t) async {
        final player = ControlledPlayer(size);
        VideoPlayerPlatform.instance = player;
        final ad = fixtures.offer('video', 'feed', destination: '').copyWith(
            imageUrl: '', videoUrl: 'https://fixture.invalid/video.mp4');
        Widget host(bool active, Brightness brightness) => MaterialApp(
            theme: ThemeData(brightness: brightness),
            home: Scaffold(
                body: AdActivityScope(
                    active: active,
                    child: VideoAdCard(ad: ad, fullScreen: full))));
        if (full) {
          await t.pumpWidget(host(false, Brightness.light));
          for (var i = 0; i < 4; i++) {
            await t.pump(const Duration(milliseconds: 100));
          }
          expect(player.events.length, 1);
          expect(player.played, isEmpty,
              reason: 'preloaded adjacent page must stay paused');
          expect(
              (ApiClient.instance.dio.httpClientAdapter as fixtures.TraceApi)
                  .calls,
              isEmpty,
              reason: 'preloading must not count as an impression');
        }
        await t.pumpWidget(host(true, Brightness.light));
        for (var i = 0; i < 8; i++) {
          await t.pump(const Duration(milliseconds: 100));
        }
        expect(t.takeException(), isNull);
        expect(player.events.length, 1, reason: 'one player per exposure');
        expect(player.played, isNotEmpty);
        expect(player.volumes, contains(full ? 1.0 : 0.0));
        expect(player.loops, isNot(contains(true)));
        await t.tap(find.byKey(const Key('video_ad_mute')));
        await t.pump();
        expect(player.volumes.last, full ? 0.0 : 1.0);
        t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
        await t.pump();
        final playsInBackground = player.played.length;
        await t.pump(const Duration(milliseconds: 100));
        expect(player.played.length, playsInBackground);
        t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await t.pump();
        expect(player.played.length, greaterThan(playsInBackground));
        await t.pumpWidget(host(true, Brightness.dark));
        await t.pump();
        expect(player.events.length, 1,
            reason: 'theme rebuild preserves player');
        final pauseCount = player.paused.length;
        await t.pumpWidget(host(false, Brightness.dark));
        await t.pump();
        expect(player.paused.length, greaterThan(pauseCount));
        await t.pumpWidget(const SizedBox());
        // VideoPlayerController releases the platform texture asynchronously.
        await t.pumpAndSettle(const Duration(milliseconds: 100));
        await t.runAsync(() async {
          await Future<void>.delayed(const Duration(milliseconds: 50));
        });
        expect(player.disposed, [0]);
      });
    }
  }
}
