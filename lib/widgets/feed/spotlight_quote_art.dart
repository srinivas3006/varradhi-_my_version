import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:screenshot/screenshot.dart';

/// A full-page quote. The share control sits outside the captured artwork.
class SpotlightQuoteArt extends StatelessWidget {
  const SpotlightQuoteArt({
    super.key,
    required this.controller,
    required this.insets,
    required this.label,
    required this.quote,
    required this.author,
    required this.onShare,
  });

  final ScreenshotController controller;
  final EdgeInsets insets;
  final String label;
  final String quote;
  final String? author;
  final VoidCallback? onShare;

  static const _gold = Color(0xffffd59d);
  static const _ivory = Color(0xfffff8ef);

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, box) {
      final h = box.hasBoundedHeight
          ? box.maxHeight
          : MediaQuery.sizeOf(context).height;
      final compact = h < 700 || box.maxWidth < 350;
      final short = quote.runes.length < 75 && !quote.contains('\n\n');
      final horizon = insets.bottom + (compact ? 140.0 : 178.0);
      final width = math.min(box.maxWidth, 540.0);
      final font =
          (width * (short ? .078 : .061)).clamp(19.0, short ? 32.0 : 25.0);
      return SingleChildScrollView(
        physics: const ClampingScrollPhysics(),
        child: Stack(
          alignment: Alignment.bottomCenter,
          children: [
            Screenshot(
              controller: controller,
              child: CustomPaint(
                painter: _Dusk(horizon),
                child: Container(
                  width: double.infinity,
                  constraints: BoxConstraints(minHeight: h),
                  padding: EdgeInsets.fromLTRB(
                      24, insets.top + 10, 24, horizon + 16),
                  alignment: Alignment.center,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 484),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              const _Rule(),
                              Flexible(
                                  child: Text(label,
                                      key: const Key('daily_quote_heading'),
                                      textAlign: TextAlign.center,
                                      style: const TextStyle(
                                          color: _gold,
                                          fontSize: 16,
                                          fontWeight: FontWeight.w700))),
                              const _Rule(),
                            ]),
                        SizedBox(height: compact ? 14 : 24),
                        const CustomPaint(
                            size: Size(40, 28), painter: _OpeningMarks()),
                        SizedBox(height: compact ? 12 : 20),
                        Text(quote,
                            key: const Key('daily_quote_text'),
                            textAlign: TextAlign.center,
                            style: TextStyle(
                                fontSize: font,
                                height: 1.48,
                                color: _ivory,
                                fontWeight: FontWeight.w600)),
                        if (author != null) ...[
                          const SizedBox(height: 16),
                          Text('— $author',
                              textAlign: TextAlign.center,
                              style: const TextStyle(
                                  color: _gold,
                                  fontSize: 16,
                                  fontWeight: FontWeight.w600)),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
            ),
            Positioned(
              bottom: insets.bottom + 6,
              child: FilledButton.icon(
                key: const Key('spotlight_quote_share'),
                onPressed: onShare,
                style: FilledButton.styleFrom(
                  backgroundColor: _ivory,
                  foregroundColor: const Color(0xff222340),
                  disabledBackgroundColor: _ivory,
                  minimumSize: const Size(136, 48),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 24, vertical: 10),
                ),
                icon: onShare == null
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.share_rounded, size: 19),
                label: const Text('Share',
                    style:
                        TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
              ),
            ),
          ],
        ),
      );
    });
  }
}

class _Rule extends StatelessWidget {
  const _Rule();
  @override
  Widget build(BuildContext context) => Container(
        width: 32,
        height: 1,
        margin: const EdgeInsets.symmetric(horizontal: 14),
        color: const Color(0x88ffd59d),
      );
}

class _OpeningMarks extends CustomPainter {
  const _OpeningMarks();
  @override
  void paint(Canvas canvas, Size size) {
    final mark = Path()
      ..moveTo(16, 0)
      ..quadraticBezierTo(-1, 6, 0, 20)
      ..cubicTo(1, 32, 18, 30, 17, 19)
      ..quadraticBezierTo(16, 12, 8, 13)
      ..quadraticBezierTo(10, 7, 17, 3)
      ..close();
    final gold = Paint()..color = SpotlightQuoteArt._gold;
    canvas.drawPath(mark, gold);
    canvas.drawPath(mark.shift(const Offset(23, 0)), gold);
  }

