import 'dart:async';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/widgets/arc_flex.dart';
import 'package:vaaradhi/core/widgets/flip_page_view.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('only use a texture orientation verified by the renderer', () async {
    expect(await ArcFlex.selectReverseInput((flip) async => !flip), isFalse);
    expect(await ArcFlex.selectReverseInput((flip) async => flip), isTrue);
    expect(await ArcFlex.selectReverseInput((_) async => false), isNull);
    expect(await ArcFlex.selectReverseInput((_) async => null), isNull);
  });

  test('both leaves stay upright for normal and inverted texture inputs',
      () async {
    final program = await ui.FragmentProgram.fromAsset(ArcFlex.asset);
    const bounds = Rect.fromLTWH(0, 0, 64, 128);
    for (final inverted in [false, true]) {
      final source = ui.PictureRecorder();
      Canvas(source)
        ..drawRect(bounds, Paint()..color = const Color(0xff0000ff))
        ..drawRect(Rect.fromLTWH(0, inverted ? 64 : 0, 64, 64),
            Paint()..color = const Color(0xffff0000));
      final original = source.endRecording();
      final texture = await original.toImage(64, 128);
      original.dispose();
      final shader = program.fragmentShader()
        ..setFloat(0, 64)
        ..setFloat(1, 128)
        ..setImageSampler(0, texture);
      addTearDown(() {
        shader.dispose();
        texture.dispose();
      });
      for (final incoming in [false, true]) {
        ArcFlex.project(shader, incoming ? .75 : .25,
            incoming: incoming, reverseInput: inverted);
        final recorder = ui.PictureRecorder();
        Canvas(recorder).drawRect(bounds, Paint()..shader = shader);
        final picture = recorder.endRecording();
        final image = await picture.toImage(64, 128);
        final pixels = (await image.toByteData())!;
        image.dispose();
        picture.dispose();
        expect(pixels.getUint8((32 * 64 + 32) * 4), greaterThan(128));
        expect(pixels.getUint8((96 * 64 + 32) * 4 + 2), greaterThan(128));
      }
    }
  });

  if (const bool.fromEnvironment('CHECK_ARC_TEST_BUILD')) {
    test('device acceptance build enables Spotlight Arc Flex', () {
      expect(ArcFlex.enabled, isTrue);
    });
  }

  test('slow folding frames trigger fallback, unrelated frames do not', () {
    final budget = ArcBudget();
    for (var i = 0; i < 30; i++) {
      budget.record(99999, 100000, 100000);
      budget.sample(i);
      budget.sample(i);
      budget.record(i, 9000, 10000);
    }
    expect(budget.simplified, isFalse);
    for (var i = 0; i < 30; i++) {
      budget.sample(i);
      budget.record(i, 20000, 4000);
    }
    expect(budget.simplified, isTrue);
    budget.reset();
    expect(budget.simplified, isFalse);
    for (var i = 0; i < 30; i++) {
      budget.sample(i);
      if (i < 15) budget.record(i, 30000, 4000);
    }
    budget.reset();
    for (var i = 15; i < 30; i++) {
      budget.record(i, 30000, 4000);
    }
    for (var i = 30; i < 60; i++) {
      budget.sample(i);
      budget.record(i, 8000, 4000);
    }
    expect(budget.simplified, isFalse);
  });

  testWidgets(
      'shader-free swipes still fold across many pages and keep the top edge anchored',
      (tester) async {
    final controller = PageController();
    addTearDown(controller.dispose);
    await tester.pumpWidget(MaterialApp(
        home: FlipPageView(
      controller: controller,
      arcFlex: true,
      itemCount: 40,
      itemBuilder: (_, i) =>
          ColoredBox(key: ValueKey('page-$i'), color: Colors.primaries[i % 10]),
    )));
    await tester.pump();
    tester.binding.handleMemoryPressure();
    await tester.pump();
    for (final i in [0, 1, 5, 18, 30, 29, 3]) {
      controller.jumpToPage(i);
      await tester.pump();
      controller.jumpTo((i + .48) * controller.position.viewportDimension);
      await tester.pump();
      final clip = find.byWidgetPredicate(
          (w) => w is ClipPath && w.clipper is ArcFoldClipper);
      expect(clip, findsOneWidget);
      final path =
          tester.widget<ClipPath>(clip).clipper!.getClip(tester.getSize(clip));
      expect(path.contains(const Offset(10, 310)), isTrue);
      expect(path.contains(const Offset(400, 310)), isFalse);
      expect(tester.getTopLeft(find.byKey(ValueKey('page-$i'))).dy,
          closeTo(0, .01));
    }
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('quality recovers in the same session only after the drag ends',
      (tester) async {
    final controller = PageController();
    addTearDown(controller.dispose);
    final program = await tester
        .runAsync(() => ui.FragmentProgram.fromAsset(ArcFlex.asset));
    final ready = Future.value(program);
    ui.FragmentProgram? active;
    await tester.pumpWidget(MaterialApp(
        home: ArcHost(
      controller: controller,
      program: ready,
      builder: (value, _, budget) {
        active = value;
        return PageView.builder(
          controller: controller,
          scrollDirection: Axis.vertical,
          itemCount: 4,
          itemBuilder: (_, i) => Text('news $i'),
        );
      },
    )));
    await tester.pump();
    expect(active, isNotNull);
    tester.binding.handleMemoryPressure();
    await tester.pump();
    expect(active, isNull);
    final drag = await tester.startGesture(const Offset(300, 510));
    await drag.moveBy(const Offset(0, -40));
    await drag.moveBy(const Offset(0, -340));
    await tester.pump(const Duration(seconds: 16));
    expect(active, isNull);
    await drag.up();
    await tester.pumpAndSettle();
    expect(active, same(program));
    expect(controller.page, 1);
  });

  testWidgets(
      'returning from another app recovers the fold after a memory trim',
      (tester) async {
    final binding = tester.binding;
    binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final controller = PageController(initialPage: 2);
    addTearDown(controller.dispose);
    final loaded = Completer<ui.FragmentProgram?>();
    final program = await tester
        .runAsync(() => ui.FragmentProgram.fromAsset(ArcFlex.asset));
    expect(program, isNotNull);
    ui.FragmentProgram? selected;
    Widget reader(bool reduced) => MediaQuery(
          data: MediaQueryData(disableAnimations: reduced),
          child: Directionality(
              textDirection: TextDirection.ltr,
              child: ArcHost(
                controller: controller,
                program: loaded.future,
                builder: (active, _, budget) {
                  selected = active;
                  return PageView.builder(
                      controller: controller,
                      itemCount: 5,
                      itemBuilder: (_, i) => Text('story $i'));
                },
              )),
        );
    await tester.pumpWidget(reader(false));
    for (var cycle = 0; cycle < 3; cycle++) {
      binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      binding.handleMemoryPressure();
      if (cycle == 0) loaded.complete(program);
      await tester.idle();
      binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(selected, same(program));
      expect(controller.page, 2);
      binding.handleMemoryPressure();
      await tester.pump();
      expect(selected, isNull);
    }
    await tester.pumpWidget(reader(true));
    binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(selected, isNull);
    await tester.pumpWidget(reader(false));
    expect(selected, same(program));
  });

  testWidgets(
      'interrupted swipe, reverse and rapid repeat keep one settled page',
      (tester) async {
    final controller = PageController();
    addTearDown(controller.dispose);
    final commits = <int>[0];
    Widget reader(bool reduced) => MaterialApp(
            home: MediaQuery(
          data: MediaQueryData(disableAnimations: reduced),
          child: FlipPageView(
            arcFlex: true,
            controller: controller,
            itemCount: 5,
            itemBuilder: (_, i) => ColoredBox(color: Colors.primaries[i]),
            onPageChanged: (i) {
              if (commits.last != i) commits.add(i);
            },
          ),
        ));
    await tester.pumpWidget(reader(false));
    await tester.pump();
    await tester.fling(find.byType(PageView), const Offset(0, -360), 1100);
    await tester.pump(const Duration(milliseconds: 40));
    expect(commits, [0]);
    await tester.fling(find.byType(PageView), const Offset(0, 360), 1300);
    await tester.pumpAndSettle();
    expect(commits, [0]);
    for (var i = 0; i < 3; i++) {
      await tester.fling(find.byType(PageView), const Offset(0, -330), 1500);
      await tester.pumpAndSettle();
    }
    expect(commits, [0, 1, 2, 3]);
    await tester.pumpWidget(reader(true));
    await tester.pump();
    expect(tester.widget<PageView>(find.byType(PageView)).physics,
        isA<ClampingScrollPhysics>());
    await tester.drag(find.byType(PageView), const Offset(0, 400));
    await tester.pump();
    expect(
        tester
            .widgetList<ImageFiltered>(find.byType(ImageFiltered))
            .any((filter) => filter.enabled),
        isFalse);
    await tester.pumpAndSettle();
    expect(commits.last, 2);
  });

  test(
      'the upper turn remains visible after release and velocity matches travel',
      () {
    for (final velocity in [0.0, 1200.0, 5000.0]) {
      final s = ArcSettle(400, 800, velocity, 800);
      expect(s.x(.10), inExclusiveRange(450, 700));
      for (final t in [.04, .1, .2, .3]) {
        final derivative = (s.x(t + .00001) - s.x(t - .00001)) / .00002;
        expect(s.dx(t), closeTo(derivative, .01));
      }
    }
  });

  test('velocity controls duration without overshooting either destination',
      () {
    for (final speed in [0.0, 400.0, 5000.0]) {
      for (final target in [0.0, 800.0]) {
        final s = ArcSettle(320, target, speed, 800);
        expect(s.duration, inInclusiveRange(0.35, 0.45));
        var previous = s.x(0);
        for (var i = 1; i <= 50; i++) {
          final current = s.x(i / 100);
          expect(
              (current - previous) * (target - 320), greaterThanOrEqualTo(0));
          previous = current;
        }
        expect(previous, target);
        expect(s.dx(.5), 0);
      }
    }
  });

  test('the GPU program covers every pixel, bends at the midpoint and reverses',
      () async {
    final program = await ui.FragmentProgram.fromAsset(ArcFlex.asset);
    const width = 100, height = 200;
    const bounds = Rect.fromLTWH(0, 0, 100, 200);
    Future<ui.Image> solid(Color color) async {
      final r = ui.PictureRecorder();
      final canvas = Canvas(r)..drawRect(bounds, Paint()..color = color);
      if (color == Colors.blue) {
        // A registration mark on the leaf detects perspective across its
        // width. A vertical stretch alone would leave it at x=90.
        canvas.drawRect(
            const Rect.fromLTWH(89, 0, 3, 90), Paint()..color = Colors.green);
      }
      final picture = r.endRecording();
      final result = await picture.toImage(width, height);
      picture.dispose();
      return result;
    }

    final pages = [await solid(Colors.red), await solid(Colors.blue)];
    final shaders = List.generate(
        2,
        (i) => program.fragmentShader()
          ..setFloat(0, width.toDouble())
          ..setFloat(1, height.toDouble())
          ..setImageSampler(0, pages[i]));
    addTearDown(() {
      for (final shader in shaders) {
        shader.dispose();
      }
      for (final page in pages) {
        page.dispose();
      }
    });
    // Headless software rendering and readback, not device frame timing.
    if (const bool.fromEnvironment('ARC_BENCHMARK')) {
      final times = <int>[];
      for (var i = 0; i < 35; i++) {
        final watch = Stopwatch()..start();
        final r = ui.PictureRecorder();
        final c = Canvas(r);
        for (final shader in shaders) {
          shader
            ..setFloat(0, 360)
            ..setFloat(1, 800);
          ArcFlex.project(shader, (i + 1) / 36,
              incoming: shader == shaders.last);
          c.drawRect(
              const Rect.fromLTWH(0, 0, 360, 800), Paint()..shader = shader);
        }
        final picture = r.endRecording();
        final image = await picture.toImage(360, 800);
        await image.toByteData();
        image.dispose();
        picture.dispose();
        if (i >= 5) times.add(watch.elapsedMicroseconds);
      }
      times.sort();
      debugPrint(
          'Arc headless 360x800 30 samples including readback, microseconds p50=${times[14]} p95=${times[28]}');
      for (final shader in shaders) {
        shader
          ..setFloat(0, width.toDouble())
          ..setFloat(1, height.toDouble());
      }
    }
    final samples = <double, List<int>>{};
    for (final t in [
      0.0,
      .12,
      .32,
      .48,
      .51,
      .74,
      .76,
      .99,
      1.0,
      .76,
      .74,
      .48,
      .12,
      0.0
    ]) {
      final r = ui.PictureRecorder();
      final c = Canvas(r);
      for (final shader in shaders) {
        ArcFlex.project(shader, t, incoming: shader == shaders.last);
        c.drawRect(bounds, Paint()..shader = shader);
      }
      final picture = r.endRecording();
      final image = await picture.toImage(width, height);
      final bytes = (await image.toByteData())!.buffer.asUint8List();
      image.dispose();
      picture.dispose();
      int red(int x, int y) => bytes[4 * (y * width + x)];
      if (t == .48) {
        expect(red(50, 103), greaterThan(120));
        expect(red(1, 103), lessThan(100));
      }
      if (t == .74) {
        // The free edge has straightened across the full width. Its
        // shadow lies on the old page, and the lower page stays still.
        for (final x in [1, 50, 98]) {
          expect(red(x, 28), greaterThan(110));
          expect(red(x, 30), lessThan(100));
        }
        expect(red(50, 27), lessThan(red(50, 4) - 40));
        int blue(int x, int y) => bytes[4 * (y * width + x) + 2];
        expect(blue(93, 36), lessThan(120));
        expect(blue(90, 36), greaterThan(160));
        expect(blue(50, 155), Colors.blue.toARGB32() & 0xff);
      }
      if (t == 0) expect(red(50, 199), greaterThan(150));
      if (t == 1) expect(red(50, 0), lessThan(100));
      for (var i = 3; i < bytes.length; i += 4) {
        if (bytes[i] != 255) fail('gap at $i, progress $t');
      }
      if (samples.containsKey(t)) expect(bytes, equals(samples[t]));
      samples[t] = bytes;
    }
  });
}
