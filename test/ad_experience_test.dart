import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:cached_network_image/cached_network_image.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/core/ads/ad_placement.dart';
import 'package:vaaradhi/core/ads/ad_request_context.dart';
import 'package:vaaradhi/core/network/dio_client.dart';
import 'package:vaaradhi/models/ad_banner.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/theme/app_theme.dart';
import 'package:vaaradhi/widgets/ads/ad_presentation.dart';
import 'package:vaaradhi/widgets/ads/ad_banner_widget.dart';
import 'package:vaaradhi/widgets/ads/floating_three_d_ad.dart';
import 'package:vaaradhi/widgets/ads/ad_viewability_detector.dart';
import 'package:vaaradhi/widgets/ads/native_ad_card.dart';
import 'package:vaaradhi/widgets/ads/sponsored_spotlight_ad_card.dart';
import 'package:vaaradhi/widgets/ads/unified_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/spotlight_ad_page.dart';
import 'package:vaaradhi/widgets/ads/immersive_ad_page.dart';
import 'package:vaaradhi/widgets/ads/box_ad_widget.dart';
import 'package:vaaradhi/widgets/ads/local_listing_ad_widget.dart';

const formats = [
  'banner',
  'box',
  'three_d',
  'interstitial',
  'native',
  'video',
  'poster',
  'sponsored_card',
  'breaking_strip',
  'local_listing',
  'full_screen',
  'bottom_sticky'
];
const zones = [
  'feed',
  'article',
  'splash',
  'search',
  'home_top',
  'category',
  'ugc_feed',
  'video_feed',
  'article_end'
];
const fixtureUrl = 'https://fixture.invalid/creative.png';
const reportDir = 'build/reports/ad-experience';
int serial = 0;

AdBanner offer(String type, String zone, {String? destination}) => AdBanner(
      id: 'fixture-${serial++}',
      title: 'వారధి వ్యాపార ప్రకటన • A long supplied advertiser headline',
      imageUrl: fixtureUrl,
      destinationUrl: destination ?? 'https://advertiser.invalid/offer',
      adType: type,
      placementZone: zone,
      targetScope: 'global',
      displayFrequency: 5,
      ctr: 0,
      area: 'తెలంగాణ • Saved district',
      trackingVersion: 2,
      exposureId: 'exposure-$serial',
      exposureExpiresAt: DateTime.now().add(const Duration(minutes: 5)),
      deliveryDeviceId: AppState.instance.deviceId,
      deliveryContextKey: AdRequestContext.key,
    );

class TraceApi implements HttpClientAdapter {
  final calls = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? body,
      Future<void>? cancel) async {
    calls.add(options);
    return ResponseBody.fromString(
        jsonEncode({
          'data': {
            'recorded': true,
            'destination_url': 'https://advertiser.invalid/bound'
          },
          'meta': {},
          'errors': null
        }),
        200,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType]
        });
  }

  @override
  void close({bool force = false}) {}
}

