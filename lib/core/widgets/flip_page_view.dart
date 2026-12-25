import 'dart:ui' as ui;
import 'arc_flex.dart';
import 'package:flutter/material.dart';

/// A vertical story reader with a "cover" transition: the next card slides
/// up over the current one, which drifts upward slowly and dims beneath it.
///
/// The previous version held the incoming card back (a reveal lag) while the
/// outgoing one lifted extra, which opened a strip of bare background between
/// them mid-swipe. Here the cards always overlap — the outgoing card moves
/// slower than the page, the incoming one tracks the finger exactly — so
/// something is painted on every pixel for the whole gesture.
///
/// PageView paints later pages on top, which is exactly the order a cover
/// needs: the incoming card is always above the one it is covering. The same
/// maths runs in reverse when swiping back down.
class FlipPageView extends StatelessWidget {
  const FlipPageView({
    super.key,
    required this.controller,
    required this.itemCount,
    required this.itemBuilder,
    this.onPageChanged,
    this.allowImplicitScrolling = true,
    this.arcFlex = false,
  });

  final bool arcFlex;
  final PageController controller;
  final int itemCount;
  final IndexedWidgetBuilder itemBuilder;
  final ValueChanged<int>? onPageChanged;

  /// Builds the neighbouring card ahead of the swipe so its image is already
  /// decoding by the time it is revealed.
  final bool allowImplicitScrolling;

  /// Share of the pager's movement cancelled for the outgoing card. At 0.7 it
  /// travels 30% of the distance, which reads as it staying put underneath
  /// while still feeling attached to the gesture.
  static const double _parallax = 0.7;

  /// Peak darkness over the outgoing card, reached as it is fully covered.
  static const double _maxScrim = 0.5;

  /// Darkness of the shadow cast above the incoming card's top edge.
  static const double _maxShadow = 0.22;

  /// Height of that shadow.
  static const double _shadowHeight = 24;

  @override
  Widget build(BuildContext context) {
    if (!arcFlex) return _pages(null, false);

    // Candidates drive only the visual layers. Nested galleries and poll
    // scrolls cannot commit a vertical story. The owner deduplicates against
    // its current index, including restoration and cancelled drags.
    return NotificationListener<ScrollEndNotification>(
      onNotification: (event) {
        final metrics = event.metrics;
        if (event.depth == 0 &&
            metrics is PageMetrics &&
            metrics.axis == Axis.vertical &&
            metrics.viewportDimension > 0) {
          final page = metrics.page;
          if (page != null &&
              (page - page.round()).abs() < .00001 &&
              page.round() >= 0 &&
              page.round() < itemCount) {
            onPageChanged?.call(page.round());
          }
        }
        return false;
      },
      child: ArcHost(
          controller: controller, program: ArcFlex.program, builder: _pages),
    );
  }

  Widget _pages(ui.FragmentProgram? program, bool reduced,
      [ArcBudget? budget]) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final pageHeight = constraints.maxHeight;

        return PageView.builder(
          controller: controller,
          scrollDirection: Axis.vertical,
          itemCount: itemCount,
          onPageChanged: arcFlex ? null : onPageChanged,
          allowImplicitScrolling: allowImplicitScrolling,
          // Clamping removes the Android overscroll glow, which reads as jank.
          pageSnapping: !arcFlex || reduced,
          physics: !arcFlex || reduced
              ? const ClampingScrollPhysics()
              : const ArcPhysics(parent: ClampingScrollPhysics()),
          itemBuilder: (context, index) {
            final child = itemBuilder(context, index);

            return AnimatedBuilder(
              animation: controller,
              builder: (context, _) {
                double page;
                try {
                  // `page` is only valid once the view has laid out and a
                  // scroll position is attached; before the first frame it
                  // throws rather than returning null.
                  page = controller.page ?? controller.initialPage.toDouble();
                } catch (_) {
                  page = index.toDouble();
                }

                final distance = index - page;
                final delta =
                    distance.abs() < 1e-8 ? 0.0 : distance.clamp(-1.0, 1.0);

                // One shape for every phase — settled, covered, sliding in —
                // only the numbers change. When the wrapper differed between
                // them, Flutter rebuilt the card from scratch as the swipe
                // settled: a playing video ad started again from zero.
                // At rest the offset, scrim and shadow are all zero, and a
                // zero translation paints without a layer, so a settled card
                // is still pixel-exact.
                final surface = arcFlex
                    ? ArcSurface(
                        program: program,
                        reduced: reduced,
                        budget: budget!,
                        delta: delta,
                        child: child)
                    : child;
                if (arcFlex) {
                  // Both fold renderers share viewport coordinates. Only
                  // reduced motion keeps the pager's native translation.
                  return _frame(surface,
                      offsetY: !reduced && delta.abs() < 1
                          ? -delta * pageHeight
                          : 0);
                }
                if (delta < 0) {
                  return _frame(surface,
                      offsetY: parallaxAt(-delta, pageHeight),
                      scrim: scrimAt(-delta));
                }
                return _frame(surface, shadow: shadowAt(delta));
              },
            );
          },
        );
      },
    );
  }

  /// A card in the pager. The card being covered ([offsetY], [scrim]) is
  /// pushed back down against the pager so it only drifts up slowly, and
  /// dimmed so it reads as sinking under the new one. The card sliding in on
  /// top tracks the finger exactly — no lag, no scale — and casts a soft
  /// [shadow] onto the card it is covering.
  Widget _frame(
    Widget child, {
    double offsetY = 0,
    double scrim = 0,
    double shadow = 0,
  }) {
    return Transform.translate(
      offset: Offset(0, offsetY),
      child: Stack(
        fit: StackFit.passthrough,
        clipBehavior: Clip.none,
        children: [
          child,
          // Ignore pointers: the scrim and shadow are decoration and must
          // never eat a tap meant for the story underneath.
          IgnorePointer(
            child: ColoredBox(
              color: Colors.black.withValues(alpha: scrim),
            ),
          ),
          Positioned(
            top: -_shadowHeight,
            left: 0,
            right: 0,
            height: _shadowHeight,
            child: IgnorePointer(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.bottomCenter,
                    end: Alignment.topCenter,
                    colors: [
                      Colors.black.withValues(alpha: shadow),
                      Colors.transparent,
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Downward offset applied to the outgoing card at a given progress.
  @visibleForTesting
  static double parallaxAt(double progress, double pageHeight) =>
      progress.clamp(0.0, 1.0) * pageHeight * _parallax;

  /// Scrim opacity over the outgoing card.
  @visibleForTesting
  static double scrimAt(double progress) =>
      progress.clamp(0.0, 1.0) * _maxScrim;

  /// Shadow opacity above the incoming card. Full while it travels, fading
  /// over the last stretch so it is gone by the time the card lands.
  @visibleForTesting
  static double shadowAt(double delta) =>
      (delta.clamp(0.0, 1.0) * 6).clamp(0.0, 1.0) * _maxShadow;
}
