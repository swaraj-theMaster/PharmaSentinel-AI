import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/demo_clock.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../domain/batch_rules.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';

/// `/manufacturer/batches/new` – Module A.
class CreateBatchScreen extends ConsumerStatefulWidget {
  const CreateBatchScreen({super.key});

  @override
  ConsumerState<CreateBatchScreen> createState() => _CreateBatchScreenState();
}

class _CreateBatchScreenState extends ConsumerState<CreateBatchScreen> {
  static const _steps = ['Product & dates', 'Quantity & cartons', 'Review'];
  static const _step0Fields = {
    'productId',
    'batchNumber',
    'manufacturedOn',
    'expiresOn',
  };

  int _step = 0;
  String? _productId;
  final _batchNumber = TextEditingController();
  DateTime? _mfg = dateOnly(DemoClock.now);
  DateTime? _exp;
  final _total = TextEditingController();
  final _cartonCount = TextEditingController();
  List<TextEditingController> _cartons = [];
  Map<String, String> _errors = {};
  Object? _failure;
  bool _busy = false;
  bool _splitNotice = false;
  late String _requestId = newClientRequestId('batch');
  CreateBatchResponse? _result;

  @override
  void dispose() {
    _batchNumber.dispose();
    _total.dispose();
    _cartonCount.dispose();
    for (final c in _cartons) {
      c.dispose();
    }
    super.dispose();
  }

  int? get _totalUnits => int.tryParse(_total.text.trim());
  List<int> get _cartonUnits => [
    for (final c in _cartons) int.tryParse(c.text.trim()) ?? 0,
  ];

  Product? _product(ReferenceData refs) =>
      _productId == null ? null : refs.products[_productId];

  void _setCartonCount(int n) {
    for (final c in _cartons) {
      c.dispose();
    }
    final parts = splitEvenly(_totalUnits ?? 0, n);
    _cartons = [
      for (var i = 0; i < n; i++)
        TextEditingController(text: i < parts.length ? '${parts[i]}' : ''),
    ];
    _splitNotice = parts.isNotEmpty;
  }

  void _resplit() {
    final n = int.tryParse(_cartonCount.text.trim());
    if (n == null || n <= 0 || n > BatchLimits.maxCartons) return;
    setState(() => _setCartonCount(n));
  }

  Map<String, String> _validate(ReferenceData refs) => validateBatchFields(
    product: _product(refs),
    batchNumber: _batchNumber.text,
    manufacturedOn: _mfg,
    expiresOn: _exp,
    totalUnits: _totalUnits,
    cartonUnits: _cartonUnits,
    today: DemoClock.now,
  );

