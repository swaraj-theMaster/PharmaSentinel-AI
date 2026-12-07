import '../core/demo_clock.dart';
import '../core/failures.dart';
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';
import 'supply_repository.dart';

/// [SupplyRepository] backed by the local FastAPI backend (Stage 3).
///
/// Every method maps 1:1 onto an endpoint of docs/DATA_API_CONTRACTS.md §3/§7.
/// The [Viewer] argument is NOT sent: the server derives the actor from the
/// Firebase ID token and its own profile. Methods that return `null` in the
/// mock return `null` here when the API answers 404.
class ApiSupplyRepository implements SupplyRepository {
  ApiSupplyRepository(this._api);

  final ApiClient _api;

  List<T> _list<T>(Object? data, T Function(Json) f) => [
    for (final x in data as List) f(x as Json),
  ];

  /// Server time keeps relative times and "today" checks in step with the
  /// clock that stamps every record.
  Future<Map<String, dynamic>> systemStatus() async {
    final s = await _api.get('/system/status', authenticated: false) as Json;
    DemoClock.syncToServer(parseTime(s['serverTime']));
    return s;
  }

  @override
  Future<ReferenceData> referenceData() async =>
      referenceDataFromJson(await _api.get('/reference-data') as Json);

  @override
  Future<DashboardSummary> dashboard(Viewer viewer) async =>
      dashboardFromJson(await _api.get('/dashboard') as Json);

  @override
  Future<List<Alert>> alerts(Viewer viewer) async =>
      _list(await _api.get('/alerts'), alertFromJson);

  @override
  Future<Alert> updateAlertStatus(
    Viewer viewer,
    String alertId,
    AlertStatus next,
  ) async => alertFromJson(
    await _api.patch('/alerts/$alertId', {'status': next.wire}) as Json,
  );

  @override
  Future<List<ActivityEvent>> activity(Viewer viewer) async =>
      _list(await _api.get('/audit'), activityFromJson);

  @override
  Future<List<AppNotification>> notifications(Viewer viewer) async =>
      _list(await _api.get('/notifications'), notificationFromJson);

  @override
  Future<void> markNotificationRead(Viewer viewer, String notificationId) =>
      _api.patch('/notifications/$notificationId');

  @override
  Future<void> markAllNotificationsRead(Viewer viewer) =>
      _api.post('/notifications/read-all');

  @override
  Future<List<Batch>> batches(Viewer viewer) async =>
      _list(await _api.get('/batches'), batchFromJson);

  @override
  Future<BatchTrace?> batchTrace(Viewer viewer, String batchId) async {
    final id = Uri.encodeComponent(batchId.trim().toUpperCase());
    final j = await _api.get('/batches/$id', nullOn404: true);
    return j == null ? null : batchTraceFromJson(j as Json);
  }

  @override
  Future<List<InventoryLine>> inventory(Viewer viewer) async =>
      _list(await _api.get('/inventory'), inventoryLineFromJson);

  @override
  Future<List<OrderView>> orders(
    Viewer viewer,
    OrderDirection direction,
  ) async => _list(
    await _api.get('/orders', query: {'direction': direction.name}),
    orderViewFromJson,
  );

  @override
  Future<List<ShipmentView>> shipments(
    Viewer viewer,
    ShipmentScope scope,
  ) async => _list(
    await _api.get('/shipments', query: {'scope': scope.name}),
    shipmentViewFromJson,
  );

  @override
  Future<List<TransportRequest>> transportRequests(Viewer viewer) async =>
      _list(
        await _api.get('/transport-requests', query: {'shape': 'records'}),
        transportRequestFromJson,
      );

  @override
  Future<DriverWork?> driverWork(Viewer viewer) async {
    final j = await _api.get('/drivers/me/work', nullOn404: true);
    return j == null ? null : driverWorkFromJson(j as Json);
  }

  @override
  Future<List<DocumentRecord>> documents(Viewer viewer) async =>
      _list(await _api.get('/documents'), documentFromJson);

  @override
  Future<List<SensorView>> sensors(Viewer viewer) async =>
      _list(await _api.get('/telemetry'), sensorViewFromJson);

  @override
  Future<List<DispensingRecord>> dispensing(Viewer viewer) async =>
      _list(await _api.get('/dispensing'), dispensingFromJson);

  @override
  Future<List<StateActivity>> stateActivity(Viewer viewer) async =>
      _list(await _api.get('/heatmap'), stateActivityFromJson);

  @override
  Future<List<Organization>> organizations(Viewer viewer) async =>
      _list(await _api.get('/organizations'), organizationFromJson);

