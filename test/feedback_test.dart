import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/localization/app_translations.dart';
import 'package:vaaradhi/repositories/feedback_repository.dart';
import 'package:vaaradhi/screens/feedback_screen.dart';
import 'package:vaaradhi/state/app_state.dart';

const reference = '9f7f1a5f-a21d-45e1-876b-3053d1647356';

class FeedbackApi implements HttpClientAdapter {
  final calls = <RequestOptions>[];
  int status = 201;
  dynamic details;
  String? retryAfter;
  Completer<void>? gate;
  bool networkFailure = false;
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancel) async {
    calls.add(options);
    await gate?.future;
    if (networkFailure) {
      throw DioException(
          requestOptions: options, type: DioExceptionType.connectionError);
    }
    return ResponseBody.fromString(
        jsonEncode({
          'data': status == 201 || status == 200 ? {'id': reference} : null,
          'meta': {},
          'errors': status >= 400
              ? {'message': 'An error occurred.', 'details': details}
              : null,
        }),
        status,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
          if (retryAfter != null) 'retry-after': [retryAfter!],
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late FeedbackApi api;
  late Dio dio;
  late FeedbackRepository repository;
  setUp(() {
    AppState.instance.deviceId = 'existing-installation';
    AppState.instance.authToken = null;
    AppState.instance.language = 'English';
    api = FeedbackApi();
    dio = Dio(BaseOptions(baseUrl: 'https://fixture.invalid'))
      ..httpClientAdapter = api;
    repository =
        FeedbackRepository(dio: dio, appVersion: () async => '1.8.6+25');
  });

  test('guests and signed-in readers use existing identity and normal auth',
      () async {
    PackageInfo.setMockInitialValues(
        appName: 'Vaaradhi',
        packageName: 'com.varadhi',
        version: '1.8.6',
        buildNumber: '25',
        buildSignature: '');
    final client = ApiClient.instance.dio;
    final old = client.httpClientAdapter;
    client.httpClientAdapter = api;
    addTearDown(() {
      client.httpClientAdapter = old;
      AppState.instance.authToken = null;
      AppState.instance.isLoggedIn = false;
    });
    final realRepository = FeedbackRepository(dio: client);
    for (final token in <String?>[null, 'test-access-token']) {
      AppState.instance.authToken = token;
      AppState.instance.isLoggedIn = token != null;
      final result = await realRepository.submit(
          type: 'bug', subject: '  Subject  ', message: '  Details  ');
      expect(result.submitted, isTrue);
      final request = api.calls.last;
      expect(request.path, '/api/v1/feedback/');
      expect(request.headers['X-Device-ID'], 'existing-installation');
      expect(request.headers['Authorization'],
          token == null ? null : 'Bearer $token');
      expect(request.data, {
        'type': 'bug',
        'subject': 'Subject',
        'message': 'Details',
        'app_version': '1.8.6+25'
      });
    }
  });
  test('content report uses paired UUID fields, never slug/user ID', () async {
    final result = await repository.submit(
        type: 'content_report',
        subject: 'Wrong location',
        message: 'Please review.',
        contentType: 'ugc',
        contentId: reference);
    expect(result.reference, reference);
    expect(api.calls.single.data['content_type'], 'ugc');
    expect(api.calls.single.data['content_id'], reference);
    expect(api.calls.single.data.containsKey('user_id'), isFalse);
  });
  test(
      'local validation rejects blank/oversized inputs, unpaired references and missing identity',
      () async {
    for (final args in [
      {'subject': ' ', 'message': 'Details'},
      {'subject': 'a' * 201, 'message': 'Details'},
      {'subject': 'Subject', 'message': 'a' * 2001},
      {'subject': 'Subject', 'message': ' '},
    ]) {
      expect(
          (await repository.submit(
                  subject: args['subject']!, message: args['message']!))
              .submitted,
          isFalse);
    }
    expect(
        (await repository.submit(
                subject: 'Subject', message: 'Details', contentType: 'article'))
            .fields,
        contains('content_id'));
    expect(
        (await repository.submit(
                subject: 'Subject',
                message: 'Details',
                contentType: 'article',
                contentId: 'story-slug'))
            .submitted,
        isFalse);
    AppState.instance.deviceId = '';
    expect(
        (await repository.submit(subject: 'Subject', message: 'Details'))
            .fields,
        contains('device_id'));
    expect(api.calls, isEmpty);
  });
  test(
      '201 is required; field strings/arrays take priority over generic errors',
      () async {
    api.status = 200;
    expect(
        (await repository.submit(subject: 'Subject', message: 'Details'))
            .submitted,
        isFalse);
    api.status = 400;
    api.details = {
      'subject': ['Fix subject.'],
      'message': 'Fix message.'
    };
    final result =
        await repository.submit(subject: 'Subject', message: 'Details');
    expect(
        result.fields, {'subject': 'Fix subject.', 'message': 'Fix message.'});
    expect(result.message, contains('Fix message.'));
    expect(result.message, isNot(contains('An error occurred.')));
  });
  test('401 never silently retries as guest; network/5xx never auto-resubmit',
      () async {
    dio.options.headers['Authorization'] = 'Bearer invalid-test-token';
    for (final status in [401, 403, 503]) {
      api.status = status;
      final before = api.calls.length;
      expect(
          (await repository.submit(subject: 'Subject', message: 'Details'))
              .submitted,
          isFalse);
      expect(api.calls.length, before + 1);
      expect(
          api.calls.last.headers['Authorization'], 'Bearer invalid-test-token');
    }
    api.networkFailure = true;
    expect(
        (await repository.submit(subject: 'Subject', message: 'Details'))
            .submitted,
        isFalse);
    expect(api.calls.length, 4);
  });
  test('429 honors Retry-After without automatic retries', () async {
    var now = DateTime.utc(2026, 11, 24, 10);
    repository = FeedbackRepository(
        dio: dio, appVersion: () async => null, now: () => now);
    api.status = 429;
    api.retryAfter = '90';
    await repository.submit(subject: 'Subject', message: 'Details');
    expect(repository.retryIn, const Duration(seconds: 90));
    await repository.submit(subject: 'Subject', message: 'Details');
    expect(api.calls, hasLength(1));
    now = now.add(const Duration(seconds: 91));
    api.status = 201;
    expect(
        (await repository.submit(subject: 'Subject', message: 'Details'))
            .submitted,
        isTrue);
    expect(api.calls.last.data.containsKey('app_version'), isFalse);
  });

  Widget page({Brightness brightness = Brightness.light, double scale = 1}) =>
      MaterialApp(
          theme: ThemeData(brightness: brightness),
          home: Builder(
              builder: (context) => MediaQuery(
                  data: MediaQuery.of(context)
                      .copyWith(textScaler: TextScaler.linear(scale)),
                  child: FeedbackScreen(repository: repository))));
  Future<void> fill(WidgetTester t) async {
    await t.enterText(find.byKey(const Key('feedback_subject')), 'My subject');
    await t.enterText(
        find.byKey(const Key('feedback_message')), 'My detailed feedback');
    await t.ensureVisible(find.byKey(const Key('feedback_submit')));
  }

  testWidgets(
      'validation sends nothing; failed submission keeps text and inline errors',
      (t) async {
    await t.pumpWidget(page());
    await t.ensureVisible(find.byKey(const Key('feedback_submit')));
    await t.tap(find.byKey(const Key('feedback_submit')));
    await t.pump();
    expect(api.calls, isEmpty);
    api.status = 400;
    api.details = {
      'subject': ['Please clarify the subject.']
    };
    await fill(t);
    await t.tap(find.byKey(const Key('feedback_submit')));
    await t.pumpAndSettle();
    expect(find.text('Please clarify the subject.'), findsWidgets);
    expect(
        (t.widget<TextFormField>(find.byKey(const Key('feedback_subject'))))
            .controller!
            .text,
        'My subject');
    expect(
        (t.widget<TextFormField>(find.byKey(const Key('feedback_message'))))
            .controller!
            .text,
        'My detailed feedback');
    expect(find.text(tr('feedback_success')), findsNothing);
  });
  testWidgets('rapid taps send once and only 201 clears the form', (t) async {
    api.gate = Completer<void>();
    await t.pumpWidget(page());
    await fill(t);
    await t.tap(find.byKey(const Key('feedback_submit')));
    await t.tap(find.byKey(const Key('feedback_submit')));
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls, hasLength(1));
    api.gate!.complete();
    await t.pumpAndSettle();
    expect(find.text(tr('feedback_success')), findsOneWidget);
    expect(find.text(reference), findsOneWidget);
    expect(find.byKey(const Key('feedback_subject')), findsNothing);
  });
  for (final brightness in Brightness.values) {
    testWidgets('small screen/large text ${brightness.name} remains scrollable',
        (t) async {
      await t.binding.setSurfaceSize(const Size(320, 760));
      addTearDown(() => t.binding.setSurfaceSize(null));
      await t.pumpWidget(page(brightness: brightness, scale: 2));
      await t.ensureVisible(find.byKey(const Key('feedback_submit')));
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
    });
  }
}
