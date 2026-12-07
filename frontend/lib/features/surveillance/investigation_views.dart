import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../repositories/intel_repository.dart' show jlist;
import '../../repositories/surveillance_repository.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../intel/intel_views.dart' show AssessmentExplanation, OcrResultView;
import '../modules/module_scaffold.dart';
import 'surveillance_views.dart';

// Stage 10 investigations (Modules I–O): list + Stage 9 escalation queue, case detail with evidence snapshots,
// timeline, clarifications, demo decisions and cargo obligations. Academic demonstration – not CDSCO.

const caseLabels = {
  'open': 'Open',
  'under_review': 'Under review',
  'awaiting_clarification': 'Awaiting clarification',
  'decision_pending': 'Decision pending',
  'resolved': 'Resolved',
  'closed': 'Closed',
  'reopened': 'Reopened',
};
const caseNext = {
  'open': [
    'under_review',
    'awaiting_clarification',
    'decision_pending',
    'resolved',
  ],
  'under_review': ['awaiting_clarification', 'decision_pending', 'resolved'],
  'awaiting_clarification': ['under_review', 'decision_pending'],
  'decision_pending': ['under_review', 'awaiting_clarification', 'resolved'],
  'resolved': ['closed', 'reopened'],
  'closed': ['reopened'],
  'reopened': [
    'under_review',
    'awaiting_clarification',
    'decision_pending',
    'resolved',
  ],
};
const outcomes = {
  'no_further_action': 'No further action',
  'corrective_action_recorded': 'Corrective action recorded',
  'hold_decision_recorded': 'Hold decision recorded',
  'unresolved_discrepancy_recorded': 'Unresolved discrepancy recorded',
  'referred_for_manual_review': 'Referred for further manual review',
};
const decisionTypes = {
  'no_further_action': 'Record: no further action required',
  'request_correction': 'Request correction from the organisation',
  'flag_for_quality_review': 'Flag cartons for demo quality review',
  'apply_quality_hold': 'Apply an authorised demo quality hold',
  'retain_hold': 'Retain an existing quality hold',
  'release_hold': 'Release held cartons after documented review',
  'record_unresolved_discrepancy': 'Record an unresolved discrepancy',
  'escalate_manual_review': 'Escalate for further manual review',
  'record_permanent_loss': 'Record outstanding carton(s) as permanently unaccounted for (loss disposition)',
};

Tone caseTone(String s) => switch (s) {
  'open' || 'reopened' => Tone.warning,
  'awaiting_clarification' || 'decision_pending' || 'under_review' => Tone.info,
  _ => Tone.success,
};

class InvestigationsView extends ConsumerStatefulWidget {
  const InvestigationsView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<InvestigationsView> createState() => _InvestigationsState();
}

