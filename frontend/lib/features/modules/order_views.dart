import '../admin/admin_views.dart' show TruckEditButton;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import 'module_scaffold.dart';
import 'shipment_views.dart';

/// Purchase orders (placed by me) or sales requests (placed with me).
class OrdersView extends StatelessWidget {
  const OrdersView({
    super.key,
    required this.module,
    required this.direction,
    required this.stage,
    this.newRequestRoute,
    this.reviewRoute,
    this.operationalNote,
  });

  final NavModule module;
  final OrderDirection direction;
  final int stage;

  /// Working "new request" form (Stage 2), or null for a future-stage notice.
  final String? newRequestRoute;

  /// Working review screen for a request (Stage 2), or null.
  final String Function(OrderView order)? reviewRoute;
  final String? operationalNote;

  @override
  Widget build(BuildContext context) {
    final purchases = direction == OrderDirection.purchases;
    return ModulePage(
      module: module,
      operationalNote: operationalNote,
      actions: [
        if (purchases)
          FilledButton.icon(
            key: const ValueKey('new-purchase-request'),
            onPressed: newRequestRoute != null
                ? () => context.go(newRequestRoute!)
                : () => showFutureFeatureDialog(
                    context,
                    feature: 'Placing a purchase request',
                    stage: stage,
                    detail:
                        'You will choose a supplier, product, quantity and delivery '
                        'facility, then submit. The supplier approves and reserves stock. '
                        'No request was created.',
                  ),
            icon: const Icon(Icons.add_shopping_cart),
            label: const Text('New request'),
          ),
      ],
      children: [
        WithData<List<OrderView>>(
          provider: ordersProvider(direction),
          emptyTitle: purchases
              ? 'No purchase requests'
              : 'No incoming requests',
          emptyMessage: purchases
              ? 'Requests you place with suppliers appear here.'
              : 'Requests from your customers appear here.',
          builder: (orders, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final o in orders)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: _OrderTile(
                    view: o,
                    refs: refs,
                    purchases: purchases,
                    stage: stage,
                    reviewRoute: reviewRoute?.call(o),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _OrderTile extends StatelessWidget {
  const _OrderTile({
    required this.view,
    required this.refs,
    required this.purchases,
    required this.stage,
    this.reviewRoute,
  });

  final OrderView view;
  final ReferenceData refs;
  final bool purchases;
  final int stage;
  final String? reviewRoute;

  @override
  Widget build(BuildContext context) {
    final o = view.order;
    final item = o.items.first;
    final pending = o.status == OrderStatus.pending;
    return RecordTile(
      leading: LeadingIcon(
        purchases ? Icons.shopping_cart_outlined : Icons.assignment_outlined,
      ),
      title: '${o.id} · ${refs.productName(item.productId)}',
      subtitle: purchases
          ? 'Supplier: ${view.seller.name}'
          : 'Customer: ${view.buyer.name} (${view.buyer.city})',
      lines: [
        'Requested ${formatCount(item.requestedUnits)} units · approved ${formatCount(item.approvedUnits)} · received ${formatCount(item.receivedUnits)}',
        'Deliver to ${view.destination.name} · requested ${formatRelative(o.requestedAt)}',
        if (o.decisionNote != null) 'Note: ${o.decisionNote}',
      ],
      onTap: reviewRoute == null ? null : () => context.go(reviewRoute!),
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          StatusChip(o.status.label, tone: toneForOrder(o.status)),
          if (!purchases && pending && reviewRoute != null)
            FilledButton.icon(
              key: ValueKey('review-${o.id}'),
              onPressed: () => context.go(reviewRoute!),
              icon: const Icon(Icons.rate_review_outlined),
              label: const Text('Review'),
            )
          else if (!purchases && pending)
            OutlinedButton.icon(
              onPressed: () => showFutureFeatureDialog(
                context,
                feature: 'Reviewing a request',
                stage: stage,
                detail:
                    'You will select eligible stock in FEFO order (earliest expiry, '
                    'not held, not expired), reserve it and accept, reject, or '
                    'propose partial fulfilment. Nothing was changed.',
              ),
              icon: const Icon(Icons.rate_review_outlined),
              label: const Text('Review'),
            ),
        ],
      ),
    );
  }
}

/// Warehouse / distributor: transport requests offered to drivers, with the
/// allocations each driver received.
class TransportRequestsView extends StatelessWidget {
  const TransportRequestsView({
    super.key,
    required this.module,
    this.createdOnAcceptance = false,
  });
  final NavModule module;

  /// Warehouse (Stage 2): requests are opened automatically when an order is
  /// accepted, so there is no manual "new" button.
  final bool createdOnAcceptance;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote: createdOnAcceptance
          ? 'Working demo: a transport request opens automatically when you accept a distributor request. Drivers accept it first come, first served; each gets as many cartons as their truck holds.'
          : null,
      actions: [
        if (!createdOnAcceptance)
          FilledButton.icon(
            onPressed: () => showFutureFeatureDialog(
              context,
              feature: 'Broadcasting a transport request',
              stage: 7,
              detail:
                  'Reserved cartons for a pharmacy order will be offered to verified, '
                  'available drivers, exactly like the warehouse → distributor leg.',
            ),
            icon: const Icon(Icons.campaign_outlined),
            label: const Text('New transport request'),
          )
        else
          OutlinedButton.icon(
            onPressed: () => context.go('/warehouse/orders'),
            icon: const Icon(Icons.assignment_outlined),
            label: const Text('Review requests'),
          ),
      ],
      children: [
        WithData<List<TransportRequestView>?>(
          provider: transportBoardProvider,
          emptyTitle: 'No transport requests',
          emptyMessage: createdOnAcceptance
              ? 'Accept a distributor request to open one.'
              : 'Requests you broadcast to drivers appear here.',
          isEmpty: (l) => l == null || l.isEmpty,
          builder: (list, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final v in list!)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: TransportRequestTile(
                    request: v.request,
                    refs: refs,
                    allocations: v.allocations,
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class TransportRequestTile extends StatelessWidget {
  const TransportRequestTile({
    super.key,
    required this.request,
    required this.refs,
    this.action,
    this.onTap,
    this.allocations = const [],
  });
  final TransportRequest request;
  final ReferenceData refs;
  final Widget? action;
  final VoidCallback? onTap;
  final List<AllocationView> allocations;

  @override
  Widget build(BuildContext context) {
    final r = request;
    final allocated = r.totalCartons - r.remainingCartons;
    return RecordTile(
      leading: const LeadingIcon(Icons.campaign_outlined),
      title: '${r.id} · order ${r.orderId}',
      subtitle:
          '${refs.facilityName(r.sourceFacilityId)} → ${refs.facilityName(r.destinationFacilityId)}',
      onTap: onTap,
      lines: [
        '$allocated of ${r.totalCartons} cartons allocated · ${r.remainingCartons} remaining${r.requiresColdChain ? ' · cold chain' : ''}',
        'Created ${formatRelative(r.createdAt)}',
        for (var i = 0; i < allocations.length; i++)
          '${i + 1}. ${allocations[i].driverName} · ${allocations[i].truck.registrationNo} (${allocations[i].truck.capacityCartons}-carton truck) → ${plural(allocations[i].allocation.cartonCount, 'carton')}',
      ],
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          StatusChip(r.status.label, tone: toneForTransportRequest(r.status)),
          ?action,
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- driver

class _DriverWorkLoader extends ConsumerWidget {
  const _DriverWorkLoader({required this.builder});
  final Widget Function(DriverWork work, ReferenceData refs) builder;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return WithData<DriverWork?>(
      provider: driverWorkProvider,
      emptyTitle: 'No driver record',
      emptyMessage: 'This account is not linked to a driver.',
      builder: (w, refs) => builder(w!, refs),
    );
  }
}

/// Driver: open transport requests.
class DriverRequestsView extends StatelessWidget {
  const DriverRequestsView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote: 'Working demo: open a request and press Accept. You get min(your truck capacity, cartons still open). Requests are shown only while you are eligible and available.',
      children: [
        _DriverWorkLoader(
          builder: (work, refs) {
            final children = <Widget>[];
            if (!work.eligibility.eligible) {
              children.addAll([
                MessageBox(
                  tone: Tone.warning,
                  title: 'You are not receiving requests right now',
                  message: work.active != null
                      ? 'You already have an active job (${work.active!.shipment.id}). Each driver and truck can hold one job at a time.'
                      : 'Fix the items marked ✗ below to see open requests.',
                ),
                const SizedBox(height: Gap.md),
                EligibilityCard(report: work.eligibility),
              ]);
            } else if (work.openRequests.isEmpty) {
              children.add(
                const EmptyView(
                  title: 'No open requests',
                  message: 'New transport requests appear here (you also get a notification).',
                ),
              );
            }
            for (final r in work.openRequests) {
              final offer = work.truck.capacityCartons < r.remainingCartons
                  ? work.truck.capacityCartons
                  : r.remainingCartons;
              children.add(
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: TransportRequestTile(
                    request: r,
                    refs: refs,
                    onTap: () => context.go('/driver/requests/${r.id}'),
                    action: FilledButton.icon(
                      key: ValueKey('open-request-${r.id}'),
                      onPressed: () => context.go('/driver/requests/${r.id}'),
                      icon: const Icon(Icons.check),
                      label: Text('View & accept $offer'),
                    ),
                  ),
                ),
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: children,
            );
          },
        ),
      ],
    );
  }
}

/// Driver: assigned manifest.
class DriverAssignmentsView extends StatelessWidget {
  const DriverAssignmentsView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote: 'Working demo: the carton list below is your real allocation. Open the pickup scanner at the warehouse, scan every carton, then confirm the pickup.',
      children: [
        _DriverWorkLoader(
          builder: (work, refs) {
            final active = work.active;
            if (active == null) {
              return EmptyView(
                title: 'No active assignment',
                message: 'Accept an open request to receive a manifest.',
                action: FilledButton(
                  onPressed: () => context.go('/driver/requests'),
                  child: const Text('See open requests'),
                ),
              );
            }
            final s = active.shipment;
            final pickedUp =
                s.status != ShipmentStatus.assigned &&
                s.status != ShipmentStatus.pickupPending;
            final units = work.manifest.fold(
              0,
              (t, l) => t + l.package.remainingUnits,
            );
            return SectionCard(
              title: 'Manifest for ${s.id}',
              subtitle: '${active.source.name} → ${active.destination.name}',
              action: StatusChip(
                s.status.label,
                tone: toneForShipment(s.status),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  InfoRow('Allocation', s.allocationId ?? '—'),
                  InfoRow('Order', s.orderId ?? '—'),
                  InfoRow(
                    'Pick up at',
                    '${active.source.name}, ${active.source.city}',
                  ),
                  InfoRow(
                    'Deliver to',
                    '${active.destination.name}, ${active.destination.city}',
                  ),
                  InfoRow(
                    'Load',
                    '${plural(s.cartonCount, 'carton')} · ${formatCount(units)} units · truck ${active.truck?.registrationNo ?? '—'}',
                  ),
                  InfoRow(
                    'Pickup',
                    pickedUp
                        ? 'Picked up – all ${s.cartonCount} cartons are on your truck'
                        : s.status == ShipmentStatus.pickupPending
                        ? 'Scanning started – finish it in the pickup scanner'
                        : 'Not started – open the pickup scanner at ${active.source.name}',
                  ),
                  const SizedBox(height: Gap.sm),
                  for (final l in work.manifest)
                    CartonRow(
                      id: l.package.id,
                      qr: l.package.qrId,
                      icon: pickedUp
                          ? Icons.check_circle
                          : Icons.inventory_2_outlined,
                      iconColor: pickedUp ? AppColors.success : AppColors.navy,
                      detail:
                          '${l.batch.id} (${l.batch.batchNumber}) · ${refs.productName(l.batch.productId)} · ${formatCount(l.package.remainingUnits)} units · expires ${formatDate(l.batch.expiresAt)}',
                    ),
                  const SizedBox(height: Gap.md),
                  FilledButton.icon(
                    key: const Key('open-pickup'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(240, 52),
                    ),
                    onPressed: () => context.go('/driver/pickup/${s.id}'),
                    icon: Icon(
                      pickedUp ? Icons.fact_check : Icons.qr_code_scanner,
                    ),
                    label: Text(
                      pickedUp ? 'View pickup record' : 'Open pickup scanner',
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ],
    );
  }
}

/// Driver: active journey snapshot.
class DriverJourneyView extends StatelessWidget {
  const DriverJourneyView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote:
          'Working demo: open the driving simulator to start, pause, steer and speed up your truck. '
          'Everyone allowed to follow the shipment sees the same truck live.',
      children: [
        _DriverWorkLoader(
          builder: (work, refs) {
            final active = work.active;
            if (active == null) {
              return const EmptyView(
                title: 'No active journey',
                message: 'Your next journey appears here after pickup.',
              );
            }
            if (active.journey == null) return AssignmentCard(view: active);
            return JourneyPreviewCard(
              view: active,
              showDriverControlsNote: true,
            );
          },
        ),
      ],
    );
  }
}

/// Driver: own truck and availability switch.
class TruckView extends ConsumerWidget {
  const TruckView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ModulePage(
      module: module,
      operationalNote: 'Working demo: switch your availability on or off. Unavailable drivers do not see or receive transport requests.',
      children: [
        _DriverWorkLoader(
          builder: (work, refs) {
            final t = work.truck;
            final busy = work.active != null || t.activeShipmentId != null;
            return SectionCard(
              title: t.registrationNo,
              subtitle: t.vehicleType,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  InfoRow('Truck ID', t.id),
                  InfoRow(
                    'Capacity',
                    '${t.capacityCartons} standardized cartons',
                  ),
                  InfoRow('Refrigerated', t.refrigerated ? 'Yes' : 'No'),
                  InfoRow('Active shipment', t.activeShipmentId ?? 'None'),
                  InfoRow(
                    'Driver licence',
                    '${work.driver.demoLicenseRef} · ${work.driver.verificationStatus.label} (not verified)',
                  ),
                  const SizedBox(height: Gap.md),
                  SwitchListTile(
                    key: const ValueKey('availability-switch'),
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Available for new requests'),
                    subtitle: Text(
                      busy
                          ? 'Locked while you have an active job.'
                          : 'You can change this when you have no job.',
                    ),
                    value: work.driver.available,
                    onChanged: busy
                        ? null
                        : (v) async {
                            try {
                              await runOperation(
                                ref,
                                (repo, viewer) => repo.setDriverAvailability(
                                  viewer,
                                  SetAvailabilityRequest(available: v),
                                ),
                              );
                              if (context.mounted) {
                                showMessage(
                                  context,
                                  v
                                      ? 'You are available. Open requests will be shown to you.'
                                      : 'You are off duty. You will not receive requests.',
                                  success: true,
                                );
                              }
                            } on AppFailure catch (e) {
                              if (context.mounted) {
                                showMessage(context, e.message);
                              }
                            }
                          },
                  ),
                  // Stage 11 (Module F): edit the truck profile (blocked by the server during an active job)
                  TruckEditButton(
                    truck: {
                      'vehicleType': t.vehicleType,
                      'registrationNo': t.registrationNo,
                      'capacityCartons': t.capacityCartons,
                      'refrigerated': t.refrigerated,
                    },
                    onSaved: () => ref.invalidate(driverWorkProvider),
                  ),
                ],
              ),
            );
          },
        ),
      ],
    );
  }
}
