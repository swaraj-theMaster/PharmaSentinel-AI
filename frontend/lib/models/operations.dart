// Stage 2 request / response DTOs for every operational workflow.
//
// These classes are the exact contract the Stage 3 FastAPI + Firebase
// implementation must honour (see docs/DATA_API_CONTRACTS.md §8). Field names
// are camelCase, enum values use their snake_case `wire` string, timestamps
// are ISO-8601 UTC strings and IDs are opaque strings.
//
// Every mutating request carries a `clientRequestId` (idempotency key). The
// same key + same payload returns the original response without changing
// anything again; the same key with a different payload is rejected with
// `idempotency_conflict`.

import 'identity.dart';
import 'logistics.dart';
import 'stock.dart';

String _iso(DateTime d) => d.toUtc().toIso8601String();

/// Calendar date (no time) as `YYYY-MM-DD`.
String isoDate(DateTime d) {
  final u = d.toUtc();
  String two(int v) => v.toString().padLeft(2, '0');
  return '${u.year}-${two(u.month)}-${two(u.day)}';
}

// =================================================================== shared

/// One line of the demo-only eligibility policy (see [EligibilityReport]).
class EligibilityCheck {
  const EligibilityCheck({
    required this.id,
    required this.label,
    required this.passed,
    required this.detail,
  });

  /// Stable machine ID, e.g. `gmp_on_file`, `truck_free`.
  final String id;
  final String label;
  final bool passed;
  final String detail;

  Map<String, Object?> toJson() => {
    'id': id,
    'label': label,
    'passed': passed,
    'detail': detail,
  };
}

/// Result of the **demo-only** eligibility policy `demo_policy_v1`.
///
/// Real document verification (OCR + registry matching) does not exist yet,
/// so Stage 2 accepts documents that are *on file and not rejected or
/// expired*. Nothing is ever marked "verified" by this policy.
class EligibilityReport {
  const EligibilityReport({required this.checks, this.policyId = policyV1});

  static const policyV1 = 'demo_policy_v1';

  final String policyId;
  final List<EligibilityCheck> checks;

  bool get eligible => checks.every((c) => c.passed);
  List<EligibilityCheck> get failed => [
    for (final c in checks)
      if (!c.passed) c,
  ];

  Map<String, Object?> toJson() => {
    'policyId': policyId,
    'eligible': eligible,
    'checks': [for (final c in checks) c.toJson()],
  };
}

// ============================================================ A. create batch

/// `POST /batches` – manufacturer only.
class CreateBatchRequest {
  const CreateBatchRequest({
    required this.clientRequestId,
    required this.productId,
    required this.batchNumber,
    required this.manufacturedOn,
    required this.expiresOn,
    required this.totalUnits,
    required this.cartonUnits,
  });

  final String clientRequestId;
  final String productId;

  /// Manufacturer's own batch number (unique per manufacturer).
  final String batchNumber;

  /// Calendar dates (UTC midnight).
  final DateTime manufacturedOn;
  final DateTime expiresOn;

  /// Total medicine units in the batch.
  final int totalUnits;

  /// Units in each transport carton; must sum to [totalUnits].
  final List<int> cartonUnits;

  int get cartonCount => cartonUnits.length;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'productId': productId,
    'batchNumber': batchNumber,
    'manufacturedOn': isoDate(manufacturedOn),
    'expiresOn': isoDate(expiresOn),
    'totalUnits': totalUnits,
    'cartonUnits': cartonUnits,
  };
}

class CreateBatchResponse {
  const CreateBatchResponse({
    required this.batch,
    required this.packages,
    required this.productionFacilityId,
    required this.auditEventId,
  });

  final Batch batch;
  final List<Package> packages;
  final String productionFacilityId;
  final String auditEventId;

  Map<String, Object?> toJson() => {
    'batch': batchToJson(batch),
    'packages': [for (final p in packages) packageToJson(p)],
    'productionFacilityId': productionFacilityId,
    'auditEventId': auditEventId,
  };
}

// ================================================================ B. dispatch

/// What the manufacturer can dispatch right now.
class DispatchOptions {
  const DispatchOptions({required this.batches, required this.destinations});

  final List<DispatchCandidate> batches;

  /// Warehouse facilities linked to this manufacturer.
  final List<Facility> destinations;
}

class DispatchCandidate {
  const DispatchCandidate({
    required this.batch,
    required this.product,
    required this.cartonsAtPlant,
  });

