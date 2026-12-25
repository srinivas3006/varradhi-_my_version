// ignore_for_file: deprecated_member_use
import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image/image.dart' as img;
import 'package:path_provider/path_provider.dart';
import '../widgets/smart_fit_image.dart';
import 'package:dio/dio.dart';
import 'package:gal/gal.dart';
import 'package:share_plus/share_plus.dart';
import 'package:screenshot/screenshot.dart';
import '../models/news_article.dart';
import '../repositories/news_article_repository.dart';
import '../services/analytics_queue.dart';
import 'package:google_fonts/google_fonts.dart';
import '../theme/article_typography.dart';

import '../widgets/sharing/news_share_card.dart';
import '../widgets/watermark/watermark_banner.dart';
import '../core/utils/url_normalizer.dart';
import '../services/sharing/share_content_builder.dart';
import '../services/sharing/share_text_builder.dart';

class ShareService {
  static final ScreenshotController _screenshotController =
      ScreenshotController();

  static bool _isSharing = false;

  /// Official Google Play Store link for app download
  static const String appDownloadUrl =
      'https://play.google.com/store/apps/details?id=com.varadhi';

  /// Official Vaaradhi web article domain
  static const String webBaseUrl = 'https://vaaradhinews.com';

  static String buildArticleDeepLink(NewsArticle article) {
    final route = article.isUgc ? 'ugc' : 'article';
    final identifier = article.isUgc
        ? article.id
        : (article.slug.isNotEmpty ? article.slug : article.id);
    return 'varadhi://$route/${Uri.encodeComponent(identifier)}';
  }

  static String buildWebArticleUrl(NewsArticle article) {
    // The API's share_url is authoritative when it is on our domain.
    final fromApi = ShareContentBuilder.trustedShareUrl(article.shareUrl);
    if (fromApi != null) return fromApi;
    final route = article.isUgc ? 'ugc' : 'article';
    final identifier = article.isUgc
        ? article.id
        : (article.slug.isNotEmpty ? article.slug : article.id);
    // Trailing slash: the canonical public routes are /article/{slug}/ and
    // /ugc/{id}/ (handover §16).
    return '$webBaseUrl/$route/${Uri.encodeComponent(identifier)}/';
  }

  /// Headline, up to 150 characters of news and the public story link.
  ///
  /// That single link does both jobs: with the app installed, Android App
  /// Links open the story straight in the app; without it, the site's share
  /// page sends the reader to the Play Store. A second, Play Store link only
  /// cluttered the message.
  static String buildShareText(NewsArticle article,
      {NewsArticle? fallback, NewsArticle? detail}) {
    final webUrl = buildWebArticleUrl(article);
    bool matches(NewsArticle other) =>
        article.id.isNotEmpty &&
        other.id == article.id &&
        other.isUgc == article.isUgc;
    final excerpt = ShareTextBuilder.newsExcerpt([
      if (detail != null && matches(detail)) detail.body,
      article.body,
      if (fallback != null && matches(fallback)) fallback.body,
      article.summary,
      if (fallback != null && matches(fallback)) fallback.summary,
    ]);
    final caption = excerpt.isEmpty ? '' : '$excerpt\n\n';
    return '📰 ${article.title.trim()}\n\n'
        '$caption'
        '🔗 పూర్తి వార్త కోసం వారధిలో చదవండి:\n'
        '$webUrl';
  }

  /// A listener owns its ImageInfo until the export finishes. Reuse the
  /// reader's live or pending decode, including when the phone is offline.
  static Future<ImageInfo?> _resolvePhoto(String url, int width) async {
    const config = ImageConfiguration.empty;
    final reader = SmartFitImage.providerFor(url);
    final status = await reader.obtainCacheStatus(configuration: config);
    final provider = status?.tracked == true
        ? reader
        : SmartFitImage.providerFor(url, maxDecodeWidth: width);
    return _resolveFrame(provider);
  }

