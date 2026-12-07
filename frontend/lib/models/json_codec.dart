// JSON (de)serialisation for every model and DTO (Stage 3).
//
// Wire format = docs/DATA_API_CONTRACTS.md: camelCase keys, snake_case enum
// `wire` values, ISO-8601 UTC timestamps. Used by ApiSupplyRepository (API
// mode) and by the seed golden test that proves the Python seed generator
// reproduces the Dart seed exactly. Unknown keys are ignored, so additive
// API fields never break the app.

import '../repositories/supply_repository.dart';
import 'models.dart';

typedef Json = Map<String, dynamic>;

// ----------------------------------------------------------------- helpers

String _iso(DateTime d) => d.toUtc().toIso8601String();
String? _isoOrNull(DateTime? d) => d == null ? null : _iso(d);

DateTime parseTime(Object? v) => DateTime.parse(v as String).toUtc();
DateTime? parseTimeOrNull(Object? v) => v == null ? null : parseTime(v);

T byWire<T extends Enum>(List<T> values, String Function(T) wire, Object? v) {
  for (final x in values) {
    if (wire(x) == v) return x;
  }
  throw FormatException('Unknown ${T.toString()} value "$v"');
}

T byName<T extends Enum>(List<T> values, Object? v) {
  for (final x in values) {
    if (x.name == v) return x;
  }
  throw FormatException('Unknown ${T.toString()} value "$v"');
}

List<String> _strings(Object? v) => [
  for (final x in (v as List? ?? const [])) x as String,
];
List<int> _ints(Object? v) => [
  for (final x in (v as List? ?? const [])) (x as num).toInt(),
];
int _int(Object? v) => (v as num).toInt();
int? _intOrNull(Object? v) => v == null ? null : (v as num).toInt();
double _double(Object? v) => (v as num).toDouble();
List<T> _list<T>(Object? v, T Function(Json) f) => [
  for (final x in (v as List? ?? const [])) f(x as Json),
];
T? _opt<T>(Object? v, T Function(Json) f) => v == null ? null : f(v as Json);

// ----------------------------------------------------------------- identity

AppUser appUserFromJson(Json j) => AppUser(
  uid: j['uid'] as String,
  role: byWire(UserRole.values, (r) => r.wire, j['role']),
  displayName: j['displayName'] as String,
  email: j['email'] as String,
  status: byWire(AccountStatus.values, (s) => s.wire, j['status']),
  organizationId: j['organizationId'] as String?,
  driverId: j['driverId'] as String?,
  phone: j['phone'] as String?,
  isDemoAccount: j['isDemoAccount'] as bool? ?? false,
);

Json appUserToJson(AppUser u) => {
  'uid': u.uid,
  'role': u.role.wire,
  'displayName': u.displayName,
  'email': u.email,
  'status': u.status.wire,
  'organizationId': u.organizationId,
  'driverId': u.driverId,
  'phone': u.phone,
  'isDemoAccount': u.isDemoAccount,
};

Organization organizationFromJson(Json j) => Organization(
  id: j['id'] as String,
  name: j['name'] as String,
  type: byWire(UserRole.values, (r) => r.wire, j['type']),
  registrationRef: j['registrationRef'] as String,
  stateCode: j['stateCode'] as String,
  city: j['city'] as String,
  status: byWire(AccountStatus.values, (s) => s.wire, j['status']),
);

Json organizationToJson(Organization o) => {
  'id': o.id,
  'name': o.name,
  'type': o.type.wire,
  'registrationRef': o.registrationRef,
  'stateCode': o.stateCode,
  'city': o.city,
  'status': o.status.wire,
};

Facility facilityFromJson(Json j) => Facility(
  id: j['id'] as String,
  organizationId: j['organizationId'] as String,
  name: j['name'] as String,
  stateCode: j['stateCode'] as String,
  city: j['city'] as String,
  capacityCartons: _int(j['capacityCartons']),
);

Json facilityToJson(Facility f) => {
  'id': f.id,
  'organizationId': f.organizationId,
  'name': f.name,
  'stateCode': f.stateCode,
  'city': f.city,
  'capacityCartons': f.capacityCartons,
};

