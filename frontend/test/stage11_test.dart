// Stage 11: real administration API responses (recorded by backend/tools/capture_api_fixtures.py on the isolated
// TEST emulators) drive a fake repository. Checks: product catalogue (draft product, versions), trading partners
// (pending request, links), regulator relationships + synthetic registry (no evaluation answers), setup checklist,
// compliance policy comparison, new statuses (loss disposition), honest Mock mode and narrow layouts.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/features/admin/admin_views.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/admin_repository.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/intel_repository.dart'
    show jlist;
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

class FakeAdmin implements AdminRepository {
  FakeAdmin({this.checklistName = 's11_checklist_manufacturer'});
  final String checklistName;
  final calls = <String>[];
  @override
  bool get supported => true;
  @override
  Future<Json> checklist() async => fj(checklistName);
  @override
  Future<Json> products({String? status, String? q}) async =>
      fj('s11_products');
  @override
  Future<Json> product(String id) async => fj('s11_product_detail');
  @override
  Future<Json> createProduct(Json body) async {
    calls.add('create ${body['productCode']}');
    return fj('s11_product_create');
  }

  @override
  Future<Json> updateProduct(String id, Json body) async =>
      fj('s11_product_create');
  @override
  Future<Json> productStatus(String id, Json body) async {
    calls.add('status ${body['status']}');
    return fj('s11_product_create');
  }

  @override
  Future<Json> myFacilities() async => fj('s11_facilities_distributor');
  @override
  Future<Json> updateFacility(String id, Json body) async => {};
  @override
  Future<Json> updateTruck(Json body) async => {};
  @override
  Future<Json> links() async => fj('s11_links_pharmacy');
  @override
  Future<List<Json>> candidates(String type) async =>
      jlist(fj('s11_candidates')['items']);
  @override
  Future<Json> requestLink(Json body) async => fj('s11_link_request');
  @override
  Future<Json> linkAction(String requestId, String action, Json body) async {
    calls.add('link $action');
    return fj('s11_link_request');
  }

  @override
  Future<Json> deactivateLink(String linkId, Json body) async => {};
  @override
  Future<Json> registry({String? q}) async => fj('s11_registry');
  @override
  Future<Json> createRegistry(Json body) async => fj('s11_registry_create');
  @override
  Future<Json> updateRegistry(String id, Json body) async =>
      fj('s11_registry_create');
  @override
  Future<FileDownload> registrySample(String id) async =>
      throw UnimplementedError();
  @override
  Future<Json> complianceCompare(String orgId) async =>
      fj('s11_compliance_compare');
  @override
  Future<Json> assessCompliance(String orgId, {String? policy}) async =>
      fj('s11_compliance_v11');
}

class RegulatorAdmin extends FakeAdmin {
  @override
  Future<Json> links() async => fj('s11_links_regulator');
}

