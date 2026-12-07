import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/failures.dart';
import '../models/json_codec.dart';
import 'api_client.dart';
import 'providers.dart';

// Stage 8 – blockchain evidence (Hyperledger Besu QBFT network, local only).
// Contract: docs/DATA_API_CONTRACTS.md §15. Every hash, block number and status shown
// comes from the server, which reads it from the real chain. Mock mode NEVER shows
// blockchain data: it explains that the local server + blockchain are needed.

int? _io(Object? v) => (v as num?)?.toInt();
List<Json> _jl(Object? v) => [
  for (final x in (v as List?) ?? const []) x as Json,
];

/// Plain-English status texts (one place).
const ledgerStatusText = {
  'pending': 'Waiting to be written to the blockchain',
  'submitted': 'Sent to the blockchain – waiting for the block',
  'confirmed': 'Protected on the blockchain',
  'retry_required': 'Will be retried automatically',
  'failed': 'Could not be written – needs technical review',
  'integrity_mismatch': 'Integrity mismatch – different data on the blockchain',
};

const ledgerEventTypes = [
  'BATCH_CREATED',
  'CARTONS_REGISTERED',
  'DISPATCH_TO_WAREHOUSE',
  'WAREHOUSE_RECEIPT',
  'DRIVER_PICKUP',
  'ARRIVAL',
  'DISTRIBUTOR_RECEIPT',
  'SECOND_LEG_PICKUP',
  'PHARMACY_RECEIPT',
  'QUALITY_HOLD_CREATED',
  'QUALITY_HOLD_DECISION',
  'DISPENSING',
  'BASELINE_CHECKPOINT',
];

class LedgerTx {
  LedgerTx(this.raw);
  final Json raw;
  String? get hash => raw['hash'] as String?;
  int? get blockNumber => _io(raw['blockNumber']);
  String? get blockHash => raw['blockHash'] as String?;
  int? get logIndex => _io(raw['logIndex']);
  String? get contractAddress => raw['contractAddress'] as String?;
  int? get chainId => _io(raw['chainId']);
  int? get gasUsed => _io(raw['gasUsed']);
  int? get feeWei => _io(raw['feeWei']);
  DateTime? get confirmedAt => parseTimeOrNull(raw['confirmedAt']);
}

class LedgerEvent {
  LedgerEvent(this.raw)
    : tx = raw['tx'] == null ? null : LedgerTx(raw['tx'] as Json);
  final Json raw;
  final LedgerTx? tx;
  String get id => raw['id'] as String;
  String get eventType => raw['eventType'] as String;
  String get label => raw['label'] as String? ?? eventType;
  String get origin => raw['origin'] as String? ?? 'native';
  String get status => raw['status'] as String;
  String get statusText =>
      raw['statusText'] as String? ?? ledgerStatusText[status] ?? status;
  String get entityType => raw['entityType'] as String? ?? '';
  String get entityId => raw['entityId'] as String? ?? '';
  String get payloadHash => raw['payloadHash'] as String;
  int? get sequence => _io(raw['sequence']);
  List<String> get cartonIds => [
    for (final c in (raw['cartonIds'] as List?) ?? const []) c as String,
  ];
  DateTime? get operationTime => parseTimeOrNull(raw['operationTime']);
  DateTime? get createdAt => parseTimeOrNull(raw['createdAt']);
  String? get lastError => raw['lastError'] as String?;
  bool get recovered => raw['recovered'] as bool? ?? false;
  bool get confirmed => status == 'confirmed';
  String get originLabel => switch (origin) {
    'retrospective' => 'Retrospectively anchored (historical)',
    'baseline' => 'Baseline checkpoint (migration)',
    _ => 'Live Stage 8 event',
  };
  Json? get snapshot => raw['snapshot'] as Json?;
  String? get canonical => raw['canonical'] as String?;
}

class LedgerPage {
  LedgerPage(Json j)
    : items = [for (final e in _jl(j['items'])) LedgerEvent(e)],
      next = j['next'] as String?;
  final List<LedgerEvent> items;
  final String? next;
}

class LedgerNetworkStatus {
  LedgerNetworkStatus(this.raw);
  final Json raw;
  bool get available => raw['available'] as bool? ?? false;
  bool get identityOk => raw['identityOk'] as bool? ?? false;
  String? get problem => raw['problem'] as String?;
  String get network => raw['network'] as String? ?? '';
  String get consensus => raw['consensus'] as String? ?? '';
  int? get expectedChainId => _io(raw['expectedChainId']);
  String? get contractAddress => raw['contractAddress'] as String?;
  Json? get node => raw['node'] as Json?;
  int? get chainId => _io(node?['chainId']);
  int? get latestBlock => _io(node?['latestBlock']);
  int? get peerCount => _io(node?['peerCount']);
  int? get onChainEvents => _io(node?['eventCount']);
  int? get gasPriceWei => _io(raw['gasPriceWei']);
  List<String> get validators => [
    for (final v in (node?['validators'] as List?) ?? const []) v as String,
  ];
  Json? get counts => raw['counts'] as Json?;
  int count(String k) => _io(counts?[k]) ?? 0;
  Json? get worker => raw['worker'] as Json?;
  Json? get migration => raw['migration'] as Json?;
}

class EvidenceSummary {
  EvidenceSummary(this.raw)
    : items = [for (final e in _jl(raw['items'])) LedgerEvent(e)];
  final Json raw;
  final List<LedgerEvent> items;

  /// none / confirmed / pending / problem
  String get overall => raw['overall'] as String? ?? 'none';
}

