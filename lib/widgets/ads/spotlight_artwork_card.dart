import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';
import 'ad_advertiser_details.dart';
import 'full_screen_ad_image.dart';

/// Shared Spotlight layout. The format widget owns clicks and viewability.
class SpotlightArtworkCard extends StatelessWidget {
  const SpotlightArtworkCard(
      {super.key,
      required this.ad,
      required this.onTap,
      this.local = false,
      this.onUnavailable});

  final AdBanner ad;
  final VoidCallback onTap;
  final bool local;
  final VoidCallback? onUnavailable;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 16),
      child: LayoutBuilder(builder: (_, bounds) {
        final wide = bounds.maxWidth > bounds.maxHeight * 1.35;
        return Center(
          child: Material(
            key:
                Key(local ? 'spotlight_listing_card' : 'spotlight_native_card'),
            color: const Color(0xff1c303e),
            elevation: 6,
            shadowColor: Colors.black54,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: const BorderSide(color: Colors.white12),
            ),
            clipBehavior: Clip.antiAlias,
            child: InkWell(
              onTap: ad.hasDestination ? onTap : null,
              child: Flex(
                  direction: wide ? Axis.horizontal : Axis.vertical,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Flexible(
                      child: Padding(
                        padding: const EdgeInsets.all(6),
                        child: FullScreenAdImage(
                          key: ValueKey((ad.offerKey, ad.imageUrl)),
                          imageUrl: ad.imageUrl,
                          extendEdges: false,
                          errorBuilder: (imageContext) {
                            WidgetsBinding.instance.addPostFrameCallback((_) {
                              if (imageContext.mounted &&
                                  context.mounted &&
                                  context.widget == this) {
                                onUnavailable?.call();
                              }
                            });
                            return const SizedBox.shrink();
                          },
                        ),
                      ),
                    ),
                    ConstrainedBox(
                      constraints: wide
                          ? BoxConstraints(maxWidth: bounds.maxWidth * .44)
                          : BoxConstraints(maxHeight: bounds.maxHeight * .48),
                      child: SingleChildScrollView(
                        primary: false,
                        child: AdAdvertiserDetails(
                            ad: ad,
                            onTap: onTap,
                            local: local,
                            immersive: true),
                      ),
                    ),
                  ]),
            ),
          ),
        );
      }),
    );
  }
}
