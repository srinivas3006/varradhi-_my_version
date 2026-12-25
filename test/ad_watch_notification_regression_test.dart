import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/ads/ad_exposure_tracker.dart';
import 'package:vaaradhi/core/ads/ad_video_measurement.dart';
import 'package:vaaradhi/models/ad_banner.dart';

void main() {
  late AdVideoMeasurement measurement;
  final start = DateTime.utc(2026, 11, 27);
  void sample(int wall, int position,
          {bool playing = true,
          bool active = true,
          bool discontinuity = false}) =>
      measurement.update(
          duration: const Duration(seconds: 20),
          position: Duration(milliseconds: position),
          playing: playing,
          active: active,
          discontinuity: discontinuity,
          at: start.add(Duration(milliseconds: wall)));

  setUp(() {
    // No issued exposure: measure time without sending network telemetry.
    measurement = AdVideoMeasurement(
        AdBanner.fromJson({'id': 'synthetic-video', 'ad_type': 'video'}),
        tracker: AdExposureTracker(dio: Dio()));
  });

  test('unchanged playing notifications do not erase normal watch time', () {
    sample(0, 0);
    sample(100, 0);
    sample(200, 0);
    sample(250, 250);
    sample(300, 250);
    sample(450, 250);
    sample(500, 500);
    expect(measurement.watchTimeMs, 500);
  });

  test('delayed progress callbacks preserve already observed playback time',
      () {
    sample(0, 0);
    sample(500, 250);
    sample(501, 500);
    sample(750, 750);
    sample(1000, 1000);
    expect(measurement.watchTimeMs, 1000);
  });

  test('unused active time cannot cross a pause', () {
    sample(0, 0);
    sample(500, 250);
    sample(501, 250, playing: false);
    sample(1000, 250);
    sample(1001, 500);
    expect(measurement.watchTimeMs, 251);
  });

  test('unused active time cannot cross a seek or buffering discontinuity', () {
    sample(0, 0);
    sample(500, 250);
    sample(501, 1250, discontinuity: true);
    sample(1000, 1250);
    sample(1001, 1500);
    expect(measurement.watchTimeMs, 251);
  });

  test('duplicate notifications never bridge paused or background intervals',
      () {
    sample(0, 0);
    sample(100, 0);
    sample(250, 250);
    sample(300, 250, playing: false);
    sample(2000, 250);
    sample(2100, 250);
    sample(2250, 500);
    sample(2500, 500, active: false);
    sample(5000, 500);
    sample(5250, 750);
    expect(measurement.watchTimeMs, 750);
  });

  test('a stalled position earns no time while duplicate updates arrive', () {
    sample(0, 0);
    for (var wall = 100; wall <= 10000; wall += 100) {
      sample(wall, 0);
    }
    expect(measurement.watchTimeMs, 0);
    sample(10100, 100);
    expect(measurement.watchTimeMs, 100);
  });

  test('an explicit seek resets the anchor after duplicate notifications', () {
    sample(0, 0);
    sample(100, 0);
    sample(200, 0);
    sample(250, 2000, discontinuity: true);
    sample(500, 2250);
    sample(600, 2250);
    sample(750, 2500);
    expect(measurement.watchTimeMs, 250);
  });
}
