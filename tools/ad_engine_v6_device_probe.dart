// Android/profile validation entry point only. The release build uses main.dart.
// Reuses production widgets and intercepted fixture offers; no live inventory.
import 'dart:async';
import 'dart:convert';
import 'dart:ui' as ui;
import 'package:cached_network_image/cached_network_image.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/models/news_article.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/spotlight/spotlight_news_card.dart';
import 'package:vaaradhi/widgets/smart_fit_image.dart';

class _OfflineOffers implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancelFuture) async {
    debugPrint('V6_FIXTURE_EVENT ${jsonEncode({
          'path': options.path,
          'body': options.data
        })}');
    return ResponseBody.fromString(
        jsonEncode({
          'data': {
            'recorded': true,
            'destination_url': 'https://controlled.invalid/no-live-inventory'
          },
          'meta': {},
          'errors': null
        }),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

Future<String> _artwork(int width, int height) async {
  final url = 'https://fixture.invalid/android-v6/${width}x$height.png';
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  canvas.drawPaint(Paint()..color = const Color(0xff143d48));
  canvas.drawRect(Rect.fromLTWH(8, 8, width - 16, height - 16),
      Paint()..color = const Color(0xffffc66b));
  final text = TextPainter(
      textDirection: TextDirection.ltr,
      text: TextSpan(
          text: height < 200
              ? 'CONTROLLED WIDE BANNER • వారధి\n${width}x$height • No live campaign'
              : 'CONTROLLED ARTWORK\nవారధి • Validation\n${width}x$height\nNo live campaign',
          style: TextStyle(
              fontFamily: 'Mandali',
              fontSize: height < 200 ? 23 : 38,
              color: const Color(0xff143d48))))
    ..layout(maxWidth: width - 32);
  text.paint(canvas, Offset(16, height * .22));
  final image = await recorder.endRecording().toImage(width, height);
  for (final provider in <ImageProvider>[
    CachedNetworkImageProvider(url),
    SmartFitImage.providerFor(url)
  ]) {
    PaintingBinding.instance.imageCache.putIfAbsent(
        provider,
        () => OneFrameImageStreamCompleter(
            Future.value(ImageInfo(image: image.clone()))));
  }
  image.dispose();
  return url;
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  for (final family in ['Mandali', 'Mandali_regular']) {
    await (FontLoader(family)
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
  }
  AppState.instance.deviceId = 'controlled-emulator-v6';
  AppState.instance.authToken = null;
  AppState.instance.hasValidLocation = false;
  ApiClient.instance.dio.httpClientAdapter = _OfflineOffers();
  final wide = await _artwork(600, 100);
  final portrait = await _artwork(600, 1200);
  final landscape = await _artwork(600, 300);
  runApp(_Probe(wide: wide, portrait: portrait, landscape: landscape));
}

class _Probe extends StatefulWidget {
  const _Probe(
      {required this.wide, required this.portrait, required this.landscape});
  final String wide, portrait, landscape;
  @override
  State<_Probe> createState() => _ProbeState();
}

class _ProbeState extends State<_Probe> {
  int _stage = 3, _serial = 0;
  bool _dark = false;
  final _frames = <FrameTiming>[];
  Timer? _metrics;
  late AdBanner _offer;
  @override
  void initState() {
    super.initState();
    _select(3, notify: false);
    SchedulerBinding.instance.addTimingsCallback(_timings);
    _metrics = Timer.periodic(const Duration(seconds: 10), (_) {
      if (_frames.isEmpty) return;
      final raster = _frames
          .map((f) => f.rasterDuration.inMicroseconds / 1000)
          .toList()
        ..sort();
      final build = _frames
          .map((f) => f.buildDuration.inMicroseconds / 1000)
          .toList()
        ..sort();
      debugPrint('V6_PROFILE ${jsonEncode({
            'stage': _stage,
            'frames': raster.length,
            'raster_p90_ms': raster[((raster.length - 1) * .9).round()],
            'build_p90_ms': build[((build.length - 1) * .9).round()],
            'raster_over_16_67_ms': raster.where((v) => v > 16.67).length
          })}');
      _frames.clear();
    });
  }

  void _timings(List<FrameTiming> timings) => _frames.addAll(timings);
  void _select(int stage, {bool notify = true}) {
    _stage = stage;
    _offer = AdBanner(
        id: 'controlled-v6-$stage',
        title: 'Controlled fixture • No live campaign',
        imageUrl: stage == 0
            ? widget.wide
            : stage == 2
                ? widget.landscape
                : widget.portrait,
        destinationUrl: 'https://controlled.invalid/no-live-inventory',
        adType: stage == 0
            ? 'bottom_sticky'
            : stage == 3
                ? 'three_d'
                : 'poster',
        placementZone: 'feed',
        targetScope: 'global',
        displayFrequency: 5,
        ctr: 0,
        trackingVersion: 2,
        exposureId: 'controlled-exposure-${_serial++}',
        exposureExpiresAt: DateTime.now().add(const Duration(minutes: 30)),
        deliveryDeviceId: AppState.instance.deviceId,
        deliveryContextKey: AdRequestContext.key);
    debugPrint('V6_STAGE $stage');
    if (notify) setState(() {});
  }

  @override
  void dispose() {
    _metrics?.cancel();
    SchedulerBinding.instance.removeTimingsCallback(_timings);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        theme: ThemeData(
            brightness: _dark ? Brightness.dark : Brightness.light,
            fontFamily: 'Mandali'),
        home: Scaffold(
            body: SafeArea(
                child: Column(children: [
          Material(
              color: const Color(0xff22343c),
              child: Row(children: [
                for (final entry in [
                  (0, 'Sticky'),
                  (1, 'Portrait'),
                  (2, 'Landscape'),
                  (3, '3D')
                ])
                  Expanded(
                      child: TextButton(
                          onPressed: () => _select(entry.$1),
                          child: Text(entry.$2,
                              style: const TextStyle(
                                  color: Colors.white, fontSize: 12)))),
                IconButton(
                    onPressed: () => setState(() => _dark = !_dark),
                    icon: const Icon(Icons.brightness_6,
                        color: Colors.white, size: 18)),
              ])),
          Expanded(
              child: SpotlightAdPage(
                  key: ValueKey(_offer.exposureId),
                  ad: _offer,
                  active: true,
                  exposureKey: _offer.exposureId,
                  onClose: () => _select((_stage + 1) % 4),
                  content: Column(children: [
                    Expanded(
                        child: SpotlightNewsCard(
                            isCurrent: false,
                            article: NewsArticle.fromJson({
                              'id': 'controlled-news',
                              'title': 'Existing news reading content',
                              'summary':
                                  'The existing news card and all interaction controls remain accessible above this full-width banner.',
                              'body':
                                  'The existing news card and all interaction controls remain accessible above this full-width banner.',
                              'image_url': widget.landscape,
                              'source': 'Vaaradhi'
                            }),
                            onTap: () {},
                            onShare: () {},
                            onClose: () {})),
                    const SizedBox(
                        height: 32,
                        child: Center(
                            child: Text(
                                'Controlled Android fixture • no live inventory'))),
                  ]))),
        ]))),
      );
}