class _InvestigationsState extends ConsumerState<InvestigationsView> {
  String _status = 'active';
  bool _init = false;
  int _rev = 0;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_init) return;
    _init = true;
    final s = GoRouterState.of(context).uri.queryParameters['status'];
    if (s != null && (s == 'active' || caseLabels.containsKey(s))) _status = s;
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: investigation cases with evidence snapshots, clarification requests and simulated '
          'regulatory decisions. Nothing happens automatically; this is not an official CDSCO investigation.',
      children: [
        if (!repo.supported)
          needsServer
        else ...[
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'active', label: Text('Active')),
              ButtonSegment(
                value: 'awaiting_clarification',
                label: Text('Awaiting response'),
              ),
              ButtonSegment(
                value: 'resolved',
                label: Text('Resolved / closed'),
              ),
              ButtonSegment(value: 'all', label: Text('All')),
            ],
            selected: {_status},
            onSelectionChanged: (s) => setState(() => _status = s.first),
          ),
          Loader<List<Json>>(
            key: ValueKey('cases-$_status-$_rev'),
            load: () => repo.cases(status: _status),
            builder: (cases, _) => InfoCard(
              title: 'Cases (${cases.length})',
              children: [
                if (cases.isEmpty)
                  const Text(
                    'No cases in this view. Open one from Alerts & findings triage or the queue below.',
                    style: TextStyle(color: AppColors.textMuted),
                  ),
                for (final c in cases)
                  ListTile(
                    key: Key('case-${c['id']}'),
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      caseTone('${c['status']}').icon,
                      color: caseTone('${c['status']}').color,
                    ),
                    title: Text('${c['id']} · ${c['title']}'),
                    subtitle: Text(
                      '${caseLabels[c['status']]} · ${c['priority']} priority · '
                      '${(c['organizationIds'] as List).join(', ')} · reviewer ${(c['assignee'] as Json?)?['label'] ?? '–'} · '
                      'target ${t(c['deadlineAt'])}${c['overdue'] == true ? ' · OVERDUE (demo target)' : ''}',
                    ),
                    onTap: () =>
                        context.go('/regulator/investigations/${c['id']}'),
                  ),
              ],
            ),
          ),
          Loader<List<Json>>(
            key: ValueKey('esc-$_rev'),
            load: repo.escalated,
            builder: (items, _) => InfoCard(
              key: const Key('escalated-queue'),
              title:
                  'Stage 9 findings escalated for Stage 10 (${items.length})',
              children: [
                const Text(
                  'Findings marked "Escalate (Stage 10)" in AI anomalies. Nothing was opened automatically – open or '
                  'link a case when you decide to.',
                  style: TextStyle(color: AppColors.textMuted, fontSize: 12),
                ),
                if (items.isEmpty)
                  const Text(
                    'The queue is empty.',
                    style: TextStyle(color: AppColors.textMuted),
                  ),
                for (final i in items)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text('${i['evidenceLabel']} · ${i['id']}'),
                    subtitle: Text('${i['title']} · ${t(i['raisedAt'])}'),
                    trailing: FilledButton(
                      onPressed: () async {
                        final id = await showDialog<String>(
                          context: context,
                          builder: (_) => CreateCaseDialog(
                            findingIds: ['${i['id']}'],
                            suggestedTitle: '${i['title']}',
                            origin: 'escalated_stage9',
                          ),
                        );
                        if (id != null && context.mounted) {
                          context.go('/regulator/investigations/$id');
                        }
                        setState(() => _rev++);
                      },
                      child: const Text('Open case'),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class CreateCaseDialog extends ConsumerStatefulWidget {
  const CreateCaseDialog({
    super.key,
    this.alertIds = const [],
    this.findingIds = const [],
    this.suggestedTitle = '',
    this.origin = 'triage',
  });
  final List<String> alertIds;
  final List<String> findingIds;
  final String suggestedTitle;
  final String origin;
  @override
  ConsumerState<CreateCaseDialog> createState() => _CreateCaseState();
}

class _CreateCaseState extends ConsumerState<CreateCaseDialog> {
  late final _title = TextEditingController(text: widget.suggestedTitle);
  final _summary = TextEditingController();
  String _priority = 'medium';
  Object? _error;
  bool _busy = false;
  final _crid = newRequestId('case');

  @override
  void dispose() {
    _title.dispose();
    _summary.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Open an investigation'),
    content: SizedBox(
      width: 520,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Evidence: ${[...widget.alertIds, ...widget.findingIds].join(', ')}',
          ),
          TextField(
            key: const Key('case-title'),
            controller: _title,
            decoration: const InputDecoration(labelText: 'Title'),
          ),
          TextField(
            controller: _summary,
            maxLines: 3,
            decoration: const InputDecoration(labelText: 'Summary'),
          ),
          DropdownButtonFormField<String>(
            initialValue: _priority,
            decoration: const InputDecoration(labelText: 'Priority'),
            items: const [
              DropdownMenuItem(
                value: 'high',
                child: Text('High (demo target 3 days)'),
              ),
              DropdownMenuItem(value: 'medium', child: Text('Medium (7 days)')),
              DropdownMenuItem(value: 'low', child: Text('Low (14 days)')),
            ],
            onChanged: (v) => setState(() => _priority = v!),
          ),
          if (_error != null) FailureBox(error: _error!),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('case-create'),
        onPressed: _busy
            ? null
            : () async {
                setState(() => _busy = true);
                try {
                  final r = await ref
                      .read(surveillanceRepositoryProvider)
                      .createCase({
                        'clientRequestId':
                            _crid, // the same click never opens two cases
                        'title': _title.text.trim(),
                        'summary': _summary.text.trim(),
                        'priority': _priority,
                        'alertIds': widget.alertIds,
                        'findingIds': widget.findingIds,
                        'origin': widget.origin,
                      });
                  if (context.mounted) {
                    Navigator.pop(context, '${(r['case'] as Json)['id']}');
                  }
                } catch (e) {
                  setState(() => _error = e);
                } finally {
                  if (mounted) setState(() => _busy = false);
                }
              },
        child: const Text('Open case'),
      ),
    ],
  );
}

// ============================================================================ case detail
class CaseDetailScreen extends ConsumerStatefulWidget {
  const CaseDetailScreen({super.key, required this.caseId});
  final String caseId;
  @override
  ConsumerState<CaseDetailScreen> createState() => _CaseDetailState();
}

class _CaseDetailState extends ConsumerState<CaseDetailScreen> {
  int _rev = 0;
  void _reload() => setState(() => _rev++);

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    if (!repo.supported) return const PageBody(children: [needsServer]);
    return Loader<Json>(
      key: ValueKey('case-detail-${widget.caseId}-$_rev'),
      load: () => repo.caseDetail(widget.caseId),
      builder: (d, _) {
        final c = d['case'] as Json;
        final status = '${c['status']}';
        return PageBody(
          children: [
            PageHeader(
              title: '${c['id']} · ${c['title']}',
              subtitle: '${(d['labels'] as Json)['note']}',
              actions: [
                OutlinedButton.icon(
                  key: const Key('case-refresh'),
                  onPressed: _reload,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Refresh'),
                ),
              ],
            ),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.xs,
              children: [
                StatusChip(
                  caseLabels[status] ?? status,
                  tone: caseTone(status),
                ),
                StatusChip('${c['priority']} priority', tone: Tone.neutral),
                StatusChip(
                  'reviewer ${(c['assignee'] as Json?)?['label'] ?? 'not assigned'}',
                  tone: Tone.info,
                ),
                StatusChip(
                  'demo target ${t(c['deadlineAt'])}',
                  tone: Tone.neutral,
                ),
                StatusChip(
                  'evidence: ${(c['evidenceCategories'] as List).join(', ')}',
                  tone: Tone.brand,
                ),
              ],
            ),
            if ((c['summary'] ?? '').toString().isNotEmpty)
              Text('${c['summary']}'),
            Text(
              'Organisations ${(c['organizationIds'] as List).join(', ')} · states ${(c['stateCodes'] as List).join(', ')} · '
              'shipments ${(c['shipmentIds'] as List).join(', ')} · cartons ${(c['packageIds'] as List).length}',
              style: const TextStyle(color: AppColors.textMuted),
            ),
            _Actions(caseJson: c, detail: d, onChanged: _reload),
            if (jlist(d['openCargoObligations']).isNotEmpty)
              MessageBox(
                key: const Key('cargo-obligations'),
                tone: Tone.warning,
                title: 'Unresolved cargo obligations',
                message: [
                  for (final o in jlist(d['openCargoObligations']))
                    '${o['shipmentId']}: ${(o['missingPackageIds'] as List).join(', ')} still with driver ${o['driverId']}'
                        '${o['truckStillAssigned'] == true ? ' – truck ${o['truckId']} stays assigned' : ''}. '
                        'Closing the case does not release the truck or write anything off.',
                ].join('\n'),
              ),
            ResponsiveColumns(
              left: [
                _Timeline(events: jlist(d['events'])),
                _Clarifications(
                  items: jlist(d['clarifications']),
                  onChanged: _reload,
                ),
                _Decisions(items: jlist(d['decisions'])),
              ],
              right: [
                _Evidence(items: jlist(d['evidence'])),
                _Shipments(
                  items: jlist(d['shipments']),
                  cartons: jlist(d['cartons']),
                ),
                _Ledger(
                  items: jlist(d['ledgerEvents']),
                  integrity: d['integrityVerification'] as Json?,
                ),
                _Compliance(map: (d['compliance'] as Json?) ?? const {}),
              ],
            ),
          ],
        );
      },
    );
  }
}

