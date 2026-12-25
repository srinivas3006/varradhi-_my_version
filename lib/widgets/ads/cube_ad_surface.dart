import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'ad_creative_image.dart';
import 'ad_viewability_detector.dart';
import 'cube_ad_artwork.dart';

/// Four connected faces share one camera and one delivered artwork. No events
/// or delivery ownership lives here. Sides are not independent advertisements.
class CubeAdSurface extends StatefulWidget {
  const CubeAdSurface(
      {super.key,
      required this.imageUrl,
      this.onTap,
      this.onFailed,
      this.initialAngle = 0,
      this.faceArtworks,
      this.faceMaterials,
      this.revolutionSeconds = 12,
      this.immersive = false})
      : assert(faceArtworks == null || faceArtworks.length == 4),
        assert(faceMaterials == null || faceMaterials.length == 4),
        assert(revolutionSeconds > 0 && revolutionSeconds < double.infinity);

  /// Paintable content in physical transform-index order. Its owner manages
  /// readiness, resource lifetime and any media-specific visibility signals.
  final List<Widget>? faceArtworks;
  final List<Gradient?>? faceMaterials;
  final String imageUrl;
  final VoidCallback? onTap;
  final VoidCallback? onFailed;
  final double initialAngle;
  final double revolutionSeconds;
  final bool immersive;
  static double snap(double angle, double velocity) =>
      ((angle + velocity.clamp(-4.0, 4.0) * .12) / (math.pi / 2)).round() *
      (math.pi / 2);
  static List<int> visibleFaces(double angle) => List.generate(4, (i) => i)
      // Camera is four side lengths away; eye-to-face normal must face us.
      .where((i) => math.cos(angle + i * math.pi / 2) > .125)
      .toList()
    ..sort((a, b) => math
        .cos(angle + a * math.pi / 2)
        .compareTo(math.cos(angle + b * math.pi / 2)));
  static Matrix4 faceTransform(double side, double angle, int face) =>
      Matrix4.identity()
        ..setEntry(3, 2, -1 / (side * 4))
        ..rotateY(angle + face * math.pi / 2)
        ..translateByDouble(0, 0, side / 2, 1);

  /// Build 32 framing, retained for regression and coverage comparisons.
  @visibleForTesting
  static List<int> billboardFaces(double angle) =>
      _billboardFaces(angle, _billboardFraming(angle).perspective);

  static List<int> _billboardFaces(double angle, double perspective) => List
          .generate(4, (i) => i)
      // Each face plane is half a width from the axis. Use the same camera
      // distance for culling and projection so faces enter at their shared edge.
      .where((i) =>
          math.cos(angle + i * math.pi / 2) > perspective / (2 + perspective))
      .toList()
    ..sort((a, b) => math
        .cos(angle + a * math.pi / 2)
        .compareTo(math.cos(angle + b * math.pi / 2)));

  static Matrix4 _billboardFace(
          Size viewport, double angle, int face, double perspective) =>
      Matrix4.identity()
        ..setEntry(3, 2, -perspective / viewport.width)
        ..translateByDouble(0, 0, -viewport.width / 2, 1)
        ..rotateY(angle + face * math.pi / 2)
        ..translateByDouble(0, 0, viewport.width / 2, 1);

  static ({double perspective, double scale}) _billboardFraming(double angle) {
    final diagonal = math.sin(2 * angle);
    // Keep the original camera for the first half of each approach to a
    // diagonal. The closer diagonal camera balances the horizontal and
    // vertical limits of the square cross-section at 45 degrees.
    final t = (2 * diagonal * diagonal - 1).clamp(0.0, 1.0);
    final blend = t * t * (3 - 2 * t);
    final perspective = .25 + (1 / (math.sqrt2 + .5) - .25) * blend;

    final cosine = math.cos(angle);
    final sine = math.sin(angle);
    final sum = (cosine + sine).abs();
    final difference = (cosine - sine).abs();
    // In viewport-normalized coordinates, opposite corners share an |x|
    // and have opposite z. Only the nearer corner can set that pair's bound.
    final sumExtent =
        math.max(1.0, sum) / (1 + perspective * (1 - difference) / 2);
    final differenceExtent =
        math.max(1.0, difference) / (1 + perspective * (1 - sum) / 2);
    // Round the crossover of the bounds with a conservative smooth maximum.
    // The margin fades to zero before the exact, full-size cardinal poses.
    final window = .02 * blend;
    final overlap =
        math.max(0.0, window - (sumExtent - differenceExtent).abs());
    final margin = window > 0 ? overlap * overlap / (4 * window) : 0.0;
    return (
      perspective: perspective,
      scale: 1 / (math.max(sumExtent, differenceExtent) + margin),
    );
  }

