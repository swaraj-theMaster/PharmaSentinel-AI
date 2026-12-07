import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/qr_decoder.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/pickup_repository.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import 'camera_stub.dart'
    if (dart.library.js_interop) 'camera_web.dart'
    if (dart.library.io) 'camera_native.dart';
import '../ledger/ledger_views.dart';

/// Driver pickup: scan every carton of the job, then confirm. Every code –
/// typed, from the camera or from a picture – is checked by the server.
class PickupScreen extends ConsumerStatefulWidget {
  const PickupScreen({super.key, required this.shipmentId});
  final String shipmentId;

  @override
  ConsumerState<PickupScreen> createState() => _PickupScreenState();
}

class _PickupScreenState extends ConsumerState<PickupScreen> {
  final _code = TextEditingController();
  PickupView? _view;
  Object? _loadError;
  bool _loading = true;
  bool _busy = false;
  ScanAttempt? _last;
  String? _localProblem;
  Object? _failure;
  ConfirmPickupResult? _done;
  late String _confirmId = newClientRequestId('pickup');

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

  PickupRepository get _repo => ref.read(pickupRepositoryProvider);

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final v = await _repo.pickup(widget.shipmentId);
      setState(() {
        _view = v;
        _loadError = null;
      });
    } catch (e) {
      setState(() => _loadError = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  /// One path for every scanning method: the server decides.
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

  Future<void> _camera() async {
    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => CameraScanDialog(onCode: _submit),
    );
  }

  Future<void> _simulate() async {
    final next = _view?.manifest.where((l) => !l.scanned).firstOrNull;
    if (next == null) return;
    await _submit(next.package.qrId);
  }

  Future<void> _restart() async {
    final ok = await showConfirmDialog(
      context,
      title: 'Start scanning again?',
      message: 'The list of scanned cartons is cleared (the history of attempts is kept). Nothing leaves the warehouse.',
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
      builder: (_) => _DiscrepancyDialog(view: v, repo: _repo),
    );
    if (sent == true && mounted) {
      showMessage(
        context,
        'Problem reported. The warehouse, the receiver and the regulator were told. Nothing was released or changed.',
        success: true,
      );
      ref.read(dataRevisionProvider.notifier).bump();
      await _load();
    }
  }

  Future<void> _confirm() async {
    final v = _view!;
    final ok = await showConfirmDialog(
      context,
      title: 'Confirm pickup of ${v.totalCartons} cartons?',
      message:
          'All ${v.totalCartons} cartons (${formatCount(v.totalUnits)} units) move from ${v.source.name} onto your truck. '
          'This is recorded once and cannot be undone here.',
      confirmLabel: 'Confirm pickup',
    );
    if (!ok) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final r = await _repo.confirm(widget.shipmentId, _confirmId);
      ref.read(dataRevisionProvider.notifier).bump();
      setState(() => _done = r);
      await _load();
    } on AppFailure catch (e) {
      setState(() => _failure = e);
      if (!e.outcomeUnknown) _confirmId = newClientRequestId('pickup');
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(pickupRepositoryProvider).supported;
    return PageBody(
      children: [
        const BackLink(label: 'My assignment', path: '/driver/assignments'),
        PageHeader(
          title: 'Pickup ${widget.shipmentId}',
          subtitle: 'Scan the label of every carton, then confirm. Only the cartons on your list can be loaded.',
          badge: const DemoTag(),
        ),
        if (!supported)
          const MessageBox(
            tone: Tone.warning,
            title: 'Needs Emulator/API mode',
            message: r'Pickup scans are checked by the local server and saved in the Firestore emulator. Start the app with scripts\start-all.ps1. In Mock mode the manifest is shown under "Assignments".',
          )
        else if (_loading && _view == null)
          const LoadingView(message: 'Loading your pickup list…')
        else if (_loadError != null)
          ErrorView(error: _loadError!, onRetry: _load)
        else if (_view == null)
          const EmptyView(
            icon: Icons.search_off,
            title: 'Pickup job not found',
            message:
                'This job does not exist or is assigned to another driver.',
          )
        else
          _body(_view!),
      ],
    );
  }

  Widget _body(PickupView v) {
    final theme = Theme.of(context);
    final done = v.status == PickupStatus.pickedUp;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _summary(v),
        const SizedBox(height: Gap.lg),
        if (done)
          SuccessPanel(
            title: 'Pickup complete',
            message:
                '${v.totalCartons} cartons (${formatCount(v.totalUnits)} units) are on your truck'
                '${v.pickedUpAt != null ? ' since ${formatDateTime(v.pickedUpAt!)}' : ''}. '
                'Journey ${v.journey?.id ?? _done?.journey.id ?? ''} is ready. It is a simulated journey: '
                'driving, location and live tracking arrive with the Stage 6 simulation. No real GPS is used.',
            actions: [
              FilledButton(
                onPressed: () => context.go('/driver/journeys'),
                child: const Text('Open my journey'),
              ),
            ],
            children: [EvidencePanel(refId: widget.shipmentId)],
          )
        else ...[
          _progress(v),
          const SizedBox(height: Gap.lg),
          _scanCard(v),
        ],
        if (_failure != null) ...[
          const SizedBox(height: Gap.md),
          FailureBox(error: _failure!),
        ],
        const SizedBox(height: Gap.lg),
        ResponsiveColumns(
          left: [_cartons(v)],
          right: [
            _attempts(v),
            if (v.discrepancies.isNotEmpty) _discrepancies(v),
          ],
        ),
        if (!done) ...[
          const SizedBox(height: Gap.lg),
          if (v.confirmBlockers.isNotEmpty)
            MessageBox(
              tone: Tone.neutral,
              title: 'Before you can confirm',
              message: v.confirmBlockers.map((b) => '• $b').join('\n'),
            ),
          const SizedBox(height: Gap.md),
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            alignment: WrapAlignment.end,
            children: [
              OutlinedButton.icon(
                key: const Key('pickup-report'),
                onPressed: _busy ? null : _report,
                icon: const Icon(Icons.report_problem_outlined),
                label: const Text('Report a problem'),
              ),
              OutlinedButton.icon(
                key: const Key('pickup-restart'),
                onPressed: _busy || v.scannedCount == 0 ? null : _restart,
                icon: const Icon(Icons.restart_alt),
                label: const Text('Start again'),
              ),
              FilledButton.icon(
                key: const Key('pickup-confirm'),
                style: FilledButton.styleFrom(
                  minimumSize: const Size(220, 52),
                  textStyle: theme.textTheme.titleMedium,
                ),
                onPressed: _busy || !v.canConfirm ? null : _confirm,
                icon: const Icon(Icons.local_shipping),
                label: const Text('Confirm pickup'),
              ),
            ],
          ),
        ],
      ],
    );
  }

  Widget _summary(PickupView v) {
    final s = v.shipment;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    '${v.source.name} → ${v.destination.name}',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                StatusChip(s.status.label, tone: toneForShipment(s.status)),
              ],
            ),
            const SizedBox(height: Gap.sm),
            SummaryList(
              rows: [
                ('Shipment', s.id),
                ('Allocation', v.allocation?.id ?? '–'),
                ('Transport request', v.request?.id ?? '–'),
                if (s.orderId != null) ('Order', s.orderId!),
                ('Driver', v.driver?.displayName ?? '–'),
                (
                  'Truck',
                  v.truck == null
                      ? '–'
                      : '${v.truck!.registrationNo} · ${v.truck!.vehicleType} · ${v.truck!.capacityCartons} cartons${v.truck!.refrigerated ? ' · refrigerated' : ''}',
                ),
                ('Pick up at', '${v.source.name}, ${v.source.city}'),
                ('Deliver to', '${v.destination.name}, ${v.destination.city}'),
                (
                  'Load',
                  '${plural(v.totalCartons, 'carton')} · ${formatCount(v.totalUnits)} units',
                ),
                for (final p in v.products)
                  (
                    'Product',
                    '${p.product.name} – ${plural(p.cartons, 'carton')}, ${formatCount(p.units)} units',
                  ),
                (
                  'Storage',
                  '${v.storageRequirements.join(', ')}${v.requiresColdChain ? ' (cold chain: keep at 2–8 °C)' : ''}',
                ),
                if (v.expectedAt != null)
                  ('Expected delivery', formatDateTime(v.expectedAt!)),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _progress(PickupView v) {
    final theme = Theme.of(context);
    final share = v.totalCartons == 0 ? 0.0 : v.scannedCount / v.totalCartons;
    Widget stat(String label, int value, Color color, String key) => Column(
      children: [
        Text(
          '$value',
          key: Key(key),
          style: theme.textTheme.headlineMedium?.copyWith(
            color: color,
            fontWeight: FontWeight.w700,
          ),
        ),
        Text(label),
      ],
    );
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${v.scannedCount} of ${v.totalCartons} cartons scanned',
              style: theme.textTheme.headlineSmall,
            ),
            const SizedBox(height: Gap.sm),
            ClipRRect(
              borderRadius: BorderRadius.circular(8),
              child: LinearProgressIndicator(
                value: share,
                minHeight: 14,
                color: AppColors.success,
              ),
            ),
            const SizedBox(height: Gap.md),
            Wrap(
              alignment: WrapAlignment.spaceAround,
              spacing: Gap.xl,
              runSpacing: Gap.md,
              children: [
                stat(
                  'Matched',
                  v.scannedCount,
                  AppColors.success,
                  'count-matched',
                ),
                stat(
                  'Still to scan',
                  v.remainingCount,
                  AppColors.navy,
                  'count-remaining',
                ),
                stat(
                  'Rejected scans',
                  v.rejectedCount,
                  AppColors.danger,
                  'count-rejected',
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _scanCard(PickupView v) {
    final last = _last;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Scan a carton',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              children: [
                FilledButton.icon(
                  key: const Key('scan-camera'),
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(200, 52),
                  ),
                  onPressed: _busy || !v.canScan ? null : _camera,
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const Text('Scan with camera'),
                ),
                OutlinedButton.icon(
                  key: const Key('scan-image'),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(180, 52),
                  ),
                  onPressed: _busy || !v.canScan ? null : _fromImage,
                  icon: const Icon(Icons.image_search),
                  label: const Text('Scan from image'),
                ),
                OutlinedButton.icon(
                  key: const Key('scan-simulate'),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(180, 52),
                  ),
                  onPressed: _busy || !v.canScan || v.remainingCount == 0
                      ? null
                      : _simulate,
                  icon: const Icon(Icons.science_outlined),
                  label: const Text('Simulate scan (demo)'),
                ),
              ],
            ),
            const SizedBox(height: Gap.xs),
            const Text(
              '"Simulate scan" is a demo helper for these synthetic records: it sends the next carton code on your '
              'list to the server, which checks it like any other scan.',
              style: TextStyle(color: AppColors.textMuted, fontSize: 12),
            ),
            const SizedBox(height: Gap.md),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const Key('scan-code'),
                    controller: _code,
                    enabled: v.canScan && !_busy,
                    textCapitalization: TextCapitalization.characters,
                    decoration: const InputDecoration(
                      labelText: 'Or type the code under the QR',
                      hintText: 'e.g. QR-PKG-013',
                    ),
                    onSubmitted: _submit,
                  ),
                ),
                const SizedBox(width: Gap.sm),
                FilledButton.tonal(
                  key: const Key('scan-add'),
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(110, 52),
                  ),
                  onPressed: _busy || !v.canScan
                      ? null
                      : () => _submit(_code.text),
                  child: const Text('Check code'),
                ),
              ],
            ),
            if (_localProblem != null) ...[
              const SizedBox(height: Gap.md),
              MessageBox(
                tone: Tone.warning,
                title: 'Picture not used',
                message: _localProblem!,
              ),
            ] else if (last != null) ...[
              const SizedBox(height: Gap.md),
              MessageBox(
                key: const Key('last-scan-result'),
                tone: last.outcome.isAccepted ? Tone.success : Tone.danger,
                title: last.outcome.isAccepted
                    ? '✓ ${last.packageId} matched'
                    : '✗ ${last.outcome.label}',
                message: last.message,
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _cartons(PickupView v) {
    final pending = v.manifest.where((l) => !l.scanned).toList();
    final scanned = v.manifest.where((l) => l.scanned).toList();
    Widget line(PickupLine l, bool ok) => ListTile(
      dense: true,
      contentPadding: EdgeInsets.zero,
      leading: Icon(
        ok ? Icons.check_circle : Icons.radio_button_unchecked,
        color: ok ? AppColors.success : AppColors.textMuted,
        size: 28,
      ),
      title: Text('${l.package.id} · ${l.package.qrId}'),
      subtitle: Text(
        '${l.batch.id} · ${l.productName ?? ''} · ${formatCount(l.package.initialUnits)} units · exp ${formatDate(l.batch.expiresAt)}'
        '${l.issue != null ? '\n⚠ ${l.issue}' : ''}',
      ),
    );
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Still to scan (${pending.length})',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (pending.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: Gap.sm),
                child: Text('Nothing left to scan.'),
              ),
            for (final l in pending) line(l, false),
            const Divider(),
            Text(
              'Scanned (${scanned.length})',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            for (final l in scanned) line(l, true),
          ],
        ),
      ),
    );
  }

  Widget _attempts(PickupView v) {
    final rejected = v.attempts.where((a) => !a.outcome.isAccepted).toList();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Rejected scans (${rejected.length})',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.xs),
            if (rejected.isEmpty)
              const Text(
                'None so far.',
                style: TextStyle(color: AppColors.textMuted),
              ),
            for (final a in rejected.reversed)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.cancel, color: AppColors.danger),
                title: Text('${a.code} – ${a.outcome.label}'),
                subtitle: Text('${a.message} · ${formatDateTime(a.at)}'),
              ),
          ],
        ),
      ),
    );
  }

  Widget _discrepancies(PickupView v) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Problems reported (${v.discrepancies.length})',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          for (final d in v.discrepancies)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: const Icon(
                Icons.report_problem,
                color: AppColors.warning,
              ),
              title: Text(d.label),
              subtitle: Text(
                '${d.note}${d.packageIds.isEmpty ? '' : ' · ${d.packageIds.join(', ')}'} · ${formatDateTime(d.at)}',
              ),
            ),
        ],
      ),
    ),
  );
}

