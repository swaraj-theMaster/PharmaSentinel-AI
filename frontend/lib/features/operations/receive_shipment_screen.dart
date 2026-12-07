import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../ledger/ledger_views.dart';

/// `/warehouse/incoming/:id/receive` – Module C.
class ReceiveShipmentScreen extends ConsumerStatefulWidget {
  const ReceiveShipmentScreen({super.key, required this.shipmentId});
  final String shipmentId;

  @override
  ConsumerState<ReceiveShipmentScreen> createState() =>
      _ReceiveShipmentScreenState();
}

class _ReceiveShipmentScreenState extends ConsumerState<ReceiveShipmentScreen> {
  final _code = TextEditingController();
  final _focus = FocusNode();
  ScanAttempt? _last;
  Object? _failure;
  bool _busy = false;
  late String _requestId = newClientRequestId('receipt');
  ConfirmReceiptResponse? _result;

  @override
  void dispose() {
    _code.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<void> _scan([String? code]) async {
    final value = code ?? _code.text;
    setState(() => _failure = null);
    try {
      final r = await runOperation(
        ref,
        (repo, viewer) => repo.recordScan(
          viewer,
          RecordScanRequest(shipmentId: widget.shipmentId, code: value),
        ),
      );
      if (!mounted) return;
      setState(() => _last = r.attempt);
      _code.clear();
      _focus.requestFocus();
    } on AppFailure catch (e) {
      if (mounted) setState(() => _failure = e);
    }
  }

  Future<void> _clear() async {
    final ok = await showConfirmDialog(
      context,
      title: 'Start scanning again?',
      message: 'All scans for this shipment will be cleared. Nothing has been received yet.',
      confirmLabel: 'Clear scans',
    );
    if (!ok || !mounted) return;
    await runOperation(
      ref,
      (repo, viewer) => repo.clearScans(viewer, widget.shipmentId),
    );
    if (mounted) setState(() => _last = null);
  }

  Future<void> _confirm(ReceiptView v) async {
    final missing = v.missingCount;
    final units = v.expected
        .where((l) => l.scanned)
        .fold(0, (s, l) => s + l.package.remainingUnits);
    final ok = await showConfirmDialog(
      context,
      title: missing == 0
          ? 'Confirm receipt of ${plural(v.scannedCount, 'carton')}?'
          : 'Confirm a partial receipt?',
      message: missing == 0
          ? 'Custody and ownership of these cartons pass to your warehouse and ${formatCount(units)} units are added to your inventory. This cannot be undone in the demo.'
          : 'Only ${v.scannedCount} of ${v.expected.length} cartons were scanned. The ${plural(missing, 'missing carton')} will stay recorded as in transit and an alert is sent to the manufacturer and the regulator. ${formatCount(units)} units are added to your inventory.',
      confirmLabel: missing == 0
          ? 'Confirm receipt'
          : 'Confirm partial receipt',
    );
    if (!ok || !mounted) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final res = await runOperation(
        ref,
        (repo, viewer) => repo.confirmReceipt(
          viewer,
          ConfirmReceiptRequest(
            clientRequestId: _requestId,
            shipmentId: widget.shipmentId,
            acceptPartial: missing > 0,
          ),
        ),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      if (!e.outcomeUnknown) _requestId = newClientRequestId('receipt');
      if (mounted) setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final view = ref.watch(receiptViewProvider(widget.shipmentId));
    return PageBody(
      children: [
        const BackLink(
          label: 'Incoming shipments',
          path: '/warehouse/incoming',
        ),
        PageHeader(
          title: 'Receive shipment ${widget.shipmentId}',
          subtitle: 'Scan (or type) every carton code. Stock is added to your inventory only when you confirm.',
          badge: const DemoTag(),
        ),
        const DemoOperationNotice(
          text: 'Working demo: type each carton code (or use the simulated scan). Carton codes look like QR-PKG-013 (the carton ID PKG-013 also works).',
        ),
        if (_result != null)
          _ResultPanel(result: _result!)
        else
          AsyncValueView<ReceiptView?>(
            value: view,
            builder: (v) {
              if (v == null) {
                return const EmptyView(
                  icon: Icons.search_off,
                  title: 'Shipment not found',
                  message: 'This shipment does not exist or is not addressed to your warehouse.',
                );
              }
              return _body(v);
            },
          ),
      ],
    );
  }

  Widget _body(ReceiptView v) {
    final s = v.shipment;
    final header = SectionCard(
      title: '${v.source.name} → ${v.destination.name}',
      subtitle:
          '${s.leg.label} · dispatched ${s.dispatchedAt == null ? '—' : formatRelative(s.dispatchedAt!)}',
      action: StatusChip(s.status.label, tone: toneForShipment(s.status)),
      child: v.alreadyReceived.isEmpty
          ? Text('${plural(v.expected.length, 'carton')} expected.')
          : Text(
              '${plural(v.alreadyReceived.length, 'carton')} already received earlier; ${plural(v.expected.length, 'carton')} still expected.',
            ),
    );
    if (!v.receivable) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          header,
          const SizedBox(height: Gap.lg),
          MessageBox(
            tone: Tone.info,
            title: 'Nothing to receive',
            message:
                v.notReceivableReason ?? 'This shipment cannot be received.',
          ),
          const SizedBox(height: Gap.lg),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.icon(
              onPressed: () => context.go('/warehouse/inventory'),
              icon: const Icon(Icons.inventory_outlined),
              label: const Text('View inventory'),
            ),
          ),
        ],
      );
    }
    final total = v.expected.length;
    final scanned = v.scannedCount;
    final rejected = v.session.rejected;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        header,
        const SizedBox(height: Gap.lg),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  '$scanned of $total cartons scanned',
                  key: const ValueKey('scan-progress'),
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: Gap.sm),
                Semantics(
                  label: '$scanned of $total cartons scanned',
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(6),
                    child: LinearProgressIndicator(
                      value: total == 0 ? 0 : scanned / total,
                      minHeight: 12,
                      color: AppColors.teal,
                      backgroundColor: AppColors.slateBackground,
                    ),
                  ),
                ),
                const SizedBox(height: Gap.md),
                Wrap(
                  spacing: Gap.sm,
                  runSpacing: Gap.sm,
                  children: [
                    StatusChip('Matched: $scanned', tone: Tone.success),
                    StatusChip(
                      'Missing: ${total - scanned}',
                      tone: total - scanned == 0 ? Tone.neutral : Tone.warning,
                    ),
                    StatusChip(
                      'Rejected scans: ${rejected.length}',
                      tone: rejected.isEmpty ? Tone.neutral : Tone.danger,
                    ),
                  ],
                ),
                const SizedBox(height: Gap.lg),
                Wrap(
                  spacing: Gap.md,
                  runSpacing: Gap.md,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    SizedBox(
                      width: 300,
                      child: TextField(
                        key: const ValueKey('scan-input'),
                        controller: _code,
                        focusNode: _focus,
                        autofocus: true,
                        textCapitalization: TextCapitalization.characters,
                        decoration: const InputDecoration(
                          labelText: 'Carton QR code or ID',
                          hintText: 'e.g. QR-PKG-013',
                          prefixIcon: Icon(Icons.qr_code_scanner),
                        ),
                        onSubmitted: (_) => _scan(),
                      ),
                    ),
                    FilledButton.icon(
                      key: const ValueKey('scan-add'),
                      onPressed: _scan,
                      icon: const Icon(Icons.add),
                      label: const Text('Add scan'),
                    ),
                  ],
                ),
                if (_last != null) ...[
                  const SizedBox(height: Gap.md),
                  MessageBox(
                    tone: switch (_last!.outcome) {
                      ScanOutcome.accepted => Tone.success,
                      ScanOutcome.duplicate ||
                      ScanOutcome.alreadyReceived => Tone.warning,
                      _ => Tone.danger,
                    },
                    title: '${_last!.code}: ${_last!.outcome.label}',
                    message: _last!.message,
                  ),
                ],
                if (_failure != null) ...[
                  const SizedBox(height: Gap.md),
                  FailureBox(error: _failure!),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: Gap.lg),
        ResponsiveColumns(
          left: [
            SectionCard(
              title: 'Expected cartons',
              subtitle:
                  'Demo helper: tap "Simulate scan" to scan a carton label.',
              child: Column(
                children: [
                  for (final l in v.expected)
                    CartonRow(
                      id: l.package.id,
                      qr: l.package.qrId,
                      icon: l.scanned
                          ? Icons.check_circle
                          : Icons.radio_button_unchecked,
                      iconColor: l.scanned
                          ? AppColors.success
                          : AppColors.textMuted,
                      detail:
                          '${l.batch.id} · ${formatCount(l.package.remainingUnits)} units · ${l.scanned ? 'scanned' : 'not scanned yet'}',
                      trailing: l.scanned
                          ? null
                          : TextButton(
                              key: ValueKey('simulate-${l.package.id}'),
                              onPressed: () => _scan(l.package.qrId),
                              child: const Text('Simulate scan'),
                            ),
                    ),
                ],
              ),
            ),
          ],
          right: [
            SectionCard(
              title: 'Rejected scans',
              subtitle: 'Kept for the audit trail. Rejected cartons are never received.',
              child: rejected.isEmpty
                  ? const Text('None so far.')
                  : Column(
                      children: [
                        for (final a in rejected.reversed)
                          CartonRow(
                            id: a.code,
                            icon: Icons.block,
                            iconColor: AppColors.danger,
                            detail: '${a.outcome.label} – ${a.message}',
                          ),
                      ],
                    ),
            ),
          ],
        ),
        const SizedBox(height: Gap.lg),
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          alignment: WrapAlignment.end,
          children: [
            OutlinedButton.icon(
              onPressed: v.session.attempts.isEmpty || _busy ? null : _clear,
              icon: const Icon(Icons.restart_alt),
              label: const Text('Start again'),
            ),
            FilledButton.icon(
              key: const ValueKey('confirm-receipt'),
              onPressed: scanned == 0 || _busy ? null : () => _confirm(v),
              icon: _busy
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
                    )
                  : const Icon(Icons.task_alt),
              label: Text(
                scanned < total && scanned > 0
                    ? 'Confirm partial receipt ($scanned of $total)'
                    : 'Confirm receipt',
              ),
            ),
          ],
        ),
        if (scanned == 0)
          const Padding(
            padding: EdgeInsets.only(top: Gap.sm),
            child: Text(
              'Scan at least one carton to confirm.',
              textAlign: TextAlign.end,
              style: TextStyle(color: AppColors.textMuted),
            ),
          ),
      ],
    );
  }
}

