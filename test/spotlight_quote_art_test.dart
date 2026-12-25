import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:screenshot/screenshot.dart';
import 'package:vaaradhi/widgets/feed/daily_greeting_widget.dart';

void main() {
  testWidgets(
      'Spotlight quote fills the phone and excludes Share from the exported picture',
      (t) async {
    final font = FontLoader('Mandali')
      ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'));
    await font.load();
    final icons = FontLoader('MaterialIcons')
      ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf'));
    await icons.load();
    const previewEmoji = String.fromEnvironment('PREVIEW_EMOJI');
    if (previewEmoji.isNotEmpty) {
      final bytes = await t.runAsync(() => File(previewEmoji).readAsBytes());
      final emoji = FontLoader('PreviewEmoji')
        ..addFont(Future.value(ByteData.sublistView(bytes!)));
      await emoji.load();
    }
    await t.binding.setSurfaceSize(const Size(360, 764));
    addTearDown(() => t.binding.setSurfaceSize(null));
    const example =
        'నిద్రలోనూ నిద్రపోనివ్వని లక్ష్యం ఒకవైపు అయితే......\n\nకుదురుగా కూర్చోనివ్వని కుటుంబ బాధ్యతలు మరోవైపు......\nఇదే.....\nసగటు మనిషి సమస్య...\n\n💐';
    for (final sample in {
      'telugu': example,
      'short': 'ప్రతి ఉదయం ఒక కొత్త అవకాశం.'
    }.entries) {
      final boundary = GlobalKey();
      await t.pumpWidget(MaterialApp(
          theme: ThemeData(
              fontFamily: 'Mandali',
              fontFamilyFallback: const ['PreviewEmoji']),
          home: Scaffold(
              body: RepaintBoundary(
                  key: boundary,
                  child: DailyGreetingWidget(
                    imageUrl: '',
                    title: sample.key == 'short' ? 'వారధి' : '',
                    quote: sample.value,
                    spotlight: true,
                    insets: const EdgeInsets.fromLTRB(16, 64, 16, 78),
                  )))));
      await t.pump();
      final art = find.byType(Screenshot);
      final button = find.byKey(const Key('spotlight_quote_share'));
      expect(find.descendant(of: art, matching: button), findsNothing);
      expect(find.descendant(of: art, matching: find.text(sample.value)),
          findsOneWidget);
      expect(t.getSize(art).width, 360);
      expect(t.getSize(art).height, greaterThanOrEqualTo(764));
      expect(t.getSize(button).height, greaterThanOrEqualTo(48));
      if (sample.key == 'short') {
        expect(t.getSize(art).height, 764);
        expect(t.getBottomLeft(button).dy, lessThanOrEqualTo(764 - 78));
      }
      if (const bool.fromEnvironment('QUOTE_PREVIEW')) {
        final box = boundary.currentContext!.findRenderObject()!
            as RenderRepaintBoundary;
        await t.runAsync(() async {
          final image = await box.toImage(pixelRatio: 1.5);
          final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
          File('build/reports/quote-design/${sample.key}.png')
              .writeAsBytesSync(bytes!.buffer.asUint8List());
          image.dispose();
        });
      }
      expect(t.takeException(), isNull);
    }
  });

  testWidgets(
      'large quote scrolls to the end before a fresh swipe changes pages',
      (t) async {
    await t.binding.setSurfaceSize(const Size(320, 568));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final pager = PageController();
    addTearDown(pager.dispose);
    await t.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
                data: const MediaQueryData(textScaler: TextScaler.linear(1.7)),
                child: PageView(
                    controller: pager,
                    scrollDirection: Axis.vertical,
                    children: [
                      DailyGreetingWidget(
                          imageUrl: '',
                          title: 'Writer',
                          quote: 'Long quote for the reader. ' * 20,
                          spotlight: true),
                      const Center(child: Text('Next story')),
                    ])))));
    final scroll = t
        .state<ScrollableState>(find.descendant(
            of: find.byType(SingleChildScrollView),
            matching: find.byType(Scrollable)))
        .position;
    expect(scroll.maxScrollExtent, greaterThan(0));
    scroll.jumpTo(scroll.maxScrollExtent - 60);
    await t.pump();
    await t.dragFrom(const Offset(160, 390), const Offset(0, -240));
    await t.pumpAndSettle();
    expect(pager.page, 0);
    expect(scroll.pixels, scroll.maxScrollExtent);
    await t.dragFrom(const Offset(160, 390), const Offset(0, -240));
    await t.pumpAndSettle();
    expect(pager.page, 1);
    expect(t.takeException(), isNull);
  });
}
