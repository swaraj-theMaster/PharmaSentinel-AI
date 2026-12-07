import '../core/failures.dart';
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';

// Stage 5 – driver pickup. Contract: docs/DATA_API_CONTRACTS.md §12.

class PickupLine {
  const PickupLine({
    required this.package,
    required this.batch,
    required this.productName,
    required this.scanned,
    this.issue,
  });
  final Package package;
  final Batch batch;
  final String? productName;
  final bool scanned;

  /// Why the carton cannot be collected now (null = fine).
  final String? issue;
}

class PickupProductLine {
  const PickupProductLine({
    required this.product,
    required this.cartons,
    required this.units,
  });
  final Product product;
  final int cartons;
  final int units;
}

class PickupDiscrepancy {
  const PickupDiscrepancy({
    required this.number,
    required this.kind,
    required this.label,
    required this.note,
    required this.packageIds,
    required this.at,
  });
  final int number;
  final String kind;
  final String label;
  final String note;
  final List<String> packageIds;
  final DateTime at;
}

enum PickupStatus { notStarted, inProgress, pickedUp }

class PickupView {
  const PickupView({
    required this.shipment,
    required this.allocation,
    required this.request,
    required this.driver,
    required this.truck,
    required this.source,
    required this.destination,
    required this.products,
    required this.storageRequirements,
    required this.requiresColdChain,
    required this.manifest,
    required this.totalCartons,
    required this.totalUnits,
    required this.scannedCount,
    required this.remainingCount,
    required this.rejectedCount,
    required this.attempts,
    required this.discrepancies,
    required this.status,
    required this.canScan,
    required this.canConfirm,
    required this.confirmBlockers,
    this.pickedUpAt,
    this.expectedAt,
    this.journey,
  });
  final Shipment shipment;
  final Allocation? allocation;
  final TransportRequest? request;
  final Driver? driver;
  final Truck? truck;
  final Facility source;
  final Facility destination;
  final List<PickupProductLine> products;
  final List<String> storageRequirements;
  final bool requiresColdChain;
  final List<PickupLine> manifest;
  final int totalCartons;
  final int totalUnits;
  final int scannedCount;
  final int remainingCount;
  final int rejectedCount;
  final List<ScanAttempt> attempts;
  final List<PickupDiscrepancy> discrepancies;
  final PickupStatus status;
  final bool canScan;
  final bool canConfirm;
  final List<String> confirmBlockers;
  final DateTime? pickedUpAt;
  final DateTime? expectedAt;
  final Journey? journey;
}

class ConfirmPickupResult {
  const ConfirmPickupResult({
    required this.shipment,
    required this.journey,
    required this.transferredUnits,
    required this.transferredPackageIds,
  });
  final Shipment shipment;
  final Journey journey;
  final int transferredUnits;
  final List<String> transferredPackageIds;
}

/// What the driver says is wrong at pickup.
enum DiscrepancyKind {
  missing('missing', 'A carton is missing'),
  damaged('damaged', 'A carton is damaged'),
  mismatched('mismatched', 'Label does not match the carton'),
  unavailable('unavailable', 'Carton not available'),
  other('other', 'Something else');

  const DiscrepancyKind(this.wire, this.label);
  final String wire;
  final String label;
}

abstract interface class PickupRepository {
  bool get supported;
  Future<PickupView?> pickup(String shipmentId);
  Future<(ScanAttempt, PickupView)> scan(String shipmentId, String code);
  Future<PickupView> restart(String shipmentId);
  Future<void> reportDiscrepancy(
    String shipmentId,
    DiscrepancyKind kind,
    String note,
    List<String> packageIds,
    String clientRequestId,
  );
  Future<ConfirmPickupResult> confirm(
    String shipmentId,
    String clientRequestId,
  );
}

const _requiresApi = AppFailure(
  'requires_api_mode',
  'Pickup scanning needs Emulator/API mode: every scan is checked by the local '
      r'server and saved in the Firestore emulator. Start the app with scripts\start-all.ps1. '
      'Mock mode only shows the manifest.',
);

/// Mock mode: honest "needs API mode" answers (no business rules are copied
/// into the browser, so the server stays the only authority).
class MockPickupRepository implements PickupRepository {
  const MockPickupRepository();
  @override
  bool get supported => false;
  Never _no() => throw _requiresApi;
  @override
  Future<PickupView?> pickup(String shipmentId) async => _no();
  @override
  Future<(ScanAttempt, PickupView)> scan(
    String shipmentId,
    String code,
  ) async => _no();
  @override
  Future<PickupView> restart(String shipmentId) async => _no();
  @override
  Future<void> reportDiscrepancy(
    String shipmentId,
    DiscrepancyKind kind,
    String note,
    List<String> packageIds,
    String clientRequestId,
  ) async => _no();
  @override
  Future<ConfirmPickupResult> confirm(
    String shipmentId,
    String clientRequestId,
  ) async => _no();
}

