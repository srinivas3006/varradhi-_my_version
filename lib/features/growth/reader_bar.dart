import 'dart:async';
import 'package:flutter/material.dart';
import '../../core/ads/ad_presentation_ownership.dart';
import '../../screens/ugc_phone_verify_screen.dart';
import '../../state/app_state.dart';
import 'referral.dart';

/// Mounted only for a successful UGC detail response. The article route
/// owns the clock until a new route, modal or app state takes it away.
class ReaderBar extends StatefulWidget {
  const ReaderBar(
      {super.key, required this.story, required this.child, this.referral});
  final String story;
  final Referral? referral;
  final Widget child;
  @override
  State<ReaderBar> createState() => _ReaderBarState();
}

class _ReaderBarState extends State<ReaderBar> with WidgetsBindingObserver {
  late final service = widget.referral ?? Referral.instance;
  final ads = AdPresentationOwnership.instance;
  Timer? timer;
  ModalRoute<dynamic>? route;
  bool visible = false, verifying = false;
  bool get current =>
      mounted &&
      !verifying &&
      route?.isCurrent == true &&
      route?.animation?.status != AnimationStatus.reverse &&
      route?.secondaryAnimation?.isDismissed != false &&
      route?.animation?.isCompleted != false &&
      !ads.blocksAnchored &&
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed &&
      service.claim?.story == widget.story &&
      service.claim?.active == true;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    service.addListener(_changed);
    ads.addListener(_check);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final next = ModalRoute.of(context);
    if (route != next) {
      _listen(false);
      route = next;
      _listen(true);
    }
    _check();
  }

  void _listen(bool attach) {
    for (final animation in [route?.animation, route?.secondaryAnimation]) {
      if (attach) {
        animation?.addStatusListener(_transition);
      } else {
        animation?.removeStatusListener(_transition);
      }
    }
  }

  void _transition(AnimationStatus status) => _check();
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) => _check();
  void _changed() {
    if (!mounted) return;
    setState(() {});
    _check();
  }

  void _pause() {
    timer?.cancel();
    if (visible) service.watch.stop();
    visible = false;
  }

  void _check() {
    _pause();
    if (!current || service.busy || service.waiting) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!current || service.busy || service.waiting || visible) return;
      final c = service.claim!;
      visible = true;
      if (!c.opened) {
        unawaited(service.submit(widget.story, () => current));
        return;
      }
      final remaining = Duration(seconds: c.minimum) - service.watch.elapsed;
      if (remaining > Duration.zero) {
        service.watch.start();
        timer = Timer(remaining, _check);
      } else if (!c.needsPhone) {
        unawaited(service.submit(widget.story, () => current));
      }
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  Future<void> _verify() async {
    if (verifying || !current) return;
    _pause();
    verifying = true;
    try {
      final phone = await UgcPhoneVerifyScreen.open(context);
      if (phone != null && mounted) await service.refresh();
    } finally {
      verifying = false;
      if (mounted) _check();
    }
  }

  @override
  void dispose() {
    _pause();
    _listen(false);
    service.removeListener(_changed);
    ads.removeListener(_check);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final claim = service.claim;
    if (claim == null ||
        !claim.active ||
        claim.story != widget.story ||
        !claim.needsPhone) {
      return widget.child;
    }
    final te = AppState.instance.language == 'Telugu';
    return Column(mainAxisSize: MainAxisSize.min, children: [
      TextButton.icon(
          onPressed: _verify,
          icon: const Icon(Icons.verified_user_outlined),
          label: Text(te
              ? 'మొబైల్ ధృవీకరించండి (ఐచ్ఛికం)'
              : 'Verify phone for referral (optional)')),
      widget.child,
    ]);
  }
}
