import 'dart:convert';

import '../core/demo_clock.dart';
import '../core/failures.dart';
import '../core/formatters.dart';
import '../domain/allocation.dart';
import '../domain/batch_rules.dart';
import '../domain/fefo.dart';
import '../mock_data/seed.dart';
import '../models/models.dart';
import 'supply_repository.dart';

/// Stage 2 operational workflows on the in-memory [MockDatabase].
///
/// Every method is **synchronous**: it validates everything first, then
/// applies all changes in one uninterrupted step. Because Dart runs one
/// piece of synchronous code at a time, two operations can never interleave –
/// this is how "one serialised mock update" is achieved. It is a
/// demonstration of the business rules, **not** proof of distributed
/// concurrency safety; Stage 3 must use Firestore transactions.
///
/// An operation that throws [AppFailure] has changed nothing.
class MockOperations {
  MockOperations(this._dbOf);

  final MockDatabase Function() _dbOf;
  MockDatabase get _db => _dbOf();

  // ================================================================ helpers

  /// Strictly increasing timestamps just after the frozen demo clock.
  DateTime _now() => DemoClock.now.add(Duration(seconds: ++_db.clockTicks));

  /// Current demo time without advancing it (for read-only checks).
  DateTime get _today => DemoClock.now;

  static String nextId(String prefix, Iterable<String> existing, int width) {
    var max = 0;
    final re = RegExp('^$prefix-(\\d+)\$');
    for (final id in existing) {
      final m = re.firstMatch(id);
      if (m != null) {
        final n = int.parse(m.group(1)!);
        if (n > max) max = n;
      }
    }
    return '$prefix-${(max + 1).toString().padLeft(width, '0')}';
  }

  /// Runs [body] once per idempotency key. Replays return the stored
  /// response; reusing a key for a different payload is rejected.
  T _once<T extends Object>(
    String operation,
    Viewer v,
    String clientRequestId,
    Map<String, Object?> payload,
    T Function() body,
  ) {
    if (clientRequestId.trim().isEmpty) {
      throw const AppFailure(
        'validation_failed',
        'The request is missing its request ID (clientRequestId).',
      );
    }
    final key = '$operation:${v.uid}:$clientRequestId';
    final fingerprint = jsonEncode(Map.of(payload)..remove('clientRequestId'));
    final hit = _db.idempotency[key];
    if (hit != null) {
      if (hit.$1 != fingerprint) {
        throw const AppFailure(
          'idempotency_conflict',
          'This request ID was already used for a different request.',
        );
      }
      return hit.$2 as T;
    }
    final result = body();
    _db.idempotency[key] = (fingerprint, result);
    return result;
  }

  void _requireRole(Viewer v, UserRole role, String action) {
    if (v.role != role) {
      throw AppFailure(
        'forbidden',
        'Only a ${role.label.toLowerCase()} account can $action.',
      );
    }
  }

  Organization? _org(String? id) =>
      _db.organizations.where((o) => o.id == id).firstOrNull;
  Facility? _facility(String? id) =>
      _db.facilities.where((f) => f.id == id).firstOrNull;
  List<Facility> _facilitiesOf(String? orgId) => [
    for (final f in _db.facilities)
      if (f.organizationId == orgId) f,
  ];
  Product? _product(String id) =>
      _db.products.where((p) => p.id == id).firstOrNull;
  Batch? _batch(String id) => _db.batches.where((b) => b.id == id).firstOrNull;
  Package? _package(String id) =>
      _db.packages.where((p) => p.id == id).firstOrNull;
  Shipment? _shipment(String id) =>
      _db.shipments.where((s) => s.id == id).firstOrNull;
  Driver? _driver(String? id) =>
      _db.drivers.where((d) => d.id == id).firstOrNull;
  Truck? _truck(String? id) => _db.trucks.where((t) => t.id == id).firstOrNull;

  void _replace<T>(List<T> list, bool Function(T) where, T value) {
    final i = list.indexWhere(where);
    list[i] = value;
  }

  void _setPackage(Package p) => _replace(_db.packages, (x) => x.id == p.id, p);

  String _actorLabel(Viewer v) {
    if (v.role == UserRole.driver) {
      return _driver(v.driverId)?.displayName ?? 'Driver';
    }
    return _org(v.organizationId)?.name ?? v.role.label;
  }

  void _event(
    Viewer v,
    String action,
    String entityType,
    String entityId,
    DateTime at, {
    required List<String> orgIds,
    List<String> driverIds = const [],
  }) {
    _db.activity.add(
      ActivityEvent(
        id: nextId('EVT', _db.activity.map((e) => e.id), 2),
        actorLabel: _actorLabel(v),
        action: action,
        entityType: entityType,
        entityId: entityId,
        occurredAt: at,
        organizationIds: {...orgIds}.toList(),
        driverIds: driverIds,
      ),
    );
  }

  void _notify(String uid, String message, String route, DateTime at) {
    _db.notifications.add(
      AppNotification(
        id: nextId('NTF', _db.notifications.map((n) => n.id), 2),
        recipientUid: uid,
        message: message,
        targetRoute: route,
        read: false,
        createdAt: at,
      ),
    );
  }

  void _notifyOrg(String? orgId, String message, String route, DateTime at) {
    for (final u in _db.users) {
      if (u.organizationId == orgId && u.organizationId != null) {
        _notify(u.uid, message, route, at);
      }
    }
  }

  void _notifyDriver(String driverId, String msg, String route, DateTime at) {
    for (final u in _db.users) {
      if (u.driverId == driverId) _notify(u.uid, msg, route, at);
    }
  }

  void _notifyRegulators(String message, String route, DateTime at) {
    for (final u in _db.users) {
      if (u.role == UserRole.regulator) _notify(u.uid, message, route, at);
    }
  }

  /// Cartons promised to an active reservation or open allocation.
  Set<String> _committedPackageIds() => {
    for (final r in _db.reservations)
      if (r.status == 'active') ...r.packageIds,
    for (final a in _db.allocations)
      if (AllocationStatus.isOpen(a.status)) ...a.packageIds,
  };

  Set<String> _openlyAllocated() => {
    for (final a in _db.allocations)
      if (AllocationStatus.isOpen(a.status)) ...a.packageIds,
  };

  // ======================================================= batch lifecycle

  /// Derives a batch's status from where its cartons are (documented rule):
  /// created → all at the plant; dispatched → some on the way to a
  /// warehouse, none received; at_warehouse → some at a warehouse, none
  /// beyond; in_distribution → some cartons moved beyond the warehouse.
  BatchStatus deriveBatchStatus(Batch batch) {
    final plant = _facilitiesOf(batch.manufacturerId).map((f) => f.id).toSet();
    final pkgs = _db.packages.where((p) => p.batchId == batch.id).toList();
    if (pkgs.isEmpty) return batch.status;
    bool atPlant(Package p) =>
        p.custodianType == CustodianType.facility &&
        plant.contains(p.custodianId);
    bool towardsWarehouse(Package p) =>
        p.custodianType == CustodianType.shipment &&
        _shipment(p.custodianId)?.leg == ShipmentLeg.manufacturerToWarehouse;
    bool atWarehouse(Package p) {
      if (p.custodianType != CustodianType.facility) return false;
      final org = _org(_facility(p.custodianId)?.organizationId);
      return org?.type == UserRole.warehouse;
    }

    if (pkgs.every(atPlant)) return BatchStatus.created;
    if (pkgs.any(
      (p) => !atPlant(p) && !towardsWarehouse(p) && !atWarehouse(p),
    )) {
      return BatchStatus.inDistribution;
    }
    if (pkgs.any(atWarehouse)) return BatchStatus.atWarehouse;
    return BatchStatus.dispatched;
  }

