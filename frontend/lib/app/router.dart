import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../features/auth/account_status_screen.dart';
import '../features/auth/forgot_password_screen.dart';
import '../features/auth/login_screen.dart';
import '../features/auth/register_screen.dart';
import '../features/auth/splash_screen.dart';
import '../features/auth/welcome_screen.dart';
import '../features/common/forbidden_screen.dart';
import '../features/common/not_found_screen.dart';
import '../features/common/notifications_screen.dart';
import '../features/common/profile_screen.dart';
import '../features/common/settings_screen.dart';
import '../features/dashboards/dashboard_screen.dart';
import '../features/documents/document_detail_screen.dart';
import '../features/documents/upload_document_screen.dart';
import '../features/modules/batch_views.dart';
import '../features/modules/module_screen.dart';
import '../features/operations/create_batch_screen.dart';
import '../features/operations/driver_request_screen.dart';
import '../features/operations/new_purchase_request_screen.dart';
import '../features/operations/order_review_screen.dart';
import '../features/operations/receive_shipment_screen.dart';
import '../features/pickup/pickup_screen.dart';
import '../features/simulation/journey_live_screen.dart';
import '../features/delivery/delivery_receipt_screen.dart';
import '../features/pharmacy/pharmacy_views.dart';
import '../features/regulator/applications_views.dart';
import '../features/surveillance/investigation_views.dart';
import '../models/models.dart';
import '../repositories/providers.dart';
import 'route_guard.dart';
import 'shell/app_shell.dart';

Page<void> _page(GoRouterState state, Widget child) =>
    NoTransitionPage<void>(key: state.pageKey, child: child);