/// Live camera scanner. Repeated frames of the same code are ignored for a few
/// seconds and only one check runs at a time, so the server is not flooded.
class CameraScanDialog extends StatefulWidget {
  const CameraScanDialog({super.key, required this.onCode});
  final Future<ScanAttempt?> Function(String code) onCode;

  @override
  State<CameraScanDialog> createState() => _CameraScanDialogState();
}

class _CameraScanDialogState extends State<CameraScanDialog> {
  late final CameraSession _cam;
  String? _problem;
  String _status =
      'Starting the camera… (you may be asked to allow the camera)';
  ScanAttempt? _last;
  String? _lastCode;
  DateTime _lastAt = DateTime.fromMillisecondsSinceEpoch(0);
  bool _checking = false;

  @override
  void initState() {
    super.initState();
    _cam = CameraSession(onCode: _onCode, onProblem: _onProblem);
    unawaited(
      _cam.start().then((_) {
        if (mounted && _problem == null) {
          setState(() => _status = 'Point the camera at ONE carton label.');
        }
      }),
    );
  }

  void _onProblem(String p) {
    if (mounted) setState(() => _problem = p);
  }

  Future<void> _onCode(String code) async {
    final now = DateTime.now();
    if (_checking) return;
    if (code == _lastCode &&
        now.difference(_lastAt) < const Duration(seconds: 4)) {
      return; // the same label is still in front of the camera
    }
    _lastCode = code;
    _lastAt = now;
    setState(() {
      _checking = true;
      _status = 'Checking $code…';
    });
    final attempt = await widget.onCode(code);
    if (!mounted) return;
    setState(() {
      _checking = false;
      _last = attempt;
      _status = 'Point the camera at the next carton label.';
    });
  }

