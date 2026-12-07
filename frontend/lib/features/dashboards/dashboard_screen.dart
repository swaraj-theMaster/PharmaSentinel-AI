import '../admin/admin_views.dart' show SetupChecklistCard;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../modules/batch_views.dart';
import '../modules/shipment_views.dart';
import '../modules/stock_views.dart';
import 'dashboard_parts.dart';

/// Entry point for `/{role}/dashboard`. Each role gets its own layout.
class DashboardScreen extends StatelessWidget {
  const DashboardScreen({super.key, required this.role});
  final UserRole role;

  @override
  Widget build(BuildContext context) => switch (role) {
    UserRole.manufacturer => const _ManufacturerDashboard(),
    UserRole.warehouse => const _WarehouseDashboard(),
    UserRole.driver => const _DriverDashboard(),
    UserRole.distributor => const _DistributorDashboard(),
    UserRole.pharmacy => const _PharmacyDashboard(),
    UserRole.regulator => const _RegulatorDashboard(),
  };
}

// ================================================================ manufacturer

class _ManufacturerDashboard extends ConsumerWidget {
  const _ManufacturerDashboard();
  static const p = '/manufacturer';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return PageBody(
      children: [
        const SetupChecklistCard(), // Stage 11: what to do next after approval
        DashboardHeader(
          subtitle: 'Create traceable stock and follow it downstream.',
          actions: [
            QuickAction(
              'Create batch',
              Icons.add,
              primary: true,
              () => context.go('$p/batches/new'),
            ),
            QuickAction(
              'Dispatch to warehouse',
              Icons.outbox_outlined,
              () => context.go('$p/dispatch'),
            ),
            QuickAction(
              'View batches',
              Icons.inventory_2_outlined,
              () => context.go('$p/batches'),
            ),
            QuickAction(
              'Track shipments',
              Icons.local_shipping_outlined,
              () => context.go('$p/transport'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'batches': '$p/batches',
            'pending_dispatch': '$p/dispatch',
            'awaiting_receipt': '$p/transport',
            'active_trucks': '$p/transport',
            'near_expiry': '$p/alerts',
            'alerts': '$p/alerts',
          },
        ),
        ResponsiveColumns(
          left: [const SummaryChartCard(), _RecentBatchesCard()],
          right: const [
            AlertsPreviewCard(alertsRoute: '$p/alerts'),
            _CertificateStatusCard(documentsRoute: '$p/documents'),
            RecentActivityCard(historyRoute: '$p/history', limit: 4),
          ],
        ),
      ],
    );
  }
}

class _RecentBatchesCard extends ConsumerWidget {
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final batches = ref.watch(batchesProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return SectionCard(
      title: 'Recent batches',
      action: TextButton(
        onPressed: () => context.go('/manufacturer/batches'),
        child: const Text('View all'),
      ),
      child: AsyncValueView<List<Batch>>(
        value: batches,
        builder: (list) => refs == null
            ? const LoadingView()
            : Column(
                children: [
                  for (final b in list.take(3))
                    Padding(
                      padding: const EdgeInsets.only(bottom: Gap.sm),
                      child: BatchTile(batch: b, refs: refs),
                    ),
                ],
              ),
      ),
    );
  }
}

class _CertificateStatusCard extends ConsumerWidget {
  const _CertificateStatusCard({required this.documentsRoute});
  final String documentsRoute;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final docs = ref.watch(documentsProvider);
    return SectionCard(
      title: 'Certificates & licences',
      subtitle: 'Not verified – OCR compares them with the synthetic registry',
      action: TextButton(
        onPressed: () => context.go(documentsRoute),
        child: const Text('Open'),
      ),
      child: AsyncValueView<List<DocumentRecord>>(
        value: docs,
        builder: (list) => Column(
          children: [
            for (final d in list)
              Padding(
                padding: const EdgeInsets.only(bottom: Gap.sm),
                child: Row(
                  children: [
                    Expanded(child: Text('${d.type}\n${d.number}')),
                    StatusChip(d.status.label, tone: toneForDocument(d.status)),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

// ================================================================ warehouse

class _WarehouseDashboard extends ConsumerWidget {
  const _WarehouseDashboard();
  static const p = '/warehouse';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return PageBody(
      children: [
        const SetupChecklistCard(), // Stage 11: what to do next after approval
        DashboardHeader(
          subtitle: 'Receive, store, reserve and dispatch stock safely.',
          actions: [
            QuickAction(
              'Receive shipment',
              Icons.qr_code_scanner,
              primary: true,
              () => context.go('$p/incoming'),
            ),
            QuickAction(
              'Review requests',
              Icons.assignment_outlined,
              () => context.go('$p/orders'),
            ),
            QuickAction(
              'Inventory',
              Icons.inventory_outlined,
              () => context.go('$p/inventory'),
            ),
            QuickAction(
              'Sensors',
              Icons.thermostat_outlined,
              () => context.go('$p/sensors'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'incoming': '$p/incoming',
            'available': '$p/inventory',
            'reserved': '$p/inventory',
            'requests': '$p/orders',
            'trucks': '$p/shipments',
            'sensors': '$p/sensors',
          },
        ),
        ResponsiveColumns(
          left: [
            const SummaryChartCard(),
            _SensorSnapshotCard(sensorsRoute: '$p/sensors'),
            const _ShipmentListCard(
              title: 'Incoming from manufacturers',
              scope: ShipmentScope.incoming,
              route: '$p/incoming',
              activeOnly: true,
            ),
          ],
          right: const [
            AlertsPreviewCard(alertsRoute: '$p/alerts'),
            RecentActivityCard(historyRoute: '$p/history'),
          ],
        ),
      ],
    );
  }
}

class _SensorSnapshotCard extends ConsumerWidget {
  const _SensorSnapshotCard({required this.sensorsRoute});
  final String sensorsRoute;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final sensors = ref.watch(sensorsProvider);
    return SectionCard(
      title: 'Storage conditions',
      subtitle: 'Simulated readings vs illustrative limits',
      action: TextButton(
        onPressed: () => context.go(sensorsRoute),
        child: const Text('Details'),
      ),
      child: AsyncValueView<List<SensorView>>(
        value: sensors,
        builder: (list) => Column(
          children: [
            for (final s in list.where((s) => s.reading.facilityId != null))
              Padding(
                padding: const EdgeInsets.only(bottom: Gap.sm),
                child: SensorTile(view: s),
              ),
          ],
        ),
      ),
    );
  }
}

/// Compact shipment list used by several dashboards.
class _ShipmentListCard extends ConsumerWidget {
  const _ShipmentListCard({
    required this.title,
    required this.scope,
    required this.route,
    this.activeOnly = false,
  });

  final String title;
  final ShipmentScope scope;
  final String route;
  final bool activeOnly;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final shipments = ref.watch(shipmentsProvider(scope));
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return SectionCard(
      title: title,
      action: TextButton(
        onPressed: () => context.go(route),
        child: const Text('View all'),
      ),
      child: AsyncValueView<List<ShipmentView>>(
        value: shipments,
        builder: (list) {
          final items =
              (activeOnly
                      ? list.where((s) => s.shipment.status.isActive)
                      : list)
                  .take(3)
                  .toList();
          if (items.isEmpty) {
            return const Text(
              'Nothing in progress.',
              style: TextStyle(color: AppColors.textMuted),
            );
          }
          if (refs == null) return const LoadingView();
          return Column(
            children: [
              for (final v in items)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: ShipmentTile(view: v, refs: refs),
                ),
            ],
          );
        },
      ),
    );
  }
}

// ================================================================ driver

class _DriverDashboard extends ConsumerWidget {
  const _DriverDashboard();
  static const p = '/driver';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final work = ref.watch(driverWorkProvider);
    return PageBody(
      children: [
        const SetupChecklistCard(), // Stage 11: what to do next after approval
        DashboardHeader(
          subtitle: 'Pick up, drive and deliver assigned cartons.',
          actions: [
            QuickAction(
              'Go to active journey',
              Icons.route_outlined,
              primary: true,
              () => context.go('$p/journeys'),
            ),
            QuickAction(
              'Open requests',
              Icons.campaign_outlined,
              () => context.go('$p/requests'),
            ),
            QuickAction(
              'My manifest',
              Icons.fact_check_outlined,
              () => context.go('$p/assignments'),
            ),
            QuickAction(
              'My truck',
              Icons.local_shipping_outlined,
              () => context.go('$p/truck'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'capacity': '$p/truck',
            'load': '$p/assignments',
            'open_requests': '$p/requests',
            'completed': '$p/history',
            'alerts': '$p/alerts',
          },
        ),
        ResponsiveColumns(
          left: [
            AsyncValueView<DriverWork?>(
              value: work,
              builder: (w) => w?.active == null
                  ? const SectionCard(
                      title: 'Active journey',
                      child: Text(
                        'No active journey. Accept an open request to start.',
                      ),
                    )
                  : w!.active!.journey == null
                  ? AssignmentCard(view: w.active!)
                  : JourneyPreviewCard(
                      view: w.active!,
                      showDriverControlsNote: true,
                    ),
            ),
            const SummaryChartCard(),
          ],
          right: [
            AsyncValueView<DriverWork?>(
              value: work,
              builder: (w) => w == null
                  ? const SizedBox.shrink()
                  : SectionCard(
                      title: 'Open transport requests',
                      action: TextButton(
                        onPressed: () => context.go('$p/requests'),
                        child: const Text('View'),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          for (final r in w.openRequests)
                            ListTile(
                              key: ValueKey('dash-request-${r.id}'),
                              contentPadding: EdgeInsets.zero,
                              leading: const Icon(Icons.campaign_outlined),
                              title: Text(r.id),
                              subtitle: Text(
                                '${r.remainingCartons} of ${r.totalCartons} cartons still open',
                              ),
                              trailing: const Icon(Icons.chevron_right),
                              onTap: () => context.go('$p/requests/${r.id}'),
                            ),
                          if (w.openRequests.isEmpty)
                            const Text('No open requests for you right now.'),
                          if (!w.eligibility.eligible)
                            Padding(
                              padding: const EdgeInsets.only(top: Gap.sm),
                              child: Text(
                                'Requests are hidden while: ${w.eligibility.failed.map((c) => c.label.toLowerCase()).join(', ')}.',
                                style: const TextStyle(
                                  color: AppColors.textMuted,
                                ),
                              ),
                            ),
                        ],
                      ),
                    ),
            ),
            const AlertsPreviewCard(alertsRoute: '$p/alerts'),
            const RecentActivityCard(historyRoute: '$p/history', limit: 4),
          ],
        ),
      ],
    );
  }
}

// ================================================================ distributor

class _DistributorDashboard extends ConsumerWidget {
  const _DistributorDashboard();
  static const p = '/distributor';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final incoming = ref.watch(shipmentsProvider(ShipmentScope.incoming));
    return PageBody(
      children: [
        const SetupChecklistCard(), // Stage 11: what to do next after approval
        DashboardHeader(
          subtitle: 'Buy from warehouses, receive stock and supply pharmacies.',
          actions: [
            QuickAction(
              'New purchase request',
              Icons.add_shopping_cart,
              primary: true,
              () => context.go('$p/orders/new'),
            ),
            QuickAction(
              'Pharmacy requests',
              Icons.assignment_outlined,
              () => context.go('$p/sales'),
            ),
            QuickAction(
              'Incoming',
              Icons.move_to_inbox_outlined,
              () => context.go('$p/incoming'),
            ),
            QuickAction(
              'Inventory',
              Icons.inventory_outlined,
              () => context.go('$p/inventory'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'incoming': '$p/incoming',
            'outgoing': '$p/shipments',
            'available': '$p/inventory',
            'pharmacy_requests': '$p/sales',
            'purchases': '$p/orders',
            'alerts': '$p/alerts',
          },
        ),
        ResponsiveColumns(
          left: [
            AsyncValueView<List<ShipmentView>>(
              value: incoming,
              builder: (list) {
                final active = list
                    .where((s) => s.journey?.status.isActive == true)
                    .firstOrNull;
                return active == null
                    ? const SectionCard(
                        title: 'Truck on the way',
                        child: Text('No truck is on the way to you.'),
                      )
                    : JourneyPreviewCard(view: active);
              },
            ),
            const SummaryChartCard(),
          ],
          right: const [
            _OrdersCard(
              title: 'Pharmacy requests',
              direction: OrderDirection.sales,
              route: '$p/sales',
            ),
            AlertsPreviewCard(alertsRoute: '$p/alerts'),
            RecentActivityCard(historyRoute: '$p/history', limit: 4),
          ],
        ),
      ],
    );
  }
}

class _OrdersCard extends ConsumerWidget {
  const _OrdersCard({
    required this.title,
    required this.direction,
    required this.route,
  });
  final String title;
  final OrderDirection direction;
  final String route;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final orders = ref.watch(ordersProvider(direction));
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return SectionCard(
      title: title,
      action: TextButton(
        onPressed: () => context.go(route),
        child: const Text('View all'),
      ),
      child: AsyncValueView<List<OrderView>>(
        value: orders,
        builder: (list) => list.isEmpty
            ? const Text(
                'No requests.',
                style: TextStyle(color: AppColors.textMuted),
              )
            : Column(
                children: [
                  for (final o in list.take(3))
                    Padding(
                      padding: const EdgeInsets.only(bottom: Gap.sm),
                      child: Row(
                        children: [
                          Expanded(
                            child: Text(
                              '${o.order.id} · ${formatCount(o.order.requestedUnits)} units of '
                              '${refs?.productName(o.order.items.first.productId) ?? '…'}\n'
                              '${direction == OrderDirection.sales ? o.buyer.name : o.seller.name}',
                            ),
                          ),
                          StatusChip(
                            o.order.status.label,
                            tone: toneForOrder(o.order.status),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
      ),
    );
  }
}

// ================================================================ pharmacy

class _PharmacyDashboard extends ConsumerWidget {
  const _PharmacyDashboard();
  static const p = '/pharmacy';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final stock = ref.watch(inventoryProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return PageBody(
      children: [
        const SetupChecklistCard(), // Stage 11: what to do next after approval
        DashboardHeader(
          subtitle:
              'Receive verified stock and dispense against prescriptions.',
          actions: [
            QuickAction(
              'Verify & dispense',
              Icons.medical_services_outlined,
              primary: true,
              () => context.go('$p/dispense'),
            ),
            QuickAction(
              'Place order',
              Icons.add_shopping_cart,
              () => context.go('$p/orders/new'),
            ),
            QuickAction(
              'My orders',
              Icons.shopping_cart_outlined,
              () => context.go('$p/orders'),
            ),
            QuickAction(
              'Inventory',
              Icons.inventory_outlined,
              () => context.go('$p/inventory'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'available': '$p/inventory',
            'pending_orders': '$p/orders',
            'dispensed': '$p/history',
            'near_expiry': '$p/inventory',
            'alerts': '$p/alerts',
          },
        ),
        ResponsiveColumns(
          left: [
            const SummaryChartCard(),
            SectionCard(
              title: 'Stock on hand',
              action: TextButton(
                onPressed: () => context.go('$p/inventory'),
                child: const Text('View all'),
              ),
              child: AsyncValueView<List<InventoryLine>>(
                value: stock,
                builder: (lines) => refs == null
                    ? const LoadingView()
                    : Column(
                        children: [
                          for (final l in lines)
                            Padding(
                              padding: const EdgeInsets.only(bottom: Gap.sm),
                              child: InventoryTile(line: l, refs: refs),
                            ),
                        ],
                      ),
              ),
            ),
          ],
          right: const [
            _OrdersCard(
              title: 'My orders',
              direction: OrderDirection.purchases,
              route: '$p/orders',
            ),
            AlertsPreviewCard(alertsRoute: '$p/alerts'),
            SectionCard(
              title: 'Patient privacy',
              child: Text(
                'Patient names, identifiers and medical details are never shown on the '
                'dashboard or written to the ledger. Identity checks are simulated – no '
                'biometric data exists in this prototype.',
              ),
            ),
          ],
        ),
      ],
    );
  }
}

// ================================================================ regulator

class _RegulatorDashboard extends ConsumerWidget {
  const _RegulatorDashboard();
  static const p = '/regulator';

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final states = ref.watch(stateActivityProvider);
    return PageBody(
      children: [
        DashboardHeader(
          subtitle: 'Continuous surveillance across the demo network. Fictional portal – no government connection.',
          actions: [
            QuickAction(
              'Live alerts',
              Icons.notifications_active_outlined,
              primary: true,
              () => context.go('$p/alerts'),
            ),
            QuickAction(
              'State heatmap',
              Icons.map_outlined,
              () => context.go('$p/heatmap'),
            ),
            QuickAction(
              'Trace a batch',
              Icons.qr_code_2_outlined,
              () => context.go('$p/batches'),
            ),
            QuickAction(
              'Review documents',
              Icons.rule_folder_outlined,
              () => context.go('$p/documents'),
            ),
          ],
        ),
        const SummarySection(
          kpiRoutes: {
            'organizations': '$p/organizations',
            'active_shipments': '$p/transport',
            'alerts': '$p/alerts',
            'high_alerts': '$p/alerts',
            'documents': '$p/documents',
            'compliance': '$p/compliance',
          },
        ),
        ResponsiveColumns(
          left: [
            const SummaryChartCard(color: AppColors.navy),
            const AlertsPreviewCard(alertsRoute: '$p/alerts', limit: 4),
            const _ShipmentListCard(
              title: 'Active shipments',
              scope: ShipmentScope.all,
              route: '$p/transport',
              activeOnly: true,
            ),
          ],
          right: [
            SectionCard(
              title: 'Alert activity by state',
              subtitle: 'Illustrative · all time',
              action: TextButton(
                onPressed: () => context.go('$p/heatmap'),
                child: const Text('Heatmap'),
              ),
              child: AsyncValueView<List<StateActivity>>(
                value: states,
                builder: (list) => Column(
                  children: [
                    for (final s in list)
                      InfoRow(
                        s.stateName,
                        '${plural(s.alertCount, 'alert')} · ${s.alertsPerOrganization.toStringAsFixed(1)} per org',
                      ),
                  ],
                ),
              ),
            ),
            const _IntelligenceStatusCard(),
            const RecentActivityCard(
              historyRoute: '$p/audit',
              title: 'Latest network activity',
              limit: 4,
            ),
          ],
        ),
      ],
    );
  }
}

class _IntelligenceStatusCard extends StatelessWidget {
  const _IntelligenceStatusCard();

  @override
  Widget build(BuildContext context) {
    Widget row(String label, String status, String route) => ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(label),
      subtitle: Text(status),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => context.go(route),
    );
    return SectionCard(
      title: 'Intelligence modules',
      subtitle: 'What exists – results are computed by the local server (Emulator/API mode)',
      child: Column(
        children: [
          row(
            'AI anomaly detection',
            'Three Isolation Forest models trained on synthetic data · flags are prompts for human review',
            '/regulator/anomalies',
          ),
          row(
            'Network analysis',
            'NetworkX supply-network rules (graph-rules-1.1) · operational and research views',
            '/regulator/network',
          ),
          row(
            'Compliance scores',
            'Explainable academic policy 1.1 (1.0 history kept) · never an automatic sanction',
            '/regulator/compliance',
          ),
          row(
            'Blockchain ledger',
            'Local Besu QBFT network · real transactions and integrity checks',
            '/regulator/ledger',
          ),
        ],
      ),
    );
  }
}
