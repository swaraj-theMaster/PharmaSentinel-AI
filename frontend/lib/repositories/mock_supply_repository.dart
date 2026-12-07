import '../core/demo_clock.dart';
import '../core/failures.dart';
import '../core/formatters.dart';
import '../mock_data/seed.dart';
import '../models/models.dart';
import 'mock_operations.dart';
import 'supply_repository.dart';

/// In-memory implementation of [SupplyRepository] backed by [MockDatabase].
///
/// All business rules for derived numbers (KPIs, inventory, scoping) live
/// here, never in widgets, so the UI does not change when the real backend
/// replaces this class.
class MockSupplyRepository implements SupplyRepository {
  MockSupplyRepository({this.latency = const Duration(milliseconds: 250)})
    : _db = MockDatabase.seed() {
    _ops = MockOperations(() => _db);
  }

  /// Starts from a custom database (test scenarios, e.g. 100-carton FIFO).
  /// "Reset demo" still restores the standard seed.
  MockSupplyRepository.withDatabase(
    MockDatabase db, {
    this.latency = Duration.zero,
  }) : _db = db {
    _ops = MockOperations(() => _db);
  }

  /// Simulated network delay so loading states are visible. Zero in tests.
  final Duration latency;
  MockDatabase _db;
  late final MockOperations _ops;

  /// Direct read access for tests (inventory reconciliation checks).
  MockDatabase get database => _db;

  /// Sensor considered stale after this long without a heartbeat (illustrative).
  static const staleAfter = Duration(minutes: 15);

