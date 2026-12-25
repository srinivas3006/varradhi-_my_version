import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

const auditFormats = <(String, int, int)>[
  ('banner', 1200, 300),
  ('box', 1200, 1000),
  ('three_d', 1080, 2340),
  ('interstitial', 1080, 2340),
  ('native', 1200, 628),
  ('video_portrait', 1080, 1920),
  ('video_landscape', 1920, 1080),
  ('poster', 1080, 2340),
  ('sponsored_card', 1200, 900),
  ('breaking_strip', 1200, 150),
  ('local_listing', 1200, 800),
  ('full_screen', 1080, 2340),
  ('bottom_sticky', 1200, 240),
];
Future<ui.Image> auditArtwork(String name, int w, int h) async {
  final rec = ui.PictureRecorder();
  final c = Canvas(rec);
  final width = w.toDouble(), height = h.toDouble();
  c.drawColor(const Color(0xff143d48), BlendMode.src);
  final line = Paint()
    ..color = const Color(0xff40bbc7)
    ..style = PaintingStyle.stroke
    ..strokeWidth = 3;
  for (var i = 1; i < 10; i++) {
    c.drawLine(Offset(width * i / 10, 0), Offset(width * i / 10, height), line);
    c.drawLine(
        Offset(0, height * i / 10), Offset(width, height * i / 10), line);
  }
  c.drawRect(
      Rect.fromLTWH(3, 3, width - 6, height - 6),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 6
        ..color = Colors.white);
  final side = (width < height ? width : height) * .12;
  for (final entry in <(Offset, Color)>[
    (Offset.zero, Colors.red),
    (Offset(width - side, 0), Colors.green),
    (Offset(0, height - side), Colors.blue),
    (Offset(width - side, height - side), Colors.orange)
  ]) {
    c.drawRect(Rect.fromLTWH(entry.$1.dx, entry.$1.dy, side, side),
        Paint()..color = entry.$2);
  }
  c.drawCircle(
      Offset(width / 2, height / 2),
      side,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 5
        ..color = Colors.yellow);
  c.drawRect(
      Rect.fromLTWH(width * .08, height * .08, width * .84, height * .84),
      line..color = Colors.pink);
  final text = TextPainter(
      textDirection: TextDirection.ltr,
      text: TextSpan(
          text:
              '$name • ${w}x$h • ${(w / h).toStringAsFixed(4)}:1\nవారధి • Controlled artwork',
          style: TextStyle(
              fontFamily: 'Mandali',
              fontSize: (height * .15).clamp(20, 58),
              color: Colors.white)))
    ..layout(maxWidth: width * .80);
  text.paint(c, Offset(width * .10, height * .20));
  final picture = rec.endRecording();
  final image = await picture.toImage(w, h);
  picture.dispose();
  return image;
}

Future<String> cacheAuditArtwork(String name, int w, int h) async {
  final url = 'https://fixture.invalid/aspect-audit/$name-${w}x$h.png';
  final image = await auditArtwork(name, w, h);
  PaintingBinding.instance.imageCache.putIfAbsent(
      CachedNetworkImageProvider(url),
      () => OneFrameImageStreamCompleter(
          Future.value(ImageInfo(image: image.clone()))));
  image.dispose();
  return url;
}
