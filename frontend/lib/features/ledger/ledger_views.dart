import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../repositories/ledger_repository.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';

// Stage 8 – blockchain evidence widgets and the regulator's Blockchain Explorer.
// Everything shown is read from the local Hyperledger Besu network by the server.

Tone ledgerTone(String status) => switch (status) {
  'confirmed' || 'confirmed_matching' => Tone.success,
  'pending' || 'submitted' || 'retry_required' => Tone.warning,
  'blockchain_unavailable' || 'historical_incomplete' => Tone.info,
  'none' => Tone.neutral,
  _ => Tone.danger,
};

String shortHash(String h) =>
    h.length > 18 ? '${h.substring(0, 10)}…${h.substring(h.length - 6)}' : h;

/// A hash shown short, selectable, with a copy button (the full value is copied).
class CopyableHash extends StatelessWidget {
  const CopyableHash(this.hash, {super.key, this.label});
  final String hash;
  final String? label;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (label != null)
          Text('$label ', style: const TextStyle(color: AppColors.textMuted)),
        Flexible(
          child: Tooltip(
            message: hash,
            child: SelectableText(
              shortHash(hash),
              style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
            ),
          ),
        ),
        IconButton(
          tooltip: 'Copy ${label ?? 'value'}',
          visualDensity: VisualDensity.compact,
          iconSize: 16,
          icon: const Icon(Icons.copy),
          onPressed: () async {
            await Clipboard.setData(ClipboardData(text: hash));
            if (context.mounted) {
              ScaffoldMessenger.of(context)
                  .showSnackBar(const SnackBar(content: Text('Copied')));
            }
          },
        ),
      ],
    );
  }
}

/// Blockchain evidence for one batch / carton / shipment / dispensing reference (role scoped).
class EvidencePanel extends ConsumerStatefulWidget {
  const EvidencePanel({
    super.key,
    required this.refId,
    this.title = 'Blockchain evidence',
  });
  final String refId;
  final String title;

  @override
  ConsumerState<EvidencePanel> createState() => _EvidencePanelState();
}

class _EvidencePanelState extends ConsumerState<EvidencePanel> {
  EvidenceSummary? _s;
  Object? _error;
  bool _open = false;

  @override
  void initState() {
    super.initState();
    if (ref.read(ledgerRepositoryProvider).supported) _load();
  }

  Future<void> _load() async {
    try {
      final s = await ref.read(ledgerRepositoryProvider).evidence(widget.refId);
      if (mounted) {
        setState(() {
          _s = s;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(ledgerRepositoryProvider);
    final Widget body;
    if (!repo.supported) {
      body = const Text(
        'Blockchain evidence is only shown in Emulator/API mode (local server + local '
        'blockchain). Mock mode never shows blockchain data.',
        style: TextStyle(color: AppColors.textMuted),
      );
    } else if (_error != null) {
      body = FailureBox(error: _error!);
    } else if (_s == null) {
      body = const LinearProgressIndicator();
    } else {
      final s = _s!;
      final n = s.items.length;
      final confirmed = s.items.where((e) => e.confirmed).length;
      body = Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.xs,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              StatusChip(
                switch (s.overall) {
                  'confirmed' => 'Protected on the blockchain',
                  'pending' => 'Blockchain protection pending',
                  'problem' => 'Blockchain problem – review needed',
                  _ => 'No blockchain record yet',
                },
                tone: ledgerTone(s.overall),
                icon: Icons.link,
              ),
              Text(
                n == 0
                    ? 'Records from before Stage 8 are covered by a migration checkpoint once '
                          'the network has processed it.'
                    : '$confirmed of $n events confirmed',
                style: const TextStyle(color: AppColors.textMuted),
              ),
              if (n > 0)
                TextButton(
                  onPressed: () => setState(() => _open = !_open),
                  child: Text(_open ? 'Hide events' : 'Show events'),
                ),
              IconButton(
                tooltip: 'Refresh',
                onPressed: _load,
                icon: const Icon(Icons.refresh, size: 18),
              ),
            ],
          ),
          if (_open)
            for (final e in s.items) _EventLine(e: e),
        ],
      );
    }
    return Card(
      key: Key('evidence-${widget.refId}'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.link, size: 18),
                const SizedBox(width: Gap.xs),
                Expanded(
                  child: Text(
                    widget.title,
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.sm),
            body,
          ],
        ),
      ),
    );
  }
}