class _Actions extends ConsumerWidget {
  const _Actions({
    required this.caseJson,
    required this.detail,
    required this.onChanged,
  });
  final Json caseJson;
  final Json detail;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final status = '${caseJson['status']}';
    final id = '${caseJson['id']}';
    Future<void> open(Widget dialog) async {
      final ok = await showDialog<bool>(
        context: context,
        builder: (_) => dialog,
      );
      if (ok == true) onChanged();
    }

    return Wrap(
      spacing: Gap.sm,
      runSpacing: Gap.sm,
      children: [
        for (final s in caseNext[status] ?? const <String>[])
          OutlinedButton(
            key: Key('case-to-$s'),
            onPressed: () => open(_TransitionDialog(caseId: id, to: s)),
            child: Text(
              s == 'reopened' ? 'Reopen' : 'Move to: ${caseLabels[s]}',
            ),
          ),
        if (status != 'resolved' && status != 'closed') ...[
          FilledButton.icon(
            key: const Key('case-clarify'),
            onPressed: () => open(_ClarifyDialog(caseJson: caseJson)),
            icon: const Icon(Icons.help_outline),
            label: const Text('Request clarification'),
          ),
          FilledButton.icon(
            key: const Key('case-decide'),
            onPressed: () =>
                open(_DecisionDialog(caseJson: caseJson, detail: detail)),
            icon: const Icon(Icons.gavel_outlined),
            label: const Text('Record decision'),
          ),
          OutlinedButton.icon(
            key: const Key('case-link'),
            onPressed: () => open(_LinkDialog(caseId: id)),
            icon: const Icon(Icons.link),
            label: const Text('Link evidence'),
          ),
        ],
        OutlinedButton.icon(
          key: const Key('case-note'),
          onPressed: () => open(
            _TextDialog(
              caseId: id,
              action: 'notes',
              title: 'Regulator-only note',
              field: 'text',
            ),
          ),
          icon: const Icon(Icons.sticky_note_2_outlined),
          label: const Text('Add note'),
        ),
        OutlinedButton.icon(
          key: const Key('case-assign'),
          onPressed: () async {
            final regs = await ref
                .read(surveillanceRepositoryProvider)
                .regulators();
            if (regs.isEmpty) return;
            await ref.read(surveillanceRepositoryProvider).caseAction(
              id,
              'assign',
              {
                'clientRequestId': newRequestId('as'),
                'assigneeUid': '${regs.first['uid']}',
              },
            );
            onChanged();
          },
          icon: const Icon(Icons.person_add_alt),
          label: const Text('Assign reviewer'),
        ),
      ],
    );
  }
}

