import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/file_actions.dart';
import '../../core/tokens.dart';
import '../../models/json_codec.dart';
import '../../repositories/admin_repository.dart';
import '../../repositories/intel_repository.dart' show jlist;
import '../../repositories/providers.dart' show sessionProvider;
import '../../models/enums.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';
import '../modules/stock_views.dart' show ProductsView;
import '../surveillance/surveillance_views.dart'
    show InfoCard, Loader, newRequestId, t;

// Stage 11 – administration (Modules B, C, D, E, F, G, H, P). Every record comes from the local server; Mock mode
// says "Needs the local server". Beginners see what to do next (setup checklist, plain status labels).

const adminNeedsServer = MessageBox(
  tone: Tone.info,
  title: 'Needs the local server',
  message:
      'Products, trading partners, facility / truck settings and the synthetic registry are managed by the local '
      r'server. Start the app with scripts\start-all.ps1 (Emulator/API mode). Mock mode never invents them.',
);

String plural(num n, String one, [String? many]) =>
    '$n ${n == 1 ? one : (many ?? '${one}s')}';

Tone productTone(String? s) => switch (s) {
  'active' || null => Tone.success,
  'draft' => Tone.warning,
  _ => Tone.neutral,
};

const productStatusLabels = {
  'draft': 'Draft – not usable yet',
  'active': 'Active',
  'retired': 'Retired – no new batches',
};

const linkRequestTone = {
  'requested': Tone.warning,
  'counterparty_accepted': Tone.info,
  'authorized': Tone.success,
  'declined': Tone.neutral,
  'rejected': Tone.danger,
  'withdrawn': Tone.neutral,
};

/// Runs an action, shows a snack bar with the result or the error message.
Future<bool> runAction(
  BuildContext context,
  Future<Object?> Function() action, {
  String? done,
}) async {
  final messenger = ScaffoldMessenger.of(context);
  try {
    await action();
    if (done != null) messenger.showSnackBar(SnackBar(content: Text(done)));
    return true;
  } catch (e) {
    messenger.showSnackBar(
      SnackBar(
        content: Text(failureText(e)),
        backgroundColor: AppColors.danger,
      ),
    );
    return false;
  }
}

String failureText(Object e) {
  final s = e.toString();
  return s.startsWith('AppFailure') || s.contains('Exception')
      ? s.replaceFirst(RegExp(r'^[A-Za-z]+(Failure|Exception)[:(]? ?'), '')
      : s;
}

/// A text field + (optional) dropdowns in a confirmation dialog. Returns the values or null when cancelled.
Future<Map<String, String>?> askForm(
  BuildContext context, {
  required String title,
  String? intro,
  required List<(String key, String label, String? initial)> fields,
  String confirm = 'Save',
  Map<String, (String label, List<(String value, String text)>)> choices =
      const {},
}) async {
  final ctrl = {
    for (final f in fields) f.$1: TextEditingController(text: f.$3),
  };
  final picked = <String, String>{
    for (final c in choices.entries)
      if (c.value.$2.isNotEmpty) c.key: c.value.$2.first.$1,
  };
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setS) => AlertDialog(
        title: Text(title),
        content: SizedBox(
          width: 480,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (intro != null) ...[
                  Text(intro),
                  const SizedBox(height: Gap.sm),
                ],
                for (final c in choices.entries)
                  Padding(
                    padding: const EdgeInsets.only(bottom: Gap.sm),
                    child: DropdownButtonFormField<String>(
                      initialValue: picked[c.key],
                      isExpanded: true,
                      decoration: InputDecoration(labelText: c.value.$1),
                      items: [
                        for (final o in c.value.$2)
                          DropdownMenuItem(
                            value: o.$1,
                            child: Text(o.$2, overflow: TextOverflow.ellipsis),
                          ),
                      ],
                      onChanged: (v) => setS(() => picked[c.key] = v ?? ''),
                    ),
                  ),
                for (final f in fields)
                  Padding(
                    padding: const EdgeInsets.only(bottom: Gap.sm),
                    child: TextField(
                      controller: ctrl[f.$1],
                      decoration: InputDecoration(labelText: f.$2),
                    ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(confirm),
          ),
        ],
      ),
    ),
  );
  final out = ok == true
      ? {for (final e in ctrl.entries) e.key: e.value.text.trim(), ...picked}
      : null;
  for (final c in ctrl.values) {
    c.dispose();
  }
  return out;
}

