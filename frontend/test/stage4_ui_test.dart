// Stage 4 screens: QR codes, document upload / detail / review, onboarding hub,
// regulator account applications, route guard for pending users, and
// mobile / tablet / desktop layouts.
//
// API-mode screens use a fake ComplianceRepository (no server needed); the
// supply and auth repositories are the zero-latency mocks.

import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/compliance_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';
import 'package:qr_flutter/qr_flutter.dart';

import 'test_helpers.dart' as h;

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

final _t = DateTime.utc(2026, 11, 20, 6);

DocumentRecord doc(
  String id, {
  String status = 'submitted',
  String display = 'submitted',
  String? decision,
  String? remarks,
  String type = 'GMP certificate',
  String code = 'gmp_certificate',
  String owner = 'ORG-M01',
  String? ownerName,
}) => DocumentRecord(
  id: id,
  ownerId: owner,
  type: type,
  number: 'DEMO-$id',
  status: DocumentStatus.values.firstWhere((s) => s.wire == status),
  submittedAt: _t,
  expiresAt: DateTime.utc(2029, 1, 1),
  typeCode: code,
  displayStatusWire: display,
  issuingAuthority: 'Academic GMP Inspection Office (fictional)',
  issuedAt: DateTime.utc(2026, 1, 1),
  hasFile: true,
  fileName: '$id.pdf',
  mimeType: 'application/pdf',
  sizeBytes: 2048,
  uploadedAt: _t,
  reviewDecision: decision,
  reviewRemarks: remarks,
  ownerName: ownerName,
);

const pendingUser = AppUser(
  uid: 'USR-NEW1',
  role: UserRole.manufacturer,
  displayName: 'Neha Applicant (demo)',
  email: 'neha@demo.example',
  status: AccountStatus.pending,
  organizationId: 'ORG-M03',
);

OnboardingState onboardingState({
  ApplicationStatus status = ApplicationStatus.draft,
  bool saved = true,
  bool canSubmit = false,
  List<String> blockers = const [],
  bool canApprove = false,
}) {
  final gmp = doc('DOC-08', owner: 'ORG-M03');
  return OnboardingState(
    user: pendingUser,
    application: AccountApplication(
      uid: 'USR-NEW1',
      id: 'APP-01',
      role: UserRole.manufacturer,
      status: status,
      applicantName: 'Neha Applicant (demo)',
      email: 'neha@demo.example',
      createdAt: _t,
      submittedAt: status == ApplicationStatus.draft ? null : _t,
      decisionRemarks: status == ApplicationStatus.correctionRequested
          ? 'Please upload a clearer licence.'
          : null,
      history: [
        ApplicationEvent(at: _t, action: 'registered', byLabel: 'Neha'),
      ],
      ownerName: 'Fictional Demo Labs',
      requiredDocuments: 2,
      acceptedDocuments: 0,
      documentsToReview: 1,
    ),
    status: status,
    organization: saved
        ? const Organization(
            id: 'ORG-M03',
            name: 'Fictional Demo Labs',
            type: UserRole.manufacturer,
            registrationRef: 'DEMO-MFG-0777',
            stateCode: 'MH',
            city: 'Nashik',
            status: AccountStatus.pending,
          )
        : null,
    facility: null,
    driver: null,
    truck: null,
    registrationDetails: const {'organization': 'Fictional Demo Labs'},
    documentTypes: documentTypesForRole(UserRole.manufacturer),
    checklist: [
      ChecklistItem(
        typeCode: 'gmp_certificate',
        label: 'GMP certificate',
        required: true,
        state: 'submitted',
        uploaded: true,
        accepted: false,
        document: gmp,
      ),
      const ChecklistItem(
        typeCode: 'manufacturing_licence',
        label: 'Manufacturing licence',
        required: true,
        state: 'missing',
        uploaded: false,
        accepted: false,
      ),
    ],
    documents: [gmp],
    canEdit:
        status == ApplicationStatus.draft ||
        status == ApplicationStatus.correctionRequested,
    canSubmit: canSubmit,
    missing: canSubmit
        ? const []
        : const ['Upload your Manufacturing licence.'],
    states: const [('MH', 'Maharashtra'), ('KA', 'Karnataka')],
    approvalBlockers: blockers,
    canDecide: status == ApplicationStatus.submitted,
    canApprove: canApprove,
  );
}