abstract class _FormDialogState<T extends ConsumerStatefulWidget>
    extends ConsumerState<T> {
  Object? error;
  bool busy = false;
  final crid = newRequestId('d');

  Future<void> submit(Future<void> Function() f) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await f();
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }
}

class _TransitionDialog extends ConsumerStatefulWidget {
  const _TransitionDialog({required this.caseId, required this.to});
  final String caseId;
  final String to;
  @override
  ConsumerState<_TransitionDialog> createState() => _TransitionState();
}

class _TransitionState extends _FormDialogState<_TransitionDialog> {
  final _reason = TextEditingController();
  String _outcome = 'no_further_action';
  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(
      widget.to == 'reopened'
          ? 'Reopen case'
          : 'Move to: ${caseLabels[widget.to]}',
    ),
    content: SizedBox(
      width: 480,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (widget.to == 'resolved')
            DropdownButtonFormField<String>(
              initialValue: _outcome,
              decoration: const InputDecoration(
                labelText: 'Resolution outcome',
              ),
              items: [
                for (final e in outcomes.entries)
                  DropdownMenuItem(value: e.key, child: Text(e.value)),
              ],
              onChanged: (v) => setState(() => _outcome = v!),
            ),
          TextField(
            key: const Key('transition-reason'),
            controller: _reason,
            maxLines: 3,
            decoration: const InputDecoration(labelText: 'Reason (required)'),
          ),
          if (widget.to == 'resolved')
            const Text(
              'Resolving does not release quality holds and does not free trucks with unreceived cargo.',
              style: TextStyle(color: AppColors.textMuted, fontSize: 12),
            ),
          if (error != null) FailureBox(error: error!),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('transition-submit'),
        onPressed: busy
            ? null
            : () => submit(
                () => ref.read(surveillanceRepositoryProvider).caseAction(
                  widget.caseId,
                  'transition',
                  {
                    'clientRequestId': crid,
                    'status': widget.to,
                    'reason': _reason.text.trim(),
                    if (widget.to == 'resolved') 'outcome': _outcome,
                  },
                ),
              ),
        child: const Text('Confirm'),
      ),
    ],
  );
}

class _TextDialog extends ConsumerStatefulWidget {
  const _TextDialog({
    required this.caseId,
    required this.action,
    required this.title,
    required this.field,
  });
  final String caseId;
  final String action;
  final String title;
  final String field;
  @override
  ConsumerState<_TextDialog> createState() => _TextDialogState();
}

class _TextDialogState extends _FormDialogState<_TextDialog> {
  final _text = TextEditingController();
  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.title),
    content: SizedBox(
      width: 480,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            key: const Key('note-text'),
            controller: _text,
            maxLines: 4,
          ),
          const Text(
            'Regulator-only – never shown to organisations.',
            style: TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
          if (error != null) FailureBox(error: error!),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: busy
            ? null
            : () => submit(
                () => ref.read(surveillanceRepositoryProvider).caseAction(
                  widget.caseId,
                  widget.action,
                  {'clientRequestId': crid, widget.field: _text.text.trim()},
                ),
              ),
        child: const Text('Save'),
      ),
    ],
  );
}

class _LinkDialog extends ConsumerStatefulWidget {
  const _LinkDialog({required this.caseId});
  final String caseId;
  @override
  ConsumerState<_LinkDialog> createState() => _LinkState();
}

class _LinkState extends _FormDialogState<_LinkDialog> {
  String _type = 'alert';
  final _id = TextEditingController();
  @override
  void dispose() {
    _id.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Link evidence'),
    content: SizedBox(
      width: 460,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          DropdownButtonFormField<String>(
            initialValue: _type,
            decoration: const InputDecoration(labelText: 'Type'),
            items: [
              for (final x in const [
                'alert',
                'finding',
                'shipment',
                'package',
                'document',
                'ml_assessment',
                'ocr_assessment',
                'compliance_assessment',
                'ledger_event',
              ])
                DropdownMenuItem(value: x, child: Text(x)),
            ],
            onChanged: (v) => setState(() => _type = v!),
          ),
          TextField(
            controller: _id,
            decoration: const InputDecoration(labelText: 'Record ID'),
          ),
          if (error != null) FailureBox(error: error!),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: busy
            ? null
            : () => submit(
                () => ref.read(surveillanceRepositoryProvider).caseAction(
                  widget.caseId,
                  'evidence',
                  {
                    'clientRequestId': crid,
                    'type': _type,
                    'id': _id.text.trim(),
                  },
                ),
              ),
        child: const Text('Link'),
      ),
    ],
  );
}

class _ClarifyDialog extends ConsumerStatefulWidget {
  const _ClarifyDialog({required this.caseJson});
  final Json caseJson;
  @override
  ConsumerState<_ClarifyDialog> createState() => _ClarifyState();
}

