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
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/workflow.dart';
import '../ledger/ledger_views.dart';

/// `/manufacturer/dispatch` – Module B. Optional `?batch=BAT-05` preselects.
class DispatchScreen extends ConsumerStatefulWidget {
  const DispatchScreen({super.key, required this.module, this.initialBatchId});

  final NavModule module;
  final String? initialBatchId;

  @override
  ConsumerState<DispatchScreen> createState() => _DispatchScreenState();
}

class _DispatchScreenState extends ConsumerState<DispatchScreen> {
  static const _steps = ['Batch & warehouse', 'Cartons', 'Review'];

  int _step = 0;
  String? _batchId;
  String? _destinationId;
  final Set<String> _selected = {};
  Object? _failure;
  String? _stepError;
  bool _busy = false;
  late String _requestId = newClientRequestId('dispatch');
  DispatchResponse? _result;

  @override
  void initState() {
    super.initState();
    _batchId = widget.initialBatchId;
  }

  DispatchCandidate? _candidate(DispatchOptions o) =>
      o.batches.where((c) => c.batch.id == _batchId).firstOrNull;

  void _chooseBatch(DispatchCandidate c) => setState(() {
    _batchId = c.batch.id;
    _selected
      ..clear()
      ..addAll(c.cartonsAtPlant.map((p) => p.id));
    _stepError = null;
  });

  void _next(DispatchOptions o) {
    setState(() {
      _failure = null;
      _stepError = null;
      if (_step == 0) {
        final c = _candidate(o);
        if (c == null) {
          _stepError = 'Choose the batch you want to send.';
        } else if (_destinationId == null) {
          _stepError = 'Choose the destination warehouse.';
        } else {
          if (_selected.isEmpty ||
              !_selected.every(
                (id) => c.cartonsAtPlant.any((p) => p.id == id),
              )) {
            _selected
              ..clear()
              ..addAll(c.cartonsAtPlant.map((p) => p.id));
          }
          _step = 1;
        }
      } else if (_step == 1) {
        if (_selected.isEmpty) {
          _stepError = 'Select at least one carton to dispatch.';
        } else {
          _step = 2;
        }
      }
    });
  }

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final res = await runOperation(
        ref,
        (repo, viewer) => repo.dispatchToWarehouse(
          viewer,
          DispatchRequest(
            clientRequestId: _requestId,
            batchId: _batchId!,
            destinationFacilityId: _destinationId!,
            packageIds: _selected.toList()..sort(),
          ),
        ),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      if (!e.outcomeUnknown) _requestId = newClientRequestId('dispatch');
      if (mounted) setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _again() => setState(() {
    _result = null;
    _step = 0;
    _batchId = null;
    _selected.clear();
    _requestId = newClientRequestId('dispatch');
  });

  @override
  Widget build(BuildContext context) {
    final options = ref.watch(dispatchOptionsProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return PageBody(
      children: [
        PageHeader(
          title: 'Dispatch to a warehouse',
          subtitle: widget.module.summary,
          badge: const DemoTag(),
        ),
        const DemoOperationNotice(
          text: 'Working demo. Manufacturer → warehouse is a simple dispatch-and-receipt leg: no driver, truck or live tracking. The warehouse confirms by scanning each carton.',
        ),
        if (_result != null)
          _Result(result: _result!, onAgain: _again)
        else
          AsyncValueView<DispatchOptions?>(
            value: options,
            builder: (o) {
              if (o == null || refs == null) return const LoadingView();
              if (o.batches.isEmpty) {
                return EmptyView(
                  icon: Icons.outbox_outlined,
                  title: 'Nothing waiting at your plant',
                  message: 'Every carton has already been dispatched. Create a new batch to dispatch more stock.',
                  action: FilledButton.icon(
                    onPressed: () => context.go('/manufacturer/batches/new'),
                    icon: const Icon(Icons.add),
                    label: const Text('Create batch'),
                  ),
                );
              }
              if (_destinationId == null && o.destinations.length == 1) {
                _destinationId = o.destinations.single.id;
              }
              final preselected = _candidate(o);
              if (_step == 0 && _selected.isEmpty && preselected != null) {
                _selected.addAll(preselected.cartonsAtPlant.map((p) => p.id));
              }
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  WorkflowSteps(steps: _steps, current: _step),
                  const SizedBox(height: Gap.lg),
                  if (_failure != null) ...[
                    FailureBox(error: _failure!),
                    const SizedBox(height: Gap.lg),
                  ],
                  if (_stepError != null) ...[
                    MessageBox(tone: Tone.warning, message: _stepError!),
                    const SizedBox(height: Gap.lg),
                  ],
                  switch (_step) {
                    0 => _chooseStep(o),
                    1 => _cartonStep(o),
                    _ => _reviewStep(o, refs),
                  },
                ],
              );
            },
          ),
      ],
    );
  }

