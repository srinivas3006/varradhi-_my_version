import 'dart:math' as math;

import 'package:flutter/material.dart';

/// A presentation wrapper for a full-width horizontal PageView child.
///
/// PageView owns the drag and the shared edge. The outer edges stay flush
/// with the viewport while the shared edge projects toward the reader.
class PosterCubeTransition extends StatelessWidget {
  const PosterCubeTransition({
    super.key,
    required this.controller,
    required this.index,
    required this.child,
  });

  final PageController controller;
  final int index;
  final Widget child;

  /// Includes compensation for the page's native viewport translation.
  /// The caller's PageController must use viewportFraction == 1.
  @visibleForTesting
  static Matrix4 faceTransform(Size size, double offset) {
    if (offset == 0) return Matrix4.identity();
    final t = offset.abs();
    final outer = offset < 0 ? 0.0 : size.width;
    final middle = size.height / 2;
    // Both pages have the same depth at the seam since t and 1-t give
    // the same product. Keep the outer edge at depth zero (scale 1).
    final depth = .6 * t * (1 - t);
    // Perspective divides by 1-depth at the hinge. Compensate before
    // division so the projected width is exactly (1-t) * viewport width.
    // A raw cosine projection can cross zero early and mirror the next page.
    final face = Matrix4.rotationY(offset * math.pi / 2)
      ..setEntry(0, 0, (1 - t) * (1 - depth))
      ..setEntry(3, 0, offset.sign * depth / size.width);
    return Matrix4.identity()
      ..translateByDouble(-offset * size.width, 0, 0, 1)
      ..translateByDouble(outer, middle, 0, 1)
      ..multiply(face)
      ..translateByDouble(-outer, -middle, 0, 1);
  }

  @override
  Widget build(BuildContext context) {
    assert(controller.viewportFraction == 1);
    // Keep the exact existing flat slide when motion reduction is requested.
    if (MediaQuery.disableAnimationsOf(context) ||
        MediaQuery.accessibleNavigationOf(context)) {
      return child;
    }
    final direction = Directionality.of(context) == TextDirection.rtl ? -1 : 1;
    return LayoutBuilder(builder: (context, constraints) {
      final size = constraints.biggest;
      if (!size.isFinite || size.isEmpty) return child;
      return AnimatedBuilder(
        animation: controller,
        child: child,
        builder: (context, artwork) {
          final page =
              controller.hasClients && controller.position.hasContentDimensions
                  ? controller.page ?? controller.initialPage.toDouble()
                  : controller.initialPage.toDouble();
          final delta = index - page;
          final offset = (delta * direction).clamp(-1.0, 1.0);
          // No mirrored back faces or content beyond the two visible faces.
          final shade = math.sin(offset.abs() * math.pi / 2) * .16;
          return Offstage(
            offstage: delta.abs() >= 1,
            child: ExcludeSemantics(
              excluding: index != page.round(),
              child: IgnorePointer(
                // Keep image interaction on a settled face; PageView itself
                // still receives every drag and interruption as before.
                ignoring: delta.abs() > .001,
                child: Transform(
                  transform: faceTransform(size, offset),
                  child: Stack(fit: StackFit.expand, children: [
                    artwork!,
                    if (shade > .0001)
                      Positioned.fill(
                        child: IgnorePointer(
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              gradient: LinearGradient(
                                begin: offset < 0
                                    ? Alignment.centerLeft
                                    : Alignment.centerRight,
                                end: offset < 0
                                    ? Alignment.centerRight
                                    : Alignment.centerLeft,
                                colors: [
                                  Colors.black.withValues(alpha: shade * .25),
                                  Colors.black.withValues(alpha: shade),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                  ]),
                ),
              ),
            ),
          );
        },
      );
    });
  }
}
