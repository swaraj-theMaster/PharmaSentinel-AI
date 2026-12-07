import '../admin/admin_views.dart' show ComplianceCompareCard;

import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../repositories/intel_repository.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';

// Stage 9 screens: AI surveillance (findings + model evaluation), supply-chain network (NetworkX results),
// compliance (regulator + own organisation) and the OCR assessment panel of a document.
// All numbers come from the server; Mock mode shows an honest "needs API mode" message instead.

const _mockMessage = MessageBox(
  tone: Tone.info,
  title: 'Needs the local server',
  message:
      'Isolation Forest scores, OCR results, NetworkX graph analysis and compliance scores are computed by '
      r'the local server. Start the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never shows '
      'invented scores or metrics.',
);

String fmtTime(Object? v) {
  final t = parseTimeOrNull(v);
  return t == null ? '–' : formatDateTime(t);
}

String pct(Object? v) =>
    v == null ? '–' : '${((v as num) * 100).toStringAsFixed(1)} %';

String num4(Object? v) => v == null ? '–' : (v as num).toStringAsFixed(3);

Tone toneForKind(String k) => switch (k) {
  'ml_anomaly' => Tone.warning,
  'graph_flow' => Tone.danger,
  'ocr_registry' => Tone.warning,
  'compliance_warning' => Tone.danger,
  _ => Tone.info,
};

const kindLabels = {
  'ml_anomaly': 'ML statistical anomaly',
  'graph_flow': 'Graph flow finding',
  'ocr_registry': 'OCR registry mismatch',
  'compliance_warning': 'Compliance warning',
};

class _Card extends StatelessWidget {
  const _Card({
    super.key,
    required this.title,
    required this.children,
    this.trailing,
  });
  final String title;
  final List<Widget> children;
  final Widget? trailing;
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(Gap.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  title,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ),
              ?trailing,
            ],
          ),
          const SizedBox(height: Gap.sm),
          ...children,
        ],
      ),
    ),
  );
}

/// Loads a future once and shows loading / error / data.
class _Load<T> extends StatefulWidget {
  const _Load({super.key, required this.load, required this.builder});
  final Future<T> Function() load;
  final Widget Function(T data, VoidCallback reload) builder;
  @override
  State<_Load<T>> createState() => _LoadState<T>();
}

class _LoadState<T> extends State<_Load<T>> {
  late Future<T> _f = widget.load();
  void _reload() => setState(() {
    _f = widget.load();
  });
  @override
  Widget build(BuildContext context) => FutureBuilder<T>(
    future: _f,
    builder: (context, snap) {
      if (snap.hasError) return FailureBox(error: snap.error!);
      if (!snap.hasData) return const LinearProgressIndicator();
      return widget.builder(snap.data as T, _reload);
    },
  );
}

// ============================================================================ AI surveillance (regulator)
class SurveillanceView extends ConsumerStatefulWidget {
  const SurveillanceView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<SurveillanceView> createState() => _SurveillanceViewState();
}

class _SurveillanceViewState extends ConsumerState<SurveillanceView> {
  String? _kind;
  String? _status = 'open';
  final List<Json> _items = [];
  String? _next;
  Object? _error;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    if (ref.read(intelRepositoryProvider).supported) _search();
  }

  Future<void> _search({bool more = false}) async {
    setState(() => _loading = true);
    try {
      final page = await ref
          .read(intelRepositoryProvider)
          .findings(kind: _kind, status: _status, after: more ? _next : null);
      if (!mounted) return;
      setState(() {
        if (!more) _items.clear();
        _items.addAll(page.items);
        _next = page.next;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(intelRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: Isolation Forest models trained on SYNTHETIC research data score real operations '
          '(purchase requests, completed deliveries, pharmacy dispensing activity). A finding is a prompt for '
          'human review – never proof of misconduct, never an automatic action.',
      children: [
        if (!repo.supported)
          _mockMessage
        else ...[
          _Load<Json>(
            key: const Key('intel-overview'),
            load: repo.overview,
            builder: (o, _) => _OverviewCard(o: o),
          ),
          _Load<Json>(
            key: const Key('intel-models'),
            load: repo.models,
            builder: (m, _) => _ModelsCard(models: m),
          ),
          _findingsCard(context),
        ],
      ],
    );
  }

  Widget _findingsCard(BuildContext context) => _Card(
    title: 'Findings',
    children: [
      Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          SizedBox(
            width: 230,
            child: DropdownButtonFormField<String?>(
              isExpanded: true,
              initialValue: _kind,
              decoration: const InputDecoration(labelText: 'Evidence type'),
              items: [
                const DropdownMenuItem(value: null, child: Text('All types')),
                for (final e in kindLabels.entries)
                  DropdownMenuItem(value: e.key, child: Text(e.value)),
              ],
              onChanged: (v) {
                setState(() => _kind = v);
                _search();
              },
            ),
          ),
          SizedBox(
            width: 200,
            child: DropdownButtonFormField<String?>(
              isExpanded: true,
              initialValue: _status,
              decoration: const InputDecoration(labelText: 'Review status'),
              items: const [
                DropdownMenuItem(value: null, child: Text('All')),
                DropdownMenuItem(value: 'open', child: Text('Open')),
                DropdownMenuItem(
                  value: 'acknowledged',
                  child: Text('Acknowledged'),
                ),
                DropdownMenuItem(
                  value: 'reviewed_no_action',
                  child: Text('Reviewed – no action'),
                ),
              ],
              onChanged: (v) {
                setState(() => _status = v);
                _search();
              },
            ),
          ),
        ],
      ),
      const SizedBox(height: Gap.sm),
      if (_error != null) FailureBox(error: _error!),
      if (_items.isEmpty && !_loading && _error == null)
        const Text(
          'No findings match.',
          style: TextStyle(color: AppColors.textMuted),
        ),
      for (final f in _items)
        ListTile(
          key: Key('finding-${f['id']}'),
          contentPadding: EdgeInsets.zero,
          leading: Icon(
            toneForKind('${f['kind']}').icon,
            color: toneForKind('${f['kind']}').color,
          ),
          title: Text('${f['title']}'),
          subtitle: Text(
            '${kindLabels[f['kind']] ?? f['kind']} · ${f['reviewStatus']} · ${fmtTime(f['assessedAt'])} · ${f['version']}',
          ),
          trailing: const Icon(Icons.chevron_right),
          onTap: () async {
            await showDialog<void>(
              context: context,
              builder: (_) => FindingDialog(id: '${f['id']}', canReview: true),
            );
            _search();
          },
        ),
      if (_next != null)
        TextButton(
          onPressed: _loading ? null : () => _search(more: true),
          child: const Text('Load more'),
        ),
    ],
  );
}

