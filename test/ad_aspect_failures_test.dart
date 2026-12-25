import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/immersive_ad_page.dart';
import 'ad_experience_test.dart' as fixture;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  testWidgets(
      'failed poster auto-closes once without an impression or duplicate Skip',
      (t) async {
    AppState.instance.deviceId = 'aspect-error-fixture';
    AppState.instance.authToken = null;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    final previous = ApiClient.instance.dio.httpClientAdapter;
    final api = fixture.TraceApi();
    ApiClient.instance.dio.httpClientAdapter = api;
    addTearDown(() => ApiClient.instance.dio.httpClientAdapter = previous);
    var closed = 0;
    final ad = fixture.offer('poster', 'feed').copyWith(imageUrl: '');
    await t.pumpWidget(MaterialApp(
        home: ImmersiveAdPage(
            ad: ad,
            active: true,
            exposureKey: ad.exposureId,
            onClose: () => closed++,
            billboard: false)));
    await t.pump();
    expect(closed, 1);
    expect(
        api.calls.where((c) => c.data['event_type'] == 'impression'), isEmpty);
    await t.tap(find.byKey(const Key('immersive-ad-close')));
    await t.pump();
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(closed, 1);
    expect(
        api.calls.where((c) => c.data['event_type'] == 'impression'), isEmpty);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump();
  });
}
