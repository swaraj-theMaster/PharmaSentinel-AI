import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/supply_repository.dart';

Viewer viewerFor(UserRole role) =>
    Viewer.fromUser(demoUsers.firstWhere((u) => u.role == role));

void main() {
  late MockSupplyRepository repo;
  setUp(() => repo = MockSupplyRepository(latency: Duration.zero));

  group('Seed data integrity', () {
    final db = MockDatabase.seed();

    test('six demo accounts, one per role, with the documented emails', () {
      expect(demoUsers.map((u) => u.role).toSet(), UserRole.values.toSet());
      for (final u in demoUsers) {
        expect(u.email, '${u.role.wire}@demo.example');
        expect(u.status, AccountStatus.active);
      }
    });

    test('IDs are unique', () {
      void unique(Iterable<String> ids, String what) =>
          expect(ids.toSet().length, ids.length, reason: what);
      unique(db.packages.map((p) => p.id), 'packages');
      unique(db.packages.map((p) => p.qrId), 'qr');
      unique(db.batches.map((b) => b.id), 'batches');
      unique(db.shipments.map((s) => s.id), 'shipments');
      unique(db.alerts.map((a) => a.id), 'alerts');
      unique(db.orders.map((o) => o.id), 'orders');
    });

    test('carton counts match each batch (no double counting)', () {
      for (final b in db.batches) {
        final cartons = db.packages.where((p) => p.batchId == b.id).toList();
        expect(cartons.length, b.cartonCount, reason: b.id);
        expect(
          cartons.fold(0, (s, p) => s + p.initialUnits),
          b.totalUnits,
          reason: b.id,
        );
      }
    });

    test('pharmacy carton units reconcile with dispensing records', () {
      final dispensed = db.dispensing.fold(0, (s, d) => s + d.units);
      final pkg = db.packages.firstWhere((p) => p.id == 'PKG-024');
      expect(pkg.initialUnits - pkg.remainingUnits, dispensed);
    });

    test('transport allocation respects truck capacity', () {
      for (final a in db.allocations) {
        final truck = db.trucks.firstWhere((t) => t.id == a.truckId);
        expect(a.cartonCount, lessThanOrEqualTo(truck.capacityCartons));
      }
      final trq = db.transportRequests.firstWhere((r) => r.id == 'TRQ-01');
      final allocated = db.allocations
          .where((a) => a.requestId == 'TRQ-01')
          .fold(0, (s, a) => s + a.cartonCount);
      expect(trq.totalCartons - trq.remainingCartons, allocated);
    });

    test('every ledger reference is null and not integrated', () {
      for (final b in db.batches) {
        expect(b.ledgerTxRef, isNull);
        expect(b.ledgerStatus, LedgerStatus.notIntegrated);
      }
    });

    test('no document is marked verified in Stage 1', () {
      expect(
        db.documents.where((d) => d.status == DocumentStatus.verified),
        isEmpty,
      );
    });

    test('notification targets stay inside the recipient portal', () {
      for (final n in db.notifications) {
        final user = demoUsers.firstWhere((u) => u.uid == n.recipientUid);
        expect(n.targetRoute, startsWith('/${user.role.wire}/'), reason: n.id);
      }
    });
  });

  group('Scoping', () {
    test('manufacturer only sees own batches; others see none', () async {
      expect((await repo.batches(viewerFor(UserRole.manufacturer))).length, 4);
      expect(await repo.batches(viewerFor(UserRole.warehouse)), isEmpty);
      expect((await repo.batches(viewerFor(UserRole.regulator))).length, 4);
    });

    test('alerts are scoped to linked organisations / drivers', () async {
      final all = await repo.alerts(viewerFor(UserRole.regulator));
      expect(all.length, 10);
      final pharmacy = await repo.alerts(viewerFor(UserRole.pharmacy));
      expect(
        pharmacy.every((a) => a.organizationIds.contains('ORG-P01')),
        isTrue,
      );
      final driver = await repo.alerts(viewerFor(UserRole.driver));
      expect(driver.every((a) => a.driverIds.contains('DRV-01')), isTrue);
      expect(driver, isNotEmpty);
    });

    test('inventory is derived from cartons and FEFO-ordered', () async {
      final wh = await repo.inventory(viewerFor(UserRole.warehouse));
      expect(wh.fold(0, (s, l) => s + l.availableUnits), 600);
      expect(wh.fold(0, (s, l) => s + l.reservedUnits), 200);
      final dist = await repo.inventory(viewerFor(UserRole.distributor));
      expect(dist.single.availableUnits, 300);
      final ph = await repo.inventory(viewerFor(UserRole.pharmacy));
      expect(ph.single.availableUnits, 70);
      final all = await repo.inventory(viewerFor(UserRole.regulator));
      for (var i = 1; i < all.length; i++) {
        expect(
          all[i - 1].batch.expiresAt.isAfter(all[i].batch.expiresAt),
          isFalse,
        );
      }
    });

    test('manufacturer chart accounts for every carton exactly once', () async {
      final d = await repo.dashboard(viewerFor(UserRole.manufacturer));
      expect(d.chart.fold(0, (s, p) => s + p.value), 27);
    });

    test('every role gets a distinct dashboard', () async {
      final titles = <String>{};
      for (final role in UserRole.values) {
        final d = await repo.dashboard(viewerFor(role));
        expect(d.kpis, isNotEmpty);
        titles.add(d.chartTitle);
      }
      expect(titles.length, UserRole.values.length);
    });

    test('dispensing records are hidden from non-pharmacy roles', () async {
      expect(await repo.dispensing(viewerFor(UserRole.distributor)), isEmpty);
      expect((await repo.dispensing(viewerFor(UserRole.pharmacy))).length, 4);
    });

    test('heatmap is regulator-only', () async {
      expect(
        () => repo.stateActivity(viewerFor(UserRole.warehouse)),
        throwsA(isA<AppFailure>()),
      );
      final states = await repo.stateActivity(viewerFor(UserRole.regulator));
      expect(states.fold(0, (s, x) => s + x.alertCount), 10);
    });

    test('batch trace hides other manufacturers batches', () async {
      expect(
        await repo.batchTrace(viewerFor(UserRole.manufacturer), 'BAT-01'),
        isNotNull,
      );
      expect(
        await repo.batchTrace(viewerFor(UserRole.distributor), 'BAT-01'),
        isNull,
      );
      expect(
        await repo.batchTrace(viewerFor(UserRole.regulator), 'bat-04'),
        isNotNull,
      );
    });
  });

  group('Mutations', () {
    test('alert transitions are validated and regulator-only', () async {
      final reg = viewerFor(UserRole.regulator);
      final a = await repo.updateAlertStatus(
        reg,
        'ALT-01',
        AlertStatus.acknowledged,
      );
      expect(a.status, AlertStatus.acknowledged);
      expect(
        () => repo.updateAlertStatus(reg, 'ALT-01', AlertStatus.open),
        throwsA(isA<AppFailure>()),
      );
      expect(
        () => repo.updateAlertStatus(
          viewerFor(UserRole.warehouse),
          'ALT-02',
          AlertStatus.acknowledged,
        ),
        throwsA(isA<AppFailure>()),
      );
    });

    test('reset restores seed state', () async {
      final v = viewerFor(UserRole.manufacturer);
      await repo.markAllNotificationsRead(v);
      expect((await repo.notifications(v)).every((n) => n.read), isTrue);
      await repo.resetDemo();
      expect((await repo.notifications(v)).where((n) => !n.read).length, 2);
    });
  });

  group('Mock auth', () {
    late MockAuthRepository auth;
    setUp(() => auth = MockAuthRepository(latency: Duration.zero));

    test('demo accounts sign in with the demo password only', () async {
      final u = await auth.signIn('Warehouse@demo.example', demoPassword);
      expect(u.role, UserRole.warehouse);
      expect(
        () => auth.signIn('warehouse@demo.example', 'wrong-pass1'),
        throwsA(isA<AppFailure>()),
      );
    });

    test(
      'registration creates a pending account and refuses regulator',
      () async {
        final u = await auth.register(
          const RegistrationRequest(
            displayName: 'Test',
            email: 't@example.com',
            password: 'abc12345',
            role: UserRole.pharmacy,
            details: {},
          ),
        );
        expect(u.status, AccountStatus.pending);
        expect(
          () => auth.register(
            const RegistrationRequest(
              displayName: 'R',
              email: 'r@example.com',
              password: 'abc12345',
              role: UserRole.regulator,
              details: {},
            ),
          ),
          throwsA(isA<AppFailure>()),
        );
        expect(
          () => auth.register(
            const RegistrationRequest(
              displayName: 'Dup',
              email: 'pharmacy@demo.example',
              password: 'abc12345',
              role: UserRole.pharmacy,
              details: {},
            ),
          ),
          throwsA(isA<AppFailure>()),
        );
      },
    );
  });

  test('ShipmentScope.all is empty for non-regulators', () async {
    expect(
      await repo.shipments(viewerFor(UserRole.warehouse), ShipmentScope.all),
      isEmpty,
    );
    expect(
      (await repo.shipments(
        viewerFor(UserRole.regulator),
        ShipmentScope.all,
      )).length,
      6,
    );
  });
}
