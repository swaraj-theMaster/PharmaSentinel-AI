import 'package:flutter/widgets.dart' show AppLifecycleState, WidgetsBinding;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show FutureProviderFamily;

import '../core/app_config.dart';
import '../core/failures.dart';
import '../models/models.dart';
import 'api_supply_repository.dart';
import 'auth_repository.dart';
import 'compliance_repository.dart';
import 'pickup_repository.dart';
import 'simulation_repository.dart';
import 'distribution_repository.dart';
import 'firebase_auth_repository.dart';
import 'mock_supply_repository.dart';
import 'supply_repository.dart';

// ------------------------------------------------------------ mode + repositories
// Mock mode (default) keeps the Stage 1/2 offline prototype. API mode
// (`--dart-define=APP_MODE=api`, overridden in main.dart) uses the Firebase
// Auth emulator + FastAPI + Firestore emulator. No silent fallback between them.

final appConfigProvider = Provider<AppConfig>((ref) => AppConfig.mockDefault);

final firebaseAuthProvider = Provider<FirebaseAuthRepository>(
  (ref) => FirebaseAuthRepository(ref.watch(appConfigProvider)),
);

final authRepositoryProvider = Provider<AuthRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ref.watch(firebaseAuthProvider)
      : MockAuthRepository(),
);

final supplyRepositoryProvider = Provider<SupplyRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiSupplyRepository(ref.watch(firebaseAuthProvider).api)
      : MockSupplyRepository(),
);

/// User restored from a previous visit before the app started (API mode).
final initialUserProvider = Provider<AppUser?>((ref) => null);

/// Set when API mode could not reach the local services at start-up.
final startupProblemProvider = Provider<String?>((ref) => null);

// ------------------------------------------------------------ session

/// The signed-in user, or null. Mock mode: in-memory only (reloading the page
/// signs out). API mode: restored after a reload from the Auth emulator session.
class SessionController extends Notifier<AppUser?> {
  @override
  AppUser? build() {
    final auth = ref.read(authRepositoryProvider);
    if (auth is FirebaseAuthRepository) {
      // Token could not be refreshed (expired / revoked) → back to sign-in.
      auth.addSessionExpiredListener(() => state = null);
    }
    return ref.read(initialUserProvider);
  }

  AuthRepository get _auth => ref.read(authRepositoryProvider);

  Future<AppUser> signIn(String email, String password) async {
    final user = await _auth.signIn(email, password);
    state = user;
    return user;
  }

  Future<AppUser> register(RegistrationRequest request) async {
    final user = await _auth.register(request);
    state = user;
    return user;
  }

  Future<void> updateProfile({
    required String displayName,
    String? phone,
  }) async {
    final current = state;
    if (current == null) return;
    state = await _auth.updateProfile(
      current.uid,
      displayName: displayName,
      phone: phone,
    );
  }

  Future<void> signOut() async {
    await _auth.signOut();
    state = null;
  }

  /// Re-reads the signed-in user's profile (e.g. after the regulator approved
  /// the account application) and refreshes all data.
  Future<AppUser?> refreshAccount() async {
    final current = state;
    if (current == null) return null;
    final fresh = await _auth.refreshUser(current.uid);
    if (fresh != null) state = fresh;
    ref.read(dataRevisionProvider.notifier).bump();
    return fresh;
  }

  /// Restores seed data in both repositories. Demo identities stay signed
  /// in (with their original profile); newly registered accounts are removed
  /// and therefore signed out.
  Future<void> resetDemo() async {
    await ref.read(supplyRepositoryProvider).resetDemo();
    await _auth.resetDemo();
    final current = state;
    state = current == null ? null : await _auth.refreshUser(current.uid);
    ref.read(dataRevisionProvider.notifier).bump();
  }
}

final sessionProvider = NotifierProvider<SessionController, AppUser?>(
  SessionController.new,
);

final viewerProvider = Provider<Viewer?>((ref) {
  final user = ref.watch(sessionProvider);
  return user == null ? null : Viewer.fromUser(user);
});