  void _refreshBatch(String batchId) {
    final b = _batch(batchId);
    if (b == null) return;
    final status = deriveBatchStatus(b);
    if (status != b.status) {
      _replace(_db.batches, (x) => x.id == b.id, b.copyWith(status: status));
    }
  }

  // ===================================================== A. create batch

  static bool _documentOk(DocumentRecord d, DateTime now) =>
      d.status != DocumentStatus.rejected &&
      d.status != DocumentStatus.expired &&
      d.expiresAt.isAfter(now);

  EligibilityCheck _documentCheck(
    String id,
    String label,
    Iterable<DocumentRecord> docs,
  ) {
    final ok = docs.where((d) => _documentOk(d, _today)).firstOrNull;
    if (ok != null) {
      return EligibilityCheck(
        id: id,
        label: label,
        passed: true,
        detail:
            '${ok.number} · ${ok.status.label}. Not verified – accepted by the demo policy because it is on file and not rejected or expired.',
      );
    }
    final any = docs.firstOrNull;
    return EligibilityCheck(
      id: id,
      label: label,
      passed: false,
      detail: any == null
          ? 'No document on file. Upload one under Certificates.'
          : '${any.number} is ${any.status.label.toLowerCase()} or expired.',
    );
  }

  /// Demo-only eligibility policy for creating batches (`demo_policy_v1`).
  EligibilityReport batchEligibility(Viewer v) {
    final org = _org(v.organizationId);
    final docs = _db.documents.where((d) => d.ownerId == org?.id);
    return EligibilityReport(
      checks: [
        EligibilityCheck(
          id: 'organization_active',
          label: 'Organisation account is active',
          passed: org?.status == AccountStatus.active,
          detail: org == null
              ? 'No organisation is linked to this account.'
              : '${org.name} · ${org.status.label}',
        ),
        _documentCheck(
          'gmp_on_file',
          'GMP certificate on file',
          docs.where((d) => d.type.toLowerCase().contains('gmp')),
        ),
        _documentCheck(
          'licence_on_file',
          'Manufacturing licence on file',
          docs.where((d) => d.type.toLowerCase().contains('manufacturing')),
        ),
        EligibilityCheck(
          id: 'plant_registered',
          label: 'Production facility registered',
          passed: _facilitiesOf(org?.id).isNotEmpty,
          detail: _facilitiesOf(org?.id).map((f) => f.name).join(', '),
        ),
      ],
    );
  }

  CreateBatchResponse createBatch(Viewer v, CreateBatchRequest r) {
    _requireRole(v, UserRole.manufacturer, 'create batches');
    return _once('create_batch', v, r.clientRequestId, r.toJson(), () {
      final eligibility = batchEligibility(v);
      if (!eligibility.eligible) {
        throw AppFailure(
          'not_eligible',
          'Your organisation does not meet the demo eligibility policy: '
              '${eligibility.failed.map((c) => c.label.toLowerCase()).join(', ')}.',
        );
      }
      final product = _product(r.productId);
      if (product != null && product.manufacturerId != v.organizationId) {
        throw const AppFailure(
          'forbidden',
          'This product belongs to another manufacturer.',
          fieldErrors: {'productId': 'Choose one of your own products.'},
        );
      }
      final errors = validateBatchFields(
        product: product,
        batchNumber: r.batchNumber,
        manufacturedOn: r.manufacturedOn,
        expiresOn: r.expiresOn,
        totalUnits: r.totalUnits,
        cartonUnits: r.cartonUnits,
        today: _today,
      );
      final number = normalizeBatchNumber(r.batchNumber);
      final duplicate = _db.batches
          .where(
            (b) =>
                b.manufacturerId == v.organizationId &&
                normalizeBatchNumber(b.batchNumber) == number,
          )
          .firstOrNull;
      if (duplicate != null) {
        errors['batchNumber'] =
            'You already have a batch with number $number (${duplicate.id}). Use a new number.';
      }
      if (errors.isNotEmpty) {
        final code = duplicate != null
            ? 'duplicate_batch_number'
            : errors.containsKey('cartonUnits') &&
                  errors['cartonUnits']!.contains('must match')
            ? 'quantity_mismatch'
            : product == null && r.productId.isNotEmpty
            ? 'product_not_found'
            : 'validation_failed';
        throw AppFailure(code, errors.values.first, fieldErrors: errors);
      }

      // ---- all checks passed: write
      final plant = _facilitiesOf(v.organizationId).first;
      final now = _now();
      final batchId = nextId('BAT', _db.batches.map((b) => b.id), 2);
      var pkgNo = int.parse(
        nextId('PKG', _db.packages.map((p) => p.id), 3).substring(4),
      );
      final packages = [
        for (final units in r.cartonUnits)
          () {
            final id = 'PKG-${(pkgNo++).toString().padLeft(3, '0')}';
            return Package(
              id: id,
              batchId: batchId,
              qrId: 'QR-$id',
              initialUnits: units,
              remainingUnits: units,
              ownerOrgId: v.organizationId!,
              custodianType: CustodianType.facility,
              custodianId: plant.id,
              state: PackageState.available,
            );
          }(),
      ];
      final batch = Batch(
        id: batchId,
        productId: product!.id,
        manufacturerId: v.organizationId!,
        batchNumber: number,
        manufacturedAt: dateOnly(r.manufacturedOn),
        expiresAt: dateOnly(r.expiresOn),
        totalUnits: r.totalUnits,
        cartonCount: packages.length,
        status: BatchStatus.created,
        createdAt: now,
        createdBy: v.uid,
      );
      _db.batches.add(batch);
      _db.packages.addAll(packages);
      _event(
        v,
        'Created batch $batchId ($number): ${formatCount(r.totalUnits)} units of ${product.name} in ${plural(packages.length, 'carton')}',
        'batch',
        batchId,
        now,
        orgIds: [v.organizationId!],
      );
      final eventId = _db.activity.last.id;
      _notify(
        v.uid,
        'Batch $batchId created with ${plural(packages.length, 'carton')}. It is ready to dispatch.',
        '/manufacturer/batches/$batchId',
        now,
      );
      return CreateBatchResponse(
        batch: batch,
        packages: packages,
        productionFacilityId: plant.id,
        auditEventId: eventId,
      );
    });
  }

  // ========================================================= B. dispatch

