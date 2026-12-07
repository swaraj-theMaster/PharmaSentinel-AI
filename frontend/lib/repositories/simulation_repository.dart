import '../core/failures.dart';
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';

// Stage 6 – live truck simulation and virtual sensors. Contract:
// docs/DATA_API_CONTRACTS.md §13. The server computes everything; the app
// only sends driver commands and shows the state it receives.

double _d(Object? v) => (v as num?)?.toDouble() ?? 0;

class RoadNode {
  const RoadNode(
    this.id,
    this.x,
    this.y,
    this.kind,
    this.label,
    this.facilityId,
  );
  final String id;
  final double x;
  final double y;
  final String kind;
  final String label;
  final String? facilityId;
}

class RoadSegment {
  const RoadSegment(this.from, this.to, this.lengthKm);
  final String from;
  final String to;
  final double lengthKm;
}

class RoadNetwork {
  RoadNetwork({
    required this.version,
    required this.name,
    required List<RoadNode> nodes,
    required this.segments,
  }) : nodes = {for (final n in nodes) n.id: n};
  final String version;
  final String name;
  final Map<String, RoadNode> nodes;
  final List<RoadSegment> segments;

  factory RoadNetwork.fromJson(Json j) => RoadNetwork(
    version: j['version'] as String,
    name: j['name'] as String,
    nodes: [
      for (final n in j['nodes'] as List)
        RoadNode(
          (n as Json)['id'] as String,
          _d(n['x']),
          _d(n['y']),
          n['kind'] as String,
          n['label'] as String,
          n['facilityId'] as String?,
        ),
    ],
    segments: [
      for (final s in j['segments'] as List)
        RoadSegment(
          (s as Json)['from'] as String,
          s['to'] as String,
          _d(s['lengthKm']),
        ),
    ],
  );
}

class PlannedRoute {
  const PlannedRoute({
    required this.nodes,
    required this.totalKm,
    required this.version,
  });
  final List<String> nodes;
  final double totalKm;
  final String version;

  factory PlannedRoute.fromJson(Json j) => PlannedRoute(
    nodes: [for (final n in j['nodes'] as List) n as String],
    totalKm: _d(j['totalKm']),
    version: j['version'] as String,
  );
}

/// The authoritative live state of one simulated journey.
class LiveJourney {
  const LiveJourney({
    required this.journeyId,
    required this.shipmentId,
    required this.status,
    required this.sequence,
    required this.x,
    required this.y,
    required this.headingDeg,
    required this.segmentFrom,
    required this.segmentTo,
    required this.distanceKm,
    required this.plannedDistanceKm,
    required this.progressPct,
    required this.speedKph,
    required this.targetSpeedKph,
    required this.clockMultiplier,
    required this.simElapsedSec,
    required this.offRoute,
    required this.junctionOptions,
    required this.travelledNodes,
    required this.updatedAt,
    required this.controllerConnected,
    this.pendingTurn,
    this.fault,
  });
  final String journeyId;
  final String shipmentId;
  final JourneyStatus status;
  final int sequence;
  final double x;
  final double y;
  final double headingDeg;
  final String segmentFrom;
  final String segmentTo;
  final double distanceKm;
  final double plannedDistanceKm;
  final double progressPct;
  final double speedKph;
  final int targetSpeedKph;
  final int clockMultiplier;
  final double simElapsedSec;
  final bool offRoute;
  final Map<String, String> junctionOptions;
  final List<String> travelledNodes;
  final DateTime updatedAt;
  final bool controllerConnected;
  final String? pendingTurn;
  final String? fault;

  factory LiveJourney.fromJson(Json j) => LiveJourney(
    journeyId: j['journeyId'] as String,
    shipmentId: j['shipmentId'] as String,
    status: byWire(JourneyStatus.values, (s) => s.wire, j['status']),
    sequence: (j['sequence'] as num).toInt(),
    x: _d(j['x']),
    y: _d(j['y']),
    headingDeg: _d(j['headingDeg']),
    segmentFrom: j['segmentFrom'] as String,
    segmentTo: j['segmentTo'] as String,
    distanceKm: _d(j['distanceKm']),
    plannedDistanceKm: _d(j['plannedDistanceKm']),
    progressPct: _d(j['progressPct']),
    speedKph: _d(j['speedKph']),
    targetSpeedKph: (j['targetSpeedKph'] as num).toInt(),
    clockMultiplier: (j['clockMultiplier'] as num).toInt(),
    simElapsedSec: _d(j['simElapsedSec']),
    offRoute: j['offRoute'] as bool? ?? false,
    junctionOptions: {
      for (final e in ((j['junctionOptions'] as Map?) ?? const {}).entries)
        '${e.key}': '${e.value}',
    },
    travelledNodes: [
      for (final n in (j['travelledNodes'] as List?) ?? const []) n as String,
    ],
    updatedAt: parseTime(j['updatedAt']),
    controllerConnected: j['controllerConnected'] as bool? ?? false,
    pendingTurn: (j['pendingTurn'] as Map?)?['direction'] as String?,
    fault: j['fault'] as String?,
  );
}

