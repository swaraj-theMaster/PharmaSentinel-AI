import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../models/models.dart';
import '../../repositories/distribution_repository.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';
import '../ledger/ledger_views.dart';

/// Every carton in the organisation's custody (and its incoming cartons), straight from the
/// carton records – the totals above are derived from the same records.
class CartonInventoryCard extends ConsumerStatefulWidget {
  const CartonInventoryCard({super.key});

  @override
  ConsumerState<CartonInventoryCard> createState() =>
      _CartonInventoryCardState();
}

class _CartonInventoryCardState extends ConsumerState<CartonInventoryCard> {
  CartonInventory? _inv;
  Object? _error;
  String _filter = 'all';
  final _q = TextEditingController();

  @override
  void initState() {
    super.initState();
    if (ref.read(distributionRepositoryProvider).supported) _load();
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final inv = await ref
          .read(distributionRepositoryProvider)
          .cartonInventory();
      if (!mounted) return;
      setState(() {
        _inv = inv;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  bool _match(CartonItem c) {
    final q = _q.text.trim().toUpperCase();
    if (q.isNotEmpty &&
        !('${c.package.id} ${c.package.qrId} ${c.batch.id} ${c.batch.batchNumber} ${c.product?.name ?? ''}'
                .toUpperCase())
            .contains(q)) {
      return false;
    }
    return switch (_filter) {
      'available' => c.package.state == PackageState.available && !c.expired,
      'reserved' => c.package.state == PackageState.reserved || c.allocated,
      'held' => c.package.state == PackageState.held,
      'expired' => c.expired,
      'opened' => c.opened,
      'empty' => c.package.state == PackageState.dispensed,
      _ => true,
    };
  }

  @override
  Widget build(BuildContext context) {
    if (!ref.watch(distributionRepositoryProvider).supported) {
      return const SizedBox.shrink();
    }
    final inv = _inv;
    return Card(
      key: const Key('carton-inventory'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Cartons (from the carton records)',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const Text(
              'Physical receipt and availability are different: held cartons are counted but cannot be ordered or dispensed; opened cartons never travel again.',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.sm),
            TextField(
              key: const Key('carton-search'),
              controller: _q,
              decoration: const InputDecoration(
                labelText: 'Search carton, QR, batch or product',
                prefixIcon: Icon(Icons.search),
              ),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.xs,
              runSpacing: Gap.xs,
              children: [
                for (final (k, l) in const [
                  ('all', 'All'),
                  ('available', 'Available'),
                  ('reserved', 'Reserved / allocated'),
                  ('held', 'Held'),
                  ('expired', 'Expired'),
                  ('opened', 'Opened'),
                  ('empty', 'Empty'),
                ])
                  ChoiceChip(
                    label: Text(l),
                    selected: _filter == k,
                    onSelected: (_) => setState(() => _filter = k),
                  ),
              ],
            ),
            const SizedBox(height: Gap.sm),
            if (_error != null)
              ErrorView(error: _error!, onRetry: _load)
            else if (inv == null)
              const LoadingView()
            else ...[
              Text(
                'Sorted by expiry (FEFO). ${inv.cartons.where(_match).length} of ${inv.cartons.length} cartons shown.',
              ),
              for (final c in inv.cartons.where(_match)) _row(context, c),
              if (inv.incoming.isNotEmpty) ...[
                const Divider(),
                Text(
                  'Incoming (not yours until received)',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                for (final c in inv.incoming) _row(context, c, incoming: true),
              ],
            ],
          ],
        ),
      ),
    );
  }

  Widget _row(BuildContext context, CartonItem c, {bool incoming = false}) {
    final p = c.package;
    final status = incoming
        ? 'Incoming · ${c.shipmentId}'
        : c.expired
        ? 'Expired'
        : p.state == PackageState.dispensed
        ? 'Empty'
        : c.allocated && p.state == PackageState.reserved
        ? 'Allocated'
        : p.state.label;
    final tone = c.expired || p.state == PackageState.held
        ? Tone.danger
        : p.state == PackageState.available
        ? Tone.success
        : Tone.info;
    return ListTile(
      key: Key('carton-row-${p.id}'),
      dense: true,
      contentPadding: EdgeInsets.zero,
      leading: Icon(
        c.opened ? Icons.inventory_outlined : Icons.inventory_2_outlined,
        color: AppColors.navy,
      ),
      title: Text('${p.id} · ${c.product?.name ?? ''}'),
      subtitle: Text(
        'Batch ${c.batch.batchNumber} (${c.batch.id}) · ${formatCount(p.remainingUnits)} of ${formatCount(p.initialUnits)} units'
        '${c.opened ? ' · opened' : ''} · expires ${formatDate(c.batch.expiresAt)}'
        '${c.holdReason != null && p.state == PackageState.held ? ' · hold: ${c.holdReason}' : ''}',
      ),
      trailing: StatusChip(status, tone: tone),
      onTap: () => showDialog<void>(
        context: context,
        builder: (_) => TraceDialog(packageId: p.id),
      ),
    );
  }
}

/// Lifecycle of one carton – the same QR identity across both journeys and dispensing.
class TraceDialog extends ConsumerWidget {
  const TraceDialog({super.key, required this.packageId});
  final String packageId;