class _EventLine extends StatelessWidget {
  const _EventLine({required this.e});
  final LedgerEvent e;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: Gap.xs),
      child: Wrap(
        spacing: Gap.sm,
        runSpacing: 2,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(e.label, style: const TextStyle(fontWeight: FontWeight.w600)),
          StatusChip(e.statusText, tone: ledgerTone(e.status)),
          if (e.origin != 'native')
            StatusChip(e.originLabel, tone: Tone.info, icon: Icons.history),
          if (e.operationTime != null)
            Text(
              formatDateTime(e.operationTime!),
              style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
            ),
          if (e.tx?.hash != null) CopyableHash(e.tx!.hash!, label: 'Tx'),
          if (e.tx?.blockNumber != null)
            Text(
              'block ${e.tx!.blockNumber}',
              style: const TextStyle(fontSize: 12),
            ),
        ],
      ),
    );
  }
}

/// Opens the evidence of one reference in a dialog (used from lists).
Future<void> showEvidenceDialog(BuildContext context, String refId) =>
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Blockchain evidence – $refId'),
        content: SizedBox(
          width: 560,
          child: SingleChildScrollView(child: EvidencePanel(refId: refId)),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Close'),
          ),
        ],
      ),
    );

// ============================================================================ explorer (regulator)

class BlockchainExplorerView extends ConsumerStatefulWidget {
  const BlockchainExplorerView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<BlockchainExplorerView> createState() =>
      _BlockchainExplorerViewState();
}