  List<Facility> _warehouseDestinations(String? manufacturerOrgId) => [
    for (final link in _db.supplyLinks)
      if (link.active && link.sellerOrgId == manufacturerOrgId)
        if (_org(link.buyerOrgId)?.type == UserRole.warehouse)
          ..._facilitiesOf(link.buyerOrgId),
  ];

  List<Package> _cartonsAtPlant(Batch b) {
    final plant = _facilitiesOf(b.manufacturerId).map((f) => f.id).toSet();
    return [
      for (final p in _db.packages)
        if (p.batchId == b.id &&
            p.custodianType == CustodianType.facility &&
            plant.contains(p.custodianId) &&
            p.state == PackageState.available &&
            p.isFull)
          p,
    ]..sort((a, b) => a.id.compareTo(b.id));
  }

  DispatchOptions dispatchOptions(Viewer v) {
    _requireRole(v, UserRole.manufacturer, 'dispatch batches');
    final candidates = <DispatchCandidate>[];
    for (final b in _db.batches) {
      if (b.manufacturerId != v.organizationId || b.isExpiredAt(_today)) {
        continue;
      }
      final cartons = _cartonsAtPlant(b);
      if (cartons.isEmpty) continue;
      candidates.add(
        DispatchCandidate(
          batch: b,
          product: _product(b.productId)!,
          cartonsAtPlant: cartons,
        ),
      );
    }
    candidates.sort((a, b) => b.batch.id.compareTo(a.batch.id));
    return DispatchOptions(
      batches: candidates,
      destinations: _warehouseDestinations(v.organizationId),
    );
  }

  DispatchResponse dispatch(Viewer v, DispatchRequest r) {
    _requireRole(v, UserRole.manufacturer, 'dispatch batches');
    return _once('dispatch', v, r.clientRequestId, r.toJson(), () {
      final batch = _batch(r.batchId);
      if (batch == null) {
        throw const AppFailure('not_found', 'Batch not found.');
      }
      if (batch.manufacturerId != v.organizationId) {
        throw const AppFailure(
          'forbidden',
          'You can only dispatch your own batches.',
        );
      }
      if (batch.isExpiredAt(_today)) {
        throw const AppFailure(
          'batch_expired',
          'This batch has expired and cannot be dispatched.',
        );
      }
      final destination = _facility(r.destinationFacilityId);
      final allowed = _warehouseDestinations(v.organizationId);
      if (destination == null || !allowed.any((f) => f.id == destination.id)) {
        throw const AppFailure(
          'unauthorized_destination',
          'Choose one of your linked warehouses as the destination.',
          fieldErrors: {'destinationFacilityId': 'Choose a linked warehouse.'},
        );
      }
      final ids = r.packageIds;
      if (ids.isEmpty) {
        throw const AppFailure(
          'validation_failed',
          'Select at least one carton to dispatch.',
          fieldErrors: {'packageIds': 'Select at least one carton.'},
        );
      }
      if (ids.toSet().length != ids.length) {
        throw const AppFailure(
          'duplicate_carton',
          'The same carton was selected twice.',
        );
      }
      final atPlant = _cartonsAtPlant(batch).map((p) => p.id).toSet();
      for (final id in ids) {
        final p = _package(id);
        if (p == null || p.batchId != batch.id) {
          throw AppFailure(
            'unexpected_carton',
            'Carton $id does not belong to batch ${batch.id}.',
          );
        }
        if (!atPlant.contains(id)) {
          throw AppFailure(
            'already_dispatched',
            'Carton $id has already left your plant or is not available. A carton can only be dispatched once.',
          );
        }
      }

      final now = _now();
      final id = nextId('SHP', _db.shipments.map((s) => s.id), 2);
      final source = _facility(
        _package(ids.first)!.custodianId,
      )!; // the plant holding the cartons
      final shipment = Shipment(
        id: id,
        leg: ShipmentLeg.manufacturerToWarehouse,
        sourceFacilityId: source.id,
        destinationFacilityId: destination.id,
        status: ShipmentStatus.inTransit,
        packageIds: [...ids]..sort(),
        dispatchedAt: now,
        expectedAt: now.add(const Duration(days: 1)),
        createdBy: v.uid,
      );
      _db.shipments.add(shipment);
      for (final pid in ids) {
        _setPackage(
          _package(pid)!.copyWith(
            custodianType: CustodianType.shipment,
            custodianId: id,
            state: PackageState.inTransit,
          ),
        );
      }
      _refreshBatch(batch.id);
      final units = ids.fold(0, (s, x) => s + _package(x)!.remainingUnits);
      _event(
        v,
        'Dispatched ${plural(ids.length, 'carton')} of ${batch.id} (${formatCount(units)} units) to ${destination.name} – shipment $id',
        'shipment',
        id,
        now,
        orgIds: [v.organizationId!, destination.organizationId],
      );
      _notifyOrg(
        destination.organizationId,
        'Incoming shipment $id from ${source.name}: ${plural(ids.length, 'carton')} of ${batch.id}. Scan the cartons to confirm receipt.',
        '/warehouse/incoming/$id/receive',
        now,
      );
      return DispatchResponse(shipment: shipment, batch: _batch(batch.id)!);
    });
  }

  // =================================================== C. scan & receipt

  static const _receivableStatuses = {
    ShipmentStatus.inTransit,
    ShipmentStatus.awaitingReceipt,
    ShipmentStatus.partiallyReceived,
  };

  /// Throws unless [v] is a warehouse that owns the destination facility.
  Shipment _receivableShipment(Viewer v, String shipmentId) {
    _requireRole(v, UserRole.warehouse, 'receive warehouse shipments');
    final s = _shipment(shipmentId);
    if (s == null) throw const AppFailure('not_found', 'Shipment not found.');
    final own = _facilitiesOf(v.organizationId).map((f) => f.id);
    if (!own.contains(s.destinationFacilityId)) {
      throw const AppFailure(
        'forbidden',
        'This shipment is not addressed to your warehouse.',
      );
    }
    if (s.leg != ShipmentLeg.manufacturerToWarehouse) {
      throw const AppFailure(
        'not_receivable',
        'Only manufacturer → warehouse shipments are received here in Stage 2.',
      );
    }
    if (s.status == ShipmentStatus.received) {
      throw const AppFailure(
        'already_received',
        'This shipment has already been fully received. Stock was credited once.',
      );
    }
    if (!_receivableStatuses.contains(s.status)) {
      throw AppFailure(
        'not_receivable',
        'A shipment that is "${s.status.label}" cannot be received.',
      );
    }
    return s;
  }

  ScanSession _session(Shipment s) =>
      _db.scanSessions[s.id] ??
      ScanSession(
        shipmentId: s.id,
        facilityId: s.destinationFacilityId,
        scannedPackageIds: const [],
        attempts: const [],
      );

