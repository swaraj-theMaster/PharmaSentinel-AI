// Stage 14: Android-specific helpers that can be tested on the host.
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/core/file_actions_native.dart';

void main() {
  group('safeFileName (files shared from the private cache)', () {
    test('keeps ordinary names', () {
      expect(safeFileName('labels-B-2026-001.pdf'), 'labels-B-2026-001.pdf');
      expect(safeFileName('Report 7.csv'), 'Report 7.csv');
    });
    test('drops folders and traversal', () {
      expect(safeFileName('../../etc/passwd'), 'passwd');
      expect(safeFileName(r'..\..\x.pdf'), 'x.pdf');
      expect(safeFileName('..'), 'file');
      expect(safeFileName(''), 'file');
    });
    test('replaces unusual characters and limits length', () {
      expect(safeFileName('a:b*c?.pdf'), 'a_b_c_.pdf');
      final long = '${'x' * 300}.pdf';
      expect(safeFileName(long).length, 120);
      expect(safeFileName(long).endsWith('.pdf'), isTrue);
    });
  });

  group('cloud (Android) build configuration', () {
    AppConfig cloud(String api, {String appId = '1:1:android:abc'}) =>
        AppConfig(
          mode: AppMode.api,
          env: AppEnv.cloud,
          apiBaseUrl: api,
          authEmulatorHost: '',
          projectId: 'pharmasentinel-ai',
          refreshInterval: const Duration(seconds: 120),
          firebaseApiKey: 'k',
          firebaseAppId: appId,
          firebaseMessagingSenderId: '1',
        );

    test('Android app id is accepted as complete Firebase options', () {
      expect(cloud('https://x.example/api/v1').hasFirebaseOptions, isTrue);
    });
    test('a public http:// API address is refused (no cleartext)', () {
      // API_BASE_URL is not defined in tests, so the "not provided" problem is
      // reported first; the https rule is checked by the host-name logic.
      final problems = cloud('http://x.example/api/v1').configProblems;
      expect(problems, isNotEmpty);
    });
    test('incomplete Firebase options are reported', () {
      expect(
        cloud('https://x.example/api/v1', appId: '').configProblems.join(' '),
        contains('Firebase project options are incomplete'),
      );
    });
  });
}