  Future<T> _respond<T>(T Function() body) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    return body();
  }

  // ---------------------------------------------------------------- scoping

  Set<String> _facilityIdsOf(String? orgId) => {
    for (final f in _db.facilities)
      if (f.organizationId == orgId) f.id,
  };

  bool _canSeeLinked(Viewer v, List<String> orgIds, List<String> driverIds) {
    if (v.isRegulator) return true;
    if (v.role == UserRole.driver) return driverIds.contains(v.driverId);
    return orgIds.contains(v.organizationId);
  }

  Facility _facility(String id) => _db.facilities.firstWhere((f) => f.id == id);
  Batch? _batch(String id) => _db.batches.where((b) => b.id == id).firstOrNull;
  Package? _package(String id) =>
      _db.packages.where((p) => p.id == id).firstOrNull;

  ShipmentView _view(Shipment s) => ShipmentView(
    shipment: s,
    source: _facility(s.sourceFacilityId),
    destination: _facility(s.destinationFacilityId),
    batchIds: {for (final id in s.packageIds) ?_package(id)?.batchId}.toList()
      ..sort(),
    driver: _db.drivers.where((d) => d.id == s.driverId).firstOrNull,
    truck: _db.trucks.where((t) => t.id == s.truckId).firstOrNull,
    journey: _db.journeys.where((j) => j.shipmentId == s.id).firstOrNull,
  );

  List<ShipmentView> _shipmentsFor(Viewer v, ShipmentScope scope) {
    final own = _facilityIdsOf(v.organizationId);
    bool include(Shipment s) => switch (scope) {
      ShipmentScope.incoming => own.contains(s.destinationFacilityId),
      ShipmentScope.outgoing => own.contains(s.sourceFacilityId),
      ShipmentScope.ownJourneys =>
        v.driverId != null && s.driverId == v.driverId,
      ShipmentScope.ownProducts => s.packageIds.any((id) {
        final batch = _batch(_package(id)?.batchId ?? '');
        return batch?.manufacturerId == v.organizationId;
      }),
      ShipmentScope.all => v.isRegulator,
    };
    final list = _db.shipments.where(include).map(_view).toList();
    // Active first, then most recent.
    list.sort((a, b) {
      final active =
          (b.shipment.status.isActive ? 1 : 0) -
          (a.shipment.status.isActive ? 1 : 0);
      if (active != 0) return active;
      final ad = a.shipment.dispatchedAt ?? DateTime(2000);
      final bd = b.shipment.dispatchedAt ?? DateTime(2000);
      return bd.compareTo(ad);
    });
    return list;
  }

  List<Alert> _alertsFor(Viewer v) =>
      _db.alerts
          .where((a) => _canSeeLinked(v, a.organizationIds, a.driverIds))
          .toList()
        ..sort((a, b) => b.raisedAt.compareTo(a.raisedAt));

  List<InventoryLine> _inventoryFor(Viewer v) {
    final facilities = v.isRegulator
        ? _db.facilities.map((f) => f.id).toSet()
        : _facilityIdsOf(v.organizationId);
    final lines = <InventoryLine>[];
    for (final facilityId in facilities) {
      final byBatch = <String, List<Package>>{};
      for (final p in _db.packages) {
        if (p.custodianType == CustodianType.facility &&
            p.custodianId == facilityId &&
            p.state != PackageState.dispensed) {
          byBatch.putIfAbsent(p.batchId, () => []).add(p);
        }
      }
      byBatch.forEach((batchId, pkgs) {
        final batch = _batch(batchId)!;
        int sum(PackageState s) => pkgs
            .where((p) => p.state == s)
            .fold(0, (t, p) => t + p.remainingUnits);
        lines.add(
          InventoryLine(
            facilityId: facilityId,
            batch: batch,
            product: _db.products.firstWhere((p) => p.id == batch.productId),
            availableUnits: sum(PackageState.available),
            reservedUnits: sum(PackageState.reserved),
            heldUnits: sum(PackageState.held),
            expiredUnits: sum(PackageState.expired),
            cartons: pkgs.length,
          ),
        );
      });
    }
    // FEFO: earliest expiry first.
    lines.sort((a, b) => a.batch.expiresAt.compareTo(b.batch.expiresAt));
    return lines;
  }

  SensorView _sensorView(SensorReading r) {
    final profile = _db.storageProfiles.firstWhere(
      (p) => p.id == r.storageProfileId,
    );
    final stale = DemoClock.now.difference(r.heartbeatAt) > staleAfter;
    final outside =
        r.temperatureC < profile.minTempC ||
        r.temperatureC > profile.maxTempC ||
        r.humidityPct < profile.minHumidityPct ||
        r.humidityPct > profile.maxHumidityPct;
    return SensorView(
      reading: r,
      profile: profile,
      health: stale
          ? SensorHealth.stale
          : outside
          ? SensorHealth.excursion
          : SensorHealth.normal,
    );
  }

  List<SensorView> _sensorsFor(Viewer v) {
    final own = _facilityIdsOf(v.organizationId);
    bool visible(SensorReading r) {
      if (v.isRegulator) return true;
      if (r.facilityId != null) return own.contains(r.facilityId);
      final s = _db.shipments.where((s) => s.id == r.shipmentId).firstOrNull;
      if (s == null) return false;
      if (v.role == UserRole.driver) return s.driverId == v.driverId;
      return own.contains(s.sourceFacilityId) ||
          own.contains(s.destinationFacilityId);
    }

    return _db.sensors.where(visible).map(_sensorView).toList();
  }

  bool _nearExpiry(Batch b) =>
      b.expiresAt.difference(DemoClock.now) <= const Duration(days: 90);

  static Kpi _kpi(
    String id,
    String label,
    int value,
    String caption, {
    KpiEmphasis? emphasis,
  }) => Kpi(
    id: id,
    label: label,
    value: formatCount(value),
    caption: caption,
    emphasis: emphasis ?? KpiEmphasis.neutral,
  );

  static KpiEmphasis _attentionIf(int value) =>
      value > 0 ? KpiEmphasis.attention : KpiEmphasis.good;

  // ---------------------------------------------------------------- API

  @override
  Future<ReferenceData> referenceData() => _respond(
    () => ReferenceData(
      organizations: _db.organizations,
      facilities: _db.facilities,
      products: _db.products,
      storageProfiles: _db.storageProfiles,
      drivers: _db.drivers,
      trucks: _db.trucks,
    ),
  );

  @override
  Future<DashboardSummary> dashboard(Viewer v) => _respond(() {
    final openAlerts = _alertsFor(v).where((a) => a.status.isUnresolved).length;
    return switch (v.role) {
      UserRole.manufacturer => _manufacturerDashboard(v, openAlerts),
      UserRole.warehouse => _warehouseDashboard(v, openAlerts),
      UserRole.driver => _driverDashboard(v, openAlerts),
      UserRole.distributor => _distributorDashboard(v, openAlerts),
      UserRole.pharmacy => _pharmacyDashboard(v, openAlerts),
      UserRole.regulator => _regulatorDashboard(v),
    };
  });

  DashboardSummary _manufacturerDashboard(Viewer v, int openAlerts) {
    final own = _db.batches.where((b) => b.manufacturerId == v.organizationId);
    final ownBatchIds = own.map((b) => b.id).toSet();
    final pkgs = _db.packages.where((p) => ownBatchIds.contains(p.batchId));
    final plant = _facilityIdsOf(v.organizationId);
    final active = _shipmentsFor(
      v,
      ShipmentScope.ownProducts,
    ).where((s) => s.shipment.status.isActive);
    int cartonsAt(UserRole type) => pkgs.where((p) {
      if (p.custodianType != CustodianType.facility) return false;
      final f = _facility(p.custodianId);
      final org = _db.organizations.firstWhere((o) => o.id == f.organizationId);
      return org.type == type && !plant.contains(f.id);
    }).length;
    final pending = own
        .where(
          (b) => pkgs.any(
            (p) =>
                p.batchId == b.id &&
                p.custodianType == CustodianType.facility &&
                plant.contains(p.custodianId),
          ),
        )
        .length;
    final nearExpiry = own.where(_nearExpiry).length;
    return DashboardSummary(
      kpis: [
        _kpi('batches', 'Batches created', own.length, 'All time'),
        _kpi(
          'pending_dispatch',
          'Pending dispatch',
          pending,
          'Batches with cartons at your plant',
          emphasis: _attentionIf(pending),
        ),
        _kpi(
          'awaiting_receipt',
          'Awaiting warehouse receipt',
          active
              .where(
                (s) => s.shipment.leg == ShipmentLeg.manufacturerToWarehouse,
              )
              .length,
          'Dispatched, not confirmed',
        ),
        _kpi(
          'active_trucks',
          'Trucks carrying your stock',
          active.where((s) => s.shipment.driverId != null).length,
          'Active downstream journeys',
        ),
        _kpi(
          'near_expiry',
          'Near-expiry batches',
          nearExpiry,
          'Expiring within 90 days',
          emphasis: _attentionIf(nearExpiry),
        ),
        _kpi(
          'alerts',
          'Open alerts',
          openAlerts,
          'Need attention',
          emphasis: _attentionIf(openAlerts),
        ),
      ],
      chartTitle: 'Where your cartons are now',
      chartUnit: 'cartons',
      chart: [
        ChartPoint(
          'At your plant',
          pkgs.where((p) => plant.contains(p.custodianId)).length,
        ),
        ChartPoint(
          'In transit',
          pkgs.where((p) => p.state == PackageState.inTransit).length,
        ),
        ChartPoint('At warehouses', cartonsAt(UserRole.warehouse)),
        ChartPoint('At distributors', cartonsAt(UserRole.distributor)),
        ChartPoint('At pharmacies', cartonsAt(UserRole.pharmacy)),
      ],
    );
  }

  DashboardSummary _warehouseDashboard(Viewer v, int openAlerts) {
    final stock = _inventoryFor(v);
    final available = stock.fold(0, (s, l) => s + l.availableUnits);
    final reserved = stock.fold(0, (s, l) => s + l.reservedUnits);
    final pendingRequests = _db.orders
        .where(
          (o) =>
              o.sellerOrgId == v.organizationId &&
              o.status == OrderStatus.pending,
        )
        .length;
    final sensorIssues = _sensorsFor(v)
        .where((s) => s.reading.facilityId != null)
        .where((s) => s.health != SensorHealth.normal)
        .length;
    final byProduct = <String, int>{};
    for (final l in stock) {
      byProduct.update(
        l.product.name,
        (x) => x + l.totalUnits,
        ifAbsent: () => l.totalUnits,
      );
    }
    return DashboardSummary(
      kpis: [
        _kpi(
          'incoming',
          'Incoming shipments',
          _shipmentsFor(
            v,
            ShipmentScope.incoming,
          ).where((s) => s.shipment.status.isActive).length,
          'From manufacturers',
        ),
        _kpi(
          'available',
          'Available units',
          available,
          'Ready to allocate',
          emphasis: KpiEmphasis.good,
        ),
        _kpi(
          'reserved',
          'Reserved units',
          reserved,
          'Held for accepted orders',
        ),
        _kpi(
          'requests',
          'Pending distributor requests',
          pendingRequests,
          'Waiting for your decision',
          emphasis: _attentionIf(pendingRequests),
        ),
        _kpi(
          'trucks',
          'Active outgoing trucks',
          _shipmentsFor(
            v,
            ShipmentScope.outgoing,
          ).where((s) => s.shipment.status.isActive).length,
          'Left your facility',
        ),
        _kpi(
          'sensors',
          'Sensor issues',
          sensorIssues,
          'Excursion or stale (simulated)',
          emphasis: _attentionIf(sensorIssues),
        ),
      ],
      chartTitle: 'Stock held by product',
      chartUnit: 'units',
      chart: [for (final e in byProduct.entries) ChartPoint(e.key, e.value)],
    );
  }

  DashboardSummary _driverDashboard(Viewer v, int openAlerts) {
    final truck = _db.trucks.where((t) => t.driverId == v.driverId).firstOrNull;
    final mine = _shipmentsFor(v, ShipmentScope.ownJourneys);
    final active = mine.where((s) => s.shipment.status.isActive).firstOrNull;
    final done = mine.where(
      (s) => s.shipment.status == ShipmentStatus.received,
    );
    final open = _ops.visibleRequestsFor(v).length;
    return DashboardSummary(
      kpis: [
        _kpi(
          'capacity',
          'Truck capacity',
          truck?.capacityCartons ?? 0,
          'Standardized cartons',
        ),
        _kpi(
          'load',
          'Current load',
          active?.shipment.cartonCount ?? 0,
          active == null ? 'No active journey' : 'Cartons on board',
        ),
        _kpi(
          'open_requests',
          'Open transport requests',
          open,
          'You can accept these now',
        ),
        _kpi(
          'completed',
          'Completed deliveries',
          done.length,
          'All time',
          emphasis: KpiEmphasis.good,
        ),
        _kpi(
          'alerts',
          'Open alerts',
          openAlerts,
          'Linked to your journeys',
          emphasis: _attentionIf(openAlerts),
        ),
      ],
      chartTitle: 'Cartons carried per journey',
      chartUnit: 'cartons',
      chart: [
        for (final s in mine.reversed)
          ChartPoint(
            '${s.shipment.id} · ${s.shipment.status.isActive ? 'in progress' : formatDate(s.shipment.receivedAt ?? s.shipment.dispatchedAt!)}',
            s.shipment.cartonCount,
          ),
      ],
    );
  }

  DashboardSummary _distributorDashboard(Viewer v, int openAlerts) {
    final stock = _inventoryFor(v);
    final available = stock.fold(0, (s, l) => s + l.availableUnits);
    final pharmacyRequests = _db.orders
        .where(
          (o) =>
              o.sellerOrgId == v.organizationId &&
              o.status == OrderStatus.pending,
        )
        .length;
    final openPurchases = _db.orders
        .where((o) => o.buyerOrgId == v.organizationId && o.status.isOpen)
        .length;
    return DashboardSummary(
      kpis: [
        _kpi(
          'incoming',
          'Incoming shipments',
          _shipmentsFor(
            v,
            ShipmentScope.incoming,
          ).where((s) => s.shipment.status.isActive).length,
          'Trucks on the way to you',
        ),
        _kpi(
          'outgoing',
          'Outgoing shipments',
          _shipmentsFor(
            v,
            ShipmentScope.outgoing,
          ).where((s) => s.shipment.status.isActive).length,
          'To pharmacies',
        ),
        _kpi(
          'available',
          'Available units',
          available,
          'In your depot',
          emphasis: KpiEmphasis.good,
        ),
        _kpi(
          'pharmacy_requests',
          'Pharmacy requests',
          pharmacyRequests,
          'Waiting for your decision',
          emphasis: _attentionIf(pharmacyRequests),
        ),
        _kpi(
          'purchases',
          'Open purchase orders',
          openPurchases,
          'Placed with warehouses',
        ),
        _kpi(
          'alerts',
          'Open alerts',
          openAlerts,
          'Need attention',
          emphasis: _attentionIf(openAlerts),
        ),
      ],
      chartTitle: 'Stock by batch (FEFO order)',
      chartUnit: 'units',
      chart: [
        for (final l in stock)
          ChartPoint(
            '${l.batch.id} · exp ${formatDate(l.batch.expiresAt)}',
            l.totalUnits,
          ),
      ],
    );
  }

  DashboardSummary _pharmacyDashboard(Viewer v, int openAlerts) {
    final stock = _inventoryFor(v);
    final available = stock.fold(0, (s, l) => s + l.availableUnits);
    final records = _db.dispensing.where(
      (d) => d.pharmacyOrgId == v.organizationId,
    );
    final last30 = records.where(
      (d) => DemoClock.now.difference(d.dispensedAt).inDays < 30,
    );
    final pendingOrders = _db.orders
        .where((o) => o.buyerOrgId == v.organizationId && o.status.isOpen)
        .length;
    final nearExpiry = stock.where((l) => _nearExpiry(l.batch)).length;
    int weekTotal(int week) => records
        .where((d) {
          final days = DemoClock.now.difference(d.dispensedAt).inDays;
          return days >= week * 7 && days < (week + 1) * 7;
        })
        .fold(0, (s, d) => s + d.units);
    return DashboardSummary(
      kpis: [
        _kpi(
          'available',
          'Available units',
          available,
          'Ready to dispense',
          emphasis: KpiEmphasis.good,
        ),
        _kpi(
          'pending_orders',
          'Open orders',
          pendingOrders,
          'Waiting for delivery',
        ),
        _kpi(
          'dispensed',
          'Units dispensed',
          last30.fold(0, (s, d) => s + d.units),
          'Last 30 days · ${last30.length} records',
        ),
        _kpi(
          'near_expiry',
          'Near-expiry batches',
          nearExpiry,
          'Expiring within 90 days',
          emphasis: _attentionIf(nearExpiry),
        ),
        _kpi(
          'alerts',
          'Open alerts',
          openAlerts,
          'Need attention',
          emphasis: _attentionIf(openAlerts),
        ),
      ],
      chartTitle: 'Units dispensed per week',
      chartUnit: 'units',
      chart: [
        ChartPoint('3 weeks ago', weekTotal(3)),
        ChartPoint('2 weeks ago', weekTotal(2)),
        ChartPoint('Last week', weekTotal(1)),
        ChartPoint('This week', weekTotal(0)),
      ],
    );
  }

  DashboardSummary _regulatorDashboard(Viewer v) {
    final alerts = _alertsFor(v).where((a) => a.status.isUnresolved).toList();
    final highOrCritical = alerts
        .where(
          (a) =>
              a.severity == AlertSeverity.high ||
              a.severity == AlertSeverity.critical,
        )
        .length;
    final awaitingReview = _db.documents
        .where(
          (d) =>
              d.status == DocumentStatus.submitted ||
              d.status == DocumentStatus.underReview,
        )
        .length;
    return DashboardSummary(
      kpis: [
        _kpi(
          'organizations',
          'Registered organisations',
          _db.organizations.length,
          'Fictional demo entities',
        ),
        _kpi(
          'active_shipments',
          'Active shipments',
          _db.shipments.where((s) => s.status.isActive).length,
          'Across the network',
        ),
        _kpi(
          'alerts',
          'Unresolved alerts',
          alerts.length,
          'All categories',
          emphasis: _attentionIf(alerts.length),
        ),
        _kpi(
          'high_alerts',
          'High / critical alerts',
          highOrCritical,
          'Need human review',
          emphasis: highOrCritical > 0
              ? KpiEmphasis.critical
              : KpiEmphasis.good,
        ),
        _kpi(
          'documents',
          'Documents awaiting review',
          awaitingReview,
          'OCR needs the local server (Emulator/API mode)',
        ),
        const Kpi(
          id: 'compliance',
          label: 'Compliance scores',
          value: 'Not computed',
          caption: 'Compliance scoring needs the local server',
        ),
      ],
      chartTitle: 'Unresolved alerts by severity',
      chartUnit: 'alerts',
      chart: [
        for (final s in AlertSeverity.values.reversed)
          ChartPoint(s.label, alerts.where((a) => a.severity == s).length),
      ],
    );
  }

  @override
  Future<List<Alert>> alerts(Viewer viewer) =>
      _respond(() => _alertsFor(viewer));

  @override
  Future<Alert> updateAlertStatus(
    Viewer viewer,
    String alertId,
    AlertStatus next,
  ) {
    return _respond(() {
      if (!viewer.isRegulator) {
        throw const AppFailure(
          'forbidden',
          'Only the regulator can change alert review status.',
        );
      }
      final index = _db.alerts.indexWhere((a) => a.id == alertId);
      if (index < 0) throw const AppFailure('not_found', 'Alert not found.');
      final current = _db.alerts[index];
      if (!current.status.allowedNext.contains(next)) {
        throw AppFailure(
          'conflict',
          'An alert that is "${current.status.label}" cannot become "${next.label}".',
        );
      }
      final updated = current.copyWith(status: next);
      _db.alerts[index] = updated;
      return updated;
    });
  }

  @override
  Future<List<ActivityEvent>> activity(Viewer viewer) => _respond(
    () =>
        _db.activity
            .where((e) => _canSeeLinked(viewer, e.organizationIds, e.driverIds))
            .toList()
          ..sort((a, b) => b.occurredAt.compareTo(a.occurredAt)),
  );

  @override
  Future<List<AppNotification>> notifications(Viewer viewer) => _respond(
    () =>
        _db.notifications.where((n) => n.recipientUid == viewer.uid).toList()
          ..sort((a, b) => b.createdAt.compareTo(a.createdAt)),
  );

  @override
  Future<void> markNotificationRead(Viewer viewer, String notificationId) =>
      _respond(() {
        final i = _db.notifications.indexWhere(
          (n) => n.id == notificationId && n.recipientUid == viewer.uid,
        );
        if (i >= 0) _db.notifications[i] = _db.notifications[i].markRead();
      });

  @override
  Future<void> markAllNotificationsRead(Viewer viewer) => _respond(() {
    for (var i = 0; i < _db.notifications.length; i++) {
      if (_db.notifications[i].recipientUid == viewer.uid) {
        _db.notifications[i] = _db.notifications[i].markRead();
      }
    }
  });

  @override
  Future<List<Batch>> batches(Viewer viewer) => _respond(() {
    final list = _db.batches.where(
      (b) => viewer.isRegulator || b.manufacturerId == viewer.organizationId,
    );
    return list.toList()
      ..sort((a, b) => b.manufacturedAt.compareTo(a.manufacturedAt));
  });

  @override
  Future<BatchTrace?> batchTrace(Viewer viewer, String batchId) => _respond(() {
    final batch = _batch(batchId.trim().toUpperCase());
    if (batch == null) return null;
    if (!viewer.isRegulator && batch.manufacturerId != viewer.organizationId) {
      return null;
    }
    final packages = _db.packages.where((p) => p.batchId == batch.id).toList();
    final pkgIds = packages.map((p) => p.id).toSet();
    final shipments =
        _db.shipments
            .where((s) => s.packageIds.any(pkgIds.contains))
            .map(_view)
            .toList()
          ..sort(
            (a, b) => (a.shipment.dispatchedAt ?? DateTime(2000)).compareTo(
              b.shipment.dispatchedAt ?? DateTime(2000),
            ),
          );
    final shipmentIds = shipments.map((s) => s.shipment.id).toSet();
    final events =
        _db.activity
            .where(
              (e) => e.entityId == batch.id || shipmentIds.contains(e.entityId),
            )
            .toList()
          ..sort((a, b) => a.occurredAt.compareTo(b.occurredAt));
    final byLocation = <String, int>{};
    for (final p in packages) {
      final label = switch (p.custodianType) {
        CustodianType.facility => _facility(p.custodianId).name,
        CustodianType.driver => 'On a truck (in transit)',
        CustodianType.shipment => 'Dispatched (in transit)',
      };
      byLocation.update(label, (x) => x + 1, ifAbsent: () => 1);
    }
    return BatchTrace(
      batch: batch,
      product: _db.products.firstWhere((p) => p.id == batch.productId),
      packages: packages,
      shipments: shipments,
      events: events,
      cartonsByLocation: byLocation,
    );
  });

  @override
  Future<List<InventoryLine>> inventory(Viewer viewer) =>
      _respond(() => _inventoryFor(viewer));

  @override
  Future<List<OrderView>> orders(
    Viewer viewer,
    OrderDirection direction,
  ) => _respond(() {
    final list = _db.orders
        .where((o) {
          if (viewer.isRegulator) return true;
          return direction == OrderDirection.purchases
              ? o.buyerOrgId == viewer.organizationId
              : o.sellerOrgId == viewer.organizationId;
        })
        .map(
          (o) => OrderView(
            order: o,
            buyer: _db.organizations.firstWhere((x) => x.id == o.buyerOrgId),
            seller: _db.organizations.firstWhere((x) => x.id == o.sellerOrgId),
            destination: _facility(o.destinationFacilityId),
          ),
        );
    return list.toList()
      ..sort((a, b) => b.order.requestedAt.compareTo(a.order.requestedAt));
  });

  @override
  Future<List<ShipmentView>> shipments(Viewer viewer, ShipmentScope scope) =>
      _respond(() => _shipmentsFor(viewer, scope));

  @override
  Future<List<TransportRequest>> transportRequests(Viewer viewer) =>
      _respond(() {
        final own = _facilityIdsOf(viewer.organizationId);
        return _db.transportRequests.where((r) {
          if (viewer.isRegulator) return true;
          if (viewer.role == UserRole.driver) {
            return _ops.visibleRequestsFor(viewer).any((x) => x.id == r.id);
          }
          return own.contains(r.sourceFacilityId);
        }).toList()..sort((a, b) => b.createdAt.compareTo(a.createdAt));
      });

  @override
  Future<DriverWork?> driverWork(Viewer viewer) => _respond(() {
    final driver = _db.drivers
        .where((d) => d.id == viewer.driverId)
        .firstOrNull;
    if (driver == null) return null;
    final truck = _db.trucks.firstWhere((t) => t.id == driver.truckId);
    final mine = _shipmentsFor(viewer, ShipmentScope.ownJourneys);
    final active = mine.where((s) => s.shipment.status.isActive).firstOrNull;
    return DriverWork(
      manifest: [
        for (final id in active?.shipment.packageIds ?? const <String>[])
          if (_package(id) case final p?) ManifestLine(p, _batch(p.batchId)!),
      ],
      driver: driver,
      truck: truck,
      openRequests: _ops.visibleRequestsFor(viewer),
      active: active,
      history: mine.where((s) => !s.shipment.status.isActive).toList(),
      eligibility: _ops.driverEligibility(driver),
    );
  });

  @override
  Future<List<DocumentRecord>> documents(Viewer viewer) => _respond(
    () => _db.documents
        .where(
          (d) =>
              viewer.isRegulator ||
              d.ownerId == viewer.organizationId ||
              (viewer.driverId != null && d.ownerId == viewer.driverId),
        )
        .toList(),
  );

  @override
  Future<List<SensorView>> sensors(Viewer viewer) =>
      _respond(() => _sensorsFor(viewer));

  @override
  Future<List<DispensingRecord>> dispensing(Viewer viewer) => _respond(() {
    if (!viewer.isRegulator && viewer.role != UserRole.pharmacy) {
      return const <DispensingRecord>[];
    }
    return _db.dispensing
        .where(
          (d) => viewer.isRegulator || d.pharmacyOrgId == viewer.organizationId,
        )
        .toList()
      ..sort((a, b) => b.dispensedAt.compareTo(a.dispensedAt));
  });

  @override
  Future<List<StateActivity>> stateActivity(Viewer viewer) => _respond(() {
    if (!viewer.isRegulator) {
      throw const AppFailure(
        'forbidden',
        'The heatmap is available to the regulator only.',
      );
    }
    final codes = _db.organizations.map((o) => o.stateCode).toSet();
    return [
      for (final code in codes)
        StateActivity(
          stateCode: code,
          stateName: indianStateNames[code] ?? code,
          alertCount: _db.alerts.where((a) => a.stateCode == code).length,
          organizationCount: _db.organizations
              .where((o) => o.stateCode == code)
              .length,
        ),
    ]..sort((a, b) => b.alertCount.compareTo(a.alertCount));
  });

  @override
  Future<List<Organization>> organizations(Viewer viewer) => _respond(
    () => _db.organizations
        .where((o) => viewer.isRegulator || o.id == viewer.organizationId)
        .toList(),
  );

  @override
  Future<void> resetDemo() => _respond(() {
    _db = MockDatabase.seed();
  });

  // ------------------------------------------------ Stage 2 operations
  // Business rules live in MockOperations; each call is one synchronous
  // (serialised) update after the simulated network delay.

  @override
  Future<EligibilityReport> batchCreationEligibility(Viewer viewer) =>
      _respond(() => _ops.batchEligibility(viewer));

  @override
  Future<CreateBatchResponse> createBatch(
    Viewer viewer,
    CreateBatchRequest request,
  ) => _respond(() => _ops.createBatch(viewer, request));

  @override
  Future<DispatchOptions> dispatchOptions(Viewer viewer) =>
      _respond(() => _ops.dispatchOptions(viewer));

  @override
  Future<DispatchResponse> dispatchToWarehouse(
    Viewer viewer,
    DispatchRequest request,
  ) => _respond(() => _ops.dispatch(viewer, request));

  @override
  Future<ReceiptView?> receiptView(Viewer viewer, String shipmentId) =>
      _respond(() => _ops.receiptView(viewer, shipmentId));

  @override
  Future<ScanResult> recordScan(Viewer viewer, RecordScanRequest request) =>
      _respond(() => _ops.recordScan(viewer, request));

  @override
  Future<ScanSession> clearScans(Viewer viewer, String shipmentId) =>
      _respond(() => _ops.clearScans(viewer, shipmentId));

  @override
  Future<ConfirmReceiptResponse> confirmReceipt(
    Viewer viewer,
    ConfirmReceiptRequest request,
  ) => _respond(() => _ops.confirmReceipt(viewer, request));

  @override
  Future<List<SupplierOption>> supplierOptions(Viewer viewer) =>
      _respond(() => _ops.supplierOptions(viewer));

  @override
  Future<OrderQuote> quoteOrder(
    Viewer viewer, {
    required String sellerOrgId,
    required String productId,
    required int units,
  }) => _respond(() => _ops.quote(viewer, sellerOrgId, productId, units));

  @override
  Future<CreatePurchaseResponse> createPurchaseRequest(
    Viewer viewer,
    CreatePurchaseRequest request,
  ) => _respond(() => _ops.createPurchaseRequest(viewer, request));

  @override
  Future<OrderView?> order(Viewer viewer, String orderId) =>
      _respond(() => _ops.orderView(viewer, orderId));

  @override
  Future<ReservationPlan> reservationPlan(Viewer viewer, String orderId) =>
      _respond(() => _ops.reservationPlan(viewer, orderId));

  @override
  Future<ReviewOrderResponse> reviewOrder(
    Viewer viewer,
    ReviewOrderRequest request,
  ) => _respond(() => _ops.reviewOrder(viewer, request));

  @override
  Future<List<TransportRequestView>> transportBoard(Viewer viewer) =>
      _respond(() => _ops.transportBoard(viewer));

  @override
  Future<TransportRequestView?> transportRequestDetail(
    Viewer viewer,
    String requestId,
  ) => _respond(() => _ops.transportRequestDetail(viewer, requestId));

  @override
  Future<AcceptTransportResponse> acceptTransportRequest(
    Viewer viewer,
    AcceptTransportRequest request,
  ) => _respond(() => _ops.acceptTransportRequest(viewer, request));

  @override
  Future<Driver> setDriverAvailability(
    Viewer viewer,
    SetAvailabilityRequest request,
  ) => _respond(() => _ops.setDriverAvailability(viewer, request.available));
}
