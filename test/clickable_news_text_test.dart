import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/clickable_news_text.dart';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';

void main() {
  test('bare domains in Telugu news use HTTPS and keep original offsets', () {
    const story = 'డిసెంబర్ 22. వెబ్‌సైట్: upsconline.nic.in '
        '(EXAMPLE.COM/apply?post=451#form), portal.gov.in। '
        'school.edu, example.org. వార్తలు example.co.in!';
    final links = newsLinks(story).toList();
    expect(links.map((m) => story.substring(m.start, m.end)), [
      'upsconline.nic.in',
      'EXAMPLE.COM/apply?post=451#form',
      'portal.gov.in',
      'school.edu',
      'example.org',
      'example.co.in',
    ]);
    expect(links.first.uri.toString(), 'https://upsconline.nic.in');
    expect(links[1].uri.toString(), 'https://example.com/apply?post=451#form');
  });

  test('Telugu and English punctuation stays outside the address', () {
    const story = 'వివరాలు (https://example.org/wiki/News_(India)). '
        'చూడండి www.telangana.gov.in, HTTP://example.com/a?x=1&b=2#top।';
    final links = newsLinks(story).toList();
    expect(links.map((m) => story.substring(m.start, m.end)), [
      'https://example.org/wiki/News_(India)',
      'www.telangana.gov.in',
      'HTTP://example.com/a?x=1&b=2#top',
    ]);
    expect(links[1].uri.toString(), 'https://www.telangana.gov.in');
    expect(links.last.uri.fragment, 'top');
    expect(links.last.uri.query, 'x=1&b=2');
  });

  test('ignores malformed, shortened and disguised addresses', () {
    for (final text in [
      'javascript:https://fake.com',
      'intent://example.com',
      'file:///www.example.org',
      'user@www.example.org',
      'contact@upsconline.nic.in',
      'mailto:example.com',
      'example.com@fake.org',
      'example.com:99999',
      'example.com/path…',
      'example.com...',
      'notice.pdf photo.jpg 1.8.7 56.100',
      'example..in',
      'https://example.org@fake.com',
      'https://',
      'www.',
      'https://a..org',
      'https://example.org:99999',
      'https://example.org/story…',
      'www.example.org/story...',
      'https://example.org/a\u202Eb',
      r'https://example.org\@fake.org',
    ]) {
      expect(newsLinks(text), isEmpty, reason: text);
    }
    final long = 'https://example.org/${'a' * 800}';
    final excerpt = SpotlightNewsCard.storyExcerpt(long);
    expect(excerpt.truncated, isTrue);
    expect(newsLinks(excerpt.text), isEmpty);
    expect(newsLinks(long).single.uri.toString(), long);
  });

  testWidgets('link tap wins over card tap, drag scrolls and URL updates',
      (tester) async {
    final opened = <Uri>[];
    var taps = 0;
    var drags = 0;
    Widget card(String address, Brightness mode) => MaterialApp(
          theme: ThemeData(brightness: mode),
          home: Scaffold(
              body: GestureDetector(
            onTap: () => taps++,
            onVerticalDragUpdate: (_) => drags++,
            child: ClickableNewsText(
              TextSpan(children: [
                const TextSpan(text: 'Read '),
                TextSpan(text: address),
                const TextSpan(text: '\n', style: TextStyle(fontSize: 9)),
                const TextSpan(text: 'మరిన్ని వివరాలు'),
              ]),
              style: const TextStyle(fontSize: 16),
              openLink: (uri) async {
                opened.add(uri);
                return true;
              },
            ),
          )),
        );
    final rich = find.descendant(
        of: find.byType(ClickableNewsText), matching: find.byType(RichText));
    Offset at(int i) {
      final paragraph = tester.renderObject<RenderParagraph>(rich);
      final box = paragraph
          .getBoxesForSelection(
              TextSelection(baseOffset: i, extentOffset: i + 1))
          .first;
      return paragraph.localToGlobal(box.toRect().center);
    }

    for (final mode in Brightness.values) {
      final url =
          mode == Brightness.light ? 'upsconline.nic.in' : 'example.com/apply';
      await tester.pumpWidget(card(url, mode));
      await tester.pumpAndSettle();
      final span = tester.widget<RichText>(rich).text;
      expect(span.toPlainText(), 'Read $url\nమరిన్ని వివరాలు');
      final link = span.getSpanForPosition(const TextPosition(offset: 7))!;
      expect(link.style?.decoration, TextDecoration.underline);
      expect(
          link.style?.color,
          mode == Brightness.dark
              ? const Color(0xff82baff)
              : const Color(0xff075cbf));
      await tester.tapAt(at(7));
      await tester.pump();
      expect(opened.last, Uri.parse('https://$url'));
      await tester.tapAt(at(1));
      await tester.dragFrom(at(7), const Offset(0, 90));
      await tester.pump();
    }
    expect(taps, 2);
    expect(opened, hasLength(2));
    expect(drags, greaterThan(0));
  });

  testWidgets('launch failure shows feedback and allows retry', (tester) async {
    var calls = 0;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
      body: ClickableNewsText(
        const TextSpan(text: 'https://example.org'),
        style: const TextStyle(fontSize: 16),
        openLink: (_) async => ++calls > 1,
      ),
    )));
    await tester.tap(find.byType(ClickableNewsText));
    await tester.pump();
    expect(find.byType(SnackBar), findsOneWidget);
    await tester.tap(find.byType(ClickableNewsText));
    expect(calls, 2);
  });
}