  static Future<ImageInfo?> _resolveFrame(ImageProvider provider) async {
    final stream = provider.resolve(ImageConfiguration.empty);
    final ready = Completer<ImageInfo?>();
    final listener = ImageStreamListener((info, _) {
      if (ready.isCompleted) {
        info.dispose();
      } else {
        ready.complete(info);
      }
    }, onError: (Object error, StackTrace? stack) {
      if (!ready.isCompleted) ready.complete(null);
    });
    final timeout = Timer(SmartFitImage.stallTimeout, () {
      if (!ready.isCompleted) ready.complete(null);
    });
    try {
      stream.addListener(listener);
      return await ready.future;
    } finally {
      timeout.cancel();
      stream.removeListener(listener);
    }
  }

  /// Every still the poster could be built from, best first.
  ///
  /// The first media item is not always a photo: the detail payload often
  /// leads with a video/YouTube URL, or carries its photos only in
  /// `image_urls`. Fetching that one URL failed and the share fell back to
  /// the sticker-only card, so each usable still is offered in turn —
  /// images as-is, videos through their thumbnail.
  static List<String> _imageCandidates(NewsArticle article) {
    final raw = <String>[
      for (final item in article.orderedMedia)
        item.isVideo ? item.thumbnailUrl : item.url,
      article.imageUrl,
      ...?article.imageUrls,
    ];
    final seen = <String>{};
    final result = <String>[];
    for (final value in raw) {
      final url = UrlNormalizer.normalize(value);
      if ((url.startsWith('http://') || url.startsWith('https://')) &&
          seen.add(url)) {
        result.add(url);
      }
    }
    return result;
  }

  /// Shares the branded article image and formatted caption via the native share sheet.
  /// One-tap guarded: ignores rapid duplicate taps while processing.
  ///
  /// [fallback] supplies extra image candidates — the detail screen passes
  /// the feed article it opened from, whose image Spotlight already shows.
  static Future<void> shareArticle(NewsArticle article,
      {NewsArticle? fallback}) async {
    if (_isSharing) {
      debugPrint(
          'ShareService: share already in progress, ignoring duplicate tap');
      return;
    }
    _isSharing = true;

    try {
      final file = await generateArticleImage(article, fallback: fallback);
      // Spotlight preloads the full article separately from its feed card.
      // Use the detail for text only, keeping the card and share URL intact.
      final detail =
          fallback == null && !article.isUgc && article.slug.isNotEmpty
              ? NewsArticleRepository.instance.peekDetail(article.slug)
              : null;
      final shareText =
          buildShareText(article, fallback: fallback, detail: detail);
      final ShareResult result;
      if (file != null) {
        result = await Share.shareXFiles(
          [XFile(file.path, mimeType: 'image/jpeg')],
          text: shareText,
        );
      } else {
        result = await Share.share(shareText);
      }
      trackShare(article, result);
    } catch (e) {
      debugPrint('Error sharing article: $e');
    } finally {
      _isSharing = false;
    }
  }

  /// Use the same cached or in-flight JPEG for a tap and for preparation.
  static Future<void> shareNow(NewsArticle article, {NewsArticle? fallback}) =>
      shareArticle(article, fallback: fallback);

  /// Analytics `share`, unless the reader closed the sheet without sharing.
  /// The channel is the app chosen when Android reports it.
  @visibleForTesting
  static void trackShare(NewsArticle article, ShareResult result) {
    if (result.status == ShareResultStatus.dismissed) return;
    final raw = result.raw.trim();
    final channel = raw.isEmpty || raw.startsWith('dev.fluttercommunity')
        ? 'share_sheet'
        : (raw.toLowerCase().contains('whatsapp') ? 'whatsapp' : raw);
    unawaited(AnalyticsQueue.instance
        .trackContent('share', article, metadata: {'channel': channel}));
  }

  /// Whether a shareable/downloadable poster can be built for [article].
  ///
  /// Gates the Download action: a poster is an image with text on it, so
  /// without a usable image there is nothing to generate and the control
  /// should not be offered.
  static bool canGeneratePoster(NewsArticle article) {
    // A video story has no still to download, but it still has something to
    // hand over: a black card carrying the masthead. So the control stays
    // offered rather than disappearing on exactly the items people most
    // want to pass on.
    if (article.isVideo) return true;

    return _imageCandidates(article).isNotEmpty;
  }

