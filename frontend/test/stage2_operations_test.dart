import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/domain/allocation.dart';
import 'package:pharmasentinel_ai/domain/batch_rules.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/supply_repository.dart';

import 'fixtures.dart';

/// Expects [body] to fail with [code] and returns the failure.
Future<AppFailure> failsWith(
  String code,
  Future<Object?> Function() body,
) async {
  try {
    await body();
  } on AppFailure catch (e) {
    expect(e.code, code, reason: e.message);
    return e;
  }
  fail('Expected AppFailure($code) but the call succeeded.');
}

CreateBatchRequest batchRequest({
  String? id,
  String productId = 'PRD-01',
  String number = 'TRM-2611-D',
  DateTime? mfg,
  DateTime? exp,
  int total = 400,
  List<int> cartons = const [100, 100, 100, 100],
}) => CreateBatchRequest(
  clientRequestId: id ?? key('batch'),
  productId: productId,
  batchNumber: number,
  manufacturedOn: mfg ?? DateTime.utc(2026, 11, 26),
  expiresOn: exp ?? DateTime.utc(2028, 11, 25),
  totalUnits: total,
  cartonUnits: cartons,
);

/// Snapshot of record counts, to prove that failed operations change nothing.
String counts(MockSupplyRepository r) {
  final db = r.database;
  return [
    db.batches.length,
    db.packages.length,
    db.shipments.length,
    db.orders.length,
    db.reservations.length,
    db.transportRequests.length,
    db.allocations.length,
    db.activity.length,
    db.notifications.length,
    db.packages.map((p) => '${p.id}:${p.state.wire}:${p.custodianId}').join(),
    db.transportRequests.map((t) => '${t.id}:${t.remainingCartons}').join(),
  ].join('|');
}

int totalUnits(MockSupplyRepository r) =>
    r.database.packages.fold(0, (s, p) => s + p.remainingUnits);

