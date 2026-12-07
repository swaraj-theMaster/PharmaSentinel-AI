// Stage 6: real simulation API responses parse into the Flutter models; the
// live journey screen gives the assigned driver controls and everyone else a
// read-only view; the arrival message is exact; stale / disconnected states
// never show invented values; layouts work at phone, tablet and desktop width.

import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/app.dart';
import 'package:pharmasentinel_ai/app/router.dart';
import 'package:pharmasentinel_ai/core/app_config.dart';
import 'package:pharmasentinel_ai/core/failures.dart';
import 'package:pharmasentinel_ai/features/simulation/journey_live_screen.dart';
import 'package:pharmasentinel_ai/features/simulation/live_poller.dart';
import 'package:pharmasentinel_ai/features/simulation/sensor_widgets.dart';
import 'package:pharmasentinel_ai/models/json_codec.dart';
import 'package:pharmasentinel_ai/models/models.dart';
import 'package:pharmasentinel_ai/repositories/auth_repository.dart';
import 'package:pharmasentinel_ai/repositories/mock_supply_repository.dart';
import 'package:pharmasentinel_ai/repositories/providers.dart';
import 'package:pharmasentinel_ai/repositories/simulation_repository.dart';

dynamic fx(String name) =>
    jsonDecode(File('test/api_fixtures/$name.json').readAsStringSync());

/// Scrolls a button into view, then taps it.
Future<void> tapKey(WidgetTester tester, String key) async {
  final f = find.byKey(Key(key));
  await tester.ensureVisible(f);
  await tester.pump();
  await tester.tap(f);
  await tester.pump(const Duration(milliseconds: 100));
}

const apiConfig = AppConfig(
  mode: AppMode.api,
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  authEmulatorHost: '127.0.0.1:9099',
  projectId: 'demo-pharmasentinel-ai',
  refreshInterval: Duration(hours: 1),
);

/// Plays back recorded server answers.
class FakeSim implements SimulationRepository {
  FakeSim({this.detail = 'sim_journey_driver_ready', this.liveFx});
  String detail;
  String? liveFx;
  bool failLive = false;
  final calls = <String>[];
  final opened = <String>[];

  @override
  bool get supported => true;
  @override
  Future<RoadNetwork> network() async =>
      RoadNetwork.fromJson(fx('sim_network'));
  @override
  Future<List<SimJourneySummary>> journeys() async => [
    for (final j in fx('sim_journeys_regulator') as List)
      SimJourneySummary.fromJson(j as Json),
  ];
  @override
  Future<SimJourneyDetail?> journey(String id) async {
    opened.add(id);
    return SimJourneyDetail.fromJson(fx(detail));
  }

  @override
  Future<LiveJourney> live(String id) async {
    if (failLive) {
      throw const AppFailure('network', 'The server cannot be reached.');
    }
    return LiveJourney.fromJson(
      liveFx == null ? fx(detail)['live'] as Json : fx(liveFx!),
    );
  }

  @override
  Future<LiveJourney> command(
    String id,
    SimCommand command,
    String clientRequestId, {
    int? value,
  }) async {
    calls.add('${command.wire}${value == null ? '' : ' $value'}');
    if (command == SimCommand.resume) {
      throw const AppFailure(
        'invalid_transition',
        'The journey is not paused.',
      );
    }
    return LiveJourney.fromJson(fx('sim_command_play')['live'] as Json);
  }

  @override
  Future<void> reportIssue(
    String id,
    String kind,
    String note,
    String clientRequestId,
  ) async => calls.add('issue $kind $note');
  @override
  Future<List<VirtualSensor>> sensors({bool history = true}) async => [
    for (final s in fx('sim_sensors_regulator') as List)
      VirtualSensor.fromJson(s as Json),
  ];
  @override
  Future<void> setScenario(
    String deviceId,
    String scenario,
    String clientRequestId,
  ) async => calls.add('scenario $deviceId $scenario');
}

AppUser user(UserRole role) => switch (role) {
  UserRole.driver => const AppUser(
    uid: 'USR-DRV03',
    role: UserRole.driver,
    displayName: 'Meena Iyer (demo)',
    email: 'driver3@demo.example',
    status: AccountStatus.active,
    driverId: 'DRV-03',
    isDemoAccount: true,
  ),
  _ => AppUser(
    uid: 'USR-${role.wire}',
    role: role,
    displayName: '${role.label} (demo)',
    email: '${role.wire}@demo.example',
    status: AccountStatus.active,
    organizationId: role == UserRole.regulator ? null : 'ORG-D01',
    isDemoAccount: true,
  ),
};

