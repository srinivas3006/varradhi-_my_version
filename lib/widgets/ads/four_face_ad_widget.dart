import 'dart:async';
import 'dart:math' as math;

import 'package:cached_network_image/cached_network_image.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_badge.dart';
import 'ad_viewability_detector.dart';

/// A single-image 3D creative shares one texture across four sides.
/// A four-face offer only rotates after all four bound textures load.
class FourFaceAdWidget extends StatefulWidget {
  const FourFaceAdWidget({
    super.key,
    required this.ad,
    required this.placementZone,
    required this.onUnavailable,
    this.active = true,
    this.exposureKey,
    this.showDisclosure = true,
    this.rotationDuration = const Duration(seconds: 12),
    this.assetTimeout = const Duration(seconds: 8),
    this.imageProvider,
  });

  final AdBanner ad;
  final String placementZone;
  final VoidCallback onUnavailable;
  final bool active;
  final String? exposureKey;
  final bool showDisclosure;
  final Duration rotationDuration;
  final Duration assetTimeout;

  @visibleForTesting
  final ImageProvider Function(String url)? imageProvider;

  @override
  State<FourFaceAdWidget> createState() => _FourFaceAdWidgetState();
}

class _FourFaceAdWidgetState extends State<FourFaceAdWidget>
    with SingleTickerProviderStateMixin {
  late final _rotation = AnimationController(vsync: this);
  List<ImageInfo> _images = const [];
  VoidCallback? _cancelDecode;
  int _generation = 0;
  bool _visible = false;
  bool _reduceMotion = false;
  bool _requested = false;
  bool _disposed = false;
  bool _unavailableReported = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _reduceMotion = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    if (!_requested) {
      _requested = true;
      unawaited(_load());
    }
    _syncRotation();
  }

  @override
  void didUpdateWidget(covariant FourFaceAdWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.id != widget.ad.id ||
        oldWidget.ad.exposure?.id != widget.ad.exposure?.id ||
        oldWidget.ad.exposure?.revision != widget.ad.exposure?.revision ||
        oldWidget.ad.presentationMode != widget.ad.presentationMode ||
        oldWidget.ad.faces != widget.ad.faces ||
        oldWidget.ad.imageUrl != widget.ad.imageUrl) {
      _releaseImages();
      _rotation.value = 0;
      _visible = false;
      _unavailableReported = false;
      unawaited(_load());
    }
    if (oldWidget.rotationDuration != widget.rotationDuration) _rotation.stop();
    _syncRotation();
  }

  Future<void> _load() async {
    final generation = ++_generation;
    final offer = widget.ad;
    if (!offer.isThreeD ||
        (offer.isFourFace && offer.exposure == null) ||
        !AdManager.instance.canDisplay(offer)) {
      _unavailable(generation);
      return;
    }
    final faces = offer.orderedFaces;
    List<ImageInfo>? images;
    try {
      if (offer.hasCompleteFaces) {
        images = await _decode(faces, offer);
      }
      if (mounted &&
          generation == _generation &&
          images == null &&
          AdManager.instance.canDisplay(offer) &&
          AdBanner.webUri(offer.imageUrl) != null) {
        images = await _decode([offer.imageUrl], offer);
      }
    } catch (_) {
      // Synchronous image-provider errors use the same skip path.
    }
    if (!mounted ||
        generation != _generation ||
        !AdManager.instance.canDisplay(offer)) {
      for (final image in images ?? const <ImageInfo>[]) {
        image.dispose();
      }
      return;
    }
    if (images == null) {
      _unavailable(generation);
      return;
    }
    final loaded = images;
    setState(() => _images = loaded);
    _syncRotation();
  }

  Future<List<ImageInfo>?> _decode(List<String> urls, AdBanner offer) {
    final result = Completer<List<ImageInfo>?>();
    final images = List<ImageInfo?>.filled(urls.length, null);
    final detach = <VoidCallback>[];
    final settings = createLocalImageConfiguration(context);
    final decodeWidth = (MediaQuery.sizeOf(context).width *
            MediaQuery.devicePixelRatioOf(context))
        .round()
        .clamp(320, 1024);
    late final Timer timeout;

    void finish(bool success) {
      if (result.isCompleted) return;
      result.complete(success ? images.cast<ImageInfo>() : null);
      timeout.cancel();
      for (final remove in detach) {
        remove();
      }
      if (!success) {
        for (final image in images) {
          image?.dispose();
        }
      }
      _cancelDecode = null;
    }

    timeout = Timer(widget.assetTimeout, () => finish(false));
    _cancelDecode = () => finish(false);
    for (var i = 0; i < urls.length && !result.isCompleted; i++) {
      final url = urls[i];
      try {
        final exposure = offer.exposure;
        final provider = widget.imageProvider?.call(url) ??
            ResizeImage(
              CachedNetworkImageProvider(url,
                  cacheKey: exposure == null
                      ? null
                      : 'four-face:${offer.id}:'
                          '${exposure.revision ?? exposure.id}:$url'),
              width: decodeWidth,
              height: decodeWidth,
              policy: ResizeImagePolicy.fit,
            );
        final stream = provider.resolve(settings);
        var attached = true;
        late final ImageStreamListener listener;
        void remove() {
          if (!attached) return;
          attached = false;
          if (images[i] == null) {
            // The shared cache may still finish a cancelled read.
            stream.completer?.addEphemeralErrorListener((_, __) {});
          }
          stream.removeListener(listener);
        }

        listener = ImageStreamListener((image, _) {
          if (result.isCompleted || images[i] != null) {
            image.dispose();
            return;
          }
          images[i] = image;
          remove();
          if (images.every((image) => image != null)) finish(true);
        }, onError: (_, __) => finish(false));
        detach.add(remove);
        stream.addListener(listener);
      } catch (_) {
        finish(false);
      }
    }
    return result.future;
  }

  void _unavailable(int generation) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && generation == _generation) _notifyUnavailable();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  void _notifyUnavailable() {
    if (_disposed || _unavailableReported) return;
    _unavailableReported = true;
    widget.onUnavailable();
  }

  void _releaseImages() {
    ++_generation;
    _cancelDecode?.call();
    _rotation.stop();
    for (final image in _images) {
      image.dispose();
    }
    _images = const [];
  }

  bool get _rotatable =>
      _images.length == 4 || (_images.length == 1 && !widget.ad.isFourFace);

  void _syncRotation() {
    if (widget.active &&
        _visible &&
        !_reduceMotion &&
        _rotatable &&
        widget.rotationDuration > Duration.zero) {
      if (!_rotation.isAnimating) {
        _rotation.repeat(period: widget.rotationDuration);
      }
    } else {
      _rotation.stop();
    }
  }

  Future<void> _openDestination() async {
    final ad = widget.ad;
    if (ad.webDestination == null || !_visible || _images.isEmpty) return;
    try {
      final destination =
          await AdManager.instance.resolveDestination(ad, widget.placementZone);
      final uri = AdBanner.webUri(destination);
      if (mounted && identical(widget.ad, ad) && _visible && uri != null) {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
      }
    } catch (_) {
      // Failed launches do not interrupt reading.
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _releaseImages();
    _rotation.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final exposure = widget.ad.exposure;
    return Center(
      child: LayoutBuilder(builder: (context, limits) {
        final viewport = MediaQuery.sizeOf(context).width;
        final texture = _images.firstOrNull?.image;
        final ratio = texture == null
            ? 4 / 3
            : (texture.width / texture.height).clamp(0.5, 4 / 3).toDouble();
        final width = math.min(
            viewport, math.min(limits.maxWidth, limits.maxHeight * ratio));
        if (width <= 0) return const SizedBox.shrink();
        return SizedBox(
          width: width,
          child: AspectRatio(
            aspectRatio: ratio,
            child: AdViewabilityDetector(
              ad: widget.ad,
              placementZone: widget.placementZone,
              exposureKey: widget.exposureKey,
              active: widget.active && _images.isNotEmpty,
              onForegroundVisibilityChanged: (visible) {
                if (!mounted || _disposed) return;
                _visible = visible;
                _syncRotation();
              },
              onOfferUnavailable: () {
                if (!mounted || _disposed) return;
                _releaseImages();
                _notifyUnavailable();
              },
              child: _images.isEmpty
                  ? const Center(child: CircularProgressIndicator())
                  : Builder(
                      builder: (context) => _painted(
                            context,
                            exposure,
                            child: GestureDetector(
                              onTap: widget.ad.webDestination == null
                                  ? null
                                  : _openDestination,
                              child: ClipRRect(
                                borderRadius: BorderRadius.circular(12),
                                child: Stack(
                                  fit: StackFit.expand,
                                  children: [
                                    RepaintBoundary(
                                      child: !_rotatable
                                          ? RawImage(
                                              image: _images.single.image,
                                              fit: BoxFit.contain)
                                          : _cube(width, ratio),
                                    ),
                                    if (widget.showDisclosure)
                                      AdBadge.positioned(),
                                  ],
                                ),
                              ),
                            ),
                          )),
            ),
          ),
        );
      }),
    );
  }

  Widget _painted(BuildContext context, AdExposure? exposure,
          {required Widget child}) =>
      exposure == null
          ? child
          : AdViewabilityDetector.paintedCreative(context, exposure,
              child: child);

  Widget _cube(double width, double ratio) {
    final side = width * 0.67;
    final depth = side / 2;
    final perspective = 0.28 / side;
    final faces = [
      for (var i = 0; i < 4; i++)
        ColoredBox(
          color: Colors.black,
          child: RawImage(
            key: widget.ad.isFourFace
                ? ValueKey(widget.ad.orderedFaces[i])
                : ValueKey(i),
            image: _images[widget.ad.isFourFace ? i : 0].image,
            fit: BoxFit.contain,
          ),
        ),
    ];
    return Center(
      child: SizedBox(
        width: side,
        height: side * 0.94 / ratio,
        child: AnimatedBuilder(
          animation: _rotation,
          builder: (context, _) {
            final turn = _rotation.value * 2 * math.pi;
            final visible = <({double depth, Widget child})>[];
            for (var i = 0; i < faces.length; i++) {
              final angle = turn - i * math.pi / 2;
              final facing = math.cos(angle);
              if (facing <= depth * perspective) continue;
              final transform = Matrix4.identity()
                ..setEntry(3, 2, perspective)
                ..rotateY(angle)
                ..translateByDouble(0, 0, -depth, 1);
              visible.add((
                depth: facing,
                child: Transform(
                    transform: transform,
                    alignment: Alignment.center,
                    child: faces[i]),
              ));
            }
            visible.sort((a, b) => a.depth.compareTo(b.depth));
            return Stack(
              fit: StackFit.expand,
              clipBehavior: Clip.none,
              children: [for (final face in visible) face.child],
            );
          },
        ),
      ),
    );
  }
}