  static Matrix4 _framedFace(Size viewport, double angle, int face,
          ({double perspective, double scale}) framing) =>
      Matrix4.identity()
        ..scaleByDouble(framing.scale, framing.scale, 1, 1)
        ..multiply(_billboardFace(viewport, angle, face, framing.perspective));

  @visibleForTesting
  static Matrix4 billboardFaceTransform(
          Size viewport, double angle, int face) =>
      _framedFace(viewport, angle, face, _billboardFraming(angle));

  // A 10W focal length gives about 3.3% uncovered area at a diagonal.
  // The camera stays fixed at 10.5W from the central axis.
  static const _viewportPerspective = .1;
  static List<int> viewportFaces(double angle) =>
      _billboardFaces(angle, _viewportPerspective);

  /// Stylized screen framing. Rotate the square once and project all four
  /// columns. The outer columns define the horizontal screen aperture. The
  /// nearest column sets the common height. All faces share this projection.
  static Matrix4 _viewportCamera(Size size, double angle) {
    final half = size.width / 2;
    final cosine = math.cos(angle);
    final sine = math.sin(angle);
    final perspective = _viewportPerspective / size.width;
    final axisW = 1 + perspective * half;
    var nearestW = double.infinity;
    var left = double.infinity;
    var right = double.negativeInfinity;
    for (final x in [-half, half]) {
      for (final z in [-half, half]) {
        final w = axisW - perspective * (z * cosine - x * sine);
        final screenX = (x * cosine + z * sine) / w;
        nearestW = math.min(nearestW, w);
        left = math.min(left, screenX);
        right = math.max(right, screenX);
      }
    }
    final aperture = size.width / (right - left);
    final offset = -(right + left) * aperture / 2;
    return Matrix4.identity()
      ..setEntry(0, 0, aperture / nearestW)
      ..setEntry(0, 2, -offset * perspective / nearestW)
      ..setEntry(0, 3, offset * axisW / nearestW)
      ..setEntry(3, 2, -perspective / nearestW)
      ..setEntry(3, 3, axisW / nearestW)
      ..rotateY(angle);
  }

  static Matrix4 _projectFace(Matrix4 camera, double width, int face) =>
      camera.clone()
        ..rotateY(face * math.pi / 2)
        ..translateByDouble(0, 0, width / 2, 1);

  static Matrix4 viewportFaceTransform(Size viewport, double angle, int face) =>
      _projectFace(_viewportCamera(viewport, angle), viewport.width, face);

  // The entire face is in frame, so UV placement is independent of angle.
  static Rect viewportArtworkBounds(Size viewport, Size source) {
    final fitted = applyBoxFit(BoxFit.contain, source, viewport).destination;
    return Rect.fromCenter(
        center: Offset.zero, width: fitted.width, height: fitted.height);
  }

  static double _lightShade(double normalAngle) {
    // Directional light 15 degrees to the viewer's left and a soft ambient
    // floor. Modulate the painted face with a single translucent fill.
    final incidence = math.max(0.0, math.cos(normalAngle + math.pi / 12));
    return .025 + .095 * (1 - incidence);
  }

  @override
  State<CubeAdSurface> createState() => CubeAdSurfaceState();
}