final routerProvider = Provider<GoRouter>((ref) {
  // Re-run redirects whenever the session changes (sign in / out).
  final refresh = ValueNotifier<int>(0);
  ref.listen(sessionProvider, (_, _) => refresh.value++);
  ref.onDispose(refresh.dispose);

  final router = GoRouter(
    initialLocation: Routes.splash,
    refreshListenable: refresh,
    redirect: (context, state) =>
        resolveRedirect(user: ref.read(sessionProvider), location: state.uri),
    errorBuilder: (context, state) => const NotFoundScreen(),
    routes: [
      GoRoute(path: Routes.splash, builder: (_, _) => const SplashScreen()),
      GoRoute(path: Routes.welcome, builder: (_, _) => const WelcomeScreen()),
      GoRoute(
        path: Routes.login,
        builder: (_, state) =>
            LoginScreen(from: state.uri.queryParameters['from']),
      ),
      GoRoute(path: Routes.register, builder: (_, _) => const RegisterScreen()),
      GoRoute(
        path: Routes.forgotPassword,
        builder: (_, _) => const ForgotPasswordScreen(),
      ),
      GoRoute(
        path: Routes.accountStatus,
        builder: (_, _) => const AccountStatusScreen(),
        routes: [
          // Stage 4: pending applicants upload and open their own documents.
          GoRoute(
            path: 'upload',
            builder: (_, s) => OnboardingScaffold(
              child: UploadDocumentScreen(
                typeCode: s.uri.queryParameters['type'],
                replacesId: s.uri.queryParameters['replaces'],
              ),
            ),
          ),
          GoRoute(
            path: 'documents/:id',
            builder: (_, s) => OnboardingScaffold(
              child: DocumentDetailScreen(documentId: s.pathParameters['id']!),
            ),
          ),
        ],
      ),
      GoRoute(path: Routes.notFound, builder: (_, _) => const NotFoundScreen()),
      ShellRoute(
        builder: (context, state, child) =>
            AppShell(location: state.uri.path, child: child),
        routes: [
          GoRoute(
            path: Routes.profile,
            pageBuilder: (_, s) => _page(s, const ProfileScreen()),
          ),
          GoRoute(
            path: Routes.settings,
            pageBuilder: (_, s) => _page(s, const SettingsScreen()),
          ),
          GoRoute(
            path: Routes.notifications,
            pageBuilder: (_, s) => _page(s, const NotificationsScreen()),
          ),
          GoRoute(
            path: Routes.forbidden,
            pageBuilder: (_, s) =>
                _page(s, ForbiddenScreen(from: s.uri.queryParameters['from'])),
          ),
          for (final role in UserRole.values) ...[
            GoRoute(
              path: role.homePath,
              pageBuilder: (_, s) => _page(s, DashboardScreen(role: role)),
            ),
            // Stage 2 workflow pages (must come before `/{role}/:module`).
            if (role == UserRole.manufacturer)
              GoRoute(
                path: '/manufacturer/batches/new',
                pageBuilder: (_, s) => _page(s, const CreateBatchScreen()),
              ),
            if (role == UserRole.warehouse) ...[
              GoRoute(
                path: '/warehouse/incoming/:id/receive',
                pageBuilder: (_, s) => _page(
                  s,
                  ReceiveShipmentScreen(shipmentId: s.pathParameters['id']!),
                ),
              ),
              GoRoute(
                path: '/warehouse/orders/:id',
                pageBuilder: (_, s) => _page(
                  s,
                  OrderReviewScreen(orderId: s.pathParameters['id']!),
                ),
              ),
            ],
            if (role == UserRole.distributor)
              GoRoute(
                path: '/distributor/orders/new',
                pageBuilder: (_, s) =>
                    _page(s, const NewPurchaseRequestScreen()),
              ),
            // Stage 7: receipt of driver deliveries, pharmacy ordering, distributor review, patients.
            if (role == UserRole.distributor || role == UserRole.pharmacy)
              GoRoute(
                path: '/${role.wire}/incoming/:id/receive',
                pageBuilder: (_, s) => _page(
                  s,
                  DeliveryReceiptScreen(
                    key: ValueKey('receive-${s.pathParameters['id']}'),
                    shipmentId: s.pathParameters['id']!,
                    portal: role.wire,
                  ),
                ),
              ),
            if (role == UserRole.distributor)
              GoRoute(
                path: '/distributor/sales/:id',
                pageBuilder: (_, s) => _page(
                  s,
                  OrderReviewScreen(
                    orderId: s.pathParameters['id']!,
                    listPath: '/distributor/sales',
                    listLabel: 'Pharmacy requests',
                    transportPath: '/distributor/transport',
                  ),
                ),
              ),
            if (role == UserRole.pharmacy) ...[
              GoRoute(
                path: '/pharmacy/orders/new',
                pageBuilder: (_, s) => _page(
                  s,
                  const NewPurchaseRequestScreen(portal: 'pharmacy'),
                ),
              ),
              GoRoute(
                path: '/pharmacy/patients/:id',
                pageBuilder: (_, s) => _page(
                  s,
                  PatientDetailScreen(
                    key: ValueKey('patient-${s.pathParameters['id']}'),
                    patientId: s.pathParameters['id']!,
                  ),
                ),
              ),
            ],
            if (role == UserRole.driver)
              GoRoute(
                path: '/driver/pickup/:id',
                pageBuilder: (_, s) =>
                    _page(s, PickupScreen(shipmentId: s.pathParameters['id']!)),
              ),
            // Stage 6: live simulation – the driver drives, others watch.
            GoRoute(
              path: role == UserRole.driver
                  ? '/driver/simulation/:id'
                  : '/${role.wire}/tracking/:id',
              pageBuilder: (_, s) => _page(
                s,
                JourneyLiveScreen(
                  // a new journey ID must start a NEW screen (own poller), not
                  // reuse the state of the journey shown before
                  key: ValueKey('live-${s.pathParameters['id']}'),
                  journeyId: s.pathParameters['id']!,
                  backPath:
                      s.uri.queryParameters['from'] ??
                      (role == UserRole.driver
                          ? '/driver/journeys'
                          : role.homePath),
                  backLabel: 'Back',
                ),
              ),
            ),
            if (role == UserRole.driver)
              GoRoute(
                path: '/driver/requests/:id',
                pageBuilder: (_, s) => _page(
                  s,
                  DriverRequestScreen(requestId: s.pathParameters['id']!),
                ),
              ),
            // Stage 4: documents (upload before :id), regulator review pages.
            if (role != UserRole.regulator)
              GoRoute(
                path: '/${role.wire}/documents/upload',
                pageBuilder: (_, s) => _page(
                  s,
                  UploadDocumentScreen(
                    typeCode: s.uri.queryParameters['type'],
                    replacesId: s.uri.queryParameters['replaces'],
                  ),
                ),
              ),
            GoRoute(
              path: '/${role.wire}/documents/:id',
              pageBuilder: (_, s) => _page(
                s,
                DocumentDetailScreen(documentId: s.pathParameters['id']!),
              ),
            ),
            if (role == UserRole.regulator)
              GoRoute(
                path: '/regulator/investigations/:id',
                pageBuilder: (_, s) =>
                    _page(s, CaseDetailScreen(caseId: s.pathParameters['id']!)),
              ),
            if (role == UserRole.regulator)
              GoRoute(
                path: '/regulator/applications/:uid',
                pageBuilder: (_, s) => _page(
                  s,
                  ApplicationDetailScreen(uid: s.pathParameters['uid']!),
                ),
              ),
            if (role == UserRole.manufacturer)
              GoRoute(
                path: '/${role.wire}/batches/:id',
                pageBuilder: (_, s) => _page(
                  s,
                  BatchDetailScreen(batchId: s.pathParameters['id']!),
                ),
              ),
            GoRoute(
              path: '/${role.wire}/:module',
              pageBuilder: (_, s) => _page(
                s,
                ModuleScreen(role: role, moduleId: s.pathParameters['module']!),
              ),
            ),
          ],
        ],
      ),
    ],
  );
  ref.onDispose(router.dispose);
  return router;
});