class FakeCompliance implements ComplianceRepository {
  final calls = <String>[];
  DocumentDetail? detail;
  OnboardingState state = onboardingState();
  OnboardingState? appDetail;

  @override
  bool get supportsFiles => true;

  @override
  Future<List<DocumentTypeOption>> documentTypes(UserRole role) async =>
      documentTypesForRole(role);

  @override
  Future<List<DocumentRecord>> regulatorDocuments({
    String? status,
    String? typeCode,
    String? ownerId,
    String? query,
  }) async {
    calls.add('list $status $typeCode $ownerId $query');
    return [
      doc('DOC-01', ownerName: 'Sentinel Demo Pharmaceuticals'),
      doc(
        'DOC-06',
        status: 'rejected',
        display: 'correction_requested',
        decision: 'correction_requested',
        remarks: 'Number blank.',
        ownerName: 'Gujarat Demo Formulations',
      ),
    ];
  }

  @override
  Future<DocumentDetail?> documentDetail(String id) async => detail;

  @override
  Future<DocumentRecord> uploadDocument(
    UploadDocumentRequest request, {
    void Function(double progress)? onProgress,
  }) async {
    calls.add('upload ${request.typeCode}');
    return doc('DOC-09');
  }

  @override
  Future<FileDownload> documentFile(String id) async => FileDownload(
    bytes: Uint8List.fromList([37, 80, 68, 70]),
    mimeType: 'application/pdf',
    fileName: '$id.pdf',
  );

  @override
  Future<DocumentRecord> startReview(String id) async {
    calls.add('start $id');
    return doc(id, status: 'under_review', display: 'under_review');
  }

  @override
  Future<DocumentRecord> reviewDocument(
    String id,
    DocumentDecision decision,
    String remarks,
    String clientRequestId,
  ) async {
    calls.add('review $id ${decision.wire} $remarks');
    return doc(id);
  }

  @override
  Future<ExpiryCheckResult> runExpiryCheck() async {
    calls.add('expiry');
    return const ExpiryCheckResult(
      expired: [],
      expiringSoon: ['DOC-06'],
      alertsCreated: [],
    );
  }

  @override
  Future<OnboardingState> onboarding() async => state;

  @override
  Future<OnboardingState> saveOnboardingProfile(
    Map<String, Object?> body,
  ) async {
    calls.add('save ${body['organizationName']} ${body['stateCode']}');
    return state;
  }

  @override
  Future<AccountApplication> submitApplication(String clientRequestId) async {
    calls.add('submit');
    return state.application!;
  }

  @override
  Future<List<AccountApplication>> applications({
    String? status,
    String? role,
    String? query,
  }) async => [
    onboardingState(status: ApplicationStatus.submitted).application!,
  ];

  @override
  Future<OnboardingState?> applicationDetail(String uid) async => appDetail;

  @override
  Future<AccountApplication> decideApplication(
    String uid,
    ApplicationDecision decision,
    String remarks,
    String clientRequestId,
  ) async {
    calls.add('decide $uid ${decision.wire}');
    return state.application!;
  }

  @override
  Future<FileDownload> batchLabelsPdf(String batchId) => documentFile(batchId);
  @override
  Future<FileDownload> cartonLabelPdf(String packageId) =>
      documentFile(packageId);
  @override
  Future<FileDownload> cartonQrPng(String packageId) => documentFile(packageId);
  @override
  Future<FileDownload> batchQrPng(String batchId) => documentFile(batchId);
}