class SensorSample {
  const SensorSample(this.seq, this.at, this.temperatureC, this.humidityPct);
  final int seq;
  final DateTime at;
  final double temperatureC;
  final double humidityPct;
}

class VirtualSensor {
  const VirtualSensor({
    required this.deviceId,
    required this.label,
    required this.limits,
    required this.scenario,
    required this.health,
    required this.history,
    required this.canSetScenario,
    this.facilityId,
    this.shipmentId,
    this.journeyId,
    this.temperatureC,
    this.humidityPct,
    this.readingAt,
    this.ageSeconds,
  });
  final String deviceId;
  final String label;
  final String? facilityId;
  final String? shipmentId;
  final String? journeyId;

  /// minTempC, maxTempC, minHumidityPct, maxHumidityPct.
  final Map<String, double> limits;
  final String scenario;

  /// normal / excursion / stale.
  final String health;
  final double? temperatureC;
  final double? humidityPct;
  final DateTime? readingAt;
  final double? ageSeconds;
  final List<SensorSample> history;
  final bool canSetScenario;

  factory VirtualSensor.fromJson(Json j) => VirtualSensor(
    deviceId: j['deviceId'] as String,
    label: j['label'] as String,
    facilityId: j['facilityId'] as String?,
    shipmentId: j['shipmentId'] as String?,
    journeyId: j['journeyId'] as String?,
    limits: {
      for (final e in (j['limits'] as Map).entries) '${e.key}': _d(e.value),
    },
    scenario: j['scenario'] as String? ?? 'normal',
    health: j['health'] as String? ?? 'stale',
    temperatureC: (j['temperatureC'] as num?)?.toDouble(),
    humidityPct: (j['humidityPct'] as num?)?.toDouble(),
    readingAt: parseTimeOrNull(j['readingAt']),
    ageSeconds: (j['ageSeconds'] as num?)?.toDouble(),
    history: [
      for (final h in (j['history'] as List?) ?? const [])
        SensorSample(
          ((h as Json)['seq'] as num).toInt(),
          parseTime(h['at']),
          _d(h['temperatureC']),
          _d(h['humidityPct']),
        ),
    ],
    canSetScenario: j['canSetScenario'] as bool? ?? false,
  );
}

class SimJourneySummary {
  const SimJourneySummary({
    required this.journey,
    required this.shipment,
    required this.source,
    required this.destination,
    required this.cartonCount,
    required this.legacy,
    this.driver,
    this.truck,
    this.live,
  });
  final Journey journey;
  final Shipment shipment;
  final Facility source;
  final Facility destination;
  final Driver? driver;
  final Truck? truck;
  final int cartonCount;
  final bool legacy;
  final LiveJourney? live;

  factory SimJourneySummary.fromJson(Json j) => SimJourneySummary(
    journey: journeyFromJson(j['journey'] as Json),
    shipment: shipmentFromJson(j['shipment'] as Json),
    source: facilityFromJson(j['source'] as Json),
    destination: facilityFromJson(j['destination'] as Json),
    driver: j['driver'] == null ? null : driverFromJson(j['driver'] as Json),
    truck: j['truck'] == null ? null : truckFromJson(j['truck'] as Json),
    cartonCount: (j['cartonCount'] as num).toInt(),
    legacy: j['legacy'] as bool? ?? false,
    live: j['live'] == null ? null : LiveJourney.fromJson(j['live'] as Json),
  );
}

class JourneyEventItem {
  const JourneyEventItem(this.kind, this.message, this.at);
  final String kind;
  final String message;
  final DateTime at;
}

class SimJourneyDetail {
  const SimJourneyDetail({
    required this.summary,
    required this.canControl,
    required this.events,
    required this.note,
    required this.devices,
    required this.multipliers,
    this.route,
  });
  final SimJourneySummary summary;
  final PlannedRoute? route;
  final bool canControl;
  final List<JourneyEventItem> events;
  final String note;
  final List<VirtualSensor> devices;
  final List<int> multipliers;

  factory SimJourneyDetail.fromJson(Json j) => SimJourneyDetail(
    summary: SimJourneySummary.fromJson(j),
    route: j['route'] == null
        ? null
        : PlannedRoute.fromJson(j['route'] as Json),
    canControl: j['canControl'] as bool? ?? false,
    events: [
      for (final e in (j['events'] as List?) ?? const [])
        JourneyEventItem(
          (e as Json)['kind'] as String,
          e['message'] as String,
          parseTime(e['at']),
        ),
    ],
    note: j['note'] as String? ?? '',
    devices: [
      for (final d in (j['devices'] as List?) ?? const [])
        VirtualSensor.fromJson(d as Json),
    ],
    multipliers: [
      for (final m
          in ((j['limits'] as Map?)?['timeMultipliers'] as List?) ??
              const [1, 2, 5, 10, 20])
        (m as num).toInt(),
    ],
  );
}

