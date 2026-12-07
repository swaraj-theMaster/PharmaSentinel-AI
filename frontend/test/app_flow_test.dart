import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/navigation/role_navigation.dart';
import 'package:pharmasentinel_ai/core/formatters.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

import 'test_helpers.dart';

void main() {
  testWidgets('splash routes a signed-out user to the welcome screen', (
    tester,
  ) async {
    final c = await pumpApp(tester);
    expect(locationOf(c), '/welcome');
    expect(find.text('Welcome to PharmaSentinel AI'), findsOneWidget);
  });

  testWidgets(
    'each demo account enters its own distinct dashboard via the picker',
    (tester) async {
      final c = await pumpApp(tester);
      final greetings = <String>{};
      for (final role in UserRole.values) {
        await go(tester, c, '/login');
        final tile = find.byKey(ValueKey('demo-${role.wire}'));
        await tester.ensureVisible(tile);
        await tester.tap(tile);
        await tester.pumpAndSettle();

        expect(locationOf(c), role.homePath, reason: role.wire);
        final user = demoUsers.firstWhere((u) => u.role == role);
        final greeting = 'Welcome back, ${greetingName(user.displayName)}';
        expect(find.text(greeting), findsOneWidget);
        greetings.add(greeting);
        // Desktop sidebar shows the role's primary sections.
        for (final m in roleNavigation[role]!.primary) {
          expect(
            find.text(m.label),
            findsWidgets,
            reason: '${role.wire}: ${m.label}',
          );
        }
        await c.read(sessionProvider.notifier).signOut();
        await tester.pumpAndSettle();
      }
      expect(greetings.length, 6);
    },
  );

  testWidgets('login form validates and rejects a wrong password', (
    tester,
  ) async {
    final c = await pumpApp(tester, width: 360, height: 800);
    await go(tester, c, '/login');
    await tester.tap(find.byKey(const ValueKey('login-submit')));
    await tester.pumpAndSettle();
    expect(find.text('Email is required.'), findsOneWidget);
    expect(find.text('Password is required.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const ValueKey('login-email')),
      'not-an-email',
    );
    await tester.tap(find.byKey(const ValueKey('login-submit')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Enter a valid email'), findsOneWidget);

    await tester.enterText(
      find.byKey(const ValueKey('login-email')),
      'driver@demo.example',
    );
    await tester.enterText(
      find.byKey(const ValueKey('login-password')),
      'WrongPass1',
    );
    await tester.tap(find.byKey(const ValueKey('login-submit')));
    await tester.pumpAndSettle();
    expect(find.textContaining('incorrect'), findsOneWidget);
    expect(locationOf(c), '/login');

    await tester.enterText(
      find.byKey(const ValueKey('login-password')),
      demoPassword,
    );
    await tester.tap(find.byKey(const ValueKey('login-submit')));
    await tester.pumpAndSettle();
    expect(locationOf(c), '/driver/dashboard');
  });

  testWidgets(
    'unauthenticated access redirects to login, then back after sign-in',
    (tester) async {
      final c = await pumpApp(tester);
      await go(tester, c, '/warehouse/inventory');
      expect(locationOf(c), startsWith('/login'));
      expect(find.text('Please sign in to open that page.'), findsOneWidget);
      // Sign in while on /login?from=... – the guard returns to the target.
      await c
          .read(sessionProvider.notifier)
          .signIn('warehouse@demo.example', demoPassword);
      await tester.pumpAndSettle();
      expect(locationOf(c), '/warehouse/inventory');
    },
  );

  testWidgets('a role cannot open another role portal', (tester) async {
    final c = await pumpApp(tester);
    await signInAs(tester, c, UserRole.pharmacy);
    await go(tester, c, '/regulator/dashboard');
    expect(locationOf(c), startsWith('/forbidden'));
    expect(find.text('You do not have access to this page'), findsOneWidget);
    await tester.tap(find.text('Go to my dashboard'));
    await tester.pumpAndSettle();
    expect(locationOf(c), '/pharmacy/dashboard');
  });

  testWidgets('logout asks for confirmation and clears the session', (
    tester,
  ) async {
    final c = await pumpApp(tester);
    await signInAs(tester, c, UserRole.manufacturer);
    await go(tester, c, '/settings');
    await tester.tap(find.byKey(const ValueKey('settings-sign-out')));
    await tester.pumpAndSettle();
    expect(find.text('Sign out?'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Sign out').last);
    await tester.pumpAndSettle();
    expect(c.read(sessionProvider), isNull);
    expect(locationOf(c), '/welcome');
    await go(tester, c, '/manufacturer/dashboard');
    expect(locationOf(c), startsWith('/login'));
  });

  testWidgets(
    'registration never offers the regulator role and creates a pending account',
    (tester) async {
      final c = await pumpApp(tester, width: 800);
      await go(tester, c, '/register');

      await tester.ensureVisible(find.byKey(const ValueKey('register-submit')));
      await tester.tap(find.byKey(const ValueKey('register-submit')));
      await tester.pumpAndSettle();
      expect(find.text('Full name is required.'), findsOneWidget);
      expect(find.text('Please choose a role.'), findsOneWidget);
      expect(find.text('Please confirm to continue.'), findsOneWidget);

      await tester.ensureVisible(find.byKey(const ValueKey('register-role')));
      await tester.tap(find.byKey(const ValueKey('register-role')));
      await tester.pumpAndSettle();
      for (final r in UserRole.publiclyRegistrable) {
        expect(find.text(r.label), findsWidgets);
      }
      expect(find.text(UserRole.regulator.label), findsNothing);
      await tester.tap(find.text(UserRole.distributor.label).last);
      await tester.pumpAndSettle();

      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'Test Distributor');
      await tester.enterText(fields.at(1), 'newdist@example.com');
      await tester.enterText(fields.at(2), 'abcd1234');
      await tester.enterText(fields.at(3), 'abcd1234');
      await tester.enterText(
        find.byKey(const ValueKey('register-distributor-organization')),
        'Demo Org',
      );
      await tester.enterText(
        find.byKey(const ValueKey('register-distributor-location')),
        'Pune, MH',
      );
      await tester.enterText(
        find.byKey(const ValueKey('register-distributor-licence')),
        'DEMO-1',
      );
      await tester.ensureVisible(find.byType(CheckboxListTile));
      await tester.tap(find.byType(CheckboxListTile));
      await tester.ensureVisible(find.byKey(const ValueKey('register-submit')));
      await tester.tap(find.byKey(const ValueKey('register-submit')));
      await tester.pumpAndSettle();

      expect(locationOf(c), '/account-status');
      expect(find.text('Your account is pending review'), findsOneWidget);
      expect(c.read(sessionProvider)?.status, AccountStatus.pending);
      await go(tester, c, '/distributor/dashboard');
      expect(locationOf(c), '/account-status');
    },
  );

  testWidgets(
    'notifications: tapping opens the target page and marks it read',
    (tester) async {
      final c = await pumpApp(tester);
      await signInAs(tester, c, UserRole.distributor);
      await go(tester, c, '/notifications');
      expect(find.text('Unread (2)'), findsOneWidget);
      await tester.tap(
        find.text('New pharmacy request ORD-03 is waiting for your decision.'),
      );
      await tester.pumpAndSettle();
      expect(locationOf(c), '/distributor/sales');
      expect(c.read(unreadCountProvider), 1);
    },
  );

  testWidgets('regulator can acknowledge an alert; reset demo restores it', (
    tester,
  ) async {
    final c = await pumpApp(tester);
    await signInAs(tester, c, UserRole.regulator);
    await go(tester, c, '/regulator/alerts');
    final ack = find.widgetWithText(OutlinedButton, 'Acknowledge').first;
    await tester.ensureVisible(ack);
    await tester.tap(ack);
    await tester.pumpAndSettle();
    expect(find.textContaining('is now "Acknowledged"'), findsOneWidget);

    await go(tester, c, '/settings');
    await tester.tap(find.byKey(const ValueKey('reset-demo')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Reset demo'));
    await tester.pumpAndSettle();
    expect(find.text('Demo data has been reset.'), findsOneWidget);
    expect(c.read(sessionProvider)?.role, UserRole.regulator);
  });

  testWidgets('future-feature buttons explain instead of pretending', (
    tester,
  ) async {
    // Stage 4 made QR codes and label printing real (see stage4_ui_test), so
    // this test now uses a feature that is still unbuilt: adding a product.
    final c = await pumpApp(tester);
    await signInAs(tester, c, UserRole.manufacturer);
    await go(tester, c, '/manufacturer/products');
    await tester.tap(find.text('Add product'));
    await tester.pumpAndSettle();
    expect(find.text('Adding a product is not available yet'), findsOneWidget);
    expect(find.textContaining('later stage'), findsWidgets);
    await tester.tap(find.text('OK, got it'));
    await tester.pumpAndSettle();
    expect(locationOf(c), '/manufacturer/products');
  });

  testWidgets('unknown pages show not found', (tester) async {
    final c = await pumpApp(tester);
    // Signed out: unknown protected paths ask for sign-in (nothing is revealed).
    await go(tester, c, '/this/does/not/exist');
    expect(locationOf(c), startsWith('/login'));
    await signInAs(tester, c, UserRole.driver);
    await go(tester, c, '/this/does/not/exist');
    expect(find.text('Page not found'), findsOneWidget);
    await go(tester, c, '/driver/unknown-module');
    expect(find.text('Page not found'), findsOneWidget);
  });
}