  @override
  void dispose() {
    _cam.stop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final last = _last;
    return AlertDialog(
      title: const Text('Scan with camera'),
      content: SizedBox(
        width: 360,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_problem != null)
              MessageBox(
                key: const Key('camera-problem'),
                tone: Tone.warning,
                title: 'Camera not available',
                message: _problem!,
              )
            else
              ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: SizedBox(
                  height: 260,
                  child: ColoredBox(color: Colors.black, child: _cam.view()),
                ),
              ),
            const SizedBox(height: Gap.sm),
            if (_problem == null)
              Text(_status, key: const Key('camera-status')),
            if (last != null) ...[
              const SizedBox(height: Gap.sm),
              MessageBox(
                key: const Key('camera-last-result'),
                tone: last.outcome.isAccepted ? Tone.success : Tone.danger,
                title: last.outcome.isAccepted
                    ? '✓ ${last.packageId} matched'
                    : '✗ ${last.outcome.label}',
                message: last.message,
              ),
            ],
            const SizedBox(height: Gap.sm),
            const Text(
              'The picture stays on this device: only the decoded code is sent to the server. No video is recorded '
              'and the microphone is not used.',
              style: TextStyle(color: AppColors.textMuted, fontSize: 12),
            ),
          ],
        ),
      ),
      actions: [
        FilledButton(
          key: const Key('camera-close'),
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Done'),
        ),
      ],
    );
  }
}

