import 'package:flutter_test/flutter_test.dart';
import 'package:vaaradhi/core/config/app_config.dart';

void main() {
  test('acceptance URL rejects production and ambiguous or insecure origins', () {
    for (final value in [
      '', 'http://acceptance.invalid', 'https://api.vaaradhinews.com',
      'https://API.VAARADHINEWS.COM:443/',
      'https://api.vaaradhinews.com./',
      'https://user:password@acceptance.invalid',
      'https://acceptance.invalid/api/',
      'https://acceptance.invalid?key=value',
      'https://acceptance.invalid#fragment',
    ]) {
      expect(() => AppConfig.validateAcceptanceOrigin(value), throwsStateError,
          reason: value);
    }
    expect(AppConfig.validateAcceptanceOrigin('https://acceptance.invalid:8443/'),
        'https://acceptance.invalid:8443');
  });
  test('compiled configuration selects exact isolated origin or normal defaults', () {
    if (const bool.fromEnvironment('ADS_EXPECT_CONFIG_REJECTED')) {
      expect(() => AppConfig.baseUrl, throwsStateError);
      return;
    }
    if (AppConfig.adAcceptanceBuild) {
      expect(AppConfig.baseUrl, 'https://acceptance.invalid:8443');
    } else {
      for (final environment in Environment.values) {
        AppConfig.environment = environment;
        expect(AppConfig.baseUrl, AppConfig.awsProductionUrl);
      }
    }
  });
}
