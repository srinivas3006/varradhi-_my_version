import 'package:flutter/material.dart';

/// Presentation reservations never emit delivery events. Unknown routes are
/// deliberately excluded from app-wide floating ads; inline ads are unaffected.
class AdPresentationOwnership extends ChangeNotifier {
  static final instance = AdPresentationOwnership();
  Route<dynamic>? _route, homeRoute;
  bool homeReading = false;
  Object? _modal;
  final _immersive = <Object>{};
  bool get blocksAnchored => _modal != null || _immersive.isNotEmpty;
  bool get floatingAllowed =>
      _modal == null &&
      _immersive.isEmpty &&
      ((_route != null && _route == homeRoute && homeReading) ||
          const {'/spotlight', '/spotlight/local'}
              .contains(_route?.settings.name));
  void routeChanged(Route<dynamic>? route) {
    _route = route;
    WidgetsBinding.instance.addPostFrameCallback((_) => notifyListeners());
  }

  void homeChanged(Route<dynamic>? route, bool reading) {
    homeRoute = route;
    homeReading = reading;
    // Called from Home's build/dependency lifecycle.
    WidgetsBinding.instance.addPostFrameCallback((_) => notifyListeners());
  }

  Object? reserveModal() {
    if (_modal != null || _immersive.isNotEmpty) return null;
    final lease = _modal = Object();
    notifyListeners();
    return lease;
  }

  void releaseModal(Object lease) {
    if (identical(_modal, lease)) {
      _modal = null;
      notifyListeners();
    }
  }

  void immersive(Object lease, bool active) {
    final changed = active ? _immersive.add(lease) : _immersive.remove(lease);
    if (changed) {
      WidgetsBinding.instance.addPostFrameCallback((_) => notifyListeners());
    }
  }
}

class AdImmersiveScope extends StatefulWidget {
  const AdImmersiveScope(
      {super.key, required this.active, required this.child});
  final bool active;
  final Widget child;
  @override
  State<AdImmersiveScope> createState() => _AdImmersiveScopeState();
}

class _AdImmersiveScopeState extends State<AdImmersiveScope> {
  final _lease = Object();
  @override
  void initState() {
    super.initState();
    AdPresentationOwnership.instance.immersive(_lease, widget.active);
  }

  @override
  void didUpdateWidget(AdImmersiveScope old) {
    super.didUpdateWidget(old);
    AdPresentationOwnership.instance.immersive(_lease, widget.active);
  }

  @override
  void dispose() {
    AdPresentationOwnership.instance.immersive(_lease, false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
