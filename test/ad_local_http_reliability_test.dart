import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:dio/io.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/core/ads/ad_opportunity.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';

class _LocalTransport extends HttpOverrides {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
      'actual loopback HTTPS repository delivery survives100 refreshes without emitting events',
      () async {
    await HttpOverrides.runWithHttpOverrides(() async {
      final lab = Directory('.codex/ads-continuous-local');
      final state =
          jsonDecode(File('${lab.path}/scenario-state.json').readAsStringSync())
              as Map;
      final installation = state['actor'] as String;
      AppState.instance.deviceId = installation;
      AppState.instance.authToken = null;
      AppState.instance.hasValidLocation = false;
      final trust = SecurityContext(withTrustedRoots: false)
        ..setTrustedCertificates('${lab.path}/tls-cert.pem');
      final dio = Dio(BaseOptions(
          baseUrl: 'https://localhost:18443',
          maxRedirects: 0,
          connectTimeout: const Duration(seconds: 10),
          receiveTimeout: const Duration(seconds: 15)));
      dio.httpClientAdapter = IOHttpClientAdapter(
          createHttpClient: () => HttpClient(context: trust));
      var requests = 0, events = 0;
      dio.interceptors.add(InterceptorsWrapper(onRequest: (request, handler) {
        if (request.uri.scheme != 'https' ||
            request.uri.host != 'localhost' ||
            request.uri.port != 18443) {
          return handler.reject(DioException(
              requestOptions: request, message: 'Isolated transport only'));
        }
        if (request.path.contains('/event/') ||
            request.path.contains('/click')) {
          events++;
        }
        if (request.path.endsWith('/decision/')) {
          requests++;
          expect(
              (request.data as Map).containsKey('supported_ad_types'), false);
          expect((request.data as Map).containsKey('language'), false);
        }
        handler.next(request);
      }));
      final repo = AdRepository.test(dio: dio);
      expect(repo.hostCapabilityV1Enabled, false);
      final opportunities =
          AdOpportunity(AdHostCapabilities.home, repository: repo);
      final sequence = <Map<String, dynamic>>[], latencies = <int>[];
      for (var cycle = 0; cycle < 100; cycle++) {
        opportunities.reset();
        final watch = Stopwatch()..start();
        await opportunities.probe(5, 20, prefetch: false);
        watch.stop();
        latencies.add(watch.elapsedMilliseconds);
        final ad = opportunities.offers[5];
        expect(ad, isNotNull, reason: 'Actual HTTP cycle$cycle');
        sequence.add({
          'cycle': cycle + 1,
          'ad_id': ad!.id,
          'exposure_id': ad.exposureId,
          'placement': ad.placementZone,
          'at': DateTime.now().toUtc().toIso8601String()
        });
      }
      opportunities.dispose();
      for (final zone in ['search', 'article', 'article_end']) {
        final response = await repo.decision(
            placementZone: zone,
            host: zone == 'search'
                ? AdHostCapabilities.search
                : AdHostCapabilities.fixedZone(zone),
            contentIndex: zone == 'search' ? 5 : null,
            adType: 'banner');
        expect(response.hasErrors, false);
        expect(response.data, hasLength(1));
        sequence.add({
          'placement': zone,
          'ad_id': response.data!.single.id,
          'exposure_id': response.data!.single.exposureId
        });
      }
      final media = await dio.get<List<int>>('/media/synthetic.png',
          options: Options(responseType: ResponseType.bytes));
      expect(media.statusCode, 200);
      expect(media.data!.take(4), [137, 80, 78, 71]);
      expect(events, 0);
      expect(AppState.instance.deviceId, installation);
      expect(sequence.take(100).map((r) => r['exposure_id']).toSet(),
          hasLength(100));
      latencies.sort();
      File('build/reports/ads-continuous-reliability-20261130/actual-flutter-https.json')
          .writeAsStringSync(jsonEncode({
        'scope':
            'actual Flutter repository/controller to loopback HTTPS Django/PostgreSQL; no widget/native render or production claims',
        'requests': requests,
        'refresh_cycles': 100,
        'parsed_valid_offers': 103,
        'commercial_event_requests': events,
        'capability_v1': false,
        'installation_unchanged': true,
        'media_http_status': media.statusCode,
        'latency_ms_p50': latencies[50],
        'latency_ms_p95': latencies[95],
        'latency_scope':
            'host test process under build load; not phone performance acceptance',
        'sequence': sequence
      }));
      dio.close(force: true);
    }, _LocalTransport());
  },
      timeout: const Timeout(Duration(minutes: 8)),
      skip: !const bool.fromEnvironment('RUN_ISOLATED_AD_HTTPS'));
}
