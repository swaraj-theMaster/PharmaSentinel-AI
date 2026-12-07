import 'package:dio/dio.dart';

import '../core/failures.dart';
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';

/// Stage 4: documents, onboarding, account applications, QR files.
///
/// API mode uses the local FastAPI backend (files live in the Storage
/// emulator and only travel through the authenticated API). Mock mode has no
/// file store, so every action that needs one fails with the explicit
/// `requires_api_mode` failure instead of pretending to work.
abstract interface class ComplianceRepository {
  bool get supportsFiles;

  Future<List<DocumentTypeOption>> documentTypes(UserRole role);
  Future<List<DocumentRecord>> regulatorDocuments({
    String? status,
    String? typeCode,
    String? ownerId,
    String? query,
  });
  Future<DocumentDetail?> documentDetail(String id);
  Future<DocumentRecord> uploadDocument(
    UploadDocumentRequest request, {
    void Function(double progress)? onProgress,
  });
  Future<FileDownload> documentFile(String id);
  Future<DocumentRecord> startReview(String id);
  Future<DocumentRecord> reviewDocument(
    String id,
    DocumentDecision decision,
    String remarks,
    String clientRequestId,
  );
  Future<ExpiryCheckResult> runExpiryCheck();

  Future<OnboardingState> onboarding();
  Future<OnboardingState> saveOnboardingProfile(Map<String, Object?> body);
  Future<AccountApplication> submitApplication(String clientRequestId);
  Future<List<AccountApplication>> applications({
    String? status,
    String? role,
    String? query,
  });
  Future<OnboardingState?> applicationDetail(String uid);
  Future<AccountApplication> decideApplication(
    String uid,
    ApplicationDecision decision,
    String remarks,
    String clientRequestId,
  );

  Future<FileDownload> batchLabelsPdf(String batchId);
  Future<FileDownload> cartonLabelPdf(String packageId);
  Future<FileDownload> cartonQrPng(String packageId);
  Future<FileDownload> batchQrPng(String batchId);
}

const _requiresApi = AppFailure(
  'requires_api_mode',
  'This needs Emulator/API mode: files are stored in the local Firebase '
      r'Storage emulator. Start the app with scripts\start-all.ps1 to use it. '
      'Mock mode only shows the sample records.',
);

/// Mock mode: honest "needs API mode" answers, never fake success.
class MockComplianceRepository implements ComplianceRepository {
  const MockComplianceRepository();

  @override
  bool get supportsFiles => false;

  @override
  Future<List<DocumentTypeOption>> documentTypes(UserRole role) async =>
      documentTypesForRole(role);

  Never _no() => throw _requiresApi;

  @override
  Future<List<DocumentRecord>> regulatorDocuments({
    String? status,
    String? typeCode,
    String? ownerId,
    String? query,
  }) async => _no();
  @override
  Future<DocumentDetail?> documentDetail(String id) async => _no();
  @override
  Future<DocumentRecord> uploadDocument(
    UploadDocumentRequest request, {
    void Function(double progress)? onProgress,
  }) async => _no();
  @override
  Future<FileDownload> documentFile(String id) async => _no();
  @override
  Future<DocumentRecord> startReview(String id) async => _no();
  @override
  Future<DocumentRecord> reviewDocument(
    String id,
    DocumentDecision decision,
    String remarks,
    String clientRequestId,
  ) async => _no();
  @override
  Future<ExpiryCheckResult> runExpiryCheck() async => _no();
  @override
  Future<OnboardingState> onboarding() async => _no();
  @override
  Future<OnboardingState> saveOnboardingProfile(
    Map<String, Object?> body,
  ) async => _no();
  @override
  Future<AccountApplication> submitApplication(String clientRequestId) async =>
      _no();
  @override
  Future<List<AccountApplication>> applications({
    String? status,
    String? role,
    String? query,
  }) async => _no();
  @override
  Future<OnboardingState?> applicationDetail(String uid) async => _no();
  @override
  Future<AccountApplication> decideApplication(
    String uid,
    ApplicationDecision decision,
    String remarks,
    String clientRequestId,
  ) async => _no();
  @override
  Future<FileDownload> batchLabelsPdf(String batchId) async => _no();
  @override
  Future<FileDownload> cartonLabelPdf(String packageId) async => _no();
  @override
  Future<FileDownload> cartonQrPng(String packageId) async => _no();
  @override
  Future<FileDownload> batchQrPng(String batchId) async => _no();
}

