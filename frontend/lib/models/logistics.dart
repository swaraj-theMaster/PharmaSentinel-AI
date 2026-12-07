import 'enums.dart';

/// Blueprint collection `order_items` (embedded in [Order] for the UI DTO).
class OrderItem {
  const OrderItem({
    required this.productId,
    required this.requestedUnits,
    required this.approvedUnits,
    required this.receivedUnits,
  });

  final String productId;
  final int requestedUnits;
  final int approvedUnits;
  final int receivedUnits;

  OrderItem copyWith({int? approvedUnits, int? receivedUnits}) => OrderItem(
    productId: productId,
    requestedUnits: requestedUnits,
    approvedUnits: approvedUnits ?? this.approvedUnits,
    receivedUnits: receivedUnits ?? this.receivedUnits,
  );
}

/// Blueprint collection `orders`. Requests travel upstream:
/// distributor → warehouse, pharmacy → distributor.
class Order {
  const Order({
    required this.id,
    required this.buyerOrgId,
    required this.sellerOrgId,
    required this.destinationFacilityId,
    required this.status,
    required this.requestedAt,
    required this.requestedBy,
    required this.items,
    this.acceptedAt,
    this.decidedBy,
    this.decisionNote,
    this.reservationId,
  });

  final String id;
  final String buyerOrgId;
  final String sellerOrgId;
  final String destinationFacilityId;
  final OrderStatus status;
  final DateTime requestedAt;
  final DateTime? acceptedAt;
  final String requestedBy;
  final List<OrderItem> items;

  /// `uid` of the seller user who accepted or rejected the request.
  final String? decidedBy;

  /// Rejection reason or partial-fulfilment note shown to the buyer.
  final String? decisionNote;

  /// Stock reservation created when the request was accepted.
  final String? reservationId;

  int get requestedUnits => items.fold(0, (s, i) => s + i.requestedUnits);
  int get approvedUnits => items.fold(0, (s, i) => s + i.approvedUnits);

  Order copyWith({
    OrderStatus? status,
    DateTime? acceptedAt,
    List<OrderItem>? items,
    String? decidedBy,
    String? decisionNote,
    String? reservationId,
  }) => Order(
    id: id,
    buyerOrgId: buyerOrgId,
    sellerOrgId: sellerOrgId,
    destinationFacilityId: destinationFacilityId,
    status: status ?? this.status,
    requestedAt: requestedAt,
    requestedBy: requestedBy,
    items: items ?? this.items,
    acceptedAt: acceptedAt ?? this.acceptedAt,
    decidedBy: decidedBy ?? this.decidedBy,
    decisionNote: decisionNote ?? this.decisionNote,
    reservationId: reservationId ?? this.reservationId,
  );
}

/// Blueprint collection `transport_requests`.
class TransportRequest {
  const TransportRequest({
    required this.id,
    required this.orderId,
    required this.sourceFacilityId,
    required this.destinationFacilityId,
    required this.totalCartons,
    required this.remainingCartons,
    required this.status,
    required this.createdAt,
    this.packageIds = const [],
    this.requiresColdChain = false,
    this.leg = ShipmentLeg.warehouseToDistributor,
  });

  final String id;
  final String orderId;
  final String sourceFacilityId;
  final String destinationFacilityId;
  final int totalCartons;
  final int remainingCartons;
  final TransportRequestStatus status;
  final DateTime createdAt;

  /// The reserved cartons this request offers to drivers, in FEFO order.
  /// Drivers receive them first-come, first-served.
  final List<String> packageIds;

  /// True when any carton needs a refrigerated (cold-chain) truck.
  final bool requiresColdChain;
  final ShipmentLeg leg;

  int get allocatedCartons => totalCartons - remainingCartons;

  TransportRequest copyWith({
    int? remainingCartons,
    TransportRequestStatus? status,
  }) => TransportRequest(
    id: id,
    orderId: orderId,
    sourceFacilityId: sourceFacilityId,
    destinationFacilityId: destinationFacilityId,
    totalCartons: totalCartons,
    remainingCartons: remainingCartons ?? this.remainingCartons,
    status: status ?? this.status,
    createdAt: createdAt,
    packageIds: packageIds,
    requiresColdChain: requiresColdChain,
    leg: leg,
  );
}

/// Allocation lifecycle values (stored as these exact strings).
abstract final class AllocationStatus {
  /// Accepted by the driver; cartons assigned, pickup not yet scanned.
  static const assigned = 'assigned';

  /// Picked up and travelling.
  static const active = 'active';
  static const completed = 'completed';
  static const cancelled = 'cancelled';

