import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/failures.dart';
import '../models/compliance.dart' show FileDownload;
import '../models/json_codec.dart';
import 'api_client.dart';
import 'intel_repository.dart' show jlist;
import 'providers.dart';

// Stage 10 – regulatory surveillance centre: summary, India map (operational + isolated research), state
// drill-down, unified triage, investigations, clarifications, demo decisions, reports, assessment jobs.
// Contract: docs/DATA_API_CONTRACTS.md §17. Everything is computed by the local server; Mock mode never shows
// geographic statistics, cases or findings (it says "Needs the local server").

abstract class SurveillanceRepository {
  bool get supported;
  Future<Json> summary();
  Future<Json> regions();
  Future<Json> map({
    required String mode,
    required String layer,
    required String period,
  });
  Future<Json> state(String code, {String period = '30d', int page = 1});
  Future<Json> triage(Map<String, String?> filters);
  Future<Json> triageAction(Json body);
  Future<List<Json>> triageHistory(String source, String id);
  Future<List<Json>> escalated();
  Future<List<Json>> regulators();
  Future<List<Json>> cases({String status = 'all', String? q});
  Future<Json> createCase(Json body);
  Future<Json> caseDetail(String id);
  Future<Json> caseAction(String id, String action, Json body);
  Future<Json> myRequests();
  Future<Json> respond(String clarificationId, Json body);
  Future<Json> reviewClarification(String clarificationId, Json body);
  Future<Json> report(String kind, {String period = '30d', String? caseId});
  Future<FileDownload> reportFile(
    String kind,
    String format, {
    String period = '30d',
    String? caseId,
  });
  Future<Json> jobs({String? state});
}

const surveillanceRequiresApi = AppFailure(
  'requires_api_mode',
  'The surveillance centre, India map, investigations and reports are computed by the local server. Start the '
      r'app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never shows invented statistics or cases.',
);

class MockSurveillanceRepository implements SurveillanceRepository {
  const MockSurveillanceRepository();
  @override
  bool get supported => false;
  Never _no() => throw surveillanceRequiresApi;
  @override
  Future<Json> summary() async => _no();
  @override
  Future<Json> regions() async => _no();
  @override
  Future<Json> map({
    required String mode,
    required String layer,
    required String period,
  }) async => _no();
  @override
  Future<Json> state(
    String code, {
    String period = '30d',
    int page = 1,
  }) async => _no();
  @override
  Future<Json> triage(Map<String, String?> filters) async => _no();
  @override
  Future<Json> triageAction(Json body) async => _no();
  @override
  Future<List<Json>> triageHistory(String source, String id) async => _no();
  @override
  Future<List<Json>> escalated() async => _no();
  @override
  Future<List<Json>> regulators() async => _no();
  @override
  Future<List<Json>> cases({String status = 'all', String? q}) async => _no();
  @override
  Future<Json> createCase(Json body) async => _no();
  @override
  Future<Json> caseDetail(String id) async => _no();
  @override
  Future<Json> caseAction(String id, String action, Json body) async => _no();
  @override
  Future<Json> myRequests() async => _no();
  @override
  Future<Json> respond(String clarificationId, Json body) async => _no();
  @override
  Future<Json> reviewClarification(String clarificationId, Json body) async =>
      _no();
  @override
  Future<Json> report(
    String kind, {
    String period = '30d',
    String? caseId,
  }) async => _no();
  @override
  Future<FileDownload> reportFile(
    String kind,
    String format, {
    String period = '30d',
    String? caseId,
  }) async => _no();
  @override
  Future<Json> jobs({String? state}) async => _no();
}

class ApiSurveillanceRepository implements SurveillanceRepository {
  ApiSurveillanceRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _e(String s) => Uri.encodeComponent(s.trim());

  @override
  Future<Json> summary() async =>
      await _api.get('/surveillance/summary') as Json;

  @override
  Future<Json> regions() async =>
      await _api.get('/surveillance/regions') as Json;

  @override
  Future<Json> map({
    required String mode,
    required String layer,
    required String period,
  }) async => await _api.get(
    '/surveillance/map',
    query: {'mode': mode, 'layer': layer, 'period': period},
  ) as Json;

  @override
  Future<Json> state(
    String code, {
    String period = '30d',
    int page = 1,
  }) async => await _api.get(
    '/surveillance/states/${_e(code)}',
    query: {'period': period, 'page': '$page'},
  ) as Json;

  @override
  Future<Json> triage(Map<String, String?> filters) async =>
      await _api.get('/triage', query: filters) as Json;

  @override
  Future<Json> triageAction(Json body) async =>
      await _api.post('/triage/action', body) as Json;

  @override
  Future<List<Json>> triageHistory(String source, String id) async => jlist(
    (await _api.get('/triage/${_e(source)}/${_e(id)}/history')
        as Json)['items'],
  );

  @override
  Future<List<Json>> escalated() async =>
      jlist((await _api.get('/triage/escalated') as Json)['items']);

  @override
  Future<List<Json>> regulators() async =>
      jlist((await _api.get('/regulators') as Json)['items']);

  @override
  Future<List<Json>> cases({String status = 'all', String? q}) async => jlist(
    (await _api.get('/investigations', query: {'status': status, 'q': q})
        as Json)['items'],
  );

  @override
  Future<Json> createCase(Json body) async =>
      await _api.post('/investigations', body) as Json;

  @override
  Future<Json> caseDetail(String id) async =>
      await _api.get('/investigations/${_e(id)}') as Json;

  @override
  Future<Json> caseAction(String id, String action, Json body) async =>
      await _api.post('/investigations/${_e(id)}/$action', body) as Json;

  @override
  Future<Json> myRequests() async =>
      await _api.get('/clarifications/mine') as Json;

  @override
  Future<Json> respond(String clarificationId, Json body) async =>
      await _api.post('/clarifications/${_e(clarificationId)}/respond', body)
          as Json;

  @override
  Future<Json> reviewClarification(String clarificationId, Json body) async =>
      await _api.post('/clarifications/${_e(clarificationId)}/review', body)
          as Json;

  @override
  Future<Json> report(
    String kind, {
    String period = '30d',
    String? caseId,
  }) async => await _api.get(
    '/reports/${_e(kind)}',
    query: {'format': 'json', 'period': period, 'caseId': caseId},
  ) as Json;

  @override
  Future<FileDownload> reportFile(
    String kind,
    String format, {
    String period = '30d',
    String? caseId,
  }) async {
    final q =
        'format=$format&period=$period${caseId == null ? '' : '&caseId=${_e(caseId)}'}';
    final (bytes, mime, name) = await _api.getBytes('/reports/${_e(kind)}?$q');
    return FileDownload(
      bytes: bytes,
      mimeType: mime,
      fileName: name ?? 'pharmasentinel-demo-$kind.$format',
    );
  }

  @override
  Future<Json> jobs({String? state}) async =>
      await _api.get('/assessment-jobs', query: {'state': state}) as Json;
}

final surveillanceRepositoryProvider = Provider<SurveillanceRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiSurveillanceRepository(ref.watch(firebaseAuthProvider).api)
      : const MockSurveillanceRepository(),
);
