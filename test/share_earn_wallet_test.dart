import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/reporter_wallet_screen.dart';
import 'package:vaaradhi/state/app_state.dart';

class _Rewards implements HttpClientAdapter {
  bool unavailable = false;
  bool missingRate = false;
  int posts = 0;
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? stream, Future<void>? cancel) async {
    Object data = [];
    if (o.path.endsWith('/wallet/')) {
      data = {
        'available_coins': 42,
        'minimum_withdrawal_coins': 12,
        if (!missingRate) 'coin_value_rupees': '2.50',
        'available_value_rupees': '105.00',
      };
    } else if (o.path.endsWith('/payouts/')) {
      if (o.method == 'POST') {
        posts++;
        unavailable = true;
        throw DioException(
            requestOptions: o, type: DioExceptionType.receiveTimeout);
      }
      if (unavailable) data = {'unexpected': true};
    } else if (o.path.endsWith('/progress/')) {
      data = {'qualified_readers': 2, 'credited_bonus_coins': 4};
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
  testWidgets(
      'uncertain payout waits for valid history and malformed wallet hides stale terms',
      (t) async {
    SharedPreferences.setMockInitialValues({});
    final dio = ApiClient.instance.dio;
    final old = dio.httpClientAdapter;
    final mock = _Rewards();
    dio.httpClientAdapter = mock;
    AppState.instance.isLoggedIn = true;
    addTearDown(() {
      dio.httpClientAdapter = old;
      AppState.instance.isLoggedIn = false;
      t.view.reset();
    });
    t.view.physicalSize = const Size(650, 1400);
    t.view.devicePixelRatio = 1;
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
    Future<void> settle() async {
      for (var i = 0; i < 8; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
    }

    Future<void> reload() async {
      final refresh = t.widget<RefreshIndicator>(find.byType(RefreshIndicator));
      final result = refresh.onRefresh();
      await settle();
      await result;
    }

    await t.pumpWidget(MaterialApp(
        theme: ThemeData(fontFamily: 'Mandali'),
        home: const ReporterWalletScreen()));
    await settle();
    final withdraw = find.byKey(const Key('wallet_withdraw'));
    expect(
        t.widget<Text>(find.byKey(const Key('wallet_available_rupees'))).data,
        '₹105.00');
    await t.tap(withdraw);
    await settle();
    await t.enterText(find.byKey(const Key('redeem_upi')), 'test@upi');
    await t.tap(find.byKey(const Key('redeem_submit')));
    await settle();
    expect(mock.posts, 1);
    expect(t.widget<ElevatedButton>(withdraw).onPressed, isNull);
    mock.unavailable = false;
    await reload();
    expect(t.widget<ElevatedButton>(withdraw).onPressed, isNotNull);
    mock.missingRate = true;
    await reload();
    expect(withdraw, findsNothing);
    expect(mock.posts, 1);
    await t.pumpWidget(const SizedBox.shrink());
    await t.pump(const Duration(seconds: 10));
  });
}
