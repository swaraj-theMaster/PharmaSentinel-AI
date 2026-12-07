// Stage 7: real API responses (delivery receipt, patients, prescriptions, simulated identity,
// dispensing, carton inventory, trace) parse into the Flutter models; the receipt screen, the
// pharmacy patient / dispensing screens and the regulator quality-hold view work with a fake
// repository built from those responses; Mock mode explains that API mode is needed; layouts.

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
import 'package:pharmasentinel_ai/repositories/distribution_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

dynamic fx(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

AppUser user(UserRole role) => AppUser(
  uid: 'USR-${role.wire}',
  role: role,
  displayName: '${role.label} (demo)',
  email: '${role.wire}@demo.example',
  status: AccountStatus.active,
  organizationId: switch (role) {
    UserRole.pharmacy => 'ORG-P01',
    UserRole.distributor => 'ORG-D01',
    UserRole.regulator => null,
    _ => 'ORG-W01',
  },
  isDemoAccount: true,
);

/// Plays back recorded server answers.
class FakeDist implements DistributionRepository {
  String deliveryFx = 'delivery_view_arrived';
  final calls = <String>[];
  int scans = 0;

  @override
  bool get supported => true;
  @override
  Future<DeliveryView?> delivery(String shipmentId) async =>
      DeliveryView(fx(deliveryFx) as Json);
  @override
  Future<(ScanAttempt, DeliveryView)> scan(
    String shipmentId,
    String code,
  ) async {
    calls.add('scan $code');
    scans++;
    if (code.startsWith('BAT')) {
      final j = fx('delivery_scan_batch_code') as Json;
      return (
        scanAttemptFromJson(j['attempt'] as Json),
        DeliveryView(j['delivery'] as Json),
      );
    }
    final j = fx('delivery_scan_accepted') as Json;
    return (
      scanAttemptFromJson(j['attempt'] as Json),
      DeliveryView(j['delivery'] as Json),
    );
  }

  @override
  Future<DeliveryView> restart(String shipmentId) async =>
      DeliveryView(fx(deliveryFx) as Json);
  @override
  Future<void> reportProblem(
    String s,
    String kind,
    String note,
    List<String> p,
    String c,
  ) async => calls.add('problem $kind $note ${p.join(',')}');
  @override
  Future<ConfirmDeliveryResult> confirm(
    String s,
    String c, {
    bool acceptPartial = false,
    String? note,
  }) async {
    calls.add('confirm partial=$acceptPartial');
    deliveryFx = 'delivery_view_received';
    return ConfirmDeliveryResult(fx('delivery_confirm') as Json);
  }

  @override
  Future<List<Json>> qualityHolds() async => [
    {
      'package': {
        ...(fx('trace_pkg024') as Json)['package'] as Json,
        'state': 'held',
        'holdReason': 'Test hold',
      },
      'productName': 'Tramadol',
      'facility': {'name': 'Bengaluru Depot'},
      'alerts': <Json>[],
    },
  ];
  @override
  Future<void> decideHold(String p, String d, String r, String c) async =>
      calls.add('hold $p $d');
  @override
  Future<List<PatientRecord>> patients({String? query}) async => [
    for (final p in fx('patients_pharmacy') as List) PatientRecord(p as Json),
  ];
  @override
  Future<(PatientRecord, String)> createPatient(
    String n,
    String c, {
    String? referralIssuer,
  }) async {
    calls.add('create $n');
    final j = fx('patient_create') as Json;
    return (PatientRecord(j['patient'] as Json), j['referralId'] as String);
  }

  @override
  Future<PatientDetail> patient(String id) async =>
      PatientDetail(fx('patient_detail') as Json);
  @override
  Future<void> updatePatient(
    String id,
    String crid, {
    String? displayName,
    String? status,
  }) async => calls.add('update $id $status');
  @override
  Future<(EligibilityReport, PrescriptionRecord?)> checkPrescription({
    required String prescriptionId,
    required String patientId,
    String? referralId,
    String? productId,
    int? units,
  }) async {
    calls.add('check $prescriptionId');
    final j = fx(
      prescriptionId == 'RX-04' ? 'rx_check_expired' : 'rx_check_valid',
    ) as Json;
    return (
      eligibilityFromJson(j),
      j['prescription'] == null
          ? null
          : PrescriptionRecord(j['prescription'] as Json),
    );
  }

  @override
  Future<Json> confirmIdentity(String p, String r, String x, String c) async {
    calls.add('identity $p $x');
    return fx('identity_confirmation') as Json;
  }

  @override
  Future<StockOptions> stock(String productId) async =>
      StockOptions(fx('dispensing_stock') as Json);
  @override
  Future<Json> preview(DispenseRequestData d) async =>
      fx('dispensing_preview') as Json;
  @override
  Future<Json> dispense(DispenseRequestData d, String crid) async {
    calls.add('dispense ${d.packageId} ${d.units} ${d.identityConfirmationId}');
    return fx('dispensing_confirm') as Json;
  }

  @override
  Future<List<Json>> dispensingHistory() async => [
    for (final x in fx('dispensing_pharmacy_after') as List) x as Json,
  ];
  @override
  Future<CartonInventory> cartonInventory() async =>
      CartonInventory(fx('carton_inventory_pharmacy') as Json);
  @override
  Future<Json?> trace(String packageId) async => fx('trace_pkg024') as Json;
}

Future<FakeDist> pumpAt(
  WidgetTester tester,
  String path, {
  FakeDist? fake,
  UserRole role = UserRole.distributor,
  Size size = const Size(1280, 900),
  AppConfig config = apiConfig,
}) async {
  final f = fake ?? FakeDist();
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
        if (config.isApi) distributionRepositoryProvider.overrideWithValue(f),
        initialUserProvider.overrideWithValue(user(role)),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  ProviderScope.containerOf(tester.element(find.byType(PharmaSentinelApp)))
      .read(routerProvider)
      .go(path);
  await tester.pumpAndSettle();
  return f;
}

Future<void> tapKey(WidgetTester tester, String key) async {
  final f = find.byKey(Key(key));
  // centre it (the top of the page is under the app bar)
  await Scrollable.ensureVisible(tester.element(f), alignment: 0.5);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

void main() {
  group('Stage 7 API fixtures parse', () {
    test('delivery receipt views and confirmation', () {
      final v = DeliveryView(fx('delivery_view_arrived') as Json);
      expect(v.canReceive, isTrue);
      expect(v.shipment.status, ShipmentStatus.awaitingReceipt);
      expect(v.journey!.status, JourneyStatus.arrived);
      expect(v.manifest.length, v.expectedCartons);
      expect(v.manifest.every((l) => l.status == 'expected'), isTrue);
      final r = ConfirmDeliveryResult(fx('delivery_confirm') as Json);
      expect(r.journeyCompleted && r.truckReleased, isTrue);
      expect(r.received.length, v.expectedCartons);
      final after = DeliveryView(fx('delivery_view_received') as Json);
      expect(after.shipment.status, ShipmentStatus.received);
      expect(after.journey!.status, JourneyStatus.completed);
      expect(after.canReceive, isFalse);
      expect(
        (fx('error_delivery_already_received') as Json)['code'],
        'already_received',
      );
      final batch = fx('delivery_scan_batch_code') as Json;
      expect(
        scanAttemptFromJson(batch['attempt'] as Json).outcome,
        ScanOutcome.batchCode,
      );
    });

    test('patients, prescriptions, identity, stock, dispensing, trace', () {
      final ps = [
        for (final p in fx('patients_pharmacy') as List)
          PatientRecord(p as Json),
      ];
      expect(ps.map((p) => p.id), contains('PAT-0001'));
      expect(ps.every((p) => p.displayName.endsWith('(demo)')), isTrue);
      final d = PatientDetail(fx('patient_detail') as Json);
      expect(
        d.prescriptions.map((r) => r.eligibility),
        containsAll(['valid', 'expired']),
      );
      expect(
        eligibilityFromJson(fx('rx_check_valid') as Json).eligible,
        isTrue,
      );
      expect(
        eligibilityFromJson(fx('rx_check_expired') as Json).eligible,
        isFalse,
      );
      final idc = (fx('identity_confirmation') as Json)['confirmation'] as Json;
      expect(idc['mode'], 'simulated');
      final st = StockOptions(fx('dispensing_stock') as Json);
      expect(st.cartons.first.recommended, isTrue);
      final done = fx('dispensing_confirm') as Json;
      expect((done['dispensing'] as Json)['ledgerTxRef'], isNull);
      expect((done['package'] as Json)['remainingUnits'], 65);
      final reg = [
        for (final x in fx('dispensing_regulator_after') as List)
          dispensingFromJson(x as Json),
      ];
      expect(reg, isNotEmpty);
      expect(
        (fx('dispensing_regulator_after') as List).every(
          (x) => (x as Json)['patientId'] == null,
        ),
        isTrue,
      );
      expect(
        (fx('error_identity_used') as Json)['code'],
        'identity_already_used',
      );
      final inv = CartonInventory(fx('carton_inventory_distributor') as Json);
      expect(inv.cartons, isNotEmpty);
      final tr = fx('trace_pkg024') as Json;
      final c = tr['conservation'] as Json;
      expect(
        c['initialUnits'],
        (c['remainingUnits'] as int) + (c['dispensedUnits'] as int),
      );
    });
  });

  group('delivery receipt screen', () {
    testWidgets('receiver scans (simulate), confirm unlocks, success panel', (
      tester,
    ) async {
      final f = await pumpAt(tester, '/distributor/incoming/SHP-08/receive');
      expect(find.text('Receive delivery SHP-08'), findsOneWidget);
      expect(find.byKey(const Key('delivery-scan')), findsOneWidget);
      final confirm = tester.widget<ButtonStyleButton>(
        find.byKey(const Key('delivery-confirm')),
      );
      expect(confirm.onPressed, isNull, reason: 'nothing scanned yet');
      await tester.enterText(find.byKey(const Key('delivery-code')), 'BAT-01');
      await tapKey(tester, 'delivery-check');
      expect(find.textContaining('BATCH code'), findsOneWidget);
      await tapKey(tester, 'delivery-simulate');
      expect(f.calls.last, startsWith('scan QR-'));
      // the recorded answer after the last accepted scan has everything matched
      await tapKey(tester, 'delivery-confirm');
      await tester.tap(find.text('Confirm receipt').last);
      await tester.pumpAndSettle();
      expect(f.calls, contains('confirm partial=false'));
      expect(find.byKey(const Key('delivery-done')), findsOneWidget);
      expect(find.text('Delivery received'), findsOneWidget);
    });

    testWidgets(
      'report a problem needs a description and the cartons for damage',
      (tester) async {
        final f = await pumpAt(tester, '/distributor/incoming/SHP-08/receive');
        await tapKey(tester, 'delivery-report');
        await tester.tap(find.byKey(const Key('problem-send')));
        await tester.pumpAndSettle();
        expect(find.textContaining('at least 5 characters'), findsOneWidget);
        await tester.enterText(
          find.byKey(const Key('problem-note')),
          'Two cartons are missing',
        );
        await tester.tap(find.byKey(const Key('problem-send')));
        await tester.pumpAndSettle();
        expect(
          f.calls.single,
          startsWith('problem missing Two cartons are missing'),
        );
      },
    );

    testWidgets('an already received delivery is read-only', (tester) async {
      final f = FakeDist()..deliveryFx = 'delivery_view_received';
      await pumpAt(tester, '/distributor/incoming/SHP-08/receive', fake: f);
      expect(find.byKey(const Key('delivery-scan')), findsNothing);
      expect(find.byKey(const Key('not-receivable')), findsOneWidget);
    });

    testWidgets('Mock mode explains that receipt needs API mode', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/distributor/incoming/SHP-08/receive',
        config: AppConfig.mockDefault,
      );
      expect(find.text('Needs Emulator/API mode'), findsOneWidget);
    });

    for (final size in const [
      Size(390, 844),
      Size(800, 1000),
      Size(1280, 900),
    ]) {
      testWidgets('receipt screen layout at ${size.width.toInt()} px', (
        tester,
      ) async {
        await pumpAt(
          tester,
          '/pharmacy/incoming/SHP-08/receive',
          role: UserRole.pharmacy,
          size: size,
        );
        expect(tester.takeException(), isNull);
        await tester.scrollUntilVisible(
          find.byKey(const Key('delivery-line-PKG-010')),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('pharmacy patients and dispensing', () {
    testWidgets('patients list, search field and new fictional patient', (
      tester,
    ) async {
      final f = await pumpAt(
        tester,
        '/pharmacy/patients',
        role: UserRole.pharmacy,
      );
      expect(find.byKey(const Key('patient-PAT-0001')), findsOneWidget);
      expect(find.textContaining('Fictional demo records only'), findsWidgets);
      await tapKey(tester, 'new-patient');
      await tester.enterText(
        find.byKey(const Key('patient-name')),
        'Test Person',
      );
      await tester.tap(find.byKey(const Key('patient-save')));
      await tester.pumpAndSettle();
      expect(f.calls, contains('create Test Person'));
    });

    testWidgets(
      'dispensing wizard: prescription → simulated fingerprint → carton → review → dispense',
      (tester) async {
        final f = await pumpAt(
          tester,
          '/pharmacy/dispense?patient=PAT-0001',
          role: UserRole.pharmacy,
        );
        expect(find.byKey(const Key('rx-RX-01')), findsOneWidget);
        await tapKey(tester, 'rx-RX-01');
        expect(f.calls, contains('check RX-01'));
        expect(find.byKey(const Key('simulate-fingerprint')), findsOneWidget);
        expect(find.textContaining('no fingerprint is read'), findsOneWidget);
        await tapKey(tester, 'simulate-fingerprint');
        expect(find.byKey(const Key('identity-ok')), findsOneWidget);
        expect(find.byKey(const Key('carton-PKG-024')), findsOneWidget);
        await tester.enterText(find.byKey(const Key('dispense-units')), '5');
        await tapKey(tester, 'dispense-review');
        await tapKey(tester, 'dispense-confirm');
        await tester.tap(find.text('Dispense').last);
        await tester.pumpAndSettle();
        expect(f.calls.last, startsWith('dispense PKG-024 5 IDC-'));
        expect(find.byKey(const Key('dispense-done')), findsOneWidget);
      },
    );

    testWidgets('an expired prescription stops the wizard before identity', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/pharmacy/dispense?patient=PAT-0001',
        role: UserRole.pharmacy,
      );
      await tapKey(tester, 'rx-RX-04');
      expect(find.byKey(const Key('simulate-fingerprint')), findsNothing);
    });

    testWidgets('patients page needs API mode in Mock mode', (tester) async {
      await pumpAt(
        tester,
        '/pharmacy/patients',
        role: UserRole.pharmacy,
        config: AppConfig.mockDefault,
      );
      expect(find.text('Needs Emulator/API mode'), findsOneWidget);
    });

    for (final size in const [Size(390, 844), Size(1280, 900)]) {
      testWidgets('dispense layout at ${size.width.toInt()} px', (
        tester,
      ) async {
        await pumpAt(
          tester,
          '/pharmacy/dispense?patient=PAT-0001',
          role: UserRole.pharmacy,
          size: size,
        );
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('inventory, trace and quality holds', () {
    testWidgets('carton inventory card with trace dialog', (tester) async {
      await pumpAt(tester, '/pharmacy/inventory', role: UserRole.pharmacy);
      final row = find.byKey(const Key('carton-row-PKG-024'));
      await tester.scrollUntilVisible(
        row,
        300,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(row);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('trace-conservation')), findsOneWidget);
    });

    testWidgets('regulator decision needs the confirmation tick', (
      tester,
    ) async {
      final f = await pumpAt(
        tester,
        '/regulator/holds',
        role: UserRole.regulator,
      );
      await tapKey(tester, 'decide-PKG-024');
      final save = tester.widget<ButtonStyleButton>(
        find.byKey(const Key('hold-save')),
      );
      expect(save.onPressed, isNull);
      await tester.enterText(
        find.byKey(const Key('hold-remarks')),
        'Kept for the demo review',
      );
      await tester.tap(find.byKey(const Key('hold-confirm')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('hold-save')));
      await tester.pumpAndSettle();
      expect(f.calls.single, 'hold PKG-024 keep_hold');
    });
  });

  test('a failure keeps its server code', () {
    const e = AppFailure('stock_held', 'held');
    expect(e.code, 'stock_held');
  });
}