Future<ProviderContainer> pumpApi(
  WidgetTester tester,
  FakeCompliance fake,
  AppUser user, {
  Size size = const Size(1280, 900),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  // A ProviderScope (not an uncontrolled container) so the 1-hour refresh
  // timer is cancelled when the widget tree is replaced at the end.
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        appConfigProvider.overrideWithValue(apiConfig),
        authRepositoryProvider.overrideWithValue(
          MockAuthRepository(latency: Duration.zero),
        ),
        supplyRepositoryProvider.overrideWithValue(
          MockSupplyRepository(latency: Duration.zero),
        ),
        complianceRepositoryProvider.overrideWithValue(fake),
        initialUserProvider.overrideWithValue(user),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  return ProviderScope.containerOf(
    tester.element(find.byType(PharmaSentinelApp)),
  );
}

AppUser demo(UserRole role) => demoUsers.firstWhere((u) => u.role == role);

Future<void> go(WidgetTester tester, ProviderContainer c, String path) async {
  c.read(routerProvider).go(path);
  await tester.pumpAndSettle();
}

String loc(ProviderContainer c) =>
    c.read(routerProvider).routerDelegate.currentConfiguration.uri.toString();

/// Scrolls [f] into view, lets the scroll settle, then taps it.
Future<void> tapIt(WidgetTester tester, Finder f) async {
  await tester.ensureVisible(f);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

List<String> qrTexts(WidgetTester tester) => [
  for (final w in tester.widgetList<QrImageView>(find.byType(QrImageView)))
    w.semanticsLabel,
];

void main() {
  testWidgets(
    'batch page shows real QR codes of the existing IDs (mock mode)',
    (tester) async {
      final c = await h.pumpApp(tester);
      await h.signInAs(tester, c, UserRole.manufacturer);
      await h.go(tester, c, '/manufacturer/batches/BAT-01');
      expect(qrTexts(tester), ['QR code containing BAT-01']);
      expect(
        find.text('Show QR code'),
        findsNothing,
        reason: 'placeholder gone',
      );
      final carton = find.byKey(const Key('carton-qr-PKG-001'));
      await tapIt(
        tester,
        find.descendant(of: carton, matching: find.text('Show QR')),
      );
      expect(qrTexts(tester), contains('QR code containing QR-PKG-001'));
      expect(find.textContaining('Carton 1 of 12'), findsOneWidget);
      // Mock mode has no file service: printing explains instead of pretending.
      await tester.tap(find.byKey(const Key('print-carton-label')));
      await tester.pump();
      expect(find.textContaining('needs Emulator/API mode'), findsOneWidget);
    },
  );

  testWidgets('manufacturer documents: eligibility effect, upload validation', (
    tester,
  ) async {
    final fake = FakeCompliance();
    final c = await pumpApi(tester, fake, demo(UserRole.manufacturer));
    await go(tester, c, '/manufacturer/documents');
    expect(find.text('Effect on batch creation'), findsOneWidget);
    expect(find.text('Documents for your role'), findsOneWidget);
    await tapIt(tester, find.byKey(const Key('documents-upload')));
    expect(loc(c), '/manufacturer/documents/upload');
    await tapIt(tester, find.byKey(const Key('upload-submit')));
    expect(find.text('Choose the document type.'), findsOneWidget);
    expect(find.text('Choose a file to upload.'), findsOneWidget);
    expect(find.text('Choose the issue date.'), findsOneWidget);
    expect(fake.calls, isEmpty, reason: 'nothing is sent while invalid');
  });

  testWidgets(
    'document detail: owner sees remarks, "not verified" and Replace',
    (tester) async {
      final fake = FakeCompliance()
        ..detail = DocumentDetail(
          document: doc(
            'DOC-01',
            status: 'rejected',
            display: 'correction_requested',
            decision: 'correction_requested',
            remarks: 'Holder name does not match.',
          ),
          owner: const DocumentOwner(
            id: 'ORG-M01',
            type: 'organization',
            name: 'Sentinel Demo Pharmaceuticals',
          ),
          versions: [doc('DOC-01')],
          history: [
            ActivityEvent(
              id: 'EVT-1',
              actorLabel: 'Demo regulator',
              action: 'Review decision for GMP certificate DOC-01: Correction requested',
              entityType: 'document',
              entityId: 'DOC-01',
              occurredAt: _t,
              organizationIds: const ['ORG-M01'],
            ),
          ],
          verificationNote: 'Not verified.',
          canReview: false,
          canReplace: true,
        );
      final c = await pumpApi(tester, fake, demo(UserRole.manufacturer));
      await go(tester, c, '/manufacturer/documents/DOC-01');
      expect(find.text('Correction requested'), findsWidgets);
      expect(find.textContaining('Holder name does not match.'), findsWidgets);
      expect(find.text('Not verified'), findsOneWidget);
      expect(find.byKey(const Key('review-panel')), findsNothing);
      final replace = find.byKey(const Key('replace-document'));
      await tapIt(tester, replace);
      expect(
        loc(c),
        '/manufacturer/documents/upload?type=gmp_certificate&replaces=DOC-01',
      );
      expect(find.text('Replace DOC-01'), findsOneWidget);
    },
  );

  testWidgets(
    'regulator review: remarks required, confirmation, decision sent',
    (tester) async {
      final fake = FakeCompliance()
        ..detail = DocumentDetail(
          document: doc('DOC-02'),
          owner: const DocumentOwner(
            id: 'ORG-M01',
            type: 'organization',
            name: 'Sentinel Demo Pharmaceuticals',
          ),
          versions: [doc('DOC-02')],
          history: const [],
          verificationNote: 'Not verified.',
          canReview: true,
          canReplace: false,
        );
      final c = await pumpApi(tester, fake, demo(UserRole.regulator));
      await go(tester, c, '/regulator/documents');
      expect(
        find.textContaining('Sentinel Demo Pharmaceuticals'),
        findsWidgets,
      );
      await tester.tap(find.byKey(const Key('run-expiry-check')));
      await tester.pumpAndSettle();
      expect(fake.calls, contains('expiry'));
      expect(
        find.textContaining('Expiring within 30 days: DOC-06'),
        findsOneWidget,
      );
      // Let the confirmation message disappear before tapping elsewhere.
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      await go(tester, c, '/regulator/documents/DOC-02');
      final reject = find.byKey(const Key('decision-reject'));
      await tapIt(tester, reject);
      expect(find.textContaining('at least 5 characters'), findsOneWidget);
      await tester.enterText(
        find.byKey(const Key('review-remarks')),
        'Wrong document uploaded.',
      );
      await tester.tap(reject);
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Reject'));
      await tester.pumpAndSettle();
      expect(
        fake.calls,
        contains('review DOC-02 reject Wrong document uploaded.'),
      );
    },
  );

  testWidgets('pending applicant: onboarding hub, own pages only', (
    tester,
  ) async {
    final fake = FakeCompliance();
    final c = await pumpApi(tester, fake, pendingUser);
    expect(loc(c), '/account-status');
    expect(find.text('Complete your application'), findsOneWidget);
    expect(find.text('Organisation and facility'), findsOneWidget);
    expect(find.text('Still needed'), findsOneWidget);
    final submit = tester.widget<FilledButton>(
      find.byKey(const Key('onboarding-submit')),
    );
    expect(submit.onPressed, isNull, reason: 'cannot submit with gaps');
    // Operational pages stay closed to a pending account.
    await go(tester, c, '/manufacturer/dashboard');
    expect(loc(c), '/account-status');
    await go(tester, c, '/regulator/applications');
    expect(loc(c), '/account-status');
    // Its own upload page is allowed.
    await tapIt(
      tester,
      find.byKey(const Key('onboarding-upload-manufacturing_licence')),
    );
    expect(loc(c), '/account-status/upload?type=manufacturing_licence');
    expect(find.text('Back to my application'), findsOneWidget);
    // Saving details sends only fields, never an organisation ID.
    await go(tester, c, '/account-status');
    await tapIt(tester, find.byKey(const Key('onboarding-save')));
    expect(fake.calls, contains('save Fictional Demo Labs MH'));
  });

  testWidgets('correction requested: remarks are shown to the applicant', (
    tester,
  ) async {
    final fake = FakeCompliance()
      ..state = onboardingState(
        status: ApplicationStatus.correctionRequested,
        canSubmit: true,
      );
    await pumpApi(tester, fake, pendingUser);
    expect(find.text('Correction requested'), findsWidgets);
    expect(find.text('Please upload a clearer licence.'), findsOneWidget);
    await tapIt(tester, find.byKey(const Key('onboarding-submit')));
    await tester.tap(find.widgetWithText(FilledButton, 'Submit'));
    await tester.pumpAndSettle();
    expect(fake.calls, contains('submit'));
  });

  testWidgets('regulator applications: blockers disable approval', (
    tester,
  ) async {
    final fake = FakeCompliance()
      ..appDetail = onboardingState(
        status: ApplicationStatus.submitted,
        blockers: const [
          'Manufacturing licence: must be accepted for the demo first.',
        ],
      );
    final c = await pumpApi(tester, fake, demo(UserRole.regulator));
    await go(tester, c, '/regulator/applications');
    expect(find.textContaining('Neha Applicant'), findsOneWidget);
    await tester.tap(find.textContaining('Neha Applicant'));
    await tester.pumpAndSettle();
    expect(loc(c), '/regulator/applications/USR-NEW1');
    expect(find.text('Approval is not possible yet'), findsOneWidget);
    final approve = tester.widget<FilledButton>(
      find.byKey(const Key('application-approve')),
    );
    expect(approve.onPressed, isNull);
    // Ready: approve with confirmation.
    fake.appDetail = onboardingState(
      status: ApplicationStatus.submitted,
      canApprove: true,
    );
    c.read(dataRevisionProvider.notifier).bump();
    await tester.pumpAndSettle();
    await tapIt(tester, find.byKey(const Key('application-approve')));
    await tester.tap(find.widgetWithText(FilledButton, 'Approve').last);
    await tester.pumpAndSettle();
    expect(fake.calls, contains('decide USR-NEW1 approve'));
  });

  for (final size in const [Size(390, 844), Size(800, 1100), Size(1280, 900)]) {
    testWidgets('Stage 4 pages render without layout errors at $size', (
      tester,
    ) async {
      final fake = FakeCompliance()
        ..detail = DocumentDetail(
          document: doc('DOC-01'),
          owner: const DocumentOwner(
            id: 'ORG-M01',
            type: 'organization',
            name: 'Sentinel Demo Pharmaceuticals',
          ),
          versions: [doc('DOC-01')],
          history: const [],
          verificationNote: 'Not verified.',
          canReview: true,
          canReplace: true,
        )
        ..appDetail = onboardingState(status: ApplicationStatus.submitted);
      var c = await pumpApi(
        tester,
        fake,
        demo(UserRole.manufacturer),
        size: size,
      );
      for (final p in [
        '/manufacturer/documents',
        '/manufacturer/documents/upload',
        '/manufacturer/documents/DOC-01',
        '/manufacturer/batches/BAT-01',
      ]) {
        await go(tester, c, p);
        expect(tester.takeException(), isNull, reason: p);
      }
      c = await pumpApi(tester, fake, demo(UserRole.regulator), size: size);
      for (final p in [
        '/regulator/documents',
        '/regulator/documents/DOC-01',
        '/regulator/applications',
        '/regulator/applications/USR-NEW1',
      ]) {
        await go(tester, c, p);
        expect(tester.takeException(), isNull, reason: p);
      }
      await pumpApi(tester, fake, pendingUser, size: size);
      expect(find.text('Complete your application'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
