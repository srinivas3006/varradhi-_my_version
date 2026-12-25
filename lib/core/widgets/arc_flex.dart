import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';

/// Release builds retain the original cover unless explicitly opted in.
class ArcFlex {
  static const enabled = bool.fromEnvironment('VAARADHI_ARC_FLEX');
  static const asset = 'shaders/arc_flex.frag';
  static const curvature = 0.035;
  static final program = _load();
  static bool _reverseInput = false;

  // The hinge angle is constant across both sheets for this frame. Project
  // the spans once per layer instead of evaluating trig for every pixel.
  static void project(ui.FragmentShader shader, double t,
      {required bool incoming, bool reverseInput = false}) {
    const angle = math.pi / 2;
    final opening = angle * ((t - .48) / .52).clamp(0.0, 1.0);
    shader
      ..setFloat(2, 4 * t * (1 - t))
      ..setFloat(3, incoming ? 1 : 0)
      ..setFloat(4, curvature)
      ..setFloat(5, t < .48 ? 1 - math.cos(angle * t / .48) : 1)
      ..setFloat(6, math.sin(opening))
      ..setFloat(7, math.cos(opening))
      ..setFloat(8, reverseInput ? 1 : 0);
  }

  // A shader filter samples a render target, whose Y direction can differ
  // between Android renderers. Test the actual filter once, never a news page.
  static Future<bool?> _probe(ui.FragmentProgram program, bool reverse) async {
    const bounds = Rect.fromLTWH(0, 0, 16, 32);
    final shader = program.fragmentShader();
    ui.Picture? picture;
    ui.Image? image;
    try {
      project(shader, 0, incoming: false, reverseInput: reverse);
      final recorder = ui.PictureRecorder();
      Canvas(recorder)
        ..saveLayer(
            bounds, Paint()..imageFilter = ui.ImageFilter.shader(shader))
        ..drawRect(bounds, Paint()..color = const Color(0xff0000ff))
        ..drawRect(const Rect.fromLTWH(0, 0, 16, 16),
            Paint()..color = const Color(0xffff0000))
        ..restore();
      picture = recorder.endRecording();
      image = await picture.toImage(16, 32);
      final bytes = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
      if (bytes == null) return null;
      int contrast(int y) {
        final offset = (y * 16 + 8) * 4;
        return bytes.getUint8(offset) - bytes.getUint8(offset + 2);
      }

      final top = contrast(8), bottom = contrast(24);
      if (top > 128 && bottom < -128) return true;
      if (top < -128 && bottom > 128) return false;
      return null;
    } finally {
      image?.dispose();
      picture?.dispose();
      shader.dispose();
    }
  }

  @visibleForTesting
  static Future<bool?> selectReverseInput(
      Future<bool?> Function(bool reverse) check) async {
    final upright = await check(false);
    if (upright == true) return false;
    if (upright == false && await check(true) == true) return true;
    return null;
  }

  static Future<ui.FragmentProgram?> _load() async {
    if (!ui.ImageFilter.isShaderFilterSupported) return null;
    try {
      if (defaultTargetPlatform == TargetPlatform.android &&
          await const MethodChannel('com.varadhi/arc_flex')
                  .invokeMethod<bool>('lowRam') ==
              true) {
        return null;
      }
      final loaded = await ui.FragmentProgram.fromAsset(asset);
      final reverse = await selectReverseInput((flip) => _probe(loaded, flip))
          .timeout(const Duration(seconds: 3));
      if (reverse == null) return null;
      _reverseInput = reverse;
      return loaded;
    } catch (error) {
      debugPrint('Arc Flex unavailable: $error');
      return null;
    }
  }
}

/// Evaluate only frames that actually ran the fold. Timings may be
/// delivered in batches well after the reader lets go.
class ArcBudget {
  final _timestamps = <int>{};
  int _count = 0, _misses = 0;
  bool simplified = false;

  void reset() {
    // The engine may still deliver timings recorded before the app paused.
    _timestamps.clear();
    _count = _misses = 0;
    simplified = false;
  }

  void sample(int timestamp) {
    if (_timestamps.length >= 180) _timestamps.remove(_timestamps.first);
    _timestamps.add(timestamp);
  }

  void record(int timestamp, int rasterMicros, int buildMicros) {
    if (simplified || !_timestamps.remove(timestamp)) return;
    if (math.max(rasterMicros, buildMicros) > 16667) _misses++;
    if (++_count == 30) {
      simplified = _misses >= 10;
      _misses = _count = 0;
    }
  }
}

/// Lock the rendering strategy for the whole gesture. In particular, a
/// late asset load or a memory warning must not change the current fold.
class ArcHost extends StatefulWidget {
  const ArcHost(
      {super.key,
      required this.controller,
      required this.builder,
      required this.program});
  final Future<ui.FragmentProgram?> program;
  final PageController controller;
  final Widget Function(ui.FragmentProgram?, bool, ArcBudget) builder;
  @override
  State<ArcHost> createState() => _ArcHostState();
}

