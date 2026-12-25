import 'ad_creative_image.dart';
import 'ad_edge_extension.dart';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

/// A full-viewport creative that preserves the complete decoded artwork.
/// Matching artwork covers the viewport. Mismatches stay contain-fit with
/// decorative edge extension; text and logos are never cropped or stretched.
class FullScreenAdImage extends StatefulWidget {
  const FullScreenAdImage({
    super.key,
    required this.imageUrl,
    this.errorBuilder,
    this.extendEdges = true,
  });

  final String imageUrl;
  final WidgetBuilder? errorBuilder;
  final bool extendEdges;

  /// Equality tolerance for ratio measurements, never permission to crop.
  static const fillTolerance = 0.000001;

  /// Whether a creative of [imageRatio] (width / height) fills a screen of
  /// [screenRatio] edge to edge.
  static bool fills(double imageRatio, double screenRatio) {
    if (imageRatio <= 0 || screenRatio <= 0) return false;
    final diff = (imageRatio - screenRatio).abs() / screenRatio;
    return diff <= fillTolerance;
  }

  /// Fill tall portrait screens from one centered video. Limit cropping to
  /// 12% per edge (9:16 on a 9:21 screen). Keep wider formats fully visible.
  static bool videoFills(double videoRatio, double pageRatio) {
    if (fills(videoRatio, pageRatio)) return true;
    return videoRatio > 0 &&
        videoRatio < 1 &&
        pageRatio > 0 &&
        pageRatio < videoRatio &&
        pageRatio / videoRatio >= .76;
  }

  @override
  State<FullScreenAdImage> createState() => _FullScreenAdImageState();
}

class _FullScreenAdImageState extends State<FullScreenAdImage> {
  ImageStream? _stream;
  ImageStreamListener? _listener;
  double? _ratio;
  bool _failed = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolve();
  }

  @override
  void didUpdateWidget(covariant FullScreenAdImage old) {
    super.didUpdateWidget(old);
    if (old.imageUrl != widget.imageUrl) {
      _ratio = null;
      _failed = false;
      _resolve();
    }
  }

  /// Reads the creative's size once it loads (from the image cache).
  void _resolve() {
    _unlisten();
    if (widget.imageUrl.trim().isEmpty) return;
    final stream = CachedNetworkImageProvider(widget.imageUrl)
        .resolve(createLocalImageConfiguration(context));
    final listener = ImageStreamListener((info, _) {
      final w = info.image.width.toDouble();
      final h = info.image.height.toDouble();
      info.dispose();
      if (mounted && h > 0) setState(() => _ratio = w / h);
    }, onError: (_, __) {
      if (mounted) setState(() => _failed = true);
    });
    stream.addListener(listener);
    _stream = stream;
    _listener = listener;
  }

  void _unlisten() {
    final l = _listener;
    if (l != null) _stream?.removeListener(l);
    _stream = null;
    _listener = null;
  }

  @override
  void dispose() {
    _unlisten();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_failed || widget.imageUrl.trim().isEmpty) {
      return widget.errorBuilder?.call(context) ?? const SizedBox.expand();
    }
    return LayoutBuilder(builder: (context, c) {
      final screenRatio = c.maxHeight > 0 && c.maxWidth.isFinite
          ? c.maxWidth / c.maxHeight
          : 0.0;
      final ratio = _ratio;
      if (ratio == null) {
        return const Center(
            child: CircularProgressIndicator(color: Colors.white70));
      }
      final fill = FullScreenAdImage.fills(ratio, screenRatio);
      final image = AdCreativeImage(
        key: Key(fill ? 'full_screen_ad_fill' : 'full_screen_ad_whole'),
        imageUrl: widget.imageUrl,
        width: double.infinity,
        height: double.infinity,
        fit: BoxFit.contain,
        fadeInDuration: Duration.zero,
      );
      // A listing has loose height constraints. Let its caption follow the
      // decoded artwork immediately. Tight video viewports still fill their box.
      if (!widget.extendEdges) {
        return AspectRatio(aspectRatio: ratio, child: image);
      }
      if (fill) return image;
      return AdEdgeExtension(imageUrl: widget.imageUrl, child: image);
    });
  }
}
