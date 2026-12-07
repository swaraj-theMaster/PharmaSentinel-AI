import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/failures.dart';
import '../models/json_codec.dart';
import 'api_client.dart';
import 'providers.dart';

// Stage 9 – intelligent surveillance (Isolation Forest assessments, NetworkX graph, OCR, compliance).
// Contract: docs/DATA_API_CONTRACTS.md §16. Every score, metric and OCR value comes from the server,
// which computed it with the real algorithms. Mock mode NEVER shows invented scores or metrics.

List<Json> jlist(Object? v) => [
  for (final x in (v as List?) ?? const []) x as Json,
];

double? dnum(Object? v) => (v as num?)?.toDouble();

class IntelPage {
  IntelPage(Json j) : items = jlist(j['items']), next = j['next'] as String?;
  final List<Json> items;
  final String? next;
}

abstract class IntelRepository {
  bool get supported;
  Future<Json> overview();
  Future<Json> models();
  Future<IntelPage> findings({
    String? kind,
    String? status,
    String? org,
    String? after,
  });
  Future<Json> finding(String id);
  Future<Json> review(String id, String status, String? note);
  Future<List<Json>> assessments({String? entity, String? kind});
  Future<Json> reassess(String kind, String entityId);
  Future<Json> graph(String scope);
  Future<Json> recomputeGraph();
  Future<List<Json>> ocrFor(String documentId);
  Future<void> retryOcr(String documentId);
  Future<List<Json>> complianceList();
  Future<Json> compliance(String orgId);
  Future<Json> assessCompliance(String orgId);
  Future<List<Json>> complianceHistory(String orgId);
}

const intelRequiresApi = AppFailure(
  'requires_api_mode',
  'Model scores, OCR results, graph analysis and compliance assessments are computed by the local '
      r'server. Start the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never shows '
      'invented scores or metrics.',
);

class MockIntelRepository implements IntelRepository {
  const MockIntelRepository();
  @override
  bool get supported => false;
  Never _no() => throw intelRequiresApi;
  @override
  Future<Json> overview() async => _no();
  @override
  Future<Json> models() async => _no();
  @override
  Future<IntelPage> findings({
    String? kind,
    String? status,
    String? org,
    String? after,
  }) async => _no();
  @override
  Future<Json> finding(String id) async => _no();
  @override
  Future<Json> review(String id, String status, String? note) async => _no();
  @override
  Future<List<Json>> assessments({String? entity, String? kind}) async => _no();
  @override
  Future<Json> reassess(String kind, String entityId) async => _no();
  @override
  Future<Json> graph(String scope) async => _no();
  @override
  Future<Json> recomputeGraph() async => _no();
  @override
  Future<List<Json>> ocrFor(String documentId) async => _no();
  @override
  Future<void> retryOcr(String documentId) async => _no();
  @override
  Future<List<Json>> complianceList() async => _no();
  @override
  Future<Json> compliance(String orgId) async => _no();
  @override
  Future<Json> assessCompliance(String orgId) async => _no();
  @override
  Future<List<Json>> complianceHistory(String orgId) async => _no();
}

class ApiIntelRepository implements IntelRepository {
  ApiIntelRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _e(String s) => Uri.encodeComponent(s.trim());

  @override
  Future<Json> overview() async => await _api.get('/intel/overview') as Json;

  @override
  Future<Json> models() async => await _api.get('/intel/models') as Json;

  @override
  Future<IntelPage> findings({
    String? kind,
    String? status,
    String? org,
    String? after,
  }) async => IntelPage(
    await _api.get(
      '/intel/findings',
      query: {'kind': kind, 'status': status, 'org': org, 'after': after},
    ) as Json,
  );

  @override
  Future<Json> finding(String id) async =>
      await _api.get('/intel/findings/${_e(id)}') as Json;

  @override
  Future<Json> review(String id, String status, String? note) async =>
      await _api.patch('/intel/findings/${_e(id)}', {
        'reviewStatus': status,
        'note': note,
      }) as Json;

  @override
  Future<List<Json>> assessments({String? entity, String? kind}) async => jlist(
    (await _api.get(
      '/intel/assessments',
      query: {'entity': entity, 'kind': kind},
    ) as Json)['items'],
  );

  @override
  Future<Json> reassess(String kind, String entityId) async => await _api.post(
    '/intel/assessments/reassess',
    {'kind': kind, 'entityId': entityId},
  ) as Json;

  @override
  Future<Json> graph(String scope) async =>
      await _api.get('/intel/graph', query: {'scope': scope}) as Json;

  @override
  Future<Json> recomputeGraph() async =>
      await _api.post('/intel/graph/recompute') as Json;

  @override
  Future<List<Json>> ocrFor(String documentId) async => jlist(
    (await _api.get('/intel/ocr', query: {'documentId': documentId})
        as Json)['items'],
  );

  @override
  Future<void> retryOcr(String documentId) async =>
      _api.post('/intel/ocr/${_e(documentId)}/retry');

  @override
  Future<List<Json>> complianceList() async =>
      jlist((await _api.get('/intel/compliance') as Json)['items']);

  @override
  Future<Json> compliance(String orgId) async =>
      await _api.get('/intel/compliance/${_e(orgId)}') as Json;

  @override
  Future<Json> assessCompliance(String orgId) async =>
      await _api.post('/intel/compliance/${_e(orgId)}/assess') as Json;

  @override
  Future<List<Json>> complianceHistory(String orgId) async => jlist(
    (await _api.get('/intel/compliance/${_e(orgId)}/history') as Json)['items'],
  );
}

final intelRepositoryProvider = Provider<IntelRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiIntelRepository(ref.watch(firebaseAuthProvider).api)
      : const MockIntelRepository(),
);