class _ArcHostState extends State<ArcHost> with WidgetsBindingObserver {
  final _budget = ArcBudget();
  ui.FragmentProgram? _available, _active;
  bool _backgrounded = false;
  Timer? _retry;
  int _retrySeconds = 15;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.program.then((value) {
      // Keep a successful load even if a trim arrived during initialization.
      if (!mounted || value == null) return;
      _available = value;
      SchedulerBinding.instance.addTimingsCallback(_timings);
      _updateAtRest();
    });
  }

  void _timings(List<ui.FrameTiming> frames) {
    for (final frame in frames) {
      _budget.record(
          frame.timestampInMicroseconds(ui.FramePhase.vsyncStart),
          frame.rasterDuration.inMicroseconds,
          frame.buildDuration.inMicroseconds);
    }
    if (_budget.simplified) _simplify();
  }

  @override
  void didHaveMemoryPressure() {
    _retry?.cancel();
    _retry = null;
    _simplify();
  }

  void _simplify() {
    _budget.simplified = true;
    _updateAtRest();
    if (_backgrounded || _retry != null) return;
    _retry = Timer(Duration(seconds: _retrySeconds), () {
      _retry = null;
      if (!mounted || _backgrounded) return;
      _retrySeconds = math.min(120, _retrySeconds * 2);
      _budget.reset();
      _updateAtRest();
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused) {
      _backgrounded = true;
      _retry?.cancel();
      _retry = null;
    } else if (state == AppLifecycleState.resumed && _backgrounded) {
      _backgrounded = false;
      _retrySeconds = 15;
      // Android can trim the UI while another app is in front. Retry only
      // a supported program, leaving accessibility and low-RAM checks intact.
      _budget.reset();
      _updateAtRest();
    }
  }

  void _updateAtRest() {
    if (!mounted ||
        widget.controller.positions.any((p) => p.isScrollingNotifier.value)) {
      return;
    }
    final next = _budget.simplified ? null : _available;
    if (_active != next) setState(() => _active = next);
  }

  @override
  Widget build(BuildContext context) {
    final reduced = MediaQuery.disableAnimationsOf(context);
    return NotificationListener<ScrollEndNotification>(
      onNotification: (event) {
        if (event.depth == 0) {
          WidgetsBinding.instance.addPostFrameCallback((_) => _updateAtRest());
        }
        return false;
      },
      child: widget.builder(reduced ? null : _active, reduced, _budget),
    );
  }

  @override
  void dispose() {
    _retry?.cancel();
    if (_available != null) {
      SchedulerBinding.instance.removeTimingsCallback(_timings);
    }
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}

/// Keep Flutter's target selection, overscroll and drag arbitration.
/// Only the release simulation changes. A new drag interrupts it normally.
class ArcPhysics extends PageScrollPhysics {
  const ArcPhysics({super.parent});

  @override
  ArcPhysics applyTo(ScrollPhysics? ancestor) =>
      ArcPhysics(parent: buildParent(ancestor));

  @override
  Simulation? createBallisticSimulation(
      ScrollMetrics position, double velocity) {
    final original = super.createBallisticSimulation(position, velocity);
    if (original is! ScrollSpringSimulation ||
        position.outOfRange ||
        position.viewportDimension <= 0) {
      return original;
    }
    final target = original
        .x(10)
        .clamp(position.minScrollExtent, position.maxScrollExtent);
    if ((target - position.pixels).abs() < 0.01) return original;
    return ArcSettle(
        position.pixels, target, velocity, position.viewportDimension);
  }
}

/// A damped spring on a gradually accelerating clock. The early part of
/// the release stays visible, while the tail still settles exactly on time.
class ArcSettle extends Simulation {
  static const _frequency = 4.2;
  ArcSettle(this.start, this.end, double velocity, double height)
      : duration =
            0.45 - 0.10 * (velocity.abs() / (height * 3)).clamp(0.0, 1.0),
        _rate = (velocity / (end - start)).clamp(0.0, 7.0);

  final double start, end, duration, _rate;

  @override
  double x(double time) {
    if (isDone(time)) return end;
    final u = time / (duration - .7 * time);
    final slope = _frequency - _rate * duration;
    return end + (start - end) * (1 + slope * u) * math.exp(-_frequency * u);
  }

  @override
  double dx(double time) {
    if (isDone(time)) return 0;
    final denominator = duration - .7 * time;
    final u = time / denominator;
    final initial = _rate * duration;
    return (end - start) *
        (initial + _frequency * (_frequency - initial) * u) *
        math.exp(-_frequency * u) *
        duration /
        (denominator * denominator);
  }

  @override
  bool isDone(double time) => time >= duration;
}

/// VisibilityDetector sees the rectangular layer, not the shader mask.
/// A folded creative cannot use that rectangle as proof of viewability.
class ArcPageVisibility extends InheritedWidget {
  const ArcPageVisibility(
      {super.key, required this.flat, required super.child});
  final bool flat;
  static bool flatOf(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<ArcPageVisibility>()?.flat ??
      true;
  @override
  bool updateShouldNotify(ArcPageVisibility oldWidget) =>
      flat != oldWidget.flat;
}

/// Each page owns its uniform buffer. Only moving pages allocate a shader.
/// The live subtree stays mounted through drag, cancellation and settling.
class ArcSurface extends StatefulWidget {
  const ArcSurface(
      {super.key,
      required this.program,
      required this.reduced,
      required this.budget,
      required this.delta,
      required this.child});
  final ui.FragmentProgram? program;
  final bool reduced;
  final ArcBudget budget;
  final double delta;
  final Widget child;

  @override
  State<ArcSurface> createState() => _ArcSurfaceState();
}

class _ArcSurfaceState extends State<ArcSurface> {
  // ImageFiltered compares old and new filters. Alternating two buffers
  // makes the uniform change visible without allocating a shader per frame.
  final _buffers = List<ui.FragmentShader?>.filled(2, null);
  int _next = 0;
  static final _idle = ui.ImageFilter.blur(sigmaX: 0, sigmaY: 0);

  @override
  Widget build(BuildContext context) {
    final d = widget.delta;
    final turning = !widget.reduced && d.abs() > 0 && d.abs() < 1;
    final moving = widget.program != null && turning;
    final light = turning && !moving;
    final t = d > 0 ? 1 - d : -d;
    ui.ImageFilter filter = _idle;
    if (moving) {
      widget.budget.sample(
          SchedulerBinding.instance.currentSystemFrameTimeStamp.inMicroseconds);
      _next = 1 - _next;
      final shader = _buffers[_next] ??= widget.program!.fragmentShader();
      ArcFlex.project(shader, t,
          incoming: d > 0, reverseInput: ArcFlex._reverseInput);
      filter = ui.ImageFilter.shader(shader);
    }
    // Keep the live child in the same element tree when switching quality.
    // The lower sheet clips over the upper one. Compression stays inside
    // the overlap, leaving both outer edges anchored even near t=0 or 1.
    final fold = light ? ArcFoldClipper(t) : null;
    final edge = fold?.edge ?? 0.0;
    final overlap = 1 - edge - (fold?.curl ?? 0.0);
    return ClipPath(
      clipper: d > 0 ? fold : null,
      clipBehavior: light && d > 0 ? Clip.antiAlias : Clip.none,
      child: CustomPaint(
        foregroundPainter: fold == null ? null : _FoldShade(fold),
        child: Transform.scale(
          alignment: d > 0 ? Alignment.bottomCenter : Alignment.topCenter,
          scaleY: 1 - .85 * edge * overlap,
          child: ImageFiltered(
            enabled: moving,
            imageFilter: filter,
            child: ClipRect(
              child: ColoredBox(
                color: Theme.of(context).scaffoldBackgroundColor,
                child: IgnorePointer(
                  ignoring: d != 0,
                  child: ArcPageVisibility(flat: d == 0, child: widget.child),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    for (final shader in _buffers) {
      shader?.dispose();
    }
    super.dispose();
  }
}

/// A live, shader-free version of the same two-phase hinge. No page capture.
class ArcFoldClipper extends CustomClipper<Path> {
  ArcFoldClipper(double t) {
    final first = 1 - math.cos(math.pi / 2 * (t / .48).clamp(0.0, 1.0));
    final second = math.sin(math.pi / 2 * ((t - .48) / .52).clamp(0.0, 1.0));
    edge = (1 - .5 * first) * (1 - second);
    curl = ArcFlex.curvature * 4 * t * (1 - t) * first * (1 - second);
  }

  late final double edge;
  late final double curl;

  @override
  Path getClip(Size size) {
    final y = size.height * edge;
    return Path()
      ..moveTo(0, y)
      ..quadraticBezierTo(
          size.width / 2, y + 2 * curl * size.height, size.width, y)
      ..lineTo(size.width, size.height)
      ..lineTo(0, size.height)
      ..close();
  }

  @override
  bool shouldReclip(ArcFoldClipper old) => edge != old.edge || curl != old.curl;
}

class _FoldShade extends CustomPainter {
  const _FoldShade(this.fold);
  final ArcFoldClipper fold;

  @override
  void paint(Canvas canvas, Size size) {
    final edge = fold.edge;
    final y = size.height * (edge + fold.curl * .5);
    final height = size.height * (.06 + fold.curl);
    final shade = Colors.black.withValues(alpha: .78 * edge * (1 - edge));
    final strip = Rect.fromLTRB(0, y - height, size.width, y + height);
    canvas.drawRect(
        strip,
        Paint()
          ..shader = LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [Colors.transparent, shade, Colors.transparent],
          ).createShader(strip));
  }

  @override
  bool shouldRepaint(_FoldShade old) => fold.shouldReclip(old.fold);
}