  final Batch batch;
  final Product product;

  /// Full, available cartons still at the manufacturer's plant.
  final List<Package> cartonsAtPlant;

  int get unitsAtPlant =>
      cartonsAtPlant.fold(0, (s, p) => s + p.remainingUnits);
}

/// `POST /shipments/dispatch` – manufacturer → warehouse (no driver leg).
class DispatchRequest {
  const DispatchRequest({
    required this.clientRequestId,
    required this.batchId,
    required this.destinationFacilityId,
    required this.packageIds,
  });

  final String clientRequestId;
  final String batchId;
  final String destinationFacilityId;
  final List<String> packageIds;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'batchId': batchId,
    'destinationFacilityId': destinationFacilityId,
    'packageIds': packageIds,
  };
}

class DispatchResponse {
  const DispatchResponse({required this.shipment, required this.batch});

  final Shipment shipment;
  final Batch batch;

  Map<String, Object?> toJson() => {
    'shipment': shipmentToJson(shipment),
    'batchStatus': batch.status.wire,
  };
}

// ========================================================= C. scan + receipt

enum ScanOutcome {
  accepted('accepted', 'Matched'),
  duplicate('duplicate_scan', 'Already scanned'),
  alreadyReceived('already_received', 'Already received'),
  unexpected('unexpected_carton', 'Not in this shipment'),
  unknown('unknown_code', 'Unknown code'),
  // Stage 5 pickup outcomes
  batchCode('batch_code', 'Batch code – scan each carton'),
  wrongShipment('wrong_shipment', 'Belongs to another job'),
  unavailable('carton_unavailable', 'Cannot be collected');

  const ScanOutcome(this.wire, this.label);
  final String wire;
  final String label;

  bool get isAccepted => this == accepted;
}

class ScanAttempt {
  const ScanAttempt({
    required this.code,
    required this.outcome,
    required this.message,
    required this.at,
    this.packageId,
  });

  /// Exactly what was typed / scanned (trimmed).
  final String code;
  final ScanOutcome outcome;
  final String message;
  final DateTime at;

  /// Resolved carton ID when the code matched a known carton.
  final String? packageId;

  Map<String, Object?> toJson() => {
    'code': code,
    'outcome': outcome.wire,
    'message': message,
    'at': _iso(at),
    'packageId': packageId,
  };
}

/// Server-side scan session for one shipment receipt (`scan_sessions`).
class ScanSession {
  const ScanSession({
    required this.shipmentId,
    required this.facilityId,
    required this.scannedPackageIds,
    required this.attempts,
  });

  final String shipmentId;
  final String facilityId;
  final List<String> scannedPackageIds;

  /// Every attempt, newest last, including rejected ones (kept for audit).
  final List<ScanAttempt> attempts;

  List<ScanAttempt> get rejected => [
    for (final a in attempts)
      if (!a.outcome.isAccepted) a,
  ];
}

/// `POST /shipments/{id}/scans`
class RecordScanRequest {
  const RecordScanRequest({required this.shipmentId, required this.code});

  final String shipmentId;

  /// Carton QR value (`QR-PKG-013`) or carton ID (`PKG-013`), any case.
  final String code;

  Map<String, Object?> toJson() => {'shipmentId': shipmentId, 'code': code};
}

class ScanResult {
  const ScanResult({required this.attempt, required this.session});

  final ScanAttempt attempt;
  final ScanSession session;
}

/// One expected carton on the receipt screen.
class ReceiptLine {
  const ReceiptLine({
    required this.package,
    required this.batch,
    required this.scanned,
  });

  final Package package;
  final Batch batch;
  final bool scanned;
}

/// Everything the receipt screen needs (`GET /shipments/{id}/receipt`).
class ReceiptView {
  const ReceiptView({
    required this.shipment,
    required this.source,
    required this.destination,
    required this.expected,
    required this.alreadyReceived,
    required this.session,
    required this.receivable,
    this.notReceivableReason,
  });

  final Shipment shipment;
  final Facility source;
  final Facility destination;

  /// Cartons still waiting to be received.
  final List<ReceiptLine> expected;

  /// Cartons confirmed in an earlier (partial) receipt.
  final List<String> alreadyReceived;
  final ScanSession session;
  final bool receivable;
  final String? notReceivableReason;

  int get scannedCount => expected.where((l) => l.scanned).length;
  int get missingCount => expected.length - scannedCount;
}

