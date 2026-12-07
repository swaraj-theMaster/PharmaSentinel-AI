import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../simulation/live_views.dart';
import 'module_scaffold.dart';
import '../ledger/ledger_views.dart';

/// Static snapshot of a shared truck journey. No live simulation in Stage 1.
class JourneyPreviewCard extends StatelessWidget {
  const JourneyPreviewCard({
    super.key,
    required this.view,
    this.showDriverControlsNote = false,
  });

  final ShipmentView view;
  final bool showDriverControlsNote;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final s = view.shipment;
    final j = view.journey;
    final progress = (j?.progressPct ?? 0) / 100;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.xs,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  'Journey ${j?.id ?? '—'} · ${s.id}',
                  style: theme.textTheme.titleMedium,
                ),
                StatusChip(
                  j?.status.label ?? s.status.label,
                  tone: Tone.info,
                  icon: Icons.local_shipping_outlined,
                ),
                const DemoTag(label: 'Simulated snapshot'),
              ],
            ),
            const SizedBox(height: Gap.lg),
            Row(
              children: [
                const Icon(Icons.trip_origin, size: 18, color: AppColors.navy),
                const SizedBox(width: Gap.xs),
                Expanded(
                  child: Text(
                    view.source.name,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
                const SizedBox(width: Gap.sm),
                Expanded(
                  child: Text(
                    view.destination.name,
                    textAlign: TextAlign.end,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
                const SizedBox(width: Gap.xs),
                const Icon(Icons.place, size: 18, color: AppColors.teal),
              ],
            ),
            const SizedBox(height: Gap.sm),
            Semantics(
              label: 'Journey progress ${j?.progressPct.round() ?? 0} percent',
              child: ClipRRect(
                borderRadius: BorderRadius.circular(6),
                child: LinearProgressIndicator(
                  value: progress,
                  minHeight: 12,
                  color: AppColors.teal,
                  backgroundColor: AppColors.slateBackground,
                ),
              ),
            ),
            const SizedBox(height: Gap.md),
            Wrap(
              spacing: Gap.xl,
              runSpacing: Gap.sm,
              children: [
                _Metric('Progress', '${j?.progressPct.round() ?? 0} %'),
                _Metric('Speed', '${j?.speedKph.round() ?? 0} km/h'),
                _Metric('Cartons', '${s.cartonCount}'),
                _Metric('Truck', view.truck?.registrationNo ?? '—'),
                _Metric(
                  'Route',
                  j?.routeId == null
                      ? 'Not planned yet (Stage 6)'
                      : j?.offRoute == true
                      ? 'Off route'
                      : 'On planned route',
                ),
                _Metric(
                  'Last update',
                  j == null ? '—' : formatRelative(j.updatedAt),
                ),
              ],
            ),
            if (j?.status == JourneyStatus.ready) ...[
              const SizedBox(height: Gap.md),
              MessageBox(
                key: const Key('journey-ready-note'),
                tone: Tone.info,
                title: 'Journey ready – simulated tracking initialised',
                message: showDriverControlsNote
                    ? 'The cartons were picked up. Open the driving simulator and press Play to start. '
                          'The truck drives on a fictional road network – no real GPS is ever collected.'
                    : 'The cartons were picked up. The truck has not started yet. '
                          'The truck drives on a fictional road network – no real GPS is ever collected.',
              ),
            ],
            if (j?.status == JourneyStatus.arrived) ...[
              const SizedBox(height: Gap.md),
              const MessageBox(
                key: Key('journey-arrived-note'),
                tone: Tone.success,
                title: 'Arrived',
                message: 'Truck arrived — waiting for the receiver to scan and confirm the delivery.',
              ),
            ],
            if (showDriverControlsNote && j != null) ...[
              const SizedBox(height: Gap.lg),
              FilledButton.icon(
                key: const Key('open-simulator'),
                onPressed: () => context.go('/driver/simulation/${j.id}'),
                icon: const Icon(Icons.play_circle_outline),
                label: const Text('Open driving simulator'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// A job that is allocated but not yet picked up: no journey exists yet.
class AssignmentCard extends StatelessWidget {
  const AssignmentCard({super.key, required this.view});
  final ShipmentView view;

  @override
  Widget build(BuildContext context) {
    final s = view.shipment;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.xs,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  'Assigned job ${s.id}',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                StatusChip(s.status.label, tone: toneForShipment(s.status)),
              ],
            ),
            const SizedBox(height: Gap.sm),
            Text(
              'Collect ${s.cartonCount} cartons at ${view.source.name} and deliver them to ${view.destination.name}.',
            ),
            const SizedBox(height: Gap.sm),
            const Text(
              'Waiting for pickup. Pickup scanning (Stage 5) and the live shared truck simulation (Stage 6) are not built yet, so no journey is shown.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.md),
            FilledButton.icon(
              onPressed: () => context.go('/driver/assignments'),
              icon: const Icon(Icons.fact_check_outlined),
              label: const Text('Open my manifest'),
            ),
          ],
        ),
      ),
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric(this.label, this.value);
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        label,
        style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
      ),
      Text(value, style: const TextStyle(fontWeight: FontWeight.w700)),
    ],
  );
}

void showShipmentDetails(
  BuildContext context,
  ShipmentView v,
  ReferenceData refs,
) {
  final s = v.shipment;
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    showDragHandle: true,
    constraints: const BoxConstraints(maxWidth: 720),
    builder: (context) => SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(Gap.xl, 0, Gap.xl, Gap.xl),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Shipment ${s.id}',
            style: Theme.of(context).textTheme.titleLarge,
          ),
          const SizedBox(height: Gap.sm),
          Align(
            alignment: Alignment.centerLeft,
            child: StatusChip(s.status.label, tone: toneForShipment(s.status)),
          ),
          const SizedBox(height: Gap.md),
          InfoRow('Leg', s.leg.label),
          InfoRow('From', '${v.source.name}, ${v.source.city}'),
          InfoRow('To', '${v.destination.name}, ${v.destination.city}'),
          if (s.orderId != null) InfoRow('Order', s.orderId!),
          InfoRow('Batches', v.batchIds.join(', ')),
          InfoRow(
            'Cartons',
            '${s.cartonCount} (${s.packageIds.first} … ${s.packageIds.last})',
          ),
          if (s.status == ShipmentStatus.partiallyReceived)
            InfoRow(
              'Received so far',
              '${s.receivedPackageIds.length} of ${s.cartonCount} · missing ${s.outstandingPackageIds.join(', ')}',
            ),
          if (s.status == ShipmentStatus.assigned)
            const InfoRow(
              'Pickup',
              'Driver assigned – waiting for the pickup scan',
            ),
          if (v.driver != null) InfoRow('Driver', v.driver!.displayName),
          if (v.truck != null)
            InfoRow(
              'Truck',
              '${v.truck!.registrationNo} · ${v.truck!.vehicleType}',
            ),
          if (s.dispatchedAt != null)
            InfoRow('Dispatched', formatDateTime(s.dispatchedAt!)),
          if (s.receivedAt != null)
            InfoRow('Received', formatDateTime(s.receivedAt!)),
          InfoRow('Ledger', LedgerStatus.notIntegrated.label),
          if (v.journey != null && s.status.isActive) ...[
            const SizedBox(height: Gap.lg),
            JourneyPreviewCard(view: v),
          ],
          if (s.leg == ShipmentLeg.manufacturerToWarehouse &&
              s.status.isActive) ...[
            const SizedBox(height: Gap.md),
            const Text(
              'Manufacturer → warehouse is a simple dispatch / receipt leg: no driver '
              'allocation or live journey.',
              style: TextStyle(color: AppColors.textMuted),
            ),
          ],
        ],
      ),
    ),
  );
}

