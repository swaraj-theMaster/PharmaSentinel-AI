import 'enums.dart';

/// Blueprint collection `alerts`.
class Alert {
  const Alert({
    required this.id,
    required this.title,
    required this.description,
    required this.category,
    required this.severity,
    required this.status,
    required this.entityType,
    required this.entityId,
    required this.organizationIds,
    required this.stateCode,
    required this.raisedAt,
    required this.dedupeKey,
    this.driverIds = const [],
  });

  final String id;
  final String title;
  final String description;
  final AlertCategory category;
  final AlertSeverity severity;
  final AlertStatus status;
  final String entityType;
  final String entityId;
  final List<String> organizationIds;

  /// Drivers linked to the alert (drivers have no organisation).
  final List<String> driverIds;
  final String stateCode;
  final DateTime raisedAt;
  final String dedupeKey;

  Alert copyWith({AlertStatus? status}) => Alert(
    id: id,
    title: title,
    description: description,
    category: category,
    severity: severity,
    status: status ?? this.status,
    entityType: entityType,
    entityId: entityId,
    organizationIds: organizationIds,
    driverIds: driverIds,
    stateCode: stateCode,
    raisedAt: raisedAt,
    dedupeKey: dedupeKey,
  );
}

/// Blueprint collection `notifications`.
class AppNotification {
  const AppNotification({
    required this.id,
    required this.recipientUid,
    required this.message,
    required this.targetRoute,
    required this.read,
    required this.createdAt,
    this.alertId,
  });

  final String id;
  final String recipientUid;
  final String message;

  /// A route the recipient is authorised to open.
  final String targetRoute;
  final bool read;
  final DateTime createdAt;
  final String? alertId;

  AppNotification markRead() => AppNotification(
    id: id,
    recipientUid: recipientUid,
    message: message,
    targetRoute: targetRoute,
    read: true,
    createdAt: createdAt,
    alertId: alertId,
  );
}

/// Blueprint collection `audit_logs`, shown as "recent activity" / history.
class ActivityEvent {
  const ActivityEvent({
    required this.id,
    required this.actorLabel,
    required this.action,
    required this.entityType,
    required this.entityId,
    required this.occurredAt,
    required this.organizationIds,
    this.driverIds = const [],
  });

  final String id;
  final String actorLabel;
  final String action;
  final String entityType;
  final String entityId;
  final DateTime occurredAt;
  final List<String> organizationIds;
  final List<String> driverIds;
}

/// Blueprint collection `documents` (licences, GMP certificates).
/// No document is ever marked verified before the Stage 9 OCR / registry
/// module. Stage 4 adds the upload metadata and the separate demo review
/// decision ([reviewDecision]); all Stage 4 fields are optional so Stage 1–3
/// records (mock seed) stay valid.
class DocumentRecord {
  const DocumentRecord({
    required this.id,
    required this.ownerId,
    required this.type,
    required this.number,
    required this.status,
    required this.submittedAt,
    required this.expiresAt,
    this.typeCode,
    this.displayStatusWire,
    this.displayLabel,
    this.issuingAuthority,
    this.issuedAt,
    this.hasFile = false,
    this.fileName,
    this.mimeType,
    this.sizeBytes,
    this.uploadedAt,
    this.uploadedByLabel,
    this.reviewDecision,
    this.reviewRemarks,
    this.reviewedByLabel,
    this.reviewedAt,
    this.version = 1,
    this.replacesDocumentId,
    this.replacedByDocumentId,
    this.ownerName,
  });

  final String id;

  /// Organisation ID, or driver ID for driving licences.
  final String ownerId;
  final String type;
  final String number;
  final DocumentStatus status;
  final DateTime submittedAt;
  final DateTime expiresAt;

  // ---- Stage 4 (additive)
  final String? typeCode;
  final String? displayStatusWire;
  final String? displayLabel;
  final String? issuingAuthority;
  final DateTime? issuedAt;
  final bool hasFile;
  final String? fileName;
  final String? mimeType;
  final int? sizeBytes;
  final DateTime? uploadedAt;
  final String? uploadedByLabel;
  final String? reviewDecision;
  final String? reviewRemarks;
  final String? reviewedByLabel;
  final DateTime? reviewedAt;
  final int version;
  final String? replacesDocumentId;
  final String? replacedByDocumentId;