  @override
  bool shouldRepaint(_OpeningMarks oldDelegate) => false;
}

class _Dusk extends CustomPainter {
  const _Dusk(this.horizon);
  final double horizon;

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width, h = size.height;
    final sky = h - horizon;
    final sun = Offset(w * .64, sky + 57);
    final brush = Paint();
    canvas.drawRect(
        Offset.zero & size,
        brush
          ..shader = const LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [
              Color(0xff0c142e),
              Color(0xff222650),
              Color(0xff403661),
              Color(0xffc57378),
              Color(0xffffbf89)
            ],
            stops: [0, .52, .85, .96, 1],
          ).createShader(Rect.fromLTWH(0, 0, w, sky + 80)));
    brush.shader = null;
    final stars = math.Random(21);
    for (int i = 0; i < 75; i++) {
      final x = stars.nextDouble(), y = stars.nextDouble();
      if (x > .07 && x < .93 && y > .18) continue;
      canvas.drawCircle(
          Offset(w * x, sky * y),
          stars.nextDouble() * .9 + .35,
          brush
            ..color = const Color(0xffffe2b7)
                .withValues(alpha: .22 + stars.nextDouble() * .58));
    }
    final glow = Rect.fromCircle(center: sun, radius: 120);
    canvas.drawCircle(
        sun,
        120,
        brush
          ..shader = const RadialGradient(
                  colors: [Color(0xffffd389), Color(0x00ff9468)])
              .createShader(glow));
    brush.shader = null;
    canvas.drawCircle(sun, 28, brush..color = const Color(0xffffe6ad));
    for (final bird in [
      (0.23, 26.0, 6.0),
      (.29, 16.0, 4.5),
      (.33, 34.0, 3.5)
    ]) {
      final (x, y, r) = bird;
      canvas.save();
      canvas.translate(w * x, sky + y);
      canvas.drawPath(
          Path()
            ..moveTo(0, 0)
            ..quadraticBezierTo(r, -r * .1, r * 1.2, r * .65)
            ..quadraticBezierTo(r * 1.65, -r * .3, r * 2.5, -r * .3)
            ..quadraticBezierTo(r * 1.7, 0, r * 1.2, r)
            ..close(),
          brush..color = const Color(0xff211d3f));
      canvas.restore();
    }
    void ridge(int color, List<double> heights, int seed) {
      final random = math.Random(seed);
      final path = Path()..moveTo(0, h);
      for (int i = 0; i <= 160; i++) {
        final t = i / 160 * (heights.length - 1);
        final j = math.min(t.floor(), heights.length - 2);
        final y = heights[j] + (heights[j + 1] - heights[j]) * (t - j);
        path.lineTo(w * i / 160, sky + y + random.nextDouble() * 2);
      }
      canvas.drawPath(
          path
            ..lineTo(w, h)
            ..close(),
          brush..color = Color(color));
    }

    ridge(0xff965978, [52, 45, 56, 49, 64, 60, 73, 64, 55, 64, 41, 50], 7);
    ridge(0xff59406b, [43, 56, 51, 71, 67, 82, 79, 85, 74, 72, 63, 55], 8);
    ridge(0xff332c54, [60, 66, 83, 88, 102, 98, 93, 103, 90, 86, 74], 9);
    ridge(0xff141c36, [72, 82, 96, 110, 119, 123, 112, 103, 85, 79], 10);
    final trees = math.Random(12);
    for (int i = 0; i < 90; i++) {
      final x = trees.nextDouble();
      final edge = (x - .5).abs() * 2;
      final height = (9 + trees.nextDouble() * 48) * edge;
      final base = sky + 130 - 44 * edge;
      final pine = Path();
      for (int n = 0; n < 6; n++) {
        final half = height * (.055 + .019 * n);
        final y = base - height + n * height * .135;
        pine.moveTo(x * w, y);
        pine.lineTo(x * w - half, y + height * .34);
        pine.lineTo(x * w + half, y + height * .34);
        pine.close();
      }
      canvas.drawPath(pine, brush);
    }
  }

  @override
  bool shouldRepaint(_Dusk oldDelegate) => horizon != oldDelegate.horizon;
}