  void _next(ReferenceData refs) {
    final all = _validate(refs);
    final relevant = _step == 0
        ? {
            for (final e in all.entries)
              if (_step0Fields.contains(e.key)) e.key: e.value,
          }
        : all;
    if (_step == 1 &&
        (int.tryParse(_cartonCount.text.trim()) ?? 0) != _cartons.length) {
      relevant['cartonCount'] =
          'Press "Split evenly" after changing the number.';
    }
    setState(() {
      _errors = relevant;
      _failure = null;
      if (relevant.isEmpty) _step++;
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
        (repo, viewer) => repo.createBatch(
          viewer,
          CreateBatchRequest(
            clientRequestId: _requestId,
            productId: _productId ?? '',
            batchNumber: _batchNumber.text,
            manufacturedOn: _mfg!,
            expiresOn: _exp!,
            totalUnits: _totalUnits ?? 0,
            cartonUnits: _cartonUnits,
          ),
        ),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      // A rejected request changed nothing, so a retry may use a new key. If
      // the outcome is unknown (network error), keep the key: the server then
      // returns the original result instead of creating a second batch.
      if (!e.outcomeUnknown) _requestId = newClientRequestId('batch');
      if (!mounted) return;
      setState(() {
        _failure = e;
        _errors = e.fieldErrors;
        if (e.fieldErrors.keys.any(_step0Fields.contains)) {
          _step = 0;
        } else if (e.fieldErrors.isNotEmpty) {
          _step = 1;
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _startOver() {
    setState(() {
      _result = null;
      _step = 0;
      _batchNumber.clear();
      _total.clear();
      _cartonCount.clear();
      _setCartonCount(0);
      _splitNotice = false;
      _errors = {};
      _failure = null;
      _requestId = newClientRequestId('batch');
    });
  }

  @override
  Widget build(BuildContext context) {
    final refsValue = ref.watch(referenceDataProvider);
    final eligibility = ref.watch(batchEligibilityProvider);
    final orgId = ref.watch(viewerProvider)?.organizationId;
    return PageBody(
      children: [
        const BackLink(label: 'All batches', path: '/manufacturer/batches'),
        const PageHeader(
          title: 'Create a batch',
          subtitle: 'Register a new production batch. Each transport carton gets its own ID and QR identifier automatically.',
          badge: DemoTag(),
        ),
        DemoOperationNotice(
          text: ref.watch(appConfigProvider).isApi
              ? 'Working demo: the batch is saved through the local API in the Firestore emulator, so every signed-in session sees it and it survives a page reload. The server then anchors its creation and carton registration on the local blockchain (status on the batch page).'
              : 'Working demo: the batch is saved in this browser tab only and is visible to every demo account until you reset the demo or reload the page. Mock mode creates no blockchain record.',
        ),
        AsyncValueView<ReferenceData>(
          value: refsValue,
          builder: (refs) => AsyncValueView<EligibilityReport?>(
            value: eligibility,
            builder: (report) {
              if (_result != null) {
                return _ResultView(
                  result: _result!,
                  refs: refs,
                  onAnother: _startOver,
                );
              }
              if (report != null && !report.eligible) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const MessageBox(
                      tone: Tone.danger,
                      title: 'You cannot create batches yet',
                      message: 'Your organisation does not meet the demo eligibility policy below. Nothing can be created until it does.',
                    ),
                    const SizedBox(height: Gap.lg),
                    EligibilityCard(report: report),
                  ],
                );
              }
              final products = [
                for (final p in refs.products.values)
                  if (p.manufacturerId == orgId) p,
              ];
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  WorkflowSteps(steps: _steps, current: _step),
                  const SizedBox(height: Gap.lg),
                  if (_failure != null) ...[
                    FailureBox(error: _failure!),
                    const SizedBox(height: Gap.lg),
                  ],
                  switch (_step) {
                    0 => _productStep(refs, products, report),
                    1 => _cartonStep(refs),
                    _ => _reviewStep(refs),
                  },
                ],
              );
            },
          ),
        ),
      ],
    );
  }

  // ---------------------------------------------------------------- step 1

  Widget _productStep(
    ReferenceData refs,
    List<Product> products,
    EligibilityReport? report,
  ) {
    final product = _product(refs);
    final profile = product == null
        ? null
        : refs.storageProfiles[product.storageProfileId];
    final today = dateOnly(DemoClock.now);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Which product and when was it made?',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              DropdownButtonFormField<String>(
                key: const ValueKey('batch-product'),
                initialValue: _productId,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: 'Product',
                  helperText: 'Only your own registered products are listed.',
                  errorText: _errors['productId'],
                ),
                items: [
                  for (final p in products)
                    DropdownMenuItem(
                      value: p.id,
                      child: Text(
                        '${p.name} (${p.form})',
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: (v) => setState(() {
                  _productId = v;
                  final p = v == null ? null : refs.products[v];
                  if (p != null && _mfg != null && _exp == null) {
                    _exp = _mfg!.add(Duration(days: p.shelfLifeDays - 1));
                  }
                }),
              ),
              const SizedBox(height: Gap.lg),
              TextField(
                key: const ValueKey('batch-number'),
                controller: _batchNumber,
                textCapitalization: TextCapitalization.characters,
                inputFormatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9\-/]')),
                  LengthLimitingTextInputFormatter(
                    BatchLimits.maxBatchNumberLength,
                  ),
                ],
                decoration: InputDecoration(
                  labelText: 'Batch number',
                  hintText: 'e.g. TRM-2611-D',
                  helperText:
                      'As printed on the packs. Must be new for your company.',
                  errorText: _errors['batchNumber'],
                ),
              ),
              const SizedBox(height: Gap.lg),
              ResponsiveColumns(
                breakpoint: 560,
                left: [
                  DateField(
                    fieldKey: const ValueKey('batch-mfg'),
                    label: 'Manufacturing date',
                    value: _mfg,
                    firstDate: DateTime.utc(2024, 1, 1),
                    lastDate: today,
                    errorText: _errors['manufacturedOn'],
                    onChanged: (d) => setState(() => _mfg = d),
                  ),
                ],
                right: [
                  DateField(
                    fieldKey: const ValueKey('batch-exp'),
                    label: 'Expiry date',
                    value: _exp,
                    firstDate: today.add(const Duration(days: 1)),
                    lastDate: today.add(const Duration(days: 3650)),
                    errorText: _errors['expiresOn'],
                    helperText: product == null
                        ? null
                        : 'Shelf life: ${product.shelfLifeDays} days',
                    onChanged: (d) => setState(() => _exp = d),
                  ),
                ],
              ),
            ],
          ),
        ),
        if (product != null)
          Padding(
            padding: const EdgeInsets.only(top: Gap.lg),
            child: SectionCard(
              title: 'Storage requirements for this product',
              subtitle: 'Taken from the product record – they travel with every carton.',
              child: SummaryList(
                rows: [
                  ('Storage', profile?.label ?? product.storageProfileId),
                  ('Category', product.category),
                  ('Strength / form', '${product.strength} · ${product.form}'),
                  (
                    'Prescription',
                    product.prescriptionRequired ? 'Required' : 'Not required',
                  ),
                ],
              ),
            ),
          ),
        if (report != null)
          Padding(
            padding: const EdgeInsets.only(top: Gap.lg),
            child: EligibilityCard(report: report),
          ),
        const SizedBox(height: Gap.lg),
        StepButtons(onNext: () => _next(refs), nextLabel: 'Next: cartons'),
      ],
    );
  }

  // ---------------------------------------------------------------- step 2

  Widget _cartonStep(ReferenceData refs) {
    final total = _totalUnits ?? 0;
    final sum = _cartonUnits.fold(0, (s, u) => s + u);
    final matches = total > 0 && _cartons.isNotEmpty && sum == total;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'How many units, and in how many cartons?',
          subtitle: 'Units are single packs (e.g. strips or vials). Cartons are the sealed boxes that travel. A carton is never split later.',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              ResponsiveColumns(
                breakpoint: 560,
                left: [
                  TextField(
                    key: const ValueKey('batch-total'),
                    controller: _total,
                    keyboardType: TextInputType.number,
                    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                    decoration: InputDecoration(
                      labelText: 'Total medicine units',
                      hintText: 'e.g. 1000',
                      errorText: _errors['totalUnits'],
                    ),
                    onChanged: (_) => _resplit(),
                  ),
                ],
                right: [
                  TextField(
                    key: const ValueKey('batch-carton-count'),
                    controller: _cartonCount,
                    keyboardType: TextInputType.number,
                    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                    decoration: InputDecoration(
                      labelText: 'Number of transport cartons',
                      hintText: 'e.g. 10',
                      helperText: '1 to ${BatchLimits.maxCartons} cartons',
                      errorText: _errors['cartonCount'],
                    ),
                    onChanged: (_) => _resplit(),
                  ),
                ],
              ),
              const SizedBox(height: Gap.md),
              Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  onPressed: _resplit,
                  icon: const Icon(Icons.call_split),
                  label: const Text('Split evenly'),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: Gap.lg),
        SectionCard(
          title: 'Units in each carton',
          subtitle: _splitNotice
              ? 'Split evenly for you. You can change any carton – the total must still match.'
              : 'Enter the total and number of cartons above first.',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_cartons.isNotEmpty)
                Wrap(
                  spacing: Gap.md,
                  runSpacing: Gap.md,
                  children: [
                    for (var i = 0; i < _cartons.length; i++)
                      SizedBox(
                        width: 130,
                        child: TextField(
                          key: ValueKey('carton-units-$i'),
                          controller: _cartons[i],
                          keyboardType: TextInputType.number,
                          inputFormatters: [
                            FilteringTextInputFormatter.digitsOnly,
                          ],
                          decoration: InputDecoration(
                            labelText: 'Carton ${i + 1}',
                            suffixText: 'units',
                          ),
                          onChanged: (_) => setState(() {}),
                        ),
                      ),
                  ],
                ),
              const SizedBox(height: Gap.md),
              MessageBox(
                tone: matches
                    ? Tone.success
                    : (_cartons.isEmpty ? Tone.info : Tone.warning),
                message: _cartons.isEmpty
                    ? 'No cartons yet.'
                    : matches
                    ? 'Cartons add up to ${formatCount(sum)} of ${formatCount(total)} units. ✓'
                    : 'Cartons add up to ${formatCount(sum)} units but the batch has ${formatCount(total)}. '
                          '${sum < total ? '${formatCount(total - sum)} units still need a carton.' : 'Remove ${formatCount(sum - total)} units.'}',
              ),
              if (_errors['cartonUnits'] != null) ...[
                const SizedBox(height: Gap.sm),
                Text(
                  _errors['cartonUnits']!,
                  style: const TextStyle(color: AppColors.danger),
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 0),
          onNext: () => _next(refs),
          nextLabel: 'Next: review',
        ),
      ],
    );
  }

  // ---------------------------------------------------------------- step 3

  Widget _reviewStep(ReferenceData refs) {
    final p = _product(refs)!;
    final units = _cartonUnits;
    final sizes = <int, int>{};
    for (final u in units) {
      sizes.update(u, (x) => x + 1, ifAbsent: () => 1);
    }
    final orgId = ref.read(viewerProvider)?.organizationId;
    final plant = refs.facilities.values
        .where((f) => f.organizationId == orgId)
        .firstOrNull;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Check the details',
          subtitle: 'Nothing is saved until you press "Create batch".',
          child: SummaryList(
            rows: [
              ('Product', p.name),
              ('Batch number', normalizeBatchNumber(_batchNumber.text)),
              ('Manufactured', formatDate(_mfg!)),
              ('Expires', formatDate(_exp!)),
              ('Total units', formatCount(_totalUnits!)),
              (
                'Cartons',
                '${plural(units.length, 'carton')}: ${sizes.entries.map((e) => '${e.value} × ${formatCount(e.key)} units').join(', ')}',
              ),
              (
                'Storage',
                refs.storageProfiles[p.storageProfileId]?.label ??
                    p.storageProfileId,
              ),
              ('Stored at', plant?.name ?? '—'),
              ('Ledger', 'Not integrated – no blockchain record (Stage 8)'),
            ],
          ),
        ),
        const SizedBox(height: Gap.md),
        const Text(
          'After you press Create batch the system generates the batch ID, one ID and QR identifier per carton, the creation time and an audit entry.',
          style: TextStyle(color: AppColors.textMuted),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 1),
          onNext: _submit,
          busy: _busy,
          nextLabel: 'Create batch',
          nextIcon: Icons.check,
        ),
      ],
    );
  }
}