class _ClarifyState extends _FormDialogState<_ClarifyDialog> {
  late String _recipient =
      [
        ...(widget.caseJson['organizationIds'] as List).map(
          (e) => 'organization:$e',
        ),
        ...(widget.caseJson['driverIds'] as List).map((e) => 'driver:$e'),
      ].firstOrNull ??
      '';
  final _q = TextEditingController();
  int _days = 5;
  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final options = [
      ...(widget.caseJson['organizationIds'] as List).map(
        (e) => 'organization:$e',
      ),
      ...(widget.caseJson['driverIds'] as List).map((e) => 'driver:$e'),
    ];
    return AlertDialog(
      title: const Text('Request clarification'),
      content: SizedBox(
        width: 520,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            DropdownButtonFormField<String>(
              key: const Key('clarify-recipient'),
              initialValue: _recipient.isEmpty ? null : _recipient,
              decoration: const InputDecoration(
                labelText: 'Recipient (involved in the case)',
              ),
              items: [
                for (final o in options)
                  DropdownMenuItem(
                    value: o,
                    child: Text(o.replaceFirst(':', ' ')),
                  ),
              ],
              onChanged: (v) => setState(() => _recipient = v!),
            ),
            TextField(
              key: const Key('clarify-question'),
              controller: _q,
              maxLines: 4,
              decoration: const InputDecoration(labelText: 'Question'),
            ),
            DropdownButtonFormField<int>(
              initialValue: _days,
              decoration: const InputDecoration(labelText: 'Reply within'),
              items: const [3, 5, 7, 14]
                  .map(
                    (d) => DropdownMenuItem(value: d, child: Text('$d days')),
                  )
                  .toList(),
              onChanged: (v) => setState(() => _days = v!),
            ),
            const Text(
              'The recipient is notified in the app. Regulator-only notes are never shared.',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
            if (error != null) FailureBox(error: error!),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('clarify-submit'),
          onPressed: busy || _recipient.isEmpty
              ? null
              : () => submit(
                  () => ref.read(surveillanceRepositoryProvider).caseAction(
                    '${widget.caseJson['id']}',
                    'clarifications',
                    {
                      'clientRequestId': crid,
                      'recipientType': _recipient.split(':').first,
                      'recipientId': _recipient.split(':').last,
                      'question': _q.text.trim(),
                      'refs': widget.caseJson['shipmentIds'],
                      'dueDays': _days,
                    },
                  ),
                ),
          child: const Text('Send request'),
        ),
      ],
    );
  }
}

class _DecisionDialog extends ConsumerStatefulWidget {
  const _DecisionDialog({required this.caseJson, required this.detail});
  final Json caseJson;
  final Json detail;
  @override
  ConsumerState<_DecisionDialog> createState() => _DecisionState();
}

class _DecisionState extends _FormDialogState<_DecisionDialog> {
  /// Stage 11 (Module J): only cartons that are still owed by a linked shipment can get a loss disposition.
  List<Widget> _lossFields() {
    final obligations = jlist(widget.detail['openCargoObligations']);
    if (_shipment == null && obligations.length == 1) {
      _shipment = '${obligations.single['shipmentId']}'; // the only shipment that still owes cartons
    }
    final o = obligations
        .where((x) => x['shipmentId'] == _shipment)
        .firstOrNull;
    final hasClarification = jlist(widget.detail['clarifications']).isNotEmpty;
    return [
      const SizedBox(height: Gap.sm),
      const MessageBox(
        tone: Tone.warning,
        title: 'Accounting disposition in fictional data',
        message:
            'This records that the outstanding carton is permanently unaccounted for. It is not a statement about '
            'where a real medicine is, not a receipt and not an official write-off. Original quantities, the '
            'manifest and all scans stay unchanged. The truck is released only when nothing else is owed.',
      ),
      if (obligations.isEmpty)
        const Text(
          'No linked shipment has outstanding cartons – nothing can be written off.',
          style: TextStyle(color: AppColors.textMuted),
        )
      else
        DropdownButtonFormField<String>(
          key: const Key('loss-shipment'),
          initialValue: _shipment,
          decoration: const InputDecoration(
            labelText: 'Shipment with outstanding cartons',
          ),
          items: [
            for (final x in obligations)
              DropdownMenuItem(
                value: '${x['shipmentId']}',
                child: Text(
                  '${x['shipmentId']} · ${(x['missingPackageIds'] as List).length} outstanding',
                ),
              ),
          ],
          onChanged: (v) => setState(() {
            _shipment = v;
            _pkgs.clear();
          }),
        ),
      if (o != null)
        for (final pid in (o['missingPackageIds'] as List))
          CheckboxListTile(
            key: Key('loss-pkg-$pid'),
            dense: true,
            value: _pkgs.contains('$pid'),
            title: Text('$pid · still recorded with driver ${o['driverId']}'),
            onChanged: (v) => setState(
              () => v == true ? _pkgs.add('$pid') : _pkgs.remove('$pid'),
            ),
          ),
      if (!hasClarification)
        TextField(
          key: const Key('loss-unavailable'),
          controller: _unavailable,
          decoration: const InputDecoration(
            labelText: 'No clarification was requested – explain why it is not available (required)',
          ),
        ),
    ];
  }