  /// The article image for Share and Download ([NewsShareCard]: Share is the
  /// 1600 × 1200 landscape card, Download a 1080 px portrait one): photo with the
  /// "VAARADHI" watermark, black logo strip, category | date, headline.
  /// [forDownload] adds the start of the story under the headline.
  /// JPEG, quality 88.
  static Future<File?> generateArticleImage(NewsArticle article,
      {NewsArticle? fallback, bool forDownload = false}) async {
    // Sharing the same story again reuses the card already made.
    final cacheKey = _cardCacheKey(article, forDownload, fallback);
    final ready = _madeCards[cacheKey];
    if (ready != null) {
      if (await ready.exists()) return ready;
      _madeCards.remove(cacheKey);
    }
    // Already being made (e.g. prepared in the background): wait for it.
    final making = _makingCards[cacheKey];
    if (making != null) return making;
    final future = _makeArticleImage(article, cacheKey, fallback, forDownload);
    _makingCards[cacheKey] = future;
    try {
      return await future;
    } finally {
      _makingCards.remove(cacheKey);
    }
  }

  static final Map<String, Future<File?>> _makingCards = {};

  /// Whether the share image for [article] is already made, so Share can
  /// open the share sheet at once.
  static bool isShareReady(NewsArticle article) =>
      _madeCards.containsKey(_cardCacheKey(article, false));

  /// Prepare the visible story. Recheck the file in case Android cleared it.
  static Future<void> prepareShare(NewsArticle article,
      {NewsArticle? fallback}) async {
    if (!canDraw) return;
    await generateArticleImage(article, fallback: fallback);
  }

  /// A single idle lookahead may use the reader's decoded photo. Never
  /// launch competing encodes or initiate a download for an offscreen card.
  static Future<void> prepareNextShare(NewsArticle article) async {
    if (!canDraw ||
        _isSharing ||
        _makingCards.isNotEmpty ||
        isShareReady(article)) {
      return;
    }
    final urls = _imageCandidates(article);
    if (urls.isEmpty) return;
    final status = await SmartFitImage.providerFor(urls.first)
        .obtainCacheStatus(configuration: ImageConfiguration.empty);
    if (status == null ||
        status.pending ||
        !status.tracked ||
        !canDraw ||
        _isSharing ||
        _makingCards.isNotEmpty) {
      return;
    }
    await prepareShare(article);
  }

  /// Whether the app has a screen to draw with. In the background Flutter
  /// falls back to an off-screen GPU surface to turn a widget into an image,
  /// which crashed in the graphics driver on a low-end phone (Play vitals,
  /// Realme C21). A card skipped here is not remembered: it is made the next
  /// time the story is on screen, or when Share is tapped.
  @visibleForTesting
  static bool get canDraw {
    final state = WidgetsBinding.instance.lifecycleState;
    return state == null ||
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
  }

