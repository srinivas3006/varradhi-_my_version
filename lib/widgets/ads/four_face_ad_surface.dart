import 'dart:async';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter_cache_manager/flutter_cache_manager.dart';
import 'package:visibility_detector/visibility_detector.dart';
import '../../core/ads/ad_exposure_tracker.dart';
import '../../models/ad_banner.dart';
import '../../state/app_state.dart';
import 'cube_ad_artwork.dart';
import 'ad_creative_image.dart';
import 'ad_viewability_detector.dart';
import 'cube_ad_surface.dart';

typedef FaceImageLoader = Future<ImageProvider> Function(
    String url, String cacheKey, int width, int height);

enum FourFaceReadiness { preparing, faces, fallback, unavailable }

/// Media preparation only: delivery, viewability, clicks and duration still
/// belong to the existing host/detector. No painted signal until decoded art.
class FourFaceAdSurface extends StatefulWidget {
  const FourFaceAdSurface(
      {super.key,
      required this.ad,
      this.immersive = false,
      this.onTap,
      this.onFailed,
      this.initialAngle = 0,
      @visibleForTesting this.imageLoader});
  final AdBanner ad;
  final bool immersive;
  final VoidCallback? onTap, onFailed;
  final double initialAngle;
  final FaceImageLoader? imageLoader;

  @override
  State<FourFaceAdSurface> createState() => _FourFaceAdSurfaceState();
}

