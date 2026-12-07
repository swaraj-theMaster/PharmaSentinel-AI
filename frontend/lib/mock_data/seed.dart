// Deterministic, fictional seed data for the Stage 1 demo.
//
// Every record is synthetic. Organisation, people and licence numbers are
// invented and marked "demo". No real patient, biometric or government data.
//
// The story the data tells (stable IDs from blueprint section 22):
//  * BAT-04 (old batch): ORG-M01 → ORG-W01 → ORG-D01 → 1 carton to ORG-P01,
//    30 units dispensed at the pharmacy. Fully received, near expiry.
//  * BAT-01: dispatched and received at the warehouse. ORD-01 (distributor)
//    asked for 6 cartons; TRQ-01 allocated 4 cartons to DRV-01/TRK-01
//    (capacity 4) → SHP-01 / JRN-01 is in transit; 2 reserved cartons wait for
//    another driver; 6 cartons remain available at the warehouse.
//  * BAT-02: dispatched to the warehouse (SHP-02), awaiting receipt.
//  * BAT-03: created, not yet dispatched (pending dispatch alert).
//
// Every carton has exactly one custodian, so inventory is derived from
// packages and never double counted. All ledger references are null.
//
// Stage 2 additions (no change to Stage 1 stock): five extra demo drivers with
// trucks of different capacities for the FIFO allocation demo, supply links
// (who may order from / dispatch to whom), reservation records, carton pools
// on transport requests and the cartons confirmed by each receipt.

import '../core/demo_clock.dart';
import '../models/models.dart';

/// Shared local-only demo password. Never a production credential.
const String demoPassword = 'DemoOnly123!';

const int unitsPerCarton = 100;

DateTime _ago({int days = 0, int hours = 0, int minutes = 0}) => DemoClock.now
    .subtract(Duration(days: days, hours: hours, minutes: minutes));

DateTime _ahead({int days = 0}) => DemoClock.now.add(Duration(days: days));

/// In-memory database. Rebuilt from scratch on "Reset demo".
class MockDatabase {
  MockDatabase._();

  final List<AppUser> users = [];
  final List<Organization> organizations = [];
  final List<Facility> facilities = [];
  final List<Driver> drivers = [];
  final List<Truck> trucks = [];
  final List<StorageProfile> storageProfiles = [];
  final List<Product> products = [];
  final List<Batch> batches = [];
  final List<Package> packages = [];
  final List<Order> orders = [];
  final List<TransportRequest> transportRequests = [];
  final List<Allocation> allocations = [];
  final List<Shipment> shipments = [];
  final List<Journey> journeys = [];
  final List<Alert> alerts = [];
  final List<AppNotification> notifications = [];
  final List<ActivityEvent> activity = [];
  final List<DocumentRecord> documents = [];
  final List<SensorReading> sensors = [];
  final List<DispensingRecord> dispensing = [];

  // ---- Stage 2 operational state
  final List<SupplyLink> supplyLinks = [];
  final List<Reservation> reservations = [];

  /// Open receipt scan sessions, keyed by shipment ID.
  final Map<String, ScanSession> scanSessions = {};

  /// Idempotency store: `operation:uid:clientRequestId` → (payload, response).
  final Map<String, (String, Object)> idempotency = {};

  /// Increments on every mutation so new records get strictly increasing,
  /// deterministic timestamps just after [DemoClock.now].
  int clockTicks = 0;

  static MockDatabase seed() {
    final db = MockDatabase._();
    _seedIdentity(db);
    _seedProducts(db);
    _seedStock(db);
    _seedLogistics(db);
    _seedOversight(db);
    return db;
  }
}

/// The six pre-seeded demo accounts (blueprint section 22).
const List<AppUser> demoUsers = [
  AppUser(
    uid: 'USR-M01',
    role: UserRole.manufacturer,
    displayName: 'Asha Kulkarni (demo)',
    email: 'manufacturer@demo.example',
    status: AccountStatus.active,
    organizationId: 'ORG-M01',
    phone: '+91 90000 00001',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-W01',
    role: UserRole.warehouse,
    displayName: 'Rahul Deshmukh (demo)',
    email: 'warehouse@demo.example',
    status: AccountStatus.active,
    organizationId: 'ORG-W01',
    phone: '+91 90000 00002',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-DRV01',
    role: UserRole.driver,
    displayName: 'Imran Shaikh (demo)',
    email: 'driver@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-01',
    phone: '+91 90000 00003',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-D01',
    role: UserRole.distributor,
    displayName: 'Priya Nair (demo)',
    email: 'distributor@demo.example',
    status: AccountStatus.active,
    organizationId: 'ORG-D01',
    phone: '+91 90000 00004',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-P01',
    role: UserRole.pharmacy,
    displayName: 'Kavya Rao (demo)',
    email: 'pharmacy@demo.example',
    status: AccountStatus.active,
    organizationId: 'ORG-P01',
    phone: '+91 90000 00005',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-R01',
    role: UserRole.regulator,
    displayName: 'Regulatory Officer (demo)',
    email: 'regulator@demo.example',
    status: AccountStatus.active,
    isDemoAccount: true,
  ),
];

/// Extra driver logins used to demonstrate FIFO truck allocation. Kept out of
/// the main six-account picker (shown under "More demo drivers").
const List<AppUser> extraDemoDrivers = [
  AppUser(
    uid: 'USR-DRV02',
    role: UserRole.driver,
    displayName: 'Sunil Patil (demo)',
    email: 'driver2@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-02',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-DRV03',
    role: UserRole.driver,
    displayName: 'Meena Iyer (demo)',
    email: 'driver3@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-03',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-DRV04',
    role: UserRole.driver,
    displayName: 'Arjun Singh (demo)',
    email: 'driver4@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-04',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-DRV05',
    role: UserRole.driver,
    displayName: 'Farah Khan (demo)',
    email: 'driver5@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-05',
    isDemoAccount: true,
  ),
  AppUser(
    uid: 'USR-DRV06',
    role: UserRole.driver,
    displayName: 'Vikram Rao (demo)',
    email: 'driver6@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-06',
    isDemoAccount: true,
  ),
];

