import 'enums.dart';

/// Blueprint collection `storage_profiles` (illustrative limits only).
class StorageProfile {
  const StorageProfile({
    required this.id,
    required this.label,
    required this.minTempC,
    required this.maxTempC,
    required this.minHumidityPct,
    required this.maxHumidityPct,
  });

  final String id;
  final String label;
  final double minTempC;
  final double maxTempC;
  final double minHumidityPct;
  final double maxHumidityPct;
}

/// Blueprint collection `products`.
class Product {
  const Product({
    required this.id,
    required this.manufacturerId,
    required this.name,
    required this.category,
    required this.strength,
    required this.form,
    required this.shelfLifeDays,
    required this.prescriptionRequired,
    required this.storageProfileId,
  });

  final String id;
  final String manufacturerId;
  final String name;
  final String category;
  final String strength;
  final String form;
  final int shelfLifeDays;
  final bool prescriptionRequired;
  final String storageProfileId;
}

/// Blueprint collection `batches`. A batch contains several uniquely
/// identified cartons ([Package]); do not confuse batches, units and cartons.
class Batch {
  const Batch({
    required this.id,
    required this.productId,
    required this.manufacturerId,
    required this.batchNumber,
    required this.manufacturedAt,
    required this.expiresAt,
    required this.totalUnits,
    required this.cartonCount,
    required this.status,
    this.plannedWarehouseFacilityId,
    this.ledgerStatus = LedgerStatus.notIntegrated,
    this.ledgerTxRef,
    this.createdAt,
    this.createdBy,
  });

  final String id;
  final String productId;
  final String manufacturerId;
  final String batchNumber;
  final DateTime manufacturedAt;
  final DateTime expiresAt;
  final int totalUnits;
  final int cartonCount;
  final BatchStatus status;
  final String? plannedWarehouseFacilityId;
  final LedgerStatus ledgerStatus;

  /// Always null until Stage 8. Never fabricate transaction hashes.
  final String? ledgerTxRef;

  /// When the record was created in the system (UTC). Null for older seed
  /// records, which only know their manufacturing date.
  final DateTime? createdAt;

  /// `uid` of the user who created the batch.
  final String? createdBy;

  /// Opaque value encoded in the batch QR code (no secrets, no personal data).
  String get qrPayload => id;

  bool isExpiredAt(DateTime now) => !expiresAt.isAfter(now);

  Batch copyWith({BatchStatus? status}) => Batch(
    id: id,
    productId: productId,
    manufacturerId: manufacturerId,
    batchNumber: batchNumber,
    manufacturedAt: manufacturedAt,
    expiresAt: expiresAt,
    totalUnits: totalUnits,
    cartonCount: cartonCount,
    status: status ?? this.status,
    plannedWarehouseFacilityId: plannedWarehouseFacilityId,
    ledgerStatus: ledgerStatus,
    ledgerTxRef: ledgerTxRef,
    createdAt: createdAt,
    createdBy: createdBy,
  );
}

enum CustodianType { facility, driver, shipment }

/// Blueprint collection `packages` – one standardized carton.
class Package {
  const Package({
    required this.id,
    required this.batchId,
    required this.qrId,
    required this.initialUnits,
    required this.remainingUnits,
    required this.ownerOrgId,
    required this.custodianType,
    required this.custodianId,
    required this.state,
  });

  final String id;
  final String batchId;
  final String qrId;
  final int initialUnits;
  final int remainingUnits;

  /// Legal owner. Ownership and physical custody are distinct.
  final String ownerOrgId;
  final CustodianType custodianType;

  /// Facility ID, driver ID or shipment ID depending on [custodianType].
  final String custodianId;
  final PackageState state;

  /// A carton is "full" when nothing has been taken out of it. Only full,
  /// sealed cartons travel between facilities.
  bool get isFull => remainingUnits == initialUnits;

  Package copyWith({
    String? ownerOrgId,
    CustodianType? custodianType,
    String? custodianId,
    PackageState? state,
  }) => Package(
    id: id,
    batchId: batchId,
    qrId: qrId,
    initialUnits: initialUnits,
    remainingUnits: remainingUnits,
    ownerOrgId: ownerOrgId ?? this.ownerOrgId,
    custodianType: custodianType ?? this.custodianType,
    custodianId: custodianId ?? this.custodianId,
    state: state ?? this.state,
  );
}

/// Derived (never stored) inventory line for one batch at one facility.
/// Blueprint: inventory is derived/reconciled from packages.
class InventoryLine {
  const InventoryLine({
    required this.facilityId,
    required this.batch,
    required this.product,
    required this.availableUnits,
    required this.reservedUnits,
    required this.heldUnits,
    required this.expiredUnits,
    required this.cartons,
  });

  final String facilityId;
  final Batch batch;
  final Product product;
  final int availableUnits;
  final int reservedUnits;
  final int heldUnits;
  final int expiredUnits;
  final int cartons;

  int get totalUnits =>
      availableUnits + reservedUnits + heldUnits + expiredUnits;
}
