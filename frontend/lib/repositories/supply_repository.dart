import '../models/models.dart';

/// Read-only lookup tables used for showing names instead of raw IDs.
class ReferenceData {
  ReferenceData({
    required List<Organization> organizations,
    required List<Facility> facilities,
    required List<Product> products,
    required List<StorageProfile> storageProfiles,
    required List<Driver> drivers,
    required List<Truck> trucks,
  }) : organizations = {for (final o in organizations) o.id: o},
       facilities = {for (final f in facilities) f.id: f},
       products = {for (final p in products) p.id: p},
       storageProfiles = {for (final s in storageProfiles) s.id: s},
       drivers = {for (final d in drivers) d.id: d},
       trucks = {for (final t in trucks) t.id: t};

  final Map<String, Organization> organizations;
  final Map<String, Facility> facilities;
  final Map<String, Product> products;
  final Map<String, StorageProfile> storageProfiles;
  final Map<String, Driver> drivers;
  final Map<String, Truck> trucks;

  String orgName(String? id) => organizations[id]?.name ?? (id ?? '—');
  String facilityName(String? id) => facilities[id]?.name ?? (id ?? '—');
  String productName(String? id) => products[id]?.name ?? (id ?? '—');

  /// Name for an alert/doc owner which may be an organisation or a driver.
  String ownerName(String id) =>
      organizations[id]?.name ?? drivers[id]?.displayName ?? id;
}

/// Shipment joined with the records needed to display it.
class ShipmentView {
  const ShipmentView({
    required this.shipment,
    required this.source,
    required this.destination,
    required this.batchIds,
    this.driver,
    this.truck,
    this.journey,
  });

  final Shipment shipment;
  final Facility source;
  final Facility destination;
  final List<String> batchIds;
  final Driver? driver;
  final Truck? truck;
  final Journey? journey;
}

class OrderView {
  const OrderView({
    required this.order,
    required this.buyer,
    required this.seller,
    required this.destination,
  });

  final Order order;
  final Organization buyer;
  final Organization seller;
  final Facility destination;
}

/// Everything known about one batch (manufacturer detail / regulator trace).
class BatchTrace {
  const BatchTrace({
    required this.batch,
    required this.product,
    required this.packages,
    required this.shipments,
    required this.events,
    required this.cartonsByLocation,
  });

  final Batch batch;
  final Product product;
  final List<Package> packages;
  final List<ShipmentView> shipments;
  final List<ActivityEvent> events;

  /// e.g. {"Bhiwandi Storage Hub": 8, "In transit": 4}
  final Map<String, int> cartonsByLocation;
}

class DriverWork {
  const DriverWork({
    required this.driver,
    required this.truck,
    required this.openRequests,
    required this.history,
    required this.eligibility,
    this.active,
    this.manifest = const [],
  });

  final Driver driver;
  final Truck truck;

  /// Open requests this driver may accept (empty while not eligible).
  final List<TransportRequest> openRequests;
  final ShipmentView? active;
  final List<ShipmentView> history;

  /// Demo-only eligibility policy result (no request-specific checks).
  final EligibilityReport eligibility;

  /// Cartons of the active job with their batch (the driver's manifest).
  final List<ManifestLine> manifest;

  /// Prototype rule: one active allocation per driver/truck.
  bool get canAcceptNewRequest =>
      active == null && truck.available && eligibility.eligible;
}

class ManifestLine {
  const ManifestLine(this.package, this.batch);
  final Package package;
  final Batch batch;
}

class SensorView {
  const SensorView({
    required this.reading,
    required this.profile,
    required this.health,
  });

  final SensorReading reading;
  final StorageProfile profile;
  final SensorHealth health;
}

enum OrderDirection {
  /// Orders this organisation placed with a supplier.
  purchases,

  /// Orders customers placed with this organisation.
  sales,
}

enum ShipmentScope {
  /// Arriving at one of the viewer's facilities.
  incoming,

  /// Leaving one of the viewer's facilities.
  outgoing,

  /// Carrying the viewer's (manufacturer's) products anywhere.
  ownProducts,

  /// Driven by the viewer (driver).
  ownJourneys,

  /// Network-wide (regulator).
  all,
}

/// Supply-chain data access. Stage 1 uses [MockSupplyRepository]; later this
/// interface is implemented with FastAPI (Dio) + Firebase without UI changes.
///
/// Every method is scoped by [Viewer] the same way the backend will scope by
/// the authenticated user. Methods return Futures because the real
/// implementation is asynchronous.
abstract interface class SupplyRepository {
  Future<ReferenceData> referenceData();

  /// `GET /dashboard`
  Future<DashboardSummary> dashboard(Viewer viewer);

  /// `GET /alerts`
  Future<List<Alert>> alerts(Viewer viewer);

  /// `PATCH /alerts/{id}` – regulator only, validated transitions.
  Future<Alert> updateAlertStatus(
    Viewer viewer,
    String alertId,
    AlertStatus next,
  );