void _seedIdentity(MockDatabase db) {
  db.users
    ..addAll(demoUsers)
    ..addAll(extraDemoDrivers);

  db.supplyLinks.addAll(const [
    // Manufacturer → warehouse dispatch destinations.
    SupplyLink(sellerOrgId: 'ORG-M01', buyerOrgId: 'ORG-W01'),
    SupplyLink(sellerOrgId: 'ORG-M02', buyerOrgId: 'ORG-W01'),
    // Warehouse → distributor purchase relationships.
    SupplyLink(sellerOrgId: 'ORG-W01', buyerOrgId: 'ORG-D01'),
    SupplyLink(sellerOrgId: 'ORG-W01', buyerOrgId: 'ORG-D02'),
    // Distributor → pharmacy (Stage 7).
    SupplyLink(sellerOrgId: 'ORG-D01', buyerOrgId: 'ORG-P01'),
    SupplyLink(sellerOrgId: 'ORG-D02', buyerOrgId: 'ORG-P02'),
  ]);

  db.organizations.addAll(const [
    Organization(
      id: 'ORG-M01',
      name: 'Sentinel Demo Pharmaceuticals',
      type: UserRole.manufacturer,
      registrationRef: 'DEMO-MFG-0101',
      stateCode: 'MH',
      city: 'Pune',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-W01',
      name: 'Western Demo Storage Hub',
      type: UserRole.warehouse,
      registrationRef: 'DEMO-WH-0201',
      stateCode: 'MH',
      city: 'Bhiwandi',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-D01',
      name: 'Deccan Demo Distributors',
      type: UserRole.distributor,
      registrationRef: 'DEMO-WS-0301',
      stateCode: 'KA',
      city: 'Bengaluru',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-P01',
      name: 'Demo Community Pharmacy',
      type: UserRole.pharmacy,
      registrationRef: 'DEMO-RT-0401',
      stateCode: 'KA',
      city: 'Mysuru',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-M02',
      name: 'Gujarat Demo Formulations',
      type: UserRole.manufacturer,
      registrationRef: 'DEMO-MFG-0102',
      stateCode: 'GJ',
      city: 'Ahmedabad',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-D02',
      name: 'Coromandel Demo Distributors',
      type: UserRole.distributor,
      registrationRef: 'DEMO-WS-0302',
      stateCode: 'TN',
      city: 'Chennai',
      status: AccountStatus.active,
    ),
    Organization(
      id: 'ORG-P02',
      name: 'Capital Demo Pharmacy',
      type: UserRole.pharmacy,
      registrationRef: 'DEMO-RT-0402',
      stateCode: 'DL',
      city: 'New Delhi',
      status: AccountStatus.pending,
    ),
  ]);

  db.facilities.addAll(const [
    Facility(
      id: 'FAC-M01',
      organizationId: 'ORG-M01',
      name: 'Pune Plant 1',
      stateCode: 'MH',
      city: 'Pune',
      capacityCartons: 500,
    ),
    Facility(
      id: 'FAC-W01',
      organizationId: 'ORG-W01',
      name: 'Bhiwandi Storage Hub',
      stateCode: 'MH',
      city: 'Bhiwandi',
      capacityCartons: 2000,
    ),
    Facility(
      id: 'FAC-D01',
      organizationId: 'ORG-D01',
      name: 'Bengaluru Depot',
      stateCode: 'KA',
      city: 'Bengaluru',
      capacityCartons: 800,
    ),
    Facility(
      id: 'FAC-P01',
      organizationId: 'ORG-P01',
      name: 'Mysuru Store',
      stateCode: 'KA',
      city: 'Mysuru',
      capacityCartons: 60,
    ),
    Facility(
      id: 'FAC-M02',
      organizationId: 'ORG-M02',
      name: 'Ahmedabad Plant',
      stateCode: 'GJ',
      city: 'Ahmedabad',
      capacityCartons: 400,
    ),
    Facility(
      id: 'FAC-D02',
      organizationId: 'ORG-D02',
      name: 'Chennai Depot',
      stateCode: 'TN',
      city: 'Chennai',
      capacityCartons: 600,
    ),
    Facility(
      id: 'FAC-P02',
      organizationId: 'ORG-P02',
      name: 'Connaught Place Store',
      stateCode: 'DL',
      city: 'New Delhi',
      capacityCartons: 40,
    ),
  ]);

  db.drivers.addAll(const [
    Driver(
      id: 'DRV-01',
      userId: 'USR-DRV01',
      displayName: 'Imran Shaikh (demo)',
      demoLicenseRef: 'DEMO-DL-0001',
      verificationStatus: DocumentStatus.submitted,
      available: false,
      truckId: 'TRK-01',
    ),
    Driver(
      id: 'DRV-02',
      userId: 'USR-DRV02',
      displayName: 'Sunil Patil (demo)',
      demoLicenseRef: 'DEMO-DL-0002',
      verificationStatus: DocumentStatus.submitted,
      available: true,
      truckId: 'TRK-02',
    ),
    Driver(
      id: 'DRV-03',
      userId: 'USR-DRV03',
      displayName: 'Meena Iyer (demo)',
      demoLicenseRef: 'DEMO-DL-0003',
      verificationStatus: DocumentStatus.submitted,
      available: true,
      truckId: 'TRK-03',
    ),
    Driver(
      id: 'DRV-04',
      userId: 'USR-DRV04',
      displayName: 'Arjun Singh (demo)',
      demoLicenseRef: 'DEMO-DL-0004',
      verificationStatus: DocumentStatus.underReview,
      available: true,
      truckId: 'TRK-04',
    ),
    Driver(
      id: 'DRV-05',
      userId: 'USR-DRV05',
      displayName: 'Farah Khan (demo)',
      demoLicenseRef: 'DEMO-DL-0005',
      verificationStatus: DocumentStatus.submitted,
      available: true,
      truckId: 'TRK-05',
    ),
    // Off duty: demonstrates that unavailable drivers cannot accept.
    Driver(
      id: 'DRV-06',
      userId: 'USR-DRV06',
      displayName: 'Vikram Rao (demo)',
      demoLicenseRef: 'DEMO-DL-0006',
      verificationStatus: DocumentStatus.submitted,
      available: false,
      truckId: 'TRK-06',
    ),
  ]);

  db.trucks.addAll(const [
    Truck(
      id: 'TRK-01',
      driverId: 'DRV-01',
      registrationNo: 'MH-12-DEMO-0001',
      vehicleType: 'Insulated box truck',
      capacityCartons: 4,
      available: false,
      activeShipmentId: 'SHP-01',
      refrigerated: true,
    ),
    Truck(
      id: 'TRK-02',
      driverId: 'DRV-02',
      registrationNo: 'KA-01-DEMO-0002',
      vehicleType: 'Box truck',
      capacityCartons: 6,
      available: true,
    ),
    Truck(
      id: 'TRK-03',
      driverId: 'DRV-03',
      registrationNo: 'MH-04-DEMO-0003',
      vehicleType: 'Refrigerated van',
      capacityCartons: 4,
      available: true,
      refrigerated: true,
    ),
    Truck(
      id: 'TRK-04',
      driverId: 'DRV-04',
      registrationNo: 'MH-14-DEMO-0004',
      vehicleType: 'Small delivery van',
      capacityCartons: 2,
      available: true,
    ),
    Truck(
      id: 'TRK-05',
      driverId: 'DRV-05',
      registrationNo: 'GJ-01-DEMO-0005',
      vehicleType: 'Large refrigerated truck',
      capacityCartons: 20,
      available: true,
      refrigerated: true,
    ),
    Truck(
      id: 'TRK-06',
      driverId: 'DRV-06',
      registrationNo: 'KA-05-DEMO-0006',
      vehicleType: 'Box truck',
      capacityCartons: 10,
      available: true,
    ),
  ]);
}

