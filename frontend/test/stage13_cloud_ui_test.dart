// Stage 13 Phase H: the public cloud app must not offer shared demo accounts
// or describe local-only (emulator) behaviour; local/mock mode keeps them.
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/features/auth/welcome_screen.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

const cloudConfig = AppConfig(
  mode: AppMode.api,
  env: AppEnv.cloud,
  apiBaseUrl: 'https://api.example.test/api/v1',
  authEmulatorHost: '',
  projectId: 'pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

Future<void> pumpWelcome(WidgetTester tester, AppConfig config) async {
  tester.view.physicalSize = const Size(1366, 1200);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [appConfigProvider.overrideWithValue(config)],
      child: const MaterialApp(home: WelcomeScreen()),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('cloud welcome hides demo accounts and local-mode text', (
    tester,
  ) async {
    await pumpWelcome(tester, cloudConfig);
    expect(find.text('Try a demo account'), findsNothing);
    expect(find.textContaining('Emulator/API mode'), findsNothing);
    expect(find.textContaining('DemoOnly123'), findsNothing);
    expect(find.textContaining('not a government-authorised'), findsOneWidget);
    expect(find.textContaining('fictional'), findsWidgets);
  });

  testWidgets('mock welcome still offers the demo accounts', (tester) async {
    await pumpWelcome(tester, AppConfig.mockDefault);
    expect(find.text('Try a demo account'), findsOneWidget);
    expect(find.textContaining('Emulator/API mode'), findsOneWidget);
  });
}
