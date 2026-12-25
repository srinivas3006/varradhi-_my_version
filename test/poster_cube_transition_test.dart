import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/poster_cube_transition.dart';

Offset projected(Size size, double offset, Offset point) =>
    MatrixUtils.transformPoint(
        PosterCubeTransition.faceTransform(size, offset), point) +
    Offset(offset * size.width, 0);

Widget reader(PageController controller, List<int> changes,
        {bool reduced = false,
        TextDirection direction = TextDirection.ltr,
        int count = 3,
        VoidCallback? onBuild}) =>
    MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(disableAnimations: reduced),
        child: Directionality(
            textDirection: direction,
            child: Scaffold(
              body: Stack(children: [
                PageView.builder(
                  controller: controller,
                  itemCount: count,
                  onPageChanged: changes.add,
                  itemBuilder: (_, index) {
                    onBuild?.call();
                    return PosterCubeTransition(
                        controller: controller,
                        index: index,
                        child: ColoredBox(
                            color: [
                              Colors.orange,
                              Colors.blue,
                              Colors.green
                            ][index % 3],
                            child: Center(child: Text('Artwork $index'))));
                  },
                ),
                const Positioned(
                    right: 20,
                    bottom: 20,
                    child: Text('Fixed share', key: Key('chrome'))),
              ]),
            )),
      ),
    );

void main() {
  for (final size in [
    const Size(320, 640),
    const Size(390, 844),
    const Size(844, 390),
    const Size(1024, 1366)
  ]) {
    test('incoming face grows without flashing or exposing corners at $size',
        () {
      for (var step = 1; step < 100; step++) {
        final t = step / 100;
        for (final offset in [-t, t]) {
          final left = projected(size, offset, Offset.zero);
          final right = projected(size, offset, size.bottomRight(Offset.zero));
          expect(left.dx, closeTo(offset > 0 ? t * size.width : 0, 1e-6));
          expect(right.dx,
              closeTo(offset > 0 ? size.width : (1 - t) * size.width, 1e-6));
          expect(left.dy, lessThanOrEqualTo(1e-6));
          expect(right.dy, greaterThanOrEqualTo(size.height - 1e-6));
          final mid = projected(size, offset, size.center(Offset.zero));
          expect(mid.dx, inExclusiveRange(left.dx, right.dx));
        }
      }
    });
    test('faces share their entire edge in both directions at $size', () {
      for (final t in [.001, .1, .25, .5, .75, .9, .999]) {
        for (final y in [0.0, size.height / 2, size.height]) {
          final outgoing = projected(size, -t, Offset(size.width, y));
          final incoming = projected(size, 1 - t, Offset(0, y));
          expect((outgoing - incoming).distance, lessThan(.000001));
          final reverseOut = projected(size, t, Offset(0, y));
          final reverseIn = projected(size, t - 1, Offset(size.width, y));
          expect((reverseOut - reverseIn).distance, lessThan(.000001));
        }
      }
      expect(PosterCubeTransition.faceTransform(size, 0), Matrix4.identity());
    });
  }
  testWidgets(
      'finger progress rotates artwork, keeps chrome fixed and does not rebuild pages',
      (t) async {
    final controller = PageController();
    final changes = <int>[];
    var builds = 0;
    await t.pumpWidget(reader(controller, changes, onBuild: () => builds++));
    final rect = t.getRect(find.byKey(const Key('chrome')));
    final gesture = await t.startGesture(const Offset(650, 300));
    await gesture.moveBy(const Offset(-180, 0));
    await t.pump();
    final before = builds;
    final transforms = find.descendant(
        of: find.byType(PosterCubeTransition),
        matching: find.byType(Transform));
    expect(
        t
            .widgetList<Transform>(transforms)
            .any((w) => w.transform.entry(0, 2).abs() > .01),
        isTrue);
    await gesture.moveBy(const Offset(-30, 0));
    await t.pump();
    expect(builds, before);
    expect(changes, isEmpty);
    expect(t.getRect(find.byKey(const Key('chrome'))), rect);
    await gesture.up();
    await t.pumpAndSettle();
    await t.pumpWidget(const SizedBox());
    controller.dispose();
    expect(t.takeException(), isNull);
  });
  testWidgets(
      'partial drag snaps back; forward, reverse and interrupted settlement use native indices',
      (t) async {
    final controller = PageController();
    final changes = <int>[];
    await t.pumpWidget(reader(controller, changes));
    await t.timedDrag(find.byType(PageView), const Offset(-100, 0),
        const Duration(seconds: 1));
    await t.pumpAndSettle();
    expect(controller.page, 0);
    expect(changes, isEmpty);
    await t.fling(find.byType(PageView), const Offset(-550, 0), 1200);
    await t.pumpAndSettle();
    expect(controller.page, 1);
    expect(changes, [1]);
    await t.fling(find.byType(PageView), const Offset(550, 0), 1200);
    await t.pumpAndSettle();
    expect(controller.page, 0);
    expect(changes, [1, 0]);
    await t.fling(find.byType(PageView), const Offset(-500, 0), 1200);
    await t.pump(const Duration(milliseconds: 20));
    await t.drag(find.byType(PageView), const Offset(500, 0));
    await t.pumpAndSettle();
    expect(controller.page, inInclusiveRange(0, 2));
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox());
    controller.dispose();
  });
  testWidgets('reduced motion keeps flat paging and callbacks', (t) async {
    final controller = PageController();
    final changes = <int>[];
    await t.pumpWidget(reader(controller, changes, reduced: true));
    expect(
        find.descendant(
            of: find.byType(PosterCubeTransition),
            matching: find.byType(Transform)),
        findsNothing);
    await t.fling(find.byType(PageView), const Offset(-550, 0), 1200);
    await t.pumpAndSettle();
    expect(changes, [1]);
    await t.pumpWidget(const SizedBox());
    controller.dispose();
  });
  testWidgets('empty and single-page boundaries remain usable', (t) async {
    for (final count in [0, 1]) {
      final controller = PageController();
      final changes = <int>[];
      await t.pumpWidget(reader(controller, changes, count: count));
      await t.fling(find.byType(PageView), const Offset(-550, 0), 1200);
      await t.pumpAndSettle();
      expect(changes, isEmpty);
      expect(t.takeException(), isNull);
      await t.pumpWidget(const SizedBox());
      controller.dispose();
    }
  });
  testWidgets(
      'RTL paging reverses the faces and exposes only the active semantics',
      (t) async {
    final controller = PageController();
    final changes = <int>[];
    final semantics = t.ensureSemantics();
    await t
        .pumpWidget(reader(controller, changes, direction: TextDirection.rtl));
    await t.fling(find.byType(PageView), const Offset(550, 0), 1200);
    await t.pumpAndSettle();
    expect(controller.page, 1);
    expect(changes, [1]);
    expect(find.bySemanticsLabel('Artwork 1'), findsOneWidget);
    expect(find.bySemanticsLabel('Artwork 0'), findsNothing);
    await t.fling(find.byType(PageView), const Offset(-550, 0), 1200);
    await t.pumpAndSettle();
    expect(controller.page, 0);
    expect(changes, [1, 0]);
    await t.pumpWidget(const SizedBox());
    semantics.dispose();
    controller.dispose();
  });
}