class _FourFaceAdSurfaceState extends State<FourFaceAdSurface>
    with WidgetsBindingObserver {
  static const _transformOrder = ['front', 'left', 'back', 'right'];
  FourFaceReadiness _phase = FourFaceReadiness.preparing;
  Map<String, ui.Image> _images = {};
  List<Gradient?>? _faceMaterials;
  _FaceJob? _job;
  FourFacePreloader? _preloader;
  int _generation = 0, _width = 512, _height = 1024;
  bool _visible = false, _scope = true, _foreground = true;
  bool _failureNotified = false;
  final _cubeKey = GlobalKey<CubeAdSurfaceState>();
  late double _resumeAngle;
  Timer? _expiry;
  bool get _valid =>
      widget.ad.isFourFace &&
      widget.ad.validPresentation &&
      AdExposureTracker.instance.valid(widget.ad);
  bool _current(int generation) =>
      mounted &&
      generation == _generation &&
      _valid &&
      _visible &&
      _scope &&
      _foreground;

  @override
  void initState() {
    super.initState();
    _resumeAngle = widget.initialAngle;
    WidgetsBinding.instance.addObserver(this);
    AppState.instance.addListener(_sync);
    AdExposureTracker.instance.addListener(_sync);
    _foreground = WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    _scheduleExpiry();
  }

  void _scheduleExpiry() {
    _expiry?.cancel();
    final until =
        widget.ad.exposureExpiresAt?.subtract(const Duration(seconds: 5));
    if (until != null) _expiry = Timer(until.difference(DateTime.now()), _sync);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _preloader =
        context.dependOnInheritedWidgetOfExactType<FourFaceScope>()?.preloader;
    _scope = AdActivityScope.isActive(context) &&
        TickerMode.valuesOf(context).enabled &&
        (ModalRoute.of(context)?.isCurrent ?? true);
    _sync();
  }

  @override
  void didUpdateWidget(FourFaceAdSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.exposureId != widget.ad.exposureId ||
        oldWidget.ad.faces?.sameAs(widget.ad.faces) != true ||
        oldWidget.ad.imageUrl != widget.ad.imageUrl) {
      _cancel();
      _resumeAngle = widget.initialAngle;
      _failureNotified = false;
      _phase = FourFaceReadiness.preparing;
      _scheduleExpiry();
    }
    _sync();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _sync();
  }

  void _cancel() {
    _resumeAngle = _cubeKey.currentState?.angle ?? _resumeAngle;
    ++_generation;
    _job?.cancel();
    _job = null;
    final previous = _images;
    _images = {};
    _faceMaterials = null;
    // Let RawImage detach before releasing our engine image handles.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      for (final image in previous.values) {
        image.dispose();
      }
    });
  }

  void _sync() {
    if (!mounted) return;
    if (!_valid) {
      _cancel();
      _phase = FourFaceReadiness.unavailable;
      if (_scope && _foreground && _visible) _notifyFailure();
    } else if (!_scope || !_foreground) {
      if (_job != null || _images.isNotEmpty) _cancel();
      if (_phase != FourFaceReadiness.unavailable) {
        _phase = FourFaceReadiness.preparing;
      }
    } else if (_job == null && _phase == FourFaceReadiness.preparing) {
      final warm = _preloader?._take(widget.ad);
      if (warm != null) {
        _display(warm);
      } else if (_visible) {
        _display(_FaceJob(widget.ad, createLocalImageConfiguration(context),
            _width, _height, widget.imageLoader));
      }
    }
    setState(() {});
  }

  void _notifyFailure() {
    if (_failureNotified) return;
    _failureNotified = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _phase == FourFaceReadiness.unavailable) {
        widget.onFailed?.call();
      }
    });
  }

  void _display(_FaceJob job) {
    final generation = _generation;
    void apply() {
      if (!mounted || !identical(_job, job) || generation != _generation) {
        return;
      }
      _job = null;
      if (!_valid || !_foreground || !_scope) {
        job.cancel();
        _sync();
        return;
      }
      setState(() {
        _images = job.images;
        _phase = _images.length == 4
            ? FourFaceReadiness.faces
            : _images.isNotEmpty
                ? FourFaceReadiness.fallback
                : FourFaceReadiness.unavailable;
      });
      if (_phase == FourFaceReadiness.unavailable) {
        _notifyFailure();
      } else if (widget.immersive && _phase == FourFaceReadiness.faces) {
        unawaited(_prepareMaterials(_images, generation));
      }
    }

    _job = job;
    if (job.ready) {
      apply();
    } else {
      unawaited(job.done.then((_) => apply()));
    }
  }

  Future<void> _prepareMaterials(
      Map<String, ui.Image> images, int generation) async {
    final materials = await Future.wait([
      for (final name in _transformOrder)
        CubeAdArtwork.sampleMaterial(images[name]!),
    ]);
    if (_current(generation)) setState(() => _faceMaterials = materials);
  }

  @override
  Widget build(BuildContext context) => VisibilityDetector(
        key: ValueKey('four-face-visible-${identityHashCode(this)}'),
        onVisibilityChanged: (info) {
          final visible = info.visibleFraction > 0;
          if (_visible != visible) {
            _visible = visible;
            if (!visible && (_job != null || _images.isNotEmpty)) {
              _cancel();
              _phase = FourFaceReadiness.preparing;
            }
            _sync();
          }
        },
        child: LayoutBuilder(builder: (context, constraints) {
          final ratio = MediaQuery.devicePixelRatioOf(context);
          _width = (constraints.maxWidth * ratio).round().clamp(128, 1080);
          final height = widget.immersive && constraints.maxHeight.isFinite
              ? constraints.maxHeight
              : constraints.maxWidth / 1.15;
          _height = (height * ratio).round().clamp(128, 2400);
          Widget child;
          if (_phase == FourFaceReadiness.faces) {
            // Transform indices, not Map.values: visible 0/90/180/270 = F/R/B/L.
            child = CubeAdSurface(
                key: _cubeKey,
                imageUrl: widget.ad.imageUrl,
                immersive: widget.immersive,
                initialAngle: _resumeAngle,
                onTap: widget.onTap,
                faceMaterials: _faceMaterials,
                faceArtworks: [
                  for (final name in _transformOrder)
                    CubeAdArtwork(image: _images[name]!)
                ]);
          } else if (_phase == FourFaceReadiness.fallback) {
            child = GestureDetector(
                onTap: widget.onTap,
                child: CubeAdArtwork(image: _images['fallback']!));
          } else if (_phase == FourFaceReadiness.unavailable) {
            child = const SizedBox.shrink();
          } else if (_preloader != null) {
            // A fast swipe can beat the network. Use only this offer's poster.
            child = GestureDetector(
                onTap: widget.onTap,
                child: AdCreativeImage(
                    imageUrl: widget.ad.imageUrl,
                    fit: BoxFit.contain,
                    errorWidget: (_, __, ___) => const SizedBox.expand()));
          } else {
            child = const ColoredBox(
                color: Color(0xff18252c),
                child: Center(
                    child: SizedBox(
                        width: 24,
                        height: 24,
                        child: CircularProgressIndicator(strokeWidth: 2))));
          }
          return SizedBox(
              width: constraints.maxWidth,
              height: height,
              child: KeyedSubtree(key: ValueKey(_phase), child: child));
        }),
      );

  @override
  void dispose() {
    _expiry?.cancel();
    _cancel();
    WidgetsBinding.instance.removeObserver(this);
    AppState.instance.removeListener(_sync);
    AdExposureTracker.instance.removeListener(_sync);
    super.dispose();
  }
}

class _FaceDecode {
  _FaceDecode(this.stream) {
    listener = ImageStreamListener((info, _) {
      final image = info.image.clone();
      info.dispose();
      if (!completer.isCompleted) {
        completer.complete(image);
      } else {
        image.dispose();
      }
    }, onError: (Object error, StackTrace? stack) {
      if (!completer.isCompleted) completer.completeError(error, stack);
    });
    stream.addListener(listener);
  }
  final ImageStream stream;
  late final ImageStreamListener listener;
  final completer = Completer<ui.Image>();
  Future<ui.Image> get result => completer.future;
  void detach() => stream.removeListener(listener);
  void cancel() {
    detach();
    if (!completer.isCompleted) {
      completer.completeError(StateError('Face loading cancelled'));
    }
  }
}