class _ResultPanel extends StatelessWidget {
  const _ResultPanel({required this.result});
  final ConfirmReceiptResponse result;

  @override
  Widget build(BuildContext context) {
    final partial = result.missingPackageIds.isNotEmpty;
    return SuccessPanel(
      tone: partial ? Tone.warning : Tone.success,
      title: partial ? 'Partially received' : 'Shipment received',
      message: partial
          ? '${plural(result.receivedPackageIds.length, 'carton')} (${formatCount(result.creditedUnits)} units) were added to your inventory. ${plural(result.missingPackageIds.length, 'carton')} are still missing and stay recorded as in transit. An alert was raised (${result.alertId}). You can scan them later from Incoming.'
          : '${plural(result.receivedPackageIds.length, 'carton')} (${formatCount(result.creditedUnits)} units) are now in your inventory. The manufacturer has been notified.',
      actions: [
        FilledButton.icon(
          onPressed: () => context.go('/warehouse/inventory'),
          icon: const Icon(Icons.inventory_outlined),
          label: const Text('View inventory'),
        ),
        OutlinedButton.icon(
          onPressed: () => context.go('/warehouse/incoming'),
          icon: const Icon(Icons.move_to_inbox_outlined),
          label: const Text('Back to incoming'),
        ),
      ],
      children: [
        EvidencePanel(refId: result.shipment.id),
        SummaryList(
          rows: [
            (
              'Shipment',
              '${result.shipment.id} · ${result.shipment.status.label}',
            ),
            ('Received now', result.receivedPackageIds.join(', ')),
            if (partial) ('Missing', result.missingPackageIds.join(', ')),
            ('Received at', formatDateTime(result.shipment.receivedAt!)),
          ],
        ),
      ],
    );
  }
}