void main() {
  late MockSupplyRepository repo;
  setUp(() => repo = MockSupplyRepository(latency: Duration.zero));

  // =================================================================== A
  group('A. Batch creation', () {
    test(
      'valid batch creates cartons, QR IDs, audit and dashboard changes',
      () async {
        final before = await repo.dashboard(manufacturer);
        final res = await repo.createBatch(manufacturer, batchRequest());
        final b = res.batch;
        expect(b.id, 'BAT-05');
        expect(b.manufacturerId, 'ORG-M01');
        expect(b.status, BatchStatus.created);
        expect(b.createdBy, 'USR-M01');
        expect(b.createdAt, isNotNull);
        expect(b.ledgerStatus, LedgerStatus.notIntegrated);
        expect(b.ledgerTxRef, isNull);
        expect(res.packages.map((p) => p.id), [
          'PKG-028',
          'PKG-029',
          'PKG-030',
          'PKG-031',
        ]);
        expect(res.packages.map((p) => p.qrId).toSet().length, 4);
        expect(res.packages.every((p) => p.qrId == 'QR-${p.id}'), isTrue);
        expect(res.packages.every((p) => p.custodianId == 'FAC-M01'), isTrue);
        expect(res.packages.every((p) => p.ownerOrgId == 'ORG-M01'), isTrue);
        expect(res.packages.fold(0, (s, p) => s + p.initialUnits), 400);

        final batches = await repo.batches(manufacturer);
        expect(batches.first.id, 'BAT-05');
        final after = await repo.dashboard(manufacturer);
        int kpi(DashboardSummary d, String id) =>
            int.parse(d.kpis.firstWhere((k) => k.id == id).value);
        expect(kpi(after, 'batches'), kpi(before, 'batches') + 1);
        expect(
          kpi(after, 'pending_dispatch'),
          kpi(before, 'pending_dispatch') + 1,
        );
        final plant = after.chart.firstWhere((p) => p.label == 'At your plant');
        expect(plant.value, 5 + 4);
        final events = await repo.activity(manufacturer);
        expect(events.first.entityId, 'BAT-05');
        final notes = await repo.notifications(manufacturer);
        expect(notes.first.targetRoute, '/manufacturer/batches/BAT-05');
      },
    );

    test('carton quantities must add up to the batch total', () async {
      final snap = counts(repo);
      final e = await failsWith(
        'quantity_mismatch',
        () => repo.createBatch(
          manufacturer,
          batchRequest(total: 400, cartons: [100, 100, 150]),
        ),
      );
      expect(e.fieldErrors, contains('cartonUnits'));
      expect(counts(repo), snap);
    });

    test('rejects zero quantity, bad dates and empty cartons', () async {
      final snap = counts(repo);
      await failsWith(
        'validation_failed',
        () => repo.createBatch(
          manufacturer,
          batchRequest(total: 0, cartons: const []),
        ),
      );
      final e = await failsWith(
        'validation_failed',
        () => repo.createBatch(
          manufacturer,
          batchRequest(
            mfg: DateTime.utc(2026, 11, 20),
            exp: DateTime.utc(2026, 11, 10),
          ),
        ),
      );
      expect(e.fieldErrors['expiresOn'], contains('after the manufacturing'));
      await failsWith(
        'validation_failed',
        () => repo.createBatch(
          manufacturer,
          batchRequest(mfg: DateTime.utc(2026, 12, 5)),
        ),
      );
      await failsWith(
        'validation_failed',
        () => repo.createBatch(
          manufacturer,
          batchRequest(total: 400, cartons: [200, 0, 200]),
        ),
      );
      expect(counts(repo), snap);
    });

    test('duplicate batch numbers are rejected (case-insensitive)', () async {
      final snap = counts(repo);
      final e = await failsWith(
        'duplicate_batch_number',
        () => repo.createBatch(
          manufacturer,
          batchRequest(number: ' trm-2610-a '),
        ),
      );
      expect(e.fieldErrors['batchNumber'], contains('BAT-01'));
      expect(counts(repo), snap);
      await repo.createBatch(manufacturer, batchRequest(number: 'NEW-01'));
      await failsWith(
        'duplicate_batch_number',
        () => repo.createBatch(manufacturer, batchRequest(number: 'new-01')),
      );
    });

    test('product must exist and belong to the manufacturer', () async {
      await failsWith(
        'product_not_found',
        () => repo.createBatch(manufacturer, batchRequest(productId: 'PRD-99')),
      );
      final db = MockDatabase.seed();
      db.products.add(
        const Product(
          id: 'PRD-M02',
          manufacturerId: 'ORG-M02',
          name: 'Other maker product',
          category: 'Test',
          strength: '1 mg',
          form: 'Tablet',
          shelfLifeDays: 365,
          prescriptionRequired: true,
          storageProfileId: 'SP-AMB',
        ),
      );
      final r = MockSupplyRepository.withDatabase(db);
      await failsWith(
        'forbidden',
        () => r.createBatch(manufacturer, batchRequest(productId: 'PRD-M02')),
      );
    });

    test('only manufacturers may create batches', () async {
      for (final v in [warehouse, distributor, driver2, regulator]) {
        await failsWith('forbidden', () => repo.createBatch(v, batchRequest()));
      }
    });

    test(
      'IDs stay unique across several batches; idempotent replays',
      () async {
        final k = key('same');
        final a = await repo.createBatch(manufacturer, batchRequest(id: k));
        final replay = await repo.createBatch(
          manufacturer,
          batchRequest(id: k),
        );
        expect(replay.batch.id, a.batch.id);
        expect(repo.database.batches.length, 5);
        await failsWith(
          'idempotency_conflict',
          () => repo.createBatch(
            manufacturer,
            batchRequest(id: k, number: 'DIFFERENT-1'),
          ),
        );
        final b = await repo.createBatch(
          manufacturer,
          batchRequest(number: 'TRM-2611-E', total: 250, cartons: [125, 125]),
        );
        expect(b.batch.id, 'BAT-06');
        final ids = repo.database.packages.map((p) => p.id).toList();
        expect(ids.toSet().length, ids.length);
        final qr = repo.database.packages.map((p) => p.qrId).toList();
        expect(qr.toSet().length, qr.length);
      },
    );

    test('demo eligibility policy never marks documents verified', () async {
      final report = await repo.batchCreationEligibility(manufacturer);
      expect(report.eligible, isTrue);
      expect(report.policyId, 'demo_policy_v1');
      expect(
        report.checks
            .where((c) => c.id.endsWith('on_file'))
            .every((c) => c.detail.contains('Not verified')),
        isTrue,
      );
      expect(
        repo.database.documents.any((d) => d.status == DocumentStatus.verified),
        isFalse,
      );
      final db = MockDatabase.seed();
      final i = db.documents.indexWhere((d) => d.id == 'DOC-01');
      final d = db.documents[i];
      db.documents[i] = DocumentRecord(
        id: d.id,
        ownerId: d.ownerId,
        type: d.type,
        number: d.number,
        status: DocumentStatus.rejected,
        submittedAt: d.submittedAt,
        expiresAt: d.expiresAt,
      );
      final r = MockSupplyRepository.withDatabase(db);
      await failsWith(
        'not_eligible',
        () => r.createBatch(manufacturer, batchRequest()),
      );
    });

    test('even split helper always sums to the total', () {
      expect(splitEvenly(1000, 3), [334, 333, 333]);
      for (final (t, n) in [(7, 7), (100, 6), (99999, 60), (5, 2)]) {
        expect(splitEvenly(t, n).fold(0, (s, x) => s + x), t);
      }
    });
  });

  // =================================================================== B
  group('B. Dispatch to warehouse', () {
    Future<CreateBatchResponse> newBatch() =>
        repo.createBatch(manufacturer, batchRequest());

    test(
      'valid dispatch moves custody, keeps ownership, notifies warehouse',
      () async {
        final b = await newBatch();
        final ids = b.packages.take(3).map((p) => p.id).toList();
        final res = await repo.dispatchToWarehouse(
          manufacturer,
          DispatchRequest(
            clientRequestId: key(),
            batchId: b.batch.id,
            destinationFacilityId: 'FAC-W01',
            packageIds: ids,
          ),
        );
        final s = res.shipment;
        expect(s.id, 'SHP-07');
        expect(s.leg, ShipmentLeg.manufacturerToWarehouse);
        expect(s.status, ShipmentStatus.inTransit);
        expect(s.driverId, isNull, reason: 'no driver on this leg');
        expect(res.batch.status, BatchStatus.dispatched);
        for (final id in ids) {
          final p = repo.database.packages.firstWhere((x) => x.id == id);
          expect(p.custodianType, CustodianType.shipment);
          expect(p.custodianId, 'SHP-07');
          expect(p.ownerOrgId, 'ORG-M01');
          expect(p.state, PackageState.inTransit);
        }
        final incoming = await repo.shipments(
          warehouse,
          ShipmentScope.incoming,
        );
        expect(incoming.map((v) => v.shipment.id), contains('SHP-07'));
        final mine = await repo.shipments(
          manufacturer,
          ShipmentScope.ownProducts,
        );
        expect(mine.map((v) => v.shipment.id), contains('SHP-07'));
        final wNotes = await repo.notifications(warehouse);
        expect(wNotes.first.targetRoute, '/warehouse/incoming/SHP-07/receive');
        final opts = await repo.dispatchOptions(manufacturer);
        final left = opts.batches.firstWhere((c) => c.batch.id == b.batch.id);
        expect(left.cartonsAtPlant.length, 1);
      },
    );

    test('a carton can never be dispatched twice', () async {
      final b = await newBatch();
      final ids = [b.packages.first.id];
      DispatchRequest req() => DispatchRequest(
        clientRequestId: key(),
        batchId: b.batch.id,
        destinationFacilityId: 'FAC-W01',
        packageIds: ids,
      );
      await repo.dispatchToWarehouse(manufacturer, req());
      final snap = counts(repo);
      await failsWith(
        'already_dispatched',
        () => repo.dispatchToWarehouse(manufacturer, req()),
      );
      await failsWith(
        'duplicate_carton',
        () => repo.dispatchToWarehouse(
          manufacturer,
          DispatchRequest(
            clientRequestId: key(),
            batchId: b.batch.id,
            destinationFacilityId: 'FAC-W01',
            packageIds: [b.packages[1].id, b.packages[1].id],
          ),
        ),
      );
      expect(counts(repo), snap);
    });

    test('unauthorised dispatches are rejected without changes', () async {
      final b = await newBatch();
      final snap = counts(repo);
      DispatchRequest req({String dest = 'FAC-W01', List<String>? ids}) =>
          DispatchRequest(
            clientRequestId: key(),
            batchId: b.batch.id,
            destinationFacilityId: dest,
            packageIds: ids ?? [b.packages.first.id],
          );
      await failsWith(
        'forbidden',
        () => repo.dispatchToWarehouse(warehouse, req()),
      );
      await failsWith(
        'unauthorized_destination',
        () => repo.dispatchToWarehouse(manufacturer, req(dest: 'FAC-D01')),
      );
      await failsWith(
        'unexpected_carton',
        () => repo.dispatchToWarehouse(manufacturer, req(ids: ['PKG-019'])),
      );
      await failsWith(
        'validation_failed',
        () => repo.dispatchToWarehouse(manufacturer, req(ids: const [])),
      );
      expect(counts(repo), snap);
    });
  });

  // =================================================================== C
  group('C. Warehouse receipt and scanning', () {
    Future<ScanResult> scan(String code, {String shipment = 'SHP-02'}) =>
        repo.recordScan(
          warehouse,
          RecordScanRequest(shipmentId: shipment, code: code),
        );

    test('scan outcomes: match, duplicate, unexpected, unknown', () async {
      expect((await scan('qr-pkg-013')).attempt.outcome, ScanOutcome.accepted);
      expect((await scan('PKG-013')).attempt.outcome, ScanOutcome.duplicate);
      expect((await scan('PKG-001')).attempt.outcome, ScanOutcome.unexpected);
      expect(
        (await scan('QR-PKG-019')).attempt.outcome,
        ScanOutcome.unexpected,
      );
      final r = await scan('NOT-A-CODE');
      expect(r.attempt.outcome, ScanOutcome.unknown);
      expect(r.session.scannedPackageIds, ['PKG-013']);
      expect(r.session.rejected.length, 4);
      await failsWith('validation_failed', () => scan('   '));
    });

    test(
      'full receipt credits inventory once and updates the manufacturer',
      () async {
        final unitsBefore = totalUnits(repo);
        for (var n = 13; n <= 18; n++) {
          await scan('QR-PKG-0$n');
        }
        final view = await repo.receiptView(warehouse, 'SHP-02');
        expect(view!.scannedCount, 6);
        expect(view.missingCount, 0);
        final res = await repo.confirmReceipt(
          warehouse,
          ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
        );
        expect(res.shipment.status, ShipmentStatus.received);
        expect(res.creditedUnits, 600);
        expect(res.missingPackageIds, isEmpty);
        final inv = await repo.inventory(warehouse);
        expect(
          inv.firstWhere((l) => l.batch.id == 'BAT-02').availableUnits,
          600,
        );
        final p = repo.database.packages.firstWhere((x) => x.id == 'PKG-013');
        expect(p.ownerOrgId, 'ORG-W01');
        expect(p.custodianId, 'FAC-W01');
        expect(
          repo.database.batches.firstWhere((b) => b.id == 'BAT-02').status,
          BatchStatus.atWarehouse,
        );
        final mNotes = await repo.notifications(manufacturer);
        expect(mNotes.first.message, contains('received shipment SHP-02'));
        expect(totalUnits(repo), unitsBefore, reason: 'no units created');

        // Double receipt prevention.
        final snap = counts(repo);
        await failsWith(
          'already_received',
          () => repo.confirmReceipt(
            warehouse,
            ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
          ),
        );
        await failsWith('already_received', () => scan('QR-PKG-013'));
        expect(counts(repo), snap);
        final again = await repo.inventory(warehouse);
        expect(
          again.firstWhere((l) => l.batch.id == 'BAT-02').availableUnits,
          600,
        );
      },
    );

    test(
      'partial receipt needs confirmation, raises an alert, can complete',
      () async {
        for (var n = 13; n <= 16; n++) {
          await scan('PKG-0$n');
        }
        final snap = counts(repo);
        await failsWith(
          'partial_not_confirmed',
          () => repo.confirmReceipt(
            warehouse,
            ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
          ),
        );
        expect(counts(repo), snap);
        final partial = await repo.confirmReceipt(
          warehouse,
          ConfirmReceiptRequest(
            clientRequestId: key(),
            shipmentId: 'SHP-02',
            acceptPartial: true,
          ),
        );
        expect(partial.shipment.status, ShipmentStatus.partiallyReceived);
        expect(partial.creditedUnits, 400);
        expect(partial.missingPackageIds, ['PKG-017', 'PKG-018']);
        expect(partial.alertId, isNotNull);
        final missing = repo.database.packages.firstWhere(
          (p) => p.id == 'PKG-017',
        );
        expect(missing.custodianType, CustodianType.shipment);
        expect(missing.state, PackageState.inTransit);
        final regAlerts = await repo.alerts(regulator);
        expect(regAlerts.first.category, AlertCategory.scanMismatch);
        expect(
          (await repo.notifications(regulator)).first.targetRoute,
          '/regulator/alerts',
        );

        // Earlier cartons are now "already received"; the rest can follow.
        expect(
          (await scan('PKG-013')).attempt.outcome,
          ScanOutcome.alreadyReceived,
        );
        await scan('PKG-017');
        await scan('PKG-018');
        final rest = await repo.confirmReceipt(
          warehouse,
          ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
        );
        expect(rest.shipment.status, ShipmentStatus.received);
        expect(rest.creditedUnits, 200);
        final inv = await repo.inventory(warehouse);
        expect(
          inv.firstWhere((l) => l.batch.id == 'BAT-02').availableUnits,
          600,
        );
      },
    );

    test(
      'nothing scanned, wrong roles and other warehouses are rejected',
      () async {
        await failsWith(
          'nothing_scanned',
          () => repo.confirmReceipt(
            warehouse,
            ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
          ),
        );
        const otherWarehouse = Viewer(
          uid: 'USR-W99',
          role: UserRole.warehouse,
          organizationId: 'ORG-W99',
        );
        await failsWith(
          'forbidden',
          () => repo.recordScan(
            otherWarehouse,
            const RecordScanRequest(shipmentId: 'SHP-02', code: 'PKG-013'),
          ),
        );
        expect(await repo.receiptView(otherWarehouse, 'SHP-02'), isNull);
        await failsWith(
          'forbidden',
          () => repo.recordScan(
            distributor,
            const RecordScanRequest(shipmentId: 'SHP-02', code: 'PKG-013'),
          ),
        );
        await failsWith(
          'already_received',
          () => scan('PKG-001', shipment: 'SHP-03'),
        );
      },
    );

    test('end-to-end: created batch is dispatched and received', () async {
      final b = await repo.createBatch(manufacturer, batchRequest());
      final d = await repo.dispatchToWarehouse(
        manufacturer,
        DispatchRequest(
          clientRequestId: key(),
          batchId: b.batch.id,
          destinationFacilityId: 'FAC-W01',
          packageIds: [for (final p in b.packages) p.id],
        ),
      );
      for (final p in b.packages) {
        await scan(p.qrId, shipment: d.shipment.id);
      }
      await repo.confirmReceipt(
        warehouse,
        ConfirmReceiptRequest(
          clientRequestId: key(),
          shipmentId: d.shipment.id,
        ),
      );
      final trace = await repo.batchTrace(manufacturer, b.batch.id);
      expect(trace!.batch.status, BatchStatus.atWarehouse);
      expect(trace.cartonsByLocation, {'Bhiwandi Storage Hub': 4});
      expect(trace.events.length, greaterThanOrEqualTo(3));
      final mShip = await repo.shipments(
        manufacturer,
        ShipmentScope.ownProducts,
      );
      expect(
        mShip.firstWhere((s) => s.shipment.id == d.shipment.id).shipment.status,
        ShipmentStatus.received,
      );
    });
  });

  // =================================================================== D
  group('D. Distributor purchase requests', () {
    CreatePurchaseRequest order(
      int units, {
      String product = 'PRD-01',
      String seller = 'ORG-W01',
    }) => CreatePurchaseRequest(
      clientRequestId: key('order'),
      sellerOrgId: seller,
      items: [PurchaseItem(productId: product, requestedUnits: units)],
    );

    test('linked warehouse shows only eligible stock', () async {
      final options = await repo.supplierOptions(distributor);
      expect(options.single.organization.id, 'ORG-W01');
      final tram = options.single.products.single;
      expect(tram.product.id, 'PRD-01');
      expect(tram.availableUnits, 600, reason: 'PKG-005/006 are reserved');
      expect(tram.availableCartons, 6);
      expect(tram.cartonSizes, [100]);
    });

    test('valid request is pending and visible to the warehouse', () async {
      final res = await repo.createPurchaseRequest(distributor, order(300));
      final o = res.order;
      expect(o.id, 'ORD-06');
      expect(o.status, OrderStatus.pending);
      expect(o.buyerOrgId, 'ORG-D01');
      expect(o.sellerOrgId, 'ORG-W01');
      expect(o.destinationFacilityId, 'FAC-D01');
      expect(o.requestedBy, 'USR-D01');
      final sales = await repo.orders(warehouse, OrderDirection.sales);
      expect(sales.first.order.id, 'ORD-06');
      final dash = await repo.dashboard(warehouse);
      expect(dash.kpis.firstWhere((k) => k.id == 'requests').value, '2');
      final notes = await repo.notifications(warehouse);
      expect(notes.first.targetRoute, '/warehouse/orders/ORD-06');
    });

    test('quantities must be whole cartons; never rounded silently', () async {
      final snap = counts(repo);
      final e = await failsWith(
        'quantity_not_whole_cartons',
        () => repo.createPurchaseRequest(distributor, order(250)),
      );
      expect(e.message, contains('200 units (2 cartons)'));
      expect(e.message, contains('300 units (3 cartons)'));
      final q = await repo.quoteOrder(
        distributor,
        sellerOrgId: 'ORG-W01',
        productId: 'PRD-01',
        units: 250,
      );
      expect((q.exact, q.lowerUnits, q.higherUnits), (false, 200, 300));
      expect(counts(repo), snap);
    });

    test('invalid quantity, missing product, no stock, bad supplier', () async {
      final snap = counts(repo);
      await failsWith(
        'validation_failed',
        () => repo.createPurchaseRequest(distributor, order(0)),
      );
      await failsWith(
        'validation_failed',
        () => repo.createPurchaseRequest(distributor, order(-5)),
      );
      await failsWith(
        'insufficient_stock',
        () => repo.createPurchaseRequest(distributor, order(700)),
      );
      await failsWith(
        'product_not_found',
        () => repo.createPurchaseRequest(
          distributor,
          order(100, product: 'PRD-99'),
        ),
      );
      await failsWith(
        'insufficient_stock',
        () => repo.createPurchaseRequest(
          distributor,
          order(100, product: 'PRD-03'),
        ),
      );
      await failsWith(
        'unauthorized_supplier',
        () => repo.createPurchaseRequest(
          distributor,
          order(100, seller: 'ORG-D02'),
        ),
      );
      await failsWith(
        'unauthorized_supplier',
        () => repo.createPurchaseRequest(
          distributor,
          order(100, seller: 'ORG-M01'),
        ),
      );
      await failsWith(
        'forbidden',
        () => repo.createPurchaseRequest(warehouse, order(100)),
      );
      await failsWith(
        'forbidden',
        () => repo.createPurchaseRequest(pharmacy, order(100)),
      );
      expect(counts(repo), snap);
    });
  });

  // =================================================================== E
  group('E. FEFO review and reservation', () {
    Future<Order> place(MockSupplyRepository r, int units) async =>
        (await r.createPurchaseRequest(
          distributor,
          CreatePurchaseRequest(
            clientRequestId: key('o'),
            sellerOrgId: 'ORG-W01',
            items: [PurchaseItem(productId: 'PRD-01', requestedUnits: units)],
          ),
        )).order;

    Future<ReviewOrderResponse> accept(
      MockSupplyRepository r,
      String orderId, {
      bool partial = false,
    }) async {
      final plan = await r.reservationPlan(warehouse, orderId);
      return r.reviewOrder(
        warehouse,
        ReviewOrderRequest(
          clientRequestId: key('rv'),
          orderId: orderId,
          decision: ReviewDecision.accept,
          plannedPackageIds: plan.packageIds,
          acceptPartial: partial,
        ),
      );
    }

    test(
      'FEFO picks earliest expiry; excludes expired, held, reserved, opened',
      () async {
        final r = MockSupplyRepository.withDatabase(fefoScenario());
        final o = await place(r, 400);
        final plan = await r.reservationPlan(warehouse, o.id);
        expect(plan.packageIds, ['PKG-811', 'PKG-812', 'PKG-007', 'PKG-008']);
        expect(plan.outcome, PlanOutcome.full);
        final reasons = {for (final e in plan.excluded) e.packageId: e.reason};
        expect(reasons['PKG-821'], ExclusionReason.expired);
        expect(reasons['PKG-813'], ExclusionReason.held);
        expect(reasons['PKG-814'], ExclusionReason.opened);
        expect(reasons['PKG-005'], ExclusionReason.reserved);
        expect(plan.eligibleUnits, 800);
      },
    );

    test(
      'accepting reserves stock, opens a transport request, notifies',
      () async {
        final o = await place(repo, 300);
        final res = await accept(repo, o.id);
        expect(res.order.status, OrderStatus.accepted);
        expect(res.order.approvedUnits, 300);
        expect(res.reservation!.packageIds, ['PKG-007', 'PKG-008', 'PKG-009']);
        final t = res.transportRequest!;
        expect(t.id, 'TRQ-04');
        expect((t.totalCartons, t.remainingCartons), (3, 3));
        expect(t.status, TransportRequestStatus.open);
        expect(t.requiresColdChain, isFalse);
        for (final id in t.packageIds) {
          expect(
            repo.database.packages.firstWhere((p) => p.id == id).state,
            PackageState.reserved,
          );
        }
        final inv = await repo.inventory(warehouse);
        final bat01 = inv.firstWhere((l) => l.batch.id == 'BAT-01');
        expect((bat01.availableUnits, bat01.reservedUnits), (300, 500));
        expect(
          (await repo.notifications(distributor)).first.message,
          contains('accepted'),
        );
        // Eligible available drivers are notified; busy / off-duty are not.
        for (final v in [driver2, driver3, driver4, driver5]) {
          final n = await repo.notifications(v);
          expect(n.first.targetRoute, '/driver/requests/TRQ-04', reason: v.uid);
        }
        expect(await repo.notifications(driver6), isEmpty);
        expect(
          (await repo.notifications(driver1))
              .any((n) => n.message.contains('TRQ-04')),
          isFalse,
        );
        final dash = await repo.dashboard(warehouse);
        expect(dash.kpis.firstWhere((k) => k.id == 'reserved').value, '500');
      },
    );

    test('no duplicate reservations; stale plans are refused', () async {
      final a = await place(repo, 300);
      final b = await place(repo, 300);
      final stalePlan = await repo.reservationPlan(warehouse, b.id);
      await accept(repo, a.id);
      final snap = counts(repo);
      await failsWith('already_reviewed', () => accept(repo, a.id));
      await failsWith(
        'plan_changed',
        () => repo.reviewOrder(
          warehouse,
          ReviewOrderRequest(
            clientRequestId: key(),
            orderId: b.id,
            decision: ReviewDecision.accept,
            plannedPackageIds: stalePlan.packageIds,
          ),
        ),
      );
      expect(counts(repo), snap);
      final fresh = await repo.reservationPlan(warehouse, b.id);
      expect(fresh.packageIds, ['PKG-010', 'PKG-011', 'PKG-012']);
      expect(
        fresh.packageIds.toSet().intersection(stalePlan.packageIds.toSet()),
        isEmpty,
      );
    });

    test(
      'insufficient stock: partial needs confirmation, none must reject',
      () async {
        final big = await place(repo, 600);
        final late = await place(repo, 100);
        final first = await place(repo, 400);
        await accept(repo, first.id);
        final plan = await repo.reservationPlan(warehouse, big.id);
        expect(plan.outcome, PlanOutcome.partial);
        expect((plan.plannedUnits, plan.shortfallUnits), (200, 400));
        final snap = counts(repo);
        await failsWith('partial_not_confirmed', () => accept(repo, big.id));
        expect(counts(repo), snap);
        final res = await accept(repo, big.id, partial: true);
        expect(res.order.approvedUnits, 200);
        expect(res.order.decisionNote, contains('200 of 600'));
        expect(res.transportRequest!.totalCartons, 2);

        // All eligible stock is now reserved.
        final nothing = await repo.reservationPlan(warehouse, late.id);
        expect(nothing.outcome, PlanOutcome.none);
        await failsWith('insufficient_stock', () => accept(repo, late.id));
        await failsWith(
          'insufficient_stock',
          () => place(repo, 100),
        ); // new requests are refused up front
        final inv = await repo.inventory(warehouse);
        expect(inv.fold(0, (s, l) => s + l.availableUnits), 0);
      },
    );

    test('reject requires a reason and notifies the buyer', () async {
      final o = await place(repo, 100);
      await failsWith(
        'validation_failed',
        () => repo.reviewOrder(
          warehouse,
          ReviewOrderRequest(
            clientRequestId: key(),
            orderId: o.id,
            decision: ReviewDecision.reject,
            reason: 'no',
          ),
        ),
      );
      final res = await repo.reviewOrder(
        warehouse,
        ReviewOrderRequest(
          clientRequestId: key(),
          orderId: o.id,
          decision: ReviewDecision.reject,
          reason: 'Stock is held for a hospital tender.',
        ),
      );
      expect(res.order.status, OrderStatus.rejected);
      expect(res.order.decisionNote, contains('tender'));
      expect(
        (await repo.notifications(distributor)).first.message,
        contains('rejected'),
      );
    });

    test('only the supplier warehouse can review', () async {
      final o = await place(repo, 100);
      final plan = await repo.reservationPlan(warehouse, o.id);
      final req = ReviewOrderRequest(
        clientRequestId: key(),
        orderId: o.id,
        decision: ReviewDecision.accept,
        plannedPackageIds: plan.packageIds,
      );
      await failsWith('forbidden', () => repo.reviewOrder(distributor, req));
      await failsWith('forbidden', () => repo.reviewOrder(driver2, req));
      await failsWith(
        'forbidden',
        () => repo.reviewOrder(
          const Viewer(
            uid: 'X',
            role: UserRole.warehouse,
            organizationId: 'ORG-W99',
          ),
          req,
        ),
      );
    });
  });

  // =================================================================== F
  group('F. Driver requests and FIFO allocation', () {
    Future<AcceptTransportResponse> acceptAs(
      MockSupplyRepository r,
      Viewer v,
      String requestId, {
      String? id,
    }) => r.acceptTransportRequest(
      v,
      AcceptTransportRequest(
        clientRequestId: id ?? key('acc'),
        requestId: requestId,
      ),
    );

    Future<TransportRequest> openRequest(int units) async {
      final o = (await repo.createPurchaseRequest(
        distributor,
        CreatePurchaseRequest(
          clientRequestId: key('o'),
          sellerOrgId: 'ORG-W01',
          items: [PurchaseItem(productId: 'PRD-01', requestedUnits: units)],
        ),
      )).order;
      final plan = await repo.reservationPlan(warehouse, o.id);
      return (await repo.reviewOrder(
        warehouse,
        ReviewOrderRequest(
          clientRequestId: key('rv'),
          orderId: o.id,
          decision: ReviewDecision.accept,
          plannedPackageIds: plan.packageIds,
        ),
      )).transportRequest!;
    }

    test('100 cartons, 20-carton trucks: exactly five allocations', () async {
      final (db, drivers) = fifoScenario(
        count: 100,
        truckCapacities: List.filled(6, 20),
      );
      final r = MockSupplyRepository.withDatabase(db);
      final got = <String>[];
      for (final d in drivers.take(5)) {
        final res = await acceptAs(r, d, 'TRQ-90');
        expect(res.allocatedCartons, 20);
        got.addAll(res.allocation.packageIds);
      }
      expect(got.length, 100);
      expect(got.toSet().length, 100, reason: 'no carton allocated twice');
      final t = r.database.transportRequests.firstWhere(
        (x) => x.id == 'TRQ-90',
      );
      expect(
        (t.remainingCartons, t.status),
        (0, TransportRequestStatus.filled),
      );
      final snap = counts(r);
      await failsWith(
        'request_closed',
        () => acceptAs(r, drivers[5], 'TRQ-90'),
      );
      expect(counts(r), snap);
      expect(
        r.database.allocations.where((a) => a.requestId == 'TRQ-90').length,
        5,
      );
      expect(
        r.database.orders.firstWhere((o) => o.id == 'ORD-90').status,
        OrderStatus.allocated,
      );
      expect(
        simulateFifo(totalCartons: 100, truckCapacities: List.filled(6, 20)),
        [20, 20, 20, 20, 20, 0],
      );
    });

    test(
      'different truck capacities and insufficient total capacity',
      () async {
        final (db, drivers) = fifoScenario(
          count: 30,
          truckCapacities: [6, 4, 2, 20],
        );
        final r = MockSupplyRepository.withDatabase(db);
        final sizes = [
          for (final d in drivers)
            (await acceptAs(r, d, 'TRQ-90')).allocatedCartons,
        ];
        expect(sizes, [6, 4, 2, 18]);
        final (db2, two) = fifoScenario(count: 30, truckCapacities: [4, 2]);
        final r2 = MockSupplyRepository.withDatabase(db2);
        for (final d in two) {
          await acceptAs(r2, d, 'TRQ-90');
        }
        final t = r2.database.transportRequests.firstWhere(
          (x) => x.id == 'TRQ-90',
        );
        expect(t.remainingCartons, 24);
        expect(t.status, TransportRequestStatus.partiallyAllocated);
        for (final a in r2.database.allocations.where(
          (a) => a.requestId == 'TRQ-90',
        )) {
          final truck = r2.database.trucks.firstWhere((x) => x.id == a.truckId);
          expect(a.cartonCount, lessThanOrEqualTo(truck.capacityCartons));
        }
      },
    );

    test(
      'seed TRQ-01: first driver gets the last 2 cartons, next is refused',
      () async {
        final res = await acceptAs(repo, driver2, 'TRQ-01');
        expect(res.allocation.packageIds, ['PKG-005', 'PKG-006']);
        expect(res.request.status, TransportRequestStatus.filled);
        expect(res.shipment.status, ShipmentStatus.assigned);
        await failsWith(
          'request_closed',
          () => acceptAs(repo, driver3, 'TRQ-01'),
        );
      },
    );

    test(
      'partial allocation, idempotent replays, duplicate acceptance',
      () async {
        final t = await openRequest(600); // 6 cartons
        final k = key('same');
        final a = await acceptAs(repo, driver3, t.id, id: k); // cap 4
        expect(a.allocatedCartons, 4);
        expect(a.request.status, TransportRequestStatus.partiallyAllocated);
        expect(
          (await repo.orders(
            distributor,
            OrderDirection.purchases,
          )).firstWhere((o) => o.order.id == t.orderId).order.status,
          OrderStatus.partiallyAllocated,
        );
        final replay = await acceptAs(repo, driver3, t.id, id: k);
        expect(replay.allocation.id, a.allocation.id);
        expect(repo.database.allocations.length, 4);
        await failsWith(
          'already_accepted',
          () => acceptAs(repo, driver3, t.id),
        );
        final b = await acceptAs(repo, driver4, t.id); // cap 2
        expect(b.allocatedCartons, 2);
        expect(b.request.status, TransportRequestStatus.filled);
        expect(
          a.allocation.packageIds.toSet().intersection(
            b.allocation.packageIds.toSet(),
          ),
          isEmpty,
        );
        await failsWith('request_closed', () => acceptAs(repo, driver5, t.id));
      },
    );

    test('unavailable, busy, incompatible and unauthorised drivers', () async {
      final t = await openRequest(200);
      final snap = counts(repo);
      await failsWith(
        'driver_unavailable',
        () => acceptAs(repo, driver6, t.id),
      );
      await failsWith(
        'active_allocation_exists',
        () => acceptAs(repo, driver1, t.id),
      );
      await failsWith('forbidden', () => acceptAs(repo, warehouse, t.id));
      await failsWith('forbidden', () => acceptAs(repo, manufacturer, t.id));
      expect(counts(repo), snap);
      // A driver with an open allocation cannot take a second one.
      await acceptAs(repo, driver2, t.id);
      final t2 = await openRequest(100);
      await failsWith(
        'active_allocation_exists',
        () => acceptAs(repo, driver2, t2.id),
      );
      expect((await repo.driverWork(driver2))!.openRequests, isEmpty);
    });

    test('cold-chain loads need a refrigerated truck', () async {
      // Receive the insulin batch first, then order it.
      for (var n = 13; n <= 18; n++) {
        await repo.recordScan(
          warehouse,
          RecordScanRequest(shipmentId: 'SHP-02', code: 'PKG-0$n'),
        );
      }
      await repo.confirmReceipt(
        warehouse,
        ConfirmReceiptRequest(clientRequestId: key(), shipmentId: 'SHP-02'),
      );
      final o = (await repo.createPurchaseRequest(
        distributor,
        CreatePurchaseRequest(
          clientRequestId: key(),
          sellerOrgId: 'ORG-W01',
          items: const [PurchaseItem(productId: 'PRD-02', requestedUnits: 200)],
        ),
      )).order;
      final plan = await repo.reservationPlan(warehouse, o.id);
      final t = (await repo.reviewOrder(
        warehouse,
        ReviewOrderRequest(
          clientRequestId: key(),
          orderId: o.id,
          decision: ReviewDecision.accept,
          plannedPackageIds: plan.packageIds,
        ),
      )).transportRequest!;
      expect(t.requiresColdChain, isTrue);
      expect(
        (await repo.driverWork(driver2))!.openRequests.map((r) => r.id),
        isNot(contains(t.id)),
      );
      expect(
        (await repo.driverWork(driver3))!.openRequests.map((r) => r.id),
        contains(t.id),
      );
      await failsWith(
        'incompatible_truck',
        () => acceptAs(repo, driver2, t.id),
      );
      final ok = await acceptAs(repo, driver3, t.id);
      expect(ok.allocatedCartons, 2);
    });

    test('driver sees the manifest; warehouse sees the allocation', () async {
      final t = await openRequest(300);
      await acceptAs(repo, driver5, t.id);
      final work = await repo.driverWork(driver5);
      expect(work!.active!.shipment.status, ShipmentStatus.assigned);
      expect(work.active!.shipment.packageIds, [
        'PKG-007',
        'PKG-008',
        'PKG-009',
      ]);
      expect(work.truck.activeShipmentId, work.active!.shipment.id);
      expect(work.canAcceptNewRequest, isFalse);
      final board = await repo.transportBoard(warehouse);
      final row = board.firstWhere((b) => b.request.id == t.id);
      expect(row.allocations.single.driverName, 'Farah Khan (demo)');
      expect(
        (await repo.notifications(warehouse)).first.message,
        contains('accepted ${t.id}'),
      );
      final detail = await repo.transportRequestDetail(driver5, t.id);
      expect(detail!.allocations.single.allocation.driverId, 'DRV-05');
      // Another driver no longer sees the filled request.
      expect(await repo.transportRequestDetail(driver3, t.id), isNull);
    });

    test('availability toggle and eligibility report', () async {
      final off = await repo.setDriverAvailability(
        driver2,
        const SetAvailabilityRequest(available: false),
      );
      expect(off.available, isFalse);
      final work = await repo.driverWork(driver2);
      expect(work!.eligibility.eligible, isFalse);
      expect(work.openRequests, isEmpty);
      await failsWith(
        'active_allocation_exists',
        () => repo.setDriverAvailability(
          driver1,
          const SetAvailabilityRequest(available: false),
        ),
      );
    });
  });

  // ============================================================ cross-cutting
  group('Shared state, reset and consistency', () {
    test(
      'every carton has exactly one location and units are conserved',
      () async {
        final before = totalUnits(repo);
        final b = await repo.createBatch(manufacturer, batchRequest());
        expect(totalUnits(repo), before + 400);
        await repo.dispatchToWarehouse(
          manufacturer,
          DispatchRequest(
            clientRequestId: key(),
            batchId: b.batch.id,
            destinationFacilityId: 'FAC-W01',
            packageIds: [for (final p in b.packages) p.id],
          ),
        );
        expect(totalUnits(repo), before + 400);
        final ids = repo.database.packages.map((p) => p.id).toList();
        expect(ids.toSet().length, ids.length);
        for (final p in repo.database.packages) {
          expect(p.custodianId, isNotEmpty);
        }
      },
    );

    test('demo reset removes all new records', () async {
      final b = await repo.createBatch(manufacturer, batchRequest());
      await repo.dispatchToWarehouse(
        manufacturer,
        DispatchRequest(
          clientRequestId: key(),
          batchId: b.batch.id,
          destinationFacilityId: 'FAC-W01',
          packageIds: [b.packages.first.id],
        ),
      );
      await repo.acceptTransportRequest(
        driver2,
        AcceptTransportRequest(clientRequestId: key(), requestId: 'TRQ-01'),
      );
      await repo.resetDemo();
      final db = repo.database;
      expect(db.batches.length, 4);
      expect(db.packages.length, 27);
      expect(db.shipments.length, 6);
      expect(db.allocations.length, 3);
      expect(db.idempotency, isEmpty);
      expect(db.scanSessions, isEmpty);
      expect(
        db.transportRequests
            .firstWhere((t) => t.id == 'TRQ-01')
            .remainingCartons,
        2,
      );
    });

    test('DTOs serialise with camelCase keys and snake_case enum values', () {
      final json = ReviewOrderRequest(
        clientRequestId: 'k1',
        orderId: 'ORD-06',
        decision: ReviewDecision.accept,
        plannedPackageIds: const ['PKG-007'],
      ).toJson();
      expect(
        json.keys,
        containsAll(['clientRequestId', 'orderId', 'plannedPackageIds']),
      );
      expect(json['decision'], 'accept');
      final b = batchToJson(MockDatabase.seed().batches.first);
      expect(b['status'], 'in_distribution');
      expect(b['ledgerStatus'], 'not_integrated');
      expect(b['ledgerTxRef'], isNull);
      expect(isoDate(DateTime.utc(2026, 1, 5)), '2026-01-05');
    });

    test('extra demo drivers are separate from the six main accounts', () {
      expect(demoUsers.length, 6);
      expect(extraDemoDrivers.length, 5);
      expect(extraDemoDrivers.every((u) => u.role == UserRole.driver), isTrue);
    });
  });
}
