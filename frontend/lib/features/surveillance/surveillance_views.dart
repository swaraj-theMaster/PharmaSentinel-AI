import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/file_actions.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../repositories/intel_repository.dart' show jlist;
import '../../repositories/surveillance_repository.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';
import 'india_map.dart';
import 'investigation_views.dart' show CreateCaseDialog;
import '../admin/admin_views.dart' show askForm, runAction;

// Stage 10 regulator surveillance centre (Modules A, B, D, E, F, G, H, V) and the organisation / driver inbox
// for regulator requests (Module L). Every number comes from the server; Mock mode says "Needs the local server".

const needsServer = MessageBox(
  tone: Tone.info,
  title: 'Needs the local server',
  message:
      'Surveillance statistics, the India map, triage, investigations and reports are computed by the local '
      r'server. Start the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never shows invented '
      'statistics, cases or findings.',
);

String t(Object? v) {
  final d = parseTimeOrNull(v);
  return d == null ? '–' : formatDateTime(d);
}

String newRequestId(String prefix) =>
    '$prefix-${DateTime.now().microsecondsSinceEpoch}';

class InfoCard extends StatelessWidget {
  const InfoCard({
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

class Loader<T> extends StatefulWidget {
  const Loader({super.key, required this.load, required this.builder});
  final Future<T> Function() load;
  final Widget Function(T data, VoidCallback reload) builder;
  @override
  State<Loader<T>> createState() => _LoaderState<T>();
}

class _LoaderState<T> extends State<Loader<T>> {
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

Tone severityTone(String? s) => switch (s) {
  'high' => Tone.danger,
  'medium' => Tone.warning,
  _ => Tone.info,
};

Tone statusTone(String? s) => switch (s) {
  'new' => Tone.warning,
  'acknowledged' || 'under_review' => Tone.info,
  'escalated' => Tone.brand,
  'resolved' || 'reviewed_no_action' => Tone.success,
  _ => Tone.neutral,
};

// ============================================================================ Module A – surveillance centre
class SurveillanceCentreView extends ConsumerWidget {
  const SurveillanceCentreView({super.key, required this.module});
  final NavModule module;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    return ModulePage(
      module: module,
      operationalNote:
          'Academic demo surveillance centre: live counts from this local application\'s fictional records '
          '(not an official CDSCO system). Tap a card to open the matching records.',
      children: [
        if (!repo.supported)
          needsServer
        else
          Loader<Json>(
            key: const Key('surveillance-summary'),
            load: repo.summary,
            builder: (s, reload) => Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Wrap(
                  spacing: Gap.md,
                  runSpacing: Gap.md,
                  children: [
                    for (final c in jlist(s['cards']))
                      SizedBox(
                        width: 220,
                        child: Card(
                          key: Key('card-${c['key']}'),
                          child: InkWell(
                            onTap: () => context.go('${c['link']}'),
                            child: Padding(
                              padding: const EdgeInsets.all(Gap.md),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    '${c['value']}',
                                    style: Theme.of(context)
                                        .textTheme
                                        .headlineSmall,
                                  ),
                                  Text('${c['label']}'),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: Gap.sm),
                Text(
                  'Computed ${t(s['computedAt'])} (records loaded ${t(s['dataLoadedAt'])}). '
                  'Durable assessment jobs: ${_jobs(s['jobs'])}. ${s['label']}',
                  style: const TextStyle(
                    color: AppColors.textMuted,
                    fontSize: 12,
                  ),
                ),
                TextButton.icon(
                  onPressed: reload,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Refresh'),
                ),
              ],
            ),
          ),
      ],
    );
  }

  static String _jobs(Object? j) {
    if (j is! Json) return 'status unavailable';
    return '${j['pending'] ?? 0} pending · ${j['processing'] ?? 0} running · ${j['retry'] ?? 0} retrying · '
        '${j['failed'] ?? 0} failed · ${j['completed'] ?? 0} completed';
  }
}

// ============================================================================ Modules B / D / E / F – India map
const opLayers = <String, String>{
  'findings': 'Open surveillance findings',
  'ml': 'Statistical ML anomalies',
  'integrity': 'Blockchain integrity discrepancies',
  'documents': 'OCR and document issues',
  'transport': 'Transport and sensor alerts',
  'compliance': 'Compliance assessments',
  'cases_open': 'Open investigations',
  'cases_resolved': 'Resolved investigations',
};
const researchLayers = <String, String>{
  'ml': 'Model flags',
  'scenarios': 'Injected scenarios',
  'rules': 'Rule flags',
};
const periods = <String, String>{
  '7d': 'Last 7 days',
  '30d': 'Last 30 days',
  '90d': 'Last 90 days',
  'all': 'All history',
};

class IndiaSurveillanceMapView extends ConsumerStatefulWidget {
  const IndiaSurveillanceMapView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<IndiaSurveillanceMapView> createState() => _MapViewState();
}

class _MapViewState extends ConsumerState<IndiaSurveillanceMapView> {
  String _mode = 'operational';
  String _layer = 'findings';
  String _period = '30d';
  String? _selected;
  String _q = '';
  Json? _data;
  Object? _error;
  IndiaMapData? _geo;

  @override
  void initState() {
    super.initState();
    if (ref.read(surveillanceRepositoryProvider).supported) {
      _load();
      loadIndiaMap().then((g) {
        if (mounted) setState(() => _geo = g);
      });
    }
  }

  Future<void> _load() async {
    try {
      final d = await ref
          .read(surveillanceRepositoryProvider)
          .map(mode: _mode, layer: _layer, period: _period);
      if (mounted) {
        setState(() {
          _data = d;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  String _value(Json r) {
    if (_mode == 'research') {
      return '${r['count']} of ${r['observations']} observations'
          '${r['ratePer100Observations'] == null ? '' : ' (${r['ratePer100Observations']} per 100)'}';
    }
    if (_layer == 'compliance') {
      return '${r['assessed']} assessed · ${r['priorityReview']} priority review'
          '${r['meanReliableScore'] == null ? '' : ' · mean ${r['meanReliableScore']}'}';
    }
    final rate = r['rate'] == null
        ? ''
        : ' (${r['rate']} per 100 ${_data?['denominator'] == 'shipments' ? 'shipments' : 'organisations'})';
    return '${r['count']} ${r['count'] == 1 ? 'record' : 'records'}$rate';
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    final rows = jlist(_data?['states']);
    final classByCode = {for (final r in rows) '${r['code']}': '${r['class']}'};
    final valueByCode = {for (final r in rows) '${r['code']}': _value(r)};
    final layers = _mode == 'research' ? researchLayers : opLayers;
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Interactive India map (offline, bundled boundaries – no map service, no internet needed). Colours show '
          'RECORDED REVIEW ACTIVITY in fictional data, never a statement about a real state.',
      children: [
        if (!repo.supported)
          needsServer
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
                  ButtonSegment(value: 'research', label: Text('Research')),
                ],
                selected: {_mode},
                showSelectedIcon: false,
                onSelectionChanged: (s) {
                  setState(() {
                    _mode = s.first;
                    _layer = _mode == 'research' ? 'ml' : 'findings';
                    _data = null;
                  });
                  _load();
                },
              ),
              SizedBox(
                width: 280,
                child: DropdownButtonFormField<String>(
                  key: const Key('map-layer'),
                  isExpanded: true,
                  initialValue: _layer,
                  decoration: const InputDecoration(labelText: 'Layer'),
                  items: [
                    for (final e in layers.entries)
                      DropdownMenuItem(value: e.key, child: Text(e.value)),
                  ],
                  onChanged: (v) {
                    setState(() => _layer = v!);
                    _load();
                  },
                ),
              ),
              if (_mode == 'operational')
                SizedBox(
                  width: 170,
                  child: DropdownButtonFormField<String>(
                    key: const Key('map-period'),
                    isExpanded: true,
                    initialValue: _period,
                    decoration: const InputDecoration(labelText: 'Period'),
                    items: [
                      for (final e in periods.entries)
                        DropdownMenuItem(value: e.key, child: Text(e.value)),
                    ],
                    onChanged: (v) {
                      setState(() => _period = v!);
                      _load();
                    },
                  ),
                ),
            ],
          ),
          if (_error != null) FailureBox(error: _error!),
          if (_data != null)
            MessageBox(
              key: const Key('map-label'),
              tone: _mode == 'research' ? Tone.warning : Tone.info,
              title: _mode == 'research'
                  ? 'Isolated synthetic research dataset'
                  : 'Operational demo data',
              message:
                  '${_data!['label']} ${_data!['layerLabel'] ?? ''} · computed ${t(_data!['computedAt'])}'
                  '${_mode == 'operational' ? ' · ${_data!['national']['distinctRecords']} distinct ${_data!['national']['distinctRecords'] == 1 ? 'record' : 'records'} nationally (${_data!['national']['note']})' : ' · dataset ${_data!['dataset']}'}',
            ),
          if (_data != null && _data!['available'] == false)
            MessageBox(tone: Tone.info, message: '${_data!['message']}'),
          if (_geo == null || _data == null)
            const LinearProgressIndicator()
          else
            LayoutBuilder(
              builder: (context, c) {
                final wide = c.maxWidth >= 980;
                final map = Card(
                  clipBehavior: Clip.antiAlias,
                  child: Padding(
                    padding: const EdgeInsets.all(Gap.sm),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        IndiaMap(
                          key: const Key('india-map'),
                          data: _geo!,
                          classByCode: classByCode,
                          valueByCode: valueByCode,
                          selected: _selected,
                          height: wide ? 560 : 420,
                          onSelect: (code) => setState(() => _selected = code),
                        ),
                        const MapLegend(),
                        const SizedBox(height: Gap.xs),
                        const Text(
                          'Boundaries: DataMeet community derivative of Survey of India boundaries (CC BY 4.0), '
                          'simplified – not an official Survey of India map.',
                          style: TextStyle(
                            fontSize: 11,
                            color: AppColors.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                );
                final side = _sidePanel(rows, valueByCode);
                return wide
                    ? Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(flex: 3, child: map),
                          const SizedBox(width: Gap.md),
                          Expanded(flex: 2, child: side),
                        ],
                      )
                    : Column(children: [map, side]);
              },
            ),
        ],
      ],
    );
  }

  Widget _sidePanel(List<Json> rows, Map<String, String> valueByCode) {
    final q = _q.toLowerCase();
    final list =
        rows
            .where(
              (r) =>
                  q.isEmpty ||
                  '${r['name']} ${r['code']}'.toLowerCase().contains(q),
            )
            .toList()
          ..sort(
            (a, b) => ((b['count'] as num?) ?? 0).compareTo(
              (a['count'] as num?) ?? 0,
            ),
          );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_selected != null)
          _mode == 'operational'
              ? StateDrillDown(
                  key: ValueKey('state-$_selected-$_period'),
                  code: _selected!,
                  period: _period,
                  onClose: () => setState(() => _selected = null),
                )
              : _ResearchState(
                  row: rows.firstWhere(
                    (r) => r['code'] == _selected,
                    orElse: () => {},
                  ),
                  onClose: () => setState(() => _selected = null),
                ),
        InfoCard(
          title: 'All 36 states and union territories',
          children: [
            TextField(
              key: const Key('region-search'),
              decoration: const InputDecoration(
                labelText: 'Search a state or union territory',
                prefixIcon: Icon(Icons.search),
              ),
              onChanged: (v) => setState(() => _q = v),
            ),
            SizedBox(
              height: 300,
              child: ListView(
                children: [
                  for (final r in list)
                    ListTile(
                      key: Key('region-${r['code']}'),
                      dense: true,
                      selected: r['code'] == _selected,
                      leading: Container(
                        width: 14,
                        height: 14,
                        color: classColors['${r['class']}'],
                      ),
                      title: Text('${r['name']}'),
                      subtitle: Text(
                        '${classLabels['${r['class']}']} · ${valueByCode['${r['code']}']}',
                      ),
                      onTap: () => setState(() => _selected = '${r['code']}'),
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

class _ResearchState extends StatelessWidget {
  const _ResearchState({required this.row, required this.onClose});
  final Json row;
  final VoidCallback onClose;
  @override
  Widget build(BuildContext context) {
    final bk = (row['byKind'] as Json?) ?? const {};
    return InfoCard(
      key: const Key('research-state'),
      title: '${row['name']} – synthetic research',
      trailing: IconButton(onPressed: onClose, icon: const Icon(Icons.close)),
      children: [
        Text(
          '${row['observedOrganizations']} synthetic organisations · ${row['observations']} observations · '
          '${row['count']} counted in this layer (${row['ratePer100Observations'] ?? '–'} per 100 observations).',
        ),
        for (final e in bk.entries)
          Text(
            '${e.key}: ${(e.value as Json)['observations']} observations · model flags ${(e.value as Json)['ml']} · '
            'injected scenarios ${(e.value as Json)['scenarios']} · rule flags ${(e.value as Json)['rules']}',
            style: const TextStyle(fontSize: 12),
          ),
        const Text(
          'Isolated synthetic research dataset — not operational data and not real pharmaceutical activity.',
          style: TextStyle(color: AppColors.warning),
        ),
      ],
    );
  }
}

class StateDrillDown extends ConsumerStatefulWidget {
  const StateDrillDown({
    super.key,
    required this.code,
    required this.period,
    required this.onClose,
  });
  final String code;
  final String period;
  final VoidCallback onClose;
  @override
  ConsumerState<StateDrillDown> createState() => _StateDrillDownState();
}

class _StateDrillDownState extends ConsumerState<StateDrillDown> {
  int _page = 1;
  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    return Loader<Json>(
      key: ValueKey('drill-${widget.code}-$_page'),
      load: () => repo.state(widget.code, period: widget.period, page: _page),
      builder: (s, _) {
        final act = (s['recentActivity'] as Json?) ?? const {};
        final total = (act['total'] as num?) ?? 0;
        return InfoCard(
          key: const Key('state-drilldown'),
          title: '${s['name']} (${s['code']})',
          trailing: IconButton(
            onPressed: widget.onClose,
            icon: const Icon(Icons.close),
          ),
          children: [
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.xs,
              children: [
                StatusChip(
                  '${(s['organizations'] as List).length} organisations',
                  tone: Tone.neutral,
                ),
                StatusChip(
                  '${s['observedShipments']} shipments',
                  tone: Tone.neutral,
                ),
                StatusChip(
                  '${s['openAlerts']} open alerts',
                  tone: Tone.warning,
                ),
                StatusChip(
                  '${s['heldCartons']} cartons on hold',
                  tone: Tone.info,
                ),
                StatusChip(
                  '${(s['openInvestigations'] as List).length} open investigations',
                  tone: Tone.brand,
                ),
              ],
            ),
            Text(
              'Findings by evidence type: ${((s['findingsByCategory'] as Json?) ?? const {}).entries.map((e) => '${evidenceTypes[e.key] ?? e.key}: ${e.value}').join(' · ')}',
            ),
            Text(
              'Compliance: ${((s['complianceDistribution'] as Json?) ?? const {}).entries.map((e) => '${e.key.replaceAll('_', ' ')} ${e.value}').join(' · ')}'
              '${(s['priorityReviewOrganizations'] as List).isEmpty ? '' : ' · priority review: ${(s['priorityReviewOrganizations'] as List).join(', ')}'}',
            ),
            for (final o in jlist(s['organizations']))
              Text(
                '• ${o['id']} ${o['name']} (${o['type']}) – compliance ${(o['compliance'] as Json)['overallScore'] ?? 'not assessed'}',
                style: const TextStyle(fontSize: 12),
              ),
            for (final c in jlist(s['openInvestigations']))
              TextButton(
                onPressed: () =>
                    context.go('/regulator/investigations/${c['id']}'),
                child: Text('${c['id']} · ${c['title']} (${c['status']})'),
              ),
            const Divider(),
            Text(
              'Recent activity ($total)',
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            for (final i in jlist(act['items']))
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  severityTone('${i['severity']}').icon,
                  color: severityTone('${i['severity']}').color,
                ),
                title: Text('${i['evidenceLabel']} · ${i['id']}'),
                subtitle: Text('${i['title']} · ${t(i['raisedAt'])}'),
                onTap: () => showDialog<void>(
                  context: context,
                  builder: (_) => TriageDialog(
                    source: '${i['source']}',
                    id: '${i['id']}',
                    item: i,
                  ),
                ),
              ),
            Row(
              children: [
                if (_page > 1)
                  TextButton(
                    onPressed: () => setState(() => _page--),
                    child: const Text('Previous'),
                  ),
                if (_page * 20 < total)
                  TextButton(
                    onPressed: () => setState(() => _page++),
                    child: const Text('Next'),
                  ),
              ],
            ),
            Text(
              '${s['privacy']} Computed ${t(s['computedAt'])}.',
              style: const TextStyle(fontSize: 11, color: AppColors.textMuted),
            ),
          ],
        );
      },
    );
  }
}

// ============================================================================ Modules G / H – unified triage
const evidenceTypes = <String, String>{
  'route_deviation': 'Route deviation',
  'delay': 'Delivery delay',
  'storage': 'Temperature / humidity excursion',
  'device': 'Sensor offline',
  'scan_mismatch': 'Delivery discrepancy / driver report',
  'quality_hold': 'Quality hold',
  'blockchain_integrity': 'Blockchain integrity discrepancy',
  'blockchain_infrastructure': 'Blockchain infrastructure warning',
  'ml_anomaly': 'Statistical ML anomaly',
  'graph_flow': 'Graph flow finding',
  'ocr_registry': 'OCR registry mismatch',
  'compliance_warning': 'Compliance warning',
  'prescription': 'Refused dispensing attempt',
  'certificate': 'Document / certificate',
  'expiry': 'Expiry warning',
  'statistical_anomaly': 'Statistical ML anomaly',
  'document': 'Document issue',
};

/// Stage 11 review classifications (compliance policy 1.1). Only false alarm, duplicate and infrastructure
/// interruption change a deduction; the others document the review and keep the recorded evidence.
const reviewClassifications = <String, String>{
  'confirmed_evidence': 'Confirmed evidence',
  'false_alarm': 'False alarm established after review',
  'duplicate_incident': 'Duplicate of another counted incident',
  'normal_explanation':
      'Statistical anomaly with a normal explanation (findings only)',
  'confirmed_violation_corrected':
      'Confirmed violation – corrective action recorded',
  'infrastructure_interruption':
      'Infrastructure interruption (sensor / blockchain alerts only)',
  'insufficient_evidence': 'Insufficient evidence to decide',
};

class TriageView extends ConsumerStatefulWidget {
  const TriageView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<TriageView> createState() => _TriageViewState();
}

class _TriageViewState extends ConsumerState<TriageView> {
  final Map<String, String?> _f = {
    'status': 'active',
    'sort': 'severity',
    'period': 'all',
  };
  int _page = 1;
  Json? _res;
  Object? _error;
  final _q = TextEditingController();
  bool _init = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_init) return;
    _init = true;
    final qp = GoRouterState.of(context).uri.queryParameters;
    for (final k in const [
      'type',
      'source',
      'status',
      'state',
      'org',
      'shipment',
    ]) {
      if (qp[k] != null) _f[k] = qp[k];
    }
    if (ref.read(surveillanceRepositoryProvider).supported) _load();
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final r = await ref.read(surveillanceRepositoryProvider).triage({
        ..._f,
        'q': _q.text.trim().isEmpty ? null : _q.text.trim(),
        'page': '$_page',
        'size': '25',
      });
      if (mounted) {
        setState(() {
          _res = r;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Widget _dd(
    String key,
    String label,
    Map<String, String> opts, {
    double w = 200,
  }) => SizedBox(
    width: w,
    child: DropdownButtonFormField<String?>(
      key: Key('triage-$key'),
      isExpanded: true,
      initialValue: _f[key],
      decoration: InputDecoration(labelText: label),
      items: [
        const DropdownMenuItem(value: null, child: Text('All')),
        for (final e in opts.entries)
          DropdownMenuItem(value: e.key, child: Text(e.value)),
      ],
      onChanged: (v) {
        setState(() {
          _f[key] = v;
          _page = 1;
        });
        _load();
      },
    ),
  );

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    final items = jlist(_res?['items']);
    final total = (_res?['total'] as num?) ?? 0;
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Unified review of existing alerts and Stage 9 findings. Evidence types stay separate: a statistical '
          'anomaly, an OCR mismatch or a compliance warning is a prompt for review, not a confirmed violation; an '
          'unavailable blockchain is not misconduct. Linked records show one underlying incident.',
      children: [
        if (!repo.supported)
          needsServer
        else ...[
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              SizedBox(
                width: 240,
                child: TextField(
                  key: const Key('triage-search'),
                  controller: _q,
                  decoration: const InputDecoration(
                    labelText: 'Search ID, title, organisation',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onSubmitted: (_) {
                    _page = 1;
                    _load();
                  },
                ),
              ),
              _dd('type', 'Evidence type', evidenceTypes, w: 240),
              _dd('severity', 'Severity', const {
                'high': 'High',
                'medium': 'Medium',
                'low': 'Low',
              }, w: 140),
              _dd('status', 'Status', const {
                'active': 'Needs review (active)',
                'new': 'New',
                'acknowledged': 'Acknowledged',
                'under_review': 'Under review',
                'escalated': 'Escalated',
                'reviewed_no_action': 'Reviewed – no action',
                'resolved': 'Resolved',
              }, w: 200),
              _dd('case', 'Investigation', const {
                'linked': 'Linked to a case',
                'unlinked': 'Not linked',
              }, w: 180),
              _dd('period', 'Raised', periods, w: 160),
              _dd('sort', 'Sort', const {
                'severity': 'Severity, then newest',
                'time': 'Newest first',
              }, w: 190),
              FilterChip(
                label: const Text('Overdue only'),
                selected: _f['overdue'] == 'true',
                onSelected: (v) {
                  setState(() => _f['overdue'] = v ? 'true' : null);
                  _load();
                },
              ),
            ],
          ),
          if (_f['state'] != null ||
              _f['org'] != null ||
              _f['shipment'] != null)
            Wrap(
              spacing: Gap.sm,
              children: [
                for (final k in ['state', 'org', 'shipment'])
                  if (_f[k] != null)
                    InputChip(
                      label: Text('$k: ${_f[k]}'),
                      onDeleted: () {
                        setState(() => _f[k] = null);
                        _load();
                      },
                    ),
              ],
            ),
          if (_error != null) FailureBox(error: _error!),
          if (_res == null && _error == null) const LinearProgressIndicator(),
          if (_res != null)
            Text(
              '$total ${total == 1 ? 'record' : 'records'} · ${_res!['correlatedIncidentGroups']} correlated incident groups · computed ${t(_res!['computedAt'])}',
              style: const TextStyle(color: AppColors.textMuted),
            ),
          if (_res != null && items.isEmpty)
            const Text(
              'Nothing matches these filters.',
              style: TextStyle(color: AppColors.textMuted),
            ),
          for (final i in items)
            Card(
              key: Key('triage-${i['id']}'),
              child: ListTile(
                leading: Icon(
                  severityTone('${i['severity']}').icon,
                  color: severityTone('${i['severity']}').color,
                ),
                title: Text(
                  '${i['evidenceLabel']} · ${i['id']}${i['aiGenerated'] == true ? ' · AI' : ''}',
                ),
                subtitle: Text(
                  '${i['title']}\n${(i['organizationIds'] as List).join(', ')} · ${(i['stateCodes'] as List).join(', ')}'
                  '${i['shipmentId'] == null ? '' : ' · ${i['shipmentId']}'} · raised ${t(i['raisedAt'])}'
                  '${(i['linkedRecords'] as List).isEmpty ? '' : ' · ${(i['linkedRecords'] as List).length} linked record(s)'}'
                  '${(i['caseIds'] as List).isEmpty ? '' : ' · case ${(i['caseIds'] as List).join(', ')}'}',
                ),
                isThreeLine: true,
                trailing: Wrap(
                  spacing: Gap.xs,
                  direction: Axis.vertical,
                  crossAxisAlignment: WrapCrossAlignment.end,
                  children: [
                    StatusChip(
                      '${i['triageStatus']}'.replaceAll('_', ' '),
                      tone: statusTone('${i['triageStatus']}'),
                    ),
                    if (i['overdue'] == true)
                      const StatusChip(
                        'overdue (demo target)',
                        tone: Tone.danger,
                      ),
                  ],
                ),
                onTap: () async {
                  await showDialog<void>(
                    context: context,
                    builder: (_) => TriageDialog(
                      source: '${i['source']}',
                      id: '${i['id']}',
                      item: i,
                    ),
                  );
                  _load();
                },
              ),
            ),
          if (_res != null && total > 25)
            Row(
              children: [
                TextButton(
                  onPressed: _page > 1
                      ? () {
                          setState(() => _page--);
                          _load();
                        }
                      : null,
                  child: const Text('Previous'),
                ),
                Text('Page $_page of ${(total / 25).ceil()}'),
                TextButton(
                  onPressed: _page * 25 < total
                      ? () {
                          setState(() => _page++);
                          _load();
                        }
                      : null,
                  child: const Text('Next'),
                ),
              ],
            ),
        ],
      ],
    );
  }
}

class TriageDialog extends ConsumerStatefulWidget {
  const TriageDialog({
    super.key,
    required this.source,
    required this.id,
    required this.item,
  });
  final String source;
  final String id;
  final Json item;
  @override
  ConsumerState<TriageDialog> createState() => _TriageDialogState();
}

class _TriageDialogState extends ConsumerState<TriageDialog> {
  late Json _item = widget.item;
  final _reason = TextEditingController();
  Object? _error;
  bool _busy = false;
  int _rev = 0;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _act(String action, {String? assignee}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await ref.read(surveillanceRepositoryProvider).triageAction({
        'clientRequestId': newRequestId('tri'),
        'source': widget.source,
        'id': widget.id,
        'action': action,
        if (action == 'note')
          'text': _reason.text.trim()
        else
          'reason': _reason.text.trim().isEmpty ? null : _reason.text.trim(),
        'assigneeUid': ?assignee,
      });
      if (mounted) {
        setState(() {
          _item = {
            ..._item,
            'triageStatus': r['triageStatus'],
            if (r['triage'] is Json)
              'assignee': (r['triage'] as Json)['assignee'],
          };
          _reason.clear();
          _rev++;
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
    final repo = ref.read(surveillanceRepositoryProvider);
    final cases = (_item['caseIds'] as List?) ?? const [];
    return AlertDialog(
      title: Text('${_item['evidenceLabel']} · ${widget.id}'),
      content: SizedBox(
        width: 640,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('${_item['title']}'),
              const SizedBox(height: Gap.xs),
              Wrap(
                spacing: Gap.sm,
                runSpacing: Gap.xs,
                children: [
                  StatusChip(
                    '${_item['triageStatus']}'.replaceAll('_', ' '),
                    tone: statusTone('${_item['triageStatus']}'),
                  ),
                  StatusChip(
                    'severity ${_item['severity']}',
                    tone: severityTone('${_item['severity']}'),
                  ),
                  StatusChip(
                    'review target ${t(_item['deadlineAt'])}',
                    tone: Tone.neutral,
                  ),
                  if (_item['assignee'] != null)
                    StatusChip(
                      'reviewer ${(_item['assignee'] as Json)['label']}',
                      tone: Tone.info,
                    ),
                ],
              ),
              Text(
                'Organisations: ${(_item['organizationIds'] as List?)?.join(', ')} · states: '
                '${(_item['stateCodes'] as List?)?.join(', ')}'
                '${_item['shipmentId'] == null ? '' : ' · shipment ${_item['shipmentId']}'}',
              ),
              if ((_item['linkedRecords'] as List?)?.isNotEmpty == true)
                Text(
                  'Linked evidence (same underlying incident, not independent incidents): '
                  '${(_item['linkedRecords'] as List).join(', ')}',
                  style: const TextStyle(color: AppColors.info),
                ),
              for (final c in cases)
                TextButton(
                  onPressed: () {
                    Navigator.pop(context);
                    context.go('/regulator/investigations/$c');
                  },
                  child: Text('Open investigation $c'),
                ),
              const Divider(),
              TextField(
                key: const Key('triage-reason'),
                controller: _reason,
                decoration: const InputDecoration(
                  labelText:
                      'Reason / note (required for no action, resolve, reopen)',
                ),
                maxLines: 2,
              ),
              const SizedBox(height: Gap.sm),
              Wrap(
                spacing: Gap.sm,
                runSpacing: Gap.sm,
                children: [
                  for (final (a, label) in const [
                    ('acknowledge', 'Acknowledge'),
                    ('start_review', 'Start review'),
                    ('no_action', 'Reviewed – no action'),
                    ('resolve', 'Resolve'),
                    ('reopen', 'Reopen'),
                    ('note', 'Add note'),
                  ])
                    OutlinedButton(
                      key: Key('triage-act-$a'),
                      onPressed: _busy ? null : () => _act(a),
                      child: Text(label),
                    ),
                  OutlinedButton.icon(
                    key: const Key('triage-classify'),
                    onPressed: _busy
                        ? null
                        : () async {
                            final v = await askForm(
                              context,
                              title: 'Classify for compliance (policy 1.1)',
                              intro:
                                  'Documents your review. Only a false alarm, a confirmed duplicate or an '
                                  'infrastructure interruption removes the compliance deduction; every other outcome '
                                  'keeps the recorded event. The alert itself is never changed.',
                              fields: [
                                (
                                  'reason',
                                  'Reason and evidence (required)',
                                  null,
                                ),
                                (
                                  'duplicateOf',
                                  'Duplicate of (record ID, only for duplicates)',
                                  null,
                                ),
                              ],
                              confirm: 'Save classification',
                              choices: {
                                'classification': (
                                  'Classification',
                                  [
                                    for (final e
                                        in reviewClassifications.entries)
                                      (e.key, e.value),
                                  ],
                                ),
                              },
                            );
                            if (v == null || !context.mounted) return;
                            if (await runAction(
                              context,
                              () => repo.triageAction({
                                'clientRequestId': newRequestId('cls'),
                                'source': widget.source,
                                'id': widget.id,
                                'action': 'classify',
                                'classification': v['classification'],
                                'reason': v['reason'],
                                if ((v['duplicateOf'] ?? '').isNotEmpty)
                                  'duplicateOf': v['duplicateOf'],
                              }),
                              done: 'Classification saved.',
                            )) {
                              setState(() => _rev++);
                            }
                          },
                    icon: const Icon(Icons.fact_check_outlined),
                    label: const Text('Classify for compliance'),
                  ),
                  OutlinedButton.icon(
                    key: const Key('triage-assign-me'),
                    onPressed: _busy
                        ? null
                        : () async {
                            final regs = await repo.regulators();
                            if (regs.isNotEmpty) {
                              await _act(
                                'assign',
                                assignee: '${regs.first['uid']}',
                              );
                            }
                          },
                    icon: const Icon(Icons.person_add_alt),
                    label: const Text('Assign reviewer'),
                  ),
                  FilledButton.icon(
                    key: const Key('triage-open-case'),
                    onPressed: _busy || cases.isNotEmpty
                        ? null
                        : () async {
                            final id = await showDialog<String>(
                              context: context,
                              builder: (_) => CreateCaseDialog(
                                alertIds: widget.source == 'alert'
                                    ? [widget.id]
                                    : const [],
                                findingIds: widget.source == 'finding'
                                    ? [widget.id]
                                    : const [],
                                suggestedTitle:
                                    '${_item['evidenceLabel']} – ${_item['shipmentId'] ?? widget.id}',
                              ),
                            );
                            if (id != null && context.mounted) {
                              Navigator.pop(context);
                              context.go('/regulator/investigations/$id');
                            }
                          },
                    icon: const Icon(Icons.gavel_outlined),
                    label: const Text('Open investigation'),
                  ),
                ],
              ),
              if (_error != null) FailureBox(error: _error!),
              const Divider(),
              const Text(
                'Review history (append-only)',
                style: TextStyle(fontWeight: FontWeight.w600),
              ),
              Loader<List<Json>>(
                key: ValueKey('hist-$_rev'),
                load: () => repo.triageHistory(widget.source, widget.id),
                builder: (h, _) => Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (h.isEmpty)
                      const Text(
                        'No review actions yet.',
                        style: TextStyle(color: AppColors.textMuted),
                      ),
                    for (final e in h)
                      Text(
                        '${t(e['at'])} · ${e['byLabel']} · ${e['action']}: ${e['fromStatus']} → ${e['toStatus']}'
                        '${e['reason'] == null ? '' : ' – ${e['reason']}'}',
                        style: const TextStyle(fontSize: 12),
                      ),
                  ],
                ),
              ),
            ],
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

// ============================================================================ Module V – reports
const reportKinds = <String, String>{
  'state_summary': 'State-wise surveillance summary',
  'alerts_findings': 'Alert and finding summary',
  'compliance': 'Organisation compliance summary',
  'investigations': 'Investigation status report',
  'investigation_timeline': 'Investigation timeline (one case)',
  'quality_holds': 'Quality-hold summary',
  'blockchain_integrity': 'Blockchain integrity summary',
  'inventory_reconciliation':
      'Inventory reconciliation (recorded loss dispositions)',
};

class ReportsView extends ConsumerStatefulWidget {
  const ReportsView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<ReportsView> createState() => _ReportsViewState();
}

class _ReportsViewState extends ConsumerState<ReportsView> {
  String _kind = 'state_summary';
  String _period = '30d';
  final _case = TextEditingController();
  Json? _preview;
  Object? _error;
  bool _busy = false;

  @override
  void dispose() {
    _case.dispose();
    super.dispose();
  }

  String? get _caseId => _kind == 'investigation_timeline'
      ? _case.text.trim().toUpperCase()
      : null;

  Future<void> _run(Future<void> Function() f) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await f();
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    final cols = ((_preview?['columns'] as List?) ?? const []).cast<String>();
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Local reports (CSV and printable PDF) with scope, period, generation time, evidence sources, coverage and '
          'limitations. Academic demonstration – not official CDSCO reports; no patient or prescription identifiers.',
      children: [
        if (!repo.supported)
          needsServer
        else ...[
          Wrap(
            spacing: Gap.sm,
            runSpacing: Gap.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              SizedBox(
                width: 300,
                child: DropdownButtonFormField<String>(
                  key: const Key('report-kind'),
                  isExpanded: true,
                  initialValue: _kind,
                  decoration: const InputDecoration(labelText: 'Report'),
                  items: [
                    for (final e in reportKinds.entries)
                      DropdownMenuItem(value: e.key, child: Text(e.value)),
                  ],
                  onChanged: (v) => setState(() {
                    _kind = v!;
                    _preview = null;
                  }),
                ),
              ),
              SizedBox(
                width: 170,
                child: DropdownButtonFormField<String>(
                  isExpanded: true,
                  initialValue: _period,
                  decoration: const InputDecoration(labelText: 'Period'),
                  items: [
                    for (final e in periods.entries)
                      DropdownMenuItem(value: e.key, child: Text(e.value)),
                  ],
                  onChanged: (v) => setState(() => _period = v!),
                ),
              ),
              if (_kind == 'investigation_timeline')
                SizedBox(
                  width: 160,
                  child: TextField(
                    controller: _case,
                    decoration: const InputDecoration(labelText: 'Case ID'),
                  ),
                ),
              FilledButton(
                key: const Key('report-preview'),
                onPressed: _busy
                    ? null
                    : () => _run(() async {
                        final p = await repo.report(
                          _kind,
                          period: _period,
                          caseId: _caseId,
                        );
                        if (mounted) setState(() => _preview = p);
                      }),
                child: const Text('Preview'),
              ),
              for (final f in const ['csv', 'pdf'])
                OutlinedButton.icon(
                  key: Key('report-$f'),
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          final file = await repo.reportFile(
                            _kind,
                            f,
                            period: _period,
                            caseId: _caseId,
                          );
                          await saveDownloadedFile(file);
                        }),
                  icon: const Icon(Icons.download),
                  label: Text(f.toUpperCase()),
                ),
            ],
          ),
          if (_busy) const LinearProgressIndicator(),
          if (_error != null) FailureBox(error: _error!),
          if (_preview != null)
            InfoCard(
              key: const Key('report-preview-card'),
              title: '${_preview!['title']}',
              children: [
                Text(
                  '${_preview!['label']}',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                Text(
                  'Generated ${t(_preview!['generatedAt'])} · ${_preview!['coverage']}',
                ),
                Text(
                  'Sources: ${(_preview!['sources'] as List).join(', ')}',
                  style: const TextStyle(fontSize: 12),
                ),
                Text(
                  'Limitations: ${(_preview!['limitations'] as List).join(' ')}',
                  style: const TextStyle(fontSize: 12),
                ),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: DataTable(
                    headingRowHeight: 32,
                    dataRowMinHeight: 26,
                    dataRowMaxHeight: 34,
                    columns: [for (final c in cols) DataColumn(label: Text(c))],
                    rows: [
                      for (final r in jlist(_preview!['rows']).take(50))
                        DataRow(
                          cells: [
                            for (final c in cols)
                              DataCell(
                                Text(
                                  r[c] is List
                                      ? (r[c] as List).join(', ')
                                      : '${r[c] ?? ''}',
                                ),
                              ),
                          ],
                        ),
                    ],
                  ),
                ),
                Text(
                  '${_preview!['rowCount']} rows (preview shows up to 50; CSV contains all).',
                  style: const TextStyle(
                    fontSize: 12,
                    color: AppColors.textMuted,
                  ),
                ),
              ],
            ),
        ],
      ],
    );
  }
}

// ============================================================================ Module L – organisation / driver inbox
class RegulatorRequestsView extends ConsumerStatefulWidget {
  const RegulatorRequestsView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<RegulatorRequestsView> createState() => _RequestsState();
}

class _RequestsState extends ConsumerState<RegulatorRequestsView> {
  int _rev = 0;
  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(surveillanceRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Requests for clarification and decisions the demo regulator shared with you. Academic demonstration – '
          'not an official regulatory communication.',
      children: [
        if (!repo.supported)
          needsServer
        else
          Loader<Json>(
            key: ValueKey('inbox-$_rev'),
            load: repo.myRequests,
            builder: (m, reload) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                InfoCard(
                  title: 'Clarification requests',
                  children: [
                    if (jlist(m['requests']).isEmpty)
                      const Text(
                        'No requests from the regulator.',
                        style: TextStyle(color: AppColors.textMuted),
                      ),
                    for (final r in jlist(m['requests']))
                      _RequestTile(r: r, onDone: () => setState(() => _rev++)),
                  ],
                ),
                InfoCard(
                  title: 'Decisions shared with you',
                  children: [
                    if (jlist(m['decisions']).isEmpty)
                      const Text(
                        'No decisions shared with you.',
                        style: TextStyle(color: AppColors.textMuted),
                      ),
                    for (final d in jlist(m['decisions']))
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: const Icon(Icons.gavel_outlined),
                        title: Text('${d['label']} (${d['id']})'),
                        subtitle: Text(
                          '${d['message'] ?? d['reason']}\n${(d['effects'] as List?)?.join(' ') ?? ''} · ${t(d['at'])} · '
                          'demo decision, not official',
                        ),
                        isThreeLine: true,
                      ),
                  ],
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class _RequestTile extends ConsumerStatefulWidget {
  const _RequestTile({required this.r, required this.onDone});
  final Json r;
  final VoidCallback onDone;
  @override
  ConsumerState<_RequestTile> createState() => _RequestTileState();
}

class _RequestTileState extends ConsumerState<_RequestTile> {
  final _text = TextEditingController();
  final _docs = TextEditingController();
  Object? _error;
  bool _busy = false;

  @override
  void dispose() {
    _text.dispose();
    _docs.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.r;
    final open =
        r['status'] == 'requested' ||
        r['status'] == 'further_information_requested';
    return Card(
      key: Key('request-${r['id']}'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: Gap.sm,
              children: [
                Text(
                  '${r['id']}',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                StatusChip(
                  '${r['status']}'.replaceAll('_', ' '),
                  tone: open ? Tone.warning : Tone.success,
                ),
                StatusChip('reply by ${t(r['dueAt'])}', tone: Tone.neutral),
              ],
            ),
            const SizedBox(height: Gap.xs),
            Text('${r['question']}'),
            if ((r['refs'] as List?)?.isNotEmpty == true)
              Text('Records: ${(r['refs'] as List).join(', ')}'),
            for (final v in jlist(r['reviews']))
              Text(
                'Regulator: ${v['outcome']} – ${v['remarks']}',
                style: const TextStyle(color: AppColors.info),
              ),
            for (final a in jlist(r['responses']))
              Text(
                'Your answer #${a['n']} (${t(a['at'])}): ${a['text']}'
                '${(a['documentIds'] as List).isEmpty ? '' : ' · documents ${(a['documentIds'] as List).join(', ')}'}',
              ),
            if (open) ...[
              TextField(
                key: Key('respond-text-${r['id']}'),
                controller: _text,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Your written explanation',
                ),
              ),
              TextField(
                key: Key('respond-docs-${r['id']}'),
                controller: _docs,
                decoration: const InputDecoration(
                  labelText: 'Optional: IDs of your uploaded supporting documents (e.g. DOC-21)',
                  helperText: 'Upload fictional supporting files first under Certificates / Licence.',
                ),
              ),
              const SizedBox(height: Gap.sm),
              FilledButton(
                key: Key('respond-${r['id']}'),
                onPressed: _busy
                    ? null
                    : () async {
                        setState(() {
                          _busy = true;
                          _error = null;
                        });
                        try {
                          await ref
                              .read(surveillanceRepositoryProvider)
                              .respond('${r['id']}', {
                                'clientRequestId': newRequestId('resp'),
                                'text': _text.text.trim(),
                                'documentIds': [
                                  for (final d in _docs.text.split(
                                    RegExp(r'[,\s]+'),
                                  ))
                                    if (d.trim().isNotEmpty)
                                      d.trim().toUpperCase(),
                                ],
                              });
                          widget.onDone();
                        } catch (e) {
                          if (mounted) setState(() => _error = e);
                        } finally {
                          if (mounted) setState(() => _busy = false);
                        }
                      },
                child: const Text('Send response'),
              ),
            ],
            if (_error != null) FailureBox(error: _error!),
          ],
        ),
      ),
    );
  }
}