Driver driverFromJson(Json j) => Driver(
  id: j['id'] as String,
  userId: j['userId'] as String?,
  displayName: j['displayName'] as String,
  demoLicenseRef: j['demoLicenseRef'] as String,
  verificationStatus: byWire(
    DocumentStatus.values,
    (s) => s.wire,
    j['verificationStatus'],
  ),
  available: j['available'] as bool,
  truckId: j['truckId'] as String?,
);

Json driverToJson(Driver d) => {
  'id': d.id,
  'userId': d.userId,
  'displayName': d.displayName,
  'demoLicenseRef': d.demoLicenseRef,
  'verificationStatus': d.verificationStatus.wire,
  'available': d.available,
  'truckId': d.truckId,
};

Truck truckFromJson(Json j) => Truck(
  id: j['id'] as String,
  driverId: j['driverId'] as String,
  registrationNo: j['registrationNo'] as String,
  vehicleType: j['vehicleType'] as String,
  capacityCartons: _int(j['capacityCartons']),
  available: j['available'] as bool,
  activeShipmentId: j['activeShipmentId'] as String?,
  refrigerated: j['refrigerated'] as bool? ?? false,
);

Json truckToJson(Truck t) => {
  'id': t.id,
  'driverId': t.driverId,
  'registrationNo': t.registrationNo,
  'vehicleType': t.vehicleType,
  'capacityCartons': t.capacityCartons,
  'available': t.available,
  'activeShipmentId': t.activeShipmentId,
  'refrigerated': t.refrigerated,
};

// ----------------------------------------------------------------- stock

StorageProfile storageProfileFromJson(Json j) => StorageProfile(
  id: j['id'] as String,
  label: j['label'] as String,
  minTempC: _double(j['minTempC']),
  maxTempC: _double(j['maxTempC']),
  minHumidityPct: _double(j['minHumidityPct']),
  maxHumidityPct: _double(j['maxHumidityPct']),
);

Json storageProfileToJson(StorageProfile s) => {
  'id': s.id,
  'label': s.label,
  'minTempC': s.minTempC,
  'maxTempC': s.maxTempC,
  'minHumidityPct': s.minHumidityPct,
  'maxHumidityPct': s.maxHumidityPct,
};

Product productFromJson(Json j) => Product(
  id: j['id'] as String,
  manufacturerId: j['manufacturerId'] as String,
  name: j['name'] as String,
  category: j['category'] as String,
  strength: j['strength'] as String,
  form: j['form'] as String,
  shelfLifeDays: _int(j['shelfLifeDays']),
  prescriptionRequired: j['prescriptionRequired'] as bool,
  storageProfileId: j['storageProfileId'] as String,
);

Json productToJson(Product p) => {
  'id': p.id,
  'manufacturerId': p.manufacturerId,
  'name': p.name,
  'category': p.category,
  'strength': p.strength,
  'form': p.form,
  'shelfLifeDays': p.shelfLifeDays,
  'prescriptionRequired': p.prescriptionRequired,
  'storageProfileId': p.storageProfileId,
};

Batch batchFromJson(Json j) => Batch(
  id: j['id'] as String,
  productId: j['productId'] as String,
  manufacturerId: j['manufacturerId'] as String,
  batchNumber: j['batchNumber'] as String,
  manufacturedAt: parseTime(j['manufacturedAt']),
  expiresAt: parseTime(j['expiresAt']),
  totalUnits: _int(j['totalUnits']),
  cartonCount: _int(j['cartonCount']),
  status: byWire(BatchStatus.values, (s) => s.wire, j['status']),
  plannedWarehouseFacilityId: j['plannedWarehouseFacilityId'] as String?,
  ledgerStatus: byWire(
    LedgerStatus.values,
    (s) => s.wire,
    j['ledgerStatus'] ?? 'not_integrated',
  ),
  ledgerTxRef: j['ledgerTxRef'] as String?,
  createdAt: parseTimeOrNull(j['createdAt']),
  createdBy: j['createdBy'] as String?,
);