class _OverviewCard extends StatelessWidget {
  const _OverviewCard({required this.o});
  final Json o;
  @override
  Widget build(BuildContext context) {
    final byKind = (o['findingsByKind'] as Json?) ?? const {};
    final ocr = (o['ocrStates'] as Json?) ?? const {};
    return _Card(
      title: 'Overview',
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.xs,
          children: [
            StatusChip(
              '${o['openFindings']} open findings',
              tone: Tone.warning,
            ),
            for (final e in kindLabels.entries)
              StatusChip(
                '${byKind[e.key] ?? 0} × ${e.value}',
                tone: (byKind[e.key] ?? 0) == 0
                    ? Tone.neutral
                    : toneForKind(e.key),
              ),
            StatusChip(
              '${o['blockchainIntegrityAlerts']} blockchain integrity alerts (Stage 8)',
              tone: Tone.info,
            ),
            StatusChip(
              '${o['assessments']} ML assessments',
              tone: Tone.neutral,
            ),
            StatusChip(
              'OCR: ${ocr['completed'] ?? 0} done · ${ocr['waiting'] ?? 0} waiting · ${ocr['failed'] ?? 0} failed',
              tone: Tone.neutral,
            ),
          ],
        ),
        const SizedBox(height: Gap.sm),
        const Text(
          'Evidence categories are kept separate: statistical anomaly (ML), deterministic graph rule, OCR '
          'registry comparison, compliance policy, blockchain integrity, existing business rules and '
          'infrastructure problems.',
          style: TextStyle(color: AppColors.textMuted),
        ),
      ],
    );
  }
}

class _ModelsCard extends StatelessWidget {
  const _ModelsCard({required this.models});
  final Json models;
  @override
  Widget build(BuildContext context) {
    final m = (models['models'] as Json?) ?? const {};
    return _Card(
      title: 'Models and evaluation (synthetic test data)',
      children: [
        Text(
          '${models['note']}',
          style: const TextStyle(color: AppColors.textMuted),
        ),
        for (final k in m.keys) _ModelTile(m: m[k] as Json),
      ],
    );
  }
}