  String _type = 'no_further_action';
  final _reason = TextEditingController();
  final _message = TextEditingController();
  final _unavailable = TextEditingController();
  final Set<String> _pkgs = {};
  String? _shipment;
  String? _target;
  bool _confirm = false;
  bool _communicate = false;

  @override
  void dispose() {
    _reason.dispose();
    _message.dispose();
    _unavailable.dispose();
    super.dispose();
  }

  bool get _needsCartons => const {
    'apply_quality_hold',
    'retain_hold',
    'release_hold',
    'flag_for_quality_review',
  }.contains(_type);

  @override
  Widget build(BuildContext context) {
    final cartons = jlist(widget.detail['cartons']);
    final eligible = cartons.where(
      (c) => switch (_type) {
        'apply_quality_hold' => c['state'] == 'available',
        'retain_hold' || 'release_hold' => c['state'] == 'held',
        _ => true,
      },
    );
    return AlertDialog(
      title: const Text('Record a demo regulatory decision'),
      content: SizedBox(
        width: 560,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              DropdownButtonFormField<String>(
                key: const Key('decision-type'),
                isExpanded: true,
                initialValue: _type,
                decoration: const InputDecoration(labelText: 'Decision'),
                items: [
                  for (final e in decisionTypes.entries)
                    DropdownMenuItem(value: e.key, child: Text(e.value)),
                ],
                onChanged: (v) => setState(() {
                  _type = v!;
                  _pkgs.clear();
                }),
              ),
              if (_needsCartons) ...[
                const SizedBox(height: Gap.sm),
                const Text('Cartons (linked to the case):'),
                if (eligible.isEmpty)
                  const Text(
                    'No eligible carton is linked. Link a carton as evidence first.',
                    style: TextStyle(color: AppColors.textMuted),
                  ),
                for (final c in eligible)
                  CheckboxListTile(
                    key: Key('decision-pkg-${c['packageId']}'),
                    dense: true,
                    value: _pkgs.contains('${c['packageId']}'),
                    title: Text(
                      '${c['packageId']} · ${c['state']} · at ${c['custodianId']}',
                    ),
                    onChanged: (v) => setState(
                      () => v == true
                          ? _pkgs.add('${c['packageId']}')
                          : _pkgs.remove('${c['packageId']}'),
                    ),
                  ),
              ],
              if (_type == 'record_permanent_loss') ..._lossFields(),
              if (_type == 'record_unresolved_discrepancy')
                DropdownButtonFormField<String>(
                  initialValue: _shipment,
                  decoration: const InputDecoration(labelText: 'Shipment'),
                  items: [
                    for (final s in (widget.caseJson['shipmentIds'] as List))
                      DropdownMenuItem(value: '$s', child: Text('$s')),
                  ],
                  onChanged: (v) => setState(() => _shipment = v),
                ),
              if (_type == 'request_correction' || _communicate)
                DropdownButtonFormField<String>(
                  initialValue: _target,
                  decoration: const InputDecoration(labelText: 'Organisation'),
                  items: [
                    for (final o
                        in (widget.caseJson['organizationIds'] as List))
                      DropdownMenuItem(value: '$o', child: Text('$o')),
                  ],
                  onChanged: (v) => setState(() => _target = v),
                ),
              TextField(
                key: const Key('decision-reason'),
                controller: _reason,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Reason and evidence considered (required)',
                ),
              ),
              TextField(
                controller: _message,
                decoration: const InputDecoration(
                  labelText: 'Message to the organisation (optional)',
                ),
              ),
              SwitchListTile(
                value: _communicate,
                title: const Text('Share this decision with the organisation'),
                subtitle: const Text(
                  'Shared decisions – and always holds, releases and correction requests – show the organisation '
                  'concerned the decision, its reason and the message. Case notes are never shared.',
                ),
                onChanged: (v) => setState(() => _communicate = v),
              ),
              CheckboxListTile(
                key: const Key('decision-confirm'),
                value: _confirm,
                title: const Text(
                  'I confirm this simulated decision. It is not an official regulatory action or a medical judgement.',
                ),
                onChanged: (v) => setState(() => _confirm = v ?? false),
              ),
              if (error != null) FailureBox(error: error!),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('decision-submit'),
          onPressed: busy
              ? null
              : () => submit(
                  () => ref.read(surveillanceRepositoryProvider).caseAction(
                    '${widget.caseJson['id']}',
                    'decisions',
                    {
                      'clientRequestId': crid,
                      'type': _type,
                      'reason': _reason.text.trim(),
                      'confirm': _confirm,
                      'packageIds': _pkgs.toList(),
                      'shipmentId': _shipment,
                      'targetOrgId': _target,
                      'communicate': _communicate,
                      'message': _message.text.trim().isEmpty
                          ? null
                          : _message.text.trim(),
                      if (_type == 'record_permanent_loss' &&
                          _unavailable.text.trim().isNotEmpty)
                        'clarificationUnavailableReason': _unavailable.text
                            .trim(),
                    },
                  ),
                ),
          child: const Text('Record decision'),
        ),
      ],
    );
  }
}

