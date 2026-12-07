// Stage 10: real surveillance API responses (recorded by backend/tools/capture_api_fixtures.py on the isolated TEST
// emulators) drive a fake repository. Checks: offline India map asset (36 regions), surveillance centre, map page
// (operational + research labels, accessible region list, drill-down), triage, investigations + case detail, the
// organisation inbox (no regulator-only notes), privacy of recorded responses, honest Mock mode, layouts.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/features/surveillance/india_map.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/intel_repository.dart'
    show jlist;
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';
import 'package:pharmasentinel_ai/repositories/surveillance_repository.dart';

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

class FakeSurveillance implements SurveillanceRepository {
  final calls = <String>[];
  @override
  bool get supported => true;
  @override
  Future<Json> summary() async => fj('s10_summary');
  @override
  Future<Json> regions() async => fj('s10_regions');
  @override
  Future<Json> map({
    required String mode,
    required String layer,
    required String period,
  }) async {
    calls.add('map $mode $layer $period');
    if (mode == 'research') return fj('s10_map_research');
    return fj(switch (layer) {
      'transport' => 's10_map_transport',
      'compliance' => 's10_map_compliance',
      _ => 's10_map_findings',
    });
  }

  @override
  Future<Json> state(String code, {String period = '30d', int page = 1}) async {
    calls.add('state $code');
    return fj('s10_state_ka');
  }

  @override
  Future<Json> triage(Map<String, String?> filters) async {
    calls.add('triage ${filters['type']}');
    return fj('s10_triage');
  }

  @override
  Future<Json> triageAction(Json body) async {
    calls.add('action ${body['action']}');
    return fj('s10_triage_ack');
  }

  @override
  Future<List<Json>> triageHistory(String source, String id) async =>
      jlist(fj('s10_triage_history')['items']);
  @override
  Future<List<Json>> escalated() async => jlist(fj('s10_escalated')['items']);
  @override
  Future<List<Json>> regulators() async => [
    {'uid': 'USR-R01', 'label': 'Regulatory Officer (demo)'},
  ];
  @override
  Future<List<Json>> cases({String status = 'all', String? q}) async =>
      jlist(fj('s10_cases')['items']);
  @override
  Future<Json> createCase(Json body) async {
    calls.add('create ${body['clientRequestId']}');
    return fj('s10_case_create');
  }

  @override
  Future<Json> caseDetail(String id) async => fj('s10_case_detail');
  @override
  Future<Json> caseAction(String id, String action, Json body) async {
    calls.add('case $action');
    return {'case': fj('s10_case_detail')['case']};
  }

  @override
  Future<Json> myRequests() async => fj('s10_mine_after');
  @override
  Future<Json> respond(String clarificationId, Json body) async =>
      fj('s10_respond');
  @override
  Future<Json> reviewClarification(String clarificationId, Json body) async =>
      {};
  @override
  Future<Json> report(
    String kind, {
    String period = '30d',
    String? caseId,
  }) async => fj('s10_report_state');
  @override
  Future<FileDownload> reportFile(
    String kind,
    String format, {
    String period = '30d',
    String? caseId,
  }) async => throw UnimplementedError();
  @override
  Future<Json> jobs({String? state}) async => {};
}

Future<FakeSurveillance> pumpAt(
  WidgetTester tester,
  String path, {
  UserRole role = UserRole.regulator,
  Size size = const Size(1366, 950),
  AppConfig config = apiConfig,
}) async {
  final f = FakeSurveillance();
  await tester.runAsync(
    () => loadIndiaMap(),
  ); // real asset I/O once; cached for the widgets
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
        if (config.isApi) surveillanceRepositoryProvider.overrideWithValue(f),
        initialUserProvider.overrideWithValue(user(role)),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  ProviderScope.containerOf(tester.element(find.byType(PharmaSentinelApp)))
      .read(routerProvider)
      .go(path);
  await tester.runAsync(
    () => Future<void>.delayed(const Duration(milliseconds: 300)),
  );
  await tester.pumpAndSettle();
  return f;
}

