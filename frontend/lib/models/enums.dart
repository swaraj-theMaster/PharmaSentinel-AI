// Canonical state vocabulary from blueprint section 14 (draft).
// `wire` is the snake_case value that the future API / Firestore will use.

enum UserRole {
  manufacturer('manufacturer', 'Manufacturer'),
  warehouse('warehouse', 'Warehouse'),
  driver('driver', 'Transport / Driver'),
  distributor('distributor', 'Distributor'),
  pharmacy('pharmacy', 'Chemist / Pharmacy'),
  regulator('regulator', 'CDSCO Regulator (demo)');

  const UserRole(this.wire, this.label);

  /// Also used as the route prefix, e.g. `/manufacturer/dashboard`.
  final String wire;
  final String label;

  String get homePath => '/$wire/dashboard';

  /// Roles that may be chosen during public registration.
  /// The regulator role is never publicly assignable (blueprint R01, S1-02).
  static const List<UserRole> publiclyRegistrable = [
    manufacturer,
    warehouse,
    driver,
    distributor,
    pharmacy,
  ];

  static UserRole? fromWire(String value) {
    for (final r in values) {
      if (r.wire == value) return r;
    }
    return null;
  }
}

enum AccountStatus {
  pending('pending', 'Pending review'),
  active('active', 'Active'),
  suspended('suspended', 'Suspended');

  const AccountStatus(this.wire, this.label);
  final String wire;
  final String label;
}

enum DocumentStatus {
  submitted('submitted', 'Submitted'),
  processing('processing', 'Processing'),
  underReview('under_review', 'Under review'),
  verified('verified', 'Verified'),
  rejected('rejected', 'Rejected'),
  expired('expired', 'Expired');

  const DocumentStatus(this.wire, this.label);
  final String wire;
  final String label;
}

enum OrderStatus {
  pending('pending', 'Pending'),
  accepted('accepted', 'Accepted'),
  partiallyAllocated('partially_allocated', 'Partially allocated'),
  allocated('allocated', 'Allocated'),
  inTransit('in_transit', 'In transit'),
  partiallyReceived('partially_received', 'Partially received'),
  completed('completed', 'Completed'),
  completedWithLoss('completed_with_loss', 'Completed – loss recorded'),
  rejected('rejected', 'Rejected'),
  cancelled('cancelled', 'Cancelled');

  const OrderStatus(this.wire, this.label);
  final String wire;
  final String label;

  bool get isOpen =>
      this != completed &&
      this != completedWithLoss &&
      this != rejected &&
      this != cancelled;
}

enum TransportRequestStatus {
  open('open', 'Open'),
  partiallyAllocated('partially_allocated', 'Partially allocated'),
  filled('filled', 'Filled'),
  cancelled('cancelled', 'Cancelled');

  const TransportRequestStatus(this.wire, this.label);
  final String wire;
  final String label;

  bool get acceptsDrivers => this == open || this == partiallyAllocated;
}

enum ShipmentStatus {
  assigned('assigned', 'Assigned'),
  pickupPending('pickup_pending', 'Pickup pending'),
  inTransit('in_transit', 'In transit'),
  awaitingReceipt('awaiting_receipt', 'Awaiting receipt'),
  partiallyReceived('partially_received', 'Partially received'),
  received('received', 'Received'),
  receivedWithLoss('received_with_loss', 'Received – loss recorded'),
  disputed('disputed', 'Disputed'),
  cancelled('cancelled', 'Cancelled');

  const ShipmentStatus(this.wire, this.label);
  final String wire;
  final String label;

  bool get isActive =>
      this == assigned ||
      this == pickupPending ||
      this == inTransit ||
      this == awaitingReceipt ||
      this == partiallyReceived;
}

/// Which transport leg a shipment belongs to.
enum ShipmentLeg {
  manufacturerToWarehouse(
    'manufacturer_to_warehouse',
    'Manufacturer → Warehouse',
  ),
  warehouseToDistributor('warehouse_to_distributor', 'Warehouse → Distributor'),
  distributorToPharmacy('distributor_to_pharmacy', 'Distributor → Pharmacy');