  ReceiptView? receiptView(Viewer v, String shipmentId) {
    final s = _shipment(shipmentId);
    if (s == null) return null;
    final own = _facilitiesOf(v.organizationId).map((f) => f.id);
    if (!v.isRegulator && !own.contains(s.destinationFacilityId)) return null;
    String? reason;
    try {
      if (v.isRegulator) {
        reason = 'The regulator can view receipts but not confirm them.';
      } else {
        _receivableShipment(v, shipmentId);
      }
    } on AppFailure catch (e) {
      reason = e.message;
    }
    final session = _session(s);
    return ReceiptView(
      shipment: s,
      source: _facility(s.sourceFacilityId)!,
      destination: _facility(s.destinationFacilityId)!,
      expected: [
        for (final id in s.outstandingPackageIds)
          ReceiptLine(
            package: _package(id)!,
            batch: _batch(_package(id)!.batchId)!,
            scanned: session.scannedPackageIds.contains(id),
          ),
      ],
      alreadyReceived: s.receivedPackageIds,
      session: session,
      receivable: reason == null,
      notReceivableReason: reason,
    );
  }

  ScanResult recordScan(Viewer v, RecordScanRequest r) {
    final s = _receivableShipment(v, r.shipmentId);
    final code = r.code.trim().toUpperCase();
    if (code.isEmpty) {
      throw const AppFailure(
        'validation_failed',
        'Type or scan a carton code first.',
        fieldErrors: {'code': 'Enter a carton code, e.g. QR-PKG-013.'},
      );
    }
    final pkg = _db.packages
        .where((p) => p.qrId == code || p.id == code)
        .firstOrNull;
    final session = _session(s);
    final (outcome, message) = switch (pkg) {
      null => (
        ScanOutcome.unknown,
        '"$code" is not a known carton code. Check the label and try again.',
      ),
      _ when s.receivedPackageIds.contains(pkg.id) => (
        ScanOutcome.alreadyReceived,
        '${pkg.id} was already received in an earlier confirmation.',
      ),
      _ when !s.packageIds.contains(pkg.id) => (
        ScanOutcome.unexpected,
        '${pkg.id} is not part of shipment ${s.id}. Put it aside – it belongs to a different shipment or location.',
      ),
      _ when session.scannedPackageIds.contains(pkg.id) => (
        ScanOutcome.duplicate,
        '${pkg.id} was already scanned. Each carton is counted once.',
      ),
      _ => (ScanOutcome.accepted, '${pkg.id} matched.'),
    };
    final attempt = ScanAttempt(
      code: code,
      outcome: outcome,
      message: message,
      at: _now(),
      packageId: pkg?.id,
    );
    final updated = ScanSession(
      shipmentId: s.id,
      facilityId: s.destinationFacilityId,
      scannedPackageIds: [
        ...session.scannedPackageIds,
        if (outcome.isAccepted) pkg!.id,
      ],
      attempts: [...session.attempts, attempt],
    );
    _db.scanSessions[s.id] = updated;
    return ScanResult(attempt: attempt, session: updated);
  }

  ScanSession clearScans(Viewer v, String shipmentId) {
    final s = _receivableShipment(v, shipmentId);
    _db.scanSessions.remove(s.id);
    return _session(s);
  }

  ConfirmReceiptResponse confirmReceipt(Viewer v, ConfirmReceiptRequest r) {
    _requireRole(v, UserRole.warehouse, 'receive warehouse shipments');
    return _once('confirm_receipt', v, r.clientRequestId, r.toJson(), () {
      final s = _receivableShipment(v, r.shipmentId);
      final session = _session(s);
      final outstanding = s.outstandingPackageIds;
      final scanned = [
        for (final id in outstanding)
          if (session.scannedPackageIds.contains(id)) id,
      ];
      if (scanned.isEmpty) {
        throw const AppFailure(
          'nothing_scanned',
          'Scan at least one carton before confirming the receipt.',
        );
      }
      final missing = [
        for (final id in outstanding)
          if (!scanned.contains(id)) id,
      ];
      if (missing.isNotEmpty && !r.acceptPartial) {
        throw AppFailure(
          'partial_not_confirmed',
          '${plural(missing.length, 'carton')} not scanned yet. Scan them, or confirm a partial receipt.',
        );
      }

      final now = _now();
      final destination = _facility(s.destinationFacilityId)!;
      var units = 0;
      final batchIds = <String>{};
      for (final id in scanned) {
        final p = _package(id)!;
        final batch = _batch(p.batchId)!;
        units += p.remainingUnits;
        batchIds.add(batch.id);
        // Custody AND ownership pass to the warehouse on confirmed receipt.
        _setPackage(
          p.copyWith(
            ownerOrgId: destination.organizationId,
            custodianType: CustodianType.facility,
            custodianId: destination.id,
            state: batch.isExpiredAt(now)
                ? PackageState.expired
                : PackageState.available,
          ),
        );
      }
      final received = [...s.receivedPackageIds, ...scanned];
      final updated = s.copyWith(
        status: missing.isEmpty
            ? ShipmentStatus.received
            : ShipmentStatus.partiallyReceived,
        receivedAt: now,
        receivedPackageIds: received,
      );
      _replace(_db.shipments, (x) => x.id == s.id, updated);
      _db.scanSessions.remove(s.id);
      batchIds.forEach(_refreshBatch);

      final source = _facility(s.sourceFacilityId)!;
      String? alertId;
      if (missing.isNotEmpty) {
        alertId = nextId('ALT', _db.alerts.map((a) => a.id), 2);
        _db.alerts.add(
          Alert(
            id: alertId,
            title:
                'Partial receipt: ${plural(missing.length, 'carton')} missing from ${s.id}',
            description:
                '${destination.name} confirmed ${scanned.length} of ${outstanding.length} expected cartons. Not scanned: ${missing.join(', ')}. They remain recorded as in transit until found or investigated.',
            category: AlertCategory.scanMismatch,
            severity: AlertSeverity.medium,
            status: AlertStatus.open,
            entityType: 'shipment',
            entityId: s.id,
            organizationIds: [
              source.organizationId,
              destination.organizationId,
            ],
            stateCode: destination.stateCode,
            raisedAt: now,
            dedupeKey: 'scan_mismatch:${s.id}:${received.length}',
          ),
        );
      }
      final note = (r.note ?? '').trim();
      _event(
        v,
        missing.isEmpty
            ? 'Received ${s.id}: ${plural(scanned.length, 'carton')} (${formatCount(units)} units) scanned and credited to inventory${note.isEmpty ? '' : ' – note: $note'}'
            : 'Partially received ${s.id}: ${scanned.length} of ${outstanding.length} cartons credited, ${missing.length} missing${note.isEmpty ? '' : ' – note: $note'}',
        'shipment',
        s.id,
        now,
        orgIds: [source.organizationId, destination.organizationId],
      );
      _notifyOrg(
        source.organizationId,
        missing.isEmpty
            ? '${destination.name} received shipment ${s.id} (${plural(scanned.length, 'carton')}).'
            : '${destination.name} received only ${scanned.length} of ${outstanding.length} cartons of ${s.id}. ${plural(missing.length, 'carton')} reported missing.',
        '/manufacturer/transport',
        now,
      );
      if (missing.isNotEmpty) {
        _notifyRegulators(
          'Scan mismatch: ${s.id} was partially received at ${destination.name}.',
          '/regulator/alerts',
          now,
        );
      }
      return ConfirmReceiptResponse(
        shipment: updated,
        receivedPackageIds: scanned,
        missingPackageIds: missing,
        creditedUnits: units,
        alertId: alertId,
      );
    });
  }

