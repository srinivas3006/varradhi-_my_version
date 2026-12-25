import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../state/app_state.dart';

// Match the entire candidate before validating it so a bad address cannot
// become a clickable substring of an email or another URI scheme.
final _address = RegExp(
  r'''(?:^|[\s(\[{"'“‘<।])((?:https?://|[a-z0-9][a-z0-9-]{0,62}\.)[^\s<>"“”‘’।]+)''',
  caseSensitive: false,
);
final _http = RegExp(r'^https?://', caseSensitive: false);
// For plain text without a scheme or www, avoid linking filenames and
// dotted words. Include country domains and common generic web suffixes.
final _webSuffix = RegExp(
  r'\.(?:[a-z]{2}|com|org|net|edu|gov|mil|int|info|biz|online|news|app|dev|tech|site|xyz|live|store|shop|digital|media|jobs|name|pro|blog|cloud|website|world|today|link|services|foundation|academy|education|university|travel|mobi|aero|coop|museum|tel|asia|top|space|one|club|social|network|email|finance|bank|school|health|agency|guru|center|solutions|support|tools|video|tv|art|design|events|press|report|xn--[a-z0-9-]{2,59})$',
);
final _unsafe =
    RegExp(r'[\x00-\x1f\x7f\\\u200B-\u200F\u202A-\u202E\u2066-\u2069]');
final _host = RegExp(
  r'^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$',
);

/// Offsets refer to the original copy, including Telugu and punctuation.
Iterable<({int start, int end, Uri uri})> newsLinks(String text) sync* {
  for (final match in _address.allMatches(text)) {
    final raw = match[1]!;
    final start = match.end - raw.length;
    var end = match.end;
    const pairs = {')': '(', ']': '[', '}': '{'};
    final extra = <String, int>{};
    while (end > start) {
      final last = text[end - 1];
      final open = pairs[last];
      if (open != null) {
        final remaining = extra.putIfAbsent(last,
            () => last.allMatches(raw).length - open.allMatches(raw).length);
        if (remaining <= 0) break;
        extra[last] = remaining - 1;
      } else if (!".,;:!?'".contains(last)) {
        break;
      }
      end--;
    }
    // A shortened preview must never launch a different, partial address.
    if (raw.substring(end - start).contains('...') ||
        text[end - 1] == '…' ||
        _unsafe.hasMatch(raw)) {
      continue;
    }
    final label = text.substring(start, end);
    final explicit = _http.hasMatch(label);
    final target = explicit ? label : 'https://$label';
    final uri = Uri.tryParse(target);
    if (uri == null ||
        !const {'http', 'https'}.contains(uri.scheme) ||
        uri.userInfo.isNotEmpty ||
        !_host.hasMatch(uri.host) ||
        (!explicit &&
            !uri.host.startsWith('www.') &&
            !_webSuffix.hasMatch(uri.host)) ||
        uri.port <= 0 ||
        uri.port > 65535) {
      continue;
    }
    yield (start: start, end: end, uri: uri);
  }
}

/// Keeps paragraph spans and their spacing intact. Link styling changes
/// paint only, so the Spotlight text measurements still apply.
class ClickableNewsText extends StatefulWidget {
  const ClickableNewsText(
    this.span, {
    super.key,
    required this.style,
    this.maxLines,
    this.overflow,
    this.textHeightBehavior,
    this.textScaler,
    this.openLink,
  });

  final TextSpan span;
  final TextStyle style;
  final int? maxLines;
  final TextOverflow? overflow;
  final TextHeightBehavior? textHeightBehavior;
  final TextScaler? textScaler;
  final Future<bool> Function(Uri)? openLink;

  @override
  State<ClickableNewsText> createState() => _ClickableNewsTextState();
}

class _ClickableNewsTextState extends State<ClickableNewsText> {
  final _taps = <Uri, TapGestureRecognizer>{};
  bool _opening = false;

  Future<void> _open(Uri uri) async {
    if (_opening) return;
    _opening = true;
    try {
      final opened = await (widget.openLink?.call(uri) ??
          launchUrl(uri, mode: LaunchMode.externalApplication));
      if (opened) return;
    } catch (_) {
      // Android may have no handler for this address.
    } finally {
      _opening = false;
    }
    if (!mounted) return;
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
      content: Text(AppState.instance.language == 'Telugu'
          ? 'లింక్ తెరవలేకపోయాము'
          : 'Could not open this link'),
    ));
  }

  @override
  void dispose() {
    for (final tap in _taps.values) {
      tap.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final blue = Theme.of(context).brightness == Brightness.dark
        ? const Color(0xff82baff)
        : const Color(0xff075cbf);
    final active = <Uri>{};

    InlineSpan decorate(InlineSpan span) {
      if (span is! TextSpan) return span;
      final children = span.children;
      if (children != null) {
        return TextSpan(
            text: span.text,
            style: span.style,
            children: children.map(decorate).toList());
      }
      final text = span.text ?? '';
      var cursor = 0;
      final parts = <TextSpan>[];
      for (final link in newsLinks(text)) {
        active.add(link.uri);
        if (cursor < link.start) {
          parts.add(TextSpan(text: text.substring(cursor, link.start)));
        }
        parts.add(TextSpan(
          text: text.substring(link.start, link.end),
          style: TextStyle(
              color: blue,
              decorationColor: blue,
              decoration: TextDecoration.underline),
          mouseCursor: SystemMouseCursors.click,
          recognizer: _taps.putIfAbsent(link.uri,
              () => TapGestureRecognizer()..onTap = () => _open(link.uri)),
        ));
        cursor = link.end;
      }
      if (parts.isEmpty) return span;
      if (cursor < text.length) {
        parts.add(TextSpan(text: text.substring(cursor)));
      }
      return TextSpan(style: span.style, children: parts);
    }

    final body = decorate(widget.span);
    _taps.removeWhere((uri, tap) {
      if (active.contains(uri)) return false;
      tap.dispose();
      return true;
    });
    return Text.rich(
      body,
      style: widget.style,
      textAlign: TextAlign.start,
      maxLines: widget.maxLines,
      overflow: widget.overflow,
      textHeightBehavior: widget.textHeightBehavior,
      textScaler: widget.textScaler,
    );
  }
}
