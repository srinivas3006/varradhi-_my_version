import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/spotlight_screen.dart';
import 'package:vaaradhi/spotlight/spotlight_screen.dart'
    show SpotlightModeToggle;

class _EmptyApi implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(
          RequestOptions o, Stream<Uint8List>? _, Future<void>? __) async =>
      ResponseBody.fromString(
        jsonEncode({'data': [], 'meta': {}, 'errors': null}),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets(
      'Telugu labels stay inside the selected pill at different widths and scales',
      (tester) async {
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
    const mainLabel = 'ప్రధాన వార్తలు';
    const localLabel = 'స్థానికం';
    Rect painted(Finder finder) {
      final box = tester.renderObject<RenderBox>(finder);
      return MatrixUtils.transformRect(
          box.getTransformTo(null), Offset.zero & box.size);
    }

    for (final width in [120.0, 152.0, 160.0, 182.0, 192.0]) {
      for (final scale in [1.0, 1.5, 2.0]) {
        var selected = false;
        await tester.pumpWidget(MaterialApp(
            home: Scaffold(
          body: MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(scale)),
            child: Center(
                child: RepaintBoundary(
              key: const Key('preview'),
              child: ColoredBox(
                color: const Color(0xff4e4c40),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: SizedBox(
                    width: width,
                    child: DefaultTextStyle.merge(
                      style: const TextStyle(fontFamily: 'Mandali'),
                      child: StatefulBuilder(
                          builder: (_, change) => SpotlightModeToggle(
                                mainLabel: mainLabel,
                                localLabel: localLabel,
                                local: selected,
                                onChanged: (value) =>
                                    change(() => selected = value),
                              )),
                    ),
                  ),
                ),
              ),
            )),
          ),
        )));
        await tester.pumpAndSettle();
        for (final local in [false, true, false]) {
          if (local != selected) {
            await tester.tap(find.text(local ? localLabel : mainLabel));
            await tester.pumpAndSettle();
          }
          expect(selected, local);
          final main = painted(find.text(mainLabel));
          final nearby = painted(find.text(localLabel));
          final active = local ? nearby : main;
          final pill =
              painted(find.byKey(const Key('spotlight_mode_highlight')))
                  .deflate(3);
          expect(main.right, lessThan(nearby.left));
          expect(active.left - pill.left, greaterThanOrEqualTo(6.9));
          expect(pill.right - active.right, greaterThanOrEqualTo(6.9));
          expect(active.top, greaterThan(pill.top));
          expect(active.bottom, lessThan(pill.bottom));
          expect(tester.takeException(), isNull);
          const output = String.fromEnvironment('TAB_PREVIEW');
          if (output.isNotEmpty && width == 160 && scale == 1) {
            final boundary = tester.renderObject<RenderRepaintBoundary>(
                find.byKey(const Key('preview')));
            await tester.runAsync(() async {
              final image = await boundary.toImage(pixelRatio: 3);
              final bytes =
                  await image.toByteData(format: ui.ImageByteFormat.png);
              File('$output/tab-$local.png')
                  .writeAsBytesSync(bytes!.buffer.asUint8List());
              image.dispose();
            });
          }
        }
      }
    }
  });

  testWidgets('Spotlight\'s top and bottom bars are slim, targets stay 48pt',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    ApiClient.instance.dio.httpClientAdapter = _EmptyApi();
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    await tester
        .pumpWidget(const MaterialApp(home: SpotlightScreen(isLocal: false)));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    // Top bar: a 48pt row; the toggle pill is slimmer than before (42pt).
    final toggle =
        tester.getSize(find.byKey(const Key('spotlight_mode_toggle')));
    expect(toggle.height, 36);
    expect(tester.getCenter(find.byKey(const Key('spotlight_mode_toggle'))).dx,
        closeTo(195, .5),
        reason: 'Main/Local switch is centred on the screen');
    final profile =
        tester.getRect(find.byKey(const Key('spotlight_profile_btn')));
    expect(profile.size, const Size(48, 48),
        reason: 'Android 48pt touch target kept');
    // Whole top bar (no status bar in tests) is at most 56pt — was ~66.
    expect(profile.bottom, lessThanOrEqualTo(56));

    // Post button: a 36pt disc.
    expect(tester.getSize(find.byKey(const Key('spotlight_post_btn'))),
        const Size(36, 36));

    // Bottom bar: 48pt row + 2 + 2 + 4pt — was 8 + 48 + 12 = 68.
    final bottom =
        tester.getSize(find.byKey(const Key('spotlight_bottom_bar')));
    expect(bottom.height, lessThanOrEqualTo(57));
    expect(tester.getSize(find.byKey(const Key('spotlight_refresh_btn'))),
        const Size(48, 48));

    for (final width in [280.0, 320.0, 360.0, 412.0, 600.0]) {
      await tester.binding.setSurfaceSize(Size(width, 800));
      await tester.pump();
      final pill =
          tester.getRect(find.byKey(const Key('spotlight_mode_toggle')));
      final left =
          tester.getRect(find.byKey(const Key('spotlight_profile_btn')));
      final right =
          tester.getRect(find.byKey(const Key('spotlight_top_stories_btn')));
      expect(left.right, lessThanOrEqualTo(pill.left));
      expect(pill.right, lessThanOrEqualTo(right.left));
      expect(tester.takeException(), isNull);
    }
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 5));
  });
}
