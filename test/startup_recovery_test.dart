import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/home_screen.dart';
import 'package:vaaradhi/screens/splash_screen.dart';
import 'package:vaaradhi/services/news_connection.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'production_reliability_test.dart' show ReleaseMockAdapter;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    NewsConnection.online.value = null;
    SharedPreferences.setMockInitialValues({});
    AppState.instance.contentLanguagePrompted = true;
  });
  for (final connected in [false, true]) {
    testWidgets(
        'failed launch requests leave Home accessible (network connected: $connected)',
        (t) async {
      const channel = MethodChannel('com.varadhi/news_connection');
      t.binding.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async => connected);
      final paths = <String>[];
      final dio = ApiClient.instance.dio;
      final old = dio.httpClientAdapter;
      addTearDown(() {
        dio.httpClientAdapter = old;
      });
      dio.httpClientAdapter = ReleaseMockAdapter((req) async {
        paths.add(req.path);
        throw DioException(
            requestOptions: req, type: DioExceptionType.connectionError);
      });
      await t.pumpWidget(const MaterialApp(home: SplashScreen()));
      await t.pump();
      await t.pump(const Duration(milliseconds: 550));
      await t.pump();
      await t.pump(const Duration(milliseconds: 400));
      await t.pump();
      if (connected) {
        for (var i = 0; i < 20; i++) {
          await t.pump(const Duration(milliseconds: 500));
        }
      }
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(find.byType(SpotlightScreenView), findsNothing);
      expect(find.text('Unable to connect to the news service.'), findsNothing);
      expect(paths, isNot(contains('/api/v1/health/')));
      expect(paths, contains('/api/v1/feed/home/'));
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 2));
    });
  }
  testWidgets('reconnect coalesces failures and success cancels retry',
      (t) async {
    var calls = 0;
    final retry = NewsRecovery(() => calls++);
    addTearDown(retry.dispose);
    NewsConnection.online.value = false;
    retry.failed();
    NewsConnection.online.value = true;
    await t.pump(const Duration(milliseconds: 400));
    expect(calls, 1);
    retry.reset();
    await t.pump(const Duration(seconds: 40));
    expect(calls, 1);
  });
  testWidgets('retries stop while paused or disposed and respect server delay',
      (t) async {
    var calls = 0;
    final retry = NewsRecovery(() => calls++);
    retry.failed(cooldown: const Duration(seconds: 10));
    NewsConnection.online.value = true;
    await t.pump(const Duration(seconds: 4));
    expect(calls, 0);
    retry.pause();
    await t.pump(const Duration(seconds: 20));
    expect(calls, 0);
    retry.resume();
    await t.pump(const Duration(seconds: 11));
    expect(calls, 1);
    retry.failed();
    retry.dispose();
    await t.pump(const Duration(seconds: 20));
    expect(calls, 1);
  });
}