  @override
  Widget build(BuildContext context, WidgetRef ref) => AlertDialog(
    title: Text('Carton $packageId – lifecycle'),
    content: SizedBox(
      width: 520,
      child: FutureBuilder<Json?>(
        future: ref.read(distributionRepositoryProvider).trace(packageId),
        builder: (context, snap) {
          if (snap.hasError) return FailureBox(error: snap.error!);
          if (!snap.hasData) return const LoadingView();
          final t = snap.data!;
          final c = t['conservation'] as Json;
          return SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'QR ${(t['package'] as Json)['qrId']} · ${(t['product'] as Json)['name']} · batch ${(t['batch'] as Json)['batchNumber']}',
                ),
                const SizedBox(height: Gap.sm),
                for (final s in (t['steps'] as List).cast<Json>())
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(switch (s['kind']) {
                      'manufactured' => Icons.factory_outlined,
                      'dispensed' => Icons.medication_outlined,
                      _ => Icons.local_shipping_outlined,
                    }, color: AppColors.teal),
                    title: Text(switch (s['kind']) {
                      'manufactured' => '${s['label']}',
                      'dispensed' =>
                        'Dispensed ${s['units']} units · ${s['dispensingRef'] ?? ''}',
                      _ =>
                        '${s['shipmentId']}: ${s['from']} → ${s['to']} (${'${s['leg']}'.replaceAll('_', ' ')})',
                    }),
                    subtitle: Text(switch (s['kind']) {
                      'shipment' =>
                        '${s['journeyId'] == null ? 'Direct dispatch (no truck journey)' : 'Journey ${s['journeyId']} (${s['journeyStatus']})'} · shipment ${s['status']}'
                            '${s['receivedAt'] != null ? ' · received ${formatDateTime(parseTime(s['receivedAt']))}' : ''}',
                      'dispensed' =>
                        '${s['prescriptionId'] ?? ''} · patient ${s['patientId'] ?? s['patientRef'] ?? '–'}',
                      _ =>
                        s['at'] == null ? '' : formatDate(parseTime(s['at'])),
                    }),
                  ),
                const Divider(),
                Text(
                  'Quantity check: ${c['initialUnits']} original = ${c['remainingUnits']} left + ${c['dispensedUnits']} dispensed.',
                  key: const Key('trace-conservation'),
                ),
                const SizedBox(height: Gap.sm),
                EvidencePanel(
                  refId: packageId,
                  title: 'Blockchain evidence (same QR identity)',
                ),
              ],
            ),
          );
        },
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Close'),
      ),
    ],
  );
}

/// Cartons on the simulated quality hold. Regulator: record a demo decision; others: read-only.
class QualityHoldsView extends ConsumerStatefulWidget {
  const QualityHoldsView({super.key, this.module, this.canDecide = false});
  final NavModule? module;
  final bool canDecide;

  @override
  ConsumerState<QualityHoldsView> createState() => _QualityHoldsViewState();
}

class _QualityHoldsViewState extends ConsumerState<QualityHoldsView> {
  List<Json>? _rows;
  Object? _error;

  @override
  void initState() {
    super.initState();
    if (ref.read(distributionRepositoryProvider).supported) _load();
  }

