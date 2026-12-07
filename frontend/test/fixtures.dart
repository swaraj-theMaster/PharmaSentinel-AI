import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';

/// Viewer for a demo email (main six or extra drivers).
Viewer viewerByEmail(String email) => Viewer.fromUser(
  [...demoUsers, ...extraDemoDrivers].firstWhere((u) => u.email == email),
);

Viewer roleViewer(UserRole role) =>
    Viewer.fromUser(demoUsers.firstWhere((u) => u.role == role));

final manufacturer = roleViewer(UserRole.manufacturer);
final warehouse = roleViewer(UserRole.warehouse);
final distributor = roleViewer(UserRole.distributor);
final regulator = roleViewer(UserRole.regulator);
final pharmacy = roleViewer(UserRole.pharmacy);
final driver1 = roleViewer(UserRole.driver); // busy with SHP-01
final driver2 = viewerByEmail('driver2@demo.example'); // cap 6, ambient
final driver3 = viewerByEmail('driver3@demo.example'); // cap 4, refrigerated
final driver4 = viewerByEmail('driver4@demo.example'); // cap 2, ambient
final driver5 = viewerByEmail('driver5@demo.example'); // cap 20, refrigerated
final driver6 = viewerByEmail('driver6@demo.example'); // off duty

int _n = 0;
String key([String p = 'test']) => '$p-${_n++}';

/// Adds [count] reserved cartons of a new PRD-01 batch at the warehouse, an
/// accepted order and an open transport request (`TRQ-90`) offering them, plus
/// [truckCapacities.length] eligible drivers `DRV-9x` with those capacities.
/// Returns the database and the driver viewers in order.
(MockDatabase, List<Viewer>) fifoScenario({
  int count = 100,
  required List<int> truckCapacities,
}) {
  final db = MockDatabase.seed();
  const batchId = 'BAT-90';
  db.batches.add(
    Batch(
      id: batchId,
      productId: 'PRD-01',
      manufacturerId: 'ORG-M01',
      batchNumber: 'FIFO-DEMO-100',
      manufacturedAt: DateTime.utc(2026, 9, 1),
      expiresAt: DateTime.utc(2028, 8, 31),
      totalUnits: count * 100,
      cartonCount: count,
      status: BatchStatus.atWarehouse,
    ),
  );
  final ids = [
    for (var i = 1; i <= count; i++) 'PKG-9${i.toString().padLeft(3, '0')}',
  ];
  for (final id in ids) {
    db.packages.add(
      Package(
        id: id,
        batchId: batchId,
        qrId: 'QR-$id',
        initialUnits: 100,
        remainingUnits: 100,
        ownerOrgId: 'ORG-W01',
        custodianType: CustodianType.facility,
        custodianId: 'FAC-W01',
        state: PackageState.reserved,
      ),
    );
  }
  db.orders.add(
    Order(
      id: 'ORD-90',
      buyerOrgId: 'ORG-D01',
      sellerOrgId: 'ORG-W01',
      destinationFacilityId: 'FAC-D01',
      status: OrderStatus.accepted,
      requestedAt: DateTime.utc(2026, 11, 27),
      requestedBy: 'USR-D01',
      items: [
        OrderItem(
          productId: 'PRD-01',
          requestedUnits: count * 100,
          approvedUnits: count * 100,
          receivedUnits: 0,
        ),
      ],
    ),
  );
  db.reservations.add(
    Reservation(
      id: 'RSV-90',
      orderId: 'ORD-90',
      facilityId: 'FAC-W01',
      packageIds: ids,
      units: count * 100,
      status: 'active',
      createdAt: DateTime.utc(2026, 11, 27),
      createdBy: 'USR-W01',
    ),
  );
  db.transportRequests.add(
    TransportRequest(
      id: 'TRQ-90',
      orderId: 'ORD-90',
      sourceFacilityId: 'FAC-W01',
      destinationFacilityId: 'FAC-D01',
      totalCartons: count,
      remainingCartons: count,
      status: TransportRequestStatus.open,
      createdAt: DateTime.utc(2026, 11, 27),
      packageIds: ids,
    ),
  );
  final viewers = <Viewer>[];
  for (var i = 0; i < truckCapacities.length; i++) {
    final n = 91 + i;
    final user = AppUser(
      uid: 'USR-DRV$n',
      role: UserRole.driver,
      displayName: 'Scenario driver $n',
      email: 'driver$n@scenario.example',
      status: AccountStatus.active,
      driverId: 'DRV-$n',
    );
    db.users.add(user);
    db.drivers.add(
      Driver(
        id: 'DRV-$n',
        userId: user.uid,
        displayName: user.displayName,
        demoLicenseRef: 'DEMO-DL-00$n',
        verificationStatus: DocumentStatus.submitted,
        available: true,
        truckId: 'TRK-$n',
      ),
    );
    db.trucks.add(
      Truck(
        id: 'TRK-$n',
        driverId: 'DRV-$n',
        registrationNo: 'MH-90-DEMO-00$n',
        vehicleType: 'Scenario truck',
        capacityCartons: truckCapacities[i],
        available: true,
      ),
    );
    viewers.add(Viewer.fromUser(user));
  }
  return (db, viewers);
}

/// Adds FEFO test stock of PRD-01 at the warehouse: an earlier-expiring batch
/// (2 available cartons + 1 held), an expired batch (1 carton) and an opened
/// carton. BAT-01 (exp 2028-10-04) already has 6 available cartons.
MockDatabase fefoScenario() {
  final db = MockDatabase.seed();
  Batch batch(String id, DateTime expires) => Batch(
    id: id,
    productId: 'PRD-01',
    manufacturerId: 'ORG-M01',
    batchNumber: 'FEFO-$id',
    manufacturedAt: DateTime.utc(2025, 6, 1),
    expiresAt: expires,
    totalUnits: 300,
    cartonCount: 3,
    status: BatchStatus.atWarehouse,
  );
  Package pkg(
    String id,
    String batchId,
    PackageState state, {
    int left = 100,
  }) => Package(
    id: id,
    batchId: batchId,
    qrId: 'QR-$id',
    initialUnits: 100,
    remainingUnits: left,
    ownerOrgId: 'ORG-W01',
    custodianType: CustodianType.facility,
    custodianId: 'FAC-W01',
    state: state,
  );
  db.batches
    ..add(batch('BAT-81', DateTime.utc(2027, 2, 1))) // earliest valid
    ..add(batch('BAT-82', DateTime.utc(2026, 11, 1))); // already expired
  db.packages.addAll([
    pkg('PKG-811', 'BAT-81', PackageState.available),
    pkg('PKG-812', 'BAT-81', PackageState.available),
    pkg('PKG-813', 'BAT-81', PackageState.held),
    pkg('PKG-814', 'BAT-81', PackageState.available, left: 40), // opened
    pkg('PKG-821', 'BAT-82', PackageState.available), // batch expired
  ]);
  return db;
}