  static Future<File?> _makeArticleImage(NewsArticle article, String cacheKey,
      NewsArticle? fallback, bool forDownload) async {
    ImageInfo? frame;
    try {
      final candidates = <String>{
        ..._imageCandidates(article),
        if (fallback != null) ..._imageCandidates(fallback),
      };

      final width =
          forDownload ? NewsShareCard.portraitWidth : NewsShareCard.width;
      // The reader may already be showing a fallback while the first URL
      // is stalled. Reuse the decoded still before waiting on another fetch.
      String? decoded;
      if (candidates.length > 1 && !forDownload) {
        for (final url in candidates) {
          final status = await SmartFitImage.providerFor(url)
              .obtainCacheStatus(configuration: ImageConfiguration.empty);
          if (status != null && status.tracked && !status.pending) {
            decoded = url;
            break;
          }
        }
      }
      for (final url in [
        if (decoded != null) decoded,
        ...candidates.where((url) => url != decoded)
      ]) {
        if (!canDraw) return null;
        try {
          frame = await _resolvePhoto(url, width.toInt());
          if (frame != null) break;
        } catch (e) {
          debugPrint('[ShareService] Could not load story image: $e');
        }
      }
      final photo = frame?.image;

      // One design for both: photo + watermark, black logo strip,
      // category | date, headline. Download also carries the start of the
      // story under the headline.
      final source = (fallback?.summary.trim().isNotEmpty ?? false) &&
              article.summary.trim().isEmpty
          ? fallback!
          : article;
      // Download is a tall portrait card with large story text; Share stays
      // the 4:3 landscape card.
      final cardWidget = NewsShareCard(
        headline: article.title.trim(),
        meta: shareMeta(article),
        photo: photo,
        photoAspect: photo == null ? null : photo.width / photo.height,
        summary: forDownload ? shareSummary(source) : '',
        portrait: forDownload,
      );
      final card =
          await _captureNewsCard(cardWidget, width: cardWidget.cardWidth);
      if (card == null) {
        return photo == null ? await _buildWatermarkOnlyFile(article) : null;
      }

      final dir = await getTemporaryDirectory();
      final safeId = article.id.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
      final file = File(
          '${dir.path}/vaaradhi_$safeId-${cacheKey.hashCode}${forDownload ? '_dl' : ''}.jpg');
      await file.writeAsBytes(card);
      // A failed background fetch must not pin a placeholder for later taps.
      if (photo != null || candidates.isEmpty) _madeCards[cacheKey] = file;
      return file;
    } catch (e) {
      debugPrint('[ShareService] Error generating article image: $e');
      return null;
    } finally {
      frame?.dispose();
    }
  }

  /// Cards already made this session, by story + version + what is printed
  /// on them (an edited headline or summary makes a new card).
  static final Map<String, File> _madeCards = {};

  static String _cardCacheKey(NewsArticle a, bool forDownload,
          [NewsArticle? fallback]) =>
      [
        a.id.isNotEmpty ? a.id : a.slug,
        forDownload ? 'dl' : 'sh',
        a.title.hashCode,
        if (forDownload) shareSummary(a).hashCode,
        if (forDownload && fallback != null && a.summary.trim().isEmpty)
          shareSummary(fallback).hashCode,
        shareMeta(a),
        ...{
          ..._imageCandidates(a),
          if (fallback != null) ..._imageCandidates(fallback)
        },
      ].join('|');

  @visibleForTesting
  static void clearMadeCards() => _madeCards.clear();

  /// The rendered card is already decoded. Encode its pixels once on a
  /// worker isolate instead of compressing and then decoding a PNG first.
  static Uint8List _encodeCard((int, int, ByteData) frame) {
    final (width, height, data) = frame;
    final pixels = img.Image.fromBytes(
        width: width,
        height: height,
        bytes: data.buffer,
        bytesOffset: data.offsetInBytes,
        order: img.ChannelOrder.rgba);
    return img.encodeJpg(pixels, quality: 88, chroma: img.JpegChroma.yuv420);
  }

  static const _jpegChannel = MethodChannel('com.varadhi/share_jpeg');

  @visibleForTesting
  static Future<Uint8List> compressCard(int w, int h, ByteData data) async {
    if (defaultTargetPlatform == TargetPlatform.android &&
        w == NewsShareCard.width &&
        h <= 2048) {
      try {
        final jpeg = await _jpegChannel.invokeMethod<Uint8List>('encode', {
          'width': w,
          'height': h,
          'rgba':
              data.buffer.asUint8List(data.offsetInBytes, data.lengthInBytes),
        });
        if (jpeg != null && jpeg.isNotEmpty) return jpeg;
      } on MissingPluginException {
        // A host without the Android encoder can still export the card.
      } on PlatformException catch (e) {
        debugPrint('Native share encoder unavailable: ${e.code}');
      }
    }
    return compute(_encodeCard, (w, h, data));
  }