/// Incremented after every mock mutation so that query providers refetch.
class DataRevision extends Notifier<int> {
  @override
  int build() => 0;
  void bump() => state++;
}

final dataRevisionProvider = NotifierProvider<DataRevision, int>(
  DataRevision.new,
);

/// API mode only: shared data changes in other browser sessions, so every
/// signed-in session re-fetches periodically ([AppConfig.refreshInterval],
/// default 10 s) and on demand (refresh button). This is **periodic polling**,
/// not a live push stream. The state is the time of the last refresh.
class LiveSync extends Notifier<DateTime?> {
  Timer? _timer;

  @override
  DateTime? build() {
    final config = ref.watch(appConfigProvider);
    final signedIn = ref.watch(viewerProvider) != null;
    _timer?.cancel();
    ref.onDispose(() => _timer?.cancel());
    if (!config.isApi || !signedIn) return null;
    _timer = Timer.periodic(config.refreshInterval, (_) {
      // Stage 11 (Firebase quota readiness): a hidden browser tab / paused app does not poll. Pressing the
      // refresh button or doing anything still refreshes immediately.
      final life = WidgetsBinding.instance.lifecycleState;
      if (life == null || life == AppLifecycleState.resumed) refreshNow();
    });
    return DateTime.now();
  }

  void refreshNow() {
    final repo = ref.read(supplyRepositoryProvider);
    if (repo is ApiSupplyRepository) {
      // Keep the app clock in step with the server clock (errors surface on the pages).
      unawaited(repo.systemStatus().then((_) {}, onError: (_) {}));
    }
    ref.read(dataRevisionProvider.notifier).bump();
    state = DateTime.now();
  }
}

final liveSyncProvider = NotifierProvider<LiveSync, DateTime?>(LiveSync.new);

// ------------------------------------------------------------ queries

/// Helper: a scoped query that re-runs when the viewer or data changes.
FutureProvider<T> _scoped<T>(
  T empty,
  Future<T> Function(SupplyRepository repo, Viewer viewer) query,
) {
  return FutureProvider<T>((ref) {
    ref.watch(dataRevisionProvider);
    final viewer = ref.watch(viewerProvider);
    if (viewer == null) return Future.value(empty);
    return query(ref.watch(supplyRepositoryProvider), viewer);
  });
}

final referenceDataProvider = FutureProvider<ReferenceData>((ref) {
  ref.watch(dataRevisionProvider);
  return ref.watch(supplyRepositoryProvider).referenceData();
});

final dashboardProvider = FutureProvider<DashboardSummary?>((ref) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(null);
  return ref.watch(supplyRepositoryProvider).dashboard(viewer);
});

final alertsProvider = _scoped<List<Alert>>(const [], (r, v) => r.alerts(v));
final activityProvider = _scoped<List<ActivityEvent>>(
  const [],
  (r, v) => r.activity(v),
);
final notificationsProvider = _scoped<List<AppNotification>>(
  const [],
  (r, v) => r.notifications(v),
);
final batchesProvider = _scoped<List<Batch>>(const [], (r, v) => r.batches(v));
final inventoryProvider = _scoped<List<InventoryLine>>(
  const [],
  (r, v) => r.inventory(v),
);
final transportRequestsProvider = _scoped<List<TransportRequest>>(
  const [],
  (r, v) => r.transportRequests(v),
);
final documentsProvider = _scoped<List<DocumentRecord>>(
  const [],
  (r, v) => r.documents(v),
);
final sensorsProvider = _scoped<List<SensorView>>(
  const [],
  (r, v) => r.sensors(v),
);
final dispensingProvider = _scoped<List<DispensingRecord>>(
  const [],
  (r, v) => r.dispensing(v),
);
final stateActivityProvider = _scoped<List<StateActivity>>(
  const [],
  (r, v) => r.stateActivity(v),
);
final organizationsProvider = _scoped<List<Organization>>(
  const [],
  (r, v) => r.organizations(v),
);