  @override
  Future<void> resetDemo() async => throw const AppFailure(
    'not_supported',
    'In Emulator/API mode the shared database can only be reset by a developer on this '
        r'computer: run scripts\reset-demo-data.ps1.',
  );

  // ------------------------------------------------------------ Stage 2 operations

  @override
  Future<EligibilityReport> batchCreationEligibility(Viewer viewer) async =>
      eligibilityFromJson(await _api.get('/batches/eligibility') as Json);

  @override
  Future<CreateBatchResponse> createBatch(
    Viewer viewer,
    CreateBatchRequest request,
  ) async => createBatchResponseFromJson(
    await _api.post('/batches', request.toJson()) as Json,
  );

  @override
  Future<DispatchOptions> dispatchOptions(Viewer viewer) async =>
      dispatchOptionsFromJson(
        await _api.get('/shipments/dispatch-options') as Json,
      );

  @override
  Future<DispatchResponse> dispatchToWarehouse(
    Viewer viewer,
    DispatchRequest request,
  ) async => dispatchResponseFromJson(
    await _api.post('/shipments/dispatch', request.toJson()) as Json,
  );

  @override
  Future<ReceiptView?> receiptView(Viewer viewer, String shipmentId) async {
    final j = await _api.get('/shipments/$shipmentId/receipt', nullOn404: true);
    return j == null ? null : receiptViewFromJson(j as Json);
  }

  @override
  Future<ScanResult> recordScan(
    Viewer viewer,
    RecordScanRequest request,
  ) async => scanResultFromJson(
    await _api.post('/shipments/${request.shipmentId}/scans', request.toJson())
        as Json,
  );

  @override
  Future<ScanSession> clearScans(Viewer viewer, String shipmentId) async =>
      scanSessionFromJson(
        await _api.delete('/shipments/$shipmentId/scans') as Json,
      );

  @override
  Future<ConfirmReceiptResponse> confirmReceipt(
    Viewer viewer,
    ConfirmReceiptRequest request,
  ) async => confirmReceiptResponseFromJson(
    await _api.post(
      '/shipments/${request.shipmentId}/receipt',
      request.toJson(),
    ) as Json,
  );

  @override
  Future<List<SupplierOption>> supplierOptions(Viewer viewer) async =>
      _list(await _api.get('/suppliers'), supplierOptionFromJson);

  @override
  Future<OrderQuote> quoteOrder(
    Viewer viewer, {
    required String sellerOrgId,
    required String productId,
    required int units,
  }) async => orderQuoteFromJson(
    await _api.get(
      '/suppliers/$sellerOrgId/quote',
      query: {'productId': productId, 'units': units < 0 ? 0 : units},
    ) as Json,
  );

  @override
  Future<CreatePurchaseResponse> createPurchaseRequest(
    Viewer viewer,
    CreatePurchaseRequest request,
  ) async => CreatePurchaseResponse(
    order: orderFromJson(
      (await _api.post('/orders', request.toJson()) as Json)['order'] as Json,
    ),
  );

  @override
  Future<OrderView?> order(Viewer viewer, String orderId) async {
    final j = await _api.get('/orders/$orderId', nullOn404: true);
    return j == null ? null : orderViewFromJson(j as Json);
  }

  @override
  Future<ReservationPlan> reservationPlan(
    Viewer viewer,
    String orderId,
  ) async => reservationPlanFromJson(
    await _api.get('/orders/$orderId/reservation-plan') as Json,
  );

  @override
  Future<ReviewOrderResponse> reviewOrder(
    Viewer viewer,
    ReviewOrderRequest request,
  ) async => reviewOrderResponseFromJson(
    await _api.post('/orders/${request.orderId}/review', request.toJson())
        as Json,
  );

  @override
  Future<List<TransportRequestView>> transportBoard(Viewer viewer) async =>
      _list(
        await _api.get('/transport-requests'),
        transportRequestViewFromJson,
      );

  @override
  Future<TransportRequestView?> transportRequestDetail(
    Viewer viewer,
    String requestId,
  ) async {
    final j = await _api.get('/transport-requests/$requestId', nullOn404: true);
    return j == null ? null : transportRequestViewFromJson(j as Json);
  }

  @override
  Future<AcceptTransportResponse> acceptTransportRequest(
    Viewer viewer,
    AcceptTransportRequest request,
  ) async => acceptTransportResponseFromJson(
    await _api.post(
      '/transport-requests/${request.requestId}/accept',
      request.toJson(),
    ) as Json,
  );

  @override
  Future<Driver> setDriverAvailability(
    Viewer viewer,
    SetAvailabilityRequest request,
  ) async => driverFromJson(
    await _api.patch('/drivers/me/availability', request.toJson()) as Json,
  );
}