class _ModelTile extends StatelessWidget {
  const _ModelTile({required this.m});
  final Json m;
  @override
  Widget build(BuildContext context) {
    if (m['active'] == null) {
      return ListTile(
        title: Text('${m['label']}'),
        subtitle: const Text('No approved model is active.'),
      );
    }
    final met = (m['metrics'] as Json?) ?? const {};
    final t = (met['test'] as Json?) ?? const {};
    final r = (met['rules_test'] as Json?) ?? const {};
    final split = (m['split'] as Json?) ?? const {};
    return ExpansionTile(
      key: Key('model-${m['kind']}'),
      tilePadding: EdgeInsets.zero,
      title: Text('${m['label']}'),
      subtitle: Text(
        '${m['active']} · threshold ${num4(m['threshold'])} · F1 ${num4(t['f1'])} · ROC-AUC ${num4(t['roc_auc'])}',
      ),
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: Text(
            'Split by organisation: train ${split['train']}, validation ${split['validation']}, test '
            '${split['test']} · ${m['thresholdMethod']} · ${m['scoreDefinition']}',
          ),
        ),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: DataTable(
            headingRowHeight: 32,
            dataRowMinHeight: 28,
            dataRowMaxHeight: 32,
            columns: const [
              DataColumn(label: Text('Method (test set)')),
              DataColumn(label: Text('Precision')),
              DataColumn(label: Text('Recall')),
              DataColumn(label: Text('F1')),
              DataColumn(label: Text('FPR')),
              DataColumn(label: Text('ROC-AUC')),
              DataColumn(label: Text('TP/FP/FN')),
            ],
            rows: [
              for (final (name, x) in [
                ('Isolation Forest', t),
                ('Existing rules', r),
              ])
                DataRow(
                  cells: [
                    DataCell(Text(name)),
                    DataCell(Text(num4(x['precision']))),
                    DataCell(Text(num4(x['recall']))),
                    DataCell(Text(num4(x['f1']))),
                    DataCell(Text(num4(x['false_positive_rate']))),
                    DataCell(Text(num4(x['roc_auc']))),
                    DataCell(Text('${x['tp']}/${x['fp']}/${x['fn']}')),
                  ],
                ),
            ],
          ),
        ),
        if (m['perScenario'] != null)
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 32,
              dataRowMinHeight: 26,
              dataRowMaxHeight: 30,
              columns: const [
                DataColumn(label: Text('Synthetic scenario')),
                DataColumn(label: Text('n')),
                DataColumn(label: Text('Isolation Forest')),
                DataColumn(label: Text('Rules')),
              ],
              rows: [
                for (final s in jlist(m['perScenario']))
                  DataRow(
                    cells: [
                      DataCell(Text('${s['scenario']}')),
                      DataCell(Text('${s['observations']}')),
                      DataCell(Text(pct(s['iforest_rate']))),
                      DataCell(Text(pct(s['rules_rate']))),
                    ],
                  ),
              ],
            ),
          ),
      ],
    );
  }
}

class FindingDialog extends ConsumerWidget {
  const FindingDialog({super.key, required this.id, this.canReview = false});
  final String id;
  final bool canReview;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.read(intelRepositoryProvider);
    return AlertDialog(
      title: const Text('Finding'),
      content: SizedBox(
        width: 680,
        child: _Load<Json>(
          load: () => repo.finding(id),
          builder: (f, reload) => SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${f['title']}',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: Gap.xs),
                Wrap(
                  spacing: Gap.sm,
                  children: [
                    StatusChip(
                      kindLabels[f['kind']] ?? '${f['kind']}',
                      tone: toneForKind('${f['kind']}'),
                    ),
                    StatusChip('${f['reviewStatus']}', tone: Tone.neutral),
                    StatusChip('${f['version']}', tone: Tone.info),
                  ],
                ),
                const SizedBox(height: Gap.sm),
                Text('${f['explanation']}'),
                const SizedBox(height: Gap.xs),
                Text(
                  'Severity rationale: ${f['severityRationale']} · Automatic action: ${f['automaticAction']} · '
                  'Assessed ${fmtTime(f['assessedAt'])}',
                  style: const TextStyle(color: AppColors.textMuted),
                ),
                Text('References: ${(f['refs'] as List?)?.join(', ')}'),
                if (f['assessment'] != null)
                  AssessmentExplanation(a: f['assessment'] as Json),
                if (f['ocr'] != null) OcrResultView(job: f['ocr'] as Json),
                if (canReview) ...[
                  const Divider(),
                  Wrap(
                    spacing: Gap.sm,
                    children: [
                      for (final (s, label) in const [
                        ('acknowledged', 'Acknowledge'),
                        ('reviewed_no_action', 'Reviewed – no action'),
                        ('escalated_for_stage10', 'Escalate (Stage 10)'),
                      ])
                        OutlinedButton(
                          key: Key('review-$s'),
                          onPressed: () async {
                            await repo.review(id, s, null);
                            reload();
                          },
                          child: Text(label),
                        ),
                    ],
                  ),
                ],
              ],
            ),
          ),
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

/// Explanation of one Isolation Forest assessment.
class AssessmentExplanation extends StatelessWidget {
  const AssessmentExplanation({super.key, required this.a});
  final Json a;
  @override
  Widget build(BuildContext context) {
    final status = '${a['status']}';
    return Column(
      key: const Key('assessment-explanation'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Divider(),
        Text(
          'Assessment ${a['entityId']} · model ${a['modelVersion']} · ${fmtTime(a['assessedAt'])}',
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
        if (status != 'assessed')
          MessageBox(tone: Tone.info, title: status, message: '${a['message']}')
        else
          Text(
            'Anomaly score ${num4(a['score'])} vs threshold ${num4(a['threshold'])} → ${a['decision']} · '
            'evidence coverage ${pct(a['evidenceCoverage'])}. ${a['message']}',
          ),
        for (final r in (a['reasons'] as List?) ?? const [])
          Text('• $r', style: const TextStyle(color: AppColors.warning)),
        if ((a['ruleFlags'] as List?)?.isNotEmpty == true)
          Text(
            'Existing deterministic rules (separate evidence): ${(a['ruleFlags'] as List).join('; ')}',
          ),
        if (a['explanation'] != null)
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 30,
              dataRowMinHeight: 26,
              dataRowMaxHeight: 30,
              columns: const [
                DataColumn(label: Text('Feature')),
                DataColumn(label: Text('Value')),
                DataColumn(label: Text('Usual range (training 5–95 %)')),
                DataColumn(label: Text('Sensitivity')),
              ],
              rows: [
                for (final e in jlist(a['explanation']))
                  DataRow(
                    cells: [
                      DataCell(Text('${e['feature']}')),
                      DataCell(
                        Text(
                          e['missing'] == true
                              ? 'unavailable'
                              : num4(e['value']),
                          style: TextStyle(
                            color: e['outsideReference'] == true
                                ? AppColors.danger
                                : null,
                          ),
                        ),
                      ),
                      DataCell(
                        Text(
                          '${num4(e['referenceLow'])} – ${num4(e['referenceHigh'])}',
                        ),
                      ),
                      DataCell(Text(num4(e['sensitivity']))),
                    ],
                  ),
              ],
            ),
          ),
        if (a['explanationMethod'] != null)
          Text(
            'Method: ${a['explanationMethod']}',
            style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
          ),
      ],
    );
  }
}

