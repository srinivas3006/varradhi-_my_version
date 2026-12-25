import base64
import json
from pathlib import Path

assets = Path('build/reports/ads-four-face-integration-20261202/rotation/assets')
data = {name: base64.b64encode((assets / f'{name}.png').read_bytes()).decode()
        for name in ('front', 'right', 'back', 'left', 'fallback')}
prefix = """import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:visibility_detector/visibility_detector.dart';
import 'package:vaaradhi/state/app_state.dart';
import 'package:vaaradhi/widgets/ads/four_face_ad_surface.dart';
import 'four_face_test_fixtures.dart';
"""
body = """
void main() {
  WidgetsFlutterBinding.ensureInitialized();
  AppState.instance.deviceId = 'isolated-four-face-emulator';
  VisibilityDetectorController.instance.updateInterval = Duration.zero;
  runApp(MaterialApp(debugShowCheckedModeBanner: false, home: Scaffold(
    body: FourFaceAdSurface(ad: boundFourFaceAd(exposure: 'synthetic-native-four-face'),
      immersive: true, imageLoader: (url, key, w, h) async =>
        MemoryImage(base64Decode(synthetic[Uri.parse(url).pathSegments.last.split('.').first]!))))));
}
"""
Path('tools/four_face_emulator.dart').write_text(prefix + 'final synthetic = ' + json.dumps(data) + ';\n' + body)
