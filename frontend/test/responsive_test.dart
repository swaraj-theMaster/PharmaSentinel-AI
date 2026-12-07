import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/navigation/role_navigation.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

import 'test_helpers.dart';

/// Visits every page of every role at mobile, tablet and desktop widths.
/// Any RenderFlex overflow or build error fails the test automatically.
void main() {
  const widths = {'mobile': 360.0, 'tablet': 800.0, 'desktop': 1280.0};

  for (final entry in widths.entries) {
    testWidgets(
      'all pages render without overflow at ${entry.key} (${entry.value.toInt()} px)',
      (tester) async {
        final c = await pumpApp(tester, width: entry.value, height: 800);

        for (final p in [
          '/welcome',
          '/login',
          '/register',
          '/forgot-password',
          '/not-found',
        ]) {
          await go(tester, c, p);
        }

        for (final role in UserRole.values) {
          await signInAs(tester, c, role);
          expect(locationOf(c), role.homePath);

          // Correct navigation pattern for the width.
          switch (entry.key) {
            case 'mobile':
              expect(find.byType(NavigationBar), findsOneWidget);
              expect(find.text('More'), findsOneWidget);
            case 'tablet':
              expect(find.byType(NavigationRail), findsOneWidget);
            default:
              expect(find.byType(NavigationBar), findsNothing);
              expect(find.byType(NavigationRail), findsNothing);
              expect(find.text('Track. Verify. Protect.'), findsOneWidget);
          }

          for (final m in roleNavigation[role]!.allModules) {
            await go(tester, c, m.pathFor(role));
            expect(
              find.text('Page not found'),
              findsNothing,
              reason: m.pathFor(role),
            );
          }
          if (role == UserRole.manufacturer) {
            await go(tester, c, '/manufacturer/batches/BAT-01');
            expect(find.textContaining('BAT-01 ·'), findsWidgets);
          }
          // Stage 2 workflow pages (first step / initial state).
          for (final p
              in const {
                    UserRole.manufacturer: [
                      '/manufacturer/batches/new',
                      '/manufacturer/dispatch?batch=BAT-03',
                      '/manufacturer/batches/BAT-03',
                    ],
                    UserRole.warehouse: [
                      '/warehouse/incoming/SHP-02/receive',
                      '/warehouse/incoming/SHP-03/receive',
                      '/warehouse/orders/ORD-05',
                      '/warehouse/orders/ORD-01',
                    ],
                    UserRole.distributor: ['/distributor/orders/new'],
                    UserRole.driver: ['/driver/requests/TRQ-01'],
                  }[role] ??
                  const <String>[]) {
            await go(tester, c, p);
            expect(find.text('Page not found'), findsNothing, reason: p);
          }
          for (final p in [
            '/profile',
            '/settings',
            '/notifications',
            '/forbidden?from=%2Fx',
          ]) {
            await go(tester, c, p);
          }
          await c.read(sessionProvider.notifier).signOut();
          await tester.pumpAndSettle();
        }
      },
    );
  }

  testWidgets(
    'mobile "More" sheet lists every section and works with large text',
    (tester) async {
      final c = await pumpApp(tester, width: 360, height: 780, textScale: 1.3);
      await signInAs(tester, c, UserRole.regulator);
      await tester.tap(find.text('More'));
      await tester.pumpAndSettle();
      final sheetList = find.descendant(
        of: find.byType(BottomSheet),
        matching: find.byType(Scrollable),
      );
      await tester.scrollUntilVisible(
        find.text('Sign out'),
        200,
        scrollable: sheetList,
      );
      expect(find.text('Sign out'), findsOneWidget);
      await tester.scrollUntilVisible(
        find.text('Batch trace'),
        -200,
        scrollable: sheetList,
      );
      await tester.ensureVisible(find.text('Batch trace'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Batch trace'));
      await tester.pumpAndSettle();
      expect(locationOf(c), '/regulator/batches');
      await go(tester, c, '/regulator/dashboard');
    },
  );
}
