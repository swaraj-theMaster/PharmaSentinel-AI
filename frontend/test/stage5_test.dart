// Stage 5: real pickup API responses parse into the Flutter models, and the
// driver pickup screen works (fake repository built from those real
// responses): scanning results, progress, blocked confirmation, problem
// report, confirmation, journey-ready view, camera fallback, layouts.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/pickup_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

import 'test_helpers.dart' as h;

Json fx(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync()) as Json;

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

/// Plays back the recorded server answers.
class FakePickup implements PickupRepository {
  final calls = <String>[];
  String state = 'pickup_view_start';
  final scanAnswers = <String, String>{
    'QR-PKG-007': 'pickup_scan_accepted',
    'BAT-01': 'pickup_scan_batch_code',
    'QR-NOPE-1': 'pickup_scan_unknown',
  };

  @override
  bool get supported => true;

  @override
  Future<PickupView?> pickup(String shipmentId) async =>
      pickupViewFromJson(fx(state));

  @override
  Future<(ScanAttempt, PickupView)> scan(String shipmentId, String code) async {
    calls.add('scan $code');
    final j = fx(scanAnswers[code] ?? 'pickup_scan_duplicate');
    return (
      scanAttemptFromJson(j['attempt'] as Json),
      pickupViewFromJson(j['pickup'] as Json),
    );
  }

  @override
  Future<PickupView> restart(String shipmentId) async =>
      pickupViewFromJson(fx('pickup_view_start'));

  @override
  Future<void> reportDiscrepancy(
    String shipmentId,
    DiscrepancyKind kind,
    String note,
    List<String> packageIds,
    String clientRequestId,
  ) async => calls.add('problem ${kind.wire} $note');

  @override
  Future<ConfirmPickupResult> confirm(
    String shipmentId,
    String clientRequestId,
  ) async {
    calls.add('confirm $shipmentId');
    if (state != 'pickup_view_ready') {
      throw const AppFailure('pickup_incomplete', 'Scan every carton first.');
    }
    state = 'pickup_view_done';
    final j = fx('pickup_confirm');
    return ConfirmPickupResult(
      shipment: shipmentFromJson(j['shipment'] as Json),
      journey: journeyFromJson(j['journey'] as Json),
      transferredUnits: (j['transferredUnits'] as num).toInt(),
      transferredPackageIds: [
        for (final p in j['transferredPackageIds'] as List) p as String,
      ],
    );
  }
}

const driver3 = AppUser(
  uid: 'USR-DRV03',
  role: UserRole.driver,
  displayName: 'Meena Iyer (demo)',
  email: 'driver3@demo.example',
  status: AccountStatus.active,
  driverId: 'DRV-03',
  isDemoAccount: true,
);