  // ============================================ D. purchase request

  List<StockCandidate> _candidatesAt(String facilityId, String productId) => [
    for (final p in _db.packages)
      if (p.custodianType == CustodianType.facility &&
          p.custodianId == facilityId)
        if (_batch(p.batchId) case final b? when b.productId == productId)
          StockCandidate(p, b),
  ];

  FefoSelection _fefo(String facilityId, String productId, int units) =>
      selectFefo(
        candidates: _candidatesAt(facilityId, productId),
        requestedUnits: units,
        now: _today,
        committedPackageIds: _committedPackageIds(),
      );

  /// The seller org's facility that holds and ships stock.
  Facility? _sellerFacility(String orgId) => _facilitiesOf(orgId).firstOrNull;

  Organization _requireSupplier(Viewer v, String sellerOrgId) {
    _requireRole(v, UserRole.distributor, 'place purchase requests');
    final seller = _org(sellerOrgId);
    final linked = _db.supplyLinks.any(
      (l) =>
          l.active &&
          l.sellerOrgId == sellerOrgId &&
          l.buyerOrgId == v.organizationId,
    );
    if (seller == null || seller.type != UserRole.warehouse || !linked) {
      throw const AppFailure(
        'unauthorized_supplier',
        'You are not set up to order from this supplier. Choose one of your linked warehouses.',
        fieldErrors: {'sellerOrgId': 'Choose a linked warehouse.'},
      );
    }
    return seller;
  }

  List<SupplierOption> supplierOptions(Viewer v) {
    _requireRole(v, UserRole.distributor, 'place purchase requests');
    final out = <SupplierOption>[];
    for (final link in _db.supplyLinks) {
      if (!link.active || link.buyerOrgId != v.organizationId) continue;
      final seller = _org(link.sellerOrgId);
      if (seller == null || seller.type != UserRole.warehouse) continue;
      final facility = _sellerFacility(seller.id);
      if (facility == null) continue;
      final products = <ProductAvailability>[];
      for (final product in _db.products) {
        final sel = _fefo(facility.id, product.id, 0);
        if (sel.eligible.isEmpty) continue;
        products.add(
          ProductAvailability(
            product: product,
            availableUnits: sel.eligibleUnits,
            availableCartons: sel.eligible.length,
            cartonSizes: {
              for (final c in sel.eligible) c.package.remainingUnits,
            }.toList()..sort(),
          ),
        );
      }
      out.add(
        SupplierOption(
          organization: seller,
          facility: facility,
          products: products,
        ),
      );
    }
    return out;
  }

  OrderQuote quote(Viewer v, String sellerOrgId, String productId, int units) {
    _requireSupplier(v, sellerOrgId);
    final facility = _sellerFacility(sellerOrgId)!;
    final sel = _fefo(facility.id, productId, units);
    final opts = wholeCartonOptions(sel.eligible, units);
    return OrderQuote(
      productId: productId,
      requestedUnits: units,
      availableUnits: sel.eligibleUnits,
      lowerUnits: opts.lowerUnits,
      lowerCartons: opts.lowerCartons,
      higherUnits: opts.higherUnits,
      higherCartons: opts.higherCartons,
    );
  }

  CreatePurchaseResponse createPurchaseRequest(
    Viewer v,
    CreatePurchaseRequest r,
  ) {
    _requireRole(v, UserRole.distributor, 'place purchase requests');
    return _once('create_order', v, r.clientRequestId, r.toJson(), () {
      final seller = _requireSupplier(v, r.sellerOrgId);
      if (r.items.length != 1) {
        throw const AppFailure(
          'validation_failed',
          'Stage 2 supports exactly one product per request.',
        );
      }
      final item = r.items.single;
      final product = _product(item.productId);
      if (product == null) {
        throw const AppFailure(
          'product_not_found',
          'Choose a product from the list.',
          fieldErrors: {'productId': 'Choose a product.'},
        );
      }
      if (item.requestedUnits <= 0) {
        throw const AppFailure(
          'validation_failed',
          'Enter a quantity greater than zero.',
          fieldErrors: {'requestedUnits': 'Must be greater than zero.'},
        );
      }
      if (item.requestedUnits > BatchLimits.maxUnits) {
        throw const AppFailure(
          'validation_failed',
          'Demo limit: at most ${BatchLimits.maxUnits} units per request.',
          fieldErrors: {'requestedUnits': 'Too large for the demo.'},
        );
      }
      final q = quote(v, seller.id, product.id, item.requestedUnits);
      if (q.availableUnits == 0) {
        throw AppFailure(
          'insufficient_stock',
          '${seller.name} has no available stock of ${product.name} right now.',
        );
      }
      if (q.exceedsStock) {
        throw AppFailure(
          'insufficient_stock',
          'Only ${formatCount(q.availableUnits)} units of ${product.name} are available. Request that amount or less.',
          fieldErrors: {
            'requestedUnits': 'At most ${formatCount(q.availableUnits)} units.',
          },
        );
      }
      if (!q.exact) {
        final options = [
          if (q.lowerUnits > 0)
            '${formatCount(q.lowerUnits)} units (${plural(q.lowerCartons, 'carton')})',
          if (q.higherUnits != null)
            '${formatCount(q.higherUnits!)} units (${plural(q.higherCartons!, 'carton')})',
        ].join(' or ');
        throw AppFailure(
          'quantity_not_whole_cartons',
          'Cartons are shipped whole and never split, so ${formatCount(item.requestedUnits)} units cannot be supplied exactly. Choose $options.',
          fieldErrors: {'requestedUnits': 'Choose $options.'},
        );
      }
      final destination = _facilitiesOf(v.organizationId).firstOrNull;
      if (destination == null) {
        throw const AppFailure(
          'validation_failed',
          'Your organisation has no delivery facility.',
        );
      }
      final now = _now();
      final order = Order(
        id: nextId('ORD', _db.orders.map((o) => o.id), 2),
        buyerOrgId: v.organizationId!,
        sellerOrgId: seller.id,
        destinationFacilityId: destination.id,
        status: OrderStatus.pending,
        requestedAt: now,
        requestedBy: v.uid,
        items: [
          OrderItem(
            productId: product.id,
            requestedUnits: item.requestedUnits,
            approvedUnits: 0,
            receivedUnits: 0,
          ),
        ],
      );
      _db.orders.add(order);
      _event(
        v,
        'Requested ${formatCount(item.requestedUnits)} units of ${product.name} from ${seller.name} (${order.id})',
        'order',
        order.id,
        now,
        orgIds: [v.organizationId!, seller.id],
      );
      _notifyOrg(
        seller.id,
        'New purchase request ${order.id} from ${_org(v.organizationId)!.name}: ${formatCount(item.requestedUnits)} units of ${product.name}.',
        '/warehouse/orders/${order.id}',
        now,
      );
      return CreatePurchaseResponse(order: order);
    });
  }