  Future<void> _load() async {
    try {
      final r = await ref.read(distributionRepositoryProvider).qualityHolds();
      if (!mounted) return;
      setState(() {
        _rows = r;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _decide(String packageId) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => _DecisionDialog(packageId: packageId),
    );
    if (ok == true) await _load();
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(distributionRepositoryProvider).supported;
    final body = <Widget>[
      if (!supported)
        const MessageBox(
          tone: Tone.warning,
          title: 'Needs Emulator/API mode',
          message: 'Quality holds are stored on the local server.',
        )
      else if (_error != null)
        ErrorView(error: _error!, onRetry: _load)
      else if (_rows == null)
        const LoadingView()
      else if (_rows!.isEmpty)
        const EmptyView(
          title: 'No cartons on hold',
          message: 'Cartons appear here after a storage excursion or a reported damage at receipt.',
        )
      else
        for (final h in _rows!)
          Card(
            child: ListTile(
              key: Key('hold-${(h['package'] as Json)['id']}'),
              leading: const Icon(
                Icons.gpp_maybe_outlined,
                color: AppColors.danger,
              ),
              title: Text(
                '${(h['package'] as Json)['id']} · ${h['productName'] ?? ''} · ${(h['facility'] as Json?)?['name'] ?? ''}',
              ),
              subtitle: Text(
                '${(h['package'] as Json)['holdReason'] ?? 'On hold'}'
                '${(h['package'] as Json)['holdDecision'] != null ? ' · last decision: ${((h['package'] as Json)['holdDecision'] as Json)['decision']}' : ''}',
              ),
              trailing: widget.canDecide
                  ? FilledButton.tonal(
                      key: Key('decide-${(h['package'] as Json)['id']}'),
                      onPressed: () =>
                          _decide((h['package'] as Json)['id'] as String),
                      child: const Text('Decide'),
                    )
                  : const StatusChip('Held', tone: Tone.danger),
            ),
          ),
    ];
    final m = widget.module;
    if (m == null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: body,
      );
    }
    return ModulePage(
      module: m,
      operationalNote: 'Working demo: a SIMULATED quality-hold policy. Held cartons stay counted but are excluded from orders and dispensing. A demo decision needs remarks and confirmation and is recorded in the audit log. It is not a real pharmaceutical quality assessment or an official CDSCO decision.',
      children: body,
    );
  }
}

class _DecisionDialog extends ConsumerStatefulWidget {
  const _DecisionDialog({required this.packageId});
  final String packageId;

  @override
  ConsumerState<_DecisionDialog> createState() => _DecisionDialogState();
}

class _DecisionDialogState extends ConsumerState<_DecisionDialog> {
  String _decision = 'keep_hold';
  final _remarks = TextEditingController();
  bool _confirmed = false;
  String? _error;
  final _crid = newClientRequestId('hold');

  @override
  void dispose() {
    _remarks.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    try {
      await ref
          .read(distributionRepositoryProvider)
          .decideHold(widget.packageId, _decision, _remarks.text.trim(), _crid);
      if (mounted) Navigator.of(context).pop(true);
    } on AppFailure catch (e) {
      setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('Demo decision for ${widget.packageId}'),
    content: SizedBox(
      width: 420,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          RadioGroup<String>(
            groupValue: _decision,
            onChanged: (v) => setState(() => _decision = v ?? _decision),
            child: const Column(
              children: [
                RadioListTile(value: 'keep_hold', title: Text('Keep on hold')),
                RadioListTile(
                  value: 'release',
                  title: Text('Release to stock (demo)'),
                ),
              ],
            ),
          ),
          TextField(
            key: const Key('hold-remarks'),
            controller: _remarks,
            maxLines: 3,
            decoration: InputDecoration(
              labelText: 'Remarks (at least 10 characters)',
              errorText: _error,
            ),
          ),
          CheckboxListTile(
            key: const Key('hold-confirm'),
            contentPadding: EdgeInsets.zero,
            value: _confirmed,
            onChanged: (v) => setState(() => _confirmed = v ?? false),
            title: const Text(
              'I confirm this simulated decision (not an official CDSCO decision).',
            ),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(false),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('hold-save'),
        onPressed: _confirmed ? _save : null,
        child: const Text('Record decision'),
      ),
    ],
  );
}