  /// `GET /audit` (scoped)
  Future<List<ActivityEvent>> activity(Viewer viewer);

  /// `GET /notifications`
  Future<List<AppNotification>> notifications(Viewer viewer);

  /// `PATCH /notifications/{id}`
  Future<void> markNotificationRead(Viewer viewer, String notificationId);
  Future<void> markAllNotificationsRead(Viewer viewer);

  /// `GET /batches`
  Future<List<Batch>> batches(Viewer viewer);

  /// `GET /batches/{id}` + `/history`. Null when absent or not visible.
  Future<BatchTrace?> batchTrace(Viewer viewer, String batchId);

  /// `GET /inventory` – derived from packages, FEFO ordered.
  Future<List<InventoryLine>> inventory(Viewer viewer);

  /// `GET /orders`
  Future<List<OrderView>> orders(Viewer viewer, OrderDirection direction);

  /// `GET /shipments`
  Future<List<ShipmentView>> shipments(Viewer viewer, ShipmentScope scope);

  /// `GET /transport-requests`
  Future<List<TransportRequest>> transportRequests(Viewer viewer);

  /// Driver's truck, active job, open requests and history.
  Future<DriverWork?> driverWork(Viewer viewer);

  /// `GET /documents`
  Future<List<DocumentRecord>> documents(Viewer viewer);

  /// `GET /telemetry` (simulated static readings in Stage 1)
  Future<List<SensorView>> sensors(Viewer viewer);

  /// `GET /dispensing` – non-personal summaries only.
  Future<List<DispensingRecord>> dispensing(Viewer viewer);

  /// `GET /heatmap` – regulator only.
  Future<List<StateActivity>> stateActivity(Viewer viewer);

  /// `GET /organizations`
  Future<List<Organization>> organizations(Viewer viewer);

  /// Restore the original seed data (Settings → Reset demo).
  Future<void> resetDemo();

  // ------------------------------------------------ Stage 2 operations
  // Request/response DTOs: models/operations.dart. Contracts and error
  // codes: docs/DATA_API_CONTRACTS.md §8.

  /// `GET /batches/eligibility` – demo-only policy result.
  Future<EligibilityReport> batchCreationEligibility(Viewer viewer);

  /// `POST /batches`
  Future<CreateBatchResponse> createBatch(
    Viewer viewer,
    CreateBatchRequest request,
  );

  /// `GET /shipments/dispatch-options`
  Future<DispatchOptions> dispatchOptions(Viewer viewer);

  /// `POST /shipments/dispatch`
  Future<DispatchResponse> dispatchToWarehouse(
    Viewer viewer,
    DispatchRequest request,
  );

  /// `GET /shipments/{id}/receipt` – null when absent or not visible.
  Future<ReceiptView?> receiptView(Viewer viewer, String shipmentId);

  /// `POST /shipments/{id}/scans`
  Future<ScanResult> recordScan(Viewer viewer, RecordScanRequest request);

  /// `DELETE /shipments/{id}/scans`
  Future<ScanSession> clearScans(Viewer viewer, String shipmentId);

  /// `POST /shipments/{id}/receipt`
  Future<ConfirmReceiptResponse> confirmReceipt(
    Viewer viewer,
    ConfirmReceiptRequest request,
  );

  /// `GET /suppliers` – linked warehouses and what they can supply.
  Future<List<SupplierOption>> supplierOptions(Viewer viewer);

  /// `GET /suppliers/{orgId}/quote?productId=&units=`
  Future<OrderQuote> quoteOrder(
    Viewer viewer, {
    required String sellerOrgId,
    required String productId,
    required int units,
  });

  /// `POST /orders`
  Future<CreatePurchaseResponse> createPurchaseRequest(
    Viewer viewer,
    CreatePurchaseRequest request,
  );

  /// `GET /orders/{id}` – null when absent or not visible.
  Future<OrderView?> order(Viewer viewer, String orderId);

  /// `GET /orders/{id}/reservation-plan` – FEFO recommendation.
  Future<ReservationPlan> reservationPlan(Viewer viewer, String orderId);

  /// `POST /orders/{id}/review`
  Future<ReviewOrderResponse> reviewOrder(
    Viewer viewer,
    ReviewOrderRequest request,
  );

  /// `GET /transport-requests` with allocations (+ driver eligibility).
  Future<List<TransportRequestView>> transportBoard(Viewer viewer);

  /// `GET /transport-requests/{id}`
  Future<TransportRequestView?> transportRequestDetail(
    Viewer viewer,
    String requestId,
  );

  /// `POST /transport-requests/{id}/accept`
  Future<AcceptTransportResponse> acceptTransportRequest(
    Viewer viewer,
    AcceptTransportRequest request,
  );

  /// `PATCH /drivers/me/availability`
  Future<Driver> setDriverAvailability(
    Viewer viewer,
    SetAvailabilityRequest request,
  );
}