  OrderView? orderView(Viewer v, String orderId) {
    final o = _db.orders.where((x) => x.id == orderId).firstOrNull;
    if (o == null) return null;
    if (!v.isRegulator &&
        o.buyerOrgId != v.organizationId &&
        o.sellerOrgId != v.organizationId) {
      return null;
    }
    return OrderView(
      order: o,
      buyer: _org(o.buyerOrgId)!,
      seller: _org(o.sellerOrgId)!,
      destination: _facility(o.destinationFacilityId)!,
    );
  }

  // ================================================ E. FEFO reservation

  Order _sellerOrder(Viewer v, String orderId) {
    final o = _db.orders.where((x) => x.id == orderId).firstOrNull;
    if (o == null) throw const AppFailure('not_found', 'Request not found.');
    if (!v.isRegulator && o.sellerOrgId != v.organizationId) {
      throw const AppFailure(
        'forbidden',
        'Only the supplier of this request can review it.',
      );
    }
    return o;
  }

  ReservationPlan reservationPlan(Viewer v, String orderId) {
    final o = _sellerOrder(v, orderId);
    final item = o.items.first;
    final facility = _sellerFacility(o.sellerOrgId)!;
    PlannedCarton planned(Package p) {
      final b = _batch(p.batchId)!;
      return PlannedCarton(
        packageId: p.id,
        batchId: b.id,
        batchNumber: b.batchNumber,
        expiresAt: b.expiresAt,
        units: p.initialUnits,
      );
    }

    // Already decided: show what was actually reserved.
    final reservation = _db.reservations
        .where((r) => r.id == o.reservationId)
        .firstOrNull;
    if (o.status != OrderStatus.pending) {
      return ReservationPlan(
        orderId: o.id,
        productId: item.productId,
        facilityId: facility.id,
        requestedUnits: item.requestedUnits,
        cartons: [
          for (final id in reservation?.packageIds ?? const <String>[])
            planned(_package(id)!),
        ],
        eligibleUnits: 0,
        excluded: const [],
      );
    }
    final sel = _fefo(facility.id, item.productId, item.requestedUnits);
    return ReservationPlan(
      orderId: o.id,
      productId: item.productId,
      facilityId: facility.id,
      requestedUnits: item.requestedUnits,
      cartons: [for (final c in sel.selected) planned(c.package)],
      eligibleUnits: sel.eligibleUnits,
      excluded: [
        for (final (c, reason) in sel.excluded)
          ExcludedCarton(
            packageId: c.package.id,
            batchId: c.batch.id,
            reason: reason,
          ),
      ],
    );
  }

  static bool _sameIds(List<String> a, List<String> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }

  ReviewOrderResponse reviewOrder(Viewer v, ReviewOrderRequest r) {
    _requireRole(v, UserRole.warehouse, 'review distributor requests');
    return _once('review_order', v, r.clientRequestId, r.toJson(), () {
      final o = _sellerOrder(v, r.orderId);
      if (o.status != OrderStatus.pending) {
        throw AppFailure(
          'already_reviewed',
          'This request has already been reviewed (status: ${o.status.label}). Nothing was changed.',
        );
      }
      final product = _product(o.items.first.productId)!;

      if (r.decision == ReviewDecision.reject) {
        final reason = (r.reason ?? '').trim();
        if (reason.length < 5) {
          throw const AppFailure(
            'validation_failed',
            'Tell the buyer why the request is rejected (at least 5 characters).',
            fieldErrors: {'reason': 'At least 5 characters.'},
          );
        }
        final now = _now();
        final updated = o.copyWith(
          status: OrderStatus.rejected,
          decidedBy: v.uid,
          decisionNote: reason,
        );
        _replace(_db.orders, (x) => x.id == o.id, updated);
        _event(
          v,
          'Rejected request ${o.id} from ${_org(o.buyerOrgId)!.name}: $reason',
          'order',
          o.id,
          now,
          orgIds: [o.sellerOrgId, o.buyerOrgId],
        );
        _notifyOrg(
          o.buyerOrgId,
          'Your request ${o.id} was rejected by ${_org(o.sellerOrgId)!.name}: $reason',
          '/distributor/orders',
          now,
        );
        return ReviewOrderResponse(order: updated);
      }

      final plan = reservationPlan(v, o.id);
      if (plan.outcome == PlanOutcome.none) {
        throw const AppFailure(
          'insufficient_stock',
          'There is no eligible stock for this request. Reject it with a reason instead.',
        );
      }
      if (!_sameIds(plan.packageIds, r.plannedPackageIds)) {
        throw const AppFailure(
          'plan_changed',
          'Stock changed since you opened this request. Please check the updated recommendation.',
        );
      }
      if (plan.outcome == PlanOutcome.partial && !r.acceptPartial) {
        throw AppFailure(
          'partial_not_confirmed',
          'Only ${formatCount(plan.plannedUnits)} of ${formatCount(plan.requestedUnits)} units can be supplied. Confirm the partial acceptance or reject the request.',
        );
      }
      final committed = _committedPackageIds();
      if (plan.packageIds.any(committed.contains)) {
        throw const AppFailure(
          'already_reserved',
          'One of these cartons is already reserved. Nothing was changed.',
        );
      }

      final now = _now();
      final facility = _facility(plan.facilityId)!;
      for (final id in plan.packageIds) {
        _setPackage(_package(id)!.copyWith(state: PackageState.reserved));
      }
      final reservation = Reservation(
        id: nextId('RSV', _db.reservations.map((x) => x.id), 2),
        orderId: o.id,
        facilityId: facility.id,
        packageIds: plan.packageIds,
        units: plan.plannedUnits,
        status: 'active',
        createdAt: now,
        createdBy: v.uid,
      );
      _db.reservations.add(reservation);
      final partial = plan.outcome == PlanOutcome.partial;
      final updated = o.copyWith(
        status: OrderStatus.accepted,
        acceptedAt: now,
        decidedBy: v.uid,
        reservationId: reservation.id,
        decisionNote: partial
            ? 'Partially accepted: ${formatCount(plan.plannedUnits)} of ${formatCount(plan.requestedUnits)} units (whole cartons, FEFO order).'
            : null,
        items: [o.items.first.copyWith(approvedUnits: plan.plannedUnits)],
      );
      _replace(_db.orders, (x) => x.id == o.id, updated);
      final coldChain = plan.packageIds.any((id) {
        final b = _batch(_package(id)!.batchId)!;
        return _product(b.productId)?.storageProfileId == 'SP-COLD';
      });
      final request = TransportRequest(
        id: nextId('TRQ', _db.transportRequests.map((x) => x.id), 2),
        orderId: o.id,
        sourceFacilityId: facility.id,
        destinationFacilityId: o.destinationFacilityId,
        totalCartons: plan.packageIds.length,
        remainingCartons: plan.packageIds.length,
        status: TransportRequestStatus.open,
        createdAt: now,
        packageIds: plan.packageIds,
        requiresColdChain: coldChain,
      );
      _db.transportRequests.add(request);

      _event(
        v,
        'Accepted ${o.id}: reserved ${plural(plan.packageIds.length, 'carton')} (${formatCount(plan.plannedUnits)} units of ${product.name}) in FEFO order${partial ? ' – partial' : ''}',
        'order',
        o.id,
        now,
        orgIds: [o.sellerOrgId, o.buyerOrgId],
      );
      _event(
        v,
        'Opened transport request ${request.id}: ${plural(request.totalCartons, 'carton')} from ${facility.name} to ${_facility(o.destinationFacilityId)!.name}',
        'transport_request',
        request.id,
        now,
        orgIds: [o.sellerOrgId, o.buyerOrgId],
      );
      _notifyOrg(
        o.buyerOrgId,
        partial
            ? 'Your request ${o.id} was partly accepted: ${formatCount(plan.plannedUnits)} of ${formatCount(plan.requestedUnits)} units reserved.'
            : 'Your request ${o.id} was accepted: ${formatCount(plan.plannedUnits)} units reserved. A driver will be assigned next.',
        '/distributor/orders',
        now,
      );
      for (final d in _db.drivers) {
        if (driverEligibility(d, request: request).eligible) {
          _notifyDriver(
            d.id,
            'New transport request ${request.id}: ${plural(request.totalCartons, 'carton')} from ${facility.city} to ${_facility(o.destinationFacilityId)!.city}. First come, first served.',
            '/driver/requests/${request.id}',
            now,
          );
        }
      }
      return ReviewOrderResponse(
        order: updated,
        reservation: reservation,
        transportRequest: request,
      );
    });
  }