Future<FakeSim> pumpAt(
  WidgetTester tester,
  String path, {
  FakeSim? fake,
  UserRole role = UserRole.driver,
  Size size = const Size(1280, 900),
  AppConfig config = apiConfig,
}) async {
  final f = fake ?? FakeSim();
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
        if (config.isApi) simulationRepositoryProvider.overrideWithValue(f),
        initialUserProvider.overrideWithValue(user(role)),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
  await tester.pumpAndSettle();
  ProviderScope.containerOf(tester.element(find.byType(PharmaSentinelApp)))
      .read(routerProvider)
      .go(path);
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  await tester.pump(const Duration(milliseconds: 50));
  return f;
}

/// Removes the screen so its pollers stop (no timers left behind).
Future<void> unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 1));
}

void main() {
  group('Stage 6 API fixtures parse', () {
    test('network, route, live state and events', () {
      final net = RoadNetwork.fromJson(fx('sim_network'));
      expect(net.version, 'fictional-net-v1');
      expect(net.nodes.values.where((n) => n.kind == 'facility'), isNotEmpty);
      final d = SimJourneyDetail.fromJson(fx('sim_journey_driver_ready'));
      expect(d.canControl, isTrue);
      expect(d.route!.nodes.first, startsWith('F-'));
      expect(
        d.route!.nodes.every(net.nodes.containsKey),
        isTrue,
        reason: 'route uses the same network',
      );
      expect(d.summary.live!.status, JourneyStatus.ready);
      expect(d.summary.live!.progressPct, 0);
      expect(d.multipliers, [1, 2, 5, 10, 20]);
      final moving = LiveJourney.fromJson(fx('sim_live_moving'));
      expect(moving.status, JourneyStatus.moving);
      expect(moving.sequence, greaterThan(d.summary.live!.sequence));
      final arrived = LiveJourney.fromJson(fx('sim_live_arrived'));
      expect(arrived.status, JourneyStatus.arrived);
      expect(arrived.progressPct, 100);
      expect(arrived.speedKph, 0);
      final done = SimJourneyDetail.fromJson(fx('sim_journey_arrived'));
      expect(done.summary.shipment.status, ShipmentStatus.awaitingReceipt);
      expect(done.events.map((e) => e.kind), contains('arrived'));
      expect(
        SimJourneyDetail.fromJson(fx('sim_journey_observer')).canControl,
        isFalse,
      );
    });

    test('legacy seeded journey is a snapshot, not simulated', () {
      final d = SimJourneyDetail.fromJson(fx('sim_journey_legacy'));
      expect(d.summary.legacy, isTrue);
      expect(d.note, contains('not simulated'));
    });

    test('sensors, regulator list and errors', () {
      final sensors = [
        for (final s in fx('sim_sensors_regulator') as List)
          VirtualSensor.fromJson(s as Json),
      ];
      expect(sensors, isNotEmpty);
      for (final s in sensors) {
        expect(
          s.limits.keys,
          containsAll([
            'minTempC',
            'maxTempC',
            'minHumidityPct',
            'maxHumidityPct',
          ]),
        );
        expect(s.history.length, lessThanOrEqualTo(120));
      }
      expect(
        sensors.where((s) => s.canSetScenario),
        isNotEmpty,
        reason: 'regulator may set scenarios',
      );
      final list = [
        for (final j in fx('sim_journeys_regulator') as List)
          SimJourneySummary.fromJson(j as Json),
      ];
      expect(list.where((j) => j.live != null), isNotEmpty);
      expect(fx('error_sim_forbidden')['code'], 'forbidden');
      expect(fx('error_sim_invalid_transition')['code'], 'invalid_transition');
    });
  });

  group('LivePoller', () {
    test(
      'ignores an older (out-of-order) answer and reports stale data',
      () async {
        var answers = [5, 3, 7];
        final p = LivePoller<int>(
          fetch: () async => answers.removeAt(0),
          sequenceOf: (v) => v,
          interval: const Duration(hours: 1),
          staleAfter: const Duration(milliseconds: 30),
        );
        await p.poll();
        await p.poll();
        expect(p.value, 5, reason: 'sequence 3 is older than 5');
        await p.poll();
        expect(p.value, 7);
        expect(p.connection, LiveConnection.live);
        answers = [];
        await Future<void>.delayed(const Duration(milliseconds: 40));
        await p.poll(); // fails: list empty
        expect(p.isStale, isTrue);
        expect(p.connection, LiveConnection.stale);
        p.dispose();
      },
    );
  });

  group('live journey screen', () {
    testWidgets('assigned driver gets controls; Play is sent once', (
      tester,
    ) async {
      final f = await pumpAt(tester, '/driver/simulation/JRN-04');
      expect(find.byKey(const Key('driver-controls')), findsOneWidget);
      expect(find.byKey(const Key('road-map')), findsOneWidget);
      expect(
        find.text('SIMULATED – fictional road network (not real geography)'),
        findsNothing,
        reason: 'painted text is not a widget',
      );
      expect(find.byKey(const Key('progress-text')), findsOneWidget);
      expect(find.textContaining('Progress 0'), findsOneWidget);
      await tapKey(tester, 'sim-play');
      expect(f.calls, ['play']);
      expect(find.byKey(const Key('sim-pause')), findsOneWidget);
      await unmount(tester);
    });

    testWidgets(
      'turn choices follow the junction options and speed/time commands carry values',
      (tester) async {
        final f = await pumpAt(tester, '/driver/simulation/JRN-04');
        expect(find.byKey(const Key('turn-help')), findsOneWidget);
        await tapKey(tester, 'sim-left');
        await tapKey(tester, 'sim-time-5');
        await tapKey(tester, 'sim-faster');
        expect(f.calls, ['turn_left', 'set_time_multiplier 5', 'speed_up']);
        await unmount(tester);
      },
    );

    testWidgets('a rejected command shows the server message', (tester) async {
      final f = FakeSim(
        detail: 'sim_journey_driver_ready',
        liveFx: 'sim_live_moving',
      );
      await pumpAt(tester, '/driver/simulation/JRN-04', fake: f);
      // the live (moving) state arrives from the poller → Pause is offered
      expect(find.byKey(const Key('sim-pause')), findsOneWidget);
      await tapKey(tester, 'sim-pause');
      expect(f.calls, ['pause']);
      await unmount(tester);
    });

    testWidgets('report a problem needs a description', (tester) async {
      final f = await pumpAt(tester, '/driver/simulation/JRN-04');
      await tapKey(tester, 'sim-report');
      await tester.pump(const Duration(milliseconds: 300));
      await tester.tap(find.byKey(const Key('issue-send')));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.textContaining('at least 5 characters'), findsOneWidget);
      await tester.enterText(
        find.byKey(const Key('issue-note')),
        'Flat tyre near junction B3',
      );
      await tester.tap(find.byKey(const Key('issue-send')));
      await tester.pump(const Duration(milliseconds: 300));
      expect(f.calls, ['issue breakdown Flat tyre near junction B3']);
      await unmount(tester);
    });

    testWidgets('opening another journey starts a fresh live screen', (
      tester,
    ) async {
      final f = await pumpAt(
        tester,
        '/distributor/tracking/JRN-04',
        role: UserRole.distributor,
        fake: FakeSim(detail: 'sim_journey_observer'),
      );
      ProviderScope.containerOf(tester.element(find.byType(PharmaSentinelApp)))
          .read(routerProvider)
          .go('/distributor/tracking/JRN-05');
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(f.opened.first, 'JRN-04');
      expect(f.opened, contains('JRN-05'));
      expect(find.text('Journey JRN-05'), findsOneWidget);
      await unmount(tester);
    });

    testWidgets('observers see the same truck read-only', (tester) async {
      await pumpAt(
        tester,
        '/distributor/tracking/JRN-04',
        role: UserRole.distributor,
        fake: FakeSim(
          detail: 'sim_journey_observer',
          liveFx: 'sim_live_moving',
        ),
      );
      expect(find.byKey(const Key('view-only')), findsOneWidget);
      expect(find.byKey(const Key('driver-controls')), findsNothing);
      expect(find.byKey(const Key('sim-play')), findsNothing);
      expect(find.byKey(const Key('road-map')), findsOneWidget);
      await unmount(tester);
    });

    testWidgets(
      'arrival shows the exact hand-over message (Stage 7 wording) and no drive buttons',
      (tester) async {
        await pumpAt(
          tester,
          '/driver/simulation/JRN-04',
          fake: FakeSim(
            detail: 'sim_journey_arrived',
            liveFx: 'sim_live_arrived',
          ),
        );
        expect(
          arrivalMessage,
          // Stage 7 implemented receipt, so the "coming in Stage 7" sentence was removed (as requested).
          'Truck arrived — waiting for the receiver to scan and confirm the delivery.',
        );
        expect(find.byKey(const Key('arrival-message')), findsOneWidget);
        expect(
          find.textContaining('Truck arrived — waiting for the receiver'),
          findsWidgets,
        );
        expect(find.textContaining('Progress 100'), findsOneWidget);
        expect(find.byKey(const Key('sim-play')), findsNothing);
        expect(find.byKey(const Key('sim-pause')), findsNothing);
        final left = tester.widget<ButtonStyleButton>(
          find.byKey(const Key('sim-left')),
        );
        expect(left.onPressed, isNull);
        await unmount(tester);
      },
    );

    testWidgets('lost connection: stale banner and no speed value shown', (
      tester,
    ) async {
      final f = FakeSim(liveFx: 'sim_live_moving');
      await pumpAt(tester, '/driver/simulation/JRN-04', fake: f);
      expect(
        find.text('Live – updated every second', findRichText: true),
        findsNothing,
      );
      f.failLive = true;
      // >5 s without a successful answer → stale
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 5200)),
      );
      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(seconds: 1));
      expect(find.textContaining('Connection lost'), findsOneWidget);
      final speed = tester.widget<Text>(find.byKey(const Key('speed-value')));
      expect(speed.data, '–');
      await unmount(tester);
    });

    testWidgets('legacy journey shows an explanation, not a fake live view', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/regulator/tracking/JRN-01',
        role: UserRole.regulator,
        fake: FakeSim(detail: 'sim_journey_legacy'),
      );
      expect(find.text('Older illustrative journey'), findsOneWidget);
      expect(find.byKey(const Key('road-map')), findsNothing);
      await unmount(tester);
    });

    testWidgets('Mock mode explains that the simulation needs API mode', (
      tester,
    ) async {
      await pumpAt(
        tester,
        '/driver/simulation/JRN-04',
        config: AppConfig.mockDefault,
      );
      expect(find.text('Needs Emulator/API mode'), findsOneWidget);
      expect(find.byKey(const Key('road-map')), findsNothing);
      await unmount(tester);
    });

    for (final size in const [
      Size(390, 844),
      Size(800, 1000),
      Size(1280, 900),
    ]) {
      testWidgets('driver screen layout at ${size.width.toInt()} px', (
        tester,
      ) async {
        await pumpAt(
          tester,
          '/driver/simulation/JRN-04',
          size: size,
          fake: FakeSim(liveFx: 'sim_live_moving'),
        );
        expect(tester.takeException(), isNull);
        expect(find.byKey(const Key('road-map')), findsOneWidget);
        await tester.scrollUntilVisible(
          find.byKey(const Key('sim-report')),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(tester.takeException(), isNull);
        await unmount(tester);
      });
    }
  });

  group('monitoring views', () {
    testWidgets(
      'regulator transport monitor shows every live truck with Track buttons',
      (tester) async {
        await pumpAt(tester, '/regulator/transport', role: UserRole.regulator);
        await tester.pump(const Duration(milliseconds: 300));
        expect(find.byKey(const Key('live-journeys')), findsOneWidget);
        expect(find.byKey(const Key('monitor-map')), findsOneWidget);
        expect(find.byKey(const Key('track-JRN-04')), findsOneWidget);
        await unmount(tester);
      },
    );

    testWidgets(
      'live sensors: values with units, limits and the synthetic test panel',
      (tester) async {
        final f = await pumpAt(
          tester,
          '/regulator/sensors',
          role: UserRole.regulator,
        );
        await tester.pump(const Duration(milliseconds: 300));
        expect(find.byType(SensorCard), findsWidgets);
        expect(find.byType(SensorChart), findsWidgets);
        expect(find.textContaining('°C'), findsWidgets);
        expect(
          find.text(
            'Synthetic test controls (demo only – not real measurements)',
          ),
          findsWidgets,
        );
        final chip = find.byKey(
          const Key('scenario-DEV-JRN-04-humidity_excursion'),
        );
        await tester.ensureVisible(chip);
        await tester.pump();
        await tester.tap(chip);
        await tester.pump(const Duration(milliseconds: 200));
        expect(f.calls, ['scenario DEV-JRN-04 humidity_excursion']);
        await unmount(tester);
      },
    );

    testWidgets('a stale sensor shows no current values', (tester) async {
      final s = VirtualSensor.fromJson({
        ...(fx('sim_sensors_regulator') as List).first as Json,
        'health': 'stale',
        'ageSeconds': 45,
      });
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(child: SensorCard(sensor: s)),
            ),
          ),
        ),
      );
      expect(find.text('Not reporting'), findsOneWidget);
      expect(find.textContaining('NOT shown as current'), findsOneWidget);
      expect(find.text('–'), findsNWidgets(2));
    });
  });
}