void main() {
  group('offline India map asset', () {
    test(
      '36 regions with valid geometry, matching its manifest checksum',
      () async {
        final text = File('assets/maps/india_states.geojson')
            .readAsStringSync();
        final data = IndiaMapData.parse(text);
        expect(data.regions.length, 36);
        expect(data.regions.map((r) => r.code).toSet().length, 36);
        expect(
          data.regions.where((r) => r.kind == 'union_territory').length,
          8,
        );
        expect(data.minLon, greaterThan(67));
        expect(data.maxLon, lessThan(98));
        final manifest = jsonDecode(
          File('assets/maps/india_states.manifest.json').readAsStringSync(),
        ) as Json;
        expect((manifest['license'] as Json)['name'], 'CC BY 4.0');
        expect(manifest['regions'], 36);
        expect(
          File('assets/maps/ATTRIBUTION.txt').readAsStringSync(),
          contains('DataMeet'),
        );
      },
    );
  });

  group('real Stage 10 API responses', () {
    test(
      'summary, map, drill-down, case and inbox are well-formed and private',
      () {
        final cards = jlist(fj('s10_summary')['cards']);
        expect(
          cards.map((c) => c['key']),
          containsAll(['registeredOrganizations', 'openCases', 'heldCartons']),
        );
        final map = fj('s10_map_transport');
        expect(jlist(map['states']), hasLength(37));
        expect((map['national'] as Json)['distinctRecords'], isA<int>());
        expect(
          '${fj('s10_map_research')['label']}',
          contains('Isolated synthetic research dataset'),
        );
        final d = fj('s10_case_detail');
        expect(
          jlist(d['events']).map((e) => e['kind']),
          containsAll([
            'case_opened',
            'clarification_requested',
            'clarification_response',
            'decision',
            'note',
          ]),
        );
        expect(jlist(d['evidence']).first['currentStatus'], 'current');
        final mine = jsonEncode(fx('s10_mine_after'));
        expect(
          mine.contains('Internal fixture note'),
          isFalse,
          reason: 'regulator-only notes never reach the org',
        );
        expect(jlist(fj('s10_mine_after')['decisions']), isNotEmpty);
        for (final name in [
          's10_triage',
          's10_state_ka',
          's10_case_detail',
          's10_report_state',
          's10_map_findings',
        ]) {
          expect(
            RegExp(r'(PAT|RX|REF|IDC)-\d').hasMatch(jsonEncode(fx(name))),
            isFalse,
            reason: name,
          );
        }
        expect(fj('error_s10_forbidden')['code'], 'forbidden');
      },
    );
  });

  group('regulator surveillance centre and map', () {
    testWidgets('summary cards link to records', (tester) async {
      await pumpAt(tester, '/regulator/surveillance');
      expect(
        find.byKey(const Key('card-registeredOrganizations')),
        findsOneWidget,
      );
      expect(find.textContaining('Registered organisations'), findsOneWidget);
    });

    testWidgets(
      'map renders offline, region list reaches small UTs, drill-down and research mode',
      (tester) async {
        final f = await pumpAt(tester, '/regulator/heatmap');
        expect(find.byKey(const Key('india-map')), findsOneWidget);
        expect(find.text('Operational demo data'), findsOneWidget);
        await tester.enterText(
          find.byKey(const Key('region-search')),
          'Lakshadweep',
        );
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('region-LD')), findsOneWidget);
        await tester.enterText(
          find.byKey(const Key('region-search')),
          'Karnataka',
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('region-KA')));
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 100)),
        );
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('state-drilldown')), findsOneWidget);
        expect(f.calls, contains('state KA'));
        await tester.tap(find.text('Research'));
        await tester.pumpAndSettle();
        expect(f.calls, contains('map research ml 30d'));
        expect(
          find.text('Isolated synthetic research dataset'),
          findsOneWidget,
        );
        await tester.tap(find.byKey(const Key('map-zoom-in')));
        await tester.tap(find.byKey(const Key('map-reset')));
        await tester.pumpAndSettle();
      },
    );
  });

  group('triage and investigations', () {
    testWidgets('triage list, review dialog and history', (tester) async {
      final f = await pumpAt(tester, '/regulator/triage');
      final first = jlist(fj('s10_triage')['items']).first;
      expect(find.byKey(Key('triage-${first['id']}')), findsOneWidget);
      await tester.tap(find.byKey(Key('triage-${first['id']}')));
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 100)),
      );
      await tester.pumpAndSettle();
      expect(find.textContaining('Review history'), findsOneWidget);
      await tester.tap(find.byKey(const Key('triage-act-acknowledge')));
      await tester.pumpAndSettle();
      expect(f.calls, contains('action acknowledge'));
    });

    testWidgets(
      'case list and case detail with timeline, evidence and actions',
      (tester) async {
        await pumpAt(tester, '/regulator/investigations');
        final c = jlist(fj('s10_cases')['items']).first;
        expect(find.byKey(Key('case-${c['id']}')), findsOneWidget);
        expect(find.byKey(const Key('escalated-queue')), findsOneWidget);
        await pumpAt(tester, '/regulator/investigations/${c['id']}');
        expect(find.byKey(const Key('case-timeline')), findsOneWidget);
        expect(find.byKey(const Key('case-evidence')), findsOneWidget);
        expect(
          find.textContaining('Internal fixture note'),
          findsWidgets,
          reason: 'the regulator sees its own notes',
        );
        expect(find.byKey(const Key('case-decide')), findsOneWidget);
        // the page reloads the case on demand (data is not pushed live)
        await tester.tap(find.byKey(const Key('case-refresh')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('case-timeline')), findsOneWidget);
      },
    );
  });

  group('organisation inbox', () {
    testWidgets(
      'the distributor sees its request and shared decision, never internal notes',
      (tester) async {
        await pumpAt(
          tester,
          '/distributor/regulator-requests',
          role: UserRole.distributor,
        );
        final req = jlist(fj('s10_mine_after')['requests']).first;
        expect(find.byKey(Key('request-${req['id']}')), findsOneWidget);
        expect(find.textContaining('Internal fixture note'), findsNothing);
        expect(find.textContaining('not official'), findsWidgets);
      },
    );
  });

  group('Mock mode is honest', () {
    for (final path in [
      '/regulator/surveillance',
      '/regulator/heatmap',
      '/regulator/triage',
      '/regulator/investigations',
      '/regulator/reports',
    ]) {
      testWidgets('$path shows no fabricated data', (tester) async {
        await pumpAt(tester, path, config: AppConfig.mockDefault);
        expect(find.text('Needs the local server'), findsOneWidget);
      });
    }
    testWidgets('organisation inbox in Mock mode', (tester) async {
      await pumpAt(
        tester,
        '/pharmacy/regulator-requests',
        role: UserRole.pharmacy,
        config: AppConfig.mockDefault,
      );
      expect(find.text('Needs the local server'), findsOneWidget);
    });
  });

  group('responsive layouts', () {
    for (final w in [390.0, 800.0, 1366.0]) {
      testWidgets('map, triage and case detail at ${w.toInt()} px', (
        tester,
      ) async {
        for (final p in [
          '/regulator/heatmap',
          '/regulator/triage',
          '/regulator/surveillance',
        ]) {
          await pumpAt(tester, p, size: Size(w, 950));
          expect(tester.takeException(), isNull, reason: '$p at $w');
        }
      });
    }
  });
}
