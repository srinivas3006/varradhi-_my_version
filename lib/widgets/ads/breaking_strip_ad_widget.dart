import 'ad_presentation.dart';
import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_viewability_detector.dart';

/// Top ticker / breaking strip ad widget (Height: 36-48dp)
/// Renders a sleek, compact headline strip with optional thumbnail and destination link.
class BreakingStripAdWidget extends StatefulWidget {
  final AdBanner ad;
  final String placementZone;
  final String? exposureKey;

  const BreakingStripAdWidget({
    super.key,
    required this.ad,
    this.placementZone = 'strip',
    this.exposureKey,
  });

  @override
  State<BreakingStripAdWidget> createState() => _BreakingStripAdWidgetState();
}

class _BreakingStripAdWidgetState extends State<BreakingStripAdWidget> {
  bool _hasError = false;

  @override
  void didUpdateWidget(covariant BreakingStripAdWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.ad.offerKey != widget.ad.offerKey ||
        oldWidget.ad.imageUrl != widget.ad.imageUrl) {
      _hasError = false;
    }
  }

  /// An ad with nowhere to go must not ripple under the finger: a strip that
  /// responds to a tap and then does nothing reads as a broken app. It also
  /// must not report a click it cannot deliver.
  bool get _isClickable => widget.ad.hasDestination;

  Future<void> _handleTap() async {
    await AdManager.instance
        .openAd(widget.ad, placementZone: widget.placementZone);
  }

  @override
  Widget build(BuildContext context) {
    // A creative that failed to load leaves nothing to advertise, so give the
    // space back to the feed rather than holding a blank bar above it.
    if (_hasError) return const SizedBox.shrink();

    return AdViewabilityDetector(
      ad: widget.ad,
      placementZone: widget.placementZone,
      exposureKey: widget.exposureKey,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: _isClickable ? _handleTap : null,
          child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 48),
              child: AdArtwork(
                imageUrl: widget.ad.imageUrl,
                ratio: 8,
                closeOnRight: widget.placementZone == 'home_top',
                onError: () {
                  if (mounted) setState(() => _hasError = true);
                },
              )),
        ),
      ),
    );
  }
}