  // =============================================== F. driver allocation

  Allocation? _openAllocationOf(String driverId) => _db.allocations
      .where((a) => a.driverId == driverId && AllocationStatus.isOpen(a.status))
      .firstOrNull;

  /// Demo-only driver eligibility (`demo_policy_v1`). When [request] is given
  /// the truck must also be compatible with it.
  EligibilityReport driverEligibility(Driver d, {TransportRequest? request}) {
    final user = _db.users.where((u) => u.driverId == d.id).firstOrNull;
    final truck = _truck(d.truckId);
    final open = _openAllocationOf(d.id);
    final busy = open != null || truck?.activeShipmentId != null;
    final licenceOk =
        d.verificationStatus != DocumentStatus.rejected &&
        d.verificationStatus != DocumentStatus.expired;
    return EligibilityReport(
      checks: [
        EligibilityCheck(
          id: 'account_active',
          label: 'Driver account is active',
          passed: user?.status == AccountStatus.active,
          detail: user == null ? 'No login is linked.' : user.status.label,
        ),
        EligibilityCheck(
          id: 'licence_on_file',
          label: 'Driving licence on file',
          passed: licenceOk,
          detail: licenceOk
              ? '${d.demoLicenseRef} · ${d.verificationStatus.label}. Not verified – accepted by the demo policy.'
              : '${d.demoLicenseRef} is ${d.verificationStatus.label.toLowerCase()}.',
        ),
        EligibilityCheck(
          id: 'truck_free',
          label: 'Truck has no active job',
          passed: truck != null && truck.available && !busy,
          detail: truck == null
              ? 'No truck is linked to you.'
              : busy
              ? 'Truck ${truck.registrationNo} already has an active job (${truck.activeShipmentId ?? open!.id}). One active job per driver and truck.'
              : 'Truck ${truck.registrationNo} is free (${truck.capacityCartons} cartons).',
        ),
        EligibilityCheck(
          id: 'on_duty',
          label: 'Available for work',
          passed: d.available,
          detail: d.available ? 'You are marked as available.' : 'You are marked as off duty. Turn on "Available for new requests" in My truck.',
        ),
        if (request != null)
          EligibilityCheck(
            id: 'truck_compatible',
            label: 'Truck suits this load',
            passed:
                !request.requiresColdChain || (truck?.refrigerated ?? false),
            detail: request.requiresColdChain
                ? (truck?.refrigerated ?? false)
                      ? 'Cold-chain load; your truck is refrigerated.'
                      : 'Cold-chain load (2–8 °C) needs a refrigerated truck.'
                : 'Standard (ambient) load.',
          ),
      ],
    );
  }

  /// Requests a driver can see: only when the driver is eligible, and only
  /// open requests their truck can carry.
  List<TransportRequest> visibleRequestsFor(Viewer v) {
    final d = _driver(v.driverId);
    if (d == null || !driverEligibility(d).eligible) return const [];
    return [
      for (final r in _db.transportRequests)
        if (r.status.acceptsDrivers &&
            r.remainingCartons > 0 &&
            driverEligibility(d, request: r).eligible)
          r,
    ]..sort((a, b) => a.createdAt.compareTo(b.createdAt));
  }

  TransportRequestView _requestView(TransportRequest r, {Driver? viewer}) {
    final truck = _truck(viewer?.truckId);
    return TransportRequestView(
      request: r,
      source: _facility(r.sourceFacilityId)!,
      destination: _facility(r.destinationFacilityId)!,
      allocations: [
        for (final a in _db.allocations)
          if (a.requestId == r.id)
            AllocationView(
              allocation: a,
              driverName: _driver(a.driverId)?.displayName ?? a.driverId,
              truck: _truck(a.truckId)!,
            ),
      ],
      eligibility: viewer == null
          ? null
          : driverEligibility(viewer, request: r),
      offerCartons: truck == null
          ? null
          : allocationSize(
              truckCapacity: truck.capacityCartons,
              remaining: r.remainingCartons,
            ),
    );
  }

  /// Warehouse / distributor: requests leaving own facilities. Regulator:
  /// all. Driver: visible open requests plus own allocations.
  List<TransportRequestView> transportBoard(Viewer v) {
    if (v.role == UserRole.driver) {
      final d = _driver(v.driverId);
      if (d == null) return const [];
      final visible = visibleRequestsFor(v).map((r) => r.id).toSet();
      final mine = {
        for (final a in _db.allocations)
          if (a.driverId == d.id) a.requestId,
      };
      return [
        for (final r in _db.transportRequests)
          if (visible.contains(r.id) || mine.contains(r.id))
            _requestView(r, viewer: d),
      ];
    }
    final own = _facilitiesOf(v.organizationId).map((f) => f.id).toSet();
    return [
      for (final r in _db.transportRequests)
        if (v.isRegulator || own.contains(r.sourceFacilityId)) _requestView(r),
    ]..sort((a, b) => b.request.createdAt.compareTo(a.request.createdAt));
  }

