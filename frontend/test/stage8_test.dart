// Stage 8: real ledger API responses (recorded from an isolated Anvil chain + the test emulators by
// backend/tools/capture_api_fixtures.py) parse into the Flutter models; the regulator Blockchain
// Explorer, the integrity report and the evidence panels work with a fake repository built from
// those responses; Mock mode never shows blockchain data; responsive layouts.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/ledger_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';

dynamic fx(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

AppUser user(UserRole role) => AppUser(
  uid: 'USR-${role.wire}',
  role: role,
  displayName: '${role.label} (demo)',
  email: '${role.wire}@demo.example',
  status: AccountStatus.active,
  organizationId: role == UserRole.regulator ? null : 'ORG-M01',
  isDemoAccount: true,
);

/// Plays back recorded server answers.
class FakeLedger implements LedgerRepository {
  String verifyFx = 'ledger_verify_ok';
  final calls = <String>[];
  @override
  bool get supported => true;
  @override
  Future<LedgerNetworkStatus> status() async =>
      LedgerNetworkStatus(fx('ledger_status_regulator') as Json);
  @override
  Future<LedgerPage> events({
    String? q,
    String? type,
    String? status,
    String? origin,
    String? after,
    int limit = 25,
  }) async {
    calls.add('events q=$q type=$type status=$status');
    return LedgerPage(fx('ledger_events_regulator') as Json);
  }

  @override
  Future<LedgerEventDetail> event(String id) async =>
      LedgerEventDetail(fx('ledger_event_detail') as Json);
  @override
  Future<EvidenceSummary> evidence(String ref) async =>
      EvidenceSummary(fx('ledger_evidence_manufacturer') as Json);
  @override
  Future<List<LedgerEvent>> timeline(String ref) async => [
    for (final e in ((fx('ledger_timeline_carton') as Json)['items'] as List))
      LedgerEvent(e as Json),
  ];
  @override
  Future<Json> transaction(String hash) async => fx('ledger_tx_detail') as Json;
  @override
  Future<Json> block(String number) async => fx('ledger_block_detail') as Json;
  @override
  Future<VerifyReport> verify(String scope, String? id) async {
    calls.add('verify $scope $id');
    return VerifyReport(fx(verifyFx) as Json);
  }
}

Future<FakeLedger> pumpAt(
  WidgetTester tester,
  String path, {
  FakeLedger? fake,
  UserRole role = UserRole.regulator,
  Size size = const Size(1280, 900),
  AppConfig config = apiConfig,
}) async {
  final f = fake ?? FakeLedger();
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
        if (config.isApi) ledgerRepositoryProvider.overrideWithValue(f),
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

Future<void> tapKey(WidgetTester tester, String key) async {
  final f = find.byKey(Key(key));
  await Scrollable.ensureVisible(tester.element(f), alignment: 0.5);
  await tester.pumpAndSettle();
  await tester.tap(f);
  await tester.pumpAndSettle();
}

void main() {
  group('real ledger API responses parse', () {
    test('status, events, detail, evidence, verify', () {
      final st = LedgerNetworkStatus(fx('ledger_status_regulator') as Json);
      expect(st.available, isTrue);
      expect(st.identityOk, isTrue);
      // (fixtures come from Anvil, whose eth_gasPrice is only a suggestion; the fee actually paid is
      // the receipt's – 0 below. The Besu network itself reports 0: backend test_stage8_besu.py)
      expect(st.contractAddress, startsWith('0x'));
      expect(st.count('confirmed'), greaterThan(0));
      final page = LedgerPage(fx('ledger_events_regulator') as Json);
      expect(page.items, isNotEmpty);
      for (final e in page.items) {
        expect(e.confirmed, isTrue);
        expect(e.tx!.hash, matches(RegExp(r'^0x[0-9a-f]{64}$')));
        expect(e.tx!.feeWei, 0);
        expect(e.payloadHash, matches(RegExp(r'^0x[0-9a-f]{64}$')));
      }
      final d = LedgerEventDetail(fx('ledger_event_detail') as Json);
      expect(d.checkStatus, 'confirmed_matching');
      expect(d.recomputedHash, d.event.payloadHash);
      expect(d.onChain!['payloadHash'], d.event.payloadHash);
      final pending = EvidenceSummary(fx('ledger_evidence_pending') as Json);
      expect(pending.overall, 'pending');
      expect(pending.items.every((e) => e.tx == null), isTrue);
      final ok = VerifyReport(fx('ledger_verify_ok') as Json);
      expect(ok.status, 'confirmed_matching');
      final bad = VerifyReport(fx('ledger_verify_mismatch') as Json);
      expect(bad.status, 'state_mismatch');
      final rem = (bad.cartons.first['comparison'] as List)
          .cast<Json>()
          .firstWhere((x) => x['field'] == 'remainingUnits');
      expect(rem['expected'], 100);
      expect(rem['recorded'], 95);
      expect(bad.alertIds, hasLength(1));
    });

    test('no patient data in any recorded ledger response', () {
      for (final name in [
        'ledger_events_regulator',
        'ledger_event_detail',
        'ledger_timeline_carton',
        'ledger_evidence_manufacturer',
      ]) {
        final txt = jsonEncode(fx(name));
        expect(txt.contains('PAT-'), isFalse, reason: name);
        expect(txt.contains('RX-'), isFalse, reason: name);
        expect(txt.contains('patient'), isFalse, reason: name);
      }
    });
  });

  group('regulator Blockchain Explorer', () {
    testWidgets('network status, events and event detail', (tester) async {
      await pumpAt(tester, '/regulator/ledger');
      expect(find.byKey(const Key('ledger-network')), findsOneWidget);
      expect(
        find.text('Connected – chain and contract verified'),
        findsOneWidget,
      );
      expect(find.textContaining('confirmed'), findsWidgets);
      final first = LedgerPage(fx('ledger_events_regulator') as Json)
          .items
          .first;
      await tester.scrollUntilVisible(
        find.byKey(Key('ledger-event-${first.id}')),
        300,
        scrollable: find.byType(Scrollable).first,
      );
      await tapKey(tester, 'ledger-event-${first.id}');
      expect(find.text('Ledger event'), findsOneWidget);
      expect(find.textContaining('Payload hash'), findsOneWidget);
      expect(find.byTooltip('Copy Transaction'), findsOneWidget);
    });

    testWidgets('search and integrity verification report', (tester) async {
      final f = await pumpAt(
        tester,
        '/regulator/ledger',
        fake: FakeLedger()..verifyFx = 'ledger_verify_mismatch',
      );
      await tester.enterText(find.byKey(const Key('ledger-search')), 'PKG-030');
      await tapKey(tester, 'ledger-search-button');
      expect(f.calls.last, startsWith('events q=PKG-030'));
      await tester.enterText(find.byKey(const Key('verify-id')), 'PKG-030');
      await tapKey(tester, 'verify-button');
      expect(find.byKey(const Key('verify-report')), findsOneWidget);
      expect(
        find.text('Database differs from the blockchain-backed evidence'),
        findsWidgets,
      );
      expect(find.text('95'), findsOneWidget);
    });

    testWidgets('Mock mode never shows blockchain data', (tester) async {
      await pumpAt(tester, '/regulator/ledger', config: AppConfig.mockDefault);
      expect(
        find.text('Needs the local server and blockchain'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('ledger-network')), findsNothing);
      expect(find.textContaining('0x'), findsNothing);
    });

    for (final size in const [
      Size(390, 844),
      Size(800, 1000),
      Size(1280, 900),
    ]) {
      testWidgets('explorer layout at ${size.width.toInt()} px', (
        tester,
      ) async {
        await pumpAt(
          tester,
          '/regulator/ledger',
          size: size,
          fake: FakeLedger()..verifyFx = 'ledger_verify_mismatch',
        );
        expect(tester.takeException(), isNull);
        await tester.enterText(find.byKey(const Key('verify-id')), 'PKG-030');
        await tapKey(tester, 'verify-button');
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('evidence panels on role pages', () {
    test('mock repository refuses honestly', () async {
      const m = MockLedgerRepository();
      expect(m.supported, isFalse);
      await expectLater(
        m.evidence('BAT-01'),
        throwsA(
          isA<AppFailure>().having((e) => e.code, 'code', 'requires_api_mode'),
        ),
      );
    });

    testWidgets('manufacturer batch page shows real evidence', (tester) async {
      await pumpAt(
        tester,
        '/manufacturer/batches/BAT-01',
        role: UserRole.manufacturer,
      );
      final panel = find.byKey(const Key('evidence-BAT-01'));
      await tester.scrollUntilVisible(
        panel,
        300,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Protected on the blockchain'), findsOneWidget);
      await tester.tap(find.text('Show events'));
      await tester.pumpAndSettle();
      expect(find.byTooltip('Copy Tx'), findsWidgets);
    });

    testWidgets('Mock mode batch page shows no blockchain data', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/manufacturer/batches/BAT-01',
        role: UserRole.manufacturer,
        config: AppConfig.mockDefault,
      );
      final panel = find.byKey(const Key('evidence-BAT-01'));
      await tester.scrollUntilVisible(
        panel,
        300,
        scrollable: find.byType(Scrollable).first,
      );
      expect(
        find.textContaining('Mock mode never shows blockchain data'),
        findsOneWidget,
      );
      expect(find.text('Protected on the blockchain'), findsNothing);
    });
  });
}