/// Shipment list for any scope. [receiveStage] adds an honest "Receive"
/// action for incoming active shipments.
class ShipmentsView extends StatelessWidget {
  const ShipmentsView({
    super.key,
    required this.module,
    required this.scope,
    this.receiveStage,
    this.receiveRoute,
    this.operationalNote,
    this.emptyMessage = 'No shipments match this view yet.',
    this.liveTracking = false,
    this.liveMap = false,
  });

  /// Stage 6: show the live simulated trucks of the listed shipments.
  final bool liveTracking;

  /// Stage 6: also draw every truck on one map (regulator monitor).
  final bool liveMap;

  final NavModule module;
  final ShipmentScope scope;
  final int? receiveStage;

  /// Working receipt screen for a shipment (Stage 2), or null.
  final String? Function(ShipmentView view)? receiveRoute;
  final String? operationalNote;
  final String emptyMessage;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      operationalNote: operationalNote,
      children: [
        WithData<List<ShipmentView>>(
          provider: shipmentsProvider(scope),
          emptyTitle: 'No shipments',
          emptyMessage: emptyMessage,
          builder: (list, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (liveTracking)
                LiveJourneysCard(
                  onlyShipments: liveMap
                      ? null
                      : {for (final v in list) v.shipment.id},
                  showMap: liveMap,
                ),
              for (final v in list)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: ShipmentTile(
                    view: v,
                    refs: refs,
                    receiveStage: receiveStage,
                    receiveRoute: receiveRoute?.call(v),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class ShipmentTile extends StatelessWidget {
  const ShipmentTile({
    super.key,
    required this.view,
    required this.refs,
    this.receiveStage,
    this.receiveRoute,
  });
  final ShipmentView view;
  final ReferenceData refs;
  final int? receiveStage;
  final String? receiveRoute;

  @override
  Widget build(BuildContext context) {
    final s = view.shipment;
    final canReceive =
        receiveRoute == null && receiveStage != null && s.status.isActive;
    final receivable =
        receiveRoute != null &&
        (s.status == ShipmentStatus.inTransit ||
            s.status == ShipmentStatus.awaitingReceipt ||
            s.status == ShipmentStatus.partiallyReceived);
    return RecordTile(
      leading: LeadingIcon(
        s.status.isActive ? Icons.local_shipping_outlined : Icons.task_alt,
        color: s.status.isActive ? AppColors.teal : AppColors.success,
      ),
      title: '${s.id} · ${view.source.city} → ${view.destination.city}',
      subtitle:
          '${s.cartonCount} cartons of ${view.batchIds.join(', ')} · ${s.leg.label}',
      lines: [
        if (view.driver != null)
          'Driver ${view.driver!.displayName} · truck ${view.truck?.registrationNo ?? '—'}',
        if (s.receivedAt != null)
          'Received ${formatDateTime(s.receivedAt!)}'
        else if (s.dispatchedAt != null)
          'Dispatched ${formatRelative(s.dispatchedAt!)}',
      ],
      onTap: () => showShipmentDetails(context, view, refs),
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          StatusChip(s.status.label, tone: toneForShipment(s.status)),
          if (view.journey?.status.isActive == true)
            StatusChip(
              view.journey!.status == JourneyStatus.ready
                  ? 'Journey ready (simulated)'
                  : 'Journey ${view.journey!.progressPct.round()} %',
              tone: Tone.brand,
              icon: Icons.route_outlined,
            ),
          IconButton(
            key: ValueKey('evidence-${s.id}'),
            tooltip: 'Blockchain evidence',
            onPressed: () => showEvidenceDialog(context, s.id),
            icon: const Icon(Icons.link),
          ),
          if (receivable)
            FilledButton.icon(
              key: ValueKey('receive-${s.id}'),
              onPressed: () => context.go(receiveRoute!),
              icon: const Icon(Icons.qr_code_scanner),
              label: Text(
                s.status == ShipmentStatus.partiallyReceived
                    ? 'Receive the rest'
                    : 'Receive',
              ),
            ),
          if (canReceive)
            OutlinedButton.icon(
              onPressed: () => showFutureFeatureDialog(
                context,
                feature: 'Scanning cartons to confirm receipt',
                stage: receiveStage!,
                detail:
                    'You will scan each carton QR code (or type its ID), see '
                    'matches and mismatches, then confirm receipt or report a '
                    'discrepancy. Stock is credited once, on confirmation.',
              ),
              icon: const Icon(Icons.qr_code_scanner),
              label: const Text('Receive'),
            ),
        ],
      ),
    );
  }
}
