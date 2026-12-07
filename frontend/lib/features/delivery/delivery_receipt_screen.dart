import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/qr_decoder.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/distribution_repository.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../pickup/pickup_screen.dart' show CameraScanDialog;
import '../ledger/ledger_views.dart';

/// `/{distributor|pharmacy}/incoming/:id/receive` – Stage 7 destination receipt.
/// Scanning only builds the receipt list; custody, ownership and stock change ONCE, on
/// confirmation, on the server.
class DeliveryReceiptScreen extends ConsumerStatefulWidget {
  const DeliveryReceiptScreen({
    super.key,
    required this.shipmentId,
    required this.portal,
  });
  final String shipmentId;

  /// distributor or pharmacy (used for links).
  final String portal;

  @override
  ConsumerState<DeliveryReceiptScreen> createState() =>
      _DeliveryReceiptScreenState();
}

class _DeliveryReceiptScreenState extends ConsumerState<DeliveryReceiptScreen> {
  final _code = TextEditingController();
  DeliveryView? _view;
  Object? _loadError;
  bool _loading = true;
  bool _busy = false;
  ScanAttempt? _last;
  String? _localProblem;
  Object? _failure;
  ConfirmDeliveryResult? _done;
  String _confirmId = newClientRequestId('delivery');

  DistributionRepository get _repo => ref.read(distributionRepositoryProvider);

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final v = await _repo.delivery(widget.shipmentId);
      if (mounted) {
        setState(() {
          _view = v;
          _loadError = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _loadError = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<ScanAttempt?> _submit(String raw) async {
    final code = raw.trim();
    if (code.isEmpty || _busy) return null;
    setState(() {
      _busy = true;
      _localProblem = null;
      _failure = null;
    });
    try {
      final (attempt, view) = await _repo.scan(widget.shipmentId, code);
      setState(() {
        _last = attempt;
        _view = view;
      });
      _code.clear();
      return attempt;
    } catch (e) {
      setState(() => _failure = e);
      return null;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _fromImage() async {
    final picked = await FilePicker.pickFile(
      type: FileType.custom,
      allowedExtensions: const ['png', 'jpg', 'jpeg'],
    );
    if (picked == null) return;
    final bytes = await picked.readAsBytes();
    final decoded = decodeQrImageBytes(bytes);
    if (!decoded.ok) {
      setState(() {
        _localProblem = decoded.problem;
        _last = null;
      });
      return;
    }
    await _submit(decoded.code!);
  }

  Future<void> _camera() => showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) => CameraScanDialog(onCode: _submit),
  );

  Future<void> _simulate() async {
    final next = _view?.manifest
        .where((l) => l.status == 'expected' && l.issue == null)
        .firstOrNull;
    if (next != null) await _submit(next.package.qrId);
  }

  Future<void> _restart() async {
    final ok = await showConfirmDialog(
      context,
      title: 'Start scanning again?',
      message: 'The list of matched cartons is cleared (the history of attempts and reported problems is kept).',
      confirmLabel: 'Start again',
    );
    if (!ok) return;
    try {
      final v = await _repo.restart(widget.shipmentId);
      setState(() {
        _view = v;
        _last = null;
      });
    } catch (e) {
      setState(() => _failure = e);
    }
  }

  Future<void> _report() async {
    final v = _view;
    if (v == null) return;
    final sent = await showDialog<bool>(
      context: context,
      builder: (_) => _ProblemDialog(view: v, repo: _repo),
    );
    if (sent == true && mounted) {
      showMessage(
        context,
        'Problem reported. The sender, the driver and the regulator were told. Damaged / tampered cartons go to the quality hold on receipt.',
        success: true,
      );
      await _load();
    }
  }

  Future<void> _confirm({required bool partial}) async {
    final v = _view!;
    final scanned = v.scannedCount;
    final outstanding = v.expectedCartons - v.receivedCount;
    final ok = await showConfirmDialog(
      context,
      title: partial
          ? 'Confirm a PARTIAL receipt?'
          : 'Confirm receipt of $scanned cartons?',
      message: partial
          ? 'Only the $scanned scanned cartons become yours. The other ${outstanding - scanned} stay recorded with the driver, the truck stays assigned, and an alert is raised for the sender and the regulator. You can receive them later.'
          : 'All $scanned cartons move into your custody and ownership. The journey is completed and the truck is released. This is recorded once.',
      confirmLabel: partial ? 'Confirm partial receipt' : 'Confirm receipt',
    );
    if (!ok) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final r = await _repo.confirm(
        widget.shipmentId,
        _confirmId,
        acceptPartial: partial,
      );
      ref.read(dataRevisionProvider.notifier).bump();
      setState(() => _done = r);
      _confirmId = newClientRequestId('delivery');
      await _load();
    } on AppFailure catch (e) {
      setState(() => _failure = e);
      if (!e.outcomeUnknown) _confirmId = newClientRequestId('delivery');
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(distributionRepositoryProvider).supported;
    return PageBody(
      children: [
        BackLink(
          label: 'Incoming deliveries',
          path: '/${widget.portal}/incoming',
        ),
        PageHeader(
          title: 'Receive delivery ${widget.shipmentId}',
          subtitle:
              'Scan every carton. Stock becomes yours only when you confirm.',
          badge: const DemoTag(),
        ),
        if (!supported)
          const MessageBox(
            tone: Tone.warning,
            title: 'Needs Emulator/API mode',
            message: r'Receiving a delivery changes shared custody and stock records on the local server. Start the app with scripts\start-all.ps1.',
          )
        else if (_loading && _view == null)
          const LoadingView(message: 'Loading the delivery…')
        else if (_loadError != null && _view == null)
          ErrorView(error: _loadError!, onRetry: _load)
        else if (_view == null)
          const EmptyView(
            title: 'Delivery not found',
            message: 'This delivery does not exist or is not addressed to you.',
          )
        else
          ..._body(context, _view!),
      ],
    );
  }

  List<Widget> _body(BuildContext context, DeliveryView v) {
    final outstanding = v.expectedCartons - v.receivedCount;
    final done = _done;
    return [
      if (done != null) ...[
        SuccessPanel(
          key: const Key('delivery-done'),
          title: done.journeyCompleted
              ? 'Delivery received'
              : 'Partial receipt recorded',
          tone: done.missing.isEmpty ? Tone.success : Tone.warning,
          message: done.journeyCompleted
              ? '${done.received.length} cartons (${formatCount(done.creditedUnits)} units) are now in your custody and ownership. The journey is completed${done.truckReleased ? ' and the truck was released' : ''}.'
              : '${done.received.length} cartons received. ${done.missing.length} stay with the driver until they are received or reviewed (no loss is recorded automatically).',
          actions: [
            FilledButton(
              onPressed: () => context.go('/${widget.portal}/inventory'),
              child: const Text('Open inventory'),
            ),
            OutlinedButton(
              onPressed: () => context.go('/${widget.portal}/incoming'),
              child: const Text('Back to deliveries'),
            ),
          ],
          children: [
            EvidencePanel(refId: v.shipment.id),
            if (done.held.isNotEmpty)
              MessageBox(
                tone: Tone.warning,
                title: 'Quality hold (simulated)',
                message:
                    '${done.held.join(', ')} counted in your stock but NOT available for orders or dispensing until the demo regulator decides.',
              ),
          ],
        ),
        const SizedBox(height: Gap.lg),
      ],
      ResponsiveColumns(
        left: [
          _summary(context, v),
          const SizedBox(height: Gap.md),
          if (v.canReceive) _scanCard(context, v),
        ],
        right: [
          if (v.qualityNote != null)
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.md),
              child: MessageBox(
                key: const Key('quality-note'),
                tone: Tone.warning,
                title: 'Quality hold expected',
                message: v.qualityNote!,
              ),
            ),
          if (!v.canReceive && v.notReceivableReason != null)
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.md),
              child: MessageBox(
                key: const Key('not-receivable'),
                tone: v.shipment.status == ShipmentStatus.received
                    ? Tone.success
                    : Tone.info,
                message: v.notReceivableReason!,
              ),
            ),
          if (_failure != null)
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.md),
              child: FailureBox(error: _failure!),
            ),
          _progressCard(context, v, outstanding),
        ],
      ),
      const SizedBox(height: Gap.lg),
      _manifest(context, v),
      if (v.alerts.isNotEmpty) ...[
        const SizedBox(height: Gap.lg),
        _alerts(context, v),
      ],
      if (v.discrepancies.isNotEmpty) ...[
        const SizedBox(height: Gap.lg),
        _problems(context, v),
      ],
      if (v.journeyEvents.isNotEmpty) ...[
        const SizedBox(height: Gap.lg),
        _history(context, v),
      ],
    ];
  }

  Widget _summary(BuildContext context, DeliveryView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '${v.source.name} → ${v.destination.name}',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ),
              StatusChip(
                v.shipment.status.label,
                tone: toneForShipment(v.shipment.status),
              ),
            ],
          ),
          const SizedBox(height: Gap.sm),
          SummaryList(
            rows: [
              ('Shipment', v.shipment.id),
              ('Order', v.orderId ?? '–'),
              ('Allocation', v.allocationId ?? '–'),
              (
                'Journey',
                '${v.journey?.id ?? '–'} · ${v.journey?.status.label ?? '–'}',
              ),
              (
                'Driver / truck',
                '${v.driver?.displayName ?? '–'} · ${v.truck?.registrationNo ?? '–'}',
              ),
              (
                'Arrived',
                v.arrivedAt == null ? 'Not yet' : formatDateTime(v.arrivedAt!),
              ),
              (
                'Expected',
                '${v.expectedCartons} cartons · ${formatCount(v.expectedUnits)} units',
              ),
              ('Receipt', v.receiptStatus.replaceAll('_', ' ')),
            ],
          ),
        ],
      ),
    ),
  );

  Widget _scanCard(BuildContext context, DeliveryView v) => Card(
    key: const Key('delivery-scan'),
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('Scan cartons', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: Gap.sm),
          Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('delivery-code'),
                  controller: _code,
                  decoration: const InputDecoration(
                    labelText: 'Carton QR code or carton ID',
                  ),
                  onSubmitted: _submit,
                ),
              ),
              const SizedBox(width: Gap.sm),
              FilledButton(
                key: const Key('delivery-check'),
                onPressed: _busy ? null : () => _submit(_code.text),
                child: const Text('Check'),
              ),
            ],
          ),
          const SizedBox(height: Gap.sm),
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            children: [
              OutlinedButton.icon(
                onPressed: _busy ? null : _camera,
                icon: const Icon(Icons.photo_camera_outlined),
                label: const Text('Scan with camera'),
              ),
              OutlinedButton.icon(
                onPressed: _busy ? null : _fromImage,
                icon: const Icon(Icons.image_outlined),
                label: const Text('Scan from image'),
              ),
              OutlinedButton.icon(
                key: const Key('delivery-simulate'),
                onPressed: _busy ? null : _simulate,
                icon: const Icon(Icons.qr_code_2),
                label: const Text('Simulate scan (demo)'),
              ),
            ],
          ),
          if (_localProblem != null) ...[
            const SizedBox(height: Gap.sm),
            MessageBox(tone: Tone.warning, message: _localProblem!),
          ],
          if (_last != null) ...[
            const SizedBox(height: Gap.sm),
            MessageBox(
              key: const Key('delivery-last'),
              tone: _last!.outcome.isAccepted ? Tone.success : Tone.danger,
              title: _last!.outcome.label,
              message: _last!.message,
            ),
          ],
        ],
      ),
    ),
  );

  Widget _progressCard(BuildContext context, DeliveryView v, int outstanding) {
    final canFull = v.canReceive && v.scannedCount > 0 && v.remainingCount == 0;
    final canPartial =
        v.canReceive && v.scannedCount > 0 && v.remainingCount > 0;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Progress', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: Gap.sm),
            Text(
              'Matched ${v.scannedCount} of $outstanding · still to scan ${v.remainingCount} · rejected attempts ${v.rejectedCount}'
              '${v.receivedCount > 0 ? ' · already received ${v.receivedCount}' : ''}',
              key: const Key('delivery-progress'),
            ),
            const SizedBox(height: Gap.sm),
            LinearProgressIndicator(
              value: outstanding == 0 ? 1 : v.scannedCount / outstanding,
              minHeight: 10,
              color: AppColors.teal,
            ),
            const SizedBox(height: Gap.md),
            if (v.canReceive) ...[
              FilledButton.icon(
                key: const Key('delivery-confirm'),
                onPressed: !_busy && canFull
                    ? () => _confirm(partial: false)
                    : null,
                icon: const Icon(Icons.task_alt),
                label: const Text('Confirm receipt'),
              ),
              const SizedBox(height: Gap.xs),
              OutlinedButton(
                key: const Key('delivery-partial'),
                onPressed: !_busy && canPartial
                    ? () => _confirm(partial: true)
                    : null,
                child: const Text('Confirm partial receipt…'),
              ),
              const SizedBox(height: Gap.xs),
              Row(
                children: [
                  Expanded(
                    child: TextButton.icon(
                      key: const Key('delivery-report'),
                      onPressed: _busy ? null : _report,
                      icon: const Icon(Icons.report_problem_outlined),
                      label: const Text('Report a problem'),
                    ),
                  ),
                  Expanded(
                    child: TextButton(
                      onPressed: _busy ? null : _restart,
                      child: const Text('Start again'),
                    ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _manifest(BuildContext context, DeliveryView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Cartons on this delivery',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: Gap.sm),
          for (final l in v.manifest)
            CartonRow(
              key: Key('delivery-line-${l.package.id}'),
              id: l.package.id,
              qr: l.package.qrId,
              detail:
                  '${l.productName ?? ''} · batch ${l.batch.batchNumber} · ${formatCount(l.package.remainingUnits)} units'
                  '${l.issue != null ? ' · ${l.issue}' : ''}',
              icon: l.status == 'expected'
                  ? Icons.inventory_2_outlined
                  : Icons.check_circle,
              iconColor: l.status == 'expected'
                  ? AppColors.textMuted
                  : AppColors.success,
              trailing: StatusChip(switch (l.status) {
                'received' => 'Received',
                'scanned' => 'Matched',
                _ => 'To scan',
              }, tone: l.status == 'expected' ? Tone.neutral : Tone.success),
            ),
        ],
      ),
    ),
  );

  Widget _alerts(BuildContext context, DeliveryView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Transport alerts for this delivery',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const Text(
            'A route deviation alone does not mean the medicines are damaged. Unresolved storage excursions put the received cartons on the simulated quality hold.',
            style: TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
          for (final a in v.alerts)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: Icon(
                Icons.warning_amber,
                color: a.category == AlertCategory.storage
                    ? AppColors.danger
                    : AppColors.warning,
              ),
              title: Text('${a.category.label}: ${a.title}'),
              subtitle: Text(
                a.description,
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
              ),
              trailing: StatusChip(
                a.status.label,
                tone: toneForAlertStatus(a.status),
              ),
            ),
        ],
      ),
    ),
  );

  Widget _problems(BuildContext context, DeliveryView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Reported problems',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          for (final d in v.discrepancies)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: const Icon(
                Icons.report_problem_outlined,
                color: AppColors.warning,
              ),
              title: Text(
                '${d['label']}${(d['packageIds'] as List).isEmpty ? '' : ' – ${(d['packageIds'] as List).join(', ')}'}',
              ),
              subtitle: Text('${d['note']}'),
            ),
        ],
      ),
    ),
  );

  Widget _history(BuildContext context, DeliveryView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Journey history (simulated)',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          for (final e in v.journeyEvents.reversed.take(10))
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: const Icon(
                Icons.circle,
                size: 10,
                color: AppColors.teal,
              ),
              title: Text('${e['message']}'),
            ),
        ],
      ),
    ),
  );
}