class _BlockchainExplorerViewState
    extends ConsumerState<BlockchainExplorerView> {
  LedgerNetworkStatus? _status;
  Object? _statusError;
  final _q = TextEditingController();
  String? _type;
  String? _st;
  final List<LedgerEvent> _items = [];
  String? _next;
  Object? _listError;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    if (ref.read(ledgerRepositoryProvider).supported) {
      _loadStatus();
      _search();
    }
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _loadStatus() async {
    try {
      final s = await ref.read(ledgerRepositoryProvider).status();
      if (mounted) {
        setState(() {
          _status = s;
          _statusError = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _statusError = e);
    }
  }

  Future<void> _search({bool more = false}) async {
    setState(() => _loading = true);
    try {
      final page = await ref
          .read(ledgerRepositoryProvider)
          .events(
            q: _q.text,
            type: _type,
            status: _st,
            after: more ? _next : null,
          );
      if (!mounted) return;
      setState(() {
        if (!more) _items.clear();
        _items.addAll(page.items);
        _next = page.next;
        _listError = null;
      });
    } catch (e) {
      if (mounted) setState(() => _listError = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(ledgerRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: real data from the local Hyperledger Besu network (QBFT, 4 validators on '
          'this computer). Blockchain evidence shows that a recorded event was not changed after '
          'anchoring – it does not prove that a medicine is physically genuine.',
      actions: [
        if (repo.supported)
          IconButton(
            tooltip: 'Refresh',
            onPressed: () {
              _loadStatus();
              _search();
            },
            icon: const Icon(Icons.refresh),
          ),
      ],
      children: [
        if (!repo.supported)
          const MessageBox(
            tone: Tone.info,
            title: 'Needs the local server and blockchain',
            message:
                'The Blockchain Explorer shows real transactions from the local Besu network. Start '
                r'the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never shows '
                'invented blockchain data.',
          )
        else ...[
          _NetworkCard(status: _status, error: _statusError),
          _VerifyCard(onDone: _loadStatus),
          _searchCard(context),
        ],
      ],
    );
  }

  Widget _searchCard(BuildContext context) {
    final term = _q.text.trim().toUpperCase();
    final isCarton = term.startsWith('PKG-') || term.startsWith('QR-PKG-');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Lifecycle events',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 300,
                  child: TextField(
                    key: const Key('ledger-search'),
                    controller: _q,
                    decoration: const InputDecoration(
                      labelText: 'Transaction hash, batch, carton or shipment',
                      hintText: 'e.g. BAT-11, PKG-066, QR-PKG-066, SHP-19, 0x…',
                      prefixIcon: Icon(Icons.search),
                    ),
                    onSubmitted: (_) => _search(),
                  ),
                ),
                SizedBox(
                  width: 230,
                  child: DropdownButtonFormField<String?>(
                    isExpanded: true,
                    initialValue: _type,
                    decoration: const InputDecoration(labelText: 'Event type'),
                    items: [
                      const DropdownMenuItem(
                        value: null,
                        child: Text('All types'),
                      ),
                      for (final t in ledgerEventTypes)
                        DropdownMenuItem(value: t, child: Text(t)),
                    ],
                    onChanged: (v) => setState(() => _type = v),
                  ),
                ),
                SizedBox(
                  width: 200,
                  child: DropdownButtonFormField<String?>(
                    isExpanded: true,
                    initialValue: _st,
                    decoration: const InputDecoration(
                      labelText: 'Blockchain status',
                    ),
                    items: [
                      const DropdownMenuItem(
                        value: null,
                        child: Text('All statuses'),
                      ),
                      for (final s in ledgerStatusText.keys)
                        DropdownMenuItem(value: s, child: Text(s)),
                    ],
                    onChanged: (v) => setState(() => _st = v),
                  ),
                ),
                FilledButton.icon(
                  key: const Key('ledger-search-button'),
                  onPressed: _loading ? null : () => _search(),
                  icon: const Icon(Icons.search),
                  label: const Text('Search'),
                ),
                if (isCarton)
                  OutlinedButton.icon(
                    onPressed: () => showDialog<void>(
                      context: context,
                      builder: (_) => _TimelineDialog(refId: term),
                    ),
                    icon: const Icon(Icons.timeline),
                    label: const Text('Lifecycle timeline'),
                  ),
              ],
            ),
            const SizedBox(height: Gap.md),
            if (_listError != null) FailureBox(error: _listError!),
            if (_items.isEmpty && !_loading && _listError == null)
              const Text(
                'No events match.',
                style: TextStyle(color: AppColors.textMuted),
              ),
            for (final e in _items)
              ListTile(
                key: Key('ledger-event-${e.id}'),
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  ledgerTone(e.status).icon,
                  color: ledgerTone(e.status).color,
                ),
                title: Text('${e.label} · ${e.entityId}'),
                subtitle: Wrap(
                  spacing: Gap.sm,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(e.statusText),
                    if (e.sequence != null) Text('#${e.sequence}'),
                    if (e.origin != 'native') Text('· ${e.originLabel}'),
                    if (e.tx?.blockNumber != null)
                      Text('· block ${e.tx!.blockNumber}'),
                  ],
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => showDialog<void>(
                  context: context,
                  builder: (_) => _EventDialog(id: e.id),
                ),
              ),
            if (_next != null)
              Center(
                child: TextButton(
                  onPressed: _loading ? null : () => _search(more: true),
                  child: const Text('Load more'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _NetworkCard extends StatelessWidget {
  const _NetworkCard({required this.status, required this.error});
  final LedgerNetworkStatus? status;
  final Object? error;

  @override
  Widget build(BuildContext context) {
    final s = status;
    return Card(
      key: const Key('ledger-network'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Network status',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.sm),
            if (error != null) FailureBox(error: error!),
            if (s == null && error == null) const LinearProgressIndicator(),
            if (s != null) ...[
              StatusChip(
                !s.available
                    ? 'Blockchain unavailable – evidence stays pending'
                    : s.identityOk
                    ? 'Connected – chain and contract verified'
                    : 'Wrong chain or contract – nothing is submitted',
                tone: !s.available
                    ? Tone.warning
                    : s.identityOk
                    ? Tone.success
                    : Tone.danger,
              ),
              if (s.problem != null)
                Padding(
                  padding: const EdgeInsets.only(top: Gap.xs),
                  child: Text(
                    s.problem!,
                    style: const TextStyle(color: AppColors.textMuted),
                  ),
                ),
              const SizedBox(height: Gap.sm),
              Wrap(
                spacing: Gap.xl,
                runSpacing: Gap.sm,
                children: [
                  _kv('Network', s.network),
                  _kv('Consensus', s.consensus),
                  _kv('Chain ID', '${s.chainId ?? s.expectedChainId ?? '–'}'),
                  _kv('Latest block', '${s.latestBlock ?? '–'}'),
                  _kv(
                    'Validators',
                    s.validators.isEmpty ? '–' : '${s.validators.length}',
                  ),
                  _kv('Peers (node 1)', '${s.peerCount ?? '–'}'),
                  _kv(
                    'Gas price (node)',
                    s.gasPriceWei == null ? '–' : '${s.gasPriceWei} wei',
                  ),
                  _kv('Events on chain', '${s.onChainEvents ?? '–'}'),
                ],
              ),
              if (s.contractAddress != null)
                CopyableHash(s.contractAddress!, label: 'Contract'),
              if (s.counts != null) ...[
                const SizedBox(height: Gap.sm),
                Wrap(
                  spacing: Gap.sm,
                  runSpacing: Gap.xs,
                  children: [
                    StatusChip(
                      '${s.count('confirmed')} confirmed',
                      tone: Tone.success,
                    ),
                    StatusChip(
                      '${s.count('pending') + s.count('submitted')} pending',
                      tone: Tone.warning,
                    ),
                    StatusChip(
                      '${s.count('retry_required')} retry',
                      tone: Tone.warning,
                    ),
                    StatusChip(
                      '${s.count('failed')} failed',
                      tone: s.count('failed') > 0 ? Tone.danger : Tone.neutral,
                    ),
                    StatusChip(
                      '${s.count('integrity_mismatch') + s.count('integrityDiscrepancies')} integrity discrepancies',
                      tone:
                          (s.count('integrity_mismatch') +
                                  s.count('integrityDiscrepancies')) >
                              0
                          ? Tone.danger
                          : Tone.neutral,
                    ),
                  ],
                ),
              ],
              if (s.validators.isNotEmpty)
                ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  title: const Text('Validator addresses (QBFT)'),
                  children: [
                    for (final v in s.validators)
                      Align(
                        alignment: Alignment.centerLeft,
                        child: CopyableHash(v),
                      ),
                    const Text(
                      'All four validators run on this one computer: this demonstrates QBFT '
                      'consensus mechanics, not independently controlled organisations.',
                      style: TextStyle(color: AppColors.textMuted),
                    ),
                  ],
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _kv(String k, String v) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(k, style: const TextStyle(color: AppColors.textMuted, fontSize: 12)),
      Text(v, style: const TextStyle(fontWeight: FontWeight.w600)),
    ],
  );
}

class _VerifyCard extends ConsumerStatefulWidget {
  const _VerifyCard({required this.onDone});
  final VoidCallback onDone;
  @override
  ConsumerState<_VerifyCard> createState() => _VerifyCardState();
}

class _VerifyCardState extends ConsumerState<_VerifyCard> {
  String _scope = 'carton';
  final _id = TextEditingController();
  VerifyReport? _report;
  Object? _error;
  bool _busy = false;

  @override
  void dispose() {
    _id.dispose();
    super.dispose();
  }

  Future<void> _run() async {
    setState(() => _busy = true);
    try {
      final r = await ref
          .read(ledgerRepositoryProvider)
          .verify(_scope, _scope == 'all' ? null : _id.text.trim());
      if (mounted) {
        setState(() {
          _report = r;
          _error = null;
        });
      }
      widget.onDone();
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _report;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Verify integrity',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const Text(
              'Recomputes every evidence hash, compares it with the contract and rebuilds the '
              'expected carton state (owner, custody, units, holds) to compare with the database. '
              'Nothing is changed; discrepancies raise one alert each.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 160,
                  child: DropdownButtonFormField<String>(
                    isExpanded: true,
                    initialValue: _scope,
                    decoration: const InputDecoration(labelText: 'Scope'),
                    items: const [
                      DropdownMenuItem(value: 'carton', child: Text('Carton')),
                      DropdownMenuItem(value: 'batch', child: Text('Batch')),
                      DropdownMenuItem(
                        value: 'shipment',
                        child: Text('Shipment'),
                      ),
                      DropdownMenuItem(value: 'all', child: Text('Everything')),
                    ],
                    onChanged: (v) => setState(() => _scope = v ?? 'carton'),
                  ),
                ),
                if (_scope != 'all')
                  SizedBox(
                    width: 220,
                    child: TextField(
                      key: const Key('verify-id'),
                      controller: _id,
                      decoration: const InputDecoration(
                        labelText: 'ID',
                        hintText: 'PKG-066 / BAT-11 / SHP-19',
                      ),
                      onSubmitted: (_) => _run(),
                    ),
                  ),
                FilledButton.icon(
                  key: const Key('verify-button'),
                  onPressed: _busy ? null : _run,
                  icon: _busy
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.verified_outlined),
                  label: const Text('Verify integrity'),
                ),
              ],
            ),
            if (_error != null) ...[
              const SizedBox(height: Gap.sm),
              FailureBox(error: _error!),
            ],
            if (r != null) ...[
              const SizedBox(height: Gap.md),
              _ReportView(report: r),
            ],
          ],
        ),
      ),
    );
  }
}

class _ReportView extends StatelessWidget {
  const _ReportView({required this.report});
  final VerifyReport report;

  @override
  Widget build(BuildContext context) {
    final r = report;
    return Column(
      key: const Key('verify-report'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        StatusChip(
          verifyLabels[r.status] ?? r.label,
          tone: ledgerTone(r.status),
        ),
        const SizedBox(height: Gap.xs),
        Text(
          '${r.cartonCount} carton(s), ${r.eventCount} evidence event(s) checked in '
          '${r.durationMs} ms${r.alertIds.isEmpty ? '' : ' · alert(s) raised: ${r.alertIds.join(', ')}'}',
        ),
        for (final c in r.cartons)
          if (c['status'] != 'confirmed_matching' || r.cartons.length <= 3) ...[
            const Divider(),
            Wrap(
              spacing: Gap.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  '${c['packageId']}',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                StatusChip(
                  verifyLabels[c['status']] ?? '${c['status']}',
                  tone: ledgerTone('${c['status']}'),
                ),
                if (c['conservation'] != null)
                  Text(
                    'original ${c['conservation']['original']} = remaining '
                    '${c['conservation']['remaining']} + dispensed ${c['conservation']['dispensed']}'
                    '${c['conservation']['holds'] == true ? ' ✓' : ' ✗'}',
                  ),
              ],
            ),
            for (final p in (c['problems'] as List? ?? const []))
              Text('• $p', style: const TextStyle(color: AppColors.danger)),
            if ((c['comparison'] as List? ?? const []).isNotEmpty)
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: DataTable(
                  headingRowHeight: 32,
                  dataRowMinHeight: 28,
                  dataRowMaxHeight: 32,
                  columns: const [
                    DataColumn(label: Text('Field')),
                    DataColumn(label: Text('Blockchain evidence')),
                    DataColumn(label: Text('Database')),
                    DataColumn(label: Text('')),
                  ],
                  rows: [
                    for (final x in (c['comparison'] as List).cast<Json>())
                      DataRow(
                        cells: [
                          DataCell(Text('${x['label']}')),
                          DataCell(Text('${x['expected']}')),
                          DataCell(Text('${x['recorded']}')),
                          DataCell(
                            Icon(
                              x['matches'] == true ? Icons.check : Icons.close,
                              size: 16,
                              color: x['matches'] == true
                                  ? AppColors.success
                                  : AppColors.danger,
                            ),
                          ),
                        ],
                      ),
                  ],
                ),
              ),
          ],
        if (r.note != null)
          Padding(
            padding: const EdgeInsets.only(top: Gap.sm),
            child: Text(
              r.note!,
              style: const TextStyle(color: AppColors.textMuted),
            ),
          ),
      ],
    );
  }
}