Json batchJson(Batch b) => {
  ...batchToJson(b),
  'plannedWarehouseFacilityId': b.plannedWarehouseFacilityId,
};

Package packageFromJson(Json j) => Package(
  id: j['id'] as String,
  batchId: j['batchId'] as String,
  qrId: j['qrId'] as String,
  initialUnits: _int(j['initialUnits']),
  remainingUnits: _int(j['remainingUnits']),
  ownerOrgId: j['ownerOrgId'] as String,
  custodianType: byName(CustodianType.values, j['custodianType']),
  custodianId: j['custodianId'] as String,
  state: byWire(PackageState.values, (s) => s.wire, j['state']),
);

InventoryLine inventoryLineFromJson(Json j) => InventoryLine(
  facilityId: j['facilityId'] as String,
  batch: batchFromJson(j['batch'] as Json),
  product: productFromJson(j['product'] as Json),
  availableUnits: _int(j['availableUnits']),
  reservedUnits: _int(j['reservedUnits']),
  heldUnits: _int(j['heldUnits']),
  expiredUnits: _int(j['expiredUnits']),
  cartons: _int(j['cartons']),
);

// ----------------------------------------------------------------- logistics

OrderItem orderItemFromJson(Json j) => OrderItem(
  productId: j['productId'] as String,
  requestedUnits: _int(j['requestedUnits']),
  approvedUnits: _int(j['approvedUnits']),
  receivedUnits: _int(j['receivedUnits']),
);

Order orderFromJson(Json j) => Order(
  id: j['id'] as String,
  buyerOrgId: j['buyerOrgId'] as String,
  sellerOrgId: j['sellerOrgId'] as String,
  destinationFacilityId: j['destinationFacilityId'] as String,
  status: byWire(OrderStatus.values, (s) => s.wire, j['status']),
  requestedAt: parseTime(j['requestedAt']),
  acceptedAt: parseTimeOrNull(j['acceptedAt']),
  requestedBy: j['requestedBy'] as String,
  items: _list(j['items'], orderItemFromJson),
  decidedBy: j['decidedBy'] as String?,
  decisionNote: j['decisionNote'] as String?,
  reservationId: j['reservationId'] as String?,
);

TransportRequest transportRequestFromJson(Json j) => TransportRequest(
  id: j['id'] as String,
  orderId: j['orderId'] as String,
  sourceFacilityId: j['sourceFacilityId'] as String,
  destinationFacilityId: j['destinationFacilityId'] as String,
  totalCartons: _int(j['totalCartons']),
  remainingCartons: _int(j['remainingCartons']),
  status: byWire(TransportRequestStatus.values, (s) => s.wire, j['status']),
  createdAt: parseTime(j['createdAt']),
  packageIds: _strings(j['packageIds']),
  requiresColdChain: j['requiresColdChain'] as bool? ?? false,
  leg: byWire(
    ShipmentLeg.values,
    (s) => s.wire,
    j['leg'] ?? 'warehouse_to_distributor',
  ),
);

Json transportRequestToJson(TransportRequest r) => {
  'id': r.id,
  'orderId': r.orderId,
  'sourceFacilityId': r.sourceFacilityId,
  'destinationFacilityId': r.destinationFacilityId,
  'totalCartons': r.totalCartons,
  'remainingCartons': r.remainingCartons,
  'status': r.status.wire,
  'createdAt': _iso(r.createdAt),
  'packageIds': r.packageIds,
  'requiresColdChain': r.requiresColdChain,
  'leg': r.leg.wire,
};

Allocation allocationFromJson(Json j) => Allocation(
  id: j['id'] as String,
  requestId: j['requestId'] as String,
  driverId: j['driverId'] as String,
  truckId: j['truckId'] as String,
  packageIds: _strings(j['packageIds']),
  acceptedAt: parseTime(j['acceptedAt']),
  idempotencyKey: j['idempotencyKey'] as String,
  status: j['status'] as String,
);

