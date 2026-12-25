import 'dart:async';
import 'package:flutter/material.dart';
import '../../core/ads/ad_exposure_tracker.dart';
import '../../models/ad_banner.dart';
import '../../state/app_state.dart';

/// Page validity only. Rendering/telemetry remains owned by the existing inner
/// detector. Never advances an inactive prefetched page.
class AdOfferGate extends StatefulWidget {
  const AdOfferGate(
      {super.key,
      required this.ad,
      required this.active,
      required this.onUnavailable,
      required this.child});
  final AdBanner ad;
  final bool active;
  final VoidCallback onUnavailable;
  final Widget child;
  @override
  State<AdOfferGate> createState() => _AdOfferGateState();
}

class _AdOfferGateState extends State<AdOfferGate> {
  Timer? _expiry;
  bool _notified = false;
  @override
  void initState() {
    super.initState();
    AppState.instance.addListener(_changed);
    AdExposureTracker.instance.addListener(_changed);
    _schedule();
  }

  void _schedule() {
    _expiry?.cancel();
    final until =
        widget.ad.exposureExpiresAt?.subtract(const Duration(seconds: 5));
    if (until != null) {
      _expiry = Timer(until.difference(DateTime.now()), _changed);
    }
  }

  void _changed() {
    if (mounted) setState(() {});
  }

  @override
  void didUpdateWidget(AdOfferGate old) {
    super.didUpdateWidget(old);
    if (old.ad.exposureId != widget.ad.exposureId) {
      _notified = false;
      _schedule();
    }
  }

  @override
  void dispose() {
    _expiry?.cancel();
    AppState.instance.removeListener(_changed);
    AdExposureTracker.instance.removeListener(_changed);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!AdExposureTracker.instance.valid(widget.ad)) {
      if (widget.active &&
          !_notified &&
          (ModalRoute.of(context)?.isCurrent ?? true)) {
        _notified = true;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted && widget.active) widget.onUnavailable();
        });
      }
      return const SizedBox.shrink();
    }
    return widget.child;
  }
}
