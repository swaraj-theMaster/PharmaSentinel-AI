import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

import 'test_helpers.dart';

/// Drives the complete Stage 2 demo through the real screens, switching
/// accounts in one app session – at phone, tablet and desktop widths.
void main() {
  Future<void> tapOn(WidgetTester tester, Finder f) async {
    await tester.ensureVisible(f.first);
    await tester.pumpAndSettle();
    await tester.tap(f.first);
    await tester.pumpAndSettle();
  }

  Future<void> typeInto(WidgetTester tester, Key key, String text) async {
    final f = find.byKey(key);
    await tester.ensureVisible(f);
    await tester.enterText(f, text);
    await tester.pumpAndSettle();
  }

  Future<void> signInEmail(
    WidgetTester tester,
    ProviderContainer c,
    String email,
  ) async {
    await c.read(sessionProvider.notifier).signOut();
    await tester.pumpAndSettle();
    await c.read(sessionProvider.notifier).signIn(email, demoPassword);
    await go(tester, c, '/login');
  }

  Future<void> switchTo(
    WidgetTester tester,
    ProviderContainer c,
    UserRole role,
  ) =>
      signInEmail(tester, c, demoUsers.firstWhere((u) => u.role == role).email);

  const widths = {'mobile': 360.0, 'tablet': 800.0, 'desktop': 1280.0};
  for (final w in widths.entries) {
    testWidgets('full Stage 2 journey works at ${w.key} width', (tester) async {
      final c = await pumpApp(tester, width: w.value, height: 900);

      // ---- A. Manufacturer creates a batch
      await switchTo(tester, c, UserRole.manufacturer);
      await go(tester, c, '/manufacturer/batches/new');
      await tapOn(tester, find.byKey(const ValueKey('batch-product')));
      await tapOn(
        tester,
        find.text('Tramadol HCl 50 mg tablets (Tablet)').last,
      );
      await typeInto(tester, const ValueKey('batch-number'), 'TRM-2611-D');
      await tapOn(tester, find.text('Next: cartons'));
      await typeInto(tester, const ValueKey('batch-total'), '400');
      await typeInto(tester, const ValueKey('batch-carton-count'), '4');
      expect(
        find.text('Cartons add up to 400 of 400 units. ✓'),
        findsOneWidget,
      );
      await tapOn(tester, find.text('Next: review'));
      expect(find.text('TRM-2611-D'), findsOneWidget);
      await tapOn(tester, find.widgetWithText(FilledButton, 'Create batch'));
      expect(find.text('Batch BAT-05 created'), findsOneWidget);
      expect(find.textContaining('QR-PKG-028'), findsOneWidget);
      expect(find.textContaining('QR-PKG-031'), findsOneWidget);

      // ---- B. Dispatch it to the warehouse
      await tapOn(tester, find.byKey(const ValueKey('go-dispatch')));
      expect(locationOf(c), '/manufacturer/dispatch?batch=BAT-05');
      await tapOn(tester, find.text('Next: choose cartons'));
      expect(find.text('4 of 4 selected · 400 units'), findsOneWidget);
      await tapOn(tester, find.text('Next: review'));
      await tapOn(
        tester,
        find.widgetWithText(FilledButton, 'Confirm dispatch'),
      );
      expect(find.text('Shipment SHP-07 dispatched'), findsOneWidget);

      // ---- C. Warehouse scans and receives
      await switchTo(tester, c, UserRole.warehouse);
      await go(tester, c, '/warehouse/incoming');
      await tapOn(tester, find.byKey(const ValueKey('receive-SHP-07')));
      expect(locationOf(c), '/warehouse/incoming/SHP-07/receive');
      await typeInto(tester, const ValueKey('scan-input'), 'QR-PKG-028');
      await tapOn(tester, find.byKey(const ValueKey('scan-add')));
      expect(find.text('1 of 4 cartons scanned'), findsOneWidget);
      await typeInto(tester, const ValueKey('scan-input'), 'qr-pkg-028');
      await tapOn(tester, find.byKey(const ValueKey('scan-add')));
      expect(find.text('QR-PKG-028: Already scanned'), findsOneWidget);
      await typeInto(tester, const ValueKey('scan-input'), 'PKG-001');
      await tapOn(tester, find.byKey(const ValueKey('scan-add')));
      expect(find.text('PKG-001: Not in this shipment'), findsOneWidget);
      expect(find.text('Rejected scans: 2'), findsOneWidget);
      for (final id in ['PKG-029', 'PKG-030', 'PKG-031']) {
        await tapOn(tester, find.byKey(ValueKey('simulate-$id')));
      }
      expect(find.text('4 of 4 cartons scanned'), findsOneWidget);
      await tapOn(tester, find.byKey(const ValueKey('confirm-receipt')));
      expect(find.text('Confirm receipt of 4 cartons?'), findsOneWidget);
      await tapOn(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Confirm receipt'),
        ),
      );
      expect(find.text('Shipment received'), findsOneWidget);

      // ---- Manufacturer sees the result
      await switchTo(tester, c, UserRole.manufacturer);
      await go(tester, c, '/manufacturer/batches/BAT-05');
      expect(find.text('At warehouse'), findsWidgets);
      await go(tester, c, '/notifications');
      expect(find.textContaining('received shipment SHP-07'), findsOneWidget);

      // ---- D. Distributor places a request (whole cartons only)
      await switchTo(tester, c, UserRole.distributor);
      await go(tester, c, '/distributor/orders');
      await tapOn(tester, find.byKey(const ValueKey('new-purchase-request')));
      expect(locationOf(c), '/distributor/orders/new');
      await tapOn(tester, find.text('Next: product'));
      await tapOn(tester, find.byKey(const ValueKey('product-PRD-01')));
      await tapOn(tester, find.text('Next: quantity'));
      await typeInto(tester, const ValueKey('order-units'), '250');
      expect(find.text('Cartons are never split'), findsOneWidget);
      expect(find.byKey(const ValueKey('qty-higher')), findsOneWidget);
      await typeInto(tester, const ValueKey('order-units'), '600');
      expect(find.text('600 units = 6 whole cartons. ✓'), findsOneWidget);
      await tapOn(tester, find.text('Next: review'));
      await tapOn(tester, find.widgetWithText(FilledButton, 'Submit request'));
      expect(find.text('Request ORD-06 sent'), findsOneWidget);

      // ---- E. Warehouse reviews with FEFO and accepts
      await switchTo(tester, c, UserRole.warehouse);
      await go(tester, c, '/warehouse/orders');
      await tapOn(tester, find.byKey(const ValueKey('review-ORD-06')));
      expect(locationOf(c), '/warehouse/orders/ORD-06');
      expect(find.text('Can be fully supplied'), findsOneWidget);
      expect(
        find.text('Reserving 600 of 600 units in 6 cartons'),
        findsOneWidget,
      );
      await tapOn(tester, find.byKey(const ValueKey('accept-order')));
      await tapOn(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Accept and reserve'),
        ),
      );
      expect(find.text('Stock reserved for ORD-06'), findsOneWidget);
      expect(find.textContaining('TRQ-04'), findsWidgets);

      // ---- F. Drivers accept first come, first served
      await signInEmail(tester, c, 'driver3@demo.example'); // 4-carton truck
      await go(tester, c, '/driver/requests');
      await tapOn(tester, find.byKey(const ValueKey('open-request-TRQ-04')));
      expect(locationOf(c), '/driver/requests/TRQ-04');
      expect(find.text('If you accept now: 4 cartons'), findsOneWidget);
      await tapOn(tester, find.byKey(const ValueKey('accept-request')));
      await tapOn(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Accept request'),
        ),
      );
      expect(find.text('You have 4 cartons to collect'), findsOneWidget);
      expect(find.textContaining('2 cartons are still open'), findsOneWidget);
      await tapOn(tester, find.text('Open my manifest'));
      expect(locationOf(c), '/driver/assignments');
      expect(find.textContaining('PKG-007'), findsWidgets);

      await signInEmail(tester, c, 'driver4@demo.example'); // 2-carton truck
      await go(tester, c, '/driver/requests/TRQ-04');
      expect(find.text('If you accept now: 2 cartons'), findsOneWidget);
      await tapOn(tester, find.byKey(const ValueKey('accept-request')));
      await tapOn(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Accept request'),
        ),
      );
      expect(find.text('You have 2 cartons to collect'), findsOneWidget);
      expect(find.textContaining('the request is closed'), findsOneWidget);

      await signInEmail(tester, c, 'driver5@demo.example'); // 20-carton truck
      await go(tester, c, '/driver/requests');
      expect(find.byKey(const ValueKey('open-request-TRQ-04')), findsNothing);
      await go(tester, c, '/driver/requests/TRQ-04');
      expect(find.text('Request not available'), findsOneWidget);

      // ---- Warehouse sees who took what; distributor is informed
      await switchTo(tester, c, UserRole.warehouse);
      await go(tester, c, '/warehouse/transport');
      expect(
        find.textContaining('Meena Iyer (demo) · MH-04-DEMO-0003'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Arjun Singh (demo) · MH-14-DEMO-0004'),
        findsOneWidget,
      );
      await switchTo(tester, c, UserRole.distributor);
      await go(tester, c, '/distributor/orders');
      expect(find.text('Allocated'), findsWidgets);

      // ---- Pharmacy and regulator still work
      await switchTo(tester, c, UserRole.pharmacy);
      expect(locationOf(c), '/pharmacy/dashboard');
      await switchTo(tester, c, UserRole.regulator);
      await go(tester, c, '/regulator/transport');
      expect(find.textContaining('SHP-07'), findsWidgets);

      // ---- Reset removes everything new
      await c.read(sessionProvider.notifier).resetDemo();
      await tester.pumpAndSettle();
      await switchTo(tester, c, UserRole.warehouse);
      await go(tester, c, '/warehouse/orders');
      expect(find.textContaining('ORD-06'), findsNothing);
    });
  }

  testWidgets('batch form blocks wrong carton totals and duplicate numbers', (
    tester,
  ) async {
    final c = await pumpApp(tester);
    await switchTo(tester, c, UserRole.manufacturer);
    await go(tester, c, '/manufacturer/batches/new');
    await tapOn(tester, find.text('Next: cartons'));
    expect(find.text('Choose a product.'), findsOneWidget);
    await tapOn(tester, find.byKey(const ValueKey('batch-product')));
    await tapOn(tester, find.text('Tramadol HCl 50 mg tablets (Tablet)').last);
    await typeInto(tester, const ValueKey('batch-number'), 'trm-2610-a');
    await tapOn(tester, find.text('Next: cartons'));
    await typeInto(tester, const ValueKey('batch-total'), '400');
    await typeInto(tester, const ValueKey('batch-carton-count'), '3');
    expect(find.text('Cartons add up to 400 of 400 units. ✓'), findsOneWidget);
    await typeInto(tester, const ValueKey('carton-units-0'), '100');
    expect(find.textContaining('34 units still need a carton'), findsOneWidget);
    await tapOn(tester, find.text('Next: review'));
    expect(find.textContaining('They must match exactly'), findsOneWidget);
    await typeInto(tester, const ValueKey('carton-units-0'), '134');
    await tapOn(tester, find.text('Next: review'));
    await tapOn(tester, find.widgetWithText(FilledButton, 'Create batch'));
    // Duplicate number: back on step 1 with the message, nothing created.
    expect(
      find.textContaining('You already have a batch with number TRM-2610-A'),
      findsWidgets,
    );
    expect(find.byKey(const ValueKey('batch-number')), findsOneWidget);
    final batches = await c
        .read(supplyRepositoryProvider)
        .batches(c.read(viewerProvider)!);
    expect(batches.length, 4);
  });

  testWidgets('partial receipt needs explicit confirmation', (tester) async {
    final c = await pumpApp(tester);
    await switchTo(tester, c, UserRole.warehouse);
    await go(tester, c, '/warehouse/incoming/SHP-02/receive');
    expect(find.text('0 of 6 cartons scanned'), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.byKey(const ValueKey('confirm-receipt')))
          .onPressed,
      isNull,
      reason: 'cannot confirm with nothing scanned',
    );
    for (final id in ['PKG-013', 'PKG-014']) {
      await tapOn(tester, find.byKey(ValueKey('simulate-$id')));
    }
    expect(find.text('Confirm partial receipt (2 of 6)'), findsOneWidget);
    await tapOn(tester, find.byKey(const ValueKey('confirm-receipt')));
    expect(find.text('Confirm a partial receipt?'), findsOneWidget);
    await tapOn(tester, find.text('Cancel'));
    expect(find.text('2 of 6 cartons scanned'), findsOneWidget);
    await tapOn(tester, find.byKey(const ValueKey('confirm-receipt')));
    await tapOn(tester, find.text('Confirm partial receipt'));
    expect(find.text('Partially received'), findsOneWidget);
    await go(tester, c, '/warehouse/incoming');
    expect(find.text('Receive the rest'), findsOneWidget);
  });

  testWidgets('busy and off-duty drivers see why they get no requests', (
    tester,
  ) async {
    final c = await pumpApp(tester, width: 360);
    await switchTo(tester, c, UserRole.driver); // DRV-01 has SHP-01 active
    await go(tester, c, '/driver/requests');
    expect(
      find.text('You are not receiving requests right now'),
      findsOneWidget,
    );
    await signInEmail(tester, c, 'driver6@demo.example'); // off duty
    await go(tester, c, '/driver/requests');
    expect(find.text('Available for work'), findsOneWidget);
    await go(tester, c, '/driver/truck');
    await tapOn(tester, find.byKey(const ValueKey('availability-switch')));
    await go(tester, c, '/driver/requests');
    expect(find.byKey(const ValueKey('open-request-TRQ-01')), findsOneWidget);
  });

  testWidgets('extra demo drivers sign in from the picker', (tester) async {
    final c = await pumpApp(tester);
    await go(tester, c, '/login');
    await tapOn(tester, find.byKey(const ValueKey('more-demo-drivers')));
    await tapOn(tester, find.byKey(const ValueKey('demo-extra-DRV-03')));
    expect(locationOf(c), '/driver/dashboard');
    expect(c.read(sessionProvider)!.email, 'driver3@demo.example');
  });

  testWidgets('cross-role: other roles cannot open Stage 2 pages', (
    tester,
  ) async {
    final c = await pumpApp(tester);
    await switchTo(tester, c, UserRole.distributor);
    for (final p in [
      '/manufacturer/batches/new',
      '/warehouse/incoming/SHP-02/receive',
      '/warehouse/orders/ORD-05',
      '/driver/requests/TRQ-01',
    ]) {
      await go(tester, c, p);
      expect(locationOf(c), startsWith('/forbidden'), reason: p);
    }
  });
}
