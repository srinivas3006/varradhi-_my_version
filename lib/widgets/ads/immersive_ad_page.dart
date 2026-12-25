import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import '../../services/ad_manager.dart';
import 'ad_badge.dart';
import 'full_screen_ad_image.dart';
import 'ad_viewability_detector.dart';
import 'cube_ad_surface.dart';
import 'four_face_ad_surface.dart';

/// Existing paged Spotlight slot: one offer, one detector, stable controls.
/// Does not request inventory or add a route, timer or navigation controller.
class ImmersiveAdPage extends StatefulWidget {
  const ImmersiveAdPage(
      {super.key,
      required this.ad,
      required this.active,
      required this.exposureKey,
      required this.onClose,
      required this.billboard});
  final AdBanner ad;
  final bool active;
  final String exposureKey;
  final VoidCallback onClose;
  final bool billboard;
  @override
  State<ImmersiveAdPage> createState() => _ImmersiveAdPageState();
}

class _ImmersiveAdPageState extends State<ImmersiveAdPage> {
  bool _closed = false;
  bool _mediaFailed = false;
  void _onFailed() {
    _mediaFailed = true;
    if (widget.active) _close(manual: false);
  }

  @override
  void didUpdateWidget(ImmersiveAdPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && _mediaFailed) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && widget.active) _close(manual: false);
      });
    }
  }

  void _close({bool manual = true}) {
    if (_closed) return;
    _closed = true;
    if (manual) {
      AdManager.instance.recordDismiss(widget.ad, placementZone: 'feed');
    }
    widget.onClose();
  }

  Future<void> _activate() =>
      AdManager.instance.openAd(widget.ad, placementZone: 'feed');

  Widget _billboard() => Stack(fit: StackFit.expand, children: [
        Positioned.fill(
          child: SizedBox.expand(
            key: const Key('immersive-ad-viewport'),
            child: widget.billboard && widget.ad.isFourFace
                ? FourFaceAdSurface(
                    ad: widget.ad,
                    immersive: true,
                    onFailed: _onFailed,
                    onTap: widget.ad.hasDestination ? _activate : null)
                : widget.billboard
                    ? CubeAdSurface(
                        imageUrl: widget.ad.imageUrl,
                        immersive: true,
                        onFailed: _onFailed,
                        onTap: widget.ad.hasDestination ? _activate : null)
                    : GestureDetector(
                        onTap: widget.ad.hasDestination ? _activate : null,
                        child: FullScreenAdImage(
                            imageUrl: widget.ad.imageUrl,
                            errorBuilder: (_) {
                              WidgetsBinding.instance.addPostFrameCallback((_) {
                                if (mounted) _onFailed();
                              });
                              return const SizedBox.shrink();
                            })),
          ),
        ),
        Positioned.fill(
            child: SafeArea(
                child: Stack(children: [
          const Positioned(
              top: 12,
              left: 12,
              child: IgnorePointer(child: AdBadge(label: 'Sponsored'))),
          Positioned(
            top: 4,
            right: 8,
            child: TextButton.icon(
              key: const Key('immersive-ad-close'),
              onPressed: _close,
              style: TextButton.styleFrom(
                  backgroundColor: const Color(0xdd18252c),
                  foregroundColor: Colors.white,
                  minimumSize: const Size(48, 48)),
              icon: const Icon(Icons.close_rounded, size: 16),
              label: const Text('Skip'),
            ),
          ),
          if (!widget.billboard && widget.ad.title.trim().isNotEmpty)
            Positioned(
                left: 16,
                right: 16,
                bottom: 16,
                child: Text(widget.ad.title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                        color: Colors.white,
                        fontWeight: FontWeight.w700,
                        shadows: [
                          Shadow(color: Colors.black, blurRadius: 6)
                        ]))),
        ]))),
      ]);
  @override
  Widget build(BuildContext context) => AdActivityScope(
        active: widget.active,
        child: AdViewabilityDetector(
          ad: widget.ad,
          active: widget.active,
          placementZone: 'feed',
          exposureKey: widget.exposureKey,
          onUnavailable: () => _close(manual: false),
          child:
              ColoredBox(color: const Color(0xff18252c), child: _billboard()),
        ),
      );
}