Json allocationToJson(Allocation a) => {
  'id': a.id,
  'requestId': a.requestId,
  'driverId': a.driverId,
  'truckId': a.truckId,
  'packageIds': a.packageIds,
  'acceptedAt': _iso(a.acceptedAt),
  'idempotencyKey': a.idempotencyKey,
  'status': a.status,
};

Shipment shipmentFromJson(Json j) => Shipment(
  id: j['id'] as String,
  leg: byWire(ShipmentLeg.values, (s) => s.wire, j['leg']),
  sourceFacilityId: j['sourceFacilityId'] as String,
  destinationFacilityId: j['destinationFacilityId'] as String,
  status: byWire(ShipmentStatus.values, (s) => s.wire, j['status']),
  packageIds: _strings(j['packageIds']),
  orderId: j['orderId'] as String?,
  allocationId: j['allocationId'] as String?,
  driverId: j['driverId'] as String?,
  truckId: j['truckId'] as String?,
  dispatchedAt: parseTimeOrNull(j['dispatchedAt']),
  expectedAt: parseTimeOrNull(j['expectedAt']),
  receivedAt: parseTimeOrNull(j['receivedAt']),
  receivedPackageIds: _strings(j['receivedPackageIds']),
  createdBy: j['createdBy'] as String?,
);

Json shipmentJson(Shipment s) => {
  ...shipmentToJson(s),
  'createdBy': s.createdBy,
};

Reservation reservationFromJson(Json j) => Reservation(
  id: j['id'] as String,
  orderId: j['orderId'] as String,
  facilityId: j['facilityId'] as String,
  packageIds: _strings(j['packageIds']),
  units: _int(j['units']),
  status: j['status'] as String,
  createdAt: parseTime(j['createdAt']),
  createdBy: j['createdBy'] as String,
);

Json reservationToJson(Reservation r) => {
  'id': r.id,
  'orderId': r.orderId,
  'facilityId': r.facilityId,
  'packageIds': r.packageIds,
  'units': r.units,
  'status': r.status,
  'createdAt': _iso(r.createdAt),
  'createdBy': r.createdBy,
};

Json supplyLinkToJson(SupplyLink l) => {
  'sellerOrgId': l.sellerOrgId,
  'buyerOrgId': l.buyerOrgId,
  'active': l.active,
};

Journey journeyFromJson(Json j) => Journey(
  id: j['id'] as String,
  shipmentId: j['shipmentId'] as String,
  routeId: j['routeId'] as String?,
  driverId: j['driverId'] as String,
  truckId: j['truckId'] as String,
  status: byWire(JourneyStatus.values, (s) => s.wire, j['status']),
  progressPct: _double(j['progressPct']),
  speedKph: _double(j['speedKph']),
  clockMultiplier: _double(j['clockMultiplier']),
  trackingActive: j['trackingActive'] as bool,
  offRoute: j['offRoute'] as bool,
  sequence: _int(j['sequence']),
  updatedAt: parseTime(j['updatedAt']),
  startedAt: parseTimeOrNull(j['startedAt']),
  endedAt: parseTimeOrNull(j['endedAt']),
);

Json journeyToJson(Journey j) => {
  'id': j.id,
  'shipmentId': j.shipmentId,
  'routeId': j.routeId,
  'driverId': j.driverId,
  'truckId': j.truckId,
  'status': j.status.wire,
  'progressPct': j.progressPct,
  'speedKph': j.speedKph,
  'clockMultiplier': j.clockMultiplier,
  'trackingActive': j.trackingActive,
  'offRoute': j.offRoute,
  'sequence': j.sequence,
  'updatedAt': _iso(j.updatedAt),
  'startedAt': _isoOrNull(j.startedAt),
  'endedAt': _isoOrNull(j.endedAt),
};

// ----------------------------------------------------------------- oversight