/// A single screen-owned, transferable decode. No detector or ad request.
class FourFacePreloader {
  _FaceJob? _next;
  Timer? _expiry;

  Future<void> preload(
      AdBanner ad, ImageConfiguration configuration, Size pixels,
      {FaceImageLoader? imageLoader}) async {
    if (identical(_next?.ad, ad)) return _next!.done;
    clear();
    if (!ad.isFourFace ||
        !ad.validPresentation ||
        !AdExposureTracker.instance.valid(ad)) {
      return;
    }
    final job = _next = _FaceJob(
        ad,
        configuration,
        pixels.width.round().clamp(128, 1080),
        pixels.height.round().clamp(128, 2400),
        imageLoader);
    _expiry = Timer(const Duration(minutes: 1), clear);
    await job.done;
    if (identical(_next, job) && job.images.isEmpty) clear();
  }

  _FaceJob? _take(AdBanner ad) {
    if (!identical(_next?.ad, ad)) return null;
    _expiry?.cancel();
    final result = _next;
    _next = null;
    return result;
  }

  void clear() {
    _expiry?.cancel();
    _next?.cancel();
    _next = null;
  }
}

class FourFaceScope extends InheritedWidget {
  const FourFaceScope(
      {super.key, required this.preloader, required super.child});
  final FourFacePreloader preloader;
  @override
  bool updateShouldNotify(FourFaceScope oldWidget) =>
      preloader != oldWidget.preloader;
}

class _FaceJob {
  _FaceJob(this.ad, this.configuration, this._width, this._height,
      this.imageLoader) {
    done = _prepare();
  }
  final AdBanner ad;
  final ImageConfiguration configuration;
  final int _width, _height;
  final FaceImageLoader? imageLoader;
  final images = <String, ui.Image>{};
  final _decodes = <_FaceDecode>{};
  int _generation = 0;
  bool ready = false;
  late final Future<void> done;

  bool _current(int generation) =>
      generation == _generation && AdExposureTracker.instance.valid(ad);

  void cancel() {
    ++_generation;
    for (final watch in _decodes.toList()) {
      watch.cancel();
    }
    for (final image in images.values) {
      image.dispose();
    }
    images.clear();
  }

  static Future<ImageProvider> _cached(
      String url, String key, int width, int height) async {
    final file = await DefaultCacheManager()
        .getSingleFile(url, key: key)
        .timeout(const Duration(seconds: 8));
    // Client resource budget, not an invented backend pixel/aspect constraint.
    if (await file.length() > 16 * 1024 * 1024) {
      await DefaultCacheManager().removeFile(key);
      throw StateError('Creative exceeds client encoded-image budget');
    }
    return ResizeImage(CachedNetworkImageProvider(url, cacheKey: key),
        width: width, height: height, policy: ResizeImagePolicy.fit);
  }

  Future<ui.Image> _load(String name, String url, int generation) async {
    final provider = await (imageLoader ?? _cached)(
        url, 'four-face:${ad.id}:${ad.exposureId}:$name:$url', _width, _height);
    if (!_current(generation)) throw StateError('Stale face load');
    final watch = _FaceDecode(provider.resolve(configuration));
    _decodes.add(watch);
    try {
      final image = await watch.result.timeout(const Duration(seconds: 4));
      if (!_current(generation)) {
        image.dispose();
        throw StateError('Stale face decode');
      }
      return image;
    } finally {
      watch.detach();
      _decodes.remove(watch);
    }
  }

  Future<void> _prepare() async {
    final generation = _generation;
    final entries = ad.faces!.toJson().entries.toList();
    var cursor = 0;
    Future<void> worker() async {
      while (cursor < entries.length && _current(generation)) {
        final entry = entries[cursor++];
        final image = await _load(entry.key, entry.value, generation);
        if (!_current(generation)) {
          image.dispose();
          return;
        }
        images[entry.key] = image;
      }
    }

    try {
      await Future.wait([worker(), worker()], eagerError: true)
          .timeout(const Duration(seconds: 15));
      if (images.length != 4) throw StateError('Incomplete face load');
    } catch (_) {
      if (!_current(generation)) {
        cancel();
        return;
      }
      cancel();
      final fallbackGeneration = _generation;
      try {
        final fallback =
            await _load('fallback', ad.imageUrl, fallbackGeneration)
                .timeout(const Duration(seconds: 12));
        if (_current(fallbackGeneration)) {
          images['fallback'] = fallback;
        } else {
          fallback.dispose();
        }
      } catch (_) {
        cancel();
      }
    } finally {
      ready = true;
    }
  }
}
