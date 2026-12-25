import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:cached_network_image/cached_network_image.dart';
import 'package:visibility_detector/visibility_detector.dart';

/// A signal from an actually painted creative, never a placeholder or prefetch.
class AdRenderSignal extends InheritedWidget {
  const AdRenderSignal(
      {super.key,
      required this.onPaint,
      required super.child,
      this.onVisibility});
  final VoidCallback onPaint;
  final void Function(Object, double)? onVisibility;
  static VoidCallback? of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AdRenderSignal>()?.onPaint;
  @override
  bool updateShouldNotify(AdRenderSignal oldWidget) =>
      oldWidget.onPaint != onPaint;
}

class AdPaintedCreative extends StatefulWidget {
  const AdPaintedCreative({super.key, required this.child});
  final Widget child;
  @override
  State<AdPaintedCreative> createState() => _AdPaintedCreativeState();
}

class _AdPaintedCreativeState extends State<AdPaintedCreative> {
  final _key = UniqueKey();
  void Function(Object, double)? _visibility;
  @override
  Widget build(BuildContext context) {
    _visibility = context
        .dependOnInheritedWidgetOfExactType<AdRenderSignal>()
        ?.onVisibility;
    return VisibilityDetector(
        key: _key,
        onVisibilityChanged: (info) =>
            _visibility?.call(_key, info.visibleFraction),
        child: _PaintSignal(child: widget.child));
  }

  @override
  void dispose() {
    final notify = _visibility;
    WidgetsBinding.instance.addPostFrameCallback((_) => notify?.call(_key, 0));
    super.dispose();
  }
}

class _PaintSignal extends SingleChildRenderObjectWidget {
  const _PaintSignal({required super.child});
  @override
  RenderObject createRenderObject(BuildContext context) =>
      AdCreativePaint(AdRenderSignal.of(context));
  @override
  void updateRenderObject(
      BuildContext context, covariant AdCreativePaint renderObject) {
    renderObject.callback = AdRenderSignal.of(context);
  }
}

class AdCreativePaint extends RenderProxyBox {
  AdCreativePaint(this.callback);
  VoidCallback? callback;
  bool _reported = false;
  @override
  void paint(PaintingContext context, Offset offset) {
    super.paint(context, offset);
    if (_reported || callback == null || size.isEmpty) return;
    _reported = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (attached) callback?.call();
    });
  }
}

class AdCreativeImage extends CachedNetworkImage {
  // Parameters are also captured by the actual-paint image builder below.
  // ignore: use_super_parameters
  AdCreativeImage({
    super.key,
    required super.imageUrl,
    double? width,
    double? height,
    BoxFit? fit,
    Color? color,
    BlendMode? colorBlendMode,
    Widget Function(BuildContext, String)? placeholder,
    Widget Function(BuildContext, String, dynamic)? errorWidget,
    Duration fadeInDuration = Duration.zero,
    Duration fadeOutDuration = Duration.zero,
    int? memCacheWidth,
    int? memCacheHeight,
  }) : super(
            width: width,
            height: height,
            fit: fit,
            color: color,
            colorBlendMode: colorBlendMode,
            placeholder: placeholder,
            errorWidget: errorWidget,
            memCacheWidth: memCacheWidth,
            memCacheHeight: memCacheHeight,
            fadeInDuration: fadeInDuration,
            fadeOutDuration: fadeOutDuration,
            imageBuilder: (context, provider) {
              final image = Image(
                  image: provider,
                  width: width,
                  height: height,
                  fit: fit,
                  color: color,
                  colorBlendMode: colorBlendMode);
              // Darkened/blurred copies are decoration, not the foreground creative.
              return colorBlendMode == null
                  ? _MeasuredImage(provider: provider, fit: fit, child: image)
                  : image;
            });
}

/// Preserve the existing pixels but qualify only the actual contain-fit image
/// rectangle, excluding blank letterbox and surrounding card metadata.
class _MeasuredImage extends StatefulWidget {
  const _MeasuredImage(
      {required this.provider, required this.fit, required this.child});
  final ImageProvider provider;
  final BoxFit? fit;
  final Widget child;
  @override
  State<_MeasuredImage> createState() => _MeasuredImageState();
}

class _MeasuredImageState extends State<_MeasuredImage> {
  ImageStream? _stream;
  ImageStreamListener? _listener;
  Size? _source;
  void _resolve() {
    if (_listener != null) _stream?.removeListener(_listener!);
    _stream = widget.provider.resolve(createLocalImageConfiguration(context));
    _listener = ImageStreamListener((info, _) {
      final size =
          Size(info.image.width.toDouble(), info.image.height.toDouble());
      info.dispose();
      if (mounted && size != _source) setState(() => _source = size);
    }, onError: (_, __) {});
    _stream!.addListener(_listener!);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolve();
  }

  @override
  void didUpdateWidget(_MeasuredImage old) {
    super.didUpdateWidget(old);
    if (old.provider != widget.provider) {
      _source = null;
      _resolve();
    }
  }

  @override
  void dispose() {
    if (_listener != null) _stream?.removeListener(_listener!);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, c) {
        final source = _source;
        if (source == null ||
            widget.fit != BoxFit.contain ||
            !c.hasBoundedWidth ||
            !c.hasBoundedHeight) {
          return AdPaintedCreative(child: widget.child);
        }
        final size = applyBoxFit(BoxFit.contain, source, c.biggest).destination;
        return Align(
            child: SizedBox(
                width: size.width,
                height: size.height,
                child: AdPaintedCreative(child: widget.child)));
      });
}