/// `POST /shipments/{id}/receipt`
class ConfirmReceiptRequest {
  const ConfirmReceiptRequest({
    required this.clientRequestId,
    required this.shipmentId,
    this.acceptPartial = false,
    this.note,
  });

  final String clientRequestId;
  final String shipmentId;

  /// Must be true when some expected cartons were not scanned.
  final bool acceptPartial;
  final String? note;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'shipmentId': shipmentId,
    'acceptPartial': acceptPartial,
    'note': note,
  };
}

class ConfirmReceiptResponse {
  const ConfirmReceiptResponse({
    required this.shipment,
    required this.receivedPackageIds,
    required this.missingPackageIds,
    required this.creditedUnits,
    this.alertId,
  });

  final Shipment shipment;

  /// Cartons credited to inventory by *this* confirmation.
  final List<String> receivedPackageIds;

  /// Cartons still outstanding after this confirmation.
  final List<String> missingPackageIds;
  final int creditedUnits;

  /// Scan-mismatch alert raised for a partial receipt.
  final String? alertId;

  Map<String, Object?> toJson() => {
    'shipment': shipmentToJson(shipment),
    'receivedPackageIds': receivedPackageIds,
    'missingPackageIds': missingPackageIds,
    'creditedUnits': creditedUnits,
    'alertId': alertId,
  };
}

// ======================================================= D. purchase request

/// A warehouse the buyer may order from, with what it can supply now.
class SupplierOption {
  const SupplierOption({
    required this.organization,
    required this.facility,
    required this.products,
  });

  final Organization organization;
  final Facility facility;
  final List<ProductAvailability> products;
}

class ProductAvailability {
  const ProductAvailability({
    required this.product,
    required this.availableUnits,
    required this.availableCartons,
    required this.cartonSizes,
  });

  final Product product;

  /// Units in full, unexpired, unreserved, not-held cartons.
  final int availableUnits;
  final int availableCartons;

  /// Distinct carton sizes in units, smallest first (e.g. `[100]`).
  final List<int> cartonSizes;
}

/// Whether a requested quantity can be met with whole cartons (FEFO order).
class OrderQuote {
  const OrderQuote({
    required this.productId,
    required this.requestedUnits,
    required this.availableUnits,
    required this.lowerUnits,
    required this.lowerCartons,
    this.higherUnits,
    this.higherCartons,
  });

  final String productId;
  final int requestedUnits;
  final int availableUnits;

  /// Largest whole-carton total ≤ requested (FEFO prefix).
  final int lowerUnits;
  final int lowerCartons;

  /// Next whole-carton total above [lowerUnits], if stock allows.
  final int? higherUnits;
  final int? higherCartons;

  bool get exact => requestedUnits > 0 && lowerUnits == requestedUnits;
  bool get exceedsStock => requestedUnits > availableUnits;
}

class PurchaseItem {
  const PurchaseItem({required this.productId, required this.requestedUnits});

  final String productId;

  /// Medicine units (not cartons).
  final int requestedUnits;

  Map<String, Object?> toJson() => {
    'productId': productId,
    'requestedUnits': requestedUnits,
  };
}

/// `POST /orders` – distributor → warehouse in Stage 2.
class CreatePurchaseRequest {
  const CreatePurchaseRequest({
    required this.clientRequestId,
    required this.sellerOrgId,
    required this.items,
  });

  final String clientRequestId;
  final String sellerOrgId;

  /// Stage 2 accepts exactly one item.
  final List<PurchaseItem> items;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'sellerOrgId': sellerOrgId,
    'items': [for (final i in items) i.toJson()],
  };
}

class CreatePurchaseResponse {
  const CreatePurchaseResponse({required this.order});
  final Order order;

  Map<String, Object?> toJson() => {'order': orderToJson(order)};
}

// ===================================================== E. FEFO reservation

enum PlanOutcome {
  full('full', 'Can be fully supplied'),
  partial('partial', 'Can be partly supplied'),
  none('none', 'Cannot be supplied');

  const PlanOutcome(this.wire, this.label);
  final String wire;
  final String label;
}

enum ExclusionReason {
  expired('expired', 'Expired'),
  held('held', 'On hold'),
  reserved('reserved', 'Already reserved'),
  allocated('allocated', 'Already allocated to a truck'),
  opened('opened', 'Opened carton (not full)'),
  notAvailable('not_available', 'Not available');

  const ExclusionReason(this.wire, this.label);
  final String wire;
  final String label;
}