  static bool isOpen(String status) => status == assigned || status == active;
}

/// Blueprint collection `allocations` (FIFO allocation result).
class Allocation {
  const Allocation({
    required this.id,
    required this.requestId,
    required this.driverId,
    required this.truckId,
    required this.packageIds,
    required this.acceptedAt,
    required this.idempotencyKey,
    required this.status,
  });

  final String id;
  final String requestId;
  final String driverId;
  final String truckId;
  final List<String> packageIds;
  final DateTime acceptedAt;
  final String idempotencyKey;
  final String status;

  int get cartonCount => packageIds.length;
}

/// Blueprint collection `shipments` (+ `shipment_items` as [packageIds]).
class Shipment {
  const Shipment({
    required this.id,
    required this.leg,
    required this.sourceFacilityId,
    required this.destinationFacilityId,
    required this.status,
    required this.packageIds,
    this.orderId,
    this.allocationId,
    this.driverId,
    this.truckId,
    this.dispatchedAt,
    this.expectedAt,
    this.receivedAt,
    this.receivedPackageIds = const [],
    this.createdBy,
  });

  final String id;
  final ShipmentLeg leg;
  final String sourceFacilityId;
  final String destinationFacilityId;
  final ShipmentStatus status;
  final List<String> packageIds;
  final String? orderId;
  final String? allocationId;
  final String? driverId;
  final String? truckId;
  final DateTime? dispatchedAt;
  final DateTime? expectedAt;
  final DateTime? receivedAt;

  /// Cartons confirmed by the receiver's scan. For a partial receipt this is
  /// a subset of [packageIds]; the rest are still recorded as in transit.
  final List<String> receivedPackageIds;

  /// `uid` of the user who dispatched / accepted the shipment.
  final String? createdBy;

  int get cartonCount => packageIds.length;

  List<String> get outstandingPackageIds => [
    for (final id in packageIds)
      if (!receivedPackageIds.contains(id)) id,
  ];

  Shipment copyWith({
    ShipmentStatus? status,
    DateTime? receivedAt,
    List<String>? receivedPackageIds,
  }) => Shipment(
    id: id,
    leg: leg,
    sourceFacilityId: sourceFacilityId,
    destinationFacilityId: destinationFacilityId,
    status: status ?? this.status,
    packageIds: packageIds,
    orderId: orderId,
    allocationId: allocationId,
    driverId: driverId,
    truckId: truckId,
    dispatchedAt: dispatchedAt,
    expectedAt: expectedAt,
    receivedAt: receivedAt ?? this.receivedAt,
    receivedPackageIds: receivedPackageIds ?? this.receivedPackageIds,
    createdBy: createdBy,
  );
}

/// Blueprint collection `reservations` (proposed): cartons set aside for an
/// accepted order so they cannot be offered twice.
class Reservation {
  const Reservation({
    required this.id,
    required this.orderId,
    required this.facilityId,
    required this.packageIds,
    required this.units,
    required this.status,
    required this.createdAt,
    required this.createdBy,
  });

  final String id;
  final String orderId;
  final String facilityId;
  final List<String> packageIds;
  final int units;

  /// `active`, `released` or `consumed`.
  final String status;
  final DateTime createdAt;
  final String createdBy;
}

/// Blueprint `supply_links` (proposed): which buyer may order from which
/// seller, and which warehouses a manufacturer may dispatch to.
class SupplyLink {
  const SupplyLink({
    required this.sellerOrgId,
    required this.buyerOrgId,
    this.active = true,
  });

  final String sellerOrgId;
  final String buyerOrgId;
  final bool active;
}

/// Blueprint collection `journeys` + RTDB `/journeys/{id}/live` snapshot.
/// Stage 1 shows a static snapshot only; no live simulation.
class Journey {
  const Journey({
    required this.id,
    required this.shipmentId,
    required this.routeId,
    required this.driverId,
    required this.truckId,
    required this.status,
    required this.progressPct,
    required this.speedKph,
    required this.clockMultiplier,
    required this.trackingActive,
    required this.offRoute,
    required this.sequence,
    required this.updatedAt,
    this.startedAt,
    this.endedAt,
  });

  final String id;
  final String shipmentId;

  /// Null for a journey initialised at pickup (Stage 5) – routes come with the
  /// Stage 6 simulation.
  final String? routeId;
  final String driverId;
  final String truckId;
  final JourneyStatus status;
  final double progressPct;
  final double speedKph;
  final double clockMultiplier;
  final bool trackingActive;
  final bool offRoute;
  final int sequence;
  final DateTime updatedAt;
  final DateTime? startedAt;
  final DateTime? endedAt;
}
