import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player_platform_interface/video_player_platform_interface.dart';
import 'package:vaaradhi/models/ugc_draft.dart';
import 'package:vaaradhi/models/reporter_post.dart';
import 'package:vaaradhi/screens/create_post_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/theme/app_theme.dart';
import 'package:vaaradhi/widgets/bottom_nav_bar.dart';
import 'package:vaaradhi/widgets/ugc/creator_form_ui.dart';
import 'create_post_ui_test.dart' show FormFixtureController;
import 'ad_phase2_video_test.dart' show ControlledPlayer;

class AcceptanceController extends FormFixtureController {
  List<String> photos = [], videos = [];
  int photoCalls = 0, videoCalls = 0;
  bool busy = false;
  String? failure;
  @override
  List<String> get selectedImagePaths => photos;
  @override
  List<String> get selectedVideoPaths => videos;
  @override
  String? get selectedVideoPath => videos.firstOrNull;
  @override
  bool get isSubmittingOrUploading => busy;
  @override
  UgcUploadStatus get status => busy ? UgcUploadStatus.uploading : UgcUploadStatus.idle;
  @override
  double get uploadProgress => .45;
  @override
  String? get errorMessage => failure;
  @override
  Future<void> pickPhotosFromGallery() async { photoCalls++; }
  @override
  Future<void> pickVideoFromGallery() async { videoCalls++; }
  @override
  void clearMedia() { photos = []; videos = []; notifyListeners(); }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    await (FontLoader('Mandali')..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf'))).load();
    await (FontLoader('MaterialIcons')..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf'))).load();
  });
  Future<void> capture(WidgetTester t, String name) async {
    await t.runAsync(() async {
      final image = await t.renderObject<RenderRepaintBoundary>(find.byKey(const Key('acceptance-capture'))).toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      final f = File('build/reports/creator-form-acceptance/widget/$name.png');
      f.parent.createSync(recursive: true);
      f.writeAsBytesSync(bytes!.buffer.asUint8List()); image.dispose();
    });
  }
  Widget host(AcceptanceController c, bool dark, double scale) => MaterialApp(
    theme: (dark ? AppTheme.dark('Test') : AppTheme.light('Test')).copyWith(
      textTheme: ThemeData(brightness: dark ? Brightness.dark : Brightness.light, fontFamily: 'Mandali').textTheme),
    builder: (context, child) => MediaQuery(data: MediaQuery.of(context).copyWith(
      textScaler: TextScaler.linear(scale), padding: const EdgeInsets.only(top: 24,bottom: 24),
      disableAnimations: true), child: child!),
    home: RepaintBoundary(key: const Key('acceptance-capture'), child: Scaffold(
      body: CreatePostScreen(controller: c), bottomNavigationBar: BottomNavBar(currentIndex: 2,onTap: (_) {}))));
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    AppState.instance.isLoggedIn = true; AppState.instance.isReporter = true;
    AppState.instance.ugcMobileVerified = false;
  });
  for (final width in [320.0,360.0,393.0,412.0,480.0]) {
    for (final dark in [false,true]) {
      testWidgets('acceptance width=$width dark=$dark large text nav keyboard', (t) async {
        final c=AcceptanceController(); addTearDown(c.dispose);
        await t.binding.setSurfaceSize(Size(width,900)); addTearDown(() => t.binding.setSurfaceSize(null));
        await t.pumpWidget(host(c,dark,1.6)); await t.pumpAndSettle();
        expect(t.takeException(),isNull);
        if (!dark) await capture(t,'width-${width.toInt()}');
        await t.ensureVisible(find.byKey(const Key('ugc_submit_button'))); await t.pumpAndSettle();
        final submit=t.getRect(find.byKey(const Key('ugc_submit_button')));
        final post=t.getRect(find.byKey(const Key('nav_post_button')));
        expect(submit.bottom,lessThanOrEqualTo(post.top));
        await t.tap(find.byKey(const Key('ugc_submit_button'))); await t.pump();
        expect(find.text('దయచేసి వార్తకు శీర్షికను నమోదు చేయండి.'),findsOneWidget);
        if (width==393&&!dark) await capture(t,'validation-empty-title');
        final fields=find.byType(TextField);
        await t.ensureVisible(fields.at(0));
        await t.enterText(fields.at(0),'A'*70); await t.pumpAndSettle();
        expect(c.title.length,60);
        await t.ensureVisible(fields.at(1)); await t.enterText(fields.at(1),'B'*520); await t.pumpAndSettle();
        expect(c.description.length,500);
        t.view.viewInsets=const FakeViewPadding(bottom:600); addTearDown(t.view.resetViewInsets);
        await t.pumpAndSettle(); await t.ensureVisible(find.byKey(const Key('ugc_submit_button'))); await t.pumpAndSettle();
        expect(t.getRect(find.byKey(const Key('ugc_submit_button'))).bottom,lessThanOrEqualTo(t.getRect(find.byKey(const Key('nav_post_button'))).top));
        if (width==393&&!dark) await capture(t,'keyboard-open');
        t.view.resetViewInsets(); await t.pumpAndSettle();
        await t.ensureVisible(find.byKey(const Key('ugc_language_en'))); await t.tap(find.byKey(const Key('ugc_language_en'))); await t.pumpAndSettle();
        expect(c.language,'en'); expect(c.title.length,60); expect(c.description.length,500);
        expect(t.takeException(),isNull);
        await t.pumpWidget(const SizedBox.shrink()); await t.pumpAndSettle();
      });
    }
  }
  testWidgets('media callbacks previews replacement busy failure and trust', (t) async {
    final c=AcceptanceController(); addTearDown(c.dispose);
    await t.binding.setSurfaceSize(const Size(393,900)); addTearDown(() => t.binding.setSurfaceSize(null));
    final previous=VideoPlayerPlatform.instance;
    VideoPlayerPlatform.instance=ControlledPlayer(const Size(1080,1920));
    addTearDown(() => VideoPlayerPlatform.instance=previous);
    await t.pumpWidget(host(c,false,1)); await t.pumpAndSettle();
    await capture(t,'photo-empty');
    await t.tap(find.byType(CreatorUploadPrompt)); await t.pumpAndSettle();
    await t.tap(find.text('గ్యాలరీ నుండి ఫోటో ఎంచుకోండి')); await t.pumpAndSettle(); expect(c.photoCalls,1);
    c.photos=['build/reports/ad-aspect-audit-20261126/fixtures/native.png']; c.notifyListeners();
    await t.pumpAndSettle(); await capture(t,'photo-attached');
    c.photos=['build/reports/ad-aspect-audit-20261126/fixtures/box.png']; c.notifyListeners();
    await t.pumpAndSettle(); await capture(t,'photo-replaced');
    await t.tap(find.byTooltip('Remove all media')); await t.pumpAndSettle(); expect(c.photos,isEmpty);
    await capture(t,'media-removed');
    await t.tap(find.text('వీడియో వార్త')); await t.pumpAndSettle();
    expect(c.type,PostType.video); await capture(t,'video-empty');
    await t.tap(find.byType(CreatorUploadPrompt)); await t.pumpAndSettle();
    await t.tap(find.text('గ్యాలరీ నుండి వీడియోలు ఎంచుకోండి')); await t.pumpAndSettle(); expect(c.videoCalls,1);
    c.videos=['build/reports/ad-aspect-audit-20261126/fixtures/video_portrait.mp4']; c.notifyListeners();
    await t.pumpAndSettle(); await capture(t,'video-attached-controlled-player');
    await t.ensureVisible(find.byKey(const Key('ugc_submit_button'))); await t.pumpAndSettle();
    c.busy=true; c.notifyListeners(); await t.pump(const Duration(milliseconds:400));
    expect(t.widget<ElevatedButton>(find.byKey(const Key('ugc_submit_button'))).onPressed,isNull);
    await capture(t,'upload-loading');
    c.busy=false; c.failure='Controlled upload failure. Retry your existing submission.'; c.notifyListeners();
    await t.pumpAndSettle(); await t.ensureVisible(find.byKey(const Key('ugc_submit_button'))); await t.pumpAndSettle();
    await capture(t,'upload-failure');
    expect(t.takeException(),isNull);
    await t.pumpWidget(const SizedBox.shrink()); await t.pumpAndSettle();
  });
}