  /// The story text for the card: the summary, else the start of the body
  /// with any HTML removed.
  @visibleForTesting
  static String shareSummary(NewsArticle a) {
    final s = a.summary.trim();
    if (s.isNotEmpty) return s;
    return a.body
        .replaceAll(RegExp(r'<[^>]*>'), ' ')
        .replaceAll('&nbsp;', ' ')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
  }

  /// "Local News  |  06 Oct 2026" — category (if any) and the publish date.
  @visibleForTesting
  static String shareMeta(NewsArticle a) {
    const months = [
      'Jan',
      'Feb',
      'Mar',
      'Apr',
      'May',
      'Jun',
      'Jul',
      'Aug',
      'Sep',
      'Oct',
      'Nov',
      'Dec'
    ];
    final d = a.publishedAt.toLocal();
    final date = d.year > 2000
        ? '${d.day.toString().padLeft(2, '0')} ${months[d.month - 1]} ${d.year}'
        : '';
    // "|" not "·": the Mandali font has no middle dot (drew a box).
    return [a.category.trim(), date].where((s) => s.isNotEmpty).join('  |  ');
  }

  // GoogleFonts.pendingFonts waits for *all* pending app fonts. Once the
  // bundled Telugu faces are ready, other screens must not block sharing.
  static Future<void>? _fontLoad;
  static Future<void> _loadCardFonts() async {
    try {
      await GoogleFonts.pendingFonts([
        ArticleTypography.heading(fontSize: 54, color: Colors.black),
        ArticleTypography.body(fontSize: 36, color: Colors.black),
        ArticleTypography.body(fontSize: 40, color: Colors.black),
      ]).timeout(const Duration(seconds: 8));
    } catch (_) {
      _fontLoad = null;
    }
  }

  /// Renders [card] off-screen at its target width and
  /// returns it as JPEG bytes, or null if it could not be drawn.
  static Future<Uint8List?> _captureNewsCard(Widget card,
      {required double width}) async {
    try {
      // The Telugu fonts must be loaded before the frame is drawn, or the
      // capture would use a fallback font.
      final fonts = _fontLoad ??= _loadCardFonts();
      // Resolve the only asynchronous asset before drawing. The story
      // photo is already a RawImage, so no fixed capture delay is needed.
      final logo =
          await _resolveFrame(const AssetImage(NewsShareCard.logoAsset));
      logo?.dispose();
      await fonts;
      if (!canDraw) return null;
      final rendered = await _screenshotController.longWidgetToUiImage(
        MediaQuery(
          data: const MediaQueryData(),
          child: Directionality(textDirection: TextDirection.ltr, child: card),
        ),
        pixelRatio: 1,
        delay: Duration.zero,
        constraints: BoxConstraints(minWidth: width, maxWidth: width),
      );
      final w = rendered.width, h = rendered.height;
      final ByteData? data;
      try {
        data = await rendered.toByteData(format: ui.ImageByteFormat.rawRgba);
      } finally {
        rendered.dispose();
      }
      if (data == null) return null;
      return await compressCard(w, h, data);
    } catch (e) {
      debugPrint('[ShareService] news card capture failed: $e');
      return null;
    }
  }

  /// Brands any photo with the Vaaradhi sticker — the exact composite the
  /// reader share uses. For the admin "add brand" action on citizen news.
  /// Null when [bytes] is not a decodable image.
  static Future<File?> brandPhotoBytes(Uint8List bytes, String fileName) async {
    try {
      final codec = bytes.lengthInBytes > 3000000
          ? await ui.instantiateImageCodec(bytes, targetWidth: 1440)
          : await ui.instantiateImageCodec(bytes);
      final image = (await codec.getNextFrame()).image;
      final safe = fileName.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
      return await _composeBranded(image, safe);
    } catch (e) {
      debugPrint('[ShareService] Could not brand photo: $e');
      return null;
    }
  }

