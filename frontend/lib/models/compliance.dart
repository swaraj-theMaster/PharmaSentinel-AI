// Stage 4 models: documents (detail, types, upload request), onboarding,
// account applications and QR labels. Wire format: docs/DATA_API_CONTRACTS.md §11.

import 'dart:typed_data';

import 'enums.dart';
import 'identity.dart';
import 'oversight.dart';

/// A document type the signed-in role may upload (academic prototype policy).
class DocumentTypeOption {
  const DocumentTypeOption({
    required this.code,
    required this.label,
    required this.required,
  });
  final String code;
  final String label;
  final bool required;
}

/// The default catalogue, used in mock mode and as a fallback for labels.
const Map<String, String> documentTypeLabels = {
  'gmp_certificate': 'GMP certificate',
  'manufacturing_licence': 'Manufacturing licence',
  'warehouse_licence': 'Storage / wholesale licence',
  'wholesale_licence': 'Wholesale drug licence',
  'retail_licence': 'Retail drug licence',
  'driving_licence': 'Driving licence (demo reference)',
  'facility_document': 'Facility / organisation document',
  'vehicle_document': 'Vehicle registration (demo reference)',
};

List<DocumentTypeOption> documentTypesForRole(UserRole role) => switch (role) {
  UserRole.manufacturer => const [
    DocumentTypeOption(
      code: 'gmp_certificate',
      label: 'GMP certificate',
      required: true,
    ),
    DocumentTypeOption(
      code: 'manufacturing_licence',
      label: 'Manufacturing licence',
      required: true,
    ),
    DocumentTypeOption(
      code: 'facility_document',
      label: 'Facility / organisation document',
      required: false,
    ),
  ],
  UserRole.warehouse => const [
    DocumentTypeOption(
      code: 'warehouse_licence',
      label: 'Storage / wholesale licence',
      required: true,
    ),
    DocumentTypeOption(
      code: 'facility_document',
      label: 'Facility / organisation document',
      required: false,
    ),
  ],
  UserRole.distributor => const [
    DocumentTypeOption(
      code: 'wholesale_licence',
      label: 'Wholesale drug licence',
      required: true,
    ),
    DocumentTypeOption(
      code: 'facility_document',
      label: 'Facility / organisation document',
      required: false,
    ),
  ],
  UserRole.pharmacy => const [
    DocumentTypeOption(
      code: 'retail_licence',
      label: 'Retail drug licence',
      required: true,
    ),
    DocumentTypeOption(
      code: 'facility_document',
      label: 'Facility / organisation document',
      required: false,
    ),
  ],
  UserRole.driver => const [
    DocumentTypeOption(
      code: 'driving_licence',
      label: 'Driving licence (demo reference)',
      required: true,
    ),
    DocumentTypeOption(
      code: 'vehicle_document',
      label: 'Vehicle registration (demo reference)',
      required: false,
    ),
  ],
  UserRole.regulator => const [],
};

/// Owner of a document as shown to the regulator.
class DocumentOwner {
  const DocumentOwner({
    required this.id,
    required this.type,
    required this.name,
    this.role,
    this.status,
  });
  final String? id;
  final String type;
  final String name;
  final String? role;
  final String? status;
}

class DocumentDetail {
  const DocumentDetail({
    required this.document,
    required this.owner,
    required this.versions,
    required this.history,
    required this.verificationNote,
    required this.canReview,
    required this.canReplace,
  });
  final DocumentRecord document;
  final DocumentOwner owner;
  final List<DocumentRecord> versions;
  final List<ActivityEvent> history;
  final String verificationNote;
  final bool canReview;
  final bool canReplace;
}

/// The file chosen in the browser (bytes are sent to the API as multipart).
class PickedFile {
  const PickedFile({required this.name, required this.bytes});
  final String name;
  final Uint8List bytes;

  int get size => bytes.length;

  /// Type guessed from the first bytes, only for the preview. The server
  /// decides from the content again and never trusts the name.
  String? get sniffedMime {
    final b = bytes;
    if (b.length >= 5 &&
        b[0] == 0x25 &&
        b[1] == 0x50 &&
        b[2] == 0x44 &&
        b[3] == 0x46 &&
        b[4] == 0x2D) {
      return 'application/pdf';
    }
    if (b.length >= 8 && b[0] == 0x89 && b[1] == 0x50 && b[2] == 0x4E) {
      return 'image/png';
    }
    if (b.length >= 3 && b[0] == 0xFF && b[1] == 0xD8 && b[2] == 0xFF) {
      return 'image/jpeg';
    }
    return null;
  }
}

class UploadDocumentRequest {
  const UploadDocumentRequest({
    required this.clientRequestId,
    required this.typeCode,
    required this.number,
    required this.issuingAuthority,
    required this.issuedOn,
    required this.expiresOn,
    required this.file,
    this.replacesDocumentId,
  });
  final String clientRequestId;
  final String typeCode;
  final String number;
  final String issuingAuthority;
  final DateTime issuedOn;
  final DateTime expiresOn;
  final PickedFile file;
  final String? replacesDocumentId;
}

/// A downloaded file (document, QR image or label PDF).
class FileDownload {
  const FileDownload({
    required this.bytes,
    required this.mimeType,
    required this.fileName,
  });
  final Uint8List bytes;
  final String mimeType;
  final String fileName;
}