/// Driver commands (wire values).
enum SimCommand {
  play('play'),
  pause('pause'),
  resume('resume'),
  turnLeft('turn_left'),
  turnRight('turn_right'),
  goStraight('go_straight'),
  speedUp('speed_up'),
  slowDown('slow_down'),
  setTimeMultiplier('set_time_multiplier');

  const SimCommand(this.wire);
  final String wire;
}

abstract interface class SimulationRepository {
  bool get supported;
  Future<RoadNetwork> network();
  Future<List<SimJourneySummary>> journeys();
  Future<SimJourneyDetail?> journey(String id);
  Future<LiveJourney> live(String id);
  Future<LiveJourney> command(
    String id,
    SimCommand command,
    String clientRequestId, {
    int? value,
  });
  Future<void> reportIssue(
    String id,
    String kind,
    String note,
    String clientRequestId,
  );
  Future<List<VirtualSensor>> sensors({bool history = true});
  Future<void> setScenario(
    String deviceId,
    String scenario,
    String clientRequestId,
  );
}

const _requiresApi = AppFailure(
  'requires_api_mode',
  'The live truck simulation and the virtual sensors run on the local server. Start the app '
      r'with scripts\start-all.ps1 (Emulator/API mode) to use them.',
);

class MockSimulationRepository implements SimulationRepository {
  const MockSimulationRepository();
  @override
  bool get supported => false;
  Never _no() => throw _requiresApi;
  @override
  Future<RoadNetwork> network() async => _no();
  @override
  Future<List<SimJourneySummary>> journeys() async => _no();
  @override
  Future<SimJourneyDetail?> journey(String id) async => _no();
  @override
  Future<LiveJourney> live(String id) async => _no();
  @override
  Future<LiveJourney> command(
    String id,
    SimCommand command,
    String clientRequestId, {
    int? value,
  }) async => _no();
  @override
  Future<void> reportIssue(
    String id,
    String kind,
    String note,
    String clientRequestId,
  ) async => _no();
  @override
  Future<List<VirtualSensor>> sensors({bool history = true}) async => _no();
  @override
  Future<void> setScenario(
    String deviceId,
    String scenario,
    String clientRequestId,
  ) async => _no();
}

class ApiSimulationRepository implements SimulationRepository {
  ApiSimulationRepository(this._api);
  final ApiClient _api;
  RoadNetwork? _network;

  @override
  bool get supported => true;

  String _id(String s) => Uri.encodeComponent(s.trim().toUpperCase());

  @override
  Future<RoadNetwork> network() async => _network ??= RoadNetwork.fromJson(
    await _api.get('/simulation/network') as Json,
  );

  @override
  Future<List<SimJourneySummary>> journeys() async => [
    for (final j in await _api.get('/simulation/journeys') as List)
      SimJourneySummary.fromJson(j as Json),
  ];

  @override
  Future<SimJourneyDetail?> journey(String id) async {
    final j = await _api.get(
      '/simulation/journeys/${_id(id)}',
      nullOn404: true,
    );
    return j == null ? null : SimJourneyDetail.fromJson(j as Json);
  }

  @override
  Future<LiveJourney> live(String id) async => LiveJourney.fromJson(
    await _api.get('/simulation/journeys/${_id(id)}/live') as Json,
  );

  @override
  Future<LiveJourney> command(
    String id,
    SimCommand command,
    String clientRequestId, {
    int? value,
  }) async {
    final j = await _api.post('/simulation/journeys/${_id(id)}/commands', {
      'command': command.wire,
      'value': value,
      'clientRequestId': clientRequestId,
    }) as Json;
    return LiveJourney.fromJson(j['live'] as Json);
  }

  @override
  Future<void> reportIssue(
    String id,
    String kind,
    String note,
    String clientRequestId,
  ) => _api.post('/simulation/journeys/${_id(id)}/issues', {
    'kind': kind,
    'note': note,
    'clientRequestId': clientRequestId,
  });

  @override
  Future<List<VirtualSensor>> sensors({bool history = true}) async => [
    for (final s in await _api.get(
      '/simulation/sensors',
      query: {'history': history},
    ) as List)
      VirtualSensor.fromJson(s as Json),
  ];

  @override
  Future<void> setScenario(
    String deviceId,
    String scenario,
    String clientRequestId,
  ) => _api.post('/simulation/sensors/${_id(deviceId)}/scenario', {
    'scenario': scenario,
    'clientRequestId': clientRequestId,
  });
}
