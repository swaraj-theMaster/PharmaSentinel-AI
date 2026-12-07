// Stage 3 bridge between the Dart mock seed and the Python seed generator.
//
// The Dart seed (lib/mock_data/seed.dart) is exported as JSON with the API
// wire format to ../backend/tests/golden/stage2_seed.json. The Python test
// backend/tests/test_seed.py proves the Python baseline reproduces exactly
// these records. This test fails if the Dart seed drifts from the golden file.
//
// Regenerate (only after an intentional seed change):
//   flutter test test/seed_golden_test.dart --dart-define=UPDATE_GOLDEN=true

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';

const _update = bool.fromEnvironment('UPDATE_GOLDEN');
final _golden = File('../backend/tests/golden/stage2_seed.json');

Map<String, Object?> exportSeed(MockDatabase db) => {
  'users': [for (final u in db.users) appUserToJson(u)],
  'organizations': [for (final o in db.organizations) organizationToJson(o)],
  'facilities': [for (final f in db.facilities) facilityToJson(f)],
  'drivers': [for (final d in db.drivers) driverToJson(d)],
  'trucks': [for (final t in db.trucks) truckToJson(t)],
  'storage_profiles': [
    for (final s in db.storageProfiles) storageProfileToJson(s),
  ],
  'products': [for (final p in db.products) productToJson(p)],
  'batches': [for (final b in db.batches) batchJson(b)],
  'packages': [for (final p in db.packages) packageToJson(p)],
  'orders': [for (final o in db.orders) orderToJson(o)],
  'transport_requests': [
    for (final r in db.transportRequests) transportRequestToJson(r),
  ],
  'allocations': [for (final a in db.allocations) allocationToJson(a)],
  'shipments': [for (final s in db.shipments) shipmentJson(s)],
  'reservations': [for (final r in db.reservations) reservationToJson(r)],
  'supply_links': [for (final l in db.supplyLinks) supplyLinkToJson(l)],
  'journeys': [for (final j in db.journeys) journeyToJson(j)],
  'alerts': [for (final a in db.alerts) alertToJson(a)],
  'notifications': [for (final n in db.notifications) notificationToJson(n)],
  'audit_logs': [for (final e in db.activity) activityToJson(e)],
  'documents': [for (final d in db.documents) documentToJson(d)],
  'iot_devices': [for (final r in db.sensors) sensorReadingToJson(r)],
  'dispensing': [for (final d in db.dispensing) dispensingToJson(d)],
};

void main() {
  test(
    'Dart seed matches the golden JSON shared with the Python generator',
    () {
      final current = exportSeed(MockDatabase.seed());
      final encoded = const JsonEncoder.withIndent(' ').convert(current);
      if (_update || !_golden.existsSync()) {
        _golden.parent.createSync(recursive: true);
        _golden.writeAsStringSync('$encoded\n');
      }
      final golden = jsonDecode(_golden.readAsStringSync());
      expect(jsonDecode(encoded), golden);
    },
  );

  test('JSON codec round-trips every seeded record', () {
    final db = MockDatabase.seed();
    for (final o in db.orders) {
      final back = orderFromJson(jsonDecode(jsonEncode(orderToJson(o))));
      expect(orderToJson(back), orderToJson(o));
    }
    for (final s in db.shipments) {
      expect(shipmentJson(shipmentFromJson(shipmentJson(s))), shipmentJson(s));
    }
    for (final b in db.batches) {
      expect(batchJson(batchFromJson(batchJson(b))), batchJson(b));
    }
    for (final p in db.packages) {
      expect(
        packageToJson(packageFromJson(packageToJson(p))),
        packageToJson(p),
      );
    }
    for (final a in db.alerts) {
      expect(alertToJson(alertFromJson(alertToJson(a))), alertToJson(a));
    }
    for (final r in db.transportRequests) {
      expect(
        transportRequestToJson(
          transportRequestFromJson(transportRequestToJson(r)),
        ),
        transportRequestToJson(r),
      );
    }
    for (final u in [...demoUsers, ...extraDemoDrivers]) {
      expect(
        appUserToJson(appUserFromJson(appUserToJson(u))),
        appUserToJson(u),
      );
    }
    expect(
      journeyToJson(journeyFromJson(journeyToJson(db.journeys.first))),
      journeyToJson(db.journeys.first),
    );
    // Enum wire values stay snake_case on the wire.
    expect(
      orderToJson(db.orders.first)['status'],
      OrderStatus.partiallyAllocated.wire,
    );
  });
}
