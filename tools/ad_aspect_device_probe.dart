// Controlled debug entry point: production Home/Spotlight routes, no live API.
import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/screens/home_screen.dart';
import 'package:vaaradhi/screens/spotlight_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'ad_aspect_fixtures.dart';

class AuditApi implements HttpClientAdapter {
  int stage = 0, serial = 0;
  final urls = <String, String>{};
  String get type => auditFormats[stage].$1.startsWith('video')
      ? 'video'
      : auditFormats[stage].$1;
  Map<String, dynamic> story(int i) => {
        'id': '11111111-1111-4111-8111-${i.toString().padLeft(12, '0')}',
        'type': 'article',
        'title': 'వారధి • Controlled news $i',
        'slug': 'audit-story-$i',
        'summary':
            'Controlled article text for validating the production reading route and advertisement placement. No live campaign or real news.',
        'body':
            'Controlled article text. Advertisement audit, with real production layout and navigation.',
        'image_url': urls['native'],
        'thumbnail_url': urls['native'],
        'coverage_level': 'global',
        'language': 'te',
        'published_at':
            DateTime.now().subtract(Duration(minutes: i)).toIso8601String(),
        'metadata': {
          'slug': 'audit-story-$i',
          'language': 'te',
          'coverage_level': 'global'
        }
      };
  Map<String, dynamic> offer(String zone) => {
        'id': 'controlled-aspect-$stage',
        'title': 'Controlled creative • వారధి',
        'ad_type': type,
        'placement_zone': zone,
        'image_url': urls[auditFormats[stage].$1],
        'video_url': type == 'video'
            ? 'http://127.0.0.1:8765/${auditFormats[stage].$1}.mp4'
            : '',
        'destination_url': '',
        'display_frequency': 1,
        'duration_seconds': 30,
        'tracking': {
          'tracking_version': 2,
          'exposure_id': 'aspect-$stage-${serial++}',
          'exposure_expires_at':
              DateTime.now().add(const Duration(minutes: 20)).toIso8601String()
        }
      };
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    dynamic data = <dynamic>[];
    if (o.path == '/api/v1/ads/decision/') {
      final p = o.data as Map;
      final show = p['slot'] == 'home_bottom_sticky'
          ? type == 'bottom_sticky'
          : type != 'bottom_sticky';
      data = {
        'should_show': show,
        'ads': [if (show) offer(p['placement_zone'] as String)]
      };
    } else if (o.path == '/api/v1/ads/') {
      data = <dynamic>[];
    } else if (o.path == '/api/v1/feed/home/') {
      data = {
        'personalized': [story(1)],
        'local': [],
        'cache_ttl_seconds': 0
      };
    } else if (o.path == '/api/v1/articles/feed/' ||
        o.path == '/api/v1/feed/') {
      data = List.generate(8, story);
    } else if (o.path.startsWith('/api/v1/articles/audit-story-')) {
      data = story(1);
    } else if (o.path.contains('/ads/event/') ||
        o.path.contains('/analytics/')) {
      debugPrint('ASPECT_FIXTURE_EVENT ${jsonEncode({
            'path': o.path,
            'body': o.data
          })}');
      data = {'recorded': true};
    }
    return ResponseBody.fromString(
        jsonEncode({'data': data, 'meta': {}, 'errors': null}), 200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const MaterialApp(
      home: Scaffold(body: Center(child: CircularProgressIndicator()))));
  await WidgetsBinding.instance.endOfFrame;
  for (final family in ['Mandali', 'Mandali_regular']) {
    await (FontLoader(family)
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
  }
  AppState.instance.deviceId = 'controlled-aspect-emulator';
  AppState.instance.authToken = null;
  AppState.instance.isLoggedIn = false;
  AppState.instance.hasValidLocation = false;
  final api = AuditApi();
  ApiClient.instance.dio.httpClientAdapter = api;
  for (final s in auditFormats) {
    debugPrint('ASPECT_SOURCE_START ${s.$1}');
    api.urls[s.$1] = 'http://127.0.0.1:8765/${s.$1}.png';
    debugPrint('ASPECT_SOURCE_READY ${s.$1}');
  }
  runApp(AuditApp(api));
}

class AuditApp extends StatefulWidget {
  const AuditApp(this.api, {super.key});
  final AuditApi api;
  @override
  State<AuditApp> createState() => _AuditState();
}

class _AuditState extends State<AuditApp> {
  final _frames = <FrameTiming>[];
  Timer? _timer;
  @override
  void initState() {
    super.initState();
    SchedulerBinding.instance.addTimingsCallback(_timings);
    _timer = Timer.periodic(const Duration(seconds: 10), (_) {
      if (_frames.isEmpty) return;
      final raster = _frames
          .map((f) => f.rasterDuration.inMicroseconds / 1000)
          .toList()
        ..sort();
      debugPrint('ASPECT_DEBUG_TIMINGS ${jsonEncode({
            'stage': widget.api.stage,
            'frames': raster.length,
            'raster_p90_ms': raster[((raster.length - 1) * .9).round()],
            'mode': 'debug-not-performance-certification'
          })}');
      _frames.clear();
    });
    debugPrint('ASPECT_STAGE 0 banner');
  }

  void _timings(List<FrameTiming> frames) => _frames.addAll(frames);
  @override
  void dispose() {
    _timer?.cancel();
    SchedulerBinding.instance.removeTimingsCallback(_timings);
    super.dispose();
  }

  void next() {
    setState(
        () => widget.api.stage = (widget.api.stage + 1) % auditFormats.length);
    debugPrint(
        'ASPECT_STAGE ${widget.api.stage} ${auditFormats[widget.api.stage].$1}');
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        key: ValueKey(widget.api.stage),
        theme: ThemeData(fontFamily: 'Mandali'),
        home: widget.api.type == 'bottom_sticky'
            ? const HomeScreen()
            : const SpotlightScreen(),
        builder: (context, child) => Stack(children: [
          child!,
          Positioned(
              top: MediaQuery.paddingOf(context).top + 2,
              left: 140,
              child: Material(
                  color: Colors.black87,
                  child: TextButton(
                      onPressed: next,
                      child: Text('Audit ${widget.api.stage + 1}/13 →',
                          style: const TextStyle(
                              color: Colors.white, fontSize: 12)))))
        ]),
      );
}
