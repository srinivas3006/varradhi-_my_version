import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/screens/profile_tab.dart';
import 'package:vaaradhi/screens/rating_invitation.dart';
import 'package:vaaradhi/services/app_rating_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late DateTime now;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    now = DateTime.utc(2026, 12, 1);
  });

  Future<AppRatingService> launch({bool success = true}) async {
    final service =
        AppRatingService(clock: () => now, launch: () async => success);
    await Future.wait([service.start(), service.start()]);
    return service;
  }

  Future<AppRatingService> eligible() async {
    final first = await launch();
    for (var i = 0; i < 30; i++) {
      await first.read('story-$i');
    }
    await launch();
    now = now.add(const Duration(days: 3));
    return launch();
  }

  test('three launches, three days and 30 different stories are all required',
      () async {
    final first = await launch();
    for (var i = 0; i < 29; i++) {
      await first.read('story-$i');
    }
    await first.read('story-0');
    await first.read('');
    now = now.add(const Duration(days: 3));
    final second = await launch();
    expect(second.due, isNull);
    await second.read('story-29');
    expect(second.due, isNull);
    final third = await launch();
    now = now.subtract(const Duration(seconds: 1));
    expect(third.due, isNull);
    now = now.add(const Duration(seconds: 1));
    expect(third.due, RatingPrompt.invitation);
  });
  test('one invitation, skip for 30 days then only native, no forced fallback',
      () async {
    final service = await eligible();
    var shown = 0;
    Future<void> invite() async {
      shown++;
    }

    await service.offer(visible: () => false, invite: invite);
    expect(shown, 0);
    await Future.wait(List.generate(
        2, (_) => service.offer(visible: () => true, invite: invite)));
    expect(shown, 1);
    now = now.add(const Duration(days: 29));
    expect((await launch()).due, isNull);
    now = now.add(const Duration(days: 1));
    final next = await launch();
    expect(next.due, RatingPrompt.native);
    var calls = 0;
    await next.offer(
        visible: () => true,
        invite: invite,
        available: () async => true,
        request: () async {
          calls++;
        });
    expect(calls, 1);
    expect(shown, 1);
    expect((await launch()).due, isNull);
    now = now.add(const Duration(days: 30));
    expect((await launch()).due, RatingPrompt.invitation);
  });
  test(
      'successful store launch suppresses offers for 90 days, manual link stays usable',
      () async {
    final first = await eligible();
    await first.offer(
        visible: () => true,
        invite: () async {
          await first.openListing();
        });
    now = now.add(const Duration(days: 89));
    expect((await launch()).due, isNull);
    now = now.add(const Duration(days: 1));
    expect((await launch()).due, isNotNull);
    expect(await first.openListing(), isTrue);
    expect((await launch()).due, isNull);
  });
  test('failed manual link and interrupted Play availability check', () async {
    await eligible();
    final service = await launch(success: false);
    expect(await service.openListing(), isFalse);
    expect(service.due, RatingPrompt.invitation);
    await service.offer(visible: () => true, invite: () async {});
    now = now.add(const Duration(days: 30));
    final next = await launch();
    var visible = true;
    var triggered = false;
    await next.offer(
        visible: () => visible,
        invite: () async {
          triggered = true;
        },
        available: () async {
          visible = false;
          return true;
        },
        request: () async {
          triggered = true;
        });
    expect(triggered, isFalse);
    expect(next.due, RatingPrompt.native);
    await next.offer(
        visible: () => true,
        invite: () async {
          triggered = true;
        },
        available: () async => false,
        request: () async {
          triggered = true;
        });
    expect(triggered, isFalse);
    expect((await launch()).due, isNull);
  });
  testWidgets('guest Profile always includes the manual Play link on Android',
      (t) async {
    await t.pumpWidget(const MaterialApp(home: Scaffold(body: ProfileTab())));
    await t.pump();
    final link = find.byKey(const Key('profile_rate_app'));
    await t.scrollUntilVisible(link, 250);
    expect(link, findsOneWidget);
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(minutes: 1));
  });
  for (final te in [false, true]) {
    testWidgets('invitation dismisses without a review, Telugu $te', (t) async {
      await t.binding.setSurfaceSize(const Size(360, 800));
      addTearDown(() => t.binding.setSurfaceSize(null));
      await t.pumpWidget(MaterialApp(
          home: Builder(
              builder: (context) => Scaffold(
                  body: TextButton(
                      onPressed: () => Navigator.of(context).push(
                          MaterialPageRoute<void>(
                              builder: (_) => RatingInvitation(telugu: te))),
                      child: const Text('Go'))))));
      await t.tap(find.text('Go'));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('rating_open_store')), findsOneWidget);
      if (te) {
        await t.tap(find.text('తర్వాత'));
      } else {
        await t.dragFrom(const Offset(170, 740), const Offset(0, -200));
      }
      await t.pumpAndSettle();
      expect(find.text('Go'), findsOneWidget);
    });
  }
}