class ExpiryCheckResult {
  const ExpiryCheckResult({
    required this.expired,
    required this.expiringSoon,
    required this.alertsCreated,
  });
  final List<String> expired;
  final List<String> expiringSoon;
  final List<String> alertsCreated;
}

enum DocumentDecision {
  acceptForDemo('accept_for_demo', 'Accept for demo'),
  requestCorrection('request_correction', 'Request correction'),
  reject('reject', 'Reject');

  const DocumentDecision(this.wire, this.label);
  final String wire;
  final String label;
}

// ----------------------------------------------------------------- onboarding

enum ApplicationStatus {
  draft('draft', 'Not submitted yet'),
  submitted('submitted', 'Submitted – waiting for the regulator'),
  correctionRequested('correction_requested', 'Correction requested'),
  approved('approved', 'Approved'),
  rejected('rejected', 'Rejected');

  const ApplicationStatus(this.wire, this.label);
  final String wire;
  final String label;

  static ApplicationStatus fromWire(String? wire) => values.firstWhere(
    (v) => v.wire == wire,
    orElse: () => ApplicationStatus.draft,
  );
}

enum ApplicationDecision {
  approve('approve', 'Approve'),
  requestCorrection('request_correction', 'Request correction'),
  reject('reject', 'Reject');

  const ApplicationDecision(this.wire, this.label);
  final String wire;
  final String label;
}

class ApplicationEvent {
  const ApplicationEvent({
    required this.at,
    required this.action,
    this.byLabel,
    this.remarks,
  });
  final DateTime at;
  final String action;
  final String? byLabel;
  final String? remarks;

  String get label => switch (action) {
    'registered' => 'Registered',
    'details_saved' => 'Details saved',
    'submitted' => 'Application submitted',
    'resubmitted' => 'Application resubmitted',
    'correction_requested' => 'Correction requested',
    'approved' => 'Approved',
    'rejected' => 'Rejected',
    _ => action.replaceAll('_', ' '),
  };
}

class AccountApplication {
  const AccountApplication({
    required this.uid,
    required this.id,
    required this.role,
    required this.status,
    required this.applicantName,
    required this.email,
    required this.createdAt,
    this.organizationId,
    this.driverId,
    this.details = const {},
    this.submittedAt,
    this.decidedAt,
    this.decidedByLabel,
    this.decisionRemarks,
    this.submissionCount = 0,
    this.history = const [],
    this.ownerName,
    this.requiredDocuments,
    this.acceptedDocuments,
    this.documentsToReview,
  });
  final String uid;
  final String id;
  final UserRole role;
  final ApplicationStatus status;
  final String applicantName;
  final String email;
  final DateTime createdAt;
  final String? organizationId;
  final String? driverId;
  final Map<String, Object?> details;
  final DateTime? submittedAt;
  final DateTime? decidedAt;
  final String? decidedByLabel;
  final String? decisionRemarks;
  final int submissionCount;
  final List<ApplicationEvent> history;
  final String? ownerName;
  final int? requiredDocuments;
  final int? acceptedDocuments;
  final int? documentsToReview;
}

class ChecklistItem {
  const ChecklistItem({
    required this.typeCode,
    required this.label,
    required this.required,
    required this.state,
    required this.uploaded,
    required this.accepted,
    this.document,
  });
  final String typeCode;
  final String label;
  final bool required;

  /// missing, submitted, under_review, accepted_for_demo, correction_requested,
  /// rejected or expired.
  final String state;
  final bool uploaded;
  final bool accepted;
  final DocumentRecord? document;
}

/// The signed-in user's own application (also the regulator's detail view).
class OnboardingState {
  const OnboardingState({
    required this.user,
    required this.application,
    required this.status,
    required this.organization,
    required this.facility,
    required this.driver,
    required this.truck,
    required this.registrationDetails,
    required this.documentTypes,
    required this.checklist,
    required this.documents,
    required this.canEdit,
    required this.canSubmit,
    required this.missing,
    required this.states,
    this.approvalBlockers = const [],
    this.canDecide = false,
    this.canApprove = false,
  });
  final AppUser user;
  final AccountApplication? application;
  final ApplicationStatus status;
  final Organization? organization;
  final Facility? facility;
  final Driver? driver;
  final Truck? truck;
  final Map<String, String> registrationDetails;
  final List<DocumentTypeOption> documentTypes;
  final List<ChecklistItem> checklist;
  final List<DocumentRecord> documents;
  final bool canEdit;
  final bool canSubmit;
  final List<String> missing;

  /// (code, name) of the selectable states.
  final List<(String, String)> states;

  // regulator detail only
  final List<String> approvalBlockers;
  final bool canDecide;
  final bool canApprove;

  bool get detailsSaved =>
      user.role == UserRole.driver ? driver != null : organization != null;
}

// ----------------------------------------------------------------- QR labels

/// One printable carton label (the QR content is exactly [qrPayload] = qrId).
class CartonLabel {
  const CartonLabel({
    required this.packageId,
    required this.qrPayload,
    required this.sequence,
    required this.cartonCount,
    required this.units,
  });
  final String packageId;
  final String qrPayload;
  final int sequence;
  final int cartonCount;
  final int units;
}
