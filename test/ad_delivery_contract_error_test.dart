import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/ads/ad_delivery_diagnostics.dart';
import 'package:vaaradhi/core/ads/ad_host_capabilities.dart';
import 'package:vaaradhi/repositories/ad_repository.dart';
import 'package:vaaradhi/state/app_state.dart';

class ContractApi implements HttpClientAdapter {
  ContractApi(this.body);
  final Map<String, dynamic> body;
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? stream,
          Future<void>? cancel) async =>
      ResponseBody.fromString(
          jsonEncode({'data': body, 'meta': {}, 'errors': null}), 200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType]
          });
  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final body in <Map<String, dynamic>>[
    {},
    {'should_show': 'false', 'ads': []},
    {'should_show': true, 'ads': 'broken'}
  ]) {
    test('malformed decision is a contract error: $body', () async {
      AppState.instance.deviceId = 'contract-fixture';
      AdDeliveryDiagnostics.clear();
      final repo =
          AdRepository.test(dio: Dio()..httpClientAdapter = ContractApi(body));
      final response = await repo.decision(
          placementZone: 'feed',
          host: AdHostCapabilities.home,
          contentIndex: 1);
      expect(response.hasErrors, true);
      expect(response.statusCode, 200);
      expect(AdDeliveryDiagnostics.snapshot.last['outcome'], 'contract_error');
    });
  }
  test('backend no-fill remains a successful decision', () async {
    AppState.instance.deviceId = 'contract-fixture';
    AdDeliveryDiagnostics.clear();
    final repo = AdRepository.test(
        dio: Dio()
          ..httpClientAdapter = ContractApi(
              {'should_show': false, 'ads': [], 'reason': 'no_eligible_ads'}));
    final response = await repo.decision(
        placementZone: 'feed', host: AdHostCapabilities.home, contentIndex: 1);
    expect(response.hasErrors, false);
    expect(response.data, isEmpty);
    expect(AdDeliveryDiagnostics.snapshot.last['server_reason'],
        'no_eligible_ads');
  });
}