  Widget _chooseStep(DispatchOptions o) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Which batch?',
          subtitle: 'Only batches with sealed cartons still at your plant are listed.',
          child: RadioGroup<String>(
            groupValue: _batchId,
            onChanged: (id) {
              final c = o.batches.firstWhere((x) => x.batch.id == id);
              _chooseBatch(c);
            },
            child: Column(
              children: [
                for (final c in o.batches)
                  RadioListTile<String>(
                    key: ValueKey('dispatch-batch-${c.batch.id}'),
                    contentPadding: EdgeInsets.zero,
                    value: c.batch.id,
                    title: Text(
                      '${c.batch.id} · ${c.product.name}',
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    subtitle: Text(
                      'Batch no. ${c.batch.batchNumber} · ${plural(c.cartonsAtPlant.length, 'carton')} (${formatCount(c.unitsAtPlant)} units) at your plant · expires ${formatDate(c.batch.expiresAt)}',
                    ),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: Gap.lg),
        SectionCard(
          title: 'Send to which warehouse?',
          child: DropdownButtonFormField<String>(
            key: const ValueKey('dispatch-destination'),
            initialValue: _destinationId,
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'Destination warehouse',
              helperText: 'Only warehouses linked to your company are listed.',
            ),
            items: [
              for (final f in o.destinations)
                DropdownMenuItem(
                  value: f.id,
                  child: Text('${f.name}, ${f.city}'),
                ),
            ],
            onChanged: (v) => setState(() => _destinationId = v),
          ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(onNext: () => _next(o), nextLabel: 'Next: choose cartons'),
      ],
    );
  }

  Widget _cartonStep(DispatchOptions o) {
    final c = _candidate(o)!;
    final units = c.cartonsAtPlant
        .where((p) => _selected.contains(p.id))
        .fold(0, (s, p) => s + p.remainingUnits);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Which cartons of ${c.batch.id}?',
          subtitle:
              '${_selected.length} of ${c.cartonsAtPlant.length} selected · ${formatCount(units)} units',
          action: Wrap(
            spacing: Gap.xs,
            children: [
              TextButton(
                onPressed: () => setState(
                  () => _selected.addAll(c.cartonsAtPlant.map((p) => p.id)),
                ),
                child: const Text('Select all'),
              ),
              TextButton(
                onPressed: () => setState(_selected.clear),
                child: const Text('Clear'),
              ),
            ],
          ),
          child: Column(
            children: [
              for (final p in c.cartonsAtPlant)
                CheckboxListTile(
                  key: ValueKey('dispatch-carton-${p.id}'),
                  contentPadding: EdgeInsets.zero,
                  value: _selected.contains(p.id),
                  onChanged: (v) => setState(
                    () => v == true
                        ? _selected.add(p.id)
                        : _selected.remove(p.id),
                  ),
                  title: Text('${p.id}  ·  ${p.qrId}'),
                  subtitle: Text('${formatCount(p.remainingUnits)} units'),
                ),
            ],
          ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 0),
          onNext: () => _next(o),
          nextLabel: 'Next: review',
        ),
      ],
    );
  }

  Widget _reviewStep(DispatchOptions o, ReferenceData refs) {
    final c = _candidate(o)!;
    final dest = o.destinations.firstWhere((f) => f.id == _destinationId);
    final chosen = c.cartonsAtPlant.where((p) => _selected.contains(p.id));
    final units = chosen.fold(0, (s, p) => s + p.remainingUnits);
    final from = refs.facilityName(c.cartonsAtPlant.first.custodianId);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Dispatch summary',
          subtitle:
              'Check before confirming. A carton can only be dispatched once.',
          child: SummaryList(
            rows: [
              ('Batch', '${c.batch.id} · ${c.product.name}'),
              ('From', from),
              ('To', '${dest.name}, ${dest.city}'),
              (
                'Cartons',
                '${plural(chosen.length, 'carton')} · ${formatCount(units)} units',
              ),
              ('Carton IDs', chosen.map((p) => p.id).join(', ')),
              (
                'After dispatch',
                'In transit. You remain the owner until the warehouse scans and confirms receipt.',
              ),
            ],
          ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 1),
          onNext: _submit,
          busy: _busy,
          nextLabel: 'Confirm dispatch',
          nextIcon: Icons.local_shipping_outlined,
        ),
      ],
    );
  }
}

class _Result extends StatelessWidget {
  const _Result({required this.result, required this.onAgain});
  final DispatchResponse result;
  final VoidCallback onAgain;

  @override
  Widget build(BuildContext context) {
    final s = result.shipment;
    return SuccessPanel(
      title: 'Shipment ${s.id} dispatched',
      message:
          '${plural(s.cartonCount, 'carton')} of ${result.batch.id} are on their way. The warehouse has been notified and will scan each carton to confirm receipt.',
      actions: [
        FilledButton.icon(
          onPressed: () => context.go('/manufacturer/transport'),
          icon: const Icon(Icons.local_shipping_outlined),
          label: const Text('Track shipments'),
        ),
        OutlinedButton.icon(
          onPressed: () =>
              context.go('/manufacturer/batches/${result.batch.id}'),
          icon: const Icon(Icons.inventory_2_outlined),
          label: const Text('View batch'),
        ),
        TextButton.icon(
          onPressed: onAgain,
          icon: const Icon(Icons.outbox_outlined),
          label: const Text('Dispatch more'),
        ),
      ],
      children: [
        SummaryList(
          rows: [
            ('Shipment', s.id),
            ('Status', s.status.label),
            ('Batch status', result.batch.status.label),
            ('Dispatched', formatDateTime(s.dispatchedAt!)),
            ('Cartons', s.packageIds.join(', ')),
          ],
        ),
        EvidencePanel(refId: s.id),
      ],
    );
  }
}
