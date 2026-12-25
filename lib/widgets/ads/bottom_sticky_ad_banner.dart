import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_presentation.dart';
import 'ad_viewability_detector.dart';

/// Compact content-host slot. It never creates a route or a viewport.
class BottomStickyAdBanner extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final VoidCallback? onDismiss;
  final String? exposureKey;
  const BottomStickyAdBanner(
      {super.key,
      required this.ad,
      this.placementZone = 'bottom_sticky',
      this.onDismiss,
      this.exposureKey});
  @override
  State<BottomStickyAdBanner> createState() => _BottomStickyAdBannerState();
}

class _BottomStickyAdBannerState extends State<BottomStickyAdBanner> {
  bool _dismissed = false;
  void _dismiss() {
    if (_dismissed) return;
    setState(() => _dismissed = true);
    AdManager.instance
        .recordDismiss(widget.ad, placementZone: widget.placementZone);
    widget.onDismiss?.call();
  }

  @override
  Widget build(BuildContext context) {
    if (_dismissed) return const SizedBox.shrink();
    return AdViewabilityDetector(
      ad: widget.ad,
      placementZone: widget.placementZone,
      exposureKey: widget.exposureKey,
      child: Material(
        color: const Color(0xff18252c),
        shape: Border(top: BorderSide(color: Theme.of(context).dividerColor)),
        child: LayoutBuilder(
            builder: (context, constraints) => SizedBox(
                  key: const Key('sticky-ad-bounds'),
                  width: double.infinity,
                  child: Stack(children: [
                    InkWell(
                      onTap: widget.ad.hasDestination
                          ? () => AdManager.instance.openAd(widget.ad,
                              placementZone: widget.placementZone)
                          : null,
                      child: AdArtwork(
                          imageUrl: widget.ad.imageUrl,
                          ratio: 5,
                          closeOnRight: true,
                          minimumLayoutRatio: 3),
                    ),
                    Positioned(
                        top: 0,
                        right: 0,
                        child: IconButton(
                          onPressed: _dismiss,
                          constraints: const BoxConstraints.tightFor(
                              width: 48, height: 48),
                          tooltip: MaterialLocalizations.of(context)
                              .closeButtonTooltip,
                          padding: const EdgeInsets.all(6),
                          alignment: Alignment.topRight,
                          icon: const Icon(Icons.close_rounded,
                              size: 16, color: Colors.white),
                        )),
                  ]),
                )),
      ),
    );
  }
}
