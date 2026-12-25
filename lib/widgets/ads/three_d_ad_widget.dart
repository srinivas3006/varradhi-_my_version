import 'ad_presentation.dart';
import 'cube_ad_surface.dart';
import 'four_face_ad_surface.dart';
import 'ad_badge.dart';

import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';

/// Single-creative connected cube with four faces and one exposure owner.
class ThreeDAdWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;

  const ThreeDAdWidget({
    super.key,
    required this.ad,
    this.placementZone = 'feed',
    this.exposureKey,
  });

  @override
  State<ThreeDAdWidget> createState() => _ThreeDAdWidgetState();
}

class _ThreeDAdWidgetState extends State<ThreeDAdWidget> {
  bool _failed = false;
  @override
  void didUpdateWidget(ThreeDAdWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.exposureId != widget.ad.exposureId) _failed = false;
  }

  Future<void> _handleTap() async {
    await AdManager.instance
        .openAd(widget.ad, placementZone: widget.placementZone);
  }

  @override
  Widget build(BuildContext context) {
    if (_failed) return const SizedBox.shrink();
    return AdViewabilityDetector(
      ad: widget.ad,
      placementZone: widget.placementZone,
      exposureKey: widget.exposureKey,
      child: AdSurface(
        radius: 20,
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Padding(
              padding: EdgeInsets.all(8), child: AdBadge(label: 'Sponsored')),
          if (widget.ad.isFourFace)
            FourFaceAdSurface(
                ad: widget.ad,
                onFailed: () {
                  if (mounted) setState(() => _failed = true);
                },
                onTap: widget.ad.hasDestination ? _handleTap : null)
          else
            CubeAdSurface(
                imageUrl: widget.ad.imageUrl,
                onTap: widget.ad.hasDestination ? _handleTap : null),
        ]),
      ),
    );
  }
}