class ApiPickupRepository implements PickupRepository {
  ApiPickupRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _id(String s) => Uri.encodeComponent(s.trim().toUpperCase());

  @override
  Future<PickupView?> pickup(String shipmentId) async {
    final j = await _api.get('/pickups/${_id(shipmentId)}', nullOn404: true);
    return j == null ? null : pickupViewFromJson(j as Json);
  }

  @override
  Future<(ScanAttempt, PickupView)> scan(String shipmentId, String code) async {
    final j = await _api.post('/pickups/${_id(shipmentId)}/scans', {
      'code': code,
    }) as Json;
    return (
      scanAttemptFromJson(j['attempt'] as Json),
      pickupViewFromJson(j['pickup'] as Json),
    );
  }

  @override
  Future<PickupView> restart(String shipmentId) async => pickupViewFromJson(
    await _api.delete('/pickups/${_id(shipmentId)}/scans') as Json,
  );

  @override
  Future<void> reportDiscrepancy(
    String shipmentId,
    DiscrepancyKind kind,
    String note,
    List<String> packageIds,
    String clientRequestId,
  ) => _api.post('/pickups/${_id(shipmentId)}/discrepancies', {
    'kind': kind.wire,
    'note': note,
    'packageIds': packageIds,
    'clientRequestId': clientRequestId,
  });

  @override
  Future<ConfirmPickupResult> confirm(
    String shipmentId,
    String clientRequestId,
  ) async {
    final j = await _api.post('/pickups/${_id(shipmentId)}/confirm', {
      'clientRequestId': clientRequestId,
    }) as Json;
    return ConfirmPickupResult(
      shipment: shipmentFromJson(j['shipment'] as Json),
      journey: journeyFromJson(j['journey'] as Json),
      transferredUnits: (j['transferredUnits'] as num).toInt(),
      transferredPackageIds: [
        for (final p in j['transferredPackageIds'] as List) p as String,
      ],
    );
  }
}

PickupView pickupViewFromJson(Json j) => PickupView(
  shipment: shipmentFromJson(j['shipment'] as Json),
  allocation: j['allocation'] == null
      ? null
      : allocationFromJson(j['allocation'] as Json),
  request: j['request'] == null
      ? null
      : transportRequestFromJson(j['request'] as Json),
  driver: j['driver'] == null ? null : driverFromJson(j['driver'] as Json),
  truck: j['truck'] == null ? null : truckFromJson(j['truck'] as Json),
  source: facilityFromJson(j['source'] as Json),
  destination: facilityFromJson(j['destination'] as Json),
  products: [
    for (final p in j['products'] as List)
      PickupProductLine(
        product: productFromJson((p as Json)['product'] as Json),
        cartons: (p['cartons'] as num).toInt(),
        units: (p['units'] as num).toInt(),
      ),
  ],
  storageRequirements: [
    for (final s in j['storageRequirements'] as List) s as String,
  ],
  requiresColdChain: j['requiresColdChain'] as bool? ?? false,
  manifest: [
    for (final l in j['manifest'] as List)
      PickupLine(
        package: packageFromJson((l as Json)['package'] as Json),
        batch: batchFromJson(l['batch'] as Json),
        productName: l['productName'] as String?,
        scanned: l['scanned'] as bool,
        issue: l['issue'] as String?,
      ),
  ],
  totalCartons: (j['totalCartons'] as num).toInt(),
  totalUnits: (j['totalUnits'] as num).toInt(),
  scannedCount: (j['scannedCount'] as num).toInt(),
  remainingCount: (j['remainingCount'] as num).toInt(),
  rejectedCount: (j['rejectedCount'] as num).toInt(),
  attempts: [
    for (final a in j['attempts'] as List) scanAttemptFromJson(a as Json),
  ],
  discrepancies: [
    for (final d in (j['discrepancies'] as List?) ?? const [])
      PickupDiscrepancy(
        number: ((d as Json)['number'] as num).toInt(),
        kind: d['kind'] as String,
        label: d['label'] as String,
        note: d['note'] as String,
        packageIds: [
          for (final p in (d['packageIds'] as List?) ?? const []) p as String,
        ],
        at: parseTime(d['at']),
      ),
  ],
  status: switch (j['pickupStatus']) {
    'picked_up' => PickupStatus.pickedUp,
    'in_progress' => PickupStatus.inProgress,
    _ => PickupStatus.notStarted,
  },
  canScan: j['canScan'] as bool? ?? false,
  canConfirm: j['canConfirm'] as bool? ?? false,
  confirmBlockers: [
    for (final b in (j['confirmBlockers'] as List?) ?? const []) b as String,
  ],
  pickedUpAt: parseTimeOrNull(j['pickedUpAt']),
  expectedAt: parseTimeOrNull(j['expectedAt']),
  journey: j['journey'] == null ? null : journeyFromJson(j['journey'] as Json),
);
