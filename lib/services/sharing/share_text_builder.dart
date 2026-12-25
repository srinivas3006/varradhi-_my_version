import 'package:html/dom.dart' as dom;
import 'package:html/parser.dart' as html;

import 'share_models.dart';

/// The text that accompanies every share.
///
/// Kept apart from the transport so the wording is asserted directly in
/// tests, and so no screen invents its own phrasing.
class ShareTextBuilder {
  const ShareTextBuilder._();

  static const _limit = 150;
  static const _suffix = '...';
  static final _whitespace = RegExp(r'\s+');

  /// Count Unicode code points including spaces and the truncation marker.
  /// Cut only at whitespace so Telugu words and emoji stay intact.
  static String newsExcerpt(Iterable<String> sources) {
    for (final source in sources) {
      var text = source.trim();
      if (text.isEmpty) continue;
      if (text.contains('<') || text.contains('&')) {
        final fragment = html.parseFragment(text);
        for (final node in fragment.querySelectorAll('script,style,template')) {
          node.remove();
        }
        for (final block in fragment.querySelectorAll(
            'p,br,div,li,h1,h2,h3,h4,h5,h6,blockquote,section,article,tr,td')) {
          block.nodes.insert(0, dom.Text(' '));
          block.nodes.add(dom.Text(' '));
        }
        text = fragment.text ?? '';
      }
      text = text.replaceAll(_whitespace, ' ').trim();
      if (text.isEmpty) continue;
      final prefix = text.runes.take(_limit + 1).toList();
      if (prefix.length <= _limit) return text;
      // Look one character past the budget to retain an exact-fit word.
      final boundary = prefix.lastIndexOf(0x20, _limit - _suffix.length);
      if (boundary > 0) {
        return String.fromCharCodes(prefix, 0, boundary) + _suffix;
      }
      // A single oversized token (for example a URL) cannot be split.
      // Try the next available source, such as the article summary.
    }
    return '';
  }

  /// Link shares include the headline, an optional news excerpt and the URL.
  ///
  /// Polls and videos get their own lead-in, since "vote here" and "watch"
  /// tell the reader what the link is for.
  static String forContent(ShareContent content) {
    final url = content.canonicalUrl;
    if (url == null || url.isEmpty) return content.title.trim();

    // Lead-in per type, so the reader knows what the link is for.
    final lead = switch (content.contentType) {
      ShareContentType.article => 'Read on Vaaradhi News:',
      ShareContentType.video ||
      ShareContentType.short =>
        'Watch on Vaaradhi News:',
      ShareContentType.poster => 'Shared from Vaaradhi News:',
      ShareContentType.poll => 'Vote on Vaaradhi News:',
      ShareContentType.ugc => 'Community news on Vaaradhi News:',
    };

    final buffer = StringBuffer();
    if (content.title.trim().isNotEmpty) {
      buffer
        ..writeln(content.title.trim())
        ..writeln();
    }
    if (content.isPublic &&
        (content.contentType == ShareContentType.article ||
            content.contentType == ShareContentType.ugc)) {
      final excerpt = newsExcerpt([content.articleBody, content.description]);
      if (excerpt.isNotEmpty) {
        buffer
          ..writeln(excerpt)
          ..writeln();
      }
    }
    buffer
      ..writeln(lead)
      // The canonical public page. The backend renders Open Graph metadata
      // there, which is what gives WhatsApp and the rest their preview.
      ..write(url);
    return buffer.toString();
  }

  /// Caption for a media share. The link still travels with the file so the
  /// recipient can reach the full item.
  static String forMedia(ShareContent content, ShareFormat format) {
    final prefix = format == ShareFormat.video ? '[VIDEO]\n\n' : '';
    return '$prefix${forContent(content)}';
  }
}