class _DiscrepancyDialog extends StatefulWidget {
  const _DiscrepancyDialog({required this.view, required this.repo});
  final PickupView view;
  final PickupRepository repo;

  @override
  State<_DiscrepancyDialog> createState() => _DiscrepancyDialogState();
}

class _DiscrepancyDialogState extends State<_DiscrepancyDialog> {
  DiscrepancyKind _kind = DiscrepancyKind.missing;
  final _note = TextEditingController();
  final _cartons = <String>{};
  String? _error;
  Object? _failure;
  bool _busy = false;
  final _requestId = newClientRequestId('pickup-problem');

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
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.repo.reportDiscrepancy(
        widget.view.shipment.id,
        _kind,
        _note.text.trim(),
        _cartons.toList(),
        _requestId,
      );
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Report a problem'),
    content: SizedBox(
      width: 420,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'The warehouse, the receiver and the regulator are told. Nothing is released, swapped or '
              'completed – you still need every carton before you can confirm.',
            ),
            const SizedBox(height: Gap.md),
            DropdownButtonFormField<DiscrepancyKind>(
              key: const Key('problem-kind'),
              initialValue: _kind,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'What is wrong?'),
              items: [
                for (final k in DiscrepancyKind.values)
                  DropdownMenuItem(value: k, child: Text(k.label)),
              ],
              onChanged: (k) => setState(() => _kind = k ?? _kind),
            ),
            const SizedBox(height: Gap.md),
            const Text('Which cartons? (optional)'),
            Wrap(
              spacing: Gap.xs,
              children: [
                for (final l in widget.view.manifest)
                  FilterChip(
                    label: Text(l.package.id),
                    selected: _cartons.contains(l.package.id),
                    onSelected: (on) => setState(
                      () => on
                          ? _cartons.add(l.package.id)
                          : _cartons.remove(l.package.id),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: Gap.md),
            TextField(
              key: const Key('problem-note'),
              controller: _note,
              maxLines: 3,
              maxLength: 500,
              decoration: InputDecoration(
                labelText: 'Describe the problem',
                errorText: _error,
              ),
            ),
            if (_failure != null) FailureBox(error: _failure!),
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
        child: const Text('Report problem'),
      ),
    ],
  );
}