class _Timeline extends StatelessWidget {
  const _Timeline({required this.events});
  final List<Json> events;
  @override
  Widget build(BuildContext context) => InfoCard(
    key: const Key('case-timeline'),
    title: 'Timeline (append-only)',
    children: [
      for (final e in events)
        Padding(
          padding: const EdgeInsets.only(bottom: Gap.xs),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                e['visibility'] == 'shared'
                    ? Icons.forum_outlined
                    : Icons.lock_outline,
                size: 16,
                color: AppColors.textMuted,
              ),
              const SizedBox(width: Gap.xs),
              Expanded(
                child: Text(
                  '${t(e['at'])} · ${e['byLabel']} · ${e['kind'].toString().replaceAll('_', ' ')}: ${e['text']}',
                  style: const TextStyle(fontSize: 13),
                ),
              ),
            ],
          ),
        ),
      const Text(
        'Lock icon = regulator-only · speech-bubble icon = shared with the organisation concerned',
        style: TextStyle(fontSize: 11, color: AppColors.textMuted),
      ),
    ],
  );
}

class _Clarifications extends ConsumerWidget {
  const _Clarifications({required this.items, required this.onChanged});
  final List<Json> items;
  final VoidCallback onChanged;
  @override
  Widget build(BuildContext context, WidgetRef ref) => InfoCard(
    title: 'Clarification requests (${items.length})',
    children: [
      for (final r in items)
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.sm),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${r['id']} → ${r['recipientId']} · ${r['status']} · due ${t(r['dueAt'])}',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                Text('${r['question']}'),
                for (final a in jlist(r['responses']))
                  Text(
                    'Answer #${a['n']} by ${a['byLabel']} (${t(a['at'])}): ${a['text']}'
                    '${(a['documentIds'] as List).isEmpty ? '' : ' · documents ${(a['documentIds'] as List).join(', ')} (SHA-256 kept)'}',
                    style: const TextStyle(color: AppColors.info),
                  ),
                for (final v in jlist(r['reviews']))
                  Text(
                    'Review: ${v['outcome']} – ${v['remarks']}${v['shared'] == true ? '' : ' (regulator-only)'}',
                    style: const TextStyle(fontSize: 12),
                  ),
                if (r['status'] == 'responded')
                  Wrap(
                    spacing: Gap.sm,
                    children: [
                      for (final o in const [
                        'accepted',
                        'further_information_requested',
                      ])
                        OutlinedButton(
                          key: Key('review-${r['id']}-$o'),
                          onPressed: () async {
                            await ref
                                .read(surveillanceRepositoryProvider)
                                .reviewClarification('${r['id']}', {
                                  'clientRequestId': newRequestId('rv'),
                                  'outcome': o,
                                  'remarks': o == 'accepted'
                                      ? 'Thank you – accepted.'
                                      : 'Please send more detail.',
                                });
                            onChanged();
                          },
                          child: Text(
                            o == 'accepted' ? 'Accept' : 'Ask for more',
                          ),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ),
    ],
  );
}

class _Decisions extends StatelessWidget {
  const _Decisions({required this.items});
  final List<Json> items;
  @override
  Widget build(BuildContext context) => InfoCard(
    title: 'Decisions (${items.length})',
    children: [
      for (final d in items)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.gavel_outlined),
          title: Text('${d['id']} · ${decisionTypes[d['type']] ?? d['type']}'),
          subtitle: Text(
            '${d['reason']}\n${(d['effects'] as List?)?.join(' ') ?? ''}'
            '${(d['ledgerEventIds'] as List?)?.isNotEmpty == true ? '\nBlockchain outbox events: ${(d['ledgerEventIds'] as List).length}' : ''}'
            '${(d['communicatedTo'] as List?)?.isNotEmpty == true ? '\nShared with ${(d['communicatedTo'] as List).join(', ')}' : ''} · demo, not official',
          ),
          isThreeLine: true,
        ),
    ],
  );
}