void _seedProducts(MockDatabase db) {
  db.storageProfiles.addAll(const [
    StorageProfile(
      id: 'SP-AMB',
      label: 'Ambient 15–25 °C, 30–60 % RH (illustrative)',
      minTempC: 15,
      maxTempC: 25,
      minHumidityPct: 30,
      maxHumidityPct: 60,
    ),
    StorageProfile(
      id: 'SP-COLD',
      label: 'Cold chain 2–8 °C, 30–65 % RH (illustrative)',
      minTempC: 2,
      maxTempC: 8,
      minHumidityPct: 30,
      maxHumidityPct: 65,
    ),
  ]);

  db.products.addAll(const [
    Product(
      id: 'PRD-01',
      manufacturerId: 'ORG-M01',
      name: 'Tramadol HCl 50 mg tablets',
      category: 'Opioid analgesic (high-risk)',
      strength: '50 mg',
      form: 'Tablet',
      shelfLifeDays: 730,
      prescriptionRequired: true,
      storageProfileId: 'SP-AMB',
    ),
    Product(
      id: 'PRD-02',
      manufacturerId: 'ORG-M01',
      name: 'Insulin glargine 100 IU/mL',
      category: 'Antidiabetic biologic (cold chain)',
      strength: '100 IU/mL',
      form: 'Injection vial',
      shelfLifeDays: 540,
      prescriptionRequired: true,
      storageProfileId: 'SP-COLD',
    ),
    Product(
      id: 'PRD-03',
      manufacturerId: 'ORG-M01',
      name: 'Alprazolam 0.5 mg tablets',
      category: 'Anxiolytic (high-risk)',
      strength: '0.5 mg',
      form: 'Tablet',
      shelfLifeDays: 730,
      prescriptionRequired: true,
      storageProfileId: 'SP-AMB',
    ),
  ]);
}

void _seedStock(MockDatabase db) {
  db.batches.addAll([
    Batch(
      id: 'BAT-01',
      productId: 'PRD-01',
      manufacturerId: 'ORG-M01',
      batchNumber: 'TRM-2610-A',
      manufacturedAt: DateTime.utc(2026, 10, 5),
      expiresAt: DateTime.utc(2028, 10, 4),
      totalUnits: 12 * unitsPerCarton,
      cartonCount: 12,
      status: BatchStatus.inDistribution,
      plannedWarehouseFacilityId: 'FAC-W01',
    ),
    Batch(
      id: 'BAT-02',
      productId: 'PRD-02',
      manufacturerId: 'ORG-M01',
      batchNumber: 'INS-2611-B',
      manufacturedAt: DateTime.utc(2026, 11, 20),
      expiresAt: DateTime.utc(2028, 5, 13),
      totalUnits: 6 * unitsPerCarton,
      cartonCount: 6,
      status: BatchStatus.dispatched,
      plannedWarehouseFacilityId: 'FAC-W01',
    ),
    Batch(
      id: 'BAT-03',
      productId: 'PRD-03',
      manufacturerId: 'ORG-M01',
      batchNumber: 'ALP-2611-C',
      manufacturedAt: DateTime.utc(2026, 11, 22),
      expiresAt: DateTime.utc(2028, 11, 21),
      totalUnits: 5 * unitsPerCarton,
      cartonCount: 5,
      status: BatchStatus.created,
      plannedWarehouseFacilityId: 'FAC-W01',
    ),
    Batch(
      id: 'BAT-04',
      productId: 'PRD-01',
      manufacturerId: 'ORG-M01',
      batchNumber: 'TRM-2512-Z',
      manufacturedAt: DateTime.utc(2025, 12, 10),
      expiresAt: DateTime.utc(2027, 1, 20),
      totalUnits: 4 * unitsPerCarton,
      cartonCount: 4,
      status: BatchStatus.inDistribution,
      plannedWarehouseFacilityId: 'FAC-W01',
    ),
  ]);

  Package pkg(
    int n,
    String batch,
    String owner,
    CustodianType ct,
    String custodian,
    PackageState state, {
    int remaining = unitsPerCarton,
  }) {
    final id = 'PKG-${n.toString().padLeft(3, '0')}';
    return Package(
      id: id,
      batchId: batch,
      qrId: 'QR-$id',
      initialUnits: unitsPerCarton,
      remainingUnits: remaining,
      ownerOrgId: owner,
      custodianType: ct,
      custodianId: custodian,
      state: state,
    );
  }

  // BAT-01: 12 cartons. 001–004 on TRK-01 (custody: driver, owner still the
  // warehouse until receipt), 005–006 reserved, 007–012 available.
  for (var n = 1; n <= 4; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-01',
        'ORG-W01',
        CustodianType.driver,
        'DRV-01',
        PackageState.inTransit,
      ),
    );
  }
  for (var n = 5; n <= 6; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-01',
        'ORG-W01',
        CustodianType.facility,
        'FAC-W01',
        PackageState.reserved,
      ),
    );
  }
  for (var n = 7; n <= 12; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-01',
        'ORG-W01',
        CustodianType.facility,
        'FAC-W01',
        PackageState.available,
      ),
    );
  }
  // BAT-02: 6 cartons on the manufacturer → warehouse leg (SHP-02).
  for (var n = 13; n <= 18; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-02',
        'ORG-M01',
        CustodianType.shipment,
        'SHP-02',
        PackageState.inTransit,
      ),
    );
  }
  // BAT-03: 5 cartons still at the plant.
  for (var n = 19; n <= 23; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-03',
        'ORG-M01',
        CustodianType.facility,
        'FAC-M01',
        PackageState.available,
      ),
    );
  }
  // BAT-04: 1 carton at the pharmacy (30 units dispensed), 3 at distributor.
  db.packages.add(
    pkg(
      24,
      'BAT-04',
      'ORG-P01',
      CustodianType.facility,
      'FAC-P01',
      PackageState.available,
      remaining: 70,
    ),
  );
  for (var n = 25; n <= 27; n++) {
    db.packages.add(
      pkg(
        n,
        'BAT-04',
        'ORG-D01',
        CustodianType.facility,
        'FAC-D01',
        PackageState.available,
      ),
    );
  }
}