Alert alertFromJson(Json j) => Alert(
  id: j['id'] as String,
  title: j['title'] as String,
  description: j['description'] as String,
  category: byWire(AlertCategory.values, (c) => c.wire, j['category']),
  severity: byWire(AlertSeverity.values, (s) => s.wire, j['severity']),
  status: byWire(AlertStatus.values, (s) => s.wire, j['status']),
  entityType: j['entityType'] as String,
  entityId: j['entityId'] as String,
  organizationIds: _strings(j['organizationIds']),
  driverIds: _strings(j['driverIds']),
  stateCode: j['stateCode'] as String,
  raisedAt: parseTime(j['raisedAt']),
  dedupeKey: j['dedupeKey'] as String,
);

Json alertToJson(Alert a) => {
  'id': a.id,
  'title': a.title,
  'description': a.description,
  'category': a.category.wire,
  'severity': a.severity.wire,
  'status': a.status.wire,
  'entityType': a.entityType,
  'entityId': a.entityId,
  'organizationIds': a.organizationIds,
  'driverIds': a.driverIds,
  'stateCode': a.stateCode,
  'raisedAt': _iso(a.raisedAt),
  'dedupeKey': a.dedupeKey,
};

AppNotification notificationFromJson(Json j) => AppNotification(
  id: j['id'] as String,
  recipientUid: j['recipientUid'] as String,
  message: j['message'] as String,
  targetRoute: j['targetRoute'] as String,
  read: j['read'] as bool? ?? false,
  createdAt: parseTime(j['createdAt']),
  alertId: j['alertId'] as String?,
);

Json notificationToJson(AppNotification n) => {
  'id': n.id,
  'recipientUid': n.recipientUid,
  'message': n.message,
  'targetRoute': n.targetRoute,
  'read': n.read,
  'createdAt': _iso(n.createdAt),
  'alertId': n.alertId,
};

ActivityEvent activityFromJson(Json j) => ActivityEvent(
  id: j['id'] as String,
  actorLabel: j['actorLabel'] as String,
  action: j['action'] as String,
  entityType: j['entityType'] as String,
  entityId: j['entityId'] as String,
  occurredAt: parseTime(j['occurredAt']),
  organizationIds: _strings(j['organizationIds']),
  driverIds: _strings(j['driverIds']),
);

Json activityToJson(ActivityEvent e) => {
  'id': e.id,
  'actorLabel': e.actorLabel,
  'action': e.action,
  'entityType': e.entityType,
  'entityId': e.entityId,
  'occurredAt': _iso(e.occurredAt),
  'organizationIds': e.organizationIds,
  'driverIds': e.driverIds,
};

DocumentRecord documentFromJson(Json j) => DocumentRecord(
  id: j['id'] as String,
  ownerId: j['ownerId'] as String,
  type: j['type'] as String,
  number: j['number'] as String,
  status: byWire(DocumentStatus.values, (s) => s.wire, j['status']),
  submittedAt: parseTime(j['submittedAt']),
  expiresAt: parseTime(j['expiresAt']),
  // Stage 4 (additive, all optional)
  typeCode: j['typeCode'] as String?,
  displayStatusWire: j['displayStatus'] as String?,
  displayLabel: j['displayLabel'] as String?,
  issuingAuthority: j['issuingAuthority'] as String?,
  issuedAt: parseTimeOrNull(j['issuedAt']),
  hasFile: (j['hasFile'] as bool?) ?? false,
  fileName: j['fileName'] as String?,
  mimeType: j['mimeType'] as String?,
  sizeBytes: (j['sizeBytes'] as num?)?.toInt(),
  uploadedAt: parseTimeOrNull(j['uploadedAt']),
  uploadedByLabel: j['uploadedByLabel'] as String?,
  reviewDecision: j['reviewDecision'] as String?,
  reviewRemarks: j['reviewRemarks'] as String?,
  reviewedByLabel: j['reviewedByLabel'] as String?,
  reviewedAt: parseTimeOrNull(j['reviewedAt']),
  version: (j['version'] as num?)?.toInt() ?? 1,
  replacesDocumentId: j['replacesDocumentId'] as String?,
  replacedByDocumentId: j['replacedByDocumentId'] as String?,
  ownerName: (j['owner'] as Map?)?['name'] as String?,
);