  /// Photo + full-width sticker → JPEG file in the temp dir.
  static Future<File?> _composeBranded(ui.Image image, String fileName) async {
    try {
      // 2. Banner decoding
      final bannerByteData = await rootBundle.load(WatermarkBanner.asset);
      final bannerBytes = bannerByteData.buffer.asUint8List();
      final ui.Image banner = await decodeImageFromList(bannerBytes);

      // 3. Proportional scaling with maxWidth clamp (1440px)
      const double maxWidth = 1440.0;
      final double scale =
          image.width > maxWidth ? maxWidth / image.width.toDouble() : 1.0;
      final int targetWidth = (image.width * scale).round();
      final int targetHeight = (image.height * scale).round();

      // Scaled sticker height matching exact width ratio. It is placed so
      // the strip's top edge lands on the photo's bottom edge; only the part
      // from the strip down extends the canvas.
      // Only the red strip and logo (the artwork is an opaque JPEG with
      // black margins), placed directly BELOW the photo so none of the photo
      // is covered.
      final double srcTop = banner.height * WatermarkBanner.stripTop;
      final double srcHeight = banner.height *
          (WatermarkBanner.stripBottom - WatermarkBanner.stripTop);
      final double bannerHeight =
          srcHeight * targetWidth / banner.width.toDouble();
      final double bannerTop = targetHeight.toDouble();
      final int totalHeight = (bannerTop + bannerHeight).ceil();

      // 4. Paint to Canvas with high quality and anti-aliasing
      final recorder = ui.PictureRecorder();
      final canvas = Canvas(recorder);
      final paint = Paint()
        ..filterQuality = FilterQuality.high
        ..isAntiAlias = true;

      // White base: JPEG drops alpha, so anything left transparent (the
      // sticker's corners, a transparent PNG photo) would turn black.
      canvas.drawRect(
        Rect.fromLTWH(0, 0, targetWidth.toDouble(), totalHeight.toDouble()),
        Paint()..color = Colors.white,
      );

      // Draw news image
      final imgSrcRect =
          Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble());
      final imgDstRect =
          Rect.fromLTWH(0, 0, targetWidth.toDouble(), targetHeight.toDouble());
      canvas.drawImageRect(image, imgSrcRect, imgDstRect, paint);

      // Draw the cropped strip below the photo.
      final bannerSrcRect =
          Rect.fromLTWH(0, srcTop, banner.width.toDouble(), srcHeight);
      final bannerDstRect =
          Rect.fromLTWH(0, bannerTop, targetWidth.toDouble(), bannerHeight);
      canvas.drawImageRect(banner, bannerSrcRect, bannerDstRect, paint);

      final picture = recorder.endRecording();
      if (!canDraw) return null;
      final compositeUiImg = await picture.toImage(targetWidth, totalHeight);

      // 5. Convert to raw RGBA for JPEG encoding
      final byteData =
          await compositeUiImg.toByteData(format: ui.ImageByteFormat.rawRgba);
      if (byteData == null) return null;

      final imgImage = img.Image.fromBytes(
        width: targetWidth,
        height: totalHeight,
        bytes: byteData.buffer,
        order: img.ChannelOrder.rgba,
      );

      // 6. Encode to JPEG with quality 88 and chroma yuv420 for optimal size & speed
      final jpgBytes = img.encodeJpg(
        imgImage,
        quality: 88,
        chroma: img.JpegChroma.yuv420,
      );

      final dir = await getTemporaryDirectory();
      final file = File('${dir.path}/$fileName.jpg');
      await file.writeAsBytes(jpgBytes);
      return file;
    } catch (e) {
      debugPrint('[ShareService] Error composing branded image: $e');
      return null;
    }
  }

  /// Builds the branded image poster for sharing or downloading.
  static Future<File?> buildPosterFile(
    NewsArticle article, {
    bool includeText = false,
  }) async =>
      // Download is offered only where canGeneratePoster says so; anything
      // else gets no file (sharing still sends the text-only news card).
      canGeneratePoster(article) ? generateArticleImage(article) : null;

  /// The Download card for [article] (story text + red banner), or null when
  /// Download is not offered for it.
  static Future<File?> buildDownloadFile(NewsArticle article) async =>
      canGeneratePoster(article)
          ? generateArticleImage(article, forDownload: true)
          : null;

  /// Outcome of a download, so the UI can say what actually happened rather
  /// than guessing.
  static const int downloadSaved = 0;
  static const int downloadPermissionDenied = 1;
  static const int downloadFailed = 2;

  /// A plain black card carrying only the masthead.
  ///
  /// Used when there is no still to build a poster from — a video story, or
  /// artwork that failed to load. Keeps the download meaningful and branded
  /// rather than failing silently.
  static Future<File?> _buildWatermarkOnlyFile(NewsArticle article) async {
    const double width = 1080;
    const double height = 1350;

    if (!canDraw) return null;
    try {
      final bytes = await _screenshotController.captureFromWidget(
        const Directionality(
          textDirection: TextDirection.ltr,
          child: SizedBox(
            width: width,
            height: height,
            child: ColoredBox(
              color: Colors.black,
              child: Center(
                child: Padding(
                  padding: EdgeInsets.symmetric(horizontal: 64),
                  child: WatermarkBanner(padding: EdgeInsets.zero),
                ),
              ),
            ),
          ),
        ),
        targetSize: const Size(width, height),
        delay: const Duration(milliseconds: 120),
      );
      if (bytes.isEmpty) return null;

      final dir = await getTemporaryDirectory();
      final safeId = article.id.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
      final file = await File('${dir.path}/vaaradhi_card_$safeId.png').create();
      await file.writeAsBytes(bytes);
      return file;
    } catch (e) {
      debugPrint('[ShareService] watermark-only card failed: $e');
      return null;
    }
  }

  /// Writes the watermarked PNG into the device gallery.
  ///
  /// Android 29+ goes through MediaStore and needs no permission; 28 and
  /// below use WRITE_EXTERNAL_STORAGE, declared with maxSdkVersion="28". iOS
  /// needs add-only Photos access. gal.hasAccess/requestAccess handles the
  /// difference, so this asks only when the platform actually requires it.
  static Future<int> downloadPoster(NewsArticle article) async {
    if (_isSharing) return downloadFailed;
    _isSharing = true;
    try {
      final file = await buildDownloadFile(article);
      if (file == null) return downloadFailed;
      return await saveFileToGallery(file.path);
    } finally {
      _isSharing = false;
    }
  }

  /// Saves a local image (or video, [isVideo]) to the phone's gallery, in a
  /// "Vaaradhi" album where the OEM allows it. Returns [downloadSaved],
  /// [downloadPermissionDenied] or [downloadFailed].
  static Future<int> saveFileToGallery(String path,
      {bool isVideo = false}) async {
    Future<void> put({String? album}) => isVideo
        ? Gal.putVideo(path, album: album)
        : Gal.putImage(path, album: album);
    try {
      // On Android 10+ (API 29+), Scoped Storage lets the app save its own files
      // to MediaStore without storage permissions. On Android <= 28 or iOS,
      // check and request access if needed.
      final hasAccess = await Gal.hasAccess(toAlbum: false);
      if (!hasAccess) {
        final granted = await Gal.requestAccess(toAlbum: false);
        if (!granted) {
          return downloadPermissionDenied;
        }
      }

      // Tier 1: Try saving into the 'Vaaradhi' custom album.
      // Tier 2: If the OEM restricts custom album creation or folder ownership
      // conflicts occur on Android 13+ (e.g. MIUI/OneUI/ColorOS), seamlessly
      // fall back to saving directly to the root Pictures gallery without an album.
      try {
        await put(album: 'Vaaradhi');
        return downloadSaved;
      } catch (albumError) {
        debugPrint(
            'ShareService: Album save error ($albumError), retrying root gallery...');
        try {
          await put();
          return downloadSaved;
        } catch (fallbackError) {
          debugPrint('ShareService: Fallback save also failed: $fallbackError');
          if (fallbackError is GalException &&
              fallbackError.type == GalExceptionType.accessDenied) {
            return downloadPermissionDenied;
          }
          return downloadFailed;
        }
      }
    } on GalException catch (e) {
      debugPrint('ShareService: gallery save failed: ${e.type}');
      return e.type == GalExceptionType.accessDenied
          ? downloadPermissionDenied
          : downloadFailed;
    } catch (e) {
      debugPrint('ShareService: gallery save failed: $e');
      return downloadFailed;
    }
  }

  /// Share: the same watermarked image, with the text sent beside it through
  /// the native sheet so every social target receives both.
  static Future<bool> sharePoster(NewsArticle article) async {
    if (_isSharing) return false;
    _isSharing = true;
    try {
      final file = await generateArticleImage(article);
      final shareText = buildShareText(article);

      if (file != null) {
        await Share.shareXFiles(
          [XFile(file.path, mimeType: 'image/jpeg')],
          text: shareText,
        );
        return true;
      } else {
        await Share.share(shareText);
        return true;
      }
    } catch (e) {
      debugPrint('ShareService: poster share failed: $e');
      return false;
    } finally {
      _isSharing = false;
    }
  }

  // --- Video download --------------------------------------------------------

  static const MethodChannel _watermarkChannel =
      MethodChannel('com.vaaradhi.vaaradhi/video_watermark');

  /// The story's video as a file that can be downloaded, or null: YouTube
  /// videos (their terms forbid it) and streams (HLS / DASH) are not.
  static String? downloadableVideoUrl(NewsArticle article) {
    if (!article.isVideo) return null;
    final url = UrlNormalizer.normalize(article.effectiveVideoUrl);
    final uri = Uri.tryParse(url);
    if (uri == null || !(uri.scheme == 'http' || uri.scheme == 'https')) {
      return null;
    }
    final host = uri.host.toLowerCase();
    if (host.contains('youtube.com') || host.contains('youtu.be')) return null;
    final path = uri.path.toLowerCase();
    if (path.endsWith('.m3u8') || path.endsWith('.mpd')) return null;
    return url;
  }

  /// Downloads the story's video, stamps the Vaaradhi logo on it (on the
  /// phone, Android Media3) and saves it to the gallery. An unbranded video
  /// is never saved: if the logo cannot be added, the download fails.
  /// [onProgress] gets 0–1 while the file downloads, then null while the
  /// logo is added.
  static Future<int> downloadVideo(NewsArticle article,
      {void Function(double? progress)? onProgress}) async {
    final url = downloadableVideoUrl(article);
    if (url == null || !Platform.isAndroid) return downloadFailed;
    if (_isSharing) return downloadFailed;
    _isSharing = true;
    final dir = await getTemporaryDirectory();
    final safeId = article.id.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
    final stamp = DateTime.now().millisecondsSinceEpoch;
    final source = File('${dir.path}/vaaradhi_src_${safeId}_$stamp.mp4');
    final branded = File('${dir.path}/Vaaradhi_${safeId}_$stamp.mp4');
    try {
      await Dio().download(
        url,
        source.path,
        onReceiveProgress: (got, total) {
          if (total > 0) onProgress?.call(got / total);
        },
      );
      onProgress?.call(null);
      final out = await _watermarkChannel.invokeMethod<String>('watermark', {
        'input': source.path,
        'output': branded.path,
        'label': 'వారధి',
      });
      if (out == null || !await File(out).exists()) return downloadFailed;
      return await saveFileToGallery(out, isVideo: true);
    } catch (e) {
      debugPrint('[ShareService] video download failed: $e');
      return downloadFailed;
    } finally {
      _isSharing = false;
      for (final f in [source, branded]) {
        try {
          if (await f.exists()) await f.delete();
        } catch (_) {}
      }
    }
  }

  /// Shares plain text or deep links via native share sheet.
  static Future<void> shareText(String text, {String? subject}) async {
    try {
      await Share.share(text, subject: subject);
    } catch (e) {
      debugPrint('Error sharing text: $e');
    }
  }
}