List<String> _pkgRange(int from, int to) => [
  for (var n = from; n <= to; n++) 'PKG-${n.toString().padLeft(3, '0')}',
];

void _seedLogistics(MockDatabase db) {
  db.orders.addAll([
    Order(
      id: 'ORD-01',
      buyerOrgId: 'ORG-D01',
      sellerOrgId: 'ORG-W01',
      destinationFacilityId: 'FAC-D01',
      status: OrderStatus.partiallyAllocated,
      requestedAt: _ago(days: 2),
      acceptedAt: _ago(days: 1, hours: 20),
      requestedBy: 'USR-D01',
      items: const [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: 600,
          approvedUnits: 600,
          receivedUnits: 0,
        ),
      ],
    ),
    Order(
      id: 'ORD-02',
      buyerOrgId: 'ORG-P01',
      sellerOrgId: 'ORG-D01',
      destinationFacilityId: 'FAC-P01',
      status: OrderStatus.completed,
      requestedAt: _ago(days: 21),
      acceptedAt: _ago(days: 20),
      requestedBy: 'USR-P01',
      items: const [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: 100,
          approvedUnits: 100,
          receivedUnits: 100,
        ),
      ],
    ),
    Order(
      id: 'ORD-03',
      buyerOrgId: 'ORG-P01',
      sellerOrgId: 'ORG-D01',
      destinationFacilityId: 'FAC-P01',
      status: OrderStatus.pending,
      requestedAt: _ago(hours: 20),
      requestedBy: 'USR-P01',
      items: const [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: 200,
          approvedUnits: 0,
          receivedUnits: 0,
        ),
      ],
    ),
    Order(
      id: 'ORD-04',
      buyerOrgId: 'ORG-D01',
      sellerOrgId: 'ORG-W01',
      destinationFacilityId: 'FAC-D01',
      status: OrderStatus.completed,
      requestedAt: DateTime.utc(2026, 1, 5),
      acceptedAt: DateTime.utc(2026, 1, 6),
      requestedBy: 'USR-D01',
      items: const [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: 400,
          approvedUnits: 400,
          receivedUnits: 400,
        ),
      ],
    ),
    Order(
      id: 'ORD-05',
      buyerOrgId: 'ORG-D02',
      sellerOrgId: 'ORG-W01',
      destinationFacilityId: 'FAC-D02',
      status: OrderStatus.pending,
      requestedAt: _ago(hours: 6),
      requestedBy: 'ORG-D02 buyer (no demo login)',
      items: const [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: 300,
          approvedUnits: 0,
          receivedUnits: 0,
        ),
      ],
    ),
  ]);

  db.transportRequests.addAll([
    TransportRequest(
      id: 'TRQ-01',
      orderId: 'ORD-01',
      sourceFacilityId: 'FAC-W01',
      destinationFacilityId: 'FAC-D01',
      totalCartons: 6,
      remainingCartons: 2,
      status: TransportRequestStatus.partiallyAllocated,
      createdAt: _ago(days: 1, hours: 19),
      packageIds: _pkgRange(1, 6),
    ),
    TransportRequest(
      id: 'TRQ-02',
      orderId: 'ORD-04',
      sourceFacilityId: 'FAC-W01',
      destinationFacilityId: 'FAC-D01',
      totalCartons: 4,
      remainingCartons: 0,
      status: TransportRequestStatus.filled,
      createdAt: DateTime.utc(2026, 1, 6, 8),
      packageIds: _pkgRange(24, 27),
    ),
    TransportRequest(
      id: 'TRQ-03',
      orderId: 'ORD-02',
      sourceFacilityId: 'FAC-D01',
      destinationFacilityId: 'FAC-P01',
      totalCartons: 1,
      remainingCartons: 0,
      status: TransportRequestStatus.filled,
      createdAt: _ago(days: 20),
      packageIds: const ['PKG-024'],
      leg: ShipmentLeg.distributorToPharmacy,
    ),
  ]);

  db.reservations.addAll([
    Reservation(
      id: 'RSV-01',
      orderId: 'ORD-01',
      facilityId: 'FAC-W01',
      packageIds: _pkgRange(1, 6),
      units: 6 * unitsPerCarton,
      status: 'active',
      createdAt: _ago(days: 1, hours: 20),
      createdBy: 'USR-W01',
    ),
    Reservation(
      id: 'RSV-02',
      orderId: 'ORD-04',
      facilityId: 'FAC-W01',
      packageIds: _pkgRange(24, 27),
      units: 4 * unitsPerCarton,
      status: 'consumed',
      createdAt: DateTime.utc(2026, 1, 6),
      createdBy: 'USR-W01',
    ),
    Reservation(
      id: 'RSV-03',
      orderId: 'ORD-02',
      facilityId: 'FAC-D01',
      packageIds: const ['PKG-024'],
      units: unitsPerCarton,
      status: 'consumed',
      createdAt: _ago(days: 20),
      createdBy: 'USR-D01',
    ),
  ]);

  db.allocations.addAll([
    Allocation(
      id: 'ALC-01',
      requestId: 'TRQ-01',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      packageIds: _pkgRange(1, 4),
      acceptedAt: _ago(days: 1, hours: 18),
      idempotencyKey: 'demo-seed-ALC-01',
      status: 'active',
    ),
    Allocation(
      id: 'ALC-02',
      requestId: 'TRQ-02',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      packageIds: _pkgRange(24, 27),
      acceptedAt: DateTime.utc(2026, 1, 6, 9),
      idempotencyKey: 'demo-seed-ALC-02',
      status: 'completed',
    ),
    Allocation(
      id: 'ALC-03',
      requestId: 'TRQ-03',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      packageIds: const ['PKG-024'],
      acceptedAt: _ago(days: 19),
      idempotencyKey: 'demo-seed-ALC-03',
      status: 'completed',
    ),
  ]);

  db.shipments.addAll([
    Shipment(
      id: 'SHP-01',
      leg: ShipmentLeg.warehouseToDistributor,
      sourceFacilityId: 'FAC-W01',
      destinationFacilityId: 'FAC-D01',
      status: ShipmentStatus.inTransit,
      packageIds: _pkgRange(1, 4),
      orderId: 'ORD-01',
      allocationId: 'ALC-01',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      dispatchedAt: _ago(hours: 1, minutes: 35),
      expectedAt: _ahead(days: 1),
    ),
    Shipment(
      id: 'SHP-02',
      leg: ShipmentLeg.manufacturerToWarehouse,
      sourceFacilityId: 'FAC-M01',
      destinationFacilityId: 'FAC-W01',
      status: ShipmentStatus.inTransit,
      packageIds: _pkgRange(13, 18),
      dispatchedAt: _ago(hours: 22),
      expectedAt: _ahead(days: 1),
    ),
    Shipment(
      id: 'SHP-03',
      leg: ShipmentLeg.manufacturerToWarehouse,
      sourceFacilityId: 'FAC-M01',
      destinationFacilityId: 'FAC-W01',
      status: ShipmentStatus.received,
      packageIds: _pkgRange(1, 12),
      receivedPackageIds: _pkgRange(1, 12),
      dispatchedAt: DateTime.utc(2026, 10, 7),
      receivedAt: DateTime.utc(2026, 10, 8, 6),
    ),
    Shipment(
      id: 'SHP-04',
      leg: ShipmentLeg.manufacturerToWarehouse,
      sourceFacilityId: 'FAC-M01',
      destinationFacilityId: 'FAC-W01',
      status: ShipmentStatus.received,
      packageIds: _pkgRange(24, 27),
      receivedPackageIds: _pkgRange(24, 27),
      dispatchedAt: DateTime.utc(2025, 12, 14),
      receivedAt: DateTime.utc(2025, 12, 15, 7),
    ),
    Shipment(
      id: 'SHP-05',
      leg: ShipmentLeg.warehouseToDistributor,
      sourceFacilityId: 'FAC-W01',
      destinationFacilityId: 'FAC-D01',
      status: ShipmentStatus.received,
      packageIds: _pkgRange(24, 27),
      receivedPackageIds: _pkgRange(24, 27),
      orderId: 'ORD-04',
      allocationId: 'ALC-02',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      dispatchedAt: DateTime.utc(2026, 1, 8, 5),
      receivedAt: DateTime.utc(2026, 1, 10, 9),
    ),
    Shipment(
      id: 'SHP-06',
      leg: ShipmentLeg.distributorToPharmacy,
      sourceFacilityId: 'FAC-D01',
      destinationFacilityId: 'FAC-P01',
      status: ShipmentStatus.received,
      packageIds: const ['PKG-024'],
      receivedPackageIds: const ['PKG-024'],
      orderId: 'ORD-02',
      allocationId: 'ALC-03',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      dispatchedAt: _ago(days: 18, hours: 4),
      receivedAt: _ago(days: 18),
    ),
  ]);

  db.journeys.addAll([
    Journey(
      id: 'JRN-01',
      shipmentId: 'SHP-01',
      routeId: 'RTE-01',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      status: JourneyStatus.moving,
      progressPct: 42,
      speedKph: 46,
      clockMultiplier: 1,
      trackingActive: true,
      offRoute: false,
      sequence: 128,
      updatedAt: _ago(minutes: 2),
      startedAt: _ago(hours: 1, minutes: 35),
    ),
    Journey(
      id: 'JRN-02',
      shipmentId: 'SHP-05',
      routeId: 'RTE-01',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      status: JourneyStatus.completed,
      progressPct: 100,
      speedKph: 0,
      clockMultiplier: 1,
      trackingActive: false,
      offRoute: false,
      sequence: 512,
      updatedAt: DateTime.utc(2026, 1, 10, 9),
      startedAt: DateTime.utc(2026, 1, 8, 5),
      endedAt: DateTime.utc(2026, 1, 10, 9),
    ),
    Journey(
      id: 'JRN-03',
      shipmentId: 'SHP-06',
      routeId: 'RTE-02',
      driverId: 'DRV-01',
      truckId: 'TRK-01',
      status: JourneyStatus.completed,
      progressPct: 100,
      speedKph: 0,
      clockMultiplier: 1,
      trackingActive: false,
      offRoute: false,
      sequence: 96,
      updatedAt: _ago(days: 18),
      startedAt: _ago(days: 18, hours: 4),
      endedAt: _ago(days: 18),
    ),
  ]);
}

