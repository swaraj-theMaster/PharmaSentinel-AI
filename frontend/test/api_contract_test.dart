// Stage 3: the Flutter models parse REAL responses of the Python backend.
//
// test/api_fixtures/*.json were recorded from the running FastAPI app against
// the Firestore + Auth emulators (backend/tools/capture_api_fixtures.py).
// The second group checks the HTTP client behaviour with a fake transport.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/api_client.dart';
import 'package:pharmasentinel_ai/repositories/api_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/firebase_auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/supply_repository.dart';
import 'package:shared_preferences/shared_preferences.dart';

dynamic fixture(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

List<T> each<T>(String name, T Function(Json) f) => [
  for (final x in fixture(name) as List) f(x as Json),
];

/// Answers requests from a routing function; records every request.
class FakeAdapter implements HttpClientAdapter {
  FakeAdapter(this.route);
  final (int, Object?) Function(RequestOptions o, int call) route;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    final (status, body) = route(options, requests.length);
    if (status == 0) {
      throw DioException.connectionError(
        requestOptions: options,
        reason: 'connection refused',
      );
    }
    return ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

ApiClient client(FakeAdapter a, {List<bool>? refreshes}) {
  final dio = Dio(BaseOptions(baseUrl: 'http://api.test/api/v1'))
    ..httpClientAdapter = a;
  return ApiClient(
    baseUrl: 'http://api.test/api/v1',
    dio: dio,
    tokenSource: ({bool forceRefresh = false}) async {
      refreshes?.add(forceRefresh);
      return forceRefresh ? 'fresh-token' : 'old-token';
    },
  );
}

const viewer = Viewer(uid: 'USR-M01', role: UserRole.manufacturer);

void main() {
  group('real backend responses parse into the Flutter models', () {
    test('records and portal views', () {
      expect(
        appUserFromJson(fixture('me_manufacturer')).organizationId,
        'ORG-M01',
      );
      final ref = referenceDataFromJson(fixture('reference_data'));
      expect(ref.organizations.length, 7);
      expect(ref.trucks['TRK-05']!.capacityCartons, 20);
      for (final role in [
        'manufacturer',
        'warehouse',
        'distributor',
        'pharmacy',
        'regulator',
        'driver',
      ]) {
        expect(dashboardFromJson(fixture('dashboard_$role')).kpis, isNotEmpty);
      }
      expect(each('alerts_regulator', alertFromJson).length, 10);
      expect(each('audit_regulator', activityFromJson), isNotEmpty);
      expect(each('notifications_warehouse', notificationFromJson), isNotEmpty);
      expect(each('batches_regulator', batchFromJson).length, 4);
      final trace = batchTraceFromJson(fixture('batch_trace_bat01'));
      expect(trace.packages.length, 12);
      expect(trace.cartonsByLocation['Bhiwandi Storage Hub'], 8);
      expect(each('inventory_warehouse', inventoryLineFromJson), isNotEmpty);
      expect(each('orders_sales_warehouse', orderViewFromJson), isNotEmpty);
      expect(each('shipments_all', shipmentViewFromJson).length, 6);
      expect(
        each('transport_records_warehouse', transportRequestFromJson),
        isNotEmpty,
      );
      final work = driverWorkFromJson(fixture('driver_work_busy'));
      expect(work.active!.shipment.id, 'SHP-01');
      expect(work.manifest.length, 4);
      expect(each('documents_regulator', documentFromJson).length, 7);
      expect(each('telemetry_regulator', sensorViewFromJson).length, 4);
      expect(each('dispensing_pharmacy', dispensingFromJson).length, 4);
      expect(each('heatmap_regulator', stateActivityFromJson), isNotEmpty);
      expect(each('organizations_regulator', organizationFromJson).length, 7);
    });

    test('Stage 2 operation responses', () {
      expect(
        eligibilityFromJson(fixture('batch_eligibility')).eligible,
        isTrue,
      );
      final created = createBatchResponseFromJson(fixture('create_batch'));
      expect(created.batch.id, 'BAT-05');
      expect(created.batch.ledgerStatus, LedgerStatus.notIntegrated);
      expect(created.batch.ledgerTxRef, isNull);
      expect(created.packages.first.qrId, 'QR-PKG-028');
      expect(
        dispatchOptionsFromJson(fixture('dispatch_options'))
            .destinations
            .single
            .id,
        'FAC-W01',
      );
      final d = dispatchResponseFromJson(fixture('dispatch'));
      expect(d.shipment.id, 'SHP-07');
      expect(d.batch.status, BatchStatus.dispatched);
      expect(
        scanResultFromJson(fixture('scan_accepted')).attempt.outcome,
        ScanOutcome.accepted,
      );
      expect(
        scanResultFromJson(fixture('scan_duplicate')).attempt.outcome,
        ScanOutcome.duplicate,
      );
      expect(receiptViewFromJson(fixture('receipt_view')).scannedCount, 10);
      final rc = confirmReceiptResponseFromJson(fixture('confirm_receipt'));
      expect(rc.shipment.status, ShipmentStatus.received);
      expect(rc.creditedUnits, 1000);
      expect(
        scanSessionFromJson(fixture('clear_scans')).scannedPackageIds,
        isEmpty,
      );
      expect(
        each('suppliers', supplierOptionFromJson).single.products,
        isNotEmpty,
      );
      final q = orderQuoteFromJson(fixture('quote_750'));
      expect((q.lowerUnits, q.higherUnits, q.exact), (700, 800, false));
      expect(
        orderFromJson(fixture('create_order')['order'] as Json).id,
        'ORD-06',
      );
      expect(orderViewFromJson(fixture('order_view')).seller.id, 'ORG-W01');
      final plan = reservationPlanFromJson(fixture('reservation_plan'));
      expect(plan.outcome, PlanOutcome.full);
      expect(plan.packageIds.first, 'PKG-007');
      final rv = reviewOrderResponseFromJson(fixture('review_accept'));
      expect(rv.transportRequest!.id, 'TRQ-04');
      expect(rv.reservation!.packageIds.length, 8);
      expect(
        reviewOrderResponseFromJson(fixture('review_reject')).order.status,
        OrderStatus.rejected,
      );
      final detail = transportRequestViewFromJson(
        fixture('transport_detail_driver'),
      );
      expect(detail.offerCartons, 4);
      expect(detail.eligibility!.eligible, isTrue);
      final acc = acceptTransportResponseFromJson(fixture('accept'));
      expect(acc.allocatedCartons, 4);
      expect(acc.request.remainingCartons, 4);
      expect(acc.shipment.status, ShipmentStatus.assigned);
      expect(
        each('transport_board_warehouse', transportRequestViewFromJson),
        isNotEmpty,
      );
      each('transport_board_driver', transportRequestViewFromJson);
      expect(
        driverWorkFromJson(fixture('driver_work_assigned')).manifest.length,
        4,
      );
      expect(driverFromJson(fixture('availability')).available, isFalse);
      expect(
        alertFromJson(fixture('alert_update')).status,
        AlertStatus.acknowledged,
      );
    });

    test(
      'error bodies follow {code, message, fieldErrors?, correlationId}',
      () {
        for (final (name, code) in [
          ('error_duplicate_batch', 'duplicate_batch_number'),
          ('error_not_whole_cartons', 'quantity_not_whole_cartons'),
          ('error_unauthenticated', 'unauthenticated'),
          ('error_request_closed_like', 'request_closed'),
        ]) {
          final body = fixture(name) as Json;
          expect(body['code'], code);
          expect(body['message'], isNotEmpty);
          expect(body['correlationId'], isNotEmpty);
        }
        expect(
          (fixture('error_not_whole_cartons') as Json)['fieldErrors'],
          contains('requestedUnits'),
        );
      },
    );
  });

  group('API client', () {
    test(
      'sends the bearer token and maps error bodies to AppFailure',
      () async {
        final a = FakeAdapter(
          (o, _) => (
            409,
            {
              'code': 'duplicate_batch_number',
              'message': 'Use a new number.',
              'fieldErrors': {'batchNumber': 'Already used.'},
              'correlationId': 'req-1',
            },
          ),
        );
        final repo = ApiSupplyRepository(client(a));
        await expectLater(
          repo.createBatch(
            viewer,
            CreateBatchRequest(
              clientRequestId: 'k1',
              productId: 'PRD-01',
              batchNumber: 'X',
              manufacturedOn: DateTime.utc(2026, 11, 28),
              expiresOn: DateTime.utc(2028),
              totalUnits: 100,
              cartonUnits: const [100],
            ),
          ),
          throwsA(
            isA<AppFailure>()
                .having((f) => f.code, 'code', 'duplicate_batch_number')
                .having(
                  (f) => f.fieldErrors['batchNumber'],
                  'field',
                  'Already used.',
                )
                .having((f) => f.correlationId, 'cid', 'req-1'),
          ),
        );
        final sent = a.requests.single;
        expect(sent.headers['Authorization'], 'Bearer old-token');
        expect(sent.path, '/batches');
        expect((sent.data as Map)['clientRequestId'], 'k1');
        expect(sent.data, isNot(contains('organizationId')));
      },
    );

    test('404 becomes null for optional records', () async {
      final a = FakeAdapter(
        (o, _) =>
            (404, {'code': 'not_found', 'message': 'x', 'correlationId': 'c'}),
      );
      final repo = ApiSupplyRepository(client(a));
      expect(await repo.batchTrace(viewer, 'bat-99'), isNull);
      expect(a.requests.single.path, '/batches/BAT-99');
      expect(await repo.order(viewer, 'ORD-99'), isNull);
    });

    test('expired token is refreshed once and the call retried', () async {
      final a = FakeAdapter(
        (o, n) => n == 1
            ? (
                401,
                {'code': 'token_expired', 'message': 'x', 'correlationId': 'c'},
              )
            : (200, fixture('batches_regulator')),
      );
      final refreshes = <bool>[];
      final batches = await ApiSupplyRepository(client(a, refreshes: refreshes))
          .batches(viewer);
      expect(batches.length, 4);
      expect(refreshes, [false, true]);
      expect(a.requests.last.headers['Authorization'], 'Bearer fresh-token');
    });

    test('network errors retry once with the same clientRequestId, then fail '
        'with an outcome-unknown error (never mock data)', () async {
      final a = FakeAdapter((o, _) => (0, null));
      final repo = ApiSupplyRepository(client(a));
      await expectLater(
        repo.acceptTransportRequest(
          viewer,
          const AcceptTransportRequest(
            clientRequestId: 'same',
            requestId: 'TRQ-04',
          ),
        ),
        throwsA(
          isA<AppFailure>()
              .having((f) => f.code, 'code', 'network_error')
              .having((f) => f.outcomeUnknown, 'unknown', isTrue),
        ),
      );
      expect(a.requests.length, 2);
      expect(
        a.requests.map((r) => (r.data as Map)['clientRequestId']).toSet(),
        {'same'},
      );
    });

    test('scopes and directions are sent as query parameters', () async {
      final a = FakeAdapter((o, _) => (200, <Object>[]));
      final repo = ApiSupplyRepository(client(a));
      await repo.shipments(viewer, ShipmentScope.ownProducts);
      await repo.orders(viewer, OrderDirection.sales);
      expect(a.requests[0].queryParameters, {'scope': 'ownProducts'});
      expect(a.requests[1].queryParameters, {'direction': 'sales'});
    });
  });

  group('Firebase Auth emulator session', () {
    const config = AppConfig(
      mode: AppMode.api,
      apiBaseUrl: 'http://api.test/api/v1',
      authEmulatorHost: 'auth.test',
      projectId: 'demo-pharmasentinel-ai',
      refreshInterval: Duration(seconds: 10),
    );

    test('wrong password maps to invalid_credentials', () async {
      SharedPreferences.setMockInitialValues({});
      final a = FakeAdapter(
        (o, _) => (
          400,
          {
            'error': {'message': 'INVALID_LOGIN_CREDENTIALS'},
          },
        ),
      );
      final auth = FirebaseAuthRepository(
        config,
        dio: Dio()..httpClientAdapter = a,
        prefs: await SharedPreferences.getInstance(),
      );
      await expectLater(
        auth.signIn('manufacturer@demo.example', 'nope'),
        throwsA(
          isA<AppFailure>().having(
            (f) => f.code,
            'code',
            'invalid_credentials',
          ),
        ),
      );
      expect(a.requests.single.uri.host, 'auth.test');
    });

    test('restoreSession refreshes the stored token (page reload)', () async {
      SharedPreferences.setMockInitialValues({
        'pharmasentinel.auth.refreshToken': 'r1',
        'pharmasentinel.auth.uid': 'USR-M01',
      });
      final prefs = await SharedPreferences.getInstance();
      final a = FakeAdapter(
        (o, _) => (
          200,
          {
            'id_token': 'id2',
            'refresh_token': 'r2',
            'expires_in': '3600',
            'user_id': 'USR-M01',
          },
        ),
      );
      final auth = FirebaseAuthRepository(
        config,
        dio: Dio()..httpClientAdapter = a,
        prefs: prefs,
      );
      // /me goes through the API client, which is not faked here → network error
      // (the services are "not running"): restore reports it instead of hiding it.
      await expectLater(auth.restoreSession(), throwsA(isA<AppFailure>()));
      expect(
        a.requests.single.uri.path,
        '/securetoken.googleapis.com/v1/token',
      );
      expect(prefs.getString('pharmasentinel.auth.refreshToken'), 'r2');
      expect(await auth.idToken(), 'id2');
    });

    test('regulator role is never sent for public registration', () async {
      SharedPreferences.setMockInitialValues({});
      final a = FakeAdapter((o, _) => (500, {}));
      final auth = FirebaseAuthRepository(
        config,
        dio: Dio()..httpClientAdapter = a,
        prefs: await SharedPreferences.getInstance(),
      );
      await expectLater(
        auth.register(
          const RegistrationRequest(
            displayName: 'Boss',
            email: 'boss@demo.example',
            password: 'DemoOnly123!',
            role: UserRole.regulator,
            details: {},
          ),
        ),
        throwsA(isA<AppFailure>().having((f) => f.code, 'code', 'forbidden')),
      );
      expect(a.requests, isEmpty);
    });
  });
}
