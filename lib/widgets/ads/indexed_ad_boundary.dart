import 'package:flutter/material.dart';
import 'package:visibility_detector/visibility_detector.dart';
import '../../core/ads/ad_opportunity.dart';
import '../../core/ads/ad_request_context.dart';
import 'unified_ad_widget.dart';

/// A genuine visible parent-card boundary, not every lazily prebuilt list row.
/// The parent owns the shared controller, generation and network backpressure.
class IndexedAdBoundary extends StatefulWidget {
  const IndexedAdBoundary(
      {super.key,
      required this.controller,
      required this.index,
      required this.total,
      required this.child,
      this.requestEnabled = true,
      this.language,
      this.category});
  final AdOpportunity controller;
  final int index, total;
  final String? language, category;
  final Widget child;
  final bool requestEnabled;
  @override
  State<IndexedAdBoundary> createState() => _IndexedAdBoundaryState();
}

class _IndexedAdBoundaryState extends State<IndexedAdBoundary>
    with WidgetsBindingObserver {
  final _visibility = UniqueKey();
  bool _visible = false;
  String? _context;
  int? _generation;
  bool _probeScheduled = false;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _generation = widget.controller.generation;
    widget.controller.addListener(_changed);
  }

  void _changed() {
    if (!mounted) return;
    if (_generation != widget.controller.generation) {
      _generation = widget.controller.generation;
      _scheduleProbe();
    }
    setState(() {});
  }

  void _scheduleProbe() {
    if (_probeScheduled) return;
    _probeScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _probeScheduled = false;
      if (mounted) _probe();
    });
  }

  void _probe({bool revisit = false}) {
    final controller = widget.controller;
    final index = widget.index;
    controller.probeVisible(index, widget.total,
        language: widget.language,
        category: widget.category,
        revisit: revisit,
        stillVisible: () =>
            mounted &&
            _visible &&
            widget.requestEnabled &&
            widget.index == index &&
            widget.controller == controller &&
            (ModalRoute.of(context)?.isCurrent ?? true));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _probe(revisit: true);
  }

  @override
  void didUpdateWidget(IndexedAdBoundary old) {
    super.didUpdateWidget(old);
    if (old.controller != widget.controller) {
      old.controller.removeListener(_changed);
      widget.controller.addListener(_changed);
      _generation = widget.controller.generation;
    }
    if (old.controller != widget.controller ||
        old.index != widget.index ||
        old.total != widget.total ||
        old.language != widget.language ||
        old.category != widget.category ||
        old.requestEnabled != widget.requestEnabled) {
      _scheduleProbe();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.controller.removeListener(_changed);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final current = AdRequestContext.key;
    if (_context != current) {
      _context = current;
      _scheduleProbe();
    }
    final ad = widget.controller.offers[widget.index];
    return Column(mainAxisSize: MainAxisSize.min, children: [
      widget.child,
      VisibilityDetector(
          key: _visibility,
          onVisibilityChanged: (info) {
            final visible = info.visibleFraction > 0;
            if (visible && !_visible) {
              _visible = true;
              _probe(revisit: true);
            }
            _visible = visible;
          },
          child: const SizedBox(height: 1, width: double.infinity)),
      if (ad != null && ad.isFresh())
        UnifiedAdWidget(
            key: ValueKey(ad.exposureId),
            ad: ad,
            placementZone: widget.controller.host.zone,
            exposureKey: ad.exposureId),
    ]);
  }
}
