import 'package:flutter/material.dart';
import '../../models/ad_banner.dart';

/// Only payload-backed identity. A disclosure is never an advertiser name.
String advertiserTitle(AdBanner ad) {
  final title = ad.title.trim();
  return title.toLowerCase() == 'sponsored' ? '' : title;
}

class AdAdvertiserDetails extends StatelessWidget {
  const AdAdvertiserDetails(
      {super.key,
      required this.ad,
      required this.onTap,
      this.local = false,
      this.immersive = false});
  final AdBanner ad;
  final VoidCallback onTap;
  final bool local, immersive;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = immersive ? Colors.white : theme.colorScheme.onSurface;
    final muted =
        immersive ? Colors.white70 : theme.colorScheme.onSurfaceVariant;
    final host = ad.hasDestination
        ? Uri.tryParse(ad.destinationUrl.trim())?.host ?? ''
        : '';
    final title = advertiserTitle(ad);
    var area = local ? ad.area?.trim() ?? '' : '';
    if (const {'unknown', 'null', 'none', 'all'}.contains(area.toLowerCase()) ||
        RegExp(r'^[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}$').hasMatch(area)) {
      area = '';
    }
    if (title.isEmpty && host.isEmpty && area.isEmpty) {
      return const SizedBox.shrink();
    }
    final heading = local && title.isEmpty ? host : title;
    return Padding(
      key: Key(local ? 'local_listing_identity' : 'box_ad_caption'),
      padding: const EdgeInsets.all(16),
      child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (local)
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Container(
                    width: 40,
                    height: 40,
                    margin: const EdgeInsets.only(right: 12),
                    decoration: BoxDecoration(
                        color: immersive
                            ? Colors.white12
                            : theme.colorScheme.primaryContainer,
                        borderRadius: BorderRadius.circular(12)),
                    child: Icon(Icons.storefront_outlined,
                        color: color, size: 22)),
                if (heading.isNotEmpty)
                  Expanded(
                      child: Text(heading,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleLarge?.copyWith(
                              color: color,
                              fontWeight: FontWeight.w700,
                              height: 1.25))),
              ])
            else if (heading.isNotEmpty)
              Text(heading,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleLarge?.copyWith(
                      color: color, fontWeight: FontWeight.w700, height: 1.25)),
            if (area.isNotEmpty)
              Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(Icons.location_on_outlined,
                            size: 18, color: muted),
                        const SizedBox(width: 6),
                        Expanded(
                            child: Text(area,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.bodyMedium
                                    ?.copyWith(color: muted))),
                      ])),
            if (host.isNotEmpty)
              Padding(
                  padding: EdgeInsets.only(top: heading.isEmpty ? 0 : 8),
                  child: Tooltip(
                      message: 'Open advertiser website',
                      child: TextButton.icon(
                        onPressed: onTap,
                        style: TextButton.styleFrom(
                            foregroundColor: immersive
                                ? Colors.white
                                : theme.colorScheme.primary,
                            minimumSize: const Size(48, 48),
                            padding:
                                const EdgeInsets.symmetric(horizontal: 10)),
                        icon: Icon(
                            local
                                ? Icons.language_rounded
                                : Icons.north_east_rounded,
                            size: 18),
                        label: Text(local ? 'Visit website · $host' : host,
                            maxLines: 1, overflow: TextOverflow.ellipsis),
                      ))),
          ]),
    );
  }
}
