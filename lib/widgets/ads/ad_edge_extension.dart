import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

/// Decoration for contain-fit immersive artwork. Only boundary pixels extend
/// into unused space; the supplied foreground remains whole and undistorted.
/// This widget owns no commercial paint signal, gesture, delivery or timer.
class AdEdgeExtension extends StatefulWidget {
  const AdEdgeExtension(
      {super.key, required this.imageUrl, required this.child});
  final String imageUrl;
  final Widget child;
  @override
  State<AdEdgeExtension> createState() => _AdEdgeExtensionState();
}

class _AdEdgeExtensionState extends State<AdEdgeExtension> {
  ImageStream? _stream;
  ImageStreamListener? _listener;
  ui.Image? _image;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolve();
  }

  @override
  void didUpdateWidget(AdEdgeExtension oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.imageUrl != widget.imageUrl) {
      _image?.dispose();
      _image = null;
      _resolve();
    }
  }

  void _detach() {
    if (_listener != null) _stream?.removeListener(_listener!);
    _stream = null;
    _listener = null;
  }

  void _resolve() {
    _detach();
    if (widget.imageUrl.isEmpty) return;
    _stream = CachedNetworkImageProvider(widget.imageUrl)
        .resolve(createLocalImageConfiguration(context));
    _listener = ImageStreamListener((info, _) {
      final image = info.image.clone();
      info.dispose();
      if (!mounted) {
        image.dispose();
        return;
      }
      setState(() {
        _image?.dispose();
        _image = image;
      });
    }, onError: (_, __) {
      // Foreground retains the existing renderer's error handling.
    });
    _stream!.addListener(_listener!);
  }

  @override
  void dispose() {
    _detach();
    _image?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CustomPaint(
        painter: _EdgePainter(_image),
        child: widget.child,
      );
}

class _EdgePainter extends CustomPainter {
  const _EdgePainter(this.image);
  final ui.Image? image;
  @override
  void paint(Canvas canvas, Size size) {
    final source = image;
    if (source == null || size.isEmpty) return;
    final w = source.width.toDouble(), h = source.height.toDouble();
    final fitted = applyBoxFit(BoxFit.contain, Size(w, h), size);
    final destination =
        Alignment.center.inscribe(fitted.destination, Offset.zero & size);
    final paint = Paint()..filterQuality = FilterQuality.none;
    if (destination.top > 0) {
      canvas.drawImageRect(source, Rect.fromLTWH(0, 0, w, 1),
          Rect.fromLTRB(0, 0, size.width, destination.top), paint);
      canvas.drawImageRect(source, Rect.fromLTWH(0, h - 1, w, 1),
          Rect.fromLTRB(0, destination.bottom, size.width, size.height), paint);
    }
    if (destination.left > 0) {
      canvas.drawImageRect(source, Rect.fromLTWH(0, 0, 1, h),
          Rect.fromLTRB(0, 0, destination.left, size.height), paint);
      canvas.drawImageRect(source, Rect.fromLTWH(w - 1, 0, 1, h),
          Rect.fromLTRB(destination.right, 0, size.width, size.height), paint);
    }
  }

  @override
  bool shouldRepaint(_EdgePainter oldDelegate) => oldDelegate.image != image;
}
