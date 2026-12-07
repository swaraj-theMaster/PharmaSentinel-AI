import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/demo_clock.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/charts.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../labels/qr_labels.dart';
import 'module_scaffold.dart';
import '../ledger/ledger_views.dart';

/// Manufacturer: list of own batches.
class BatchesView extends ConsumerWidget {
  const BatchesView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ModulePage(
      module: module,
      operationalNote: ref.watch(appConfigProvider).isApi
          ? 'Working demo: create a batch, then dispatch its cartons to a warehouse. Records are stored in the local Firestore emulator and shared by every signed-in session.'
          : 'Working demo: create a batch, then dispatch its cartons to a warehouse. Records stay in this browser tab until you reset the demo.',
      actions: [
        FilledButton.icon(
          key: const ValueKey('create-batch'),
          onPressed: () => context.go('/manufacturer/batches/new'),
          icon: const Icon(Icons.add),
          label: const Text('Create batch'),
        ),
        OutlinedButton.icon(
          onPressed: () => context.go('/manufacturer/dispatch'),
          icon: const Icon(Icons.outbox_outlined),
          label: const Text('Dispatch'),
        ),
      ],
      children: [
        WithData<List<Batch>>(
          provider: batchesProvider,
          emptyTitle: 'No batches yet',
          emptyMessage: 'Batches you create will appear here.',
          builder: (batches, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final b in batches)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: BatchTile(batch: b, refs: refs),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class BatchTile extends StatelessWidget {
  const BatchTile({
    super.key,
    required this.batch,
    required this.refs,
    this.onTap,
  });
  final Batch batch;
  final ReferenceData refs;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final daysLeft = batch.expiresAt.difference(DemoClock.now).inDays;
    return RecordTile(
      leading: const LeadingIcon(Icons.inventory_2_outlined),
      title: '${batch.id} · ${refs.productName(batch.productId)}',
      subtitle:
          'Batch no. ${batch.batchNumber} · ${batch.cartonCount} cartons · ${formatCount(batch.totalUnits)} units',
      lines: [
        'Made ${formatDate(batch.manufacturedAt)} · Expires ${formatDate(batch.expiresAt)}',
      ],
      onTap: onTap ?? () => context.go('/manufacturer/batches/${batch.id}'),
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        children: [
          StatusChip(batch.status.label, tone: toneForBatch(batch.status)),
          if (daysLeft < 90 && daysLeft >= 0)
            const StatusChip('Near expiry', tone: Tone.warning),
        ],
      ),
    );
  }
}

/// Manufacturer: `/manufacturer/batches/:id`.
class BatchDetailScreen extends ConsumerWidget {
  const BatchDetailScreen({super.key, required this.batchId});
  final String batchId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final trace = ref.watch(batchTraceProvider(batchId));
    return PageBody(
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () => context.go('/manufacturer/batches'),
            icon: const Icon(Icons.arrow_back),
            label: const Text('All batches'),
          ),
        ),
        AsyncValueView<BatchTrace?>(
          value: trace,
          builder: (t) => t == null
              ? const EmptyView(
                  icon: Icons.search_off,
                  title: 'Batch not found',
                  message: 'This batch does not exist or does not belong to your organisation.',
                )
              : BatchTraceBody(
                  trace: t,
                  ownOrg: ref.watch(viewerProvider)?.organizationId,
                ),
        ),
      ],
    );
  }
}

/// Shared detail for a batch (manufacturer detail + regulator trace).
class BatchTraceBody extends StatelessWidget {
  const BatchTraceBody({super.key, required this.trace, this.ownOrg});
  final BatchTrace trace;

  /// Organisation of the viewer, used to show the dispatch shortcut only to
  /// the owning manufacturer (not to the regulator).
  final String? ownOrg;

  /// Sealed cartons still at the manufacturer: held in a facility and still
  /// owned by the manufacturer (ownership passes on warehouse receipt).
  int get atPlant => trace.packages
      .where(
        (p) =>
            p.custodianType == CustodianType.facility &&
            p.ownerOrgId == trace.batch.manufacturerId &&
            p.state == PackageState.available,
      )
      .length;