Json documentToJson(DocumentRecord d) => {
  'id': d.id,
  'ownerId': d.ownerId,
  'type': d.type,
  'number': d.number,
  'status': d.status.wire,
  'submittedAt': _iso(d.submittedAt),
  'expiresAt': _iso(d.expiresAt),
};

SensorReading sensorReadingFromJson(Json j) => SensorReading(
  deviceId: j['deviceId'] as String,
  label: j['label'] as String,
  temperatureC: _double(j['temperatureC']),
  humidityPct: _double(j['humidityPct']),
  heartbeatAt: parseTime(j['heartbeatAt']),
  storageProfileId: j['storageProfileId'] as String,
  facilityId: j['facilityId'] as String?,
  shipmentId: j['shipmentId'] as String?,
);

Json sensorReadingToJson(SensorReading r) => {
  'deviceId': r.deviceId,
  'label': r.label,
  'temperatureC': r.temperatureC,
  'humidityPct': r.humidityPct,
  'heartbeatAt': _iso(r.heartbeatAt),
  'storageProfileId': r.storageProfileId,
  'facilityId': r.facilityId,
  'shipmentId': r.shipmentId,
};

DispensingRecord dispensingFromJson(Json j) => DispensingRecord(
  id: j['id'] as String,
  pharmacyOrgId: j['pharmacyOrgId'] as String,
  batchId: j['batchId'] as String,
  productId: j['productId'] as String,
  units: _int(j['units']),
  dispensedAt: parseTime(j['dispensedAt']),
  prescriptionRef: j['prescriptionRef'] as String,
  identityMode: j['identityMode'] as String,
);

Json dispensingToJson(DispensingRecord d) => {
  'id': d.id,
  'pharmacyOrgId': d.pharmacyOrgId,
  'batchId': d.batchId,
  'productId': d.productId,
  'units': d.units,
  'dispensedAt': _iso(d.dispensedAt),
  'prescriptionRef': d.prescriptionRef,
  'identityMode': d.identityMode,
};

StateActivity stateActivityFromJson(Json j) => StateActivity(
  stateCode: j['stateCode'] as String,
  stateName: j['stateName'] as String,
  alertCount: _int(j['alertCount']),
  organizationCount: _int(j['organizationCount']),
);

DashboardSummary dashboardFromJson(Json j) => DashboardSummary(
  kpis: _list(
    j['kpis'],
    (k) => Kpi(
      id: k['id'] as String,
      label: k['label'] as String,
      value: k['value'] as String,
      caption: k['caption'] as String,
      emphasis: byName(KpiEmphasis.values, k['emphasis'] ?? 'neutral'),
    ),
  ),
  chartTitle: j['chartTitle'] as String,
  chartUnit: j['chartUnit'] as String,
  chart: _list(
    j['chart'],
    (c) => ChartPoint(c['label'] as String, _int(c['value'])),
  ),
);

// ----------------------------------------------------------------- views

EligibilityReport eligibilityFromJson(Json j) => EligibilityReport(
  policyId: j['policyId'] as String? ?? EligibilityReport.policyV1,
  checks: _list(
    j['checks'],
    (c) => EligibilityCheck(
      id: c['id'] as String,
      label: c['label'] as String,
      passed: c['passed'] as bool,
      detail: c['detail'] as String,
    ),
  ),
);

ReferenceData referenceDataFromJson(Json j) => ReferenceData(
  organizations: _list(j['organizations'], organizationFromJson),
  facilities: _list(j['facilities'], facilityFromJson),
  products: _list(j['products'], productFromJson),
  storageProfiles: _list(j['storageProfiles'], storageProfileFromJson),
  drivers: _list(j['drivers'], driverFromJson),
  trucks: _list(j['trucks'], truckFromJson),
);