void _seedOversight(MockDatabase db) {
  db.alerts.addAll([
    Alert(
      id: 'ALT-01',
      title: 'Shipment SHP-01 is running behind the demo schedule',
      description: 'The simulated truck TRK-01 is about 20 minutes behind its planned progress on route RTE-01.',
      category: AlertCategory.delay,
      severity: AlertSeverity.medium,
      status: AlertStatus.open,
      entityType: 'shipment',
      entityId: 'SHP-01',
      organizationIds: const ['ORG-W01', 'ORG-D01', 'ORG-M01'],
      driverIds: const ['DRV-01'],
      stateCode: 'MH',
      raisedAt: _ago(minutes: 25),
      dedupeKey: 'delay:SHP-01',
    ),
    Alert(
      id: 'ALT-02',
      title: 'Humidity above illustrative limit in ambient store',
      description: 'Simulated sensor DEV-W01-AMB reports 63 % RH; the illustrative limit for this storage profile is 60 % RH.',
      category: AlertCategory.storage,
      severity: AlertSeverity.medium,
      status: AlertStatus.open,
      entityType: 'facility',
      entityId: 'FAC-W01',
      organizationIds: const ['ORG-W01'],
      stateCode: 'MH',
      raisedAt: _ago(minutes: 40),
      dedupeKey: 'storage:DEV-W01-AMB:humidity',
    ),
    Alert(
      id: 'ALT-03',
      title: 'Batch BAT-04 expires within 60 days',
      description: 'Batch TRM-2512-Z expires on 20 Jan 2027. Prefer it first when selecting stock (FEFO).',
      category: AlertCategory.expiry,
      severity: AlertSeverity.low,
      status: AlertStatus.open,
      entityType: 'batch',
      entityId: 'BAT-04',
      organizationIds: const ['ORG-D01', 'ORG-P01', 'ORG-M01'],
      stateCode: 'KA',
      raisedAt: _ago(days: 1),
      dedupeKey: 'expiry:BAT-04',
    ),
    Alert(
      id: 'ALT-04',
      title: 'Batch BAT-03 has not been dispatched',
      description: 'Batch ALP-2611-C was created 6 days ago and has not been sent to a warehouse yet.',
      category: AlertCategory.pendingDispatch,
      severity: AlertSeverity.low,
      status: AlertStatus.open,
      entityType: 'batch',
      entityId: 'BAT-03',
      organizationIds: const ['ORG-M01'],
      stateCode: 'MH',
      raisedAt: _ago(hours: 8),
      dedupeKey: 'pending_dispatch:BAT-03',
    ),
    Alert(
      id: 'ALT-05',
      title: 'Sensor DEV-D01-AMB has not reported recently',
      description: 'No simulated heartbeat for 48 minutes. The last known value is kept; the device is marked stale.',
      category: AlertCategory.device,
      severity: AlertSeverity.low,
      status: AlertStatus.acknowledged,
      entityType: 'device',
      entityId: 'DEV-D01-AMB',
      organizationIds: const ['ORG-D01'],
      stateCode: 'KA',
      raisedAt: _ago(minutes: 33),
      dedupeKey: 'stale:DEV-D01-AMB',
    ),
    Alert(
      id: 'ALT-06',
      title: 'Licence for Gujarat Demo Formulations expires in 20 days',
      description: 'Demo manufacturing licence DEMO-MFG-LIC-0102 expires soon. Renewal evidence has not been submitted.',
      category: AlertCategory.certificate,
      severity: AlertSeverity.medium,
      status: AlertStatus.open,
      entityType: 'document',
      entityId: 'DOC-06',
      organizationIds: const ['ORG-M02'],
      stateCode: 'GJ',
      raisedAt: _ago(days: 2),
      dedupeKey: 'certificate:DOC-06',
    ),
    Alert(
      id: 'ALT-07',
      title: 'Duplicate carton scan rejected during receipt',
      description: 'During receipt of SHP-05 carton PKG-025 was scanned twice; the duplicate was rejected and stock was counted once.',
      category: AlertCategory.scanMismatch,
      severity: AlertSeverity.low,
      status: AlertStatus.resolved,
      entityType: 'shipment',
      entityId: 'SHP-05',
      organizationIds: const ['ORG-W01', 'ORG-D01'],
      driverIds: const ['DRV-01'],
      stateCode: 'KA',
      raisedAt: DateTime.utc(2026, 1, 10, 9),
      dedupeKey: 'scan:SHP-05:PKG-025',
    ),
    Alert(
      id: 'ALT-08',
      title: 'Dispensing blocked: quantity exceeds prescription',
      description: 'A requested quantity was larger than the remaining authorised amount on a fictional prescription. Dispensing was blocked. Patient details are restricted.',
      category: AlertCategory.prescription,
      severity: AlertSeverity.high,
      status: AlertStatus.open,
      entityType: 'prescription',
      entityId: 'RX-03',
      organizationIds: const ['ORG-P01'],
      stateCode: 'KA',
      raisedAt: _ago(hours: 3),
      dedupeKey: 'rx_quantity:RX-03',
    ),
    Alert(
      id: 'ALT-09',
      title: 'Route deviation reported for a Chennai delivery',
      description: 'A simulated truck left its planned route for 6 minutes before returning. Flags are not proof of misconduct.',
      category: AlertCategory.routeDeviation,
      severity: AlertSeverity.medium,
      status: AlertStatus.resolved,
      entityType: 'shipment',
      entityId: 'SHP-D02-07',
      organizationIds: const ['ORG-D02'],
      stateCode: 'TN',
      raisedAt: _ago(days: 5),
      dedupeKey: 'route:SHP-D02-07',
    ),
    Alert(
      id: 'ALT-10',
      title: 'Pharmacy registration awaiting documents',
      description: 'Capital Demo Pharmacy registered but has not uploaded its retail licence.',
      category: AlertCategory.certificate,
      severity: AlertSeverity.low,
      status: AlertStatus.open,
      entityType: 'organization',
      entityId: 'ORG-P02',
      organizationIds: const ['ORG-P02'],
      stateCode: 'DL',
      raisedAt: _ago(days: 3),
      dedupeKey: 'certificate:ORG-P02',
    ),
  ]);

  db.documents.addAll([
    DocumentRecord(
      id: 'DOC-01',
      ownerId: 'ORG-M01',
      type: 'GMP certificate',
      number: 'DEMO-GMP-0101',
      status: DocumentStatus.underReview,
      submittedAt: _ago(days: 12),
      expiresAt: DateTime.utc(2028, 3, 31),
    ),
    DocumentRecord(
      id: 'DOC-02',
      ownerId: 'ORG-M01',
      type: 'Manufacturing licence',
      number: 'DEMO-MFG-LIC-0101',
      status: DocumentStatus.submitted,
      submittedAt: _ago(days: 12),
      expiresAt: DateTime.utc(2029, 6, 30),
    ),
    DocumentRecord(
      id: 'DOC-03',
      ownerId: 'ORG-W01',
      type: 'Storage / wholesale licence',
      number: 'DEMO-WH-LIC-0201',
      status: DocumentStatus.submitted,
      submittedAt: _ago(days: 10),
      expiresAt: DateTime.utc(2028, 12, 31),
    ),
    DocumentRecord(
      id: 'DOC-04',
      ownerId: 'ORG-D01',
      type: 'Wholesale drug licence',
      number: 'DEMO-WS-LIC-0301',
      status: DocumentStatus.submitted,
      submittedAt: _ago(days: 9),
      expiresAt: DateTime.utc(2028, 9, 30),
    ),
    DocumentRecord(
      id: 'DOC-05',
      ownerId: 'ORG-P01',
      type: 'Retail drug licence',
      number: 'DEMO-RT-LIC-0401',
      status: DocumentStatus.underReview,
      submittedAt: _ago(days: 7),
      expiresAt: DateTime.utc(2028, 7, 31),
    ),
    DocumentRecord(
      id: 'DOC-06',
      ownerId: 'ORG-M02',
      type: 'Manufacturing licence',
      number: 'DEMO-MFG-LIC-0102',
      status: DocumentStatus.submitted,
      submittedAt: DateTime.utc(2024, 12, 1),
      expiresAt: _ahead(days: 20),
    ),
    DocumentRecord(
      id: 'DOC-07',
      ownerId: 'DRV-01',
      type: 'Driving licence (demo reference)',
      number: 'DEMO-DL-0001',
      status: DocumentStatus.submitted,
      submittedAt: _ago(days: 30),
      expiresAt: DateTime.utc(2030, 2, 28),
    ),
  ]);

  db.sensors.addAll([
    SensorReading(
      deviceId: 'DEV-W01-AMB',
      label: 'Ambient store – Bhiwandi',
      temperatureC: 22.4,
      humidityPct: 63,
      heartbeatAt: _ago(minutes: 1),
      storageProfileId: 'SP-AMB',
      facilityId: 'FAC-W01',
    ),
    SensorReading(
      deviceId: 'DEV-W01-COLD',
      label: 'Cold room – Bhiwandi',
      temperatureC: 5.1,
      humidityPct: 48,
      heartbeatAt: _ago(minutes: 1),
      storageProfileId: 'SP-COLD',
      facilityId: 'FAC-W01',
    ),
    SensorReading(
      deviceId: 'DEV-TRK-01',
      label: 'Truck TRK-01 cargo box',
      temperatureC: 21.8,
      humidityPct: 55,
      heartbeatAt: _ago(minutes: 2),
      storageProfileId: 'SP-AMB',
      shipmentId: 'SHP-01',
    ),
    SensorReading(
      deviceId: 'DEV-D01-AMB',
      label: 'Ambient store – Bengaluru',
      temperatureC: 24.1,
      humidityPct: 52,
      heartbeatAt: _ago(minutes: 48),
      storageProfileId: 'SP-AMB',
      facilityId: 'FAC-D01',
    ),
  ]);

  db.dispensing.addAll([
    DispensingRecord(
      id: 'DSP-01',
      pharmacyOrgId: 'ORG-P01',
      batchId: 'BAT-04',
      productId: 'PRD-01',
      units: 10,
      dispensedAt: _ago(days: 16),
      prescriptionRef: 'RX-01',
      identityMode: 'simulated',
    ),
    DispensingRecord(
      id: 'DSP-02',
      pharmacyOrgId: 'ORG-P01',
      batchId: 'BAT-04',
      productId: 'PRD-01',
      units: 6,
      dispensedAt: _ago(days: 12),
      prescriptionRef: 'RX-02',
      identityMode: 'simulated',
    ),
    DispensingRecord(
      id: 'DSP-03',
      pharmacyOrgId: 'ORG-P01',
      batchId: 'BAT-04',
      productId: 'PRD-01',
      units: 8,
      dispensedAt: _ago(days: 7),
      prescriptionRef: 'RX-01',
      identityMode: 'simulated',
    ),
    DispensingRecord(
      id: 'DSP-04',
      pharmacyOrgId: 'ORG-P01',
      batchId: 'BAT-04',
      productId: 'PRD-01',
      units: 6,
      dispensedAt: _ago(days: 2),
      prescriptionRef: 'RX-02',
      identityMode: 'simulated',
    ),
  ]);

  db.activity.addAll([
    ActivityEvent(
      id: 'EVT-01',
      actorLabel: 'Sentinel Demo Pharmaceuticals',
      action: 'Dispatched batch BAT-04 (4 cartons) to Bhiwandi Storage Hub',
      entityType: 'shipment',
      entityId: 'SHP-04',
      occurredAt: DateTime.utc(2025, 12, 14),
      organizationIds: const ['ORG-M01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-02',
      actorLabel: 'Western Demo Storage Hub',
      action: 'Confirmed receipt of BAT-04 (4 cartons)',
      entityType: 'shipment',
      entityId: 'SHP-04',
      occurredAt: DateTime.utc(2025, 12, 15, 7),
      organizationIds: const ['ORG-M01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-03',
      actorLabel: 'Deccan Demo Distributors',
      action: 'Confirmed receipt of SHP-05 (4 cartons of BAT-04)',
      entityType: 'shipment',
      entityId: 'SHP-05',
      occurredAt: DateTime.utc(2026, 1, 10, 9),
      organizationIds: const ['ORG-W01', 'ORG-D01', 'ORG-M01'],
      driverIds: const ['DRV-01'],
    ),
    ActivityEvent(
      id: 'EVT-04',
      actorLabel: 'Western Demo Storage Hub',
      action: 'Confirmed receipt of BAT-01 (12 cartons)',
      entityType: 'shipment',
      entityId: 'SHP-03',
      occurredAt: DateTime.utc(2026, 10, 8, 6),
      organizationIds: const ['ORG-M01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-05',
      actorLabel: 'Demo Community Pharmacy',
      action: 'Confirmed receipt of SHP-06 (1 carton of BAT-04)',
      entityType: 'shipment',
      entityId: 'SHP-06',
      occurredAt: _ago(days: 18),
      organizationIds: const ['ORG-D01', 'ORG-P01', 'ORG-M01'],
      driverIds: const ['DRV-01'],
    ),
    ActivityEvent(
      id: 'EVT-06',
      actorLabel: 'Demo Community Pharmacy',
      action: 'Recorded 6 units dispensed (simulated identity check)',
      entityType: 'dispensing',
      entityId: 'DSP-04',
      occurredAt: _ago(days: 2),
      organizationIds: const ['ORG-P01'],
    ),
    ActivityEvent(
      id: 'EVT-07',
      actorLabel: 'Sentinel Demo Pharmaceuticals',
      action: 'Created batch BAT-02 (6 cartons, insulin glargine)',
      entityType: 'batch',
      entityId: 'BAT-02',
      occurredAt: _ago(days: 8),
      organizationIds: const ['ORG-M01'],
    ),
    ActivityEvent(
      id: 'EVT-08',
      actorLabel: 'Sentinel Demo Pharmaceuticals',
      action: 'Created batch BAT-03 (5 cartons, alprazolam)',
      entityType: 'batch',
      entityId: 'BAT-03',
      occurredAt: _ago(days: 6),
      organizationIds: const ['ORG-M01'],
    ),
    ActivityEvent(
      id: 'EVT-09',
      actorLabel: 'Deccan Demo Distributors',
      action: 'Requested 600 units of Tramadol 50 mg (ORD-01)',
      entityType: 'order',
      entityId: 'ORD-01',
      occurredAt: _ago(days: 2),
      organizationIds: const ['ORG-D01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-10',
      actorLabel: 'Western Demo Storage Hub',
      action: 'Accepted ORD-01 and reserved 6 cartons (FEFO)',
      entityType: 'order',
      entityId: 'ORD-01',
      occurredAt: _ago(days: 1, hours: 20),
      organizationIds: const ['ORG-D01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-11',
      actorLabel: 'Western Demo Storage Hub',
      action: 'Broadcast transport request TRQ-01 for 6 cartons',
      entityType: 'transport_request',
      entityId: 'TRQ-01',
      occurredAt: _ago(days: 1, hours: 19),
      organizationIds: const ['ORG-W01', 'ORG-D01'],
      driverIds: const ['DRV-01'],
    ),
    ActivityEvent(
      id: 'EVT-12',
      actorLabel: 'Imran Shaikh (demo driver)',
      action: 'Accepted 4 cartons of TRQ-01 with truck TRK-01',
      entityType: 'allocation',
      entityId: 'ALC-01',
      occurredAt: _ago(days: 1, hours: 18),
      organizationIds: const ['ORG-W01', 'ORG-D01'],
      driverIds: const ['DRV-01'],
    ),
    ActivityEvent(
      id: 'EVT-13',
      actorLabel: 'Sentinel Demo Pharmaceuticals',
      action: 'Dispatched batch BAT-02 (6 cartons) to Bhiwandi Storage Hub',
      entityType: 'shipment',
      entityId: 'SHP-02',
      occurredAt: _ago(hours: 22),
      organizationIds: const ['ORG-M01', 'ORG-W01'],
    ),
    ActivityEvent(
      id: 'EVT-14',
      actorLabel: 'Demo Community Pharmacy',
      action: 'Requested 200 units of Tramadol 50 mg (ORD-03)',
      entityType: 'order',
      entityId: 'ORD-03',
      occurredAt: _ago(hours: 20),
      organizationIds: const ['ORG-P01', 'ORG-D01'],
    ),
    ActivityEvent(
      id: 'EVT-15',
      actorLabel: 'Imran Shaikh (demo driver)',
      action: 'Scanned 4 cartons and started journey JRN-01',
      entityType: 'journey',
      entityId: 'JRN-01',
      occurredAt: _ago(hours: 1, minutes: 35),
      organizationIds: const ['ORG-W01', 'ORG-D01', 'ORG-M01'],
      driverIds: const ['DRV-01'],
    ),
    ActivityEvent(
      id: 'EVT-16',
      actorLabel: 'Coromandel Demo Distributors',
      action: 'Requested 300 units of Tramadol 50 mg (ORD-05)',
      entityType: 'order',
      entityId: 'ORD-05',
      occurredAt: _ago(hours: 6),
      organizationIds: const ['ORG-D02', 'ORG-W01'],
    ),
  ]);

  db.notifications.addAll([
    AppNotification(
      id: 'NTF-01',
      recipientUid: 'USR-M01',
      message: 'Batch BAT-03 is waiting to be dispatched.',
      targetRoute: '/manufacturer/alerts',
      read: false,
      createdAt: _ago(hours: 8),
      alertId: 'ALT-04',
    ),
    AppNotification(
      id: 'NTF-02',
      recipientUid: 'USR-M01',
      message: 'The warehouse has not yet confirmed receipt of BAT-02.',
      targetRoute: '/manufacturer/transport',
      read: false,
      createdAt: _ago(hours: 4),
    ),
    AppNotification(
      id: 'NTF-03',
      recipientUid: 'USR-M01',
      message: 'Your GMP certificate DOC-01 is waiting for review.',
      targetRoute: '/manufacturer/documents',
      read: true,
      createdAt: _ago(days: 12),
    ),
    AppNotification(
      id: 'NTF-04',
      recipientUid: 'USR-W01',
      message: 'Incoming shipment SHP-02 (6 cartons of insulin) is on the way.',
      targetRoute: '/warehouse/incoming',
      read: false,
      createdAt: _ago(hours: 22),
    ),
    AppNotification(
      id: 'NTF-05',
      recipientUid: 'USR-W01',
      message: 'Humidity in the ambient store is above the illustrative limit.',
      targetRoute: '/warehouse/sensors',
      read: false,
      createdAt: _ago(minutes: 40),
      alertId: 'ALT-02',
    ),
    AppNotification(
      id: 'NTF-06',
      recipientUid: 'USR-W01',
      message: 'TRQ-01 still needs a driver for 2 cartons.',
      targetRoute: '/warehouse/transport',
      read: true,
      createdAt: _ago(days: 1, hours: 18),
    ),
    AppNotification(
      id: 'NTF-07',
      recipientUid: 'USR-DRV01',
      message:
          'Journey JRN-01 is active. Deliver 4 cartons to Bengaluru Depot.',
      targetRoute: '/driver/journeys',
      read: false,
      createdAt: _ago(hours: 1, minutes: 35),
    ),
    AppNotification(
      id: 'NTF-08',
      recipientUid: 'USR-DRV01',
      message: 'Transport request TRQ-01 still has 2 cartons open.',
      targetRoute: '/driver/requests',
      read: true,
      createdAt: _ago(days: 1, hours: 18),
    ),
    AppNotification(
      id: 'NTF-09',
      recipientUid: 'USR-D01',
      message: 'Shipment SHP-01 (4 cartons) is on the way to your depot.',
      targetRoute: '/distributor/incoming',
      read: false,
      createdAt: _ago(hours: 1, minutes: 35),
    ),
    AppNotification(
      id: 'NTF-10',
      recipientUid: 'USR-D01',
      message: 'New pharmacy request ORD-03 is waiting for your decision.',
      targetRoute: '/distributor/sales',
      read: false,
      createdAt: _ago(hours: 20),
    ),
    AppNotification(
      id: 'NTF-11',
      recipientUid: 'USR-D01',
      message: 'Batch BAT-04 expires within 60 days.',
      targetRoute: '/distributor/alerts',
      read: true,
      createdAt: _ago(days: 1),
      alertId: 'ALT-03',
    ),
    AppNotification(
      id: 'NTF-12',
      recipientUid: 'USR-P01',
      message: 'Your request ORD-03 is waiting for the distributor.',
      targetRoute: '/pharmacy/orders',
      read: false,
      createdAt: _ago(hours: 20),
    ),
    AppNotification(
      id: 'NTF-13',
      recipientUid: 'USR-P01',
      message: 'A dispensing attempt was blocked: quantity exceeded the prescription.',
      targetRoute: '/pharmacy/alerts',
      read: false,
      createdAt: _ago(hours: 3),
      alertId: 'ALT-08',
    ),
    AppNotification(
      id: 'NTF-14',
      recipientUid: 'USR-R01',
      message: 'High-severity alert ALT-08 needs human review.',
      targetRoute: '/regulator/alerts',
      read: false,
      createdAt: _ago(hours: 3),
      alertId: 'ALT-08',
    ),
    AppNotification(
      id: 'NTF-15',
      recipientUid: 'USR-R01',
      message: 'Two documents are waiting for review.',
      targetRoute: '/regulator/documents',
      read: false,
      createdAt: _ago(days: 7),
    ),
    AppNotification(
      id: 'NTF-16',
      recipientUid: 'USR-R01',
      message: 'Licence DOC-06 (Gujarat Demo Formulations) expires in 20 days.',
      targetRoute: '/regulator/organizations',
      read: true,
      createdAt: _ago(days: 2),
      alertId: 'ALT-06',
    ),
  ]);
}