// ============================================================================ Module B – setup checklist
class SetupChecklistCard extends ConsumerWidget {
  const SetupChecklistCard({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.watch(adminRepositoryProvider);
    if (!repo.supported) return const SizedBox.shrink();
    return FutureBuilder<Json>(
      future: repo.checklist(),
      builder: (context, snap) {
        final d = snap.data;
        if (d == null || d['complete'] == true) return const SizedBox.shrink();
        final items = jlist(d['items']);
        final next = d['next'] as Json?;
        return Card(
          key: const Key('setup-checklist'),
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Finish your setup (${d['done']} of ${d['total']} done)',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: Gap.xs),
                LinearProgressIndicator(
                  value: (d['total'] as int) == 0
                      ? 1
                      : (d['done'] as int) / (d['total'] as int),
                ),
                const SizedBox(height: Gap.sm),
                for (final i in items)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      i['done'] == true
                          ? Icons.check_circle
                          : Icons.radio_button_unchecked,
                      color: i['done'] == true
                          ? AppColors.success
                          : AppColors.textMuted,
                    ),
                    title: Text('${i['label']}'),
                    subtitle: i['done'] == true ? null : Text('${i['hint']}'),
                    onTap: () => context.go('${i['route']}'),
                  ),
                if (next != null)
                  Align(
                    alignment: Alignment.centerRight,
                    child: FilledButton.icon(
                      onPressed: () => context.go('${next['route']}'),
                      icon: const Icon(Icons.arrow_forward),
                      label: Text('Next: ${next['label']}'),
                    ),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }
}

// ============================================================================ Modules D / E – product catalogue
class CatalogueView extends ConsumerStatefulWidget {
  const CatalogueView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<CatalogueView> createState() => _CatalogueState();
}

class _CatalogueState extends ConsumerState<CatalogueView> {
  int _rev = 0;
  String _q = '';
  String? _status;

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(adminRepositoryProvider);
    // Mock mode keeps the offline Stage 1/2 product list (no server-side catalogue there).
    if (!repo.supported) {
      return ProductsView(module: widget.module, canEdit: true);
    }
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Your fictional product catalogue. A new product starts as a draft; activate it to manufacture batches. '
          'Every specification change becomes a new version – existing batches keep the version they were made '
          'with. No dosage advice is stored.',
      children: [
        if (!repo.supported)
          adminNeedsServer
        else
          Loader<Json>(
            key: ValueKey('cat-$_rev-$_q-$_status'),
            load: () =>
                repo.products(status: _status, q: _q.isEmpty ? null : _q),
            builder: (d, reload) {
              final items = jlist(d['items']);
              final elig = d['eligibility'] as Json?;
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (elig != null && elig['eligible'] != true)
                    MessageBox(
                      tone: Tone.warning,
                      title: 'Activation needs the manufacturing eligibility',
                      message: jlist(elig['checks'])
                          .where((c) => c['passed'] != true)
                          .map((c) => '• ${c['label']}')
                          .join('\n'),
                    ),
                  Wrap(
                    spacing: Gap.sm,
                    runSpacing: Gap.sm,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      SizedBox(
                        width: 260,
                        child: TextField(
                          decoration: const InputDecoration(
                            prefixIcon: Icon(Icons.search),
                            labelText: 'Search name, ID or code',
                          ),
                          onSubmitted: (v) => setState(() => _q = v.trim()),
                        ),
                      ),
                      for (final s in const [
                        null,
                        'draft',
                        'active',
                        'retired',
                      ])
                        ChoiceChip(
                          label: Text(
                            s == null
                                ? 'All'
                                : productStatusLabels[s]!.split(' –').first,
                          ),
                          selected: _status == s,
                          onSelected: (_) => setState(() => _status = s),
                        ),
                      FilledButton.icon(
                        key: const Key('product-create'),
                        onPressed: () async {
                          final ok = await showDialog<bool>(
                            context: context,
                            builder: (_) => ProductFormDialog(catalogue: d),
                          );
                          if (ok == true) setState(() => _rev++);
                        },
                        icon: const Icon(Icons.add),
                        label: const Text('New product'),
                      ),
                    ],
                  ),
                  const SizedBox(height: Gap.md),
                  if (items.isEmpty)
                    const MessageBox(
                      tone: Tone.info,
                      title: 'No products yet',
                      message:
                          'Create your first fictional product with “New product”, then activate it. Batches can only '
                          'be made from active products.',
                    ),
                  for (final p in items)
                    Card(
                      child: ListTile(
                        key: Key('product-${p['id']}'),
                        title: Text('${p['name']} · ${p['strength']}'),
                        subtitle: Text(
                          '${p['id']}${p['productCode'] == null ? '' : ' · ${p['productCode']}'} · ${p['form']} · '
                          '${p['unitsPerCarton'] == null ? 'packaging chosen per batch' : '${p['unitsPerCarton']} units / carton'} · '
                          '${p['specVersion'] == null ? 'seeded (before versioning)' : 'spec v${p['specVersion']}'} · '
                          '${plural(p['batchCount'] as int? ?? 0, 'batch', 'batches')}',
                        ),
                        trailing: StatusChip(
                          productStatusLabels[p['status']] ?? '${p['status']}',
                          tone: productTone(p['status'] as String?),
                        ),
                        onTap: () async {
                          await showDialog<void>(
                            context: context,
                            builder: (_) => ProductDetailDialog(
                              id: '${p['id']}',
                              catalogue: d,
                            ),
                          );
                          setState(() => _rev++);
                        },
                      ),
                    ),
                ],
              );
            },
          ),
      ],
    );
  }
}

class ProductFormDialog extends ConsumerStatefulWidget {
  const ProductFormDialog({super.key, required this.catalogue, this.product});
  final Json catalogue;
  final Json? product;
  @override
  ConsumerState<ProductFormDialog> createState() => _ProductFormState();
}