ShipmentView shipmentViewFromJson(Json j) => ShipmentView(
  shipment: shipmentFromJson(j['shipment'] as Json),
  source: facilityFromJson(j['source'] as Json),
  destination: facilityFromJson(j['destination'] as Json),
  batchIds: _strings(j['batchIds']),
  driver: _opt(j['driver'], driverFromJson),
  truck: _opt(j['truck'], truckFromJson),
  journey: _opt(j['journey'], journeyFromJson),
);

OrderView orderViewFromJson(Json j) => OrderView(
  order: orderFromJson(j['order'] as Json),
  buyer: organizationFromJson(j['buyer'] as Json),
  seller: organizationFromJson(j['seller'] as Json),
  destination: facilityFromJson(j['destination'] as Json),
);

BatchTrace batchTraceFromJson(Json j) => BatchTrace(
  batch: batchFromJson(j['batch'] as Json),
  product: productFromJson(j['product'] as Json),
  packages: _list(j['packages'], packageFromJson),
  shipments: _list(j['shipments'], shipmentViewFromJson),
  events: _list(j['events'], activityFromJson),
  cartonsByLocation: {
    for (final e in (j['cartonsByLocation'] as Json).entries)
      e.key: _int(e.value),
  },
);

DriverWork driverWorkFromJson(Json j) => DriverWork(
  driver: driverFromJson(j['driver'] as Json),
  truck: truckFromJson(j['truck'] as Json),
  openRequests: _list(j['openRequests'], transportRequestFromJson),
  active: _opt(j['active'], shipmentViewFromJson),
  history: _list(j['history'], shipmentViewFromJson),
  eligibility: eligibilityFromJson(j['eligibility'] as Json),
  manifest: _list(
    j['manifest'],
    (m) => ManifestLine(
      packageFromJson(m['package'] as Json),
      batchFromJson(m['batch'] as Json),
    ),
  ),
);

SensorView sensorViewFromJson(Json j) => SensorView(
  reading: sensorReadingFromJson(j['reading'] as Json),
  profile: storageProfileFromJson(j['profile'] as Json),
  health: byName(SensorHealth.values, j['health']),
);

// ----------------------------------------------------------------- Stage 2 DTOs

CreateBatchResponse createBatchResponseFromJson(Json j) => CreateBatchResponse(
  batch: batchFromJson(j['batch'] as Json),
  packages: _list(j['packages'], packageFromJson),
  productionFacilityId: j['productionFacilityId'] as String,
  auditEventId: j['auditEventId'] as String,
);

DispatchOptions dispatchOptionsFromJson(Json j) => DispatchOptions(
  batches: _list(
    j['batches'],
    (c) => DispatchCandidate(
      batch: batchFromJson(c['batch'] as Json),
      product: productFromJson(c['product'] as Json),
      cartonsAtPlant: _list(c['cartonsAtPlant'], packageFromJson),
    ),
  ),
  destinations: _list(j['destinations'], facilityFromJson),
);

DispatchResponse dispatchResponseFromJson(Json j) => DispatchResponse(
  shipment: shipmentFromJson(j['shipment'] as Json),
  batch: batchFromJson(j['batch'] as Json),
);

ScanAttempt scanAttemptFromJson(Json j) => ScanAttempt(
  code: j['code'] as String,
  outcome: byWire(ScanOutcome.values, (o) => o.wire, j['outcome']),
  message: j['message'] as String,
  at: parseTime(j['at']),
  packageId: j['packageId'] as String?,
);

ScanSession scanSessionFromJson(Json j) => ScanSession(
  shipmentId: j['shipmentId'] as String,
  facilityId: j['facilityId'] as String,
  scannedPackageIds: _strings(j['scannedPackageIds']),
  attempts: _list(j['attempts'], scanAttemptFromJson),
);

ScanResult scanResultFromJson(Json j) => ScanResult(
  attempt: scanAttemptFromJson(j['attempt'] as Json),
  session: scanSessionFromJson(j['session'] as Json),
);

