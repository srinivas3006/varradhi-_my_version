import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/repositories/ugc_repository.dart';
import 'package:vaaradhi/state/app_state.dart';

class _Pages implements HttpClientAdapter {
  final calls = <RequestOptions>[];
  final List<Map<String, dynamic>> pages;
  _Pages(this.pages);
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream,
      Future<void>? cancel) async {
    calls.add(options);
    return ResponseBody.fromString(jsonEncode(pages[calls.length - 1]), 200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final since = DateTime.parse('2026-12-03T12:00:00+05:30');
  Map<String, dynamic> row(String id) => {
        'id': id,
        'title': 'Road issue',
        'reporter_status': 'published',
        'created_at': '2026-12-03T12:02:00+05:30',
      };
  Map<String, dynamic> page(List<Map<String, dynamic>> rows, [String? next]) =>
      {
        'data': rows,
        'meta': {'next': next},
        'errors': null
      };

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.authToken = null;
    AppState.instance.deviceId = 'reconciliation-fixture-installation';
  });
  void install(_Pages adapter) {
    final dio = ApiClient.instance.dio;
    final original = dio.httpClientAdapter;
    dio.httpClientAdapter = adapter;
    addTearDown(() => dio.httpClientAdapter = original);
  }

  test('reconciliation inspects later pages and already moderated submissions',
      () async {
    final api = _Pages([
      page([], 'next-fixture'),
      page([row('existing-fixture')])
    ]);
    install(api);
    expect(
        await UgcRepository.instance
            .findRecentSubmission(title: 'Road issue', since: since),
        'existing-fixture');
    expect(api.calls, hasLength(2));
    expect(api.calls.every((o) => !o.queryParameters.containsKey('status')),
        isTrue);
    expect(api.calls.last.queryParameters['cursor'], 'next-fixture');
  });
  test('ambiguous matching submissions require manual review', () async {
    install(_Pages([
      page([row('first-fixture'), row('second-fixture')])
    ]));
    await expectLater(
        UgcRepository.instance
            .findRecentSubmission(title: 'Road issue', since: since),
        throwsStateError);
  });
  test('repeated pagination cursor cannot certify a match', () async {
    install(_Pages([
      page([row('first-fixture')], 'loop'),
      page([], 'loop')
    ]));
    await expectLater(
        UgcRepository.instance
            .findRecentSubmission(title: 'Road issue', since: since),
        throwsStateError);
  });
  test('malformed success response is not an empty reconciliation result',
      () async {
    install(_Pages([
      {'data': null, 'meta': {}, 'errors': null}
    ]));
    await expectLater(
        UgcRepository.instance
            .findRecentSubmission(title: 'Road issue', since: since),
        throwsStateError);
  });
  test('missing creation timestamp must not match using current time',
      () async {
    install(_Pages([
      page([row('bad-fixture')..remove('created_at')])
    ]));
    await expectLater(
        UgcRepository.instance
            .findRecentSubmission(title: 'Road issue', since: since),
        throwsStateError);
  });
}
