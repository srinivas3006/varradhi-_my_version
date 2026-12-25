import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/controllers/ugc_controller.dart';
import 'package:vaaradhi/models/category.dart';
import 'package:vaaradhi/screens/create_post_screen.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/theme/app_theme.dart';

class FormFixtureController extends UgcController {
  @override
  Future<bool> resumeUnfinishedUpload() async => false;
  @override
  Future<void> loadCategories() async {}
  @override
  List<Category> get categories => [
        for (final (slug, name) in [
          ('local', 'స్థానిక వార్తలు'),
          ('education', 'విద్య'),
          ('community', 'గ్రామీణ ప్రాంతాల అభివృద్ధి విశేషాలు'),
          ('sports', 'Sports')
        ])
          Category(
              id: slug,
              name: name,
              slug: slug,
              icon: '',
              order: 0,
              isActive: true),
      ];
  @override
  bool get hasGpsFix => true;
  @override
  String get locationLabel => 'సూర్యాపేట, చివ్వెంల మండలం, తెలంగాణ';
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const phase = String.fromEnvironment('CAPTURE_PHASE', defaultValue: 'after');
  setUpAll(() async {
    await (FontLoader('Mandali')
          ..addFont(rootBundle.load('assets/fonts/Mandali-Regular.ttf')))
        .load();
    await (FontLoader('MaterialIcons')
          ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf')))
        .load();
  });
  for (final width in (phase == 'before' ? [393.0] : [320.0, 393.0, 480.0])) {
    for (final dark in (phase == 'before' ? [false] : [false, true])) {
      testWidgets('creator form $width dark=$dark labels actions and keyboard',
          (t) async {
        SharedPreferences.setMockInitialValues({});
        AppState.instance.isLoggedIn = true;
        AppState.instance.isReporter = true;
        AppState.instance.ugcMobileVerified = false;
        final c = FormFixtureController();
        addTearDown(c.dispose);
        await t.binding.setSurfaceSize(Size(width, 852));
        addTearDown(() => t.binding.setSurfaceSize(null));
        await t.pumpWidget(MaterialApp(
            builder: (context, child) => MediaQuery(
                data: MediaQuery.of(context).copyWith(
                    textScaler: TextScaler.linear(width == 320 ? 1.6 : 1)),
                child: child!),
            theme: (dark ? AppTheme.dark('Test') : AppTheme.light('Test'))
                .copyWith(
                    textTheme: ThemeData(
                            brightness:
                                dark ? Brightness.dark : Brightness.light,
                            fontFamily: 'Mandali')
                        .textTheme),
            home: RepaintBoundary(
                key: const Key('form-capture'),
                child: CreatePostScreen(controller: c))));
        await t.pumpAndSettle();
        Future<void> capture(String name) async {
          if (width != 393 || dark) return;
          await t.runAsync(() async {
            final boundary = t.renderObject<RenderRepaintBoundary>(
                find.byKey(const Key('form-capture')));
            final image = await boundary.toImage();
            final bytes =
                await image.toByteData(format: ui.ImageByteFormat.png);
            final file =
                File('build/reports/creator-form-redesign/$phase-$name.png');
            file.parent.createSync(recursive: true);
            file.writeAsBytesSync(bytes!.buffer.asUint8List());
            image.dispose();
          });
        }

        await capture('top');
        if (phase == 'after') {
          expect(t.takeException(), isNull);
          final fields = find.byType(TextField);
          expect(fields, findsNWidgets(2));
          expect(t.widget<TextField>(fields.at(0)).maxLength, 60);
          expect(t.widget<TextField>(fields.at(1)).maxLength, 500);
          await t
              .ensureVisible(find.byKey(const Key('ugc_category_education')));
          await t.tap(find.byKey(const Key('ugc_category_education')));
          await t.pumpAndSettle();
          expect(c.category, 'education');
          await t.tap(find.byKey(const Key('ugc_category_local')));
          await t.pumpAndSettle();
          expect(c.category, 'local',
              reason: 'Selection remains single category');
        }
        await t.ensureVisible(find.byKey(const Key('ugc_submit_label')));
        await t.pumpAndSettle();
        await capture('bottom');
        if (phase == 'after') {
          final english = find.byKey(const Key('ugc_language_en'));
          await t.ensureVisible(english);
          await t.tap(english);
          await t.pumpAndSettle();
          expect(c.language, 'en');
          final description = find.byType(TextField).at(1);
          await t.ensureVisible(description);
          await t.enterText(description, 'వార్త పూర్తి వివరాలు');
          await t.pumpAndSettle();
          expect(c.description, 'వార్త పూర్తి వివరాలు');
          t.view.viewInsets = const FakeViewPadding(bottom: 300);
          addTearDown(t.view.resetViewInsets);
          await t.pumpAndSettle();
          await t.ensureVisible(description);
          expect(t.takeException(), isNull);
          t.view.resetViewInsets();
          await t.pumpAndSettle();
        }
        await t.pumpWidget(const SizedBox.shrink());
        await t.pumpAndSettle();
      });
    }
  }
}