  const ShipmentLeg(this.wire, this.label);
  final String wire;
  final String label;
}

enum JourneyStatus {
  ready('ready', 'Ready'),
  moving('moving', 'Moving'),
  paused('paused', 'Paused'),
  arrived('arrived', 'Arrived'),
  completed('completed', 'Completed'),
  disputed('disputed', 'Disputed');

  const JourneyStatus(this.wire, this.label);
  final String wire;
  final String label;

  bool get isActive => this != completed;
}

/// Package (carton) state; inventory buckets are derived from these.
enum PackageState {
  available('available', 'Available'),
  reserved('reserved', 'Reserved'),
  inTransit('in_transit', 'In transit'),
  held('held', 'Held'),
  expired('expired', 'Expired'),
  dispensed('dispensed', 'Dispensed'),
  writtenOff('written_off', 'Recorded as unaccounted for (written off)');

  const PackageState(this.wire, this.label);
  final String wire;
  final String label;
}

/// Batch lifecycle used by the manufacturer views (proposed, not in blueprint
/// vocabulary; derived from package locations).
enum BatchStatus {
  created('created', 'Created – not dispatched'),
  dispatched('dispatched', 'Dispatched to warehouse'),
  atWarehouse('at_warehouse', 'At warehouse'),
  inDistribution('in_distribution', 'In distribution');

  const BatchStatus(this.wire, this.label);
  final String wire;
  final String label;
}

enum AlertSeverity {
  low('low', 'Low'),
  medium('medium', 'Medium'),
  high('high', 'High'),
  critical('critical', 'Critical');

  const AlertSeverity(this.wire, this.label);
  final String wire;
  final String label;
}

enum AlertStatus {
  open('open', 'Open'),
  acknowledged('acknowledged', 'Acknowledged'),
  investigating('investigating', 'Investigating'),
  resolved('resolved', 'Resolved'),
  reopened('reopened', 'Reopened');

  const AlertStatus(this.wire, this.label);
  final String wire;
  final String label;

  bool get isOpen => this == open || this == reopened;
  bool get isUnresolved => this != resolved;

  /// Validated transitions (blueprint: statuses are not freely editable).
  Set<AlertStatus> get allowedNext => switch (this) {
    open => {acknowledged, investigating},
    reopened => {acknowledged, investigating},
    acknowledged => {investigating, resolved},
    investigating => {resolved},
    resolved => {reopened},
  };
}

enum AlertCategory {
  storage('storage', 'Storage conditions'),
  expiry('expiry', 'Expiry'),
  pendingDispatch('pending_dispatch', 'Pending dispatch'),
  delay('delay', 'Delivery delay'),
  routeDeviation('route_deviation', 'Route deviation'),
  scanMismatch('scan_mismatch', 'Scan mismatch'),
  certificate('certificate', 'Certificate / licence'),
  prescription('prescription', 'Prescription discrepancy'),
  device('device', 'Sensor device'),
  qualityHold('quality_hold', 'Quality hold (simulated)'),
  blockchainIntegrity('blockchain_integrity', 'Blockchain integrity'),
  blockchainInfrastructure(
    'blockchain_infrastructure',
    'Blockchain network (infrastructure)',
  ),
  mlAnomaly('ml_anomaly', 'ML statistical anomaly (review)'),
  graphFlow('graph_flow', 'Supply-network flow (graph rule)'),
  ocrRegistry('ocr_registry', 'OCR registry mismatch (synthetic)'),
  complianceWarning(
    'compliance_warning',
    'Compliance warning (academic policy)',
  );

  const AlertCategory(this.wire, this.label);
  final String wire;
  final String label;
}

/// Blockchain ledger state. Everything is `notIntegrated` in Stage 1 – no
/// transaction hashes are ever invented.
enum LedgerStatus {
  notIntegrated('not_integrated', 'Not integrated'),
  pending('pending', 'Pending'),
  confirmed('confirmed', 'Confirmed'),
  failed('failed', 'Failed');

  const LedgerStatus(this.wire, this.label);
  final String wire;
  final String label;
}
