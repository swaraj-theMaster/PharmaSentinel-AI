import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/features/auth/splash_screen.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

/// Starts the full app with zero-latency mock repositories at [width].
Future<ProviderContainer> pumpApp(
  WidgetTester tester, {
  double width = 1280,
  double height = 900,
  double textScale = 1.0,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);

  final container = ProviderContainer(
    overrides: [
      authRepositoryProvider.overrideWithValue(
        MockAuthRepository(latency: Duration.zero),
      ),
      supplyRepositoryProvider.overrideWithValue(
        MockSupplyRepository(latency: Duration.zero),
      ),
    ],
  );
  addTearDown(container.dispose);

  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: const PharmaSentinelApp(),
    ),
  );
  // Let the splash screen finish.
  await tester.pump(SplashScreen.duration + const Duration(milliseconds: 50));
  await tester.pumpAndSettle();
  return container;
}

GoRouter routerOf(ProviderContainer c) => c.read(routerProvider);

String locationOf(ProviderContainer c) =>
    routerOf(c).routerDelegate.currentConfiguration.uri.toString();

Future<void> go(WidgetTester tester, ProviderContainer c, String path) async {
  routerOf(c).go(path);
  await tester.pumpAndSettle();
}

Future<void> signInAs(
  WidgetTester tester,
  ProviderContainer c,
  UserRole role,
) async {
  final user = demoUsers.firstWhere((u) => u.role == role);
  await c.read(sessionProvider.notifier).signIn(user.email, demoPassword);
  // Like the real login screen: a signed-in user on /login is redirected home.
  await go(tester, c, '/login');
}
