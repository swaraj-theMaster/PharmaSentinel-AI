// Stage 9: real intelligent-surveillance API responses (recorded by backend/tools/capture_api_fixtures.py
// against the TEST emulators, small synthetic training set, real Tesseract OCR) drive a fake repository.
// Checks: the regulator surveillance / network / compliance pages, the organisation's own compliance page,
// the OCR panel of a document, honest Mock mode, privacy of the recorded responses and responsive layouts.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/features/intel/intel_views.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/intel_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

dynamic fx(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

Json fj(String name) => fx(name) as Json;

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

const _orgOf = {
  UserRole.manufacturer: 'ORG-M01',
  UserRole.warehouse: 'ORG-W01',
  UserRole.distributor: 'ORG-D01',
  UserRole.pharmacy: 'ORG-P01',
};

AppUser user(UserRole role) => AppUser(
  uid: 'USR-${role.wire}',
  role: role,
  displayName: '${role.label} (demo)',
  email: '${role.wire}@demo.example',
  status: AccountStatus.active,
  organizationId: _orgOf[role],
  isDemoAccount: true,
);

/// Plays back recorded server answers.
class FakeIntel implements IntelRepository {
  final calls = <String>[];
  @override
  bool get supported => true;
  @override
  Future<Json> overview() async => fj('intel_overview');
  @override
  Future<Json> models() async => fj('intel_models_regulator');
  @override
  Future<IntelPage> findings({
    String? kind,
    String? status,
    String? org,
    String? after,
  }) async {
    calls.add('findings kind=$kind status=$status');
    final all = fj('intel_findings_regulator');
    return IntelPage({
      'items': [
        for (final f in jlist(all['items']))
          if (kind == null || f['kind'] == kind) f,
      ],
      'next': null,
    });
  }

  @override
  Future<Json> finding(String id) async {
    final ocr = fj('intel_finding_ocr');
    return id == ocr['id'] ? ocr : fj('intel_finding_ml');
  }

  @override
  Future<Json> review(String id, String status, String? note) async {
    calls.add('review $id $status');
    return fj('intel_review');
  }

  @override
  Future<List<Json>> assessments({String? entity, String? kind}) async =>
      jlist(fj('intel_assessments_regulator')['items']);
  @override
  Future<Json> reassess(String kind, String entityId) async =>
      jlist(fj('intel_assessments_regulator')['items']).first;
  @override
  Future<Json> graph(String scope) async {
    calls.add('graph $scope');
    return fj(
      scope == 'research' ? 'intel_graph_research' : 'intel_graph_operational',
    );
  }

  @override
  Future<Json> recomputeGraph() async {
    calls.add('recompute');
    return fj('intel_graph_operational');
  }

  @override
  Future<List<Json>> ocrFor(String documentId) async => jlist(
    fj(documentId == 'BAD' ? 'intel_ocr_mismatch' : 'intel_ocr_match')['items'],
  );
  @override
  Future<void> retryOcr(String documentId) async =>
      calls.add('retry $documentId');
  @override
  Future<List<Json>> complianceList() async =>
      jlist(fj('intel_compliance_list')['items']);
  @override
  Future<Json> compliance(String orgId) async {
    calls.add('compliance $orgId');
    return fj(
      orgId == 'ORG-D01'
          ? 'intel_compliance_distributor'
          : 'intel_compliance_manufacturer',
    );
  }

  @override
  Future<Json> assessCompliance(String orgId) async {
    calls.add('assess $orgId');
    return compliance(orgId);
  }

  @override
  Future<List<Json>> complianceHistory(String orgId) async => [
    await compliance(orgId),
  ];
}

Future<FakeIntel> pumpAt(
  WidgetTester tester,
  String path, {
  UserRole role = UserRole.regulator,
  Size size = const Size(1280, 900),
  AppConfig config = apiConfig,
}) async {
  final f = FakeIntel();
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: [
        appConfigProvider.overrideWithValue(config),
        authRepositoryProvider.overrideWithValue(
          MockAuthRepository(latency: Duration.zero),
        ),
        supplyRepositoryProvider.overrideWithValue(
          MockSupplyRepository(latency: Duration.zero),
        ),
        if (config.isApi) intelRepositoryProvider.overrideWithValue(f),
        initialUserProvider.overrideWithValue(user(role)),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  ProviderScope.containerOf(tester.element(find.byType(PharmaSentinelApp)))
      .read(routerProvider)
      .go(path);
  await tester.pumpAndSettle();
  return f;
}

Future<void> showKey(WidgetTester tester, String key) async {
  final f = find.byKey(Key(key));
  await tester.scrollUntilVisible(
    f,
    300,
    scrollable: find.byType(Scrollable).first,
  );
  await tester.pumpAndSettle();
}

void main() {
  group('real Stage 9 API responses', () {
    test('model assessments, OCR, graph and compliance are well-formed', () {
      final a = jlist(fj('intel_assessments_regulator')['items']);
      expect(a, isNotEmpty);
      for (final x in a) {
        expect(x['modelVersion'], contains('-if-'));
        expect(x['status'], anyOf('assessed', 'insufficient_data'));
        if (x['status'] == 'assessed') {
          expect(x['score'], isA<num>());
          expect(x['threshold'], isA<num>());
          expect(x['explanation'], isNotEmpty);
        }
      }
      final ok = jlist(fj('intel_ocr_match')['items']).single;
      expect(ok['state'], 'completed');
      expect(
        (ok['assessment'] as Json)['label'],
        'Matched against the synthetic academic registry.',
      );
      expect((ok['assessment'] as Json)['officialVerification'], isFalse);
      final bad = jlist(fj('intel_ocr_mismatch')['items']).single;
      expect(
        (bad['assessment'] as Json)['outcome'],
        anyOf('unknown_reference', 'registry_mismatch'),
      );
      expect(bad['documentVersion'], 2);
      final g = fj('intel_graph_research');
      expect({
        for (final f in jlist(g['findings'])) f['kind'],
      }, containsAll(['unauthorized_transfer', 'circular_flow']));
      final c = fj('intel_compliance_distributor');
      // Stage 11: the default policy is 1.1 (same five components); fixtures were recaptured in Stage 11.
      expect(c['policyVersion'], 'demo-compliance-1.1');
      expect(jlist(c['components']), hasLength(5));
      // a non-regulator never receives evaluation metrics
      final dm =
          (fj('intel_models_distributor')['models'] as Json)['shipment']
              as Json;
      expect(dm.containsKey('metrics'), isFalse);
      expect(fj('error_intel_forbidden')['code'], 'forbidden');
    });

    test(
      'no patient, prescription or referral data in any Stage 9 response',
      () {
        for (final name in [
          'intel_assessments_regulator',
          'intel_findings_regulator',
          'intel_finding_ml',
          'intel_overview',
          'intel_graph_operational',
          'intel_compliance_list',
        ]) {
          final txt = jsonEncode(fx(name));
          // identifiers only: the privacy NOTE ("no patient or prescription data") is allowed
          expect(
            RegExp(r'(PAT|RX|REF|IDC)-\d').hasMatch(txt),
            isFalse,
            reason: name,
          );
        }
      },
    );
  });

  group('regulator AI surveillance', () {
    testWidgets('overview, models with test metrics, findings and review', (
      tester,
    ) async {
      final f = await pumpAt(tester, '/regulator/anomalies');
      expect(find.byKey(const Key('intel-overview')), findsOneWidget);
      expect(find.textContaining('open findings'), findsOneWidget);
      expect(find.textContaining('Completed delivery leg'), findsWidgets);
      expect(f.calls, contains('findings kind=null status=open'));
      final ocrF = fj('intel_finding_ocr');
      await showKey(tester, 'finding-${ocrF['id']}');
      await tester.tap(find.byKey(Key('finding-${ocrF['id']}')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ocr-result')), findsOneWidget);
      expect(find.textContaining('not a CDSCO'), findsWidgets);
      await tester.ensureVisible(find.byKey(const Key('review-acknowledged')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('review-acknowledged')));
      await tester.pumpAndSettle();
      expect(f.calls, contains('review ${ocrF['id']} acknowledged'));
      await tester.tap(find.text('Close'));
      await tester.pumpAndSettle();
    });

    testWidgets('ML finding shows the score, threshold and explanation', (
      tester,
    ) async {
      await pumpAt(tester, '/regulator/anomalies');
      final ml = fj('intel_finding_ml');
      await showKey(tester, 'finding-${ml['id']}');
      await tester.tap(find.byKey(Key('finding-${ml['id']}')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('assessment-explanation')), findsOneWidget);
      expect(find.textContaining('Anomaly score'), findsOneWidget);
      expect(find.textContaining('Usual range'), findsOneWidget);
      expect(find.textContaining('Method:'), findsOneWidget);
    });
  });

  group('regulator network graph', () {
    testWidgets('operational graph, research scenario findings, node detail', (
      tester,
    ) async {
      final f = await pumpAt(tester, '/regulator/network');
      expect(f.calls, contains('graph operational'));
      expect(find.byKey(const Key('graph-canvas')), findsOneWidget);
      expect(find.textContaining('No unauthorised'), findsOneWidget);
      await tester.tap(find.text('Research scenario'));
      await tester.pumpAndSettle();
      expect(f.calls, contains('graph research'));
      expect(find.textContaining('circular_flow'), findsWidgets);
      expect(find.textContaining('unauthorized_transfer'), findsWidgets);
      await tester.enterText(find.byKey(const Key('graph-search')), 'RP6');
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('graph-canvas')), findsOneWidget);
    });

    testWidgets('zoom uses buttons; the mouse wheel is left to the page', (
      tester,
    ) async {
      await pumpAt(tester, '/regulator/network');
      final viewer = tester.widget<InteractiveViewer>(
        find.byType(InteractiveViewer),
      );
      expect(viewer.scaleEnabled, isFalse);
      final tc = viewer.transformationController!;
      expect(tc.value.getMaxScaleOnAxis(), closeTo(1, 1e-9));
      await tester.tap(find.byKey(const Key('graph-zoom-in')));
      await tester.pump();
      expect(tc.value.getMaxScaleOnAxis(), closeTo(1.25, 1e-6));
      for (var i = 0; i < 20; i++) {
        await tester.tap(find.byKey(const Key('graph-zoom-in')));
      }
      await tester.pump();
      expect(tc.value.getMaxScaleOnAxis(), closeTo(4, 1e-6), reason: 'capped');
      await tester.tap(find.byKey(const Key('graph-zoom-reset')));
      await tester.pump();
      expect(tc.value.getMaxScaleOnAxis(), closeTo(1, 1e-9));
    });
  });

  group('compliance', () {
    testWidgets('regulator list and assessment detail', (tester) async {
      final f = await pumpAt(tester, '/regulator/compliance');
      expect(find.byKey(const Key('compliance-list')), findsOneWidget);
      await tester.enterText(
        find.byKey(const Key('compliance-org')),
        'org-m01',
      );
      await tester.tap(find.byKey(const Key('compliance-assess')));
      await tester.pumpAndSettle();
      expect(f.calls, contains('assess ORG-M01'));
      expect(find.byKey(const Key('compliance-card')), findsOneWidget);
      expect(find.textContaining('Priority review'), findsWidgets);
      expect(find.textContaining('evidence coverage'), findsWidgets);
    });

    testWidgets('an organisation sees only its own compliance page', (
      tester,
    ) async {
      final f = await pumpAt(
        tester,
        '/distributor/compliance',
        role: UserRole.distributor,
      );
      expect(f.calls, ['compliance ORG-D01']);
      expect(find.byKey(const Key('compliance-card')), findsOneWidget);
      expect(find.byKey(const Key('compliance-list')), findsNothing);
      expect(find.textContaining('Overall 99'), findsOneWidget);
    });
  });

  group('OCR panel', () {
    Future<FakeIntel> pumpPanel(WidgetTester tester, String id) async {
      final f = FakeIntel();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [intelRepositoryProvider.overrideWithValue(f)],
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(child: OcrPanel(documentId: id)),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return f;
    }

    testWidgets('a registry match is labelled as synthetic, never official', (
      tester,
    ) async {
      final f = await pumpPanel(tester, 'OK');
      expect(
        find.text('Matched against the synthetic academic registry.'),
        findsOneWidget,
      );
      expect(find.textContaining('not a probability'), findsOneWidget);
      expect(find.text('referenceNumber'), findsOneWidget);
      await tester.tap(find.byKey(const Key('ocr-retry')));
      await tester.pumpAndSettle();
      expect(f.calls, ['retry OK']);
    });

    testWidgets('a wrong printed number is shown as a problem', (tester) async {
      await pumpPanel(tester, 'BAD');
      expect(find.textContaining('version 2'), findsOneWidget);
      expect(
        find.textContaining('Matched against the synthetic'),
        findsNothing,
      );
    });
  });

  group('Mock mode is honest', () {
    for (final path in [
      '/regulator/anomalies',
      '/regulator/network',
      '/regulator/compliance',
    ]) {
      testWidgets('$path shows no invented scores', (tester) async {
        await pumpAt(tester, path, config: AppConfig.mockDefault);
        expect(find.text('Needs the local server'), findsOneWidget);
        expect(find.textContaining('ROC-AUC'), findsNothing);
        expect(find.textContaining('Overall'), findsNothing);
      });
    }
  });

  group('responsive layouts', () {
    for (final w in [390.0, 800.0, 1280.0]) {
      testWidgets('surveillance, network and compliance at ${w.toInt()} px', (
        tester,
      ) async {
        for (final p in [
          '/regulator/anomalies',
          '/regulator/network',
          '/regulator/compliance',
        ]) {
          await pumpAt(tester, p, size: Size(w, 900));
          expect(tester.takeException(), isNull, reason: '$p at $w');
        }
      });
    }
  });
}