class _Evidence extends StatelessWidget {
  const _Evidence({required this.items});
  final List<Json> items;
  @override
  Widget build(BuildContext context) => InfoCard(
    key: const Key('case-evidence'),
    title: 'Evidence snapshots (${items.length})',
    children: [
      for (final e in items)
        ExpansionTile(
          tilePadding: EdgeInsets.zero,
          title: Text('${e['type']} · ${e['refId']}'),
          subtitle: Text(
            'captured ${t(e['capturedAt'])} · ${e['currentStatus']}'
            '${e['newerAssessmentId'] == null ? '' : ' · newer assessment ${e['newerAssessmentId']} exists'}',
          ),
          leading: StatusChip(
            '${e['currentStatus']}',
            tone: e['currentStatus'] == 'current'
                ? Tone.success
                : e['currentStatus'] == 'superseded'
                ? Tone.warning
                : Tone.danger,
          ),
          children: [
            const Text(
              'The snapshot below is the evidence used when it was linked – later reassessments never '
              'overwrite it.',
              style: TextStyle(fontSize: 12, color: AppColors.textMuted),
            ),
            if (e['assessment'] != null)
              AssessmentExplanation(a: e['assessment'] as Json),
            if (e['ocr'] != null) OcrResultView(job: e['ocr'] as Json),
            Align(
              alignment: Alignment.centerLeft,
              child: Text(
                ((e['snapshot'] as Json?) ?? const {}).entries
                    .where(
                      (x) =>
                          x.value is! Map && x.value is! List ||
                          x.key == 'refs',
                    )
                    .take(14)
                    .map((x) => '${x.key}: ${x.value}')
                    .join('\n'),
                style: const TextStyle(fontSize: 12),
              ),
            ),
          ],
        ),
    ],
  );
}

class _Shipments extends StatelessWidget {
  const _Shipments({required this.items, required this.cartons});
  final List<Json> items;
  final List<Json> cartons;
  @override
  Widget build(BuildContext context) => InfoCard(
    title: 'Shipments, journeys and cartons',
    children: [
      for (final s in items)
        Text(
          '${s['id']} (${s['status']}) – manifest ${(s['manifest'] as List).length}, received ${(s['received'] as List).length}'
          '${(s['missing'] as List).isEmpty ? '' : ', missing ${(s['missing'] as List).join(', ')}'} · driver ${s['driverId'] ?? '–'}'
          '${s['journey'] == null ? '' : ' · journey ${(s['journey'] as Json)['id']} ${(s['journey'] as Json)['distanceKm'] ?? ''} km'}'
          '${s['sensorSummary'] == null ? ' · sensor: no summary recorded for this journey (before Stage 9 or no readings)' : ' · sensor: ${(s['sensorSummary'] as Json)['readings']} readings, ${(s['sensorSummary'] as Json)['tempEpisodes']} temperature episodes'}'
          '${s['supplyAuthorization'] == null ? ' · authorisation not recorded (historical)' : ' · authorised by link ${(s['supplyAuthorization'] as Json)['linkId']}'}',
          style: const TextStyle(fontSize: 13),
        ),
      for (final c in cartons)
        Text(
          '${c['packageId']}: ${c['state']}${c['holdKind'] == null ? '' : ' (${c['holdKind']})'} · ${(c['holdHistory'] as List).length} hold decision(s)'
          '${c['qualityReviewFlag'] == null ? '' : ' · flagged for demo quality review'}',
          style: const TextStyle(fontSize: 12),
        ),
    ],
  );
}

class _Ledger extends StatelessWidget {
  const _Ledger({required this.items, required this.integrity});
  final List<Json> items;
  final Json? integrity;
  @override
  Widget build(BuildContext context) => InfoCard(
    title: 'Blockchain evidence (${items.length})',
    children: [
      if (integrity != null)
        Text(
          'Last full integrity verification: ${integrity!['status']} at ${t(integrity!['checkedAt'])} '
          '(${integrity!['cartonCount']} cartons)',
          style: const TextStyle(fontSize: 12),
        ),
      for (final e in items.take(20))
        Text(
          '${e['eventType']} · ${e['entityId']} · ${e['status']}'
          '${e['tx'] == null ? ' (pending – no transaction yet)' : ' · tx ${'${(e['tx'] as Json)['hash']}'.substring(0, 14)}… block ${(e['tx'] as Json)['blockNumber']}'}',
          style: const TextStyle(fontSize: 12),
        ),
    ],
  );
}

class _Compliance extends StatelessWidget {
  const _Compliance({required this.map});
  final Json map;
  @override
  Widget build(BuildContext context) => InfoCard(
    title: 'Compliance (demo-compliance-1.0)',
    children: [
      if (map.isEmpty)
        const Text(
          'No assessment yet.',
          style: TextStyle(color: AppColors.textMuted),
        ),
      for (final e in map.entries)
        Text(
          '${e.key}: ${(e.value as Json)['overallScore'] ?? 'no reliable score'} · ${(e.value as Json)['band'] ?? (e.value as Json)['reliability']} · '
          'coverage ${(e.value as Json)['evidenceCoverage']} · flags ${jlist((e.value as Json)['priorityFlags']).map((f) => f['flag']).join(', ')} · '
          '${t((e.value as Json)['assessedAt'])}',
          style: const TextStyle(fontSize: 12),
        ),
      const Text(
        'A review finding is not a confirmed violation; the score is an academic illustration.',
        style: TextStyle(fontSize: 11, color: AppColors.textMuted),
      ),
    ],
  );
}
