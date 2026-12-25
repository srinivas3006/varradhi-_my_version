import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/models/news_article.dart';
import 'package:vaaradhi/services/sharing/share_content_builder.dart';
import 'package:vaaradhi/services/sharing/share_models.dart';
import 'package:vaaradhi/services/sharing/share_text_builder.dart';
import 'package:vaaradhi/utils/share_service.dart';

NewsArticle _article({
  String id = 'article-id',
  String slug = 'article-slug',
  String contentKind = 'article',
  String body = '',
  String summary = '',
}) {
  return NewsArticle(
    id: id,
    title: 'News',
    slug: slug,
    summary: summary,
    body: body,
    imageUrl: '',
    source: 'Vaaradhi',
    category: 'News',
    publishedAt: DateTime(2026),
    likes: 0,
    comments: 0,
    shares: 0,
    readTimeMinutes: 1,
    viewCount: 0,
    contentKind: contentKind,
  );
}

void main() {
  for (final count in [1, 149, 150, 151, 400]) {
    test('caption handles $count characters below the headline', () {
      final body = count < 149 ? 'a' : "${'a' * 147} ${'b' * (count - 148)}";
      final a = _article(body: body, summary: 'Short preview');
      final excerpt = count > 150 ? "${'a' * 147}..." : body;
      expect(ShareService.buildShareText(a),
          '📰 News\n\n$excerpt\n\n🔗 పూర్తి వార్త కోసం వారధిలో చదవండి:\nhttps://vaaradhinews.com/article/article-slug/');
      final content = ShareContentBuilder.fromArticle(a);
      expect(content.description, 'Short preview');
      expect(ShareTextBuilder.forMedia(content, ShareFormat.image),
          startsWith('News\n\n$excerpt\n\nRead on Vaaradhi News:'));
    });
  }

  test('Telugu UGC preview ends on a whole word with the link below', () {
    const story =
        'దక్షిణ కొరియాలో మోహరించిన అమెరికా బలగాల సంఖ్య తగ్గింపు లేదా ఉపసంహరణపై ఇరు దేశాల మధ్య ఎలాంటి చర్చలు జరగలేదని దక్షిణ కొరియా రక్షణ మంత్రిత్వ శాఖ స్పష్టం చేసింది. ఇటీవల జరిగిన రక్షణ మంత్రుల సమావేశంలోనూ ఈ అంశం ప్రస్తావనకు రాలేదని ప్రతినిధి చుంగ్ బిన్నా తెలిపారు. అమెరికా అధ్యక్షుడు డొనాల్డ్ ట్రంప్ చేసిన వ్యాఖ్యల నేపథ్యంలో దక్షిణ కొరియా ఈ వివరణ ఇచ్చింది.';
    final caption = ShareService.buildShareText(
        _article(id: 'report', contentKind: 'ugc', body: story));
    final excerpt = caption.split('\n\n')[1];
    expect(excerpt, '${story.split(' స్పష్టం').first}...');
    expect(excerpt.runes.length, 144);
    expect(caption, endsWith('https://vaaradhinews.com/ugc/report/'));
  });

  test('no broken Telugu words or oversized links and emoji count once', () {
    final prefix = '📰' * 144;
    expect(ShareTextBuilder.newsExcerpt(['$prefix  \n తెలుగు వార్త']),
        '$prefix...');
    expect(ShareTextBuilder.newsExcerpt(['📰' * 150]), '📰' * 150);
    expect(
        ShareTextBuilder.newsExcerpt(
            ['https://example.com/${'a' * 300}', 'Summary']),
        'Summary');
  });

  test('caption uses matching detail, strips tags and decodes entities', () {
    final detail = _article(
        body:
            '<p>తెలుగు&nbsp;వార్త</p><p>A &amp; B<br>today!</p><script>hidden</script>');
    final feed = _article(body: 'Preview');
    expect(ShareService.buildShareText(feed, detail: detail),
        contains('News\n\nతెలుగు వార్త A & B today!\n\n🔗'));
    expect(
        ShareService.buildShareText(feed,
            detail: _article(id: 'other', body: 'Wrong story')),
        contains('News\n\nPreview\n\n🔗'));
  });

  test('missing body uses the feed copy, then summary, then headline and link',
      () {
    final a = _article(body: '<p>&nbsp;</p>', summary: 'Summary');
    expect(
        ShareService.buildShareText(a, fallback: _article(body: 'Full text')),
        contains('News\n\nFull text\n\n🔗'));
    expect(ShareService.buildShareText(a), contains('News\n\nSummary\n\n🔗'));
    expect(
        ShareService.buildShareText(_article()), startsWith('📰 News\n\n🔗'));
  });

  test('article share link uses the backend detail slug', () {
    expect(
      ShareService.buildArticleDeepLink(_article()),
      'varadhi://article/article-slug',
    );
  });

  test('UGC share link routes to the public submission', () {
    expect(
      ShareService.buildArticleDeepLink(
        _article(id: 'ugc 123', contentKind: 'ugc'),
      ),
      'varadhi://ugc/ugc%20123',
    );
  });

  test('buildShareText: the title and exactly one link — the story', () {
    final article = _article(id: 'news-1', slug: 'telangana-news');
    final text = ShareService.buildShareText(article);

    expect(text, contains('News'));
    expect(text, contains('https://vaaradhinews.com/article/telangana-news/'));
    // That one link opens the app when installed, the Play Store otherwise.
    expect(text, isNot(contains('play.google.com')));
    expect(RegExp(r'https?://').allMatches(text).length, 1);
  });
}