class PlannedCarton {
  const PlannedCarton({
    required this.packageId,
    required this.batchId,
    required this.batchNumber,
    required this.expiresAt,
    required this.units,
  });

  final String packageId;
  final String batchId;
  final String batchNumber;
  final DateTime expiresAt;
  final int units;

  Map<String, Object?> toJson() => {
    'packageId': packageId,
    'batchId': batchId,
    'batchNumber': batchNumber,
    'expiresAt': _iso(expiresAt),
    'units': units,
  };
}

class ExcludedCarton {
  const ExcludedCarton({
    required this.packageId,
    required this.batchId,
    required this.reason,
  });

  final String packageId;
  final String batchId;
  final ExclusionReason reason;
}

/// FEFO recommendation for one order (`GET /orders/{id}/reservation-plan`).
class ReservationPlan {
  const ReservationPlan({
    required this.orderId,
    required this.productId,
    required this.facilityId,
    required this.requestedUnits,
    required this.cartons,
    required this.eligibleUnits,
    required this.excluded,
  });

  final String orderId;
  final String productId;
  final String facilityId;
  final int requestedUnits;

  /// Recommended cartons in FEFO order.
  final List<PlannedCarton> cartons;

  /// All eligible units of this product at the facility.
  final int eligibleUnits;

  /// Cartons of this product that were skipped, with the reason.
  final List<ExcludedCarton> excluded;

  int get plannedUnits => cartons.fold(0, (s, c) => s + c.units);
  int get shortfallUnits => requestedUnits - plannedUnits;
  List<String> get packageIds => [for (final c in cartons) c.packageId];

  PlanOutcome get outcome => plannedUnits == 0
      ? PlanOutcome.none
      : plannedUnits == requestedUnits
      ? PlanOutcome.full
      : PlanOutcome.partial;

  Map<String, Object?> toJson() => {
    'orderId': orderId,
    'productId': productId,
    'facilityId': facilityId,
    'requestedUnits': requestedUnits,
    'plannedUnits': plannedUnits,
    'outcome': outcome.wire,
    'cartons': [for (final c in cartons) c.toJson()],
    'excluded': [
      for (final e in excluded)
        {'packageId': e.packageId, 'reason': e.reason.wire},
    ],
  };
}

enum ReviewDecision {
  accept('accept'),
  reject('reject');

  const ReviewDecision(this.wire);
  final String wire;
}

/// `POST /orders/{id}/review` – seller (warehouse) only.
class ReviewOrderRequest {
  const ReviewOrderRequest({
    required this.clientRequestId,
    required this.orderId,
    required this.decision,
    this.plannedPackageIds = const [],
    this.acceptPartial = false,
    this.reason,
  });

  final String clientRequestId;
  final String orderId;
  final ReviewDecision decision;

  /// The FEFO plan the reviewer saw. The server re-computes the plan and
  /// rejects with `plan_changed` if stock moved in the meantime.
  final List<String> plannedPackageIds;

  /// Required (true) when the plan covers less than the requested units.
  final bool acceptPartial;

  /// Required for a rejection.
  final String? reason;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'orderId': orderId,
    'decision': decision.wire,
    'plannedPackageIds': plannedPackageIds,
    'acceptPartial': acceptPartial,
    'reason': reason,
  };
}

class ReviewOrderResponse {
  const ReviewOrderResponse({
    required this.order,
    this.reservation,
    this.transportRequest,
  });

  final Order order;
  final Reservation? reservation;
  final TransportRequest? transportRequest;

  Map<String, Object?> toJson() => {
    'order': orderToJson(order),
    'reservationId': reservation?.id,
    'transportRequestId': transportRequest?.id,
  };
}

// ==================================================== F. driver allocation

/// A transport request joined with the records needed to show it, plus the
/// viewing driver's eligibility (when the viewer is a driver).
class TransportRequestView {
  const TransportRequestView({
    required this.request,
    required this.source,
    required this.destination,
    required this.allocations,
    this.eligibility,
    this.offerCartons,
  });

  final TransportRequest request;
  final Facility source;
  final Facility destination;
  final List<AllocationView> allocations;

  /// Driver viewer only.
  final EligibilityReport? eligibility;

  /// Cartons this driver would receive if they accepted now:
  /// `min(truck capacity, remaining cartons)`.
  final int? offerCartons;
}

class AllocationView {
  const AllocationView({
    required this.allocation,
    required this.driverName,
    required this.truck,
  });