ReceiptView receiptViewFromJson(Json j) => ReceiptView(
  shipment: shipmentFromJson(j['shipment'] as Json),
  source: facilityFromJson(j['source'] as Json),
  destination: facilityFromJson(j['destination'] as Json),
  expected: _list(
    j['expected'],
    (l) => ReceiptLine(
      package: packageFromJson(l['package'] as Json),
      batch: batchFromJson(l['batch'] as Json),
      scanned: l['scanned'] as bool,
    ),
  ),
  alreadyReceived: _strings(j['alreadyReceived']),
  session: scanSessionFromJson(j['session'] as Json),
  receivable: j['receivable'] as bool,
  notReceivableReason: j['notReceivableReason'] as String?,
);

ConfirmReceiptResponse confirmReceiptResponseFromJson(Json j) =>
    ConfirmReceiptResponse(
      shipment: shipmentFromJson(j['shipment'] as Json),
      receivedPackageIds: _strings(j['receivedPackageIds']),
      missingPackageIds: _strings(j['missingPackageIds']),
      creditedUnits: _int(j['creditedUnits']),
      alertId: j['alertId'] as String?,
    );

SupplierOption supplierOptionFromJson(Json j) => SupplierOption(
  organization: organizationFromJson(j['organization'] as Json),
  facility: facilityFromJson(j['facility'] as Json),
  products: _list(
    j['products'],
    (p) => ProductAvailability(
      product: productFromJson(p['product'] as Json),
      availableUnits: _int(p['availableUnits']),
      availableCartons: _int(p['availableCartons']),
      cartonSizes: _ints(p['cartonSizes']),
    ),
  ),
);

OrderQuote orderQuoteFromJson(Json j) => OrderQuote(
  productId: j['productId'] as String,
  requestedUnits: _int(j['requestedUnits']),
  availableUnits: _int(j['availableUnits']),
  lowerUnits: _int(j['lowerUnits']),
  lowerCartons: _int(j['lowerCartons']),
  higherUnits: _intOrNull(j['higherUnits']),
  higherCartons: _intOrNull(j['higherCartons']),
);

ReservationPlan reservationPlanFromJson(Json j) => ReservationPlan(
  orderId: j['orderId'] as String,
  productId: j['productId'] as String,
  facilityId: j['facilityId'] as String,
  requestedUnits: _int(j['requestedUnits']),
  cartons: _list(
    j['cartons'],
    (c) => PlannedCarton(
      packageId: c['packageId'] as String,
      batchId: c['batchId'] as String,
      batchNumber: c['batchNumber'] as String,
      expiresAt: parseTime(c['expiresAt']),
      units: _int(c['units']),
    ),
  ),
  eligibleUnits: _int(j['eligibleUnits'] ?? 0),
  excluded: _list(
    j['excluded'],
    (e) => ExcludedCarton(
      packageId: e['packageId'] as String,
      batchId: e['batchId'] as String? ?? '',
      reason: byWire(ExclusionReason.values, (r) => r.wire, e['reason']),
    ),
  ),
);

ReviewOrderResponse reviewOrderResponseFromJson(Json j) => ReviewOrderResponse(
  order: orderFromJson(j['order'] as Json),
  reservation: _opt(j['reservation'], reservationFromJson),
  transportRequest: _opt(j['transportRequest'], transportRequestFromJson),
);

TransportRequestView transportRequestViewFromJson(Json j) =>
    TransportRequestView(
      request: transportRequestFromJson(j['request'] as Json),
      source: facilityFromJson(j['source'] as Json),
      destination: facilityFromJson(j['destination'] as Json),
      allocations: _list(
        j['allocations'],
        (a) => AllocationView(
          allocation: allocationFromJson(a['allocation'] as Json),
          driverName: a['driverName'] as String,
          truck: truckFromJson(a['truck'] as Json),
        ),
      ),
      eligibility: _opt(j['eligibility'], eligibilityFromJson),
      offerCartons: _intOrNull(j['offerCartons']),
    );

AcceptTransportResponse acceptTransportResponseFromJson(Json j) =>
    AcceptTransportResponse(
      allocation: allocationFromJson(j['allocation'] as Json),
      shipment: shipmentFromJson(j['shipment'] as Json),
      request: transportRequestFromJson(j['request'] as Json),
    );
