import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

import '../../models/ad_banner.dart';
import '../../theme/app_theme.dart';
import 'ad_badge.dart';
import 'ad_creative_image.dart';

/// Presentation only: no delivery, lifecycle, navigation or telemetry ownership.
class AdSurface extends StatelessWidget {
  const AdSurface(
      {super.key,
      required this.child,
      this.margin = const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      this.radius = 16});
  final Widget child;
  final EdgeInsets margin;
  final double radius;
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Padding(
      padding: margin,
      child: Material(
        color: colors.surface,
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(radius),
          side: BorderSide(
              color: Theme.of(context).brightness == Brightness.dark
                  ? AppColors.borderDark
                  : AppColors.borderLight),
        ),
        child: child,
      ),
    );
  }
}

/// This placeholder never signals a rendered creative.
class AdMediaPlaceholder extends StatelessWidget {
  const AdMediaPlaceholder({super.key, this.failed = false});
  final bool failed;
  @override
  Widget build(BuildContext context) => ColoredBox(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        child: Center(
            child: Icon(
                failed ? Icons.broken_image_outlined : Icons.photo_outlined,
                color: Theme.of(context).colorScheme.onSurfaceVariant,
                size: 28)),
      );
}

class AdArtwork extends StatefulWidget {
  const AdArtwork(
      {super.key,
      required this.imageUrl,
      required this.ratio,
      this.onError,
      this.closeOnRight = false,
      this.disclosure = 'Sponsored',
      this.minimumLayoutRatio = 0});
  final String imageUrl;

  /// Loading fallback only. The decoded source determines the settled ratio.
  final double ratio;
  final double minimumLayoutRatio;
  final VoidCallback? onError;
  final String disclosure;
  final bool closeOnRight;
  @override
  State<AdArtwork> createState() => _AdArtworkState();
}

class _AdArtworkState extends State<AdArtwork> {
  ImageStream? _stream;
  ImageStreamListener? _listener;
  double? _sourceRatio;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _resolve();
  }

  @override
  void didUpdateWidget(covariant AdArtwork old) {
    super.didUpdateWidget(old);
    if (old.imageUrl != widget.imageUrl) {
      _sourceRatio = null;
      _resolve();
    }
  }

  void _detach() {
    if (_listener != null) _stream?.removeListener(_listener!);
    _stream = null;
    _listener = null;
  }

  void _resolve() {
    _detach();
    if (widget.imageUrl.trim().isEmpty) return;
    // Same provider/cache key as the foreground; no dimension-only HTTP call.
    _stream = CachedNetworkImageProvider(widget.imageUrl)
        .resolve(createLocalImageConfiguration(context));
    _listener = ImageStreamListener((info, _) {
      final ratio = info.image.width / info.image.height;
      info.dispose();
      if (mounted && ratio.isFinite && ratio > 0 && ratio != _sourceRatio) {
        setState(() => _sourceRatio = ratio);
      }
    }, onError: (_, __) {});
    _stream!.addListener(_listener!);
  }

  @override
  void dispose() {
    _detach();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AspectRatio(
        aspectRatio: (_sourceRatio ?? widget.ratio).clamp(
            widget.minimumLayoutRatio > 0 ? widget.minimumLayoutRatio : .01,
            double.infinity),
        child: ColoredBox(
          color: Theme.of(context).colorScheme.surfaceContainerHighest,
          child: Stack(fit: StackFit.expand, children: [
            AdCreativeImage(
              imageUrl: widget.imageUrl,
              fit: BoxFit.contain,
              placeholder: (_, __) => const AdMediaPlaceholder(),
              errorWidget: (_, __, ___) {
                if (widget.onError != null) {
                  WidgetsBinding.instance.addPostFrameCallback((_) {
                    if (mounted) widget.onError?.call();
                  });
                }
                return const AdMediaPlaceholder(failed: true);
              },
            ),
            if (widget.closeOnRight)
              Positioned(
                top: 8,
                left: 8,
                right: 56,
                child: IgnorePointer(
                  child: Align(
                    alignment: Alignment.topLeft,
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: AdBadge(label: widget.disclosure),
                    ),
                  ),
                ),
              )
            else
              AdBadge.positioned(label: widget.disclosure),
          ]),
        ),
      );
}

/// Only supplied creative title, URL host and saved area are displayed.
class AdCardDetails extends StatelessWidget {
  const AdCardDetails(
      {super.key,
      required this.ad,
      required this.onTap,
      this.local = false,
      this.branded = false});
  final AdBanner ad;
  final VoidCallback onTap;
  final bool local;
  final bool branded;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final host =
        ad.hasDestination ? Uri.tryParse(ad.destinationUrl)?.host ?? '' : '';
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (branded || local) ...[
          Text(local ? 'Sponsored local business' : 'Sponsored',
              style: theme.textTheme.labelMedium
                  ?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
          const SizedBox(height: 8),
        ],
        if (ad.title.trim().isNotEmpty)
          Text(ad.title,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.titleMedium
                  ?.copyWith(fontWeight: FontWeight.w700, height: 1.35)),
        if (host.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(host,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.bodySmall
                  ?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
        ],
        if (local && (ad.area?.trim().isNotEmpty ?? false)) ...[
          const SizedBox(height: 8),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Icon(Icons.location_on_outlined, size: 18),
            const SizedBox(width: 6),
            Expanded(child: Text(ad.area!, style: theme.textTheme.bodyMedium)),
          ]),
        ],
      ]),
    );
  }
}

/// Pointer observation adds depth without entering the scroll gesture arena.
/// There is no idle ticker, duplicate face or additional creative instance.
class AdPerspective extends StatefulWidget {
  const AdPerspective({super.key, required this.child});
  final Widget child;
  @override
  State<AdPerspective> createState() => _AdPerspectiveState();
}

class _AdPerspectiveState extends State<AdPerspective> {
  Offset _tilt = Offset.zero;
  bool _pressed = false;
  @override
  Widget build(BuildContext context) {
    final reduced = MediaQuery.disableAnimationsOf(context) ||
        MediaQuery.accessibleNavigationOf(context);
    return LayoutBuilder(builder: (context, constraints) {
      void move(Offset position) {
        if (reduced ||
            !_pressed ||
            constraints.maxWidth <= 0 ||
            constraints.maxHeight <= 0) {
          return;
        }
        final height = constraints.maxHeight.isFinite
            ? constraints.maxHeight
            : constraints.maxWidth * .75;
        setState(() => _tilt = Offset(
            (position.dx / constraints.maxWidth - .5).clamp(-.5, .5),
            (position.dy / height - .5).clamp(-.5, .5)));
      }

      return Listener(
        onPointerDown: (e) {
          _pressed = true;
          move(e.localPosition);
        },
        onPointerMove: (e) => move(e.localPosition),
        onPointerUp: (_) {
          _pressed = false;
          setState(() => _tilt = Offset.zero);
        },
        onPointerCancel: (_) {
          _pressed = false;
          setState(() => _tilt = Offset.zero);
        },
        child: TweenAnimationBuilder<Offset>(
          tween: Tween(begin: Offset.zero, end: reduced ? Offset.zero : _tilt),
          duration: reduced ? Duration.zero : const Duration(milliseconds: 180),
          curve: Curves.easeOutCubic,
          child: widget.child,
          builder: (_, tilt, child) => Transform(
            alignment: Alignment.center,
            transform: Matrix4.identity()
              ..setEntry(3, 2, .001)
              ..rotateX(-tilt.dy * .16)
              ..rotateY(tilt.dx * .16),
            child: child,
          ),
        ),
      );
    });
  }
}
