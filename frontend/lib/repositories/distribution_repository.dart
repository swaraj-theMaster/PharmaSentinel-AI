import '../core/failures.dart';
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';

// Stage 7 – destination receipt (both driver legs), quality hold, synthetic patients and
// prescriptions, simulated identity confirmation, dispensing, carton traceability.
// Contract: docs/DATA_API_CONTRACTS.md §14. The server decides everything; Mock mode
// explains that these operations need Emulator/API mode (no silent fallback).

int _i(Object? v) => (v as num?)?.toInt() ?? 0;
List<Json> _jl(Object? v) => [
  for (final x in (v as List?) ?? const []) x as Json,
];

class DeliveryLine {
  const DeliveryLine({
    required this.package,
    required this.batch,
    required this.productName,
    required this.status,
    this.issue,
  });
  final Package package;
  final Batch batch;
  final String? productName;

  /// expected / scanned / received
  final String status;
  final String? issue;
}

class DeliveryView {
  DeliveryView(this.raw)
    : shipment = shipmentFromJson(raw['shipment'] as Json),
      source = facilityFromJson(raw['source'] as Json),
      destination = facilityFromJson(raw['destination'] as Json),
      journey = raw['journey'] == null
          ? null
          : journeyFromJson(raw['journey'] as Json),
      driver = raw['driver'] == null
          ? null
          : driverFromJson(raw['driver'] as Json),
      truck = raw['truck'] == null ? null : truckFromJson(raw['truck'] as Json),
      manifest = [
        for (final m in _jl(raw['manifest']))
          DeliveryLine(
            package: packageFromJson(m['package'] as Json),
            batch: batchFromJson(m['batch'] as Json),
            productName: m['productName'] as String?,
            status: m['status'] as String,
            issue: m['issue'] as String?,
          ),
      ],
      attempts = [for (final a in _jl(raw['attempts'])) scanAttemptFromJson(a)],
      alerts = [for (final a in _jl(raw['alerts'])) alertFromJson(a)];

  final Json raw;
  final Shipment shipment;
  final Facility source;
  final Facility destination;
  final Journey? journey;
  final Driver? driver;
  final Truck? truck;
  final List<DeliveryLine> manifest;
  final List<ScanAttempt> attempts;
  final List<Alert> alerts;

  String? get orderId => raw['orderId'] as String?;
  String? get allocationId => (raw['allocation'] as Json?)?['id'] as String?;
  DateTime? get arrivedAt => parseTimeOrNull(raw['arrivedAt']);
  int get expectedCartons => _i(raw['expectedCartons']);
  int get expectedUnits => _i(raw['expectedUnits']);
  int get receivedCount => _i(raw['receivedCount']);
  int get scannedCount => _i(raw['scannedCount']);
  int get remainingCount => _i(raw['remainingCount']);
  int get rejectedCount => _i(raw['rejectedCount']);
  List<Json> get discrepancies => _jl(raw['discrepancies']);
  List<Json> get journeyEvents => _jl(raw['journeyEvents']);
  bool get qualityHoldExpected => raw['qualityHoldExpected'] as bool? ?? false;
  String? get qualityNote => raw['qualityNote'] as String?;
  String get receiptStatus => raw['receiptStatus'] as String? ?? 'not_started';
  bool get canReceive => raw['canReceive'] as bool? ?? false;
  String? get notReceivableReason => raw['notReceivableReason'] as String?;
}

class ConfirmDeliveryResult {
  const ConfirmDeliveryResult(this.raw);
  final Json raw;
  List<String> get received => [
    for (final x in (raw['receivedPackageIds'] as List? ?? const []))
      x as String,
  ];
  List<String> get missing => [
    for (final x in (raw['missingPackageIds'] as List? ?? const []))
      x as String,
  ];
  List<String> get held => [
    for (final x in (raw['heldPackageIds'] as List? ?? const [])) x as String,
  ];
  int get creditedUnits => _i(raw['creditedUnits']);
  int get availableUnits => _i(raw['availableUnits']);
  bool get journeyCompleted => raw['journeyCompleted'] as bool? ?? false;
  bool get truckReleased => raw['truckReleased'] as bool? ?? false;
  String? get orderStatus => raw['orderStatus'] as String?;
}

