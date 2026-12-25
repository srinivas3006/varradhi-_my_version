import 'dart:ui' as ui;

import 'package:flutter/material.dart';

import 'ad_creative_image.dart';

/// Contains the original texture and measures just the pixels it occupies.
class CubeAdArtwork extends StatelessWidget {
  const CubeAdArtwork({super.key, required this.image});

  final ui.Image image;
  Size get sourceSize => Size(image.width.toDouble(), image.height.toDouble());

  /// A pair of averaged edge colors becomes face material. Only the original
  /// image is painted as artwork, and material never reports a creative paint.
  static Future<Gradient?> sampleMaterial(ui.Image image) async {
    const samples = 8;
    final recorder = ui.PictureRecorder();
    final canvas = Canvas(recorder);
    final w = image.width.toDouble(), h = image.height.toDouble();
    final band = h * .06;
    final paint = Paint()..filterQuality = FilterQuality.medium;
    canvas.drawImageRect(image, Rect.fromLTWH(0, 0, w, band),
        Rect.fromLTWH(0, 0, samples.toDouble(), 1), paint);
    canvas.drawImageRect(image, Rect.fromLTWH(0, h - band, w, band),
        Rect.fromLTWH(0, 1, samples.toDouble(), 1), paint);
    final picture = recorder.endRecording();
    ui.Image? swatches;
    try {
      swatches = await picture.toImage(samples, 2);
      final pixels =
          await swatches.toByteData(format: ui.ImageByteFormat.rawRgba);
      if (pixels == null) return null;
      Color colorAt(int row) {
        var red = 0, green = 0, blue = 0;
        for (var x = 0; x < samples; x++) {
          final position = (row * samples + x) * 4;
          final alpha = pixels.getUint8(position + 3);
          red += pixels.getUint8(position) + (255 - alpha) * 24 ~/ 255;
          green += pixels.getUint8(position + 1) + (255 - alpha) * 37 ~/ 255;
          blue += pixels.getUint8(position + 2) + (255 - alpha) * 44 ~/ 255;
        }
        return Color.fromARGB(
            255, red ~/ samples, green ~/ samples, blue ~/ samples);
      }

      return LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [colorAt(0), colorAt(1)],
      );
    } catch (_) {
      return null;
    } finally {
      swatches?.dispose();
      picture.dispose();
    }
  }

  @override
  Widget build(BuildContext context) =>
      LayoutBuilder(builder: (context, constraints) {
        final size =
            applyBoxFit(BoxFit.contain, sourceSize, constraints.biggest)
                .destination;
        return Center(
          child: SizedBox.fromSize(
            size: size,
            child: AdPaintedCreative(
                child: RawImage(image: image, fit: BoxFit.contain)),
          ),
        );
      });
}