  /// Regulator lists only: the owner's display name.
  final String? ownerName;

  /// What the screens show. Derived from [status] when the server did not send it
  /// (mock mode / Stage 3 records).
  DocumentDisplayStatus get displayStatus {
    final wire = displayStatusWire;
    if (wire != null) return DocumentDisplayStatus.fromWire(wire);
    return switch (status) {
      DocumentStatus.rejected => DocumentDisplayStatus.rejected,
      DocumentStatus.expired => DocumentDisplayStatus.expired,
      DocumentStatus.underReview => DocumentDisplayStatus.underReview,
      _ => DocumentDisplayStatus.submitted,
    };
  }

  bool get isImage => mimeType == 'image/png' || mimeType == 'image/jpeg';
}

/// Stage 4 display status = canonical [DocumentStatus] + demo review decision.
/// "Accepted for demo" is deliberately NOT "verified".
enum DocumentDisplayStatus {
  submitted('submitted', 'Submitted – waiting for review'),
  underReview('under_review', 'Under review'),
  acceptedForDemo('accepted_for_demo', 'Accepted for demo (not verified)'),
  correctionRequested('correction_requested', 'Correction requested'),
  rejected('rejected', 'Rejected'),
  expired('expired', 'Expired'),
  replaced('replaced', 'Replaced by a newer version');

  const DocumentDisplayStatus(this.wire, this.label);
  final String wire;
  final String label;

  static DocumentDisplayStatus fromWire(String wire) => values.firstWhere(
    (v) => v.wire == wire,
    orElse: () => DocumentDisplayStatus.submitted,
  );
}

enum SensorHealth { normal, excursion, stale }

/// Simulated reading (RTDB `/telemetry/{deviceId}/latest`). Static values.
class SensorReading {
  const SensorReading({
    required this.deviceId,
    required this.label,
    required this.temperatureC,
    required this.humidityPct,
    required this.heartbeatAt,
    required this.storageProfileId,
    this.facilityId,
    this.shipmentId,
  });

  final String deviceId;
  final String label;
  final double temperatureC;
  final double humidityPct;
  final DateTime heartbeatAt;
  final String storageProfileId;
  final String? facilityId;
  final String? shipmentId;
}

/// Non-personal dispensing summary. Patient identifiers stay restricted.
class DispensingRecord {
  const DispensingRecord({
    required this.id,
    required this.pharmacyOrgId,
    required this.batchId,
    required this.productId,
    required this.units,
    required this.dispensedAt,
    required this.prescriptionRef,
    required this.identityMode,
  });

  final String id;
  final String pharmacyOrgId;
  final String batchId;
  final String productId;
  final int units;
  final DateTime dispensedAt;
  final String prescriptionRef;

  /// Always `simulated` – no biometric data exists in this prototype.
  final String identityMode;
}

/// Aggregated state-level activity for the regulator heatmap.
class StateActivity {
  const StateActivity({
    required this.stateCode,
    required this.stateName,
    required this.alertCount,
    required this.organizationCount,
  });

  final String stateCode;
  final String stateName;
  final int alertCount;
  final int organizationCount;

  /// Normalised rate: alerts per registered organisation in the state.
  double get alertsPerOrganization =>
      organizationCount == 0 ? 0 : alertCount / organizationCount;
}

/// A KPI value computed by the repository for a dashboard.
class Kpi {
  const Kpi({
    required this.id,
    required this.label,
    required this.value,
    required this.caption,
    this.emphasis = KpiEmphasis.neutral,
  });

  final String id;
  final String label;
  final String value;
  final String caption;
  final KpiEmphasis emphasis;
}

enum KpiEmphasis { neutral, good, attention, critical }

class ChartPoint {
  const ChartPoint(this.label, this.value);
  final String label;
  final int value;
}

/// Everything the repository computes for one role's dashboard
/// (future endpoint `GET /dashboard`).
class DashboardSummary {
  const DashboardSummary({
    required this.kpis,
    required this.chartTitle,
    required this.chartUnit,
    required this.chart,
  });

  final List<Kpi> kpis;
  final String chartTitle;
  final String chartUnit;
  final List<ChartPoint> chart;
}