class _EventDialog extends ConsumerWidget {
  const _EventDialog({required this.id});
  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AlertDialog(
      title: const Text('Ledger event'),
      content: SizedBox(
        width: 640,
        child: FutureBuilder<LedgerEventDetail>(
          future: ref.read(ledgerRepositoryProvider).event(id),
          builder: (context, snap) {
            if (snap.hasError) return FailureBox(error: snap.error!);
            if (!snap.hasData) return const LinearProgressIndicator();
            final d = snap.data!;
            final e = d.event;
            return SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${e.label} · ${e.entityId}',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: Gap.xs),
                  Wrap(
                    spacing: Gap.sm,
                    children: [
                      StatusChip(e.statusText, tone: ledgerTone(e.status)),
                      StatusChip(
                        verifyLabels[d.checkStatus] ?? d.checkStatus,
                        tone: ledgerTone(d.checkStatus),
                      ),
                      StatusChip(e.originLabel, tone: Tone.info),
                    ],
                  ),
                  for (final p in d.problems)
                    Text(
                      '• $p',
                      style: const TextStyle(color: AppColors.danger),
                    ),
                  const SizedBox(height: Gap.sm),
                  CopyableHash(e.id, label: 'Event ID'),
                  CopyableHash(e.payloadHash, label: 'Payload hash'),
                  if (d.recomputedHash != null)
                    CopyableHash(d.recomputedHash!, label: 'Recomputed'),
                  if (d.onChain != null)
                    CopyableHash(
                      '${d.onChain!['payloadHash']}',
                      label: 'On-chain hash',
                    ),
                  if (e.sequence != null) Text('Sequence #${e.sequence}'),
                  if (e.operationTime != null)
                    Text('Operation time: ${formatDateTime(e.operationTime!)}'),
                  if (e.tx != null) ...[
                    const Divider(),
                    if (e.tx!.hash != null)
                      CopyableHash(e.tx!.hash!, label: 'Transaction'),
                    if (e.tx!.blockNumber != null)
                      Text(
                        'Block ${e.tx!.blockNumber} · log index ${e.tx!.logIndex ?? '–'}'
                        ' · gas ${e.tx!.gasUsed ?? '–'} · fee ${e.tx!.feeWei ?? '–'} wei',
                      ),
                    if (e.tx!.blockHash != null)
                      CopyableHash(e.tx!.blockHash!, label: 'Block hash'),
                    if (e.tx!.hash != null && e.tx!.blockNumber != null)
                      Wrap(
                        spacing: Gap.sm,
                        children: [
                          OutlinedButton(
                            onPressed: () => showDialog<void>(
                              context: context,
                              builder: (_) => _JsonDialog(
                                title: 'Transaction receipt',
                                load: () => ref
                                    .read(ledgerRepositoryProvider)
                                    .transaction(e.tx!.hash!),
                              ),
                            ),
                            child: const Text('Transaction details'),
                          ),
                          OutlinedButton(
                            onPressed: () => showDialog<void>(
                              context: context,
                              builder: (_) => _JsonDialog(
                                title: 'Block ${e.tx!.blockNumber}',
                                load: () => ref
                                    .read(ledgerRepositoryProvider)
                                    .block('${e.tx!.blockNumber}'),
                              ),
                            ),
                            child: const Text('Block details'),
                          ),
                        ],
                      ),
                  ],
                  if (e.lastError != null)
                    Text(
                      'Last problem: ${e.lastError}',
                      style: const TextStyle(color: AppColors.textMuted),
                    ),
                  if (e.snapshot != null)
                    ExpansionTile(
                      tilePadding: EdgeInsets.zero,
                      title: const Text('Event snapshot (what was hashed)'),
                      children: [
                        SelectableText(
                          const JsonEncoder.withIndent('  ')
                              .convert(e.snapshot),
                          style: const TextStyle(
                            fontFamily: 'monospace',
                            fontSize: 12,
                          ),
                        ),
                      ],
                    ),
                ],
              ),
            );
          },
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Close'),
        ),
      ],
    );
  }
}

