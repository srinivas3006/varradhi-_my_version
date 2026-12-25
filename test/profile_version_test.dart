import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:vaaradhi/screens/profile_tab.dart';

void main() {
  for (final (version, build, expected) in [
    ('1.8.7', '26', 'వారధి న్యూస్ v1.8.7 (26)'),
    ('2.3.4', '91', 'వారధి న్యూస్ v2.3.4 (91)'),
    ('2.3.4', '', 'వారధి న్యూస్ v2.3.4'),
    ('', '', 'వారధి న్యూస్'),
  ]) {
    testWidgets('Profile footer uses installed version $version build $build',
        (tester) async {
      SharedPreferences.setMockInitialValues({});
      PackageInfo.setMockInitialValues(
        appName: 'Vaaradhi',
        packageName: 'com.varadhi',
        version: version,
        buildNumber: build,
        buildSignature: '',
      );
      tester.view.physicalSize = const Size(1080, 2400);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester
          .pumpWidget(const MaterialApp(home: Scaffold(body: ProfileTab())));
      await tester.pump();
      final footer = find.byKey(const Key('profile_version'));
      await tester.scrollUntilVisible(footer, 350);
      await tester.pump();
      expect(tester.widget<Text>(footer).data, expected);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump(const Duration(minutes: 1));
    });
  }
}
