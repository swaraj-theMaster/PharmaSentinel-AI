import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/failures.dart';
import '../models/compliance.dart' show FileDownload;
import '../models/json_codec.dart';
import 'api_client.dart';
import 'intel_repository.dart' show jlist;
import 'providers.dart';

// Stage 11 – administration and reconciliation: setup checklist, product catalogue with specification versions,
// facility / truck administration, authorised trading relationships, the synthetic academic registry and the
// compliance policy comparison. Contract: docs/DATA_API_CONTRACTS.md §18. Mock mode never invents these records.

abstract class AdminRepository {
  bool get supported;
  Future<Json> checklist();
  Future<Json> products({String? status, String? q});
  Future<Json> product(String id);
  Future<Json> createProduct(Json body);
  Future<Json> updateProduct(String id, Json body);
  Future<Json> productStatus(String id, Json body);
  Future<Json> myFacilities();
  Future<Json> updateFacility(String id, Json body);
  Future<Json> updateTruck(Json body);
  Future<Json> links();
  Future<List<Json>> candidates(String type);
  Future<Json> requestLink(Json body);
  Future<Json> linkAction(String requestId, String action, Json body);
  Future<Json> deactivateLink(String linkId, Json body);
  Future<Json> registry({String? q});
  Future<Json> createRegistry(Json body);
  Future<Json> updateRegistry(String id, Json body);
  Future<FileDownload> registrySample(String id);
  Future<Json> complianceCompare(String orgId);
  Future<Json> assessCompliance(String orgId, {String? policy});
}

const adminRequiresApi = AppFailure(
  'requires_api_mode',
  'Products, trading partners, facility / truck settings and the synthetic registry are managed by the local '
      r'server. Start the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never invents them.',
);

class MockAdminRepository implements AdminRepository {
  const MockAdminRepository();
  @override
  bool get supported => false;
  Never _no() => throw adminRequiresApi;
  @override
  Future<Json> checklist() async => _no();
  @override
  Future<Json> products({String? status, String? q}) async => _no();
  @override
  Future<Json> product(String id) async => _no();
  @override
  Future<Json> createProduct(Json body) async => _no();
  @override
  Future<Json> updateProduct(String id, Json body) async => _no();
  @override
  Future<Json> productStatus(String id, Json body) async => _no();
  @override
  Future<Json> myFacilities() async => _no();
  @override
  Future<Json> updateFacility(String id, Json body) async => _no();
  @override
  Future<Json> updateTruck(Json body) async => _no();
  @override
  Future<Json> links() async => _no();
  @override
  Future<List<Json>> candidates(String type) async => _no();
  @override
  Future<Json> requestLink(Json body) async => _no();
  @override
  Future<Json> linkAction(String requestId, String action, Json body) async =>
      _no();
  @override
  Future<Json> deactivateLink(String linkId, Json body) async => _no();
  @override
  Future<Json> registry({String? q}) async => _no();
  @override
  Future<Json> createRegistry(Json body) async => _no();
  @override
  Future<Json> updateRegistry(String id, Json body) async => _no();
  @override
  Future<FileDownload> registrySample(String id) async => _no();
  @override
  Future<Json> complianceCompare(String orgId) async => _no();
  @override
  Future<Json> assessCompliance(String orgId, {String? policy}) async => _no();
}

class ApiAdminRepository implements AdminRepository {
  ApiAdminRepository(this._api);
  final ApiClient _api;

  @override
  bool get supported => true;

  String _e(String s) => Uri.encodeComponent(s.trim());

  @override
  Future<Json> checklist() async => await _api.get('/setup/checklist') as Json;

  @override
  Future<Json> products({String? status, String? q}) async =>
      await _api.get('/catalogue/products', query: {'status': status, 'q': q})
          as Json;

  @override
  Future<Json> product(String id) async =>
      await _api.get('/catalogue/products/${_e(id)}') as Json;

  @override
  Future<Json> createProduct(Json body) async =>
      await _api.post('/catalogue/products', body) as Json;

  @override
  Future<Json> updateProduct(String id, Json body) async =>
      await _api.patch('/catalogue/products/${_e(id)}', body) as Json;

  @override
  Future<Json> productStatus(String id, Json body) async =>
      await _api.post('/catalogue/products/${_e(id)}/status', body) as Json;

  @override
  Future<Json> myFacilities() async =>
      await _api.get('/facilities/mine') as Json;

  @override
  Future<Json> updateFacility(String id, Json body) async =>
      await _api.patch('/facilities/${_e(id)}', body) as Json;

  @override
  Future<Json> updateTruck(Json body) async =>
      await _api.patch('/trucks/me', body) as Json;

  @override
  Future<Json> links() async => await _api.get('/supply-links') as Json;

  @override
  Future<List<Json>> candidates(String type) async => jlist(
    (await _api.get('/supply-links/candidates', query: {'type': type})
        as Json)['items'],
  );

  @override
  Future<Json> requestLink(Json body) async =>
      await _api.post('/supply-links/requests', body) as Json;

  @override
  Future<Json> linkAction(String requestId, String action, Json body) async =>
      await _api.post('/supply-links/requests/${_e(requestId)}/$action', body)
          as Json;

  @override
  Future<Json> deactivateLink(String linkId, Json body) async =>
      await _api.post('/supply-links/${_e(linkId)}/deactivate', body) as Json;

  @override
  Future<Json> registry({String? q}) async =>
      await _api.get('/registry', query: {'q': q}) as Json;

  @override
  Future<Json> createRegistry(Json body) async =>
      await _api.post('/registry', body) as Json;

  @override
  Future<Json> updateRegistry(String id, Json body) async =>
      await _api.patch('/registry/${_e(id)}', body) as Json;

  @override
  Future<FileDownload> registrySample(String id) async {
    final (bytes, mime, name) = await _api.getBytes(
      '/registry/${_e(id)}/sample-document?format=pdf',
    );
    return FileDownload(
      bytes: bytes,
      mimeType: mime,
      fileName: name ?? 'sample-$id.pdf',
    );
  }

  @override
  Future<Json> complianceCompare(String orgId) async =>
      await _api.get('/compliance/${_e(orgId)}/compare') as Json;

  @override
  Future<Json> assessCompliance(
    String orgId, {
    String? policy,
  }) async => await _api.post(
    '/intel/compliance/${_e(orgId)}/assess${policy == null ? '' : '?policy=$policy'}',
  ) as Json;
}

final adminRepositoryProvider = Provider<AdminRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiAdminRepository(ref.watch(firebaseAuthProvider).api)
      : const MockAdminRepository(),
);
