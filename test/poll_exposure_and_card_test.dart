import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/poll.dart';
import 'package:vaaradhi/services/poll_exposure.dart';
import 'package:vaaradhi/services/api_service.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/poll_card.dart';

Poll _poll({String id = 'p1', int? voted}) => Poll(
      id: id,
      question: 'Who will win?',
      options: const ['Congress', 'BRS', 'BJP'],
      votes: [0, 2, 0],
      selectedOption: voted,
    );

class _Adapter implements HttpClientAdapter {
  _Adapter(this.status);
  final int status;
  int calls = 0;
  @override
  Future<ResponseBody> fetch(
      RequestOptions o, Stream<Uint8List>? _, Future<void>? __) async {
    calls++;
    return ResponseBody.fromString(
        jsonEncode(status < 300
            ? {
                'data': {
                  'id': 'p1',
                  'question': 'Who will win?',
                  'option_a': 'Congress',
                  'option_b': 'BRS',
                  'vote_a_count': 1,
                  'vote_b_count': 2,
                  'total_votes': 3,
                  'user_vote': 'a'
                }
              }
            : {
                'errors': {'message': 'x'}
              }),
        status,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final exposure = PollExposure.instance;

  setUp(() {
    ApiService.instance.resetPollRequestState();
    SharedPreferences.setMockInitialValues({});
    exposure.resetForTest();
    AppState.instance.language = 'English';
  });
  tearDown(() => AppState.instance.language = 'Telugu');

  group('server-authoritative poll exposure', () {
    test('legacy local flags cannot hide a reset vote', () async {
      SharedPreferences.setMockInitialValues({
        PollExposure.viewsKey: '{"p1":99}',
        PollExposure.votedKey: ['p1']
      });
      await exposure.ready();
      expect(exposure.shouldShow(_poll()), isTrue);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.containsKey(PollExposure.votedKey), isFalse);
    });
    test('server vote hides it next session; reset permits it again', () async {
      await exposure.markShown('p1');
      expect(exposure.shouldShow(_poll(voted: 1)), isTrue);
      exposure.newSessionForTest();
      expect(exposure.shouldShow(_poll(voted: 1)), isFalse);
      expect(exposure.shouldShow(_poll()), isTrue);
    });
    test('eligible preserves order and server vote state', () async {
      expect(
          exposure.eligible([
            _poll(id: 'a'),
            _poll(id: 'b', voted: 0),
            _poll(id: 'c')
          ]).map((p) => p.id),
          ['a', 'c']);
    });
  });

  group('feeds use the cap', () {
    test('Spotlight inserts each eligible poll once, no cycling', () {
      final src =
          File('lib/spotlight/spotlight_controller.dart').readAsStringSync();
      expect(src, contains('PollExposure.instance.eligible(_pollsPool)'));
      expect(src, contains('pollIndex < polls.length'));
      expect(src, isNot(contains('pollIndex++ % _pollsPool.length')));
    });

    test('Home picks the first eligible poll', () {
      final src = File('lib/screens/news_feed_tab.dart').readAsStringSync();
      expect(src, contains('PollExposure.instance.eligible(polls)'));
    });
  });

  group('card', () {
    Future<void> pump(WidgetTester tester, Poll poll) async {
      tester.view.physicalSize = const Size(1080, 2400);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  padding: const EdgeInsets.all(16),
                  child: PollCard(poll: poll)))));
      await tester.pumpAndSettle();
    }

    testWidgets('before voting: question, tappable options, no percentages',
        (tester) async {
      await pump(tester, _poll());
      expect(find.text('Who will win?'), findsOneWidget);
      expect(find.text('Select an option, then tap Vote'), findsOneWidget);
      for (var i = 0; i < 3; i++) {
        expect(find.byKey(Key('poll_option_$i')), findsOneWidget);
      }
      expect(find.textContaining('%'), findsNothing);
      expect(find.text('2 votes'), findsOneWidget);
    });

    testWidgets(
        'selection indicator follows the pending choice before submitting',
        (tester) async {
      await pump(tester, _poll());
      final checked = find.byIcon(Icons.radio_button_checked_rounded);
      expect(checked, findsNothing);
      for (final i in [0, 1]) {
        final row = find.byKey(Key('poll_option_$i'));
        await tester.tap(row);
        await tester.pumpAndSettle();
        expect(checked, findsOneWidget);
        expect(find.descendant(of: row, matching: checked), findsOneWidget);
        expect(find.byType(LinearProgressIndicator), findsNothing);
      }
    });

    testWidgets(
        'large Telugu closed results wrap in dark mode with no false winner',
        (tester) async {
      AppState.instance.language = 'Telugu';
      tester.view.physicalSize = const Size(640, 1136);
      tester.view.devicePixelRatio = 2;
      addTearDown(tester.view.reset);
      final poll = Poll(
          id: 'tie',
          question: 'మీ ప్రాంతంలో ప్రాధాన్యత ఇవ్వాల్సిన అంశం ఏది?',
          options: const ['ప్రజా రవాణా సౌకర్యాలు', 'తాగునీటి సరఫరా'],
          votes: [15, 15],
          coverageLevel: 'assembly',
          isActive: false,
          selectedOption: 1);
      await tester.pumpWidget(MaterialApp(
          theme: ThemeData.dark(),
          home: Scaffold(
              body: MediaQuery(
                  data:
                      const MediaQueryData(textScaler: TextScaler.linear(1.8)),
                  child: SingleChildScrollView(
                      padding: const EdgeInsets.all(16),
                      child: PollCard(poll: poll))))));
      await tester.pumpAndSettle();
      expect(find.text('తుది ఫలితాలు'), findsOneWidget);
      expect(find.text('50.0%'), findsNWidgets(2));
      expect(find.byType(LinearProgressIndicator), findsNWidgets(2));
      expect(find.byIcon(Icons.emoji_events_rounded), findsNothing);
      expect(find.byKey(const Key('poll_vote_submit')), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('voting shows results, ticks the pick and records it',
        (tester) async {
      final adapter = _Adapter(200);
      ApiClient.instance.dio.httpClientAdapter = adapter;
      final poll = _poll();
      await pump(tester, poll);
      await tester.tap(find.byKey(const Key('poll_option_0')));
      await tester.pump();
      await tester.ensureVisible(find.byKey(const Key('poll_vote_submit')));
      await tester.tap(find.byKey(const Key('poll_vote_submit')));
      await tester.pumpAndSettle();

      expect(adapter.calls, 1);
      expect(poll.selectedOption, isNull,
          reason: "input is not optimistically mutated");
      expect(find.text('3 votes'), findsOneWidget);
      expect(find.textContaining('%'), findsWidgets);
      expect(find.byKey(const Key('poll_voted_note')), findsOneWidget);
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);

      exposure.newSessionForTest();
      await exposure.ready();
      expect(exposure.shouldShow(_poll(voted: 0)), isFalse);
    });

    testWidgets('a failed vote is undone so the reader can try again',
        (tester) async {
      ApiClient.instance.dio.httpClientAdapter = _Adapter(500);
      final poll = _poll();
      await pump(tester, poll);
      await tester.tap(find.byKey(const Key('poll_option_1')));
      await tester.pump();
      await tester.ensureVisible(find.byKey(const Key('poll_vote_submit')));
      await tester.tap(find.byKey(const Key('poll_vote_submit')));
      await tester.pumpAndSettle();
      expect(poll.selectedOption, isNull);
      expect(poll.totalVotes, 2);
      expect(find.textContaining('%'), findsNothing);
    });

    testWidgets('showing the card counts one view', (tester) async {
      await exposure.ready();
      await pump(tester, _poll(id: 'seen'));
      exposure.newSessionForTest();
      await exposure.ready();
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.containsKey(PollExposure.viewsKey), isFalse);
    });

    testWidgets('no overflow on a small phone', (tester) async {
      tester.view.physicalSize = const Size(720, 1280);
      tester.view.devicePixelRatio = 2;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  child: PollCard(poll: _poll(voted: 1))))));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    });
  });
}