class CubeAdSurfaceState extends State<CubeAdSurface>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late final AnimationController _rotation =
      AnimationController.unbounded(vsync: this);
  bool _visible = false,
      _active = true,
      _foreground = true,
      _reduced = false,
      _dragging = false;
  bool _failed = false;
  ImageStream? _singleStream;
  ImageStreamListener? _singleListener;
  ui.Image? _singleImage;
  Gradient? _singleMaterial;
  double get angle => _rotation.value;
  bool get _loadsSingleTexture =>
      widget.immersive && widget.faceArtworks == null;
  double _screenToAngle(double dx, double width) => dx / width * math.pi / 2;
  bool get _canMove =>
      _visible &&
      _active &&
      _foreground &&
      !_reduced &&
      !_failed &&
      (!_loadsSingleTexture || _singleImage != null);
  @override
  void initState() {
    super.initState();
    _rotation.value = widget.initialAngle;
    WidgetsBinding.instance.addObserver(this);
    _foreground = WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _active = AdActivityScope.isActive(context) &&
        TickerMode.valuesOf(context).enabled &&
        (ModalRoute.of(context)?.isCurrent ?? true);
    _reduced = MediaQuery.disableAnimationsOf(context) ||
        MediaQuery.accessibleNavigationOf(context);
    _resolveSingleTexture();
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!mounted) return;
    setState(() => _foreground = state == AppLifecycleState.resumed);
    _sync();
  }

  void _sync() {
    if (!_canMove) {
      _dragging = false;
      _rotation.stop();
      if (_reduced && !widget.immersive) {
        _rotation.value = CubeAdSurface.snap(angle, 0);
      }
      return;
    }
    if (!_dragging && !_rotation.isAnimating) {
      _spin(widget.immersive ? 0 : _cruiseSpeed);
    }
  }

  void _spin(double velocity) {
    _rotation
        .animateWith(_ContinuousCubeRotation(angle, velocity, _cruiseSpeed));
  }

  double get _cruiseSpeed => -2 * math.pi / widget.revolutionSeconds;

  void _finishDrag(double velocity) {
    if (!_dragging) return;
    _dragging = false;
    if (!_canMove) return;
    if (widget.immersive) {
      _spin(velocity.clamp(-4.0, 4.0).toDouble());
    } else {
      _settle(CubeAdSurface.snap(angle, velocity));
    }
  }

  @override
  void didUpdateWidget(covariant CubeAdSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.imageUrl != widget.imageUrl ||
        oldWidget.immersive != widget.immersive ||
        (oldWidget.faceArtworks == null) != (widget.faceArtworks == null)) {
      _failed = false;
      _resolveSingleTexture();
    }
    if (oldWidget.revolutionSeconds != widget.revolutionSeconds &&
        _canMove &&
        !_dragging &&
        _rotation.isAnimating) {
      _spin(_rotation.velocity);
    }
    _sync();
  }

  void _resolveSingleTexture() {
    if (!_loadsSingleTexture) {
      _clearSingleTexture();
      return;
    }
    if (widget.imageUrl.trim().isEmpty) {
      _clearSingleTexture();
      _reportFailure();
      return;
    }
    // Match the provider used by splash precaching and inline creative images.
    final stream = CachedNetworkImageProvider(widget.imageUrl)
        .resolve(createLocalImageConfiguration(context));
    if (stream.key == _singleStream?.key) return;
    _clearSingleTexture();
    _singleStream = stream;
    final listener = ImageStreamListener((info, _) {
      if (!mounted || _singleStream != stream) {
        info.dispose();
        return;
      }
      final image = info.image.clone();
      info.dispose();
      final previous = _singleImage;
      setState(() => _singleImage = image);
      _sync();
      _disposeAfterPaint(previous);
      if (previous == null) {
        unawaited(_sampleSingleMaterial(stream, image));
      }
    }, onError: (_, __) => _reportFailure(stream));
    _singleListener = listener;
    stream.addListener(listener);
  }

  Future<void> _sampleSingleMaterial(ImageStream stream, ui.Image image) async {
    final material = await CubeAdArtwork.sampleMaterial(image);
    if (mounted && _singleStream == stream) {
      setState(() => _singleMaterial = material);
    }
  }

  void _clearSingleTexture() {
    final listener = _singleListener;
    if (listener != null) _singleStream?.removeListener(listener);
    _singleListener = null;
    _singleStream = null;
    _singleMaterial = null;
    _disposeAfterPaint(_singleImage);
    _singleImage = null;
  }

  void _disposeAfterPaint(ui.Image? image) {
    if (image != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) => image.dispose());
    }
  }

  void _reportFailure([ImageStream? stream]) {
    final failedUrl = widget.imageUrl;
    final binding = WidgetsBinding.instance;
    binding.addPostFrameCallback((_) {
      if (!mounted ||
          _failed ||
          widget.imageUrl != failedUrl ||
          (stream != null && _singleStream != stream)) {
        return;
      }
      setState(() => _failed = true);
      _sync();
      widget.onFailed?.call();
    });
    binding.ensureVisualUpdate();
  }

  Future<void> _settle(double target) async {
    if (!_canMove) return;
    try {
      await _rotation
          .animateTo(target,
              duration: const Duration(milliseconds: 350),
              curve: Curves.easeOutCubic)
          .orCancel;
      if (!mounted) return;
      _sync();
    } on TickerCanceled {/* Interrupted by drag, lifecycle, or disposal. */}
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _clearSingleTexture();
    _rotation.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => _failed
      ? const AspectRatio(
          aspectRatio: 1.15,
          child: Center(child: Icon(Icons.broken_image_outlined)))
      : VisibilityDetector(
          key: ValueKey('cube-visible-${identityHashCode(this)}'),
          onVisibilityChanged: (info) {
            final visible = info.visibleFraction >= .5;
            if (_visible != visible && mounted) {
              setState(() => _visible = visible);
              _sync();
            }
          },
          child: LayoutBuilder(builder: (context, constraints) {
            final side = constraints.maxWidth * (widget.immersive ? 1 : .56);
            final height = widget.immersive && constraints.maxHeight.isFinite
                ? constraints.maxHeight
                : side;
            final viewport = Size(side, height);
            if (viewport.isEmpty) return const SizedBox.shrink();
            final image = _singleImage;
            final single = image == null ? null : CubeAdArtwork(image: image);
            final artworks = _loadsSingleTexture
                ? List<Widget>.filled(4, single ?? const SizedBox.shrink())
                : List<Widget>.generate(4, _creative);
            return Semantics(
              label: 'Sponsored 3D creative. Swipe horizontally to rotate.',
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: _active ? widget.onTap : null,
                onHorizontalDragDown: !_canMove || !widget.immersive
                    ? null
                    : (_) {
                        _dragging = true;
                        _rotation.stop();
                      },
                onHorizontalDragStart: !_canMove
                    ? null
                    : (_) {
                        _dragging = true;
                        _rotation.stop();
                      },
                onHorizontalDragUpdate: !_canMove
                    ? null
                    : (details) {
                        _rotation.value +=
                            _screenToAngle(details.delta.dx, side);
                      },
                onHorizontalDragEnd: !_canMove
                    ? null
                    : (details) => _finishDrag(_screenToAngle(
                        details.velocity.pixelsPerSecond.dx, side)),
                onHorizontalDragCancel: !_canMove ? null : () => _finishDrag(0),
                child: AspectRatio(
                  aspectRatio:
                      widget.immersive ? constraints.maxWidth / height : 1.15,
                  child: ClipRect(
                    child: AnimatedBuilder(
                      animation: _rotation,
                      builder: (context, _) {
                        final pose = angle;
                        final camera = widget.immersive
                            ? CubeAdSurface._viewportCamera(viewport, pose)
                            : null;
                        final faces = widget.immersive
                            ? CubeAdSurface.viewportFaces(pose)
                            : CubeAdSurface.visibleFaces(pose);
                        return Stack(alignment: Alignment.center, children: [
                          for (final face in faces)
                            _face(
                              face,
                              viewport,
                              camera != null
                                  ? CubeAdSurface._projectFace(
                                      camera, side, face)
                                  : CubeAdSurface.faceTransform(
                                      side, pose, face),
                              artworks[face],
                              pose + face * math.pi / 2,
                            ),
                        ]);
                      },
                    ),
                  ),
                ),
              ),
            );
          }),
        );

  Widget _face(int face, Size viewport, Matrix4 transform, Widget artwork,
      double normalAngle) {
    return Transform(
      key: ValueKey('cube-face-$face'),
      alignment: Alignment.center,
      transform: transform,
      child: ExcludeSemantics(
        child: IgnorePointer(
          child: SizedBox.fromSize(
            size: viewport,
            child: Stack(fit: StackFit.expand, children: [
              DecoratedBox(
                decoration: BoxDecoration(
                    color: const Color(0xff18252c),
                    gradient: widget.immersive
                        ? (_singleMaterial ?? widget.faceMaterials?[face])
                        : null),
              ),
              artwork,
              ColoredBox(
                color: Colors.black.withValues(
                    alpha: widget.immersive
                        ? CubeAdSurface._lightShade(normalAngle)
                        : (1 - math.cos(normalAngle)) * .30),
              ),
            ]),
          ),
        ),
      ),
    );
  }

  Widget _creative(int face) =>
      widget.faceArtworks?[face] ??
      AdCreativeImage(
          imageUrl: widget.imageUrl,
          fit: BoxFit.contain,
          errorWidget: (_, __, ___) {
            _reportFailure();
            return const Icon(Icons.broken_image_outlined);
          });
}

/// Exponential decay of the velocity difference provides friction after a
/// fling and gentle acceleration from rest.
class _ContinuousCubeRotation extends Simulation {
  _ContinuousCubeRotation(this.start, this.initialVelocity, this.speed);
  final double start, initialVelocity, speed;
  static const _responseTime = .24;
  @override
  double x(double time) =>
      start +
      speed * time +
      (initialVelocity - speed) *
          _responseTime *
          (1 - math.exp(-time / _responseTime));
  @override
  double dx(double time) =>
      speed + (initialVelocity - speed) * math.exp(-time / _responseTime);
  @override
  bool isDone(double time) => false;
}