class _ResultView extends StatelessWidget {
  const _ResultView({
    required this.result,
    required this.refs,
    required this.onAnother,
  });

  final CreateBatchResponse result;
  final ReferenceData refs;
  final VoidCallback onAnother;

  @override
  Widget build(BuildContext context) {
    final b = result.batch;
    final facility = refs.facilityName(result.productionFacilityId);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SuccessPanel(
          title: 'Batch ${b.id} created',
          message:
              '${formatCount(b.totalUnits)} units of ${refs.productName(b.productId)} in ${plural(b.cartonCount, 'carton')}, stored at $facility. Next, dispatch the cartons to a warehouse.',
          actions: [
            FilledButton.icon(
              key: const ValueKey('go-dispatch'),
              onPressed: () =>
                  context.go('/manufacturer/dispatch?batch=${b.id}'),
              icon: const Icon(Icons.outbox_outlined),
              label: const Text('Dispatch to a warehouse'),
            ),
            OutlinedButton.icon(
              onPressed: () => context.go('/manufacturer/batches/${b.id}'),
              icon: const Icon(Icons.inventory_2_outlined),
              label: const Text('View batch'),
            ),
            TextButton.icon(
              onPressed: onAnother,
              icon: const Icon(Icons.add),
              label: const Text('Create another batch'),
            ),
          ],
          children: [
            SummaryList(
              rows: [
                ('Batch ID', b.id),
                ('Batch number', b.batchNumber),
                ('QR payload', '${b.qrPayload} (opaque ID only)'),
                ('Status', b.status.label),
                ('Created', formatDateTime(b.createdAt!)),
                (
                  'Blockchain',
                  'Emulator/API mode: anchored on the local blockchain by the server – open the batch to see the real transaction. Mock mode: none.',
                ),
              ],
            ),
          ],
        ),
        const SizedBox(height: Gap.lg),
        SectionCard(
          title: 'Cartons and QR identifiers (${result.packages.length})',
          subtitle: 'Each QR identifier encodes only the opaque carton ID – no secrets or personal data. Print the carton labels (real QR codes) from the batch page.',
          child: Column(
            children: [
              for (final p in result.packages)
                CartonRow(
                  id: p.id,
                  qr: p.qrId,
                  icon: Icons.qr_code_2,
                  detail: '${formatCount(p.initialUnits)} units · at $facility',
                  trailing: StatusChip(p.state.label, tone: Tone.success),
                ),
            ],
          ),
        ),
      ],
    );
  }
}