class LedgerEventDetail {
  LedgerEventDetail(this.raw)
    : event = LedgerEvent(raw['event'] as Json),
      check = raw['check'] as Json;
  final Json raw;
  final LedgerEvent event;
  final Json check;
  String get checkStatus => check['status'] as String? ?? '';
  String? get recomputedHash => check['recomputedHash'] as String?;
  Json? get onChain => check['onChain'] as Json?;
  List<String> get problems => [
    for (final p in (check['problems'] as List?) ?? const []) p as String,
  ];
}

class VerifyReport {
  VerifyReport(this.raw);
  final Json raw;
  String get status => raw['status'] as String;
  String get label => raw['label'] as String? ?? status;
  int get cartonCount => _io(raw['cartonCount']) ?? 0;
  int get eventCount => _io(raw['eventCount']) ?? 0;
  int get durationMs => _io(raw['totalMs']) ?? _io(raw['durationMs']) ?? 0;
  List<Json> get cartons => _jl(raw['cartons']);
  List<Json> get shipments => _jl(raw['shipments']);
  List<Json> get events => _jl(raw['events']);
  List<String> get alertIds => [
    for (final a in (raw['alertIds'] as List?) ?? const []) a as String,
  ];
  String? get note => raw['note'] as String?;
}

const verifyLabels = {
  'confirmed_matching': 'Confirmed on the blockchain and matching',
  'pending': 'Blockchain protection still pending',
  'blockchain_unavailable': 'Blockchain network unavailable – could not check',
  'historical_incomplete': 'Historical evidence incomplete (before Stage 8)',
  'anchor_failed': 'Evidence could not be anchored (technical review)',
  'missing_confirmed_event': 'Confirmed evidence missing on the blockchain',
  'payload_mismatch':
      'Evidence snapshot does not match its blockchain commitment',
  'state_mismatch': 'Database differs from the blockchain-backed evidence',
};

abstract class LedgerRepository {
  bool get supported;
  Future<LedgerNetworkStatus> status();
  Future<LedgerPage> events({
    String? q,
    String? type,
    String? status,
    String? origin,
    String? after,
    int limit = 25,
  });
  Future<LedgerEventDetail> event(String id);
  Future<EvidenceSummary> evidence(String ref);
  Future<List<LedgerEvent>> timeline(String ref);
  Future<Json> transaction(String hash);
  Future<Json> block(String number);
  Future<VerifyReport> verify(String scope, String? id);
}

const ledgerRequiresApi = AppFailure(
  'requires_api_mode',
  'Blockchain evidence comes from the local Hyperledger Besu network through the local server. '
      r'Start the app with scripts\start-all.ps1 (Emulator/API mode). No blockchain data is shown in Mock mode.',
);

class MockLedgerRepository implements LedgerRepository {
  const MockLedgerRepository();
  @override
  bool get supported => false;
  Never _no() => throw ledgerRequiresApi;
  @override
  Future<LedgerNetworkStatus> status() async => _no();
  @override
  Future<LedgerPage> events({
    String? q,
    String? type,
    String? status,
    String? origin,
    String? after,
    int limit = 25,
  }) async => _no();
  @override
  Future<LedgerEventDetail> event(String id) async => _no();
  @override
  Future<EvidenceSummary> evidence(String ref) async => _no();
  @override
  Future<List<LedgerEvent>> timeline(String ref) async => _no();
  @override
  Future<Json> transaction(String hash) async => _no();
  @override
  Future<Json> block(String number) async => _no();
  @override
  Future<VerifyReport> verify(String scope, String? id) async => _no();
}

class ApiLedgerRepository implements LedgerRepository {
  ApiLedgerRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _e(String s) => Uri.encodeComponent(s.trim());

  @override
  Future<LedgerNetworkStatus> status() async =>
      LedgerNetworkStatus(await _api.get('/ledger/status') as Json);

  @override
  Future<LedgerPage> events({
    String? q,
    String? type,
    String? status,
    String? origin,
    String? after,
    int limit = 25,
  }) async => LedgerPage(
    await _api.get(
      '/ledger/events',
      query: {
        'q': (q == null || q.trim().isEmpty) ? null : q.trim(),
        'type': type,
        'status': status,
        'origin': origin,
        'after': after,
        'limit': '$limit',
      },
    ) as Json,
  );

  @override
  Future<LedgerEventDetail> event(String id) async =>
      LedgerEventDetail(await _api.get('/ledger/events/${_e(id)}') as Json);

  @override
  Future<EvidenceSummary> evidence(String ref) async => EvidenceSummary(
    await _api.get('/ledger/evidence', query: {'ref': ref.trim()}) as Json,
  );

  @override
  Future<List<LedgerEvent>> timeline(String ref) async {
    final j = await _api.get('/ledger/timeline/${_e(ref)}') as Json;
    return [for (final e in _jl(j['items'])) LedgerEvent(e)];
  }

  @override
  Future<Json> transaction(String hash) async =>
      await _api.get('/ledger/tx/${_e(hash)}') as Json;

  @override
  Future<Json> block(String number) async =>
      await _api.get('/ledger/blocks/${_e(number)}') as Json;

  @override
  Future<VerifyReport> verify(String scope, String? id) async => VerifyReport(
    await _api.post('/ledger/verify', {'scope': scope, 'id': id}) as Json,
  );
}

final ledgerRepositoryProvider = Provider<LedgerRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiLedgerRepository(ref.watch(firebaseAuthProvider).api)
      : const MockLedgerRepository(),
);