class PatientRecord {
  const PatientRecord(this.raw);
  final Json raw;
  String get id => raw['id'] as String;
  String get displayName => raw['displayName'] as String;
  String get status => raw['status'] as String? ?? 'active';
  String? get patientRef => raw['patientRef'] as String?;
  List<String> get referralIds => [
    for (final x in (raw['referralIds'] as List? ?? const [])) x as String,
  ];
}

class PrescriptionRecord {
  const PrescriptionRecord(this.raw);
  final Json raw;
  String get id => raw['id'] as String;
  String get patientId => raw['patientId'] as String;
  String? get referralId => raw['referralId'] as String?;
  String get productId => raw['productId'] as String;
  String? get productName => raw['productName'] as String?;
  int get authorizedUnits => _i(raw['authorizedUnits']);
  int get dispensedUnits => _i(raw['dispensedUnits']);
  int get remainingUnits => _i(raw['remainingUnits']);
  DateTime? get validUntil => parseTimeOrNull(raw['validUntil']);
  String get status => raw['status'] as String? ?? 'active';

  /// valid / expired / exhausted / revoked …
  String get eligibility => raw['eligibility'] as String? ?? status;
  String? get dosageText => raw['dosageText'] as String?;
  String? get caseLabel => raw['caseLabel'] as String?;
}

class PatientDetail {
  PatientDetail(Json j)
    : patient = PatientRecord(j['patient'] as Json),
      referrals = _jl(j['referrals']),
      prescriptions = [
        for (final r in _jl(j['prescriptions'])) PrescriptionRecord(r),
      ],
      dispensing = _jl(j['dispensing']),
      note = j['note'] as String? ?? '';
  final PatientRecord patient;
  final List<Json> referrals;
  final List<PrescriptionRecord> prescriptions;
  final List<Json> dispensing;
  final String note;
}

class StockCarton {
  StockCarton(Json j)
    : package = packageFromJson(j['package'] as Json),
      batch = batchFromJson(j['batch'] as Json),
      opened = j['opened'] as bool? ?? false,
      recommended = j['recommended'] as bool? ?? false,
      reason = j['reason'] as String?;
  final Package package;
  final Batch batch;
  final bool opened;
  final bool recommended;
  final String? reason;
}

class StockOptions {
  StockOptions(Json j)
    : cartons = [for (final c in _jl(j['cartons'])) StockCarton(c)],
      excluded = [for (final c in _jl(j['excluded'])) StockCarton(c)],
      availableUnits = _i(j['availableUnits']),
      policy = j['policy'] as String? ?? '';
  final List<StockCarton> cartons;
  final List<StockCarton> excluded;
  final int availableUnits;
  final String policy;
}

class DispenseRequestData {
  const DispenseRequestData({
    required this.patientId,
    required this.referralId,
    required this.prescriptionId,
    required this.packageId,
    required this.units,
    this.identityConfirmationId,
  });
  final String patientId;
  final String referralId;
  final String prescriptionId;
  final String packageId;
  final int units;
  final String? identityConfirmationId;

  Json toJson(String crid) => {
    'patientId': patientId,
    'referralId': referralId,
    'prescriptionId': prescriptionId,
    'identityConfirmationId': identityConfirmationId,
    'packageId': packageId,
    'units': units,
    'clientRequestId': crid,
  };
}

class CartonItem {
  CartonItem(this.raw)
    : package = packageFromJson(raw['package'] as Json),
      batch = batchFromJson(raw['batch'] as Json),
      product = raw['product'] == null
          ? null
          : productFromJson(raw['product'] as Json);
  final Json raw;
  final Package package;
  final Batch batch;
  final Product? product;
  bool get opened => raw['opened'] as bool? ?? false;
  bool get expired => raw['expired'] as bool? ?? false;
  bool get allocated => raw['allocated'] as bool? ?? false;
  String? get shipmentId => raw['shipmentId'] as String?;
  String? get holdReason => (raw['package'] as Json)['holdReason'] as String?;
  String? get facilityName => (raw['facility'] as Json?)?['name'] as String?;
}

class CartonInventory {
  CartonInventory(Json j)
    : cartons = [for (final c in _jl(j['cartons'])) CartonItem(c)],
      incoming = [for (final c in _jl(j['incoming'])) CartonItem(c)];
  final List<CartonItem> cartons;
  final List<CartonItem> incoming;
}