  final Allocation allocation;
  final String driverName;
  final Truck truck;
}

/// `POST /transport-requests/{id}/accept` – driver only. Driver and truck
/// come from the authenticated session, never from the request body.
class AcceptTransportRequest {
  const AcceptTransportRequest({
    required this.clientRequestId,
    required this.requestId,
  });

  final String clientRequestId;
  final String requestId;

  Map<String, Object?> toJson() => {
    'clientRequestId': clientRequestId,
    'requestId': requestId,
  };
}

class AcceptTransportResponse {
  const AcceptTransportResponse({
    required this.allocation,
    required this.shipment,
    required this.request,
  });

  final Allocation allocation;
  final Shipment shipment;

  /// The request after this allocation (remaining cartons, status).
  final TransportRequest request;

  int get allocatedCartons => allocation.cartonCount;

  Map<String, Object?> toJson() => {
    'allocation': {
      'id': allocation.id,
      'requestId': allocation.requestId,
      'driverId': allocation.driverId,
      'truckId': allocation.truckId,
      'packageIds': allocation.packageIds,
      'acceptedAt': _iso(allocation.acceptedAt),
      'idempotencyKey': allocation.idempotencyKey,
      'status': allocation.status,
    },
    'shipmentId': shipment.id,
    'allocatedCartons': allocatedCartons,
    'remainingCartons': request.remainingCartons,
    'requestStatus': request.status.wire,
  };
}

/// `PATCH /drivers/me/availability`
class SetAvailabilityRequest {
  const SetAvailabilityRequest({required this.available});
  final bool available;

  Map<String, Object?> toJson() => {'available': available};
}

// ================================================== record → JSON helpers

Map<String, Object?> batchToJson(Batch b) => {
  'id': b.id,
  'productId': b.productId,
  'manufacturerId': b.manufacturerId,
  'batchNumber': b.batchNumber,
  'manufacturedAt': _iso(b.manufacturedAt),
  'expiresAt': _iso(b.expiresAt),
  'totalUnits': b.totalUnits,
  'cartonCount': b.cartonCount,
  'status': b.status.wire,
  'qrPayload': b.qrPayload,
  'ledgerStatus': b.ledgerStatus.wire,
  'ledgerTxRef': b.ledgerTxRef,
  'createdAt': b.createdAt == null ? null : _iso(b.createdAt!),
  'createdBy': b.createdBy,
};

Map<String, Object?> packageToJson(Package p) => {
  'id': p.id,
  'batchId': p.batchId,
  'qrId': p.qrId,
  'initialUnits': p.initialUnits,
  'remainingUnits': p.remainingUnits,
  'ownerOrgId': p.ownerOrgId,
  'custodianType': p.custodianType.name,
  'custodianId': p.custodianId,
  'state': p.state.wire,
};

Map<String, Object?> shipmentToJson(Shipment s) => {
  'id': s.id,
  'leg': s.leg.wire,
  'sourceFacilityId': s.sourceFacilityId,
  'destinationFacilityId': s.destinationFacilityId,
  'status': s.status.wire,
  'packageIds': s.packageIds,
  'receivedPackageIds': s.receivedPackageIds,
  'orderId': s.orderId,
  'allocationId': s.allocationId,
  'driverId': s.driverId,
  'truckId': s.truckId,
  'dispatchedAt': s.dispatchedAt == null ? null : _iso(s.dispatchedAt!),
  'expectedAt': s.expectedAt == null ? null : _iso(s.expectedAt!),
  'receivedAt': s.receivedAt == null ? null : _iso(s.receivedAt!),
};

Map<String, Object?> orderToJson(Order o) => {
  'id': o.id,
  'buyerOrgId': o.buyerOrgId,
  'sellerOrgId': o.sellerOrgId,
  'destinationFacilityId': o.destinationFacilityId,
  'status': o.status.wire,
  'requestedAt': _iso(o.requestedAt),
  'acceptedAt': o.acceptedAt == null ? null : _iso(o.acceptedAt!),
  'requestedBy': o.requestedBy,
  'decidedBy': o.decidedBy,
  'decisionNote': o.decisionNote,
  'reservationId': o.reservationId,
  'items': [
    for (final i in o.items)
      {
        'productId': i.productId,
        'requestedUnits': i.requestedUnits,
        'approvedUnits': i.approvedUnits,
        'receivedUnits': i.receivedUnits,
      },
  ],
};