  TransportRequestView? transportRequestDetail(Viewer v, String id) {
    final r = _db.transportRequests.where((x) => x.id == id).firstOrNull;
    if (r == null) return null;
    if (v.role == UserRole.driver) {
      final d = _driver(v.driverId);
      if (d == null) return null;
      final mine = _db.allocations.any(
        (a) => a.requestId == r.id && a.driverId == d.id,
      );
      // A closed request someone else filled is not shown to other drivers.
      if (!mine && !r.status.acceptsDrivers) return null;
      return _requestView(r, viewer: d);
    }
    final own = _facilitiesOf(v.organizationId).map((f) => f.id).toSet();
    if (!v.isRegulator &&
        !own.contains(r.sourceFacilityId) &&
        !own.contains(r.destinationFacilityId)) {
      return null;
    }
    return _requestView(r);
  }

  AcceptTransportResponse acceptTransportRequest(
    Viewer v,
    AcceptTransportRequest r,
  ) {
    _requireRole(v, UserRole.driver, 'accept transport requests');
    final d = _driver(v.driverId);
    if (d == null) {
      throw const AppFailure(
        'forbidden',
        'This account is not linked to a driver record.',
      );
    }
    return _once('accept_transport', v, r.clientRequestId, r.toJson(), () {
      final request = _db.transportRequests
          .where((x) => x.id == r.requestId)
          .firstOrNull;
      if (request == null) {
        throw const AppFailure('not_found', 'Transport request not found.');
      }
      final previous = _db.allocations
          .where(
            (a) =>
                a.driverId == d.id &&
                a.requestId == request.id &&
                AllocationStatus.isOpen(a.status),
          )
          .firstOrNull;
      if (previous != null) {
        throw AppFailure(
          'already_accepted',
          'You already accepted this request (${plural(previous.cartonCount, 'carton')}, allocation ${previous.id}).',
        );
      }
      if (!request.status.acceptsDrivers || request.remainingCartons <= 0) {
        throw const AppFailure(
          'request_closed',
          'All cartons in this request have already been allocated to other drivers. Nothing was assigned to you.',
        );
      }
      final eligibility = driverEligibility(d, request: request);
      if (!eligibility.eligible) {
        final first = eligibility.failed.first;
        final code = switch (first.id) {
          'account_active' => 'forbidden',
          'licence_on_file' => 'driver_not_eligible',
          'on_duty' => 'driver_unavailable',
          'truck_free' => 'active_allocation_exists',
          'truck_compatible' => 'incompatible_truck',
          _ => 'driver_not_eligible',
        };
        throw AppFailure(code, '${first.label}: ${first.detail}');
      }
      final truck = _truck(d.truckId)!;
      final count = allocationSize(
        truckCapacity: truck.capacityCartons,
        remaining: request.remainingCartons,
      );
      final cartons = nextCartons(
        pool: request.packageIds,
        alreadyAllocated: _openlyAllocated(),
        count: count,
      );
      final source = _facility(request.sourceFacilityId)!;
      final intact =
          cartons.length == count &&
          cartons.every((id) {
            final p = _package(id);
            return p != null &&
                p.state == PackageState.reserved &&
                p.custodianType == CustodianType.facility &&
                p.custodianId == source.id;
          });
      if (!intact) {
        throw const AppFailure(
          'allocation_inconsistent',
          'The reserved cartons for this request do not match the records. Nothing was assigned; the warehouse must review the request.',
        );
      }

      final now = _now();
      final allocation = Allocation(
        id: nextId('ALC', _db.allocations.map((a) => a.id), 2),
        requestId: request.id,
        driverId: d.id,
        truckId: truck.id,
        packageIds: cartons,
        acceptedAt: now,
        idempotencyKey: r.clientRequestId,
        status: AllocationStatus.assigned,
      );
      final shipment = Shipment(
        id: nextId('SHP', _db.shipments.map((s) => s.id), 2),
        leg: request.leg,
        sourceFacilityId: request.sourceFacilityId,
        destinationFacilityId: request.destinationFacilityId,
        status: ShipmentStatus.assigned,
        packageIds: cartons,
        orderId: request.orderId,
        allocationId: allocation.id,
        driverId: d.id,
        truckId: truck.id,
        createdBy: v.uid,
      );
      final remaining = request.remainingCartons - count;
      final updatedRequest = request.copyWith(
        remainingCartons: remaining,
        status: remaining == 0
            ? TransportRequestStatus.filled
            : TransportRequestStatus.partiallyAllocated,
      );
      _db.allocations.add(allocation);
      _db.shipments.add(shipment);
      _replace(
        _db.transportRequests,
        (x) => x.id == request.id,
        updatedRequest,
      );
      _replace(
        _db.trucks,
        (t) => t.id == truck.id,
        truck.copyWith(available: false, activeShipmentId: shipment.id),
      );
      final order = _db.orders
          .where((o) => o.id == request.orderId)
          .firstOrNull;
      if (order != null &&
          (order.status == OrderStatus.accepted ||
              order.status == OrderStatus.partiallyAllocated)) {
        _replace(
          _db.orders,
          (o) => o.id == order.id,
          order.copyWith(
            status: remaining == 0
                ? OrderStatus.allocated
                : OrderStatus.partiallyAllocated,
          ),
        );
      }

      final destination = _facility(request.destinationFacilityId)!;
      _event(
        v,
        'Accepted ${request.id}: ${plural(count, 'carton')} allocated to truck ${truck.registrationNo} (${allocation.id}); ${plural(remaining, 'carton')} still open',
        'transport_request',
        request.id,
        now,
        orgIds: [source.organizationId, destination.organizationId],
        driverIds: [d.id],
      );
      _notifyOrg(
        source.organizationId,
        '${d.displayName} accepted ${request.id}: ${plural(count, 'carton')} on ${truck.registrationNo}. ${remaining == 0 ? 'All cartons are now allocated.' : '${plural(remaining, 'carton')} still need a driver.'}',
        '/warehouse/transport',
        now,
      );
      _notifyOrg(
        destination.organizationId,
        'Order ${request.orderId}: ${plural(count, 'carton')} assigned to ${d.displayName} (${truck.registrationNo}).',
        '/distributor/orders',
        now,
      );
      _notify(
        v.uid,
        'You were assigned ${plural(count, 'carton')} for ${request.id}. Open your manifest to see the carton list.',
        '/driver/assignments',
        now,
      );
      return AcceptTransportResponse(
        allocation: allocation,
        shipment: shipment,
        request: updatedRequest,
      );
    });
  }

  Driver setDriverAvailability(Viewer v, bool available) {
    _requireRole(v, UserRole.driver, 'change driver availability');
    final d = _driver(v.driverId);
    if (d == null) {
      throw const AppFailure('forbidden', 'No driver record is linked.');
    }
    if (_openAllocationOf(d.id) != null ||
        _truck(d.truckId)?.activeShipmentId != null) {
      throw const AppFailure(
        'active_allocation_exists',
        'You cannot change availability while you have an active job.',
      );
    }
    if (d.available == available) return d;
    final updated = d.copyWith(available: available);
    _replace(_db.drivers, (x) => x.id == d.id, updated);
    _event(
      v,
      available ? 'Marked as available for work' : 'Marked as off duty',
      'driver',
      d.id,
      _now(),
      orgIds: const [],
      driverIds: [d.id],
    );
    return updated;
  }
}