final driverWorkProvider = FutureProvider<DriverWork?>((ref) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(null);
  return ref.watch(supplyRepositoryProvider).driverWork(viewer);
});

final ordersProvider = FutureProvider.family<List<OrderView>, OrderDirection>((
  ref,
  direction,
) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(const []);
  return ref.watch(supplyRepositoryProvider).orders(viewer, direction);
});

final shipmentsProvider =
    FutureProvider.family<List<ShipmentView>, ShipmentScope>((ref, scope) {
      ref.watch(dataRevisionProvider);
      final viewer = ref.watch(viewerProvider);
      if (viewer == null) return Future.value(const []);
      return ref.watch(supplyRepositoryProvider).shipments(viewer, scope);
    });

final batchTraceProvider = FutureProvider.family<BatchTrace?, String>((
  ref,
  batchId,
) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(null);
  return ref.watch(supplyRepositoryProvider).batchTrace(viewer, batchId);
});

/// Unread notification count for the badge in the top bar.
final unreadCountProvider = Provider<int>((ref) {
  final list = ref.watch(notificationsProvider);
  return list.maybeWhen(
    data: (items) => items.where((n) => !n.read).length,
    orElse: () => 0,
  );
});

// ------------------------------------------------------------ Stage 2

/// Runs a repository operation as the signed-in user, then refreshes every
/// query (dashboards, lists, notifications) so all portals show the change.
Future<T> runOperation<T>(
  WidgetRef ref,
  Future<T> Function(SupplyRepository repo, Viewer viewer) operation,
) async {
  final viewer = ref.read(viewerProvider);
  if (viewer == null) {
    throw const AppFailure('unauthenticated', 'Please sign in again.');
  }
  try {
    return await operation(ref.read(supplyRepositoryProvider), viewer);
  } finally {
    // Also after a failure: rejected scans are recorded for audit.
    ref.read(dataRevisionProvider.notifier).bump();
  }
}

/// New idempotency key for one form submission (`clientRequestId`).
String newClientRequestId(String prefix) =>
    '$prefix-${DateTime.now().microsecondsSinceEpoch}-${_requestCounter++}';
int _requestCounter = 0;

FutureProvider<T?> _viewerQuery<T>(
  Future<T> Function(SupplyRepository repo, Viewer viewer) query,
) => FutureProvider<T?>((ref) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(null);
  return query(ref.watch(supplyRepositoryProvider), viewer);
});

final batchEligibilityProvider = _viewerQuery<EligibilityReport>(
  (r, v) => r.batchCreationEligibility(v),
);

final dispatchOptionsProvider = _viewerQuery<DispatchOptions>(
  (r, v) => r.dispatchOptions(v),
);

final supplierOptionsProvider = _viewerQuery<List<SupplierOption>>(
  (r, v) => r.supplierOptions(v),
);

final transportBoardProvider = _viewerQuery<List<TransportRequestView>>(
  (r, v) => r.transportBoard(v),
);

FutureProviderFamily<T?, A> _viewerFamily<T, A>(
  Future<T> Function(SupplyRepository repo, Viewer viewer, A arg) query,
) => FutureProvider.family<T?, A>((ref, arg) {
  ref.watch(dataRevisionProvider);
  final viewer = ref.watch(viewerProvider);
  if (viewer == null) return Future.value(null);
  return query(ref.watch(supplyRepositoryProvider), viewer, arg);
});

final receiptViewProvider = _viewerFamily<ReceiptView?, String>(
  (r, v, id) => r.receiptView(v, id),
);

final orderProvider = _viewerFamily<OrderView?, String>(
  (r, v, id) => r.order(v, id),
);

final reservationPlanProvider = _viewerFamily<ReservationPlan, String>(
  (r, v, id) => r.reservationPlan(v, id),
);

final transportRequestDetailProvider =
    _viewerFamily<TransportRequestView?, String>(
      (r, v, id) => r.transportRequestDetail(v, id),
    );