abstract interface class DistributionRepository {
  bool get supported;
  Future<DeliveryView?> delivery(String shipmentId);
  Future<(ScanAttempt, DeliveryView)> scan(String shipmentId, String code);
  Future<DeliveryView> restart(String shipmentId);
  Future<void> reportProblem(
    String shipmentId,
    String kind,
    String note,
    List<String> packageIds,
    String crid,
  );
  Future<ConfirmDeliveryResult> confirm(
    String shipmentId,
    String crid, {
    bool acceptPartial = false,
    String? note,
  });
  Future<List<Json>> qualityHolds();
  Future<void> decideHold(
    String packageId,
    String decision,
    String remarks,
    String crid,
  );
  Future<List<PatientRecord>> patients({String? query});
  Future<(PatientRecord, String)> createPatient(
    String displayName,
    String crid, {
    String? referralIssuer,
  });
  Future<PatientDetail> patient(String id);
  Future<void> updatePatient(
    String id,
    String crid, {
    String? displayName,
    String? status,
  });
  Future<(EligibilityReport, PrescriptionRecord?)> checkPrescription({
    required String prescriptionId,
    required String patientId,
    String? referralId,
    String? productId,
    int? units,
  });
  Future<Json> confirmIdentity(
    String patientId,
    String referralId,
    String prescriptionId,
    String crid,
  );
  Future<StockOptions> stock(String productId);
  Future<Json> preview(DispenseRequestData d);
  Future<Json> dispense(DispenseRequestData d, String crid);
  Future<List<Json>> dispensingHistory();
  Future<CartonInventory> cartonInventory();
  Future<Json?> trace(String packageId);
}

const _requiresApi = AppFailure(
  'requires_api_mode',
  'Delivery receipt, patients and dispensing work only with the local server. Start the app with '
      r'scripts\start-all.ps1 (Emulator/API mode).',
);

class MockDistributionRepository implements DistributionRepository {
  const MockDistributionRepository();
  @override
  bool get supported => false;
  Never _no() => throw _requiresApi;
  @override
  Future<DeliveryView?> delivery(String shipmentId) async => _no();
  @override
  Future<(ScanAttempt, DeliveryView)> scan(
    String shipmentId,
    String code,
  ) async => _no();
  @override
  Future<DeliveryView> restart(String shipmentId) async => _no();
  @override
  Future<void> reportProblem(
    String s,
    String k,
    String n,
    List<String> p,
    String c,
  ) async => _no();
  @override
  Future<ConfirmDeliveryResult> confirm(
    String s,
    String c, {
    bool acceptPartial = false,
    String? note,
  }) async => _no();
  @override
  Future<List<Json>> qualityHolds() async => _no();
  @override
  Future<void> decideHold(String p, String d, String r, String c) async =>
      _no();
  @override
  Future<List<PatientRecord>> patients({String? query}) async => _no();
  @override
  Future<(PatientRecord, String)> createPatient(
    String n,
    String c, {
    String? referralIssuer,
  }) async => _no();
  @override
  Future<PatientDetail> patient(String id) async => _no();
  @override
  Future<void> updatePatient(
    String id,
    String crid, {
    String? displayName,
    String? status,
  }) async => _no();
  @override
  Future<(EligibilityReport, PrescriptionRecord?)> checkPrescription({
    required String prescriptionId,
    required String patientId,
    String? referralId,
    String? productId,
    int? units,
  }) async => _no();
  @override
  Future<Json> confirmIdentity(String p, String r, String x, String c) async =>
      _no();
  @override
  Future<StockOptions> stock(String productId) async => _no();
  @override
  Future<Json> preview(DispenseRequestData d) async => _no();
  @override
  Future<Json> dispense(DispenseRequestData d, String crid) async => _no();
  @override
  Future<List<Json>> dispensingHistory() async => _no();
  @override
  Future<CartonInventory> cartonInventory() async => _no();
  @override
  Future<Json?> trace(String packageId) async => _no();
}

class ApiDistributionRepository implements DistributionRepository {
  ApiDistributionRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _id(String s) => Uri.encodeComponent(s.trim().toUpperCase());

  @override
  Future<DeliveryView?> delivery(String shipmentId) async {
    final j = await _api.get('/deliveries/${_id(shipmentId)}', nullOn404: true);
    return j == null ? null : DeliveryView(j as Json);
  }

  @override
  Future<(ScanAttempt, DeliveryView)> scan(
    String shipmentId,
    String code,
  ) async {
    final j = await _api.post('/deliveries/${_id(shipmentId)}/scans', {
      'code': code,
    }) as Json;
    return (
      scanAttemptFromJson(j['attempt'] as Json),
      DeliveryView(j['delivery'] as Json),
    );
  }

