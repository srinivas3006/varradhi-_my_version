import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/native_ad_card.dart';
import 'package:vaaradhi/widgets/ads/ad_presentation.dart';
import '../tools/ad_aspect_fixtures.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('same offer resize/theme/creative tap preserves exact commercial sequence',
      (t) async {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'aspect-commercial-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final api = fixture.TraceApi();
    final previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'),
            (_) async => true);
    await t.binding.setSurfaceSize(const Size(500, 1100));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final ad = fixture
        .offer('native', 'feed')
        .copyWith(imageUrl: await cacheAuditArtwork('commercial', 1200, 628));
    Widget host(Brightness b) => MaterialApp(
        theme: ThemeData(brightness: b),
        home:
            Scaffold(body: SingleChildScrollView(child: NativeAdCard(ad: ad))));
    await t.pumpWidget(host(Brightness.light));
    await t.pump();
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    await t.pumpWidget(host(Brightness.dark));
    await t.pump(const Duration(seconds: 2));
    // Learn-more buttons were removed by product request; the creative remains clickable.
    expect(find.byType(FilledButton), findsNothing);
    await t.tap(find.ancestor(of: find.byType(AdArtwork),
        matching: find.byType(InkWell)).first);
    await t.pump();
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    final rows =
        api.calls.map((c) => {'path': c.path, 'payload': c.data}).toList();
    expect(api.calls.map((c) => c.path), [
      '/api/v1/ads/event/',
      '/api/v1/ads/event/',
      '/api/v1/ads/click-through/'
    ]);
    expect(
        api.calls.where((c) => c.data['event_type'] == 'impression').length, 1);
    expect(api.calls.where((c) => c.data['event_type'] == 'viewability').length,
        1);
    const phase = String.fromEnvironment('AUDIT_PHASE', defaultValue: 'after');
    const reportDir = String.fromEnvironment('ADS_ACCEPTANCE_REPORT_DIR');
    final output = reportDir.isEmpty
        ? 'build/reports/ad-aspect-audit-20261126/$phase'
        : reportDir;
    Directory(output).createSync(recursive: true);
    File('$output/commercial-trace.json')
        .writeAsStringSync(jsonEncode(rows));
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
  });
}