String _date(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

class ApiComplianceRepository implements ComplianceRepository {
  ApiComplianceRepository(this._api);
  final ApiClient _api;

  @override
  bool get supportsFiles => true;

  String _enc(String id) => Uri.encodeComponent(id.trim().toUpperCase());

  @override
  Future<List<DocumentTypeOption>> documentTypes(UserRole role) async => [
    for (final t in await _api.get('/documents/types') as List)
      DocumentTypeOption(
        code: (t as Json)['code'] as String,
        label: t['label'] as String,
        required: t['required'] as bool? ?? false,
      ),
  ];

  @override
  Future<List<DocumentRecord>> regulatorDocuments({
    String? status,
    String? typeCode,
    String? ownerId,
    String? query,
  }) async => [
    for (final d in await _api.get(
      '/documents',
      query: {
        'status': status,
        'typeCode': typeCode,
        'ownerId': ownerId,
        'q': (query ?? '').trim().isEmpty ? null : query!.trim(),
      },
    ) as List)
      documentFromJson(d as Json),
  ];

  @override
  Future<DocumentDetail?> documentDetail(String id) async {
    final j = await _api.get('/documents/${_enc(id)}', nullOn404: true);
    return j == null ? null : documentDetailFromJson(j as Json);
  }

  @override
  Future<DocumentRecord> uploadDocument(
    UploadDocumentRequest r, {
    void Function(double progress)? onProgress,
  }) async {
    final path = r.replacesDocumentId == null
        ? '/documents'
        : '/documents/${_enc(r.replacesDocumentId!)}/replace';
    final res = await _api.upload(
      path,
      () => FormData.fromMap({
        'clientRequestId': r.clientRequestId,
        'typeCode': r.typeCode,
        'number': r.number,
        'issuingAuthority': r.issuingAuthority,
        'issuedOn': _date(r.issuedOn),
        'expiresOn': _date(r.expiresOn),
        'file': MultipartFile.fromBytes(r.file.bytes, filename: r.file.name),
      }),
      onProgress: onProgress,
    ) as Json;
    return documentFromJson(res['document'] as Json);
  }

  Future<FileDownload> _file(String path, String fallbackName) async {
    final (bytes, type, name) = await _api.getBytes(path);
    return FileDownload(
      bytes: bytes,
      mimeType: type,
      fileName: name ?? fallbackName,
    );
  }

  @override
  Future<FileDownload> documentFile(String id) =>
      _file('/documents/${_enc(id)}/file', id);

  @override
  Future<DocumentRecord> startReview(String id) async => documentFromJson(
    await _api.post('/documents/${_enc(id)}/start-review') as Json,
  );

  @override
  Future<DocumentRecord> reviewDocument(
    String id,
    DocumentDecision decision,
    String remarks,
    String clientRequestId,
  ) async {
    final j = await _api.post('/documents/${_enc(id)}/review', {
      'decision': decision.wire,
      'remarks': remarks,
      'clientRequestId': clientRequestId,
    }) as Json;
    return documentFromJson(j['document'] as Json);
  }

  @override
  Future<ExpiryCheckResult> runExpiryCheck() async {
    final j = await _api.post('/documents/expiry-check') as Json;
    List<String> ids(Object? v) => [for (final x in v as List) x as String];
    return ExpiryCheckResult(
      expired: ids(j['expired']),
      expiringSoon: ids(j['expiringSoon']),
      alertsCreated: ids(j['alertsCreated']),
    );
  }

  @override
  Future<OnboardingState> onboarding() async =>
      onboardingFromJson(await _api.get('/onboarding') as Json);

  @override
  Future<OnboardingState> saveOnboardingProfile(
    Map<String, Object?> body,
  ) async =>
      onboardingFromJson(await _api.put('/onboarding/profile', body) as Json);

  @override
  Future<AccountApplication> submitApplication(String clientRequestId) async {
    final j = await _api.post('/onboarding/submit', {
      'clientRequestId': clientRequestId,
    }) as Json;
    return applicationFromJson(j['application'] as Json);
  }

  @override
  Future<List<AccountApplication>> applications({
    String? status,
    String? role,
    String? query,
  }) async => [
    for (final a in await _api.get(
      '/account-applications',
      query: {
        'status': status,
        'role': role,
        'q': (query ?? '').trim().isEmpty ? null : query!.trim(),
      },
    ) as List)
      applicationFromJson(a as Json),
  ];

  @override
  Future<OnboardingState?> applicationDetail(String uid) async {
    final j = await _api.get(
      '/account-applications/${Uri.encodeComponent(uid)}',
      nullOn404: true,
    );
    return j == null ? null : onboardingFromJson(j as Json);
  }

  @override
  Future<AccountApplication> decideApplication(
    String uid,
    ApplicationDecision decision,
    String remarks,
    String clientRequestId,
  ) async {
    final j = await _api.post(
      '/account-applications/${Uri.encodeComponent(uid)}/decision',
      {
        'decision': decision.wire,
        'remarks': remarks,
        'clientRequestId': clientRequestId,
      },
    ) as Json;
    return applicationFromJson(j['application'] as Json);
  }

  @override
  Future<FileDownload> batchLabelsPdf(String batchId) => _file(
    '/batches/${_enc(batchId)}/labels.pdf',
    '$batchId-carton-labels.pdf',
  );

  @override
  Future<FileDownload> cartonLabelPdf(String packageId) =>
      _file('/packages/${_enc(packageId)}/label.pdf', '$packageId-label.pdf');

  @override
  Future<FileDownload> cartonQrPng(String packageId) =>
      _file('/packages/${_enc(packageId)}/qr.png', '$packageId-qr.png');

  @override
  Future<FileDownload> batchQrPng(String batchId) =>
      _file('/batches/${_enc(batchId)}/qr.png', '$batchId-qr.png');
}

// ----------------------------------------------------------------- JSON

DocumentDetail documentDetailFromJson(Json j) {
  final owner = j['owner'] as Json;
  return DocumentDetail(
    document: documentFromJson(j['document'] as Json),
    owner: DocumentOwner(
      id: owner['id'] as String?,
      type: owner['type'] as String,
      name: owner['name'] as String,
      role: owner['role'] as String?,
      status: owner['status'] as String?,
    ),
    versions: [
      for (final v in j['versions'] as List) documentFromJson(v as Json),
    ],
    history: [
      for (final e in j['history'] as List) activityFromJson(e as Json),
    ],
    verificationNote: (j['verification'] as Json)['note'] as String,
    canReview: j['canReview'] as bool? ?? false,
    canReplace: j['canReplace'] as bool? ?? false,
  );
}

AccountApplication applicationFromJson(Json j) => AccountApplication(
  uid: j['uid'] as String,
  id: j['id'] as String,
  role: UserRole.values.firstWhere((r) => r.wire == j['role']),
  status: ApplicationStatus.fromWire(j['status'] as String?),
  applicantName: j['applicantName'] as String,
  email: j['email'] as String,
  createdAt: parseTime(j['createdAt']),
  organizationId: j['organizationId'] as String?,
  driverId: j['driverId'] as String?,
  details: Map<String, Object?>.from((j['details'] as Map?) ?? const {}),
  submittedAt: parseTimeOrNull(j['submittedAt']),
  decidedAt: parseTimeOrNull(j['decidedAt']),
  decidedByLabel: j['decidedByLabel'] as String?,
  decisionRemarks: j['decisionRemarks'] as String?,
  submissionCount: (j['submissionCount'] as num?)?.toInt() ?? 0,
  history: [
    for (final h in (j['history'] as List?) ?? const [])
      ApplicationEvent(
        at: parseTime((h as Json)['at']),
        action: h['action'] as String,
        byLabel: h['byLabel'] as String?,
        remarks: h['remarks'] as String?,
      ),
  ],
  ownerName: j['ownerName'] as String?,
  requiredDocuments: (j['requiredDocuments'] as num?)?.toInt(),
  acceptedDocuments: (j['acceptedDocuments'] as num?)?.toInt(),
  documentsToReview: (j['documentsToReview'] as num?)?.toInt(),
);

OnboardingState onboardingFromJson(Json j) => OnboardingState(
  user: appUserFromJson(j['user'] as Json),
  application: j['application'] == null
      ? null
      : applicationFromJson(j['application'] as Json),
  status: ApplicationStatus.fromWire(j['applicationStatus'] as String?),
  organization: j['organization'] == null
      ? null
      : organizationFromJson(j['organization'] as Json),
  facility: j['facility'] == null
      ? null
      : facilityFromJson(j['facility'] as Json),
  driver: j['driver'] == null ? null : driverFromJson(j['driver'] as Json),
  truck: j['truck'] == null ? null : truckFromJson(j['truck'] as Json),
  registrationDetails: {
    for (final e in ((j['registrationDetails'] as Map?) ?? const {}).entries)
      '${e.key}': '${e.value}',
  },
  documentTypes: [
    for (final t in j['documentTypes'] as List)
      DocumentTypeOption(
        code: (t as Json)['code'] as String,
        label: t['label'] as String,
        required: t['required'] as bool? ?? false,
      ),
  ],
  checklist: [
    for (final c in j['checklist'] as List)
      ChecklistItem(
        typeCode: (c as Json)['typeCode'] as String,
        label: c['label'] as String,
        required: c['required'] as bool,
        state: c['state'] as String,
        uploaded: c['uploaded'] as bool,
        accepted: c['accepted'] as bool,
        document: c['document'] == null
            ? null
            : documentFromJson(c['document'] as Json),
      ),
  ],
  documents: [
    for (final d in j['documents'] as List) documentFromJson(d as Json),
  ],
  canEdit: j['canEdit'] as bool? ?? false,
  canSubmit: j['canSubmit'] as bool? ?? false,
  missing: [for (final m in (j['missing'] as List?) ?? const []) m as String],
  states: [
    for (final s in (j['states'] as List?) ?? const [])
      ((s as Json)['code'] as String, s['name'] as String),
  ],
  approvalBlockers: [
    for (final b in (j['approvalBlockers'] as List?) ?? const []) b as String,
  ],
  canDecide: j['canDecide'] as bool? ?? false,
  canApprove: j['canApprove'] as bool? ?? false,
);