  @override
  Future<DeliveryView> restart(String shipmentId) async => DeliveryView(
    await _api.delete('/deliveries/${_id(shipmentId)}/scans') as Json,
  );

  @override
  Future<void> reportProblem(
    String shipmentId,
    String kind,
    String note,
    List<String> packageIds,
    String crid,
  ) => _api.post('/deliveries/${_id(shipmentId)}/discrepancies', {
    'kind': kind,
    'note': note,
    'packageIds': packageIds,
    'clientRequestId': crid,
  });

  @override
  Future<ConfirmDeliveryResult> confirm(
    String shipmentId,
    String crid, {
    bool acceptPartial = false,
    String? note,
  }) async => ConfirmDeliveryResult(
    await _api.post('/deliveries/${_id(shipmentId)}/confirm', {
      'acceptPartial': acceptPartial,
      'note': note,
      'clientRequestId': crid,
    }) as Json,
  );

  @override
  Future<List<Json>> qualityHolds() async =>
      _jl(await _api.get('/quality-holds'));

  @override
  Future<void> decideHold(
    String packageId,
    String decision,
    String remarks,
    String crid,
  ) => _api.post('/quality-holds/${_id(packageId)}/decision', {
    'decision': decision,
    'remarks': remarks,
    'confirm': true,
    'clientRequestId': crid,
  });

  @override
  Future<List<PatientRecord>> patients({String? query}) async => [
    for (final p in _jl(
      await _api.get(
        '/patients',
        query: {if (query != null && query.isNotEmpty) 'q': query},
      ),
    ))
      PatientRecord(p),
  ];

  @override
  Future<(PatientRecord, String)> createPatient(
    String displayName,
    String crid, {
    String? referralIssuer,
  }) async {
    final j = await _api.post('/patients', {
      'displayName': displayName,
      'referralIssuer': referralIssuer,
      'clientRequestId': crid,
    }) as Json;
    return (PatientRecord(j['patient'] as Json), j['referralId'] as String);
  }

  @override
  Future<PatientDetail> patient(String id) async =>
      PatientDetail(await _api.get('/patients/${_id(id)}') as Json);

  @override
  Future<void> updatePatient(
    String id,
    String crid, {
    String? displayName,
    String? status,
  }) => _api.patch('/patients/${_id(id)}', {
    'displayName': displayName,
    'status': status,
    'clientRequestId': crid,
  });

  @override
  Future<(EligibilityReport, PrescriptionRecord?)> checkPrescription({
    required String prescriptionId,
    required String patientId,
    String? referralId,
    String? productId,
    int? units,
  }) async {
    final j = await _api.post('/prescriptions/check', {
      'prescriptionId': prescriptionId.trim().toUpperCase(),
      'patientId': patientId,
      'referralId': referralId,
      'productId': productId,
      'units': units,
    }) as Json;
    return (
      eligibilityFromJson(j),
      j['prescription'] == null
          ? null
          : PrescriptionRecord(j['prescription'] as Json),
    );
  }

  @override
  Future<Json> confirmIdentity(
    String patientId,
    String referralId,
    String prescriptionId,
    String crid,
  ) async => await _api.post('/identity-confirmations', {
    'patientId': patientId,
    'referralId': referralId,
    'prescriptionId': prescriptionId,
    'clientRequestId': crid,
  }) as Json;

  @override
  Future<StockOptions> stock(String productId) async => StockOptions(
    await _api.get('/dispensing/stock', query: {'productId': productId})
        as Json,
  );

  @override
  Future<Json> preview(DispenseRequestData d) async =>
      await _api.post('/dispensing/preview', d.toJson('preview')) as Json;

  @override
  Future<Json> dispense(DispenseRequestData d, String crid) async =>
      await _api.post('/dispensing', d.toJson(crid)) as Json;

  @override
  Future<List<Json>> dispensingHistory() async =>
      _jl(await _api.get('/dispensing'));

  @override
  Future<CartonInventory> cartonInventory() async =>
      CartonInventory(await _api.get('/inventory/cartons') as Json);

  @override
  Future<Json?> trace(String packageId) async =>
      await _api.get('/packages/${_id(packageId)}/trace', nullOn404: true)
          as Json?;
}