Widget page(Widget child,
        {Brightness brightness = Brightness.light,
        double scale = 1,
        bool reduced = true,
        bool scroll = true}) =>
    MaterialApp(
      theme: (brightness == Brightness.dark
              ? AppTheme.dark('Test')
              : AppTheme.light('Test'))
          .copyWith(
              textTheme: ThemeData(brightness: brightness)
                  .textTheme
                  .apply(fontFamily: 'Mandali')),
      home: Builder(
          builder: (context) => MediaQuery(
                data: MediaQuery.of(context).copyWith(
                    disableAnimations: reduced,
                    textScaler: TextScaler.linear(scale)),
                child: Scaffold(
                    body: RepaintBoundary(
                        key: const Key('capture'),
                        child: scroll
                            ? SingleChildScrollView(child: child)
                            : child)),
              )),
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late ui.Image creative;
  late HttpClientAdapter previous;
  late TraceApi api;
  final rows = <String>[
    'format,zone,existing_filter_allows,surface,status,device_status'
  ];
  setUpAll(() async {
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
    // Offline test artwork only. Production continues to use delivered media.
    final recorder = ui.PictureRecorder();
    final canvas = Canvas(recorder);
    canvas.drawRect(const Rect.fromLTWH(0, 0, 600, 750),
        Paint()..color = const Color(0xFFECE7DE));
    canvas.drawRect(const Rect.fromLTWH(30, 30, 540, 300),
        Paint()..color = const Color(0xFF184E4A));
    canvas.drawCircle(
        const Offset(300, 200), 90, Paint()..color = const Color(0xFFE6B66B));
    final text = TextPainter(
        textDirection: TextDirection.ltr,
        text: const TextSpan(
            text: 'CREATIVE FIXTURE\nSupplied artwork\nNo production inventory',
            style: TextStyle(
                fontFamily: 'Mandali',
                color: Color(0xFF184E4A),
                fontSize: 30,
                height: 1.6)))
      ..layout(maxWidth: 530);
    text.paint(canvas, const Offset(35, 390));
    creative = await recorder.endRecording().toImage(600, 750);
    Directory(reportDir).createSync(recursive: true);
  });
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.deviceId = 'presentation-test-install';
    AppState.instance.authToken = null;
    AppState.instance.hasValidLocation = false;
    api = TraceApi();
    previous = ApiClient.instance.dio.httpClientAdapter;
    ApiClient.instance.dio.httpClientAdapter = api;
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    PaintingBinding.instance.imageCache.putIfAbsent(
        const CachedNetworkImageProvider(fixtureUrl),
        () => OneFrameImageStreamCompleter(
            Future.value(ImageInfo(image: creative.clone()))));
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'),
            (_) async => true);
  });
  tearDown(() {
    ApiClient.instance.dio.httpClientAdapter = previous;
  });
  tearDownAll(() {
    creative.dispose();
    File('$reportDir/format-zone-matrix.csv')
        .writeAsStringSync('${rows.join('\n')}\n');
  });

  for (final zone in zones) {
    testWidgets('existing compatibility and presentation: $zone', (t) async {
      await t.binding.setSurfaceSize(const Size(390, 844));
      addTearDown(() => t.binding.setSurfaceSize(null));
      const limited = {
        'home_top': ['banner', 'breaking_strip'],
        'category': ['banner', 'box', 'native', 'video'],
        'ugc_feed': ['native', 'banner', 'box'],
        'video_feed': ['video', 'banner'],
        'article_end': ['banner', 'box', 'native'],
      };
      for (final format in formats) {
        final ad = offer(format, zone);
        final allowed = limited[zone]?.contains(format) ?? true;
        expect(AdPlacement.supports(zone, ad), allowed,
            reason: '$format/$zone');
        final immersive = format == 'interstitial' || format == 'full_screen';
        if (!allowed ||
            (zone == 'article' && format != 'banner') ||
            zone == 'splash' ||
            (zone == 'search' && immersive)) {
          rows.add(
              '$format,$zone,$allowed,existing_host,${!allowed ? 'CURRENTLY_UNSUPPORTED' : zone == 'splash' ? 'IMPLEMENTED_NOT_FULLY_VERIFIED' : 'NOT_APPLICABLE'},UNVERIFIED');
          continue;
        }
        final child = immersive
            ? SponsoredSpotlightAdCard(
                ad: ad, placementZone: zone, active: false, onClose: () {})
            : UnifiedAdWidget(ad: ad, placementZone: zone, active: false);
        await t.pumpWidget(page(child, scroll: !immersive));
        await t.pump();
        await t.pump(const Duration(milliseconds: 250));
        expect(t.takeException(), isNull, reason: '$format/$zone');
        expect(find.byType(AdMediaPlaceholder), findsNothing,
            reason: 'fixture must actually decode');
        rows.add(
            '$format,$zone,true,${immersive ? 'immersive' : 'inline'},VERIFIED_WIDGET_ONLY,UNVERIFIED');
        await t.pumpWidget(const SizedBox());
      }
      expect(api.calls, isEmpty,
          reason: 'inactive adjacent pages must not emit telemetry');
    });
  }

  for (final width in <double>[320, 360, 393, 412, 480, 768]) {
    for (final brightness in Brightness.values) {
      testWidgets(
          'all formats: ${brightness.name}, width $width and large text',
          (t) async {
        await t.binding.setSurfaceSize(Size(width, 900));
        addTearDown(() => t.binding.setSurfaceSize(null));
        for (final format in formats) {
          final ad = offer(format, 'feed');
          await t.pumpWidget(page(
              SpotlightAdPage(
                  ad: ad,
                  active: false,
                  content: const Material(
                      child: Center(child: Text('Existing news content'))),
                  exposureKey: 'spotlight-${ad.id}',
                  onClose: () {}),
              brightness: brightness,
              scale: 2,
              scroll: false));
          await t.pump();
          await t.pump(const Duration(milliseconds: 250));
          expect(t.takeException(), isNull, reason: format);
          final immersive =
              const ['full_screen', 'interstitial', 'video'].contains(format);
          expect(find.byType(SponsoredSpotlightAdCard),
              immersive ? findsOneWidget : findsNothing,
              reason: '$format must use its intended Spotlight renderer');
          if (format == 'three_d' || format == 'poster') {
            expect(find.byType(ImmersiveAdPage), findsOneWidget);
          } else if (format == 'box') {
            expect(find.byType(BoxAdWidget), findsOneWidget);
          } else if (format == 'local_listing') {
            expect(find.byType(LocalListingAdWidget), findsOneWidget);
          } else if (!immersive && format != 'bottom_sticky') {
            expect(find.byType(UnifiedAdWidget), findsOneWidget,
                reason: '$format must retain its specialized layout');
          }
          await t.pumpWidget(const SizedBox());
        }
      });
    }
  }

  testWidgets('floating close target stays inside the host and closes once',
      (t) async {
    var closes = 0;
    await t.pumpWidget(page(AdActivityScope(
        active: false,
        child: FloatingThreeDAd(
            ad: offer('three_d', 'feed'), onClose: () => closes++))));
    await t.pump(const Duration(milliseconds: 800));
    final target = find.byKey(const Key('floating_3d_close'));
    expect(t.getSize(target), const Size(48, 48));
    final host = t.getRect(find.byType(FloatingThreeDAd));
    final bounds = t.getRect(target);
    expect(host.contains(bounds.topLeft), isTrue);
    expect(host.contains(bounds.bottomRight - const Offset(.1, .1)), isTrue);
    await t.tapAt(bounds.topLeft + const Offset(2, 2));
    expect(closes, 1);
    expect(api.calls, isEmpty);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('ad details omit action buttons with or without a destination',
      (t) async {
    for (final destination in ['https://example.com/offer', '']) {
      await t.pumpWidget(page(AdCardDetails(
          ad: offer('native', 'feed', destination: destination),
          onTap: () {})));
      expect(find.byType(FilledButton), findsNothing);
      expect(find.text('Learn more'), findsNothing);
    }
  });

  testWidgets('article banner respects its existing 64 pixel host', (t) async {
    final ad = offer('banner', 'article');
    await t.pumpWidget(page(AdActivityScope(
        active: false,
        child: ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 64),
            child: AdBannerWidget(ad: ad, placementZone: 'article')))));
    await t.pump();
    expect(t.takeException(), isNull);
    expect(
        t.getSize(find.byType(AdBannerWidget)).height, lessThanOrEqualTo(64));
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('3D motion leaves feed gestures and settlement with the pager',
      (t) async {
    final controller = PageController();
    await t.pumpWidget(page(
        PageView(
            controller: controller,
            scrollDirection: Axis.vertical,
            children: [
              AdPerspective(child: Container(color: Colors.blue)),
              const Text('Next story')
            ]),
        reduced: false,
        scroll: false));
    await t.fling(find.byType(PageView), const Offset(0, -500), 1200);
    await t.pumpAndSettle();
    expect(controller.page, 1);
    await t.pumpWidget(const SizedBox());
    controller.dispose();
  });

  testWidgets(
      'painting, viewability, theme rebuild and creative tap preserve the v2 event sequence',
      (t) async {
    final ad = offer('native', 'feed');
    await t.binding.setSurfaceSize(const Size(500, 1100));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await t.pumpWidget(page(NativeAdCard(ad: ad)));
    await t.pump();
    await t.pump(const Duration(milliseconds: 10));
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls.where((c) => c.data['event_type'] == 'impression'),
        hasLength(1));
    expect(api.calls.where((c) => c.data['event_type'] == 'viewability'),
        hasLength(1));
    await t.pumpWidget(page(NativeAdCard(ad: ad), brightness: Brightness.dark));
    await t.pump(const Duration(seconds: 2));
    expect(find.byType(FilledButton), findsNothing);
    await t.tap(find.byType(InkWell).first);
    await t.pump();
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 20));
    }
    expect(api.calls.map((c) => c.path), [
      '/api/v1/ads/event/',
      '/api/v1/ads/event/',
      '/api/v1/ads/click-through/'
    ]);
    expect(api.calls.first.data, {
      'tracking_version': 2,
      'ad_id': ad.id,
      'exposure_id': ad.exposureId,
      'placement_zone': 'feed',
      'event_type': 'impression'
    });
    expect(api.calls.last.data, {'exposure_id': ad.exposureId});
    File('$reportDir/presentation-event-trace.json').writeAsStringSync(
        jsonEncode(api.calls
            .map((c) => {'path': c.path, 'payload': c.data})
            .toList()));
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('capture real widget fixture screenshots for twelve formats',
      (t) async {
    await t.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => t.binding.setSurfaceSize(null));
    for (final brightness in Brightness.values) {
      for (final format in formats) {
        final ad = offer(format, 'feed');
        final immersive = format == 'interstitial' || format == 'full_screen';
        await t.pumpWidget(page(
            immersive
                ? SponsoredSpotlightAdCard(
                    ad: ad, active: false, onClose: () {})
                : UnifiedAdWidget(ad: ad, active: false),
            scroll: !immersive,
            brightness: brightness));
        await t.pump();
        await t.pump(const Duration(milliseconds: 250));
        final boundary = t.renderObject<RenderRepaintBoundary>(
            find.byKey(const Key('capture')));
        await t.runAsync(() async {
          final image = await boundary.toImage(pixelRatio: 1);
          final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
          File('$reportDir/${brightness.name}-$format.png')
              .writeAsBytesSync(bytes!.buffer.asUint8List());
          image.dispose();
        });
        await t.pumpWidget(const SizedBox());
      }
    }
  });
}