Future<ProviderContainer> pumpPickup(
  WidgetTester tester,
  FakePickup fake, {
  Size size = const Size(1280, 900),
  AppConfig config = apiConfig,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        appConfigProvider.overrideWithValue(config),
        authRepositoryProvider.overrideWithValue(
          MockAuthRepository(latency: Duration.zero),
        ),
        supplyRepositoryProvider.overrideWithValue(
          MockSupplyRepository(latency: Duration.zero),
        ),
        if (config.isApi) pickupRepositoryProvider.overrideWithValue(fake),
        initialUserProvider.overrideWithValue(driver3),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  final c = ProviderScope.containerOf(
    tester.element(find.byType(PharmaSentinelApp)),
  );
  c.read(routerProvider).go('/driver/pickup/SHP-08');
  await tester.pumpAndSettle();
  return c;
}

Future<void> tapIt(WidgetTester tester, Finder f) async {
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

void main() {
  group('real pickup responses parse', () {
    test('manifest, session, problems, confirmation, journey', () {
      final start = pickupViewFromJson(fx('pickup_view_start'));
      expect(start.shipment.id, 'SHP-08');
      expect(start.totalCartons, 4);
      expect(start.totalUnits, 400);
      expect(start.status, PickupStatus.notStarted);
      expect(start.canScan, isTrue);
      expect(start.canConfirm, isFalse);
      expect(start.allocation!.id, start.shipment.allocationId);
      expect(start.manifest.first.package.qrId, 'QR-PKG-007');

      final ready = pickupViewFromJson(fx('pickup_view_ready'));
      expect(ready.scannedCount, 4);
      expect(ready.canConfirm, isTrue);
      expect(ready.rejectedCount, 3);
      expect(ready.discrepancies.single.kind, 'damaged');

      for (final (name, outcome) in [
        ('pickup_scan_accepted', ScanOutcome.accepted),
        ('pickup_scan_duplicate', ScanOutcome.duplicate),
        ('pickup_scan_batch_code', ScanOutcome.batchCode),
        ('pickup_scan_unknown', ScanOutcome.unknown),
      ]) {
        expect(
          scanAttemptFromJson(fx(name)['attempt'] as Json).outcome,
          outcome,
        );
      }
      expect(fx('error_pickup_incomplete')['code'], 'pickup_incomplete');

      final done = pickupViewFromJson(fx('pickup_view_done'));
      expect(done.status, PickupStatus.pickedUp);
      expect(done.shipment.status, ShipmentStatus.inTransit);
      expect(done.journey!.status, JourneyStatus.ready);
      expect(done.journey!.routeId, isNull);
      expect(done.journey!.progressPct, 0);

      final j = fx('journey_detail');
      expect((j['journey'] as Json)['simulated'], isTrue);
      expect(j['note'], contains('Stage 6'));
      final work = driverWorkFromJson(fx('driver_work_after_pickup'));
      expect(work.active!.shipment.status, ShipmentStatus.inTransit);
      expect(work.active!.journey!.status, JourneyStatus.ready);
      final incoming = [
        for (final s in fx2('shipments_incoming_after_pickup'))
          shipmentViewFromJson(s as Json),
      ];
      expect(
        incoming.firstWhere((s) => s.shipment.id == 'SHP-08').journey!.id,
        done.journey!.id,
      );
    });
  });

  group('driver pickup screen', () {
    testWidgets('scan results, progress and blocked confirmation', (
      tester,
    ) async {
      final fake = FakePickup();
      await pumpPickup(tester, fake);
      expect(find.text('0 of 4 cartons scanned'), findsOneWidget);
      expect(find.textContaining('QR-PKG-007'), findsWidgets);
      final confirm = tester.widget<FilledButton>(
        find.byKey(const Key('pickup-confirm')),
      );
      expect(confirm.onPressed, isNull, reason: 'blocked until all scanned');
      expect(find.text('Before you can confirm'), findsOneWidget);

      await tester.enterText(find.byKey(const Key('scan-code')), 'QR-PKG-007');
      await tapIt(tester, find.byKey(const Key('scan-add')));
      expect(fake.calls, ['scan QR-PKG-007']);
      expect(find.text('1 of 4 cartons scanned'), findsOneWidget);
      expect(find.textContaining('PKG-007 matched'), findsWidgets);

      await tester.enterText(find.byKey(const Key('scan-code')), 'BAT-01');
      await tapIt(tester, find.byKey(const Key('scan-add')));
      expect(find.textContaining('Batch code'), findsWidgets);
      expect(find.textContaining('scan each carton'), findsWidgets);
    });

    testWidgets('simulate helper sends the next listed carton to the server', (
      tester,
    ) async {
      final fake = FakePickup();
      await pumpPickup(tester, fake);
      await tapIt(tester, find.byKey(const Key('scan-simulate')));
      expect(fake.calls, ['scan QR-PKG-007']);
    });

    testWidgets('problem report needs a description and is sent once', (
      tester,
    ) async {
      final fake = FakePickup();
      await pumpPickup(tester, fake);
      await tapIt(tester, find.byKey(const Key('pickup-report')));
      await tester.tap(find.byKey(const Key('problem-send')));
      await tester.pumpAndSettle();
      expect(find.textContaining('at least 5 characters'), findsOneWidget);
      await tester.enterText(
        find.byKey(const Key('problem-note')),
        'Carton PKG-010 is not on the shelf.',
      );
      await tester.tap(find.byKey(const Key('problem-send')));
      await tester.pumpAndSettle();
      expect(fake.calls, [
        'problem missing Carton PKG-010 is not on the shelf.',
      ]);
    });

    testWidgets('complete scan → confirm → journey ready (simulated)', (
      tester,
    ) async {
      final fake = FakePickup()..state = 'pickup_view_ready';
      await pumpPickup(tester, fake);
      expect(find.text('4 of 4 cartons scanned'), findsOneWidget);
      await tapIt(tester, find.byKey(const Key('pickup-confirm')));
      expect(find.text('Confirm pickup of 4 cartons?'), findsOneWidget);
      await tester.tap(
        find.widgetWithText(FilledButton, 'Confirm pickup').last,
      );
      await tester.pumpAndSettle();
      expect(fake.calls, ['confirm SHP-08']);
      expect(find.text('Pickup complete'), findsOneWidget);
      expect(find.textContaining('Stage 6'), findsWidgets);
      expect(find.textContaining('No real GPS'), findsWidgets);
    });

    testWidgets('camera dialog explains when no camera can be used', (
      tester,
    ) async {
      await pumpPickup(tester, FakePickup());
      await tapIt(tester, find.byKey(const Key('scan-camera')));
      expect(find.byKey(const Key('camera-problem')), findsOneWidget);
      expect(find.textContaining('Scan from image'), findsWidgets);
      await tapIt(tester, find.byKey(const Key('camera-close')));
      expect(find.byKey(const Key('camera-problem')), findsNothing);
    });

    testWidgets('mock mode says pickup needs Emulator/API mode', (
      tester,
    ) async {
      final c = await h.pumpApp(tester);
      await h.signInAs(tester, c, UserRole.driver);
      await h.go(tester, c, '/driver/pickup/SHP-01');
      expect(find.text('Needs Emulator/API mode'), findsOneWidget);
    });

    for (final size in const [
      Size(390, 844),
      Size(800, 1100),
      Size(1280, 900),
    ]) {
      testWidgets('pickup screen layout at $size', (tester) async {
        await pumpPickup(tester, FakePickup(), size: size);
        expect(tester.takeException(), isNull);
        await pumpPickup(
          tester,
          FakePickup()..state = 'pickup_view_done',
          size: size,
        );
        expect(find.text('Pickup complete'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  });
}

List<dynamic> fx2(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync())
        as List<dynamic>;
