import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:image/image.dart' as img;
import 'package:vaaradhi/models/news_article.dart';
import 'package:vaaradhi/utils/share_service.dart';
import 'package:vaaradhi/widgets/smart_fit_image.dart';

const output = String.fromEnvironment('EXPORT_DIR',
    defaultValue: 'build/reports/share-photos-43');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const url = 'https://example.invalid/slow-photo.jpg';
  final article = NewsArticle.fromJson({
    'id': 'offline-photo',
    'title': 'వారధి వార్తలు',
    'summary': 'చిత్రంతో వార్తను పంచుకోండి',
    'image_url': url,
    'published_at': '2026-12-13T12:00:00Z',
  });
  setUp(() {
    ShareService.clearMadeCards();
    Directory(output).createSync(recursive: true);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/path_provider'),
            (_) async => Directory(output).absolute.path);
  });

  testWidgets(
      'next story reuses a decoded photo and hands the ready JPEG to the share sheet',
      (t) async {
    await t.pumpWidget(const MaterialApp(home: SizedBox()));
    const channel = MethodChannel('dev.fluttercommunity.plus/share');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final requests = <MethodCall>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      requests.add(call);
      return '';
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final result = await t.runAsync(() async {
      final cache = PaintingBinding.instance.imageCache;
      final key = await SmartFitImage.providerFor(url)
          .obtainKey(ImageConfiguration.empty);
      cache.evict(key);
      await ShareService.prepareNextShare(article);
      expect(ShareService.isShareReady(article), isFalse);
      expect(cache.statusForKey(key).tracked, isFalse);

      final recorder = ui.PictureRecorder();
      Canvas(recorder).drawColor(const Color(0xff1166bc), BlendMode.src);
      final picture = recorder.endRecording();
      final photo = await picture.toImage(960, 540);
      picture.dispose();
      final stream = cache.putIfAbsent(
          key,
          () => OneFrameImageStreamCompleter(
              Future.value(ImageInfo(image: photo))))!;
      final decoded = Completer<void>();
      final listener = ImageStreamListener((info, _) {
        info.dispose();
        decoded.complete();
      });
      stream.addListener(listener);
      await decoded.future;
      await ShareService.prepareNextShare(article);
      expect(ShareService.isShareReady(article), isTrue);
      final file = (await ShareService.generateArticleImage(article))!;
      final modified = await file.lastModified();
      stream.removeListener(listener);
      cache.evict(key);
      expect(requests, isEmpty);

      final elapsed = Stopwatch()..start();
      await Future.wait(
          [ShareService.shareNow(article), ShareService.shareNow(article)]);
      elapsed.stop();
      debugPrint(
          'Ready JPEG to mock share sheet: ${elapsed.elapsedMilliseconds} ms');
      expect(requests.single.method, 'share');
      expect(requests.single.arguments['paths'], [file.path]);
      expect(requests.single.arguments['text'],
          ShareService.buildShareText(article));
      expect(await file.lastModified(), modified);
      return true;
    });
    expect(result, isTrue);
  });

  testWidgets('a decoded feed photo avoids waiting for a stalled detail URL',
      (t) async {
    await t.pumpWidget(const MaterialApp(home: SizedBox()));
    final detail = NewsArticle.fromJson({
      'id': article.id,
      'title': article.title,
      'image_url': 'https://example.invalid/detail-stalled.jpg',
      'published_at': '2026-12-13T12:00:00Z',
    });
    final result = await t.runAsync(() async {
      final cache = PaintingBinding.instance.imageCache;
      final primary = await SmartFitImage.providerFor(detail.imageUrl)
          .obtainKey(ImageConfiguration.empty);
      final backup = await SmartFitImage.providerFor(url)
          .obtainKey(ImageConfiguration.empty);
      final stalled = Completer<ImageInfo>();
      cache.evict(primary);
      cache.evict(backup);
      cache.putIfAbsent(
          primary, () => OneFrameImageStreamCompleter(stalled.future));
      final recorder = ui.PictureRecorder();
      Canvas(recorder).drawColor(const Color(0xff1166bc), BlendMode.src);
      final picture = recorder.endRecording();
      final photo = await picture.toImage(160, 90);
      picture.dispose();
      cache.putIfAbsent(
          backup,
          () => OneFrameImageStreamCompleter(
              Future.value(ImageInfo(image: photo))));
      await Future<void>.delayed(Duration.zero);
      try {
        expect(cache.statusForKey(primary).pending, isTrue);
        await ShareService.prepareShare(detail, fallback: article)
            .timeout(const Duration(seconds: 10));
        final file =
            await ShareService.generateArticleImage(detail, fallback: article);
        expect(file, isNotNull);
        expect(cache.statusForKey(primary).pending, isTrue);
        final image = img.decodeJpg(await file!.readAsBytes())!;
        final pixel = image.getPixel(800, 320);
        expect(pixel.b, greaterThan(pixel.r));
      } finally {
        stalled.complete(ImageInfo(image: photo.clone()));
        cache.evict(primary);
        cache.evict(backup);
      }
      return true;
    });
    expect(result, isTrue);
  });

  testWidgets('Android sends only the selected RGBA bytes to the JPEG worker',
      (t) async {
    const channel = MethodChannel('com.varadhi/share_jpeg');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async {
      expect(call.method, 'encode');
      expect(call.arguments['width'], 1600);
      expect(call.arguments['height'], 1);
      final pixels = call.arguments['rgba'] as Uint8List;
      expect(pixels.length, 6400);
      expect(pixels.first, 123);
      return Uint8List.fromList([255, 216, 255, 217]);
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final bytes = Uint8List(6404)..[4] = 123;
    expect(
        await ShareService.compressCard(
            1600, 1, ByteData.sublistView(bytes, 4)),
        [255, 216, 255, 217]);
  });

  testWidgets('delayed reader frame is present in both exported JPEGs',
      (t) async {
    await t.pumpWidget(const MaterialApp(home: SizedBox()));
    final result = await t.runAsync(() async {
      final recorder = ui.PictureRecorder();
      final canvas = Canvas(recorder);
      canvas.drawColor(const Color(0xff1166bc), BlendMode.src);
      canvas.drawRect(const Rect.fromLTWH(480, 0, 480, 540),
          Paint()..color = const Color(0xffc53218));
      final picture = recorder.endRecording();
      final photo = await picture.toImage(960, 540);
      picture.dispose();
      final key = await SmartFitImage.providerFor(url)
          .obtainKey(ImageConfiguration.empty);
      final failed = Completer<ImageInfo>();
      final cache = PaintingBinding.instance.imageCache;
      cache.putIfAbsent(key, () => OneFrameImageStreamCompleter(failed.future));
      final firstAttempt = ShareService.prepareShare(article);
      await Future<void>.delayed(const Duration(milliseconds: 100));
      failed.completeError(StateError('Offline'));
      await firstAttempt;
      expect(ShareService.isShareReady(article), isFalse);
      cache.evict(key);
      final gate = Completer<ImageInfo>();
      PaintingBinding.instance.imageCache
          .putIfAbsent(key, () => OneFrameImageStreamCompleter(gate.future));
      final preparing = ShareService.prepareShare(article);
      final sharing = ShareService.generateArticleImage(article);
      await Future<void>.delayed(const Duration(milliseconds: 350));
      expect(ShareService.isShareReady(article), isFalse);
      gate.complete(ImageInfo(image: photo));
      await preparing;
      final share = await sharing;
      expect(ShareService.isShareReady(article), isTrue);
      expect((await ShareService.generateArticleImage(article))?.path,
          share?.path);
      final download = await ShareService.buildDownloadFile(article);
      for (final entry in [(share, 1600), (download, 1080)]) {
        final file = entry.$1!;
        final jpeg = img.decodeJpg(await file.readAsBytes())!;
        expect(jpeg.width, entry.$2);
        final y = jpeg.width ~/ 4;
        final left = jpeg.getPixel(jpeg.width ~/ 4, y);
        final right = jpeg.getPixel(jpeg.width * 3 ~/ 4, y);
        expect(left.b - left.r, greaterThan(100));
        expect(right.r - right.b, greaterThan(100));
      }
      return true;
    });
    expect(result, isTrue);
  });
}