class _ProductFormState extends ConsumerState<ProductFormDialog> {
  late final Json? p = widget.product;
  late final _code = TextEditingController(text: p?['productCode'] as String?);
  late final _name = TextEditingController(text: p?['name'] as String?);
  late final _strength = TextEditingController(text: p?['strength'] as String?);
  late final _category = TextEditingController(text: p?['category'] as String?);
  late final _upc = TextEditingController(
    text: '${p?['unitsPerCarton'] ?? ''}',
  );
  late final _shelf = TextEditingController(
    text: '${p?['shelfLifeDays'] ?? 730}',
  );
  final _reason = TextEditingController();
  late String _form =
      (p?['form'] as String?) ?? '${(widget.catalogue['forms'] as List).first}';
  late String _profile = (p?['storageProfileId'] as String?) ?? 'SP-AMB';
  late bool _rx = (p?['prescriptionRequired'] as bool?) ?? true;
  Object? _error;
  bool _busy = false;

  @override
  void dispose() {
    for (final c in [
      _code,
      _name,
      _strength,
      _category,
      _upc,
      _shelf,
      _reason,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    final repo = ref.read(adminRepositoryProvider);
    final body = <String, Object?>{
      'clientRequestId': newRequestId('prd'),
      'name': _name.text.trim(),
      'strength': _strength.text.trim(),
      'form': _form,
      'category': _category.text.trim(),
      'unitsPerCarton': int.tryParse(_upc.text.trim()) ?? -1,
      'storageProfileId': _profile,
      'shelfLifeDays': int.tryParse(_shelf.text.trim()) ?? -1,
      'prescriptionRequired': _rx,
    };
    try {
      if (p == null) {
        await repo.createProduct({...body, 'productCode': _code.text.trim()});
      } else {
        await repo.updateProduct('${p!['id']}', {
          ...body,
          'reason': _reason.text.trim(),
        });
      }
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final profiles = jlist(widget.catalogue['storageProfiles']);
    return AlertDialog(
      title: Text(
        p == null
            ? 'New fictional product'
            : 'Change specification of ${p!['id']}',
      ),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (p != null)
                const MessageBox(
                  tone: Tone.info,
                  message:
                      'Saving creates a new specification version. Batches already made keep their original '
                      'version, quantities and storage requirements.',
                ),
              if (p == null)
                TextField(
                  key: const Key('product-code'),
                  controller: _code,
                  decoration: const InputDecoration(
                    labelText: 'Fictional product code (e.g. DEMO-PRD-101)',
                  ),
                ),
              TextField(
                key: const Key('product-name'),
                controller: _name,
                decoration: const InputDecoration(labelText: 'Product name'),
              ),
              TextField(
                key: const Key('product-strength'),
                controller: _strength,
                decoration: const InputDecoration(
                  labelText: 'Strength (label only, e.g. 25 mg)',
                ),
              ),
              DropdownButtonFormField<String>(
                initialValue: _form,
                decoration: const InputDecoration(labelText: 'Form'),
                items: [
                  for (final f in widget.catalogue['forms'] as List)
                    DropdownMenuItem(value: '$f', child: Text('$f')),
                ],
                onChanged: (v) => setState(() => _form = v ?? _form),
              ),
              TextField(
                key: const Key('product-category'),
                controller: _category,
                decoration: const InputDecoration(
                  labelText: 'Category (fictional)',
                ),
              ),
              TextField(
                key: const Key('product-upc'),
                controller: _upc,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  labelText: 'Units per carton',
                ),
              ),
              DropdownButtonFormField<String>(
                initialValue: _profile,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Storage profile'),
                items: [
                  for (final sp in profiles)
                    DropdownMenuItem(
                      value: '${sp['id']}',
                      child: Text(
                        '${sp['label']}',
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: (v) => setState(() => _profile = v ?? _profile),
              ),
              TextField(
                key: const Key('product-shelf'),
                controller: _shelf,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(
                  labelText: 'Shelf life (days)',
                ),
              ),
              SwitchListTile(
                value: _rx,
                contentPadding: EdgeInsets.zero,
                title: const Text('Prescription required (fictional rule)'),
                onChanged: (v) => setState(() => _rx = v),
              ),
              if (p != null)
                TextField(
                  key: const Key('product-reason'),
                  controller: _reason,
                  decoration: const InputDecoration(
                    labelText: 'Why does the specification change? (required)',
                  ),
                ),
              if (_error != null) FailureBox(error: _error!),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.pop(context, false),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('product-save'),
          onPressed: _busy ? null : _save,
          child: Text(p == null ? 'Create draft' : 'Save new version'),
        ),
      ],
    );
  }
}

class ProductDetailDialog extends ConsumerStatefulWidget {
  const ProductDetailDialog({
    super.key,
    required this.id,
    required this.catalogue,
  });
  final String id;
  final Json catalogue;
  @override
  ConsumerState<ProductDetailDialog> createState() => _ProductDetailState();
}

class _ProductDetailState extends ConsumerState<ProductDetailDialog> {
  int _rev = 0;
  @override
  Widget build(BuildContext context) {
    final repo = ref.read(adminRepositoryProvider);
    return AlertDialog(
      title: Text('Product ${widget.id}'),
      content: SizedBox(
        width: 640,
        child: SingleChildScrollView(
          child: Loader<Json>(
            key: ValueKey('pd-$_rev'),
            load: () => repo.product(widget.id),
            builder: (p, _) {
              final status = p['status'] as String?;
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${p['name']} · ${p['strength']} · ${p['form']}'),
                  const SizedBox(height: Gap.xs),
                  StatusChip(
                    productStatusLabels[status] ?? '$status',
                    tone: productTone(status),
                  ),
                  const SizedBox(height: Gap.sm),
                  Wrap(
                    spacing: Gap.sm,
                    children: [
                      if (status != 'retired')
                        OutlinedButton.icon(
                          onPressed: () async {
                            final ok = await showDialog<bool>(
                              context: context,
                              builder: (_) => ProductFormDialog(
                                catalogue: widget.catalogue,
                                product: p,
                              ),
                            );
                            if (ok == true) setState(() => _rev++);
                          },
                          icon: const Icon(Icons.edit_outlined),
                          label: const Text('Change specification'),
                        ),
                      if (status == 'draft')
                        FilledButton.icon(
                          key: const Key('product-activate'),
                          onPressed: () async {
                            if (await runAction(
                              context,
                              () => repo.productStatus(widget.id, {
                                'clientRequestId': newRequestId('pst'),
                                'status': 'active',
                              }),
                              done: 'Product activated.',
                            )) {
                              setState(() => _rev++);
                            }
                          },
                          icon: const Icon(Icons.check),
                          label: const Text('Activate'),
                        ),
                      if (status != 'retired')
                        OutlinedButton.icon(
                          onPressed: () async {
                            final v = await askForm(
                              context,
                              title: 'Retire ${widget.id}?',
                              intro:
                                  'No new batches can be made. Existing stock stays traceable and can still be '
                                  'distributed and dispensed.',
                              fields: [('reason', 'Reason (required)', null)],
                              confirm: 'Retire',
                            );
                            if (v == null || !context.mounted) return;
                            if (await runAction(
                              context,
                              () => repo.productStatus(widget.id, {
                                'clientRequestId': newRequestId('pst'),
                                'status': 'retired',
                                'reason': v['reason'],
                              }),
                              done: 'Product retired.',
                            )) {
                              setState(() => _rev++);
                            }
                          },
                          icon: const Icon(Icons.archive_outlined),
                          label: const Text('Retire'),
                        ),
                    ],
                  ),
                  const Divider(),
                  Text(
                    'Specification versions',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                  for (final v in jlist(p['versions']))
                    Text(
                      'v${v['version']} · ${t(v['createdAt'])} · ${v['unitsPerCarton']} units / carton · '
                      '${v['storageProfileId']} · shelf life ${v['shelfLifeDays']} d – ${v['reason']}',
                    ),
                  if (jlist(p['versions']).isEmpty)
                    const Text(
                      'Seeded before Stage 11 – no recorded versions.',
                    ),
                  const Divider(),
                  Text(
                    'Batches (${plural(jlist(p['batches']).length, 'batch', 'batches')})',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                  for (final b in jlist(p['batches']))
                    Text(
                      '${b['id']} · ${b['batchNumber']} · ${b['totalUnits']} units in ${plural(b['cartonCount'] as int? ?? 0, 'carton')}'
                      '${b['specVersion'] == null ? '' : ' · spec v${b['specVersion']}'} · ${b['status']}',
                    ),
                ],
              );
            },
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

// ============================================================================ Modules F / G / H – partners
class TradingPartnersView extends ConsumerStatefulWidget {
  const TradingPartnersView({
    super.key,
    required this.module,
    required this.role,
  });
  final NavModule module;
  final UserRole role;
  @override
  ConsumerState<TradingPartnersView> createState() => _PartnersState();
}

class _PartnersState extends ConsumerState<TradingPartnersView> {
  int _rev = 0;
  void _reload() => setState(() => _rev++);

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(adminRepositoryProvider);
    final isReg = widget.role == UserRole.regulator;
    return ModulePage(
      module: widget.module,
      operationalNote: isReg
          ? 'Trading relationships need the documented agreement of both organisations before you authorise them. '
                'Deactivating stops new orders; business accepted earlier continues.'
          : 'Who you may trade with. 1. Request a relationship 2. The other organisation accepts 3. The demo '
                'regulator authorises it. Deactivation stops new orders; accepted ones continue.',
      children: [
        if (!repo.supported)
          adminNeedsServer
        else ...[
          if (!isReg) _FacilityCard(rev: _rev, onChanged: _reload),
          Loader<Json>(
            key: ValueKey('links-$_rev'),
            load: repo.links,
            builder: (d, _) =>
                _LinksBody(data: d, isRegulator: isReg, onChanged: _reload),
          ),
        ],
      ],
    );
  }
}

class _FacilityCard extends ConsumerWidget {
  const _FacilityCard({required this.rev, required this.onChanged});
  final int rev;
  final VoidCallback onChanged;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.read(adminRepositoryProvider);
    return Loader<Json>(
      key: ValueKey('fac-$rev'),
      load: repo.myFacilities,
      builder: (d, _) {
        final states = jlist(d['states']);
        return InfoCard(
          title: 'My facility',
          children: [
            for (final f in jlist(d['items']))
              ListTile(
                key: Key('facility-${f['id']}'),
                contentPadding: EdgeInsets.zero,
                title: Text('${f['name']} (${f['id']})'),
                subtitle: Text(
                  '${f['city']}, ${f['stateCode']} · capacity ${f['capacityCartons']} cartons · '
                  '${f['coldStorage'] == true ? 'cold storage' : 'ambient storage only'} · ${f['status']}',
                ),
                trailing: OutlinedButton(
                  onPressed: () async {
                    final v = await askForm(
                      context,
                      title: 'Edit ${f['id']}',
                      intro:
                          'Only your own facility. Capacity cannot be lower than the cartons stored now; cold storage '
                          'cannot be switched off while cold-chain stock is here.',
                      fields: [
                        ('name', 'Facility name', '${f['name']}'),
                        ('city', 'City', '${f['city']}'),
                        (
                          'capacityCartons',
                          'Capacity (cartons)',
                          '${f['capacityCartons']}',
                        ),
                      ],
                      choices: {
                        'stateCode': (
                          'State / union territory',
                          [
                            (
                              '${f['stateCode']}',
                              '${f['stateCode']} (current)',
                            ),
                            for (final s in states)
                              ('${s['code']}', '${s['name']}'),
                          ],
                        ),
                        'coldStorage': (
                          'Storage capability',
                          f['coldStorage'] == true
                              ? [
                                  ('true', 'Cold storage available'),
                                  ('false', 'Ambient only'),
                                ]
                              : [
                                  ('false', 'Ambient only'),
                                  ('true', 'Cold storage available'),
                                ],
                        ),
                      },
                    );
                    if (v == null || !context.mounted) return;
                    if (await runAction(
                      context,
                      () => repo.updateFacility('${f['id']}', {
                        'clientRequestId': newRequestId('fac'),
                        'name': v['name'],
                        'city': v['city'],
                        'stateCode': v['stateCode'],
                        'capacityCartons': int.tryParse(
                          v['capacityCartons'] ?? '',
                        ),
                        'coldStorage': v['coldStorage'] == 'true',
                      }),
                      done: 'Facility saved.',
                    )) {
                      onChanged();
                    }
                  },
                  child: const Text('Edit'),
                ),
              ),
          ],
        );
      },
    );
  }
}

class _LinksBody extends ConsumerWidget {
  const _LinksBody({
    required this.data,
    required this.isRegulator,
    required this.onChanged,
  });
  final Json data;
  final bool isRegulator;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.read(adminRepositoryProvider);
    final links = jlist(data['links']);
    final reqs = jlist(data['requests']);
    final open = reqs
        .where(
          (r) =>
              r['status'] == 'requested' ||
              r['status'] == 'counterparty_accepted',
        )
        .toList();
    final allowed = (data['allowedPartnerTypes'] as Json?) ?? const {};
    final partnerTypes = {
      ...((allowed['sellTo'] as List?) ?? const []),
      ...((allowed['buyFrom'] as List?) ?? const []),
    }.map((e) => '$e').toList();

    Future<void> act(Json r, String action, {bool needsReason = false}) async {
      String? reason;
      if (needsReason) {
        final v = await askForm(
          context,
          title: '${action == 'authorize' ? 'Authorise' : 'Reject'} ${r['id']}',
          fields: [('reason', 'Reason (required)', null)],
          confirm: action == 'authorize' ? 'Authorise' : 'Reject',
        );
        if (v == null) return;
        reason = v['reason'];
      }
      if (!context.mounted) return;
      final (path, body) = switch (action) {
        'accept' || 'decline' => (
          'respond',
          {
            'decision': action,
            if (action == 'decline') 'note': 'Declined in the demo',
          },
        ),
        'withdraw' => ('withdraw', <String, Object?>{}),
        _ => ('authorize', {'decision': action, 'reason': reason}),
      };
      if (await runAction(
        context,
        () => repo.linkAction('${r['id']}', path, {
          'clientRequestId': newRequestId('slr'),
          ...body,
        }),
        done: 'Done.',
      )) {
        onChanged();
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (!isRegulator)
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.icon(
              key: const Key('link-request'),
              onPressed: partnerTypes.isEmpty
                  ? null
                  : () async {
                      final type = partnerTypes.length == 1
                          ? partnerTypes.first
                          : (await askForm(
                              context,
                              title: 'Request a trading relationship',
                              fields: const [],
                              confirm: 'Next',
                              choices: {
                                'type': (
                                  'Partner type',
                                  [for (final p in partnerTypes) (p, p)],
                                ),
                              },
                            ))?['type'];
                      if (type == null || !context.mounted) return;
                      final cands = await repo.candidates(type);
                      if (!context.mounted) return;
                      if (cands.isEmpty) {
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            content: Text(
                              'No approved $type organisation is registered yet.',
                            ),
                          ),
                        );
                        return;
                      }
                      final v = await askForm(
                        context,
                        title: 'Request a relationship with a $type',
                        intro:
                            'The other organisation must accept, then the demo regulator authorises it. Only '
                            'manufacturer → warehouse → distributor → pharmacy is supported.',
                        fields: [('note', 'Message (optional)', null)],
                        confirm: 'Send request',
                        choices: {
                          'org': (
                            'Organisation',
                            [
                              for (final c in cands)
                                (
                                  '${c['id']}',
                                  '${c['name']} (${c['id']}, ${c['stateCode']})',
                                ),
                            ],
                          ),
                        },
                      );
                      if (v == null || !context.mounted) return;
                      if (await runAction(
                        context,
                        () => repo.requestLink({
                          'clientRequestId': newRequestId('slq'),
                          'counterpartyOrgId': v['org'],
                          if ((v['note'] ?? '').isNotEmpty) 'note': v['note'],
                        }),
                        done: 'Request sent.',
                      )) {
                        onChanged();
                      }
                    },
              icon: const Icon(Icons.handshake_outlined),
              label: const Text('Request a trading relationship'),
            ),
          ),
        const SizedBox(height: Gap.md),
        InfoCard(
          title: isRegulator
              ? 'Requests (${open.length} open)'
              : 'Requests (${open.length} open)',
          children: [
            if (reqs.isEmpty) const Text('No requests yet.'),
            for (final r in reqs)
              ListTile(
                key: Key('slr-${r['id']}'),
                contentPadding: EdgeInsets.zero,
                title: Text(
                  '${r['id']} · ${(r['seller'] as Json)['name']} → ${(r['buyer'] as Json)['name']}',
                ),
                subtitle: Text(
                  '${r['label']} · requested ${t(r['createdAt'])}',
                ),
                trailing: Wrap(
                  spacing: Gap.xs,
                  children: [
                    StatusChip(
                      '${r['status']}'.replaceAll('_', ' '),
                      tone: linkRequestTone[r['status']] ?? Tone.neutral,
                    ),
                    if (isRegulator &&
                        r['status'] == 'counterparty_accepted') ...[
                      FilledButton(
                        key: Key('authorize-${r['id']}'),
                        onPressed: () => act(r, 'authorize', needsReason: true),
                        child: const Text('Authorise'),
                      ),
                      OutlinedButton(
                        onPressed: () => act(r, 'reject', needsReason: true),
                        child: const Text('Reject'),
                      ),
                    ],
                    if (!isRegulator &&
                        r['status'] == 'requested' &&
                        r['counterpartyOrgId'] != r['requestedByOrgId'] &&
                        _isCounterparty(ref, r)) ...[
                      FilledButton(
                        key: Key('accept-${r['id']}'),
                        onPressed: () => act(r, 'accept'),
                        child: const Text('Accept'),
                      ),
                      OutlinedButton(
                        onPressed: () => act(r, 'decline'),
                        child: const Text('Decline'),
                      ),
                    ],
                    if (!isRegulator &&
                        !_isCounterparty(ref, r) &&
                        (r['status'] == 'requested' ||
                            r['status'] == 'counterparty_accepted'))
                      OutlinedButton(
                        onPressed: () => act(r, 'withdraw'),
                        child: const Text('Withdraw'),
                      ),
                  ],
                ),
              ),
          ],
        ),
        InfoCard(
          title:
              'Trading relationships (${links.where((l) => l['active'] == true).length} active)',
          children: [
            if (links.isEmpty)
              const MessageBox(
                tone: Tone.info,
                title: 'No trading partners yet',
                message:
                    'You cannot order, dispatch or sell until a relationship is authorised. Use “Request a trading '
                    'relationship”.',
              ),
            for (final l in links)
              ListTile(
                key: Key('link-${l['id']}'),
                contentPadding: EdgeInsets.zero,
                title: Text(
                  '${(l['seller'] as Json)['name']} → ${(l['buyer'] as Json)['name']}',
                ),
                subtitle: Text(
                  '${l['id']} · ${l['active'] == true ? 'active' : 'inactive since ${t(l['deactivatedAt'])} – ${l['deactivationReason']}'}'
                  '${l['version'] == null ? ' · seeded demo link' : ' · version ${l['version']}'}',
                ),
                trailing: l['active'] == true
                    ? OutlinedButton(
                        onPressed: () async {
                          final v = await askForm(
                            context,
                            title: 'Deactivate ${l['id']}?',
                            intro:
                                'New orders and dispatches are refused. Orders accepted before, reservations and '
                                'trucks on the road continue – nothing is cancelled automatically.',
                            fields: [('reason', 'Reason (required)', null)],
                            confirm: 'Deactivate',
                          );
                          if (v == null || !context.mounted) return;
                          if (await runAction(
                            context,
                            () => repo.deactivateLink('${l['id']}', {
                              'clientRequestId': newRequestId('sld'),
                              'reason': v['reason'],
                            }),
                            done: 'Link deactivated.',
                          )) {
                            onChanged();
                          }
                        },
                        child: const Text('Deactivate'),
                      )
                    : const StatusChip('inactive', tone: Tone.neutral),
              ),
          ],
        ),
      ],
    );
  }

  bool _isCounterparty(WidgetRef ref, Json r) {
    final me = ref.read(currentOrgIdProvider);
    return me != null && r['counterpartyOrgId'] == me;
  }
}

/// The organisation of the signed-in user (null for drivers / regulator) – from the server-side profile.
final currentOrgIdProvider = Provider<String?>(
  (ref) => ref.watch(sessionProvider)?.organizationId,
);

// ============================================================================ Module C – synthetic registry
class RegistryAdminView extends ConsumerStatefulWidget {
  const RegistryAdminView({super.key, required this.module});
  final NavModule module;
  @override
  ConsumerState<RegistryAdminView> createState() => _RegistryState();
}

class _RegistryState extends ConsumerState<RegistryAdminView> {
  int _rev = 0;
  String _q = '';

  Future<void> _edit(Json? e, Json d) async {
    final repo = ref.read(adminRepositoryProvider);
    final v = await askForm(
      context,
      title: e == null ? 'New synthetic registry entry' : 'Revise ${e['id']}',
      intro:
          'Fictional entries only (reference starting with DEMO-, an authority name containing “Demo” or '
          '“fictional”). Organisations can never create or edit the entries their documents are compared with.',
      fields: [
        if (e == null) ('referenceNumber', 'Reference number (DEMO-…)', null),
        ('holderName', 'Holder name', e?['holderName'] as String?),
        (
          'holderReference',
          'Holder ID (organisation / driver, optional)',
          e?['holderReference'] as String?,
        ),
        (
          'issuingAuthority',
          'Fictional issuing authority',
          e?['registryName'] as String?,
        ),
        (
          'issuedAt',
          'Issue date (YYYY-MM-DD)',
          '${e?['issuedAt'] ?? ''}'.split('T').first,
        ),
        (
          'expiresAt',
          'Expiry date (YYYY-MM-DD)',
          '${e?['expiresAt'] ?? ''}'.split('T').first,
        ),
        if (e != null) ('reason', 'Reason for the revision (required)', null),
      ],
      choices: {
        if (e == null)
          'typeCode': (
            'Document category',
            [
              for (final x in d['types'] as List)
                ('$x', '$x'.replaceAll('_', ' ')),
            ],
          ),
        'registryStatus': (
          'Registry status',
          [
            for (final s in <String>{
              if (e != null) '${e['registryStatus']}',
              ...(d['statuses'] as List).map((x) => '$x'),
            })
              (s, s),
          ],
        ),
      },
    );
    if (v == null || !mounted) return;
    final body = {
      'clientRequestId': newRequestId('reg'),
      for (final k in v.keys)
        if ((v[k] ?? '').isNotEmpty) k: v[k],
    };
    if (await runAction(
      context,
      () => e == null
          ? repo.createRegistry(body)
          : repo.updateRegistry('${e['id']}', body),
      done: 'Registry entry saved.',
    )) {
      setState(() => _rev++);
    }
  }

  @override
  Widget build(BuildContext context) {
    final repo = ref.watch(adminRepositoryProvider);
    return ModulePage(
      module: widget.module,
      operationalNote:
          'Synthetic academic registry used by the OCR comparison. It is not a government register: a registry match '
          'is not a verification, and a demo acceptance of a document stays a separate human step.',
      children: [
        if (!repo.supported)
          adminNeedsServer
        else
          Loader<Json>(
            key: ValueKey('reg-$_rev-$_q'),
            load: () => repo.registry(q: _q.isEmpty ? null : _q),
            builder: (d, _) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Wrap(
                  spacing: Gap.sm,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    SizedBox(
                      width: 280,
                      child: TextField(
                        decoration: const InputDecoration(
                          prefixIcon: Icon(Icons.search),
                          labelText: 'Search reference, holder or ID',
                        ),
                        onSubmitted: (v) => setState(() => _q = v.trim()),
                      ),
                    ),
                    FilledButton.icon(
                      key: const Key('registry-create'),
                      onPressed: () => _edit(null, d),
                      icon: const Icon(Icons.add),
                      label: const Text('New entry'),
                    ),
                  ],
                ),
                const SizedBox(height: Gap.sm),
                Text(
                  '${plural(jlist(d['items']).length, 'entry', 'entries')} · ${d['label']}',
                ),
                for (final e in jlist(d['items']))
                  Card(
                    child: ListTile(
                      key: Key('registry-${e['id']}'),
                      title: Text(
                        '${e['referenceNumber']} · ${e['holderName']}',
                      ),
                      subtitle: Text(
                        '${e['id']} · ${'${e['typeCode']}'.replaceAll('_', ' ')} · ${e['registryStatus']} · valid '
                        '${t(e['issuedAt'])} – ${t(e['expiresAt'])}${e['revision'] == null ? '' : ' · revision ${e['revision']}'}',
                      ),
                      trailing: Wrap(
                        spacing: Gap.xs,
                        children: [
                          IconButton(
                            tooltip: 'Download a watermarked sample PDF',
                            icon: const Icon(Icons.picture_as_pdf_outlined),
                            onPressed: () => runAction(
                              context,
                              () async {
                                final f = await repo.registrySample(
                                  '${e['id']}',
                                );
                                await saveDownloadedFile(f);
                                return null;
                              },
                              done: 'Sample file downloaded (watermarked, fictional).',
                            ),
                          ),
                          IconButton(
                            tooltip: 'Revise',
                            icon: const Icon(Icons.edit_outlined),
                            onPressed: () => _edit(e, d),
                          ),
                        ],
                      ),
                    ),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}

// ============================================================================ Module F – driver truck
class TruckEditButton extends ConsumerWidget {
  const TruckEditButton({
    super.key,
    required this.truck,
    required this.onSaved,
  });
  final Json truck;
  final VoidCallback onSaved;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.watch(adminRepositoryProvider);
    if (!repo.supported) return const SizedBox.shrink();
    return OutlinedButton.icon(
      key: const Key('truck-edit'),
      onPressed: () async {
        final v = await askForm(
          context,
          title: 'Edit my truck',
          intro:
              'Capacity, refrigeration and registration can only change while no delivery is active. Editing never '
              'releases or assigns the truck.',
          fields: [
            ('vehicleType', 'Vehicle type', '${truck['vehicleType'] ?? ''}'),
            (
              'registrationNo',
              'Registration number (fictional)',
              '${truck['registrationNo'] ?? ''}',
            ),
            (
              'capacityCartons',
              'Capacity (cartons)',
              '${truck['capacityCartons'] ?? ''}',
            ),
          ],
          choices: {
            'refrigerated': (
              'Temperature control',
              truck['refrigerated'] == true
                  ? [('true', 'Refrigerated'), ('false', 'Not refrigerated')]
                  : [('false', 'Not refrigerated'), ('true', 'Refrigerated')],
            ),
          },
        );
        if (v == null || !context.mounted) return;
        if (await runAction(
          context,
          () => repo.updateTruck({
            'clientRequestId': newRequestId('trk'),
            'vehicleType': v['vehicleType'],
            'registrationNo': v['registrationNo'],
            'capacityCartons': int.tryParse(v['capacityCartons'] ?? ''),
            'refrigerated': v['refrigerated'] == 'true',
          }),
          done: 'Truck saved.',
        )) {
          onSaved();
        }
      },
      icon: const Icon(Icons.edit_outlined),
      label: const Text('Edit truck'),
    );
  }
}

// ============================================================================ Module P – compliance comparison
class ComplianceCompareCard extends ConsumerWidget {
  const ComplianceCompareCard({super.key, required this.orgId});
  final String orgId;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final repo = ref.watch(adminRepositoryProvider);
    if (!repo.supported) return const SizedBox.shrink();
    return Loader<Json>(
      key: ValueKey('cmp-$orgId'),
      load: () => repo.complianceCompare(orgId),
      builder: (d, reload) {
        final latest = (d['latest'] as Json?) ?? const {};
        final a = latest['demo-compliance-1.0'] as Json?;
        final b = latest['demo-compliance-1.1'] as Json?;
        String line(Json? x, String name) => x == null
            ? '$name: not assessed yet'
            : '$name: ${x['overallScore'] ?? 'not scored'} (${'${x['band'] ?? x['reliability']}'.replaceAll('_', ' ')}) · '
                  'coverage ${x['evidenceCoverage']} · ${t(x['assessedAt'])}';
        return InfoCard(
          key: const Key('compliance-compare'),
          title: 'Policy 1.0 and 1.1 side by side',
          trailing: FilledButton(
            onPressed: () async {
              if (await runAction(
                context,
                () => repo.assessCompliance(orgId),
                done:
                    'Assessed with policy 1.1 (a new record; history is kept).',
              )) {
                reload();
              }
            },
            child: const Text('Assess with 1.1'),
          ),
          children: [
            Text(line(a, 'Policy 1.0')),
            Text(line(b, 'Policy 1.1')),
            const SizedBox(height: Gap.xs),
            for (final x in (d['differences'] as List? ?? const []))
              Text('• $x', style: const TextStyle(color: AppColors.textMuted)),
            if (b != null)
              for (final n in jlist(b['reviewAdjustments']))
                Text(
                  '${n['alertId']}: ${'${n['action']}'.replaceAll('_', ' ')} – ${n['label'] ?? ''}',
                  style: const TextStyle(color: AppColors.textMuted),
                ),
            const SizedBox(height: Gap.xs),
            const Text(
              'Policy 1.1 keeps the same weights. Only a documented review classification (false alarm, confirmed '
              'duplicate, infrastructure interruption) removes a deduction; "reviewed – no action" does not erase a '
              'recorded event. Earlier assessments are never changed.',
              style: TextStyle(color: AppColors.textMuted),
            ),
          ],
        );
      },
    );
  }
}
