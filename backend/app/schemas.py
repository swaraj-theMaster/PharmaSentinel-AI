"""Pydantic request / response models (contract: docs/DATA_API_CONTRACTS.md §7).

Field names are the contract's camelCase names; enum values are the snake_case
wire strings. Response models ignore unknown keys, so only contract fields are
ever returned. Timestamps are ISO-8601 UTC.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Rec(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Req(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


ClientRequestId = Field(min_length=1, max_length=100, description="Idempotency key, unique per user per submission.")

# ============================================================== records


class OrganizationOut(Rec):
    id: str
    name: str
    type: str
    registrationRef: str
    stateCode: str
    city: str
    status: str


class FacilityOut(Rec):
    id: str
    organizationId: str
    name: str
    stateCode: str
    city: str
    capacityCartons: int


class DriverOut(Rec):
    id: str
    userId: Optional[str] = None
    displayName: str
    demoLicenseRef: str
    verificationStatus: str
    available: bool
    truckId: Optional[str] = None


class TruckOut(Rec):
    id: str
    driverId: str
    registrationNo: str
    vehicleType: str
    capacityCartons: int
    available: bool
    activeShipmentId: Optional[str] = None
    refrigerated: bool = False


class StorageProfileOut(Rec):
    id: str
    label: str
    minTempC: float
    maxTempC: float
    minHumidityPct: float
    maxHumidityPct: float


class ProductOut(Rec):
    id: str
    manufacturerId: str
    name: str
    category: str
    strength: str
    form: str
    shelfLifeDays: int
    prescriptionRequired: bool
    storageProfileId: str
    status: Optional[str] = None  # Stage 11 (seeded products: active)
    productCode: Optional[str] = None
    unitsPerCarton: Optional[int] = None
    specVersion: Optional[int] = None


class BatchOut(Rec):
    id: str
    productId: str
    manufacturerId: str
    batchNumber: str
    manufacturedAt: datetime
    expiresAt: datetime
    totalUnits: int
    cartonCount: int
    status: str
    plannedWarehouseFacilityId: Optional[str] = None
    qrPayload: str
    ledgerStatus: Literal["not_integrated"] = "not_integrated"
    ledgerTxRef: None = None
    createdAt: Optional[datetime] = None
    createdBy: Optional[str] = None
    productSpec: Optional[dict] = None  # Stage 11


class PackageOut(Rec):
    id: str
    batchId: str
    qrId: str
    initialUnits: int
    remainingUnits: int
    ownerOrgId: str
    custodianType: Literal["facility", "driver", "shipment"]
    custodianId: str
    state: str
    # Stage 7 (additive): unit accounting and the simulated quality hold
    dispensedUnits: Optional[int] = None
    openedAt: Optional[datetime] = None
    exhaustedAt: Optional[datetime] = None
    holdKind: Optional[str] = None
    holdReason: Optional[str] = None
    heldAt: Optional[datetime] = None
    holdShipmentId: Optional[str] = None
    holdAlertIds: list[str] = []
    holdDecision: Optional[dict] = None
    holdReleasedAt: Optional[datetime] = None
    # Stage 10 (additive): authorised demo hold from an investigation / quality-review flag
    holdCaseId: Optional[str] = None
    qualityReviewFlag: Optional[dict] = None
    # Stage 11 (additive): authorised loss disposition (original = remaining + dispensed + writtenOff)
    writtenOffUnits: Optional[int] = None
    writtenOffAt: Optional[datetime] = None
    lossDisposition: Optional[dict] = None


class OrderItemOut(Rec):
    productId: str
    requestedUnits: int
    approvedUnits: int
    receivedUnits: int
    writtenOffUnits: Optional[int] = None  # Stage 11


class OrderOut(Rec):
    id: str
    buyerOrgId: str
    sellerOrgId: str
    destinationFacilityId: str
    status: str
    requestedAt: datetime
    acceptedAt: Optional[datetime] = None
    requestedBy: str
    decidedBy: Optional[str] = None
    decisionNote: Optional[str] = None
    reservationId: Optional[str] = None
    items: list[OrderItemOut]
    completedAt: Optional[datetime] = None  # Stage 7
    lossUnits: Optional[int] = None  # Stage 11


class TransportRequestOut(Rec):
    id: str
    orderId: str
    sourceFacilityId: str
    destinationFacilityId: str
    totalCartons: int
    remainingCartons: int
    status: str
    createdAt: datetime
    packageIds: list[str] = []
    requiresColdChain: bool = False
    leg: str = "warehouse_to_distributor"


class AllocationOut(Rec):
    id: str
    requestId: str
    driverId: str
    truckId: str
    packageIds: list[str]
    acceptedAt: datetime
    idempotencyKey: str
    status: str
    pickedUpAt: Optional[datetime] = None  # Stage 5
    completedAt: Optional[datetime] = None  # Stage 7


class ShipmentOut(Rec):
    id: str
    leg: str
    sourceFacilityId: str
    destinationFacilityId: str
    status: str
    packageIds: list[str]
    receivedPackageIds: list[str] = []
    orderId: Optional[str] = None
    allocationId: Optional[str] = None
    driverId: Optional[str] = None
    truckId: Optional[str] = None
    dispatchedAt: Optional[datetime] = None
    expectedAt: Optional[datetime] = None
    receivedAt: Optional[datetime] = None
    createdBy: Optional[str] = None
    # Stage 5 (additive)
    pickupStartedAt: Optional[datetime] = None
    pickedUpAt: Optional[datetime] = None
    journeyId: Optional[str] = None
    arrivedAt: Optional[datetime] = None  # Stage 6
    receivedBy: Optional[str] = None  # Stage 7
    writtenOffPackageIds: Optional[list[str]] = None  # Stage 11
    lossCaseId: Optional[str] = None


class ReservationOut(Rec):
    id: str
    orderId: str
    facilityId: str
    packageIds: list[str]
    units: int
    status: str
    createdAt: datetime
    createdBy: str
    consumedPackageIds: list[str] = []  # Stage 7: cartons received so far (multi-truck orders)
    consumedAt: Optional[datetime] = None


class JourneyOut(Rec):
    id: str
    shipmentId: str
    routeId: Optional[str] = Field(default=None, description="null until the Stage 6 simulation assigns a route")
    driverId: str
    truckId: str
    status: str
    progressPct: float
    speedKph: float
    clockMultiplier: float
    trackingActive: bool
    offRoute: bool
    sequence: int
    updatedAt: datetime
    startedAt: Optional[datetime] = None
    endedAt: Optional[datetime] = None
    # Stage 5 (additive)
    allocationId: Optional[str] = None
    sourceFacilityId: Optional[str] = None
    destinationFacilityId: Optional[str] = None
    leg: Optional[str] = None
    pickedUpAt: Optional[datetime] = None
    simulated: Optional[bool] = None
    simulatorVersion: Optional[str] = None  # Stage 6
    arrivedAt: Optional[datetime] = None
    completedAt: Optional[datetime] = None  # Stage 7


class AlertOut(Rec):
    id: str
    title: str
    description: str
    category: str
    severity: str
    status: str
    entityType: str
    entityId: str
    organizationIds: list[str]
    driverIds: list[str] = []
    stateCode: str
    raisedAt: datetime
    dedupeKey: str
    conditionEndedAt: Optional[datetime] = None  # Stage 6: the condition ended; review status unchanged
    journeyId: Optional[str] = None
    ruleBased: Optional[bool] = None


class NotificationOut(Rec):
    id: str
    recipientUid: str
    message: str
    targetRoute: str
    read: bool
    createdAt: datetime
    alertId: Optional[str] = None


class ActivityEventOut(Rec):
    id: str
    actorLabel: str
    action: str
    entityType: str
    entityId: str
    occurredAt: datetime
    organizationIds: list[str]
    driverIds: list[str] = []


class DocumentOwnerOut(Rec):
    id: Optional[str] = None
    type: str
    name: str
    role: Optional[str] = None
    status: Optional[str] = None
    stateCode: Optional[str] = None


class DocumentOut(Rec):
    id: str
    ownerId: str
    type: str
    number: str
    status: str = Field(description="Canonical verification status (never 'verified' before Stage 9).")
    submittedAt: datetime
    expiresAt: datetime
    # Stage 4 (additive)
    typeCode: Optional[str] = None
    displayStatus: Optional[Literal["submitted", "under_review", "accepted_for_demo", "correction_requested",
                                    "rejected", "expired", "replaced"]] = None
    displayLabel: Optional[str] = None
    ownerType: Optional[str] = None
    issuingAuthority: Optional[str] = None
    issuedAt: Optional[datetime] = None
    hasFile: bool = False
    fileName: Optional[str] = None
    mimeType: Optional[str] = None
    sizeBytes: Optional[int] = None
    sha256: Optional[str] = None
    pages: Optional[int] = None
    uploadedAt: Optional[datetime] = None
    uploadedBy: Optional[str] = None
    uploadedByLabel: Optional[str] = None
    reviewDecision: Optional[Literal["accepted_for_demo", "correction_requested", "rejected"]] = None
    reviewRemarks: Optional[str] = None
    reviewedBy: Optional[str] = None
    reviewedByLabel: Optional[str] = None
    reviewedAt: Optional[datetime] = None
    reviewStartedAt: Optional[datetime] = None
    version: int = 1
    replacesDocumentId: Optional[str] = None
    replacedByDocumentId: Optional[str] = None
    verificationPolicy: str = "demo_policy_v1"
    verified: Literal[False] = False
    owner: Optional[DocumentOwnerOut] = None


class SensorReadingOut(Rec):
    deviceId: str
    label: str
    temperatureC: float
    humidityPct: float
    heartbeatAt: datetime
    storageProfileId: str
    facilityId: Optional[str] = None
    shipmentId: Optional[str] = None


class DispensingOut(Rec):
    id: str
    pharmacyOrgId: str
    batchId: str
    productId: str
    units: int
    dispensedAt: datetime
    prescriptionRef: str
    identityMode: str
    # Stage 7 (additive). patientId is shown only to the dispensing pharmacy; others get patientRef.
    packageId: Optional[str] = None
    patientId: Optional[str] = None
    patientRef: Optional[str] = None
    referralId: Optional[str] = None
    prescriptionId: Optional[str] = None
    identityConfirmationId: Optional[str] = None
    dispensingRef: Optional[str] = None
    dispensedBy: Optional[str] = None
    remainingCartonUnits: Optional[int] = None
    remainingPrescriptionUnits: Optional[int] = None
    dosageText: Optional[str] = None
    ledgerStatus: Literal["not_integrated"] = "not_integrated"
    ledgerTxRef: None = None


class UserOut(Rec):
    uid: str
    role: str
    displayName: str
    email: str
    status: Literal["pending", "active", "suspended"]
    organizationId: Optional[str] = None
    driverId: Optional[str] = None
    phone: Optional[str] = None
    isDemoAccount: bool = False


# ============================================================== shared


class EligibilityCheckOut(Rec):
    id: str
    label: str
    passed: bool
    detail: str


class EligibilityReportOut(Rec):
    policyId: Literal["demo_policy_v1"] = "demo_policy_v1"
    eligible: bool
    checks: list[EligibilityCheckOut]


class OkOut(Rec):
    ok: bool = True
    count: Optional[int] = None


# ============================================================== A. batches


class CreateBatchRequest(Req):
    clientRequestId: str = ClientRequestId
    productId: str = Field(default="", max_length=40)
    batchNumber: str = Field(default="", max_length=60)
    manufacturedOn: Optional[date] = None
    expiresOn: Optional[date] = None
    totalUnits: Optional[int] = None
    cartonUnits: list[int] = Field(default_factory=list, max_length=200)


class CreateBatchResponse(Rec):
    batch: BatchOut
    packages: list[PackageOut]
    productionFacilityId: str
    auditEventId: str


# ============================================================== B. dispatch


class DispatchCandidateOut(Rec):
    batch: BatchOut
    product: ProductOut
    cartonsAtPlant: list[PackageOut]


class DispatchOptionsOut(Rec):
    batches: list[DispatchCandidateOut]
    destinations: list[FacilityOut]


class DispatchRequest(Req):
    clientRequestId: str = ClientRequestId
    batchId: str = Field(max_length=40)
    destinationFacilityId: str = Field(max_length=40)
    packageIds: list[str] = Field(default_factory=list, max_length=200)


class DispatchResponse(Rec):
    shipment: ShipmentOut
    batchStatus: str
    batch: BatchOut  # additive (Stage 3): the batch after re-deriving its status


# ============================================================== C. receipt


class ScanAttemptOut(Rec):
    code: str
    outcome: Literal["accepted", "duplicate_scan", "already_received", "unexpected_carton", "unknown_code",
                     # Stage 5 pickup outcomes
                     "batch_code", "wrong_shipment", "carton_unavailable"]
    message: str
    at: datetime
    packageId: Optional[str] = None


class ScanSessionOut(Rec):
    shipmentId: str
    facilityId: str
    scannedPackageIds: list[str]
    attempts: list[ScanAttemptOut]


class RecordScanRequest(Req):
    shipmentId: Optional[str] = Field(default=None, max_length=40)
    code: str = Field(default="", max_length=80)


class ScanResultOut(Rec):
    attempt: ScanAttemptOut
    session: ScanSessionOut


class ReceiptLineOut(Rec):
    package: PackageOut
    batch: BatchOut
    scanned: bool


class ReceiptViewOut(Rec):
    shipment: ShipmentOut
    source: FacilityOut
    destination: FacilityOut
    expected: list[ReceiptLineOut]
    alreadyReceived: list[str]
    session: ScanSessionOut
    receivable: bool
    notReceivableReason: Optional[str] = None


class ConfirmReceiptRequest(Req):
    clientRequestId: str = ClientRequestId
    shipmentId: Optional[str] = Field(default=None, max_length=40)
    acceptPartial: bool = False
    note: Optional[str] = Field(default=None, max_length=500)


class ConfirmReceiptResponse(Rec):
    shipment: ShipmentOut
    receivedPackageIds: list[str]
    missingPackageIds: list[str]
    creditedUnits: int
    alertId: Optional[str] = None


# ============================================================== D. purchase


class ProductAvailabilityOut(Rec):
    product: ProductOut
    availableUnits: int
    availableCartons: int
    cartonSizes: list[int]


class SupplierOptionOut(Rec):
    organization: OrganizationOut
    facility: FacilityOut
    products: list[ProductAvailabilityOut]


class OrderQuoteOut(Rec):
    productId: str
    requestedUnits: int
    availableUnits: int
    lowerUnits: int
    lowerCartons: int
    higherUnits: Optional[int] = None
    higherCartons: Optional[int] = None
    exact: bool
    exceedsStock: bool


class PurchaseItem(Req):
    productId: str = Field(max_length=40)
    requestedUnits: int


class CreatePurchaseRequest(Req):
    clientRequestId: str = ClientRequestId
    sellerOrgId: str = Field(max_length=40)
    items: list[PurchaseItem] = Field(max_length=20)


class CreatePurchaseResponse(Rec):
    order: OrderOut


class OrderViewOut(Rec):
    order: OrderOut
    buyer: OrganizationOut
    seller: OrganizationOut
    destination: FacilityOut


# ============================================================== E. review


class PlannedCartonOut(Rec):
    packageId: str
    batchId: str
    batchNumber: str
    expiresAt: datetime
    units: int


class ExcludedCartonOut(Rec):
    packageId: str
    batchId: str
    reason: Literal["expired", "held", "reserved", "allocated", "opened", "not_available"]


class ReservationPlanOut(Rec):
    orderId: str
    productId: str
    facilityId: str
    requestedUnits: int
    plannedUnits: int
    outcome: Literal["full", "partial", "none"]
    cartons: list[PlannedCartonOut]
    eligibleUnits: int
    excluded: list[ExcludedCartonOut]


class ReviewOrderRequest(Req):
    clientRequestId: str = ClientRequestId
    orderId: Optional[str] = Field(default=None, max_length=40)
    decision: Literal["accept", "reject"]
    plannedPackageIds: list[str] = Field(default_factory=list, max_length=500)
    acceptPartial: bool = False
    reason: Optional[str] = Field(default=None, max_length=500)


class ReviewOrderResponse(Rec):
    order: OrderOut
    reservationId: Optional[str] = None
    transportRequestId: Optional[str] = None
    reservation: Optional[ReservationOut] = None  # additive (Stage 3)
    transportRequest: Optional[TransportRequestOut] = None  # additive (Stage 3)


# ============================================================== F. allocation


class AllocationViewOut(Rec):
    allocation: AllocationOut
    driverName: str
    truck: TruckOut


class TransportRequestViewOut(Rec):
    request: TransportRequestOut
    source: FacilityOut
    destination: FacilityOut
    allocations: list[AllocationViewOut]
    eligibility: Optional[EligibilityReportOut] = None
    offerCartons: Optional[int] = None


class AcceptTransportRequest(Req):
    clientRequestId: str = ClientRequestId
    requestId: Optional[str] = Field(default=None, max_length=40)


class AcceptTransportResponse(Rec):
    allocation: AllocationOut
    shipmentId: str
    allocatedCartons: int
    remainingCartons: int
    requestStatus: str
    shipment: ShipmentOut  # additive (Stage 3)
    request: TransportRequestOut  # additive (Stage 3)


class SetAvailabilityRequest(Req):
    available: bool


# ============================================================== read views


class ShipmentViewOut(Rec):
    shipment: ShipmentOut
    source: FacilityOut
    destination: FacilityOut
    batchIds: list[str]
    driver: Optional[DriverOut] = None
    truck: Optional[TruckOut] = None
    journey: Optional[JourneyOut] = None


class BatchTraceOut(Rec):
    batch: BatchOut
    product: ProductOut
    packages: list[PackageOut]
    shipments: list[ShipmentViewOut]
    events: list[ActivityEventOut]
    cartonsByLocation: dict[str, int]


class InventoryLineOut(Rec):
    facilityId: str
    batch: BatchOut
    product: ProductOut
    availableUnits: int
    reservedUnits: int
    heldUnits: int
    expiredUnits: int
    cartons: int
    # Stage 7 (additive)
    openedCartons: int = 0
    heldCartons: int = 0
    dispensedUnits: int = 0
    originalUnits: int = 0


class ManifestLineOut(Rec):
    package: PackageOut
    batch: BatchOut


class DriverWorkOut(Rec):
    driver: DriverOut
    truck: TruckOut
    openRequests: list[TransportRequestOut]
    active: Optional[ShipmentViewOut] = None
    history: list[ShipmentViewOut]
    eligibility: EligibilityReportOut
    manifest: list[ManifestLineOut]


class SensorViewOut(Rec):
    reading: SensorReadingOut
    profile: StorageProfileOut
    health: Literal["normal", "excursion", "stale"]


class KpiOut(Rec):
    id: str
    label: str
    value: str
    caption: str
    emphasis: Literal["neutral", "good", "attention", "critical"] = "neutral"


class ChartPointOut(Rec):
    label: str
    value: int


class DashboardOut(Rec):
    kpis: list[KpiOut]
    chartTitle: str
    chartUnit: str
    chart: list[ChartPointOut]


class StateActivityOut(Rec):
    stateCode: str
    stateName: str
    alertCount: int
    organizationCount: int


class ReferenceDataOut(Rec):
    organizations: list[OrganizationOut]
    facilities: list[FacilityOut]
    products: list[ProductOut]
    storageProfiles: list[StorageProfileOut]
    drivers: list[DriverOut]
    trucks: list[TruckOut]


class UpdateAlertRequest(Req):
    status: Literal["open", "acknowledged", "investigating", "resolved", "reopened"]


# ============================================================== auth / profile


class RegisterRequest(Req):
    displayName: str = Field(min_length=2, max_length=80)
    role: str
    phone: Optional[str] = Field(default=None, max_length=30)
    details: dict[str, str] = Field(default_factory=dict, max_length=20)


class UpdateProfileRequest(Req):
    displayName: str = Field(min_length=2, max_length=80)
    phone: Optional[str] = Field(default=None, max_length=30)


class DemoAccountOut(Rec):
    uid: str
    role: str
    displayName: str
    email: str
    status: str
    organizationId: Optional[str] = None
    driverId: Optional[str] = None
    isDemoAccount: bool = True
    group: str = "main"


class SystemStatusOut(Rec):
    service: str
    mode: Literal["emulator", "cloud"] = "emulator"
    projectId: Optional[str] = None      # Stage 13: hidden (None) in production - no config details publicly
    serverTime: datetime
    clock: str
    seedVersion: Optional[str] = None
    seedLoadedAt: Optional[datetime] = None
    emulators: dict[str, str]
    liveUpdates: str


# ============================================================== Stage 4: documents


class DocumentTypeOut(Rec):
    code: str
    label: str
    required: bool
    roles: list[str] = []


class VerificationInfoOut(Rec):
    policyId: str
    ocr: Literal["not_implemented"]
    registry: Literal["not_implemented"]
    verified: Literal[False]
    note: str


class DocumentDetailOut(Rec):
    document: DocumentOut
    owner: DocumentOwnerOut
    versions: list[DocumentOut]
    history: list[ActivityEventOut]
    verification: VerificationInfoOut
    canReview: bool
    canReplace: bool


class UploadDocumentResponse(Rec):
    document: DocumentOut
    auditEventId: str
    replacedDocumentId: Optional[str] = None


class ReviewDocumentRequest(Req):
    documentId: Optional[str] = None
    decision: Literal["accept_for_demo", "request_correction", "reject"]
    remarks: str = Field(default="", max_length=500)
    clientRequestId: str = ClientRequestId


class ReviewDocumentResponse(Rec):
    document: DocumentOut
    auditEventId: str
    alertId: Optional[str] = None


class ExpiryCheckOut(Rec):
    checkedAt: datetime
    expired: list[str]
    expiringSoon: list[str]
    alertsCreated: list[str]
    rule: str


# ============================================================== Stage 4: onboarding / applications


class OnboardingProfileRequest(Req):
    """Organisation roles: organizationName, registrationRef, stateCode, city, facilityName,
    capacityCartons. Driver: licenceRef, stateCode, truckRegistrationNo, vehicleType,
    capacityCartons, refrigerated. IDs are never accepted – the server creates and links them."""

    organizationName: Optional[str] = Field(default=None, max_length=80)
    registrationRef: Optional[str] = Field(default=None, max_length=40)
    stateCode: Optional[str] = Field(default=None, max_length=4)
    city: Optional[str] = Field(default=None, max_length=60)
    facilityName: Optional[str] = Field(default=None, max_length=80)
    capacityCartons: Optional[int] = None
    licenceRef: Optional[str] = Field(default=None, max_length=40)
    truckRegistrationNo: Optional[str] = Field(default=None, max_length=20)
    vehicleType: Optional[str] = Field(default=None, max_length=40)
    refrigerated: Optional[bool] = None


class ApplicationEventOut(Rec):
    at: datetime
    action: str
    by: Optional[str] = None
    byLabel: Optional[str] = None
    remarks: Optional[str] = None


class ApplicationOut(Rec):
    uid: str
    id: str
    role: str
    status: Literal["draft", "submitted", "correction_requested", "approved", "rejected"]
    statusLabel: str
    applicantName: str
    email: str
    organizationId: Optional[str] = None
    facilityId: Optional[str] = None
    driverId: Optional[str] = None
    truckId: Optional[str] = None
    details: dict = {}
    createdAt: datetime
    updatedAt: Optional[datetime] = None
    submittedAt: Optional[datetime] = None
    decidedAt: Optional[datetime] = None
    decidedBy: Optional[str] = None
    decidedByLabel: Optional[str] = None
    decisionRemarks: Optional[str] = None
    submissionCount: int = 0
    history: list[ApplicationEventOut] = []
    # summary fields (regulator lists)
    accountStatus: Optional[str] = None
    ownerName: Optional[str] = None
    requiredDocuments: Optional[int] = None
    acceptedDocuments: Optional[int] = None
    documentsToReview: Optional[int] = None


class ChecklistItemOut(Rec):
    typeCode: str
    label: str
    required: bool
    state: str
    uploaded: bool
    accepted: bool
    document: Optional[DocumentOut] = None


class StateOut(Rec):
    code: str
    name: str


class OnboardingOut(Rec):
    user: UserOut
    application: Optional[ApplicationOut] = None
    applicationStatus: str
    applicationLabel: str
    organization: Optional[OrganizationOut] = None
    facility: Optional[FacilityOut] = None
    driver: Optional[DriverOut] = None
    truck: Optional[TruckOut] = None
    registrationDetails: dict[str, str] = {}
    documentTypes: list[DocumentTypeOut]
    checklist: list[ChecklistItemOut]
    documents: list[DocumentOut]
    canEdit: bool
    canSubmit: bool
    missing: list[str]
    states: list[StateOut]


class ApplicationDetailOut(OnboardingOut):
    approvalBlockers: list[str] = []
    canDecide: bool = False
    canApprove: bool = False


class SubmitApplicationRequest(Req):
    clientRequestId: str = ClientRequestId


class SubmitApplicationResponse(Rec):
    application: ApplicationOut
    auditEventId: str


class DecideApplicationRequest(Req):
    uid: Optional[str] = None
    decision: Literal["approve", "request_correction", "reject"]
    remarks: str = Field(default="", max_length=500)
    clientRequestId: str = ClientRequestId


class DecideApplicationResponse(Rec):
    application: ApplicationOut
    user: UserOut
    auditEventId: str


# ============================================================== Stage 4: QR labels


class LabelProductOut(Rec):
    id: Optional[str] = None
    name: Optional[str] = None
    strength: Optional[str] = None
    form: Optional[str] = None


class LabelManufacturerOut(Rec):
    id: Optional[str] = None
    name: Optional[str] = None
    registrationRef: Optional[str] = None


class CartonLabelOut(Rec):
    packageId: str
    qrId: str
    qrPayload: str = Field(description="Exactly the text inside the QR code (= qrId).")
    sequence: int
    cartonCount: int
    units: int
    state: str


class LabelSheetOut(Rec):
    batch: BatchOut
    product: LabelProductOut
    manufacturer: LabelManufacturerOut
    batchQrPayload: str
    labels: list[CartonLabelOut]
    watermark: str
    note: str


# ============================================================== Stage 5: pickup and journey


class PickupProductOut(Rec):
    product: ProductOut
    cartons: int
    units: int


class PickupLineOut(Rec):
    package: Optional[PackageOut] = None
    batch: Optional[BatchOut] = None
    productName: Optional[str] = None
    scanned: bool
    issue: Optional[str] = Field(default=None, description="Why the carton cannot be collected now (null = OK).")


class PickupDiscrepancyOut(Rec):
    number: int
    kind: Literal["missing", "damaged", "mismatched", "unavailable", "other"]
    label: str
    note: str
    packageIds: list[str] = []
    at: datetime
    by: str
    alertId: str


class PickupViewOut(Rec):
    shipment: ShipmentOut
    allocation: Optional[AllocationOut] = None
    request: Optional[TransportRequestOut] = None
    orderId: Optional[str] = None
    driver: Optional[DriverOut] = None
    truck: Optional[TruckOut] = None
    source: FacilityOut
    destination: FacilityOut
    products: list[PickupProductOut]
    storageRequirements: list[str]
    requiresColdChain: bool
    manifest: list[PickupLineOut]
    totalCartons: int
    totalUnits: int
    scannedCount: int
    remainingCount: int
    rejectedCount: int
    attempts: list[ScanAttemptOut]
    discrepancies: list[PickupDiscrepancyOut]
    pickupStatus: Literal["not_started", "in_progress", "picked_up"]
    pickedUpAt: Optional[datetime] = None
    expectedAt: Optional[datetime] = None
    canScan: bool
    canConfirm: bool
    confirmBlockers: list[str]
    journey: Optional[JourneyOut] = None


class PickupScanRequest(Req):
    shipmentId: Optional[str] = None
    code: str = Field(max_length=200)


class PickupScanResponse(Rec):
    attempt: ScanAttemptOut
    pickup: PickupViewOut


class PickupDiscrepancyRequest(Req):
    shipmentId: Optional[str] = None
    kind: Literal["missing", "damaged", "mismatched", "unavailable", "other"]
    note: str = Field(max_length=500)
    packageIds: list[str] = []
    clientRequestId: str = ClientRequestId


class PickupDiscrepancyResponse(Rec):
    discrepancy: PickupDiscrepancyOut
    alertId: str
    auditEventId: str


class ConfirmPickupRequest(Req):
    shipmentId: Optional[str] = None
    clientRequestId: str = ClientRequestId


class ConfirmPickupResponse(Rec):
    shipment: ShipmentOut
    allocation: AllocationOut
    journey: JourneyOut
    orderStatus: Optional[str] = None
    transferredPackageIds: list[str]
    transferredUnits: int
    auditEventId: str
    realtimeSnapshot: Optional[Literal["written", "pending"]] = None


class JourneyDetailOut(Rec):
    journey: JourneyOut
    shipment: ShipmentOut
    source: FacilityOut
    destination: FacilityOut
    driver: Optional[DriverOut] = None
    truck: Optional[TruckOut] = None
    note: str
