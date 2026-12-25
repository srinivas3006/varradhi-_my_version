@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
if not exist android\key.properties (
  echo Release signing is required.
  exit /b 1
)
findstr /b /l /c:"version: 1.8.7+26" pubspec.yaml >nul || exit /b 1
set "FLAGS=--dart-define=VAARADHI_ARC_FLEX=true --dart-define=GROWTH_PLAY_PROJECT=730020121705 --dart-define-from-file=config/ads.production.json"
call flutter test %FLAGS% --dart-define=CHECK_ARC_TEST_BUILD=true test/arc_flex_test.dart || exit /b 1
call flutter build apk --release %FLAGS% --obfuscate --split-debug-info=build/arc-flex-test-symbols-1.8.7-26 || exit /b 1
copy /y build\app\outputs\flutter-apk\app-release.apk build\app\outputs\flutter-apk\Vaaradhi-1.8.7-26-Notification-V2-Arc-Flex-TEST.apk