class _ProblemDialog extends StatefulWidget {
  const _ProblemDialog({required this.view, required this.repo});
  final DeliveryView view;
  final DistributionRepository repo;

  @override
  State<_ProblemDialog> createState() => _ProblemDialogState();
}

class _ProblemDialogState extends State<_ProblemDialog> {
  String _kind = 'missing';
  final _note = TextEditingController();
  final _selected = <String>{};
  String? _error;
  bool _busy = false;
  final _crid = newClientRequestId('delivery-problem');

  static const kinds = {
    'missing': 'Missing carton(s)',
    'damaged': 'Damaged carton(s)',
    'incorrect': 'Incorrect carton(s)',
    'quantity': 'Quantity discrepancy',
    'tampering': 'Suspected tampering / quality concern',
  };

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_note.text.trim().length < 5) {
      setState(() => _error = 'Describe the problem (at least 5 characters).');
      return;
    }
    if ((_kind == 'damaged' || _kind == 'tampering') && _selected.isEmpty) {
      setState(() => _error = 'Choose the affected carton(s).');
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.repo.reportProblem(
        widget.view.shipment.id,
        _kind,
        _note.text.trim(),
        _selected.toList(),
        _crid,
      );
      if (mounted) Navigator.of(context).pop(true);
    } on AppFailure catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Report a delivery problem'),
    content: SizedBox(
      width: 420,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _kind,
              decoration: const InputDecoration(labelText: 'What is wrong?'),
              items: [
                for (final e in kinds.entries)
                  DropdownMenuItem(
                    value: e.key,
                    child: Text(e.value, overflow: TextOverflow.ellipsis),
                  ),
              ],
              onChanged: (v) => setState(() => _kind = v ?? _kind),
            ),
            const SizedBox(height: Gap.sm),
            const Text(
              'Affected cartons',
              style: TextStyle(fontWeight: FontWeight.w600),
            ),
            for (final l in widget.view.manifest.where(
              (l) => l.status != 'received',
            ))
              CheckboxListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                value: _selected.contains(l.package.id),
                title: Text(l.package.id),
                onChanged: (v) => setState(
                  () => v == true
                      ? _selected.add(l.package.id)
                      : _selected.remove(l.package.id),
                ),
              ),
            TextField(
              key: const Key('problem-note'),
              controller: _note,
              maxLines: 3,
              maxLength: 500,
              decoration: InputDecoration(
                labelText: 'Describe it',
                errorText: _error,
              ),
            ),
            const Text(
              'Reporting moves nothing. Damaged / tampered cartons are put on the simulated quality hold when they are received.',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(false),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('problem-send'),
        onPressed: _busy ? null : _send,
        child: const Text('Report'),
      ),
    ],
  );
}
