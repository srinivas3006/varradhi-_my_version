import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/widgets/ads/cube_ad_surface.dart';

List<Offset> clip(List<Offset> input, int axis, double edge, bool lower) {
  if (input.isEmpty) return input;
  double value(Offset p) => axis == 0 ? p.dx : p.dy;
  bool inside(Offset p) => lower ? value(p) >= edge : value(p) <= edge;
  final result = <Offset>[];
  var previous = input.last;
  for (final point in input) {
    if (inside(previous) != inside(point)) {
      final t = (edge - value(previous)) / (value(point) - value(previous));
      result.add(previous + (point - previous) * t);
    }
    if (inside(point)) result.add(point);
    previous = point;
  }
  return result;
}

double clippedArea(List<Offset> points, Size size) {
  var p = clip(points, 0, 0, true);
  p = clip(p, 0, size.width, false);
  p = clip(p, 1, 0, true);
  p = clip(p, 1, size.height, false);
  if (p.isEmpty) return 0;
  var total = 0.0;
  for (var i = 0; i < p.length; i++) {
    final a = p[i], b = p[(i + 1) % p.length];
    total += a.dx * b.dy - b.dx * a.dy;
  }
  return total.abs() / 2;
}

void main() {
  test('projected original artwork coverage excludes decorative edge pixels',
      () {
    final rows = <Map<String, dynamic>>[];
    for (final viewport in [const Size(393, 852), const Size(540, 1136)]) {
      final original =
          applyBoxFit(BoxFit.contain, const Size(1080, 2340), viewport)
              .destination;
      final rect = Alignment.center.inscribe(original, Offset.zero & viewport);
      final source = [
        rect.topLeft,
        rect.topRight,
        rect.bottomRight,
        rect.bottomLeft
      ];
      for (final degrees in [0, 30, 45, 60, 90, 180, 270, 360]) {
        final angle = degrees * math.pi / 180;
        var area = 0.0;
        for (final face in CubeAdSurface.billboardFaces(angle)) {
          final matrix =
              CubeAdSurface.billboardFaceTransform(viewport, angle, face);
          final projected = source
              .map((p) =>
                  MatrixUtils.transformPoint(
                      matrix, p - viewport.center(Offset.zero)) +
                  viewport.center(Offset.zero))
              .toList();
          area += clippedArea(projected, viewport);
        }
        final fraction = area / (viewport.width * viewport.height);
        expect(fraction, lessThanOrEqualTo(1.000001));
        expect(fraction, greaterThan(.5));
        if (degrees % 90 == 0) expect(fraction, greaterThan(.90));
        rows.add({
          'viewport': [viewport.width, viewport.height],
          'angle_degrees': degrees,
          'original_artwork_coverage': fraction,
          'decorative_or_uncovered_fraction': 1 - fraction,
          'method':
              'Contain-fit source rectangle projected through production face matrices, clipped to viewport. Connected face interiors do not overlap.',
          'evidence_class': viewport.width == 540
              ? 'Geometry estimate using inspected Android viewport bounds, not GPU pixel classification'
              : 'Production-matrix geometry, paired with actual widget angle captures'
        });
      }
    }
    File('build/reports/ads-continuous-reliability-20261130/angle-artwork-coverage.json')
        .writeAsStringSync(jsonEncode(rows));
  });
}