class _JsonDialog extends StatelessWidget {
  const _JsonDialog({required this.title, required this.load});
  final String title;
  final Future<Json> Function() load;

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(title),
      content: SizedBox(
        width: 640,
        child: FutureBuilder<Json>(
          future: load(),
          builder: (context, snap) {
            if (snap.hasError) return FailureBox(error: snap.error!);
            if (!snap.hasData) return const LinearProgressIndicator();
            return SingleChildScrollView(
              child: SelectableText(
                const JsonEncoder.withIndent('  ').convert(snap.data),
                style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
              ),
            );
          },
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Close'),
        ),
      ],
    );
  }
}

class _TimelineDialog extends ConsumerWidget {
  const _TimelineDialog({required this.refId});
  final String refId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AlertDialog(
      title: Text('Lifecycle of $refId'),
      content: SizedBox(
        width: 600,
        child: FutureBuilder<List<LedgerEvent>>(
          future: ref.read(ledgerRepositoryProvider).timeline(refId),
          builder: (context, snap) {
            if (snap.hasError) return FailureBox(error: snap.error!);
            if (!snap.hasData) return const LinearProgressIndicator();
            final items = snap.data!;
            if (items.isEmpty) {
              return const Text('No events for this reference.');
            }
            return SingleChildScrollView(
              child: Column(
                children: [
                  for (final (i, e) in items.indexed)
                    ListTile(
                      dense: true,
                      leading: CircleAvatar(
                        radius: 12,
                        backgroundColor: ledgerTone(e.status).color,
                        child: Text(
                          '${i + 1}',
                          style: const TextStyle(
                            fontSize: 11,
                            color: Colors.white,
                          ),
                        ),
                      ),
                      title: Text(e.label),
                      subtitle: Text(
                        [
                          if (e.operationTime != null)
                            formatDateTime(e.operationTime!),
                          e.statusText,
                          if (e.origin != 'native') e.originLabel,
                        ].join(' · '),
                      ),
                      trailing: e.tx?.hash == null
                          ? null
                          : Text(
                              shortHash(e.tx!.hash!),
                              style: const TextStyle(fontFamily: 'monospace'),
                            ),
                    ),
                ],
              ),
            );
          },
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Close'),
        ),
      ],
    );
  }
}
