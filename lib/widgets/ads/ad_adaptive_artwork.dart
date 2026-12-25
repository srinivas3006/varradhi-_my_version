import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'ad_presentation.dart';
import 'ad_creative_image.dart';
import 'dart:ui' as ui;

/// Uses the decoded source geometry, without cropping embedded advertiser text.
class AdAdaptiveArtwork extends StatefulWidget {
  const AdAdaptiveArtwork(
      {super.key,
      required this.imageUrl,
      this.onError,
      this.compact = false,
      this.title = ''});
  final String imageUrl;
  final VoidCallback? onError;
  final bool compact;
  final String title;
  @override
  State<AdAdaptiveArtwork> createState() => _AdAdaptiveArtworkState();
}

class _AdAdaptiveArtworkState extends State<AdAdaptiveArtwork> {
  ImageStream? _stream;
  ImageStreamListener? _listener;
  double? _ratio;
  Color _background = const Color(0xff18252c);
  String? _sampledUrl;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolve();
  }

  @override
  void didUpdateWidget(covariant AdAdaptiveArtwork oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.imageUrl != widget.imageUrl) {
      _ratio = null;
      _resolve();
    }
  }

  void _resolve() {
    _detach();
    if (widget.imageUrl.isEmpty) return;
    _stream = CachedNetworkImageProvider(widget.imageUrl)
        .resolve(createLocalImageConfiguration(context));
    _listener = ImageStreamListener((image, _) {
      final ratio = image.image.width / image.image.height;
      if (widget.compact && _sampledUrl != widget.imageUrl) {
        _sampledUrl = widget.imageUrl;
        _sampleBackground(image.image.clone(), widget.imageUrl);
      }
      image.dispose();
      if (mounted && ratio.isFinite && ratio > 0 && ratio != _ratio) {
        setState(() => _ratio = ratio);
      }
    }, onError: (_, __) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) widget.onError?.call();
      });
    });
    _stream!.addListener(_listener!);
  }

  Future<void> _sampleBackground(ui.Image source, String url) async {
    try {
      final recorder = ui.PictureRecorder();
      Canvas(recorder).drawImageRect(
          source,
          Rect.fromLTWH(
              0, 0, source.width.toDouble(), source.height.toDouble()),
          const Rect.fromLTWH(0, 0, 8, 8),
          Paint());
      final picture = recorder.endRecording();
      final sample = await picture.toImage(8, 8);
      picture.dispose();
      final data = await sample.toByteData(format: ui.ImageByteFormat.rawRgba);
      sample.dispose();
      if (data == null || !mounted || url != widget.imageUrl) return;
      var red = 0, green = 0, blue = 0, count = 0;
      for (var i = 0; i < data.lengthInBytes; i += 4) {
        if (data.getUint8(i + 3) < 128) continue;
        red += data.getUint8(i);
        green += data.getUint8(i + 1);
        blue += data.getUint8(i + 2);
        count++;
      }
      if (count == 0) return;
      final color = HSLColor.fromColor(
          Color.fromARGB(255, red ~/ count, green ~/ count, blue ~/ count));
      setState(() => _background =
          color.withLightness(color.lightness.clamp(.18, .38)).toColor());
    } catch (_) {
      // Keep the existing neutral surface if GPU sampling is unavailable.
    } finally {
      source.dispose();
    }
  }

  void _detach() {
    if (_listener != null) _stream?.removeListener(_listener!);
    _stream = null;
    _listener = null;
  }

  @override
  void dispose() {
    _detach();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.compact) {
      final image = AdCreativeImage(
          imageUrl: widget.imageUrl,
          fit: BoxFit.contain,
          errorWidget: (_, __, ___) => const AdMediaPlaceholder(failed: true));
      return ColoredBox(
          color: _background, child: SizedBox.expand(child: image));
    }
    return _ratio == null
        ? const SizedBox(height: 96, child: AdMediaPlaceholder())
        : AdArtwork(
            imageUrl: widget.imageUrl, ratio: _ratio!, onError: widget.onError);
  }
}
