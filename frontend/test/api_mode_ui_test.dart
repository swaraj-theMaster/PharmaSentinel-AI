// Stage 3: the two application modes are clearly labelled in the UI, the
// shared-data refresh button exists only in API mode, and Settings does not
// offer a shared-database reset to app users in API mode.
//
// The repositories are the in-memory mocks so this test needs no server; the
// labels/controls under test come from appConfigProvider.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/route_guard.dart' show Routes;
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

Future<void> pumpApp(WidgetTester tester, {required AppConfig config}) async {
  tester.view.physicalSize = const Size(1280, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(config),
        authRepositoryProvider.overrideWithValue(
          MockAuthRepository(latency: Duration.zero),
        ),
        supplyRepositoryProvider.overrideWithValue(
          MockSupplyRepository(latency: Duration.zero),
        ),
        initialUserProvider.overrideWithValue(demoUsers.first),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('API mode: banner, refresh button, restored session, '
      'no reset button', (tester) async {
    await pumpApp(tester, config: apiConfig);
    // The restored session (initialUserProvider) opens the dashboard directly.
    expect(find.textContaining('Asha'), findsWidgets);
    expect(find.byKey(const ValueKey('mode-api')), findsOneWidget);
    expect(find.byKey(const ValueKey('refresh-shared-data')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('refresh-shared-data')));
    await tester.pumpAndSettle();
    final container = ProviderScope.containerOf(
      tester.element(find.byType(PharmaSentinelApp)),
    );
    container.read(routerProvider).go(Routes.settings);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('reset-demo')), findsNothing);
    expect(find.byKey(const ValueKey('reset-demo-api-note')), findsOneWidget);
  });

  testWidgets('Mock mode: labelled, no refresh button, reset available', (
    tester,
  ) async {
    await pumpApp(tester, config: AppConfig.mockDefault);
    expect(find.byKey(const ValueKey('mode-mock')), findsOneWidget);
    expect(find.byKey(const ValueKey('refresh-shared-data')), findsNothing);
    final container = ProviderScope.containerOf(
      tester.element(find.byType(PharmaSentinelApp)),
    );
    container.read(routerProvider).go(Routes.settings);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('reset-demo')), findsOneWidget);
  });
}