  @override
  Widget build(BuildContext context) {
    final b = trace.batch;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        PageHeader(
          title: '${b.id} · ${trace.product.name}',
          subtitle: 'Batch number ${b.batchNumber}',
          badge: const DemoTag(),
        ),
        const SizedBox(height: Gap.lg),
        ResponsiveColumns(
          left: [
            SectionCard(
              title: 'Where the cartons are now',
              subtitle: 'Derived from carton custody records',
              child: HorizontalBarChart(
                unit: 'cartons',
                points: [
                  for (final e in trace.cartonsByLocation.entries)
                    ChartPoint(e.key, e.value),
                ],
              ),
            ),
            SectionCard(
              title: 'History',
              subtitle: 'Creation, dispatches and receipts',
              child: trace.events.isEmpty
                  ? const Text('No recorded events yet.')
                  : Timeline(
                      relative: false,
                      entries: [
                        for (final e in trace.events)
                          TimelineEntry(
                            title: e.action,
                            subtitle: e.actorLabel,
                            time: e.occurredAt,
                          ),
                      ],
                    ),
            ),
            SectionCard(
              title: 'Cartons (${trace.packages.length})',
              subtitle: 'Each carton has an opaque QR identifier',
              action: atPlant > 0 && trace.batch.manufacturerId == ownOrg
                  ? FilledButton.icon(
                      key: const ValueKey('batch-dispatch'),
                      onPressed: () => context.go(
                        '/manufacturer/dispatch?batch=${trace.batch.id}',
                      ),
                      icon: const Icon(Icons.outbox_outlined),
                      label: Text('Dispatch $atPlant'),
                    )
                  : null,
              child: Column(
                children: [
                  for (final p in trace.packages)
                    CartonRow(
                      id: p.id,
                      qr: p.qrId,
                      icon: Icons.qr_code_2,
                      detail:
                          '${formatCount(p.remainingUnits)}/${formatCount(p.initialUnits)} units · ${p.state.label}',
                    ),
                ],
              ),
            ),
          ],
          right: [
            SectionCard(
              title: 'Batch facts',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  InfoRow('Status', b.status.label),
                  InfoRow('Manufactured', formatDate(b.manufacturedAt)),
                  InfoRow('Expires', formatDate(b.expiresAt)),
                  InfoRow('Total units', formatCount(b.totalUnits)),
                  InfoRow('Cartons', '${b.cartonCount}'),
                  if (b.createdAt != null)
                    InfoRow('Registered', formatDateTime(b.createdAt!)),
                  InfoRow(
                    'Product form',
                    '${trace.product.form}, ${trace.product.strength}',
                  ),
                ],
              ),
            ),
            EvidencePanel(refId: b.id),
            SectionCard(
              title: 'QR codes and labels',
              subtitle: 'Real QR codes of the existing batch and carton IDs',
              child: BatchQrSection(trace: trace),
            ),
            SectionCard(
              title: 'Shipments (${trace.shipments.length})',
              child: trace.shipments.isEmpty
                  ? const Text('Not dispatched yet.')
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final s in trace.shipments)
                          Padding(
                            padding: const EdgeInsets.only(bottom: Gap.sm),
                            child: Row(
                              children: [
                                Expanded(
                                  child: Text(
                                    '${s.shipment.id} · ${s.source.city} → ${s.destination.city}',
                                  ),
                                ),
                                StatusChip(
                                  s.shipment.status.label,
                                  tone: toneForShipment(s.shipment.status),
                                ),
                              ],
                            ),
                          ),
                      ],
                    ),
            ),
          ],
        ),
      ],
    );
  }
}

/// Regulator: search a batch ID and see its trace.
class BatchTraceSearchView extends ConsumerStatefulWidget {
  const BatchTraceSearchView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<BatchTraceSearchView> createState() =>
      _BatchTraceSearchViewState();
}

class _BatchTraceSearchViewState extends ConsumerState<BatchTraceSearchView> {
  final _query = TextEditingController(text: 'BAT-04');
  String? _searched = 'BAT-04';

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  void _search() {
    final q = _query.text.trim().toUpperCase();
    setState(() => _searched = q.isEmpty ? null : q);
  }

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: widget.module,
      previewNote:
          'Trace uses fictional demo records. Ledger verification is planned for '
          '${stageLabel(8)}. Patient details are never shown here.',
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Wrap(
              spacing: Gap.md,
              runSpacing: Gap.md,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 280,
                  child: TextField(
                    controller: _query,
                    decoration: const InputDecoration(
                      labelText: 'Batch ID',
                      hintText: 'e.g. BAT-01',
                      prefixIcon: Icon(Icons.search),
                    ),
                    onSubmitted: (_) => _search(),
                  ),
                ),
                FilledButton(
                  onPressed: _search,
                  child: const Text('Trace batch'),
                ),
                for (final id in const ['BAT-01', 'BAT-02', 'BAT-03', 'BAT-04'])
                  ActionChip(
                    label: Text(id),
                    onPressed: () {
                      _query.text = id;
                      _search();
                    },
                  ),
              ],
            ),
          ),
        ),
        if (_searched != null)
          AsyncValueView<BatchTrace?>(
            value: ref.watch(batchTraceProvider(_searched!)),
            builder: (t) => t == null
                ? EmptyView(
                    icon: Icons.search_off,
                    title: 'No batch "$_searched"',
                    message: 'Check the ID and try again. Demo IDs are BAT-01 to BAT-04.',
                  )
                : BatchTraceBody(trace: t),
          ),
      ],
    );
  }
}