// ============================================================================ supply-chain network (regulator)
const _roleOrder = ['manufacturer', 'warehouse', 'distributor', 'pharmacy'];
const _roleColor = {
  'manufacturer': Color(0xFF0B2A4A),
  'warehouse': Color(0xFF6D28D9),
  'distributor': Color(0xFF0D9488),
  'pharmacy': Color(0xFFB45309),
};

class NetworkGraphView extends ConsumerStatefulWidget {
  const NetworkGraphView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<NetworkGraphView> createState() => _NetworkGraphViewState();
}

class _NetworkGraphViewState extends ConsumerState<NetworkGraphView> {
  String _scope = 'operational';
  Json? _g;
  Object? _error;
  String? _selected;
  final Set<String> _roles = {..._roleOrder};
  final _q = TextEditingController();
  final _tc = TransformationController();

  @override
  void initState() {
    super.initState();
    if (ref.read(intelRepositoryProvider).supported) _load();
  }

  @override
  void dispose() {
    _q.dispose();
    _tc.dispose();
    super.dispose();
  }

  Future<void> _load({bool recompute = false}) async {
    try {
      final repo = ref.read(intelRepositoryProvider);
      final g = recompute
          ? await repo.recomputeGraph()
          : await repo.graph(_scope);
      if (mounted) {
        setState(() {
          _g = g;
          _error = null;
          _selected = null;
          _tc.value = Matrix4.identity();
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(intelRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: NetworkX analysis of organisations (nodes) and recorded medicine transfers / authorised '
          'supply links (directed edges). Graph rules are deterministic – not machine learning. High '
          'connectivity alone is never treated as suspicious.',
      actions: [
        if (repo.supported && _scope == 'operational')
          TextButton.icon(
            key: const Key('graph-recompute'),
            onPressed: () => _load(recompute: true),
            icon: const Icon(Icons.refresh),
            label: const Text('Recompute'),
          ),
      ],
      children: [
        if (!repo.supported)
          _mockMessage
        else ...[
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              SegmentedButton<String>(
                segments: const [
                  ButtonSegment(
                    value: 'operational',
                    label: Text('Operational'),
                  ),
                  ButtonSegment(
                    value: 'research',
                    label: Text('Research scenario'),
                  ),
                ],
                selected: {_scope},
                onSelectionChanged: (s) {
                  setState(() => _scope = s.first);
                  _load();
                },
              ),
              SizedBox(
                width: 220,
                child: TextField(
                  key: const Key('graph-search'),
                  controller: _q,
                  decoration: const InputDecoration(
                    labelText: 'Search organisation',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onChanged: (_) => setState(() {}),
                ),
              ),
              for (final r in _roleOrder)
                FilterChip(
                  label: Text(r),
                  selected: _roles.contains(r),
                  onSelected: (v) =>
                      setState(() => v ? _roles.add(r) : _roles.remove(r)),
                ),
            ],
          ),
          if (_error != null) FailureBox(error: _error!),
          if (_g == null && _error == null) const LinearProgressIndicator(),
          if (_g != null) ..._content(context, _g!),
        ],
      ],
    );
  }

  List<Widget> _content(BuildContext context, Json g) {
    final metrics = (g['metrics'] as Json?) ?? const {};
    final q = _q.text.trim().toLowerCase();
    final shown =
        <String>[
          for (final e in metrics.entries)
            if (_roles.contains((e.value as Json)['type']) &&
                (q.isEmpty ||
                    e.key.toLowerCase().contains(q) ||
                    '${(e.value as Json)['name']}'.toLowerCase().contains(q)))
              e.key,
        ]..sort(
          (a, b) => ((metrics[b] as Json)['degreeCentrality'] as num).compareTo(
            (metrics[a] as Json)['degreeCentrality'] as num,
          ),
        );
    final visible = shown.take(60).toSet();
    final findings = jlist(g['findings']);
    final flagged = <String>{
      for (final f in findings)
        for (final e in jlist(f['edges'])) '${e['from']}>${e['to']}',
    };
    final counts = (g['counts'] as Json?) ?? const {};
    final sel = _selected == null ? null : metrics[_selected] as Json?;
    return [
      if (g['label'] != null)
        MessageBox(
          tone: Tone.info,
          title: 'Research scenario',
          message: '${g['label']}',
        ),
      Text(
        '${counts['nodes']} organisations · ${counts['authorizedEdges']} authorised links · '
        '${counts['observedEdges']} observed flows (${counts['transfers']} transfers) · computed '
        '${fmtTime(g['computedAt'])} · ${shown.length > 60 ? 'showing the 60 most connected' : 'all shown'}',
        style: const TextStyle(color: AppColors.textMuted),
      ),
      Card(
        key: const Key('graph-canvas'),
        clipBehavior: Clip.antiAlias,
        child: SizedBox(
          height: 460,
          child: LayoutBuilder(
            builder: (context, c) {
              final layout = _layout(
                metrics,
                visible,
                math.max(c.maxWidth, 700),
              );
              final view = Size(c.maxWidth, 460);
              // Wheel / pinch zoom is OFF so that scrolling the page over the graph scrolls the page;
              // zoom uses the buttons, dragging pans.
              final viewer = InteractiveViewer(
                transformationController: _tc,
                scaleEnabled: false,
                constrained: false,
                boundaryMargin: const EdgeInsets.all(200),
                child: GestureDetector(
                  onTapUp: (d) {
                    String? hit;
                    for (final e in layout.pos.entries) {
                      if ((e.value - d.localPosition).distance < 16) {
                        hit = e.key;
                      }
                    }
                    setState(() => _selected = hit);
                  },
                  child: CustomPaint(
                    size: layout.size,
                    painter: _GraphPainter(
                      layout: layout,
                      metrics: metrics,
                      edges: jlist(g['edges']),
                      authorized: jlist(g['authorized']),
                      flagged: flagged,
                      selected: _selected,
                    ),
                  ),
                ),
              );
              return Stack(
                children: [
                  viewer,
                  Positioned(
                    right: 8,
                    top: 8,
                    child: Card(
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          IconButton(
                            key: const Key('graph-zoom-in'),
                            tooltip: 'Zoom in',
                            onPressed: () => _zoom(1.25, view),
                            icon: const Icon(Icons.zoom_in),
                          ),
                          IconButton(
                            key: const Key('graph-zoom-out'),
                            tooltip: 'Zoom out',
                            onPressed: () => _zoom(0.8, view),
                            icon: const Icon(Icons.zoom_out),
                          ),
                          IconButton(
                            key: const Key('graph-zoom-reset'),
                            tooltip: 'Reset view',
                            onPressed: () => _tc.value = Matrix4.identity(),
                            icon: const Icon(Icons.center_focus_strong),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              );
            },
          ),
        ),
      ),
      const Text(
        'Legend: teal line = observed transfers (thicker = more units) · dashed grey = authorised link '
        'without a recorded transfer · red = edge in a finding. Zoom with the + / − buttons, drag to pan, '
        'tap a node for details.',
        style: TextStyle(color: AppColors.textMuted, fontSize: 12),
      ),
      if (sel != null)
        _Card(
          key: const Key('graph-node'),
          title: '$_selected – ${sel['name']} (${sel['type']})',
          children: [
            Text(
              'In-degree ${sel['inDegree']} · out-degree ${sel['outDegree']} · units in ${sel['unitsIn']} · '
              'units out ${sel['unitsOut']} · degree centrality ${sel['degreeCentrality']} · betweenness '
              '${sel['betweenness']} · authorised partners ${sel['authorizedPartners']}',
            ),
            for (final e in jlist(g['edges']))
              if (e['from'] == _selected || e['to'] == _selected)
                Text(
                  '${e['from']} → ${e['to']}: ${e['transfers']} transfer(s), ${e['units']} units'
                  '${e['authorized'] == true ? ' (authorised)' : ' (NOT authorised)'} · ${(e['refs'] as List?)?.join(', ')}',
                ),
          ],
        ),
      _Card(
        title: 'Graph findings (${findings.length})',
        children: [
          if (findings.isEmpty)
            const Text(
              'No unauthorised, unexpected or circular flows were found.',
              style: TextStyle(color: AppColors.textMuted),
            ),
          for (final f in findings)
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Icon(Tone.danger.icon, color: Tone.danger.color),
              title: Text('${f['kind']} · ${(f['nodes'] as List).join(' → ')}'),
              subtitle: Text(
                '${f['text']}\nRule: ${f['rule']} · shipments ${(f['refs'] as List).join(', ')}',
              ),
            ),
          for (final n in jlist(g['notes']))
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Icon(Tone.info.icon, color: Tone.info.color),
              title: Text('${n['kind']}'),
              subtitle: Text('${n['text']}'),
            ),
        ],
      ),
    ];
  }

  /// Zooms around the centre of the visible area, limited to 0.4×–4×.
  void _zoom(double f, Size view) {
    final current = _tc.value.getMaxScaleOnAxis();
    final next = (current * f).clamp(0.4, 4.0);
    final k = next / current;
    final m = Matrix4.identity()
      ..translateByDouble(view.width / 2, view.height / 2, 0, 1)
      ..scaleByDouble(k, k, 1, 1)
      ..translateByDouble(-view.width / 2, -view.height / 2, 0, 1);
    _tc.value = m.multiplied(_tc.value);
  }

  _Layout _layout(Json metrics, Set<String> visible, double width) {
    final cols = {for (final r in _roleOrder) r: <String>[]};
    for (final id in visible) {
      cols[(metrics[id] as Json)['type']]?.add(id);
    }
    for (final l in cols.values) {
      l.sort();
    }
    final maxRows = cols.values.map((l) => l.length).fold(1, math.max);
    final h = math.max(420.0, maxRows * 46.0 + 80);
    final pos = <String, Offset>{};
    for (final (ci, r) in _roleOrder.indexed) {
      final l = cols[r]!;
      final x = 70 + ci * (width - 140) / 3;
      for (final (i, id) in l.indexed) {
        pos[id] = Offset(
          x,
          50 + (h - 100) * (l.length == 1 ? 0.5 : i / (l.length - 1)),
        );
      }
    }
    return _Layout(pos, Size(width, h));
  }
}

class _Layout {
  _Layout(this.pos, this.size);
  final Map<String, Offset> pos;
  final Size size;
}

class _GraphPainter extends CustomPainter {
  _GraphPainter({
    required this.layout,
    required this.metrics,
    required this.edges,
    required this.authorized,
    required this.flagged,
    required this.selected,
  });
  final _Layout layout;
  final Json metrics;
  final List<Json> edges;
  final List<Json> authorized;
  final Set<String> flagged;
  final String? selected;

  @override
  void paint(Canvas canvas, Size size) {
    final p = layout.pos;
    final observed = {for (final e in edges) '${e['from']}>${e['to']}'};
    final dash = Paint()
      ..color = Colors.grey.withValues(alpha: 0.45)
      ..strokeWidth = 1;
    for (final a in authorized) {
      final f = p[a['from']], t = p[a['to']];
      if (f == null ||
          t == null ||
          observed.contains('${a['from']}>${a['to']}')) {
        continue;
      }
      final d = t - f;
      final n = (d.distance / 8).floor();
      for (var i = 0; i < n; i += 2) {
        canvas.drawLine(f + d * (i / n), f + d * ((i + 1) / n), dash);
      }
    }
    for (final e in edges) {
      final f = p[e['from']], t = p[e['to']];
      if (f == null || t == null) continue;
      final bad = flagged.contains('${e['from']}>${e['to']}');
      final w = 1.0 + math.log(1 + ((e['units'] as num?) ?? 0)) / 3;
      final paint = Paint()
        ..color = bad ? AppColors.danger : AppColors.teal.withValues(alpha: 0.7)
        ..strokeWidth = bad ? w + 1.5 : w;
      final ctrl = Offset(
        (f.dx + t.dx) / 2,
        (f.dy + t.dy) / 2 - (f.dx > t.dx ? 40 : 0),
      );
      final path = Path()
        ..moveTo(f.dx, f.dy)
        ..quadraticBezierTo(ctrl.dx, ctrl.dy, t.dx, t.dy);
      canvas.drawPath(path, paint..style = PaintingStyle.stroke);
      final dir = (t - ctrl) / math.max(1, (t - ctrl).distance);
      final tip = t - dir * 12;
      final ortho = Offset(-dir.dy, dir.dx) * 5;
      canvas.drawPath(
        Path()
          ..moveTo(tip.dx + dir.dx * 8, tip.dy + dir.dy * 8)
          ..lineTo(tip.dx + ortho.dx, tip.dy + ortho.dy)
          ..lineTo(tip.dx - ortho.dx, tip.dy - ortho.dy)
          ..close(),
        Paint()..color = paint.color,
      );
    }
    for (final e in p.entries) {
      final m = metrics[e.key] as Json;
      final r = 9 + 14 * ((m['degreeCentrality'] as num?) ?? 0).toDouble();
      canvas.drawCircle(
        e.value,
        r,
        Paint()..color = _roleColor[m['type']] ?? Colors.grey,
      );
      if (e.key == selected) {
        canvas.drawCircle(
          e.value,
          r + 4,
          Paint()
            ..color = Colors.amber
            ..style = PaintingStyle.stroke
            ..strokeWidth = 3,
        );
      }
      final tp = TextPainter(
        text: TextSpan(
          text: e.key,
          style: const TextStyle(fontSize: 10, color: Colors.black87),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, e.value + Offset(-tp.width / 2, r + 2));
    }
  }

  @override
  bool shouldRepaint(covariant _GraphPainter old) => true;
}

// ============================================================================ compliance
class ComplianceView extends ConsumerStatefulWidget {
  const ComplianceView({super.key, required this.module, this.ownOrgId});
  final NavModule module;

  /// Set for an organisation's own page; null = regulator overview.
  final String? ownOrgId;
  @override
  ConsumerState<ComplianceView> createState() => _ComplianceViewState();
}

class _ComplianceViewState extends ConsumerState<ComplianceView> {
  String? _org;
  Json? _a;
  Object? _error;
  bool _busy = false;
  final _id = TextEditingController();

  @override
  void initState() {
    super.initState();
    _org = widget.ownOrgId;
    if (_org != null && ref.read(intelRepositoryProvider).supported) {
      _open(_org!);
    }
  }

  @override
  void dispose() {
    _id.dispose();
    super.dispose();
  }

  Future<void> _open(String org, {bool assess = false}) async {
    setState(() => _busy = true);
    try {
      final repo = ref.read(intelRepositoryProvider);
      final a = assess
          ? await repo.assessCompliance(org)
          : await repo.compliance(org);
      if (mounted) {
        setState(() {
          _org = org;
          _a = a;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(intelRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Working demo: an ACADEMIC compliance policy with illustrative weights (documents 30 %, inventory & custody '
          '25 %, transport & storage 20 %, blockchain integrity 15 %, role-specific 10 %). Not real government '
          'criteria; a low score never suspends an account.',
      children: [
        if (!repo.supported)
          _mockMessage
        else ...[
          if (widget.ownOrgId == null)
            _Load<List<Json>>(
              key: const Key('compliance-list'),
              load: repo.complianceList,
              builder: (items, reload) => _Card(
                title: 'Latest assessments',
                children: [
                  Wrap(
                    spacing: Gap.sm,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      SizedBox(
                        width: 200,
                        child: TextField(
                          key: const Key('compliance-org'),
                          controller: _id,
                          decoration: const InputDecoration(
                            labelText: 'Organisation ID',
                            hintText: 'ORG-D01',
                          ),
                        ),
                      ),
                      FilledButton(
                        key: const Key('compliance-assess'),
                        onPressed: _busy
                            ? null
                            : () async {
                                await _open(
                                  _id.text.trim().toUpperCase(),
                                  assess: true,
                                );
                                reload();
                              },
                        child: const Text('Assess now'),
                      ),
                    ],
                  ),
                  if (items.isEmpty)
                    const Text(
                      'No assessments yet.',
                      style: TextStyle(color: AppColors.textMuted),
                    ),
                  for (final x in items)
                    ListTile(
                      key: Key('compliance-row-${x['organizationId']}'),
                      contentPadding: EdgeInsets.zero,
                      title: Text(
                        '${x['organizationId']} (${x['role']}) · ${x['overallScore'] ?? 'no reliable score'}',
                      ),
                      subtitle: Text(
                        '${x['band'] ?? x['reliability']} · coverage ${pct(x['evidenceCoverage'])} · '
                        '${fmtTime(x['assessedAt'])}${x['priorityReview'] == true ? ' · PRIORITY REVIEW' : ''}',
                      ),
                      onTap: () => _open('${x['organizationId']}'),
                    ),
                ],
              ),
            ),
          if (_error != null) FailureBox(error: _error!),
          if (_busy) const LinearProgressIndicator(),
          if (_a != null)
            ComplianceCard(
              a: _a!,
              onReassess: () => _open(_org!, assess: true),
            ),
          // Stage 11: policy 1.0 vs 1.1 side by side + the reasons for each change (history is never rewritten)
          if (_org != null && _a != null)
            ComplianceCompareCard(
              key: ValueKey('cmp-$_org-${_a!['id']}'),
              orgId: _org!,
            ),
        ],
      ],
    );
  }
}

class ComplianceCard extends StatelessWidget {
  const ComplianceCard({super.key, required this.a, this.onReassess});
  final Json a;
  final VoidCallback? onReassess;
  @override
  Widget build(BuildContext context) {
    final score = a['overallScore'];
    final band = '${a['band'] ?? a['reliability']}';
    final tone = switch (band) {
      'higher_demo_compliance' => Tone.success,
      'needs_attention' => Tone.warning,
      'priority_review' => Tone.danger,
      _ => Tone.neutral,
    };
    return _Card(
      key: const Key('compliance-card'),
      title: 'Compliance – ${a['organizationId']} (${a['role']})',
      trailing: onReassess == null
          ? null
          : TextButton(onPressed: onReassess, child: const Text('Recalculate')),
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              score == null
                  ? 'No reliable overall score'
                  : 'Overall $score / 100',
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            StatusChip(band.replaceAll('_', ' '), tone: tone),
            StatusChip(
              'evidence coverage ${pct(a['evidenceCoverage'])} (${a['reliability']})',
              tone: Tone.info,
            ),
            StatusChip('${a['policyVersion']}', tone: Tone.neutral),
          ],
        ),
        Text(
          'Assessed ${fmtTime(a['assessedAt'])} · ${a['weightsNote']}',
          style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
        ),
        for (final f in jlist(a['priorityFlags']))
          MessageBox(
            tone: Tone.danger,
            title: 'Priority review: ${f['flag']}',
            message: '${f['text']} (${(f['refs'] as List?)?.join(', ')})',
          ),
        for (final c in jlist(a['components']))
          ExpansionTile(
            key: Key('component-${c['component']}'),
            tilePadding: EdgeInsets.zero,
            title: Text(
              '${c['label']} – ${c['score'] ?? c['status'].toString().replaceAll('_', ' ')}',
            ),
            subtitle: Text(
              'weight ${c['weight']} % (used ${c['weightUsed']} %) · ${c['status']} · evidence ${c['evidence']}',
            ),
            children: [
              for (final d in jlist(c['deductions']))
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    '−${d['points']}: ${d['reason']}',
                    style: const TextStyle(color: AppColors.danger),
                  ),
                ),
              for (final n in (c['notes'] as List?) ?? const [])
                Align(alignment: Alignment.centerLeft, child: Text('• $n')),
            ],
          ),
        Text(
          '${a['disclaimer']}',
          style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
        ),
      ],
    );
  }
}

// ============================================================================ OCR panel (document detail)
class OcrPanel extends ConsumerWidget {
  const OcrPanel({super.key, required this.documentId});
  final String documentId;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.watch(intelRepositoryProvider);
    if (!repo.supported) {
      return const MessageBox(
        tone: Tone.info,
        title: 'OCR assessment',
        message: 'Automatic OCR runs on the local server in Emulator/API mode. Mock mode never shows OCR results.',
      );
    }
    return _Load<List<Json>>(
      key: Key('ocr-$documentId'),
      load: () => repo.ocrFor(documentId),
      builder: (jobs, reload) => _Card(
        title: 'Automatic OCR assessment (synthetic registry)',
        trailing: TextButton(
          key: const Key('ocr-retry'),
          onPressed: () async {
            await repo.retryOcr(documentId);
            reload();
          },
          child: const Text('Retry'),
        ),
        children: [
          if (jobs.isEmpty)
            const Text(
              'No OCR assessment yet – it starts automatically after an upload.',
              style: TextStyle(color: AppColors.textMuted),
            ),
          if (jobs.isNotEmpty) OcrResultView(job: jobs.first),
        ],
      ),
    );
  }
}

class OcrResultView extends StatelessWidget {
  const OcrResultView({super.key, required this.job});
  final Json job;
  @override
  Widget build(BuildContext context) {
    final a = (job['assessment'] as Json?) ?? const {};
    final f = (job['fields'] as Json?) ?? const {};
    final outcome = '${a['outcome'] ?? job['state']}';
    final tone = outcome == 'synthetic_registry_match'
        ? Tone.success
        : outcome == 'expired_document'
        ? Tone.warning
        : job['state'] == 'completed'
        ? Tone.danger
        : Tone.neutral;
    return Column(
      key: const Key('ocr-result'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.xs,
          children: [
            StatusChip('${a['label'] ?? job['state']}', tone: tone),
            StatusChip('state ${job['state']}', tone: Tone.neutral),
            StatusChip('version ${job['documentVersion']}', tone: Tone.neutral),
            if (job['meanConfidence'] != null)
              StatusChip(
                'mean OCR confidence ${job['meanConfidence']}',
                tone: Tone.info,
              ),
          ],
        ),
        Text(
          '${job['engine'] ?? ''} · ${job['configVersion']} · preprocessing: ${(job['steps'] as List?)?.join(' | ') ?? '–'} · '
          '${job['seconds'] ?? '–'} s · file SHA-256 ${('${job['fileSha256']}').substring(0, 12)}…',
          style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
        ),
        for (final r in (a['reasons'] as List?) ?? const []) Text('• $r'),
        if (f.isNotEmpty)
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 30,
              dataRowMinHeight: 26,
              dataRowMaxHeight: 32,
              columns: const [
                DataColumn(label: Text('Field')),
                DataColumn(label: Text('Extracted (OCR)')),
                DataColumn(label: Text('Normalised')),
                DataColumn(label: Text('Confidence')),
              ],
              rows: [
                for (final e in f.entries)
                  DataRow(
                    cells: [
                      DataCell(Text(e.key)),
                      DataCell(Text('${(e.value as Json)['raw'] ?? '–'}')),
                      DataCell(
                        Text('${(e.value as Json)['normalized'] ?? '–'}'),
                      ),
                      DataCell(
                        Text('${(e.value as Json)['confidence'] ?? '–'}'),
                      ),
                    ],
                  ),
              ],
            ),
          ),
        for (final c in jlist(a['comparisons']))
          Text(
            '${c['matches'] == true ? '✓' : '✗'} ${c['field']}: page ${c['extracted']} · ${c['source']} ${c['expected']}',
            style: TextStyle(
              color: c['matches'] == true
                  ? AppColors.success
                  : AppColors.danger,
            ),
          ),
        if (a['disclaimer'] != null)
          Text(
            '${a['disclaimer']} OCR confidence is a text-recognition signal, not a probability that a document '
            'is authentic.',
            style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
          ),
      ],
    );
  }
}

/// An organisation's own compliance page (manufacturer, warehouse, distributor, pharmacy).
class OwnComplianceView extends ConsumerWidget {
  const OwnComplianceView({super.key, required this.module});
  final NavModule module;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final org = ref.watch(viewerProvider)?.organizationId;
    if (org == null) {
      return ModulePage(
        module: module,
        children: const [
          MessageBox(
            tone: Tone.info,
            message: 'Compliance is assessed per organisation; this account has none.',
          ),
        ],
      );
    }
    return ComplianceView(key: ValueKey(org), module: module, ownOrgId: org);
  }
}