Future<FakeAdmin> pumpAt(
  WidgetTester tester,
  String path, {
  UserRole role = UserRole.manufacturer,
  AppConfig config = apiConfig,
  FakeAdmin? fake,
  Size size = const Size(1366, 900),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  final f = fake ?? FakeAdmin();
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
        if (config.isApi) adminRepositoryProvider.overrideWithValue(f),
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
  group('real Stage 11 API responses', () {
    test(
      'catalogue, links, registry, checklist and compliance are well-formed',
      () {
        final created = fj('s11_product_create')['product'] as Json;
        expect(created['status'], 'draft');
        expect(created['specVersion'], 1);
        expect(jlist(created['versions']).single['version'], 1);
        final products = jlist(fj('s11_products')['items']);
        expect(products.any((p) => p['status'] == 'draft'), isTrue);
        expect(
          products.where((p) => p['legacy'] == true).length,
          greaterThan(0),
          reason:
              'seeded products stay usable and are marked as pre-versioning',
        );
        final req = fj('s11_link_request')['request'] as Json;
        expect(req['status'], 'requested');
        expect(req['counterpartyOrgId'], 'ORG-D02');
        expect(
          jlist(fj('s11_links_regulator')['requests'])
              .any((r) => r['id'] == req['id']),
          isTrue,
        );
        final reg = jsonEncode(fx('s11_registry'));
        expect(reg.contains('groundTruth'), isFalse);
        expect(reg.contains('expectedOutcome'), isFalse);
        expect(fj('error_s11_registry_forbidden')['code'], 'forbidden');
        final cl = fj('s11_checklist_manufacturer');
        expect(
          jlist(cl['items']).map((i) => i['key']),
          containsAll(['profile', 'documents', 'products', 'links']),
        );
        final cmp = fj('s11_compliance_compare');
        expect((cmp['policies'] as List), [
          'demo-compliance-1.0',
          'demo-compliance-1.1',
        ]);
        expect(
          fj('s11_compliance_v11')['policyVersion'],
          'demo-compliance-1.1',
        );
        expect(
          jlist(fj('s11_facilities_distributor')['states']),
          hasLength(36),
        );
      },
    );

    test('new loss-disposition statuses parse', () {
      expect(
        byWire(OrderStatus.values, (s) => s.wire, 'completed_with_loss'),
        OrderStatus.completedWithLoss,
      );
      expect(OrderStatus.completedWithLoss.isOpen, isFalse);
      expect(
        byWire(ShipmentStatus.values, (s) => s.wire, 'received_with_loss'),
        ShipmentStatus.receivedWithLoss,
      );
      expect(ShipmentStatus.receivedWithLoss.isActive, isFalse);
      expect(
        byWire(PackageState.values, (s) => s.wire, 'written_off'),
        PackageState.writtenOff,
      );
    });
  });

  group('manufacturer catalogue and setup', () {
    testWidgets('catalogue lists draft + seeded products and opens versions', (
      tester,
    ) async {
      await pumpAt(tester, '/manufacturer/products');
      final created = fj('s11_product_create')['product'] as Json;
      expect(find.byKey(Key('product-${created['id']}')), findsOneWidget);
      expect(find.textContaining('Draft – not usable yet'), findsWidgets);
      expect(find.textContaining('seeded (before versioning)'), findsWidgets);
      await tester.tap(find.byKey(Key('product-${created['id']}')));
      await tester.pumpAndSettle();
      expect(find.text('Specification versions'), findsOneWidget);
      expect(find.byKey(const Key('product-activate')), findsOneWidget);
    });

    testWidgets('new product form validates on the server, not invented', (
      tester,
    ) async {
      final f = await pumpAt(tester, '/manufacturer/products');
      await tester.tap(find.byKey(const Key('product-create')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const Key('product-code')),
        'DEMO-PRD-777',
      );
      await tester.enterText(
        find.byKey(const Key('product-name')),
        'Demo tabs',
      );
      await tester.tap(find.byKey(const Key('product-save')));
      await tester.pumpAndSettle();
      expect(f.calls, contains('create DEMO-PRD-777'));
    });

    testWidgets('setup checklist: hidden when complete, next step otherwise', (
      tester,
    ) async {
      expect(fj('s11_checklist_manufacturer')['complete'], isTrue);
      await pumpAt(tester, '/manufacturer/dashboard');
      expect(find.byKey(const Key('setup-checklist')), findsNothing);
      expect(fj('s11_checklist_driver')['complete'], isFalse);
      await pumpAt(
        tester,
        '/driver/dashboard',
        role: UserRole.driver,
        fake: FakeAdmin(checklistName: 's11_checklist_driver'),
      );
      expect(find.byKey(const Key('setup-checklist')), findsOneWidget);
      expect(
        find.textContaining('Finish your setup (3 of 4 done)'),
        findsOneWidget,
      );
      expect(find.textContaining('Next: On duty'), findsOneWidget);
    });
  });

  group('trading partners, regulator administration', () {
    testWidgets('pharmacy partners page: facility, pending request, links', (
      tester,
    ) async {
      await pumpAt(tester, '/pharmacy/partners', role: UserRole.pharmacy);
      final req = fj('s11_link_request')['request'] as Json;
      expect(find.byKey(Key('slr-${req['id']}')), findsOneWidget);
      expect(find.byKey(const Key('link-request')), findsOneWidget);
      expect(find.text('My facility'), findsOneWidget);
      expect(
        find.byKey(Key('accept-${req['id']}')),
        findsNothing,
        reason: 'the requester never accepts its own request',
      );
    });

    testWidgets('regulator sees requests but authorises only agreed ones', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/regulator/partners',
        role: UserRole.regulator,
        fake: RegulatorAdmin(),
      );
      final req = fj('s11_link_request')['request'] as Json;
      expect(find.byKey(Key('slr-${req['id']}')), findsOneWidget);
      expect(
        find.byKey(Key('authorize-${req['id']}')),
        findsNothing,
        reason: 'not accepted by the counterparty yet',
      );
      expect(find.textContaining('Trading relationships ('), findsOneWidget);
    });

    testWidgets('synthetic registry page lists fictional entries', (
      tester,
    ) async {
      await pumpAt(tester, '/regulator/registry', role: UserRole.regulator);
      final first = jlist(fj('s11_registry')['items']).first;
      expect(find.byKey(Key('registry-${first['id']}')), findsOneWidget);
      expect(find.byKey(const Key('registry-create')), findsOneWidget);
      expect(find.textContaining('not a government register'), findsWidgets);
    });
  });

  group('honest Mock mode and layouts', () {
    testWidgets(
      'Mock mode: partners need the server; products keep the offline list',
      (tester) async {
        await pumpAt(
          tester,
          '/pharmacy/partners',
          role: UserRole.pharmacy,
          config: AppConfig.mockDefault,
        );
        expect(find.text('Needs the local server'), findsOneWidget);
        await pumpAt(
          tester,
          '/manufacturer/products',
          config: AppConfig.mockDefault,
        );
        expect(find.text('Needs the local server'), findsNothing);
      },
    );

    for (final w in [390.0, 800.0]) {
      testWidgets('partners and catalogue at ${w.toInt()} px', (tester) async {
        await pumpAt(
          tester,
          '/distributor/partners',
          role: UserRole.distributor,
          size: Size(w, 900),
        );
        expect(tester.takeException(), isNull);
        await pumpAt(tester, '/manufacturer/products', size: Size(w, 900));
        expect(tester.takeException(), isNull);
      });
    }
  });

  testWidgets('compliance comparison card explains both policies', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [adminRepositoryProvider.overrideWithValue(FakeAdmin())],
        child: const MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: ComplianceCompareCard(orgId: 'ORG-W01'),
            ),
          ),
        ),
      ),
    );
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 100)),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('compliance-compare')), findsOneWidget);
    expect(find.textContaining('Policy 1.0:'), findsOneWidget);
    expect(find.textContaining('Policy 1.1:'), findsOneWidget);
    expect(
      find.textContaining('Earlier assessments are never changed'),
      findsOneWidget,
    );
  });
}