/// Quote for (seller, product, units) – whole-carton check before submit.
final orderQuoteProvider =
    _viewerFamily<
      OrderQuote,
      ({String sellerOrgId, String productId, int units})
    >(
      (r, v, q) => r.quoteOrder(
        v,
        sellerOrgId: q.sellerOrgId,
        productId: q.productId,
        units: q.units,
      ),
    );

// ------------------------------------------------------------ Stage 4: documents, onboarding, labels

final complianceRepositoryProvider = Provider<ComplianceRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiComplianceRepository(ref.watch(firebaseAuthProvider).api)
      : const MockComplianceRepository(),
);

/// The signed-in user's own account application (pending users, API mode).
final onboardingProvider = FutureProvider<OnboardingState?>((ref) {
  ref.watch(dataRevisionProvider);
  final user = ref.watch(sessionProvider);
  final repo = ref.watch(complianceRepositoryProvider);
  if (user == null || !repo.supportsFiles || user.role == UserRole.regulator) {
    return Future.value(null);
  }
  return repo.onboarding();
});

final documentDetailProvider = FutureProvider.family<DocumentDetail?, String>((
  ref,
  id,
) {
  ref.watch(dataRevisionProvider);
  if (ref.watch(sessionProvider) == null) return Future.value(null);
  return ref.watch(complianceRepositoryProvider).documentDetail(id);
});

final documentTypesProvider = FutureProvider<List<DocumentTypeOption>>((ref) {
  final user = ref.watch(sessionProvider);
  if (user == null) return Future.value(const []);
  return ref.watch(complianceRepositoryProvider).documentTypes(user.role);
});

/// Regulator document review list. Key: (status, typeCode, ownerId, query).
typedef DocumentFilter = (String?, String?, String?, String?);

final regulatorDocumentsProvider =
    FutureProvider.family<List<DocumentRecord>, DocumentFilter>((ref, f) {
      ref.watch(dataRevisionProvider);
      if (ref.watch(viewerProvider) == null) return Future.value(const []);
      return ref
          .watch(complianceRepositoryProvider)
          .regulatorDocuments(
            status: f.$1,
            typeCode: f.$2,
            ownerId: f.$3,
            query: f.$4,
          );
    });

/// Regulator account applications. Key: (status, role, query).
typedef ApplicationFilter = (String?, String?, String?);

final applicationsProvider =
    FutureProvider.family<List<AccountApplication>, ApplicationFilter>((
      ref,
      f,
    ) {
      ref.watch(dataRevisionProvider);
      if (ref.watch(viewerProvider) == null) return Future.value(const []);
      return ref
          .watch(complianceRepositoryProvider)
          .applications(status: f.$1, role: f.$2, query: f.$3);
    });

final applicationDetailProvider =
    FutureProvider.family<OnboardingState?, String>((ref, uid) {
      ref.watch(dataRevisionProvider);
      if (ref.watch(viewerProvider) == null) return Future.value(null);
      return ref.watch(complianceRepositoryProvider).applicationDetail(uid);
    });

// ------------------------------------------------------------ Stage 5: driver pickup

final pickupRepositoryProvider = Provider<PickupRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiPickupRepository(ref.watch(firebaseAuthProvider).api)
      : const MockPickupRepository(),
);

/// Stage 6 – live truck simulation + virtual sensors (API mode only; Mock mode
/// explains that the local server is needed – no silent fallback).
final simulationRepositoryProvider = Provider<SimulationRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiSimulationRepository(ref.watch(firebaseAuthProvider).api)
      : const MockSimulationRepository(),
);

/// Stage 7 – delivery receipt, quality hold, patients, prescriptions, dispensing
/// (API mode only; Mock mode explains that the local server is needed).
final distributionRepositoryProvider = Provider<DistributionRepository>(
  (ref) => ref.watch(appConfigProvider).isApi
      ? ApiDistributionRepository(ref.watch(firebaseAuthProvider).api)
      : const MockDistributionRepository(),
);
