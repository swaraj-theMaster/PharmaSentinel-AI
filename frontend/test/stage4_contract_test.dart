// Stage 4: real backend responses (recorded by backend/tools/capture_api_fixtures.py)
// parse into the Flutter models, and the compliance repository talks to the
// API correctly (multipart upload, binary downloads, errors) – fake transport.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/api_client.dart';
import 'package:pharmasentinel_ai/repositories/compliance_repository.dart';

dynamic fixture(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

class _Adapter implements HttpClientAdapter {
  _Adapter(this.route);
  final ResponseBody Function(RequestOptions o) route;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return route(options);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody _json(int status, Object body) => ResponseBody.fromString(
  jsonEncode(body),
  status,
  headers: {
    Headers.contentTypeHeader: [Headers.jsonContentType],
  },
);

ApiComplianceRepository _repo(_Adapter a) => ApiComplianceRepository(
  ApiClient(
    baseUrl: 'http://api.test/api/v1',
    dio: Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
      ..httpClientAdapter = a,
    tokenSource: ({bool forceRefresh = false}) async => 'token',
  ),
);

void main() {
  group('Stage 4 responses from the real backend', () {
    test('documents: list, detail, upload, review, expiry check', () {
      final docs = [
        for (final d in fixture('documents_manufacturer') as List)
          documentFromJson(d as Json),
      ];
      expect(docs.map((d) => d.id), ['DOC-01', 'DOC-02']);
      expect(docs.first.hasFile, isTrue);
      expect(docs.first.typeCode, 'gmp_certificate');
      expect(docs.first.displayStatus, DocumentDisplayStatus.underReview);

      final detail = documentDetailFromJson(fixture('document_detail_doc01'));
      expect(detail.document.issuingAuthority, contains('fictional'));
      expect(detail.versions.single.id, 'DOC-01');
      expect(detail.verificationNote, contains('Not verified'));
      expect(detail.canReplace, isTrue);
      expect(detail.canReview, isFalse);

      final uploaded = documentFromJson(
        (fixture('document_upload') as Json)['document'] as Json,
      );
      expect(uploaded.displayStatus, DocumentDisplayStatus.submitted);
      expect(uploaded.mimeType, 'application/pdf');
      expect(uploaded.status, isNot(DocumentStatus.verified));

      final reviewed = documentFromJson(
        (fixture('document_review') as Json)['document'] as Json,
      );
      expect(reviewed.displayStatus, DocumentDisplayStatus.correctionRequested);
      expect(reviewed.reviewRemarks, 'Fixture: number blank.');
      expect(
        documentFromJson(fixture('document_start_review') as Json).status,
        DocumentStatus.underReview,
      );
      final filtered = fixture('documents_regulator_filtered') as List;
      expect(
        documentFromJson(filtered.single as Json).ownerName,
        'Sentinel Demo Pharmaceuticals',
      );
      expect((fixture('expiry_check') as Json)['expiringSoon'], ['DOC-06']);
      expect(
        (fixture('error_unsupported_file') as Json)['code'],
        'unsupported_file',
      );
    });

    test('onboarding and account applications', () {
      final draft = onboardingFromJson(fixture('onboarding_draft'));
      expect(draft.status, ApplicationStatus.draft);
      expect(draft.user.status, AccountStatus.pending);
      expect(draft.detailsSaved, isFalse);
      expect(draft.canSubmit, isFalse);
      expect(draft.registrationDetails['organization'], 'Fixture Demo Labs');
      expect(draft.checklist.where((c) => c.required).length, 2);
      expect(draft.states.map((s) => s.$1), contains('MH'));

      final saved = onboardingFromJson(fixture('onboarding_profile'));
      expect(saved.organization!.status, AccountStatus.pending);
      expect(saved.facility!.organizationId, saved.organization!.id);

      final submitted = applicationFromJson(
        (fixture('application_submit') as Json)['application'] as Json,
      );
      expect(submitted.status, ApplicationStatus.submitted);

      final list = [
        for (final a in fixture('applications_regulator') as List)
          applicationFromJson(a as Json),
      ];
      expect(list.first.ownerName, 'Fixture Demo Labs');
      expect(list.first.requiredDocuments, 2);

      final detail = onboardingFromJson(fixture('application_detail'));
      expect(detail.canDecide, isTrue);
      expect(detail.canApprove, isFalse);
      expect(detail.approvalBlockers, hasLength(2));

      final corrected = onboardingFromJson(fixture('onboarding_correction'));
      expect(corrected.status, ApplicationStatus.correctionRequested);
      expect(corrected.canEdit, isTrue);
      expect(
        corrected.application!.decisionRemarks,
        'Fixture: upload a clearer licence.',
      );
      expect(corrected.application!.history.last.label, 'Correction requested');
    });

    test('labels use the existing carton qrId as QR payload', () {
      final sheet = fixture('labels_bat01') as Json;
      final labels = sheet['labels'] as List;
      expect(labels, hasLength(12));
      for (final l in labels) {
        final m = l as Json;
        expect(m['qrPayload'], m['qrId']);
        expect(m['qrPayload'], 'QR-${m['packageId']}');
      }
      expect(sheet['batchQrPayload'], 'BAT-01');
    });
  });

  group('ApiComplianceRepository transport', () {
    test('multipart upload sends the form fields and the file', () async {
      final a = _Adapter(
        (o) => _json(201, {
          'document': (fixture('document_upload') as Json)['document'],
          'auditEventId': 'EVT-99',
        }),
      );
      final progress = <double>[];
      final doc = await _repo(a).uploadDocument(
        UploadDocumentRequest(
          clientRequestId: 'up-1',
          typeCode: 'gmp_certificate',
          number: 'DEMO-GMP-0901',
          issuingAuthority: 'Academic GMP Inspection Office (fictional)',
          issuedOn: DateTime.utc(2026, 1, 10),
          expiresOn: DateTime.utc(2029, 1, 9),
          file: PickedFile(
            name: 'gmp.pdf',
            bytes: Uint8List.fromList(utf8.encode('%PDF-1.4 test')),
          ),
          replacesDocumentId: 'doc-01',
        ),
        onProgress: progress.add,
      );
      final req = a.requests.single;
      expect(req.path, '/documents/DOC-01/replace');
      expect(req.method, 'POST');
      final form = req.data as FormData;
      final fields = Map.fromEntries(form.fields);
      expect(fields['issuedOn'], '2026-01-10');
      expect(fields['expiresOn'], '2029-01-09');
      expect(fields['clientRequestId'], 'up-1');
      expect(form.files.single.value.filename, 'gmp.pdf');
      expect(req.headers['Authorization'], 'Bearer token');
      expect(doc.displayStatus, DocumentDisplayStatus.submitted);
    });

    test('binary downloads keep bytes, type and file name', () async {
      final pdf = Uint8List.fromList(utf8.encode('%PDF-1.4 labels'));
      final a = _Adapter(
        (o) => ResponseBody.fromBytes(
          pdf,
          200,
          headers: {
            Headers.contentTypeHeader: ['application/pdf'],
            'content-disposition': [
              'attachment; filename="BAT-01-carton-labels.pdf"',
            ],
          },
        ),
      );
      final f = await _repo(a).batchLabelsPdf('bat-01');
      expect(a.requests.single.path, '/batches/BAT-01/labels.pdf');
      expect(f.bytes, pdf);
      expect(f.mimeType, 'application/pdf');
      expect(f.fileName, 'BAT-01-carton-labels.pdf');
    });

    test('errors of binary requests become plain-English failures', () async {
      final a = _Adapter(
        (o) => _json(404, {
          'code': 'file_missing',
          'message': 'The file of DOC-02 is missing from the file store.',
          'correlationId': 'req-1',
        }),
      );
      await expectLater(
        _repo(a).documentFile('DOC-02'),
        throwsA(
          isA<AppFailure>()
              .having((f) => f.code, 'code', 'file_missing')
              .having((f) => f.correlationId, 'correlationId', 'req-1'),
        ),
      );
    });

    test(
      'mock mode never pretends: every file action needs API mode',
      () async {
        const mock = MockComplianceRepository();
        expect(mock.supportsFiles, isFalse);
        expect(
          (await mock.documentTypes(UserRole.manufacturer)).map((t) => t.code),
          ['gmp_certificate', 'manufacturing_licence', 'facility_document'],
        );
        await expectLater(
          mock.batchLabelsPdf('BAT-01'),
          throwsA(
            isA<AppFailure>().having(
              (f) => f.code,
              'code',
              'requires_api_mode',
            ),
          ),
        );
        await expectLater(mock.onboarding(), throwsA(isA<AppFailure>()));
      },
    );
  });
}
