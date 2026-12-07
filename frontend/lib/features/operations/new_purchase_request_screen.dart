import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';

/// `/distributor/orders/new` and (Stage 7) `/pharmacy/orders/new` – Module D.
class NewPurchaseRequestScreen extends ConsumerStatefulWidget {
  const NewPurchaseRequestScreen({super.key, this.portal = 'distributor'});

  /// The buyer portal: distributor (buys from warehouses) or pharmacy (buys from distributors).
  final String portal;

  @override
  ConsumerState<NewPurchaseRequestScreen> createState() =>
      _NewPurchaseRequestScreenState();
}

class _NewPurchaseRequestScreenState
    extends ConsumerState<NewPurchaseRequestScreen> {
  String get _seller =>
      widget.portal == 'pharmacy' ? 'distributor' : 'warehouse';

  static const _steps = ['Supplier', 'Product', 'Quantity', 'Review'];

  int _step = 0;
  String? _sellerId;
  String? _productId;
  final _units = TextEditingController();
  String? _stepError;
  Object? _failure;
  bool _busy = false;
  late String _requestId = newClientRequestId('order');
  CreatePurchaseResponse? _result;

  @override
  void dispose() {
    _units.dispose();
    super.dispose();
  }

  int? get _qty => int.tryParse(_units.text.trim());

  SupplierOption? _supplier(List<SupplierOption> all) =>
      all.where((s) => s.organization.id == _sellerId).firstOrNull;
  ProductAvailability? _availability(List<SupplierOption> all) =>
      _supplier(all)?.products
          .where((p) => p.product.id == _productId)
          .firstOrNull;

  void _next(List<SupplierOption> all, OrderQuote? quote) {
    setState(() {
      _stepError = null;
      _failure = null;
      switch (_step) {
        case 0:
          if (_supplier(all) == null) {
            _stepError = 'Choose the $_seller you want to order from.';
            return;
          }
        case 1:
          if (_availability(all) == null) {
            _stepError = 'Choose a product.';
            return;
          }
        case 2:
          final q = _qty;
          if (q == null || q <= 0) {
            _stepError = 'Enter how many units you need (more than zero).';
            return;
          }
          if (quote == null || quote.requestedUnits != q) {
            _stepError = 'Checking availability… try again in a moment.';
            return;
          }
          if (quote.exceedsStock) {
            _stepError =
                'Only ${formatCount(quote.availableUnits)} units are available.';
            return;
          }
          if (!quote.exact) {
            _stepError = 'Choose one of the whole-carton amounts below – cartons are never split.';
            return;
          }
      }
      _step++;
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
        (repo, viewer) => repo.createPurchaseRequest(
          viewer,
          CreatePurchaseRequest(
            clientRequestId: _requestId,
            sellerOrgId: _sellerId!,
            items: [
              PurchaseItem(productId: _productId!, requestedUnits: _qty ?? 0),
            ],
          ),
        ),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      if (!e.outcomeUnknown) _requestId = newClientRequestId('order');
      if (mounted) {
        setState(() {
          _failure = e;
          if (e.fieldErrors.containsKey('requestedUnits')) _step = 2;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _again() => setState(() {
    _result = null;
    _step = 0;
    _productId = null;
    _units.clear();
    _requestId = newClientRequestId('order');
  });

  @override
  Widget build(BuildContext context) {
    final options = ref.watch(supplierOptionsProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    final q = _qty;
    final quote =
        (_sellerId != null && _productId != null && q != null && q > 0)
        ? ref
              .watch(
                orderQuoteProvider((
                  sellerOrgId: _sellerId!,
                  productId: _productId!,
                  units: q,
                )),
              )
              .asData
              ?.value
        : null;
    return PageBody(
      children: [
        BackLink(
          label: 'My purchase requests',
          path: '/${widget.portal}/orders',
        ),
        PageHeader(
          title: 'New purchase request',
          subtitle:
              'Ask a $_seller for stock. The $_seller reviews your request and reserves cartons that expire first (FEFO).',
          badge: const DemoTag(),
        ),
        DemoOperationNotice(
          text: ref.watch(appConfigProvider).isApi
              ? 'Working demo: requests are saved in the shared local database and appear in the $_seller portal within seconds. No prices, invoices or payments are involved.'
              : 'Working demo: requests are saved in this browser tab and appear immediately in the $_seller portal. No prices, invoices or payments are involved.',
        ),
        if (_result != null)
          _Result(
            result: _result!,
            refs: refs,
            onAgain: _again,
            seller: _seller,
            portal: widget.portal,
          )
        else
          AsyncValueView<List<SupplierOption>?>(
            value: options,
            builder: (all) {
              if (all == null || refs == null) return const LoadingView();
              if (all.isEmpty) {
                return EmptyView(
                  icon: Icons.link_off,
                  title: 'No linked suppliers',
                  message:
                      'Your organisation is not linked to any $_seller yet.',
                );
              }
              if (_sellerId == null && all.length == 1) {
                _sellerId = all.single.organization.id;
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
                    0 => _supplierStep(all, quote),
                    1 => _productStep(all, quote, refs),
                    2 => _quantityStep(all, quote),
                    _ => _reviewStep(all, quote, refs),
                  },
                ],
              );
            },
          ),
      ],
    );
  }

  Widget _supplierStep(List<SupplierOption> all, OrderQuote? quote) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      SectionCard(
        title: 'Which $_seller?',
        subtitle:
            'Only ${_seller}s your company is authorised to buy from are listed.',
        child: RadioGroup<String>(
          groupValue: _sellerId,
          onChanged: (v) => setState(() {
            _sellerId = v;
            _productId = null;
          }),
          child: Column(
            children: [
              for (final s in all)
                RadioListTile<String>(
                  key: ValueKey('supplier-${s.organization.id}'),
                  contentPadding: EdgeInsets.zero,
                  value: s.organization.id,
                  title: Text(
                    s.organization.name,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  subtitle: Text(
                    '${s.facility.name}, ${s.facility.city} · ${plural(s.products.length, 'product')} in stock',
                  ),
                ),
            ],
          ),
        ),
      ),
      const SizedBox(height: Gap.lg),
      StepButtons(onNext: () => _next(all, quote), nextLabel: 'Next: product'),
    ],
  );

  Widget _productStep(
    List<SupplierOption> all,
    OrderQuote? quote,
    ReferenceData refs,
  ) {
    final s = _supplier(all)!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Which product?',
          subtitle:
              'Available now at ${s.facility.name}: sealed, unexpired cartons that are not already reserved.',
          child: s.products.isEmpty
              ? Text('This $_seller has no available stock right now.')
              : RadioGroup<String>(
                  groupValue: _productId,
                  onChanged: (v) => setState(() => _productId = v),
                  child: Column(
                    children: [
                      for (final p in s.products)
                        RadioListTile<String>(
                          key: ValueKey('product-${p.product.id}'),
                          contentPadding: EdgeInsets.zero,
                          value: p.product.id,
                          title: Text(
                            p.product.name,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          subtitle: Text(
                            '${formatCount(p.availableUnits)} units available in ${plural(p.availableCartons, 'carton')} · carton size ${p.cartonSizes.map(formatCount).join(' / ')} units · ${refs.storageProfiles[p.product.storageProfileId]?.label ?? ''}',
                          ),
                        ),
                    ],
                  ),
                ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 0),
          onNext: () => _next(all, quote),
          nextLabel: 'Next: quantity',
        ),
      ],
    );
  }

  Widget _quantityStep(List<SupplierOption> all, OrderQuote? quote) {
    final a = _availability(all)!;
    final q = _qty;
    Widget? feedback;
    if (q != null && q > 0 && quote != null && quote.requestedUnits == q) {
      if (quote.exceedsStock) {
        feedback = MessageBox(
          tone: Tone.danger,
          title: 'Not enough stock',
          message:
              'Only ${formatCount(quote.availableUnits)} units (${plural(a.availableCartons, 'carton')}) are available. Request that amount or less.',
        );
      } else if (quote.exact) {
        feedback = MessageBox(
          tone: Tone.success,
          message:
              '${formatCount(q)} units = ${plural(quote.lowerCartons, 'whole carton')}. ✓',
        );
      } else {
        feedback = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            MessageBox(
              tone: Tone.warning,
              title: 'Cartons are never split',
              message:
                  '${formatCount(q)} units cannot be made from whole cartons. We will not round it for you – please choose an amount:',
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              children: [
                if (quote.lowerUnits > 0)
                  OutlinedButton(
                    key: const ValueKey('qty-lower'),
                    onPressed: () =>
                        setState(() => _units.text = '${quote.lowerUnits}'),
                    child: Text(
                      'Use ${formatCount(quote.lowerUnits)} units (${plural(quote.lowerCartons, 'carton')})',
                    ),
                  ),
                if (quote.higherUnits != null)
                  OutlinedButton(
                    key: const ValueKey('qty-higher'),
                    onPressed: () =>
                        setState(() => _units.text = '${quote.higherUnits}'),
                    child: Text(
                      'Use ${formatCount(quote.higherUnits!)} units (${plural(quote.higherCartons!, 'carton')})',
                    ),
                  ),
              ],
            ),
          ],
        );
      }
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'How many units of ${a.product.name}?',
          subtitle:
              'Enter medicine units (e.g. tablets or vials), not cartons. One carton holds ${a.cartonSizes.map(formatCount).join(' or ')} units.',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(
                width: 320,
                child: TextField(
                  key: const ValueKey('order-units'),
                  controller: _units,
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: InputDecoration(
                    labelText: 'Units needed',
                    hintText: 'e.g. ${formatCount(a.cartonSizes.first * 3)}',
                    suffixText: 'units',
                    helperText:
                        'Up to ${formatCount(a.availableUnits)} units available',
                  ),
                  onChanged: (_) => setState(() => _stepError = null),
                ),
              ),
              const SizedBox(height: Gap.md),
              Wrap(
                spacing: Gap.sm,
                runSpacing: Gap.sm,
                children: [
                  for (final cartons in {1, 3, 6, a.availableCartons})
                    if (cartons <= a.availableCartons &&
                        a.cartonSizes.length == 1)
                      ActionChip(
                        label: Text(
                          '${plural(cartons, 'carton')} = ${formatCount(cartons * a.cartonSizes.first)} units',
                        ),
                        onPressed: () => setState(
                          () =>
                              _units.text = '${cartons * a.cartonSizes.first}',
                        ),
                      ),
                ],
              ),
              if (feedback != null) ...[
                const SizedBox(height: Gap.md),
                feedback,
              ],
            ],
          ),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 1),
          onNext: () => _next(all, quote),
          nextLabel: 'Next: review',
        ),
      ],
    );
  }

  Widget _reviewStep(
    List<SupplierOption> all,
    OrderQuote? quote,
    ReferenceData refs,
  ) {
    final s = _supplier(all)!;
    final a = _availability(all)!;
    final orgId = ref.read(viewerProvider)?.organizationId;
    final mine = refs.facilities.values
        .where((f) => f.organizationId == orgId)
        .firstOrNull;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionCard(
          title: 'Check your request',
          subtitle: 'Nothing is sent until you press "Submit request".',
          child: SummaryList(
            rows: [
              ('Supplier', '${s.organization.name} (${s.facility.city})'),
              ('Product', a.product.name),
              (
                'Quantity',
                '${formatCount(_qty!)} units${quote == null ? '' : ' = ${plural(quote.lowerCartons, 'carton')}'}',
              ),
              ('Deliver to', mine == null ? '—' : '${mine.name}, ${mine.city}'),
              ('Status after submit', 'Pending – waiting for the $_seller'),
            ],
          ),
        ),
        const SizedBox(height: Gap.md),
        Text(
          'The $_seller decides. If stock changes before it reviews your request, it may supply part of it (whole cartons only) or reject it with a reason.',
          style: const TextStyle(color: AppColors.textMuted),
        ),
        const SizedBox(height: Gap.lg),
        StepButtons(
          onBack: () => setState(() => _step = 2),
          onNext: _submit,
          busy: _busy,
          nextLabel: 'Submit request',
          nextIcon: Icons.send_outlined,
        ),
      ],
    );
  }
}

class _Result extends StatelessWidget {
  const _Result({
    required this.result,
    required this.refs,
    required this.onAgain,
    this.seller = 'warehouse',
    this.portal = 'distributor',
  });
  final String seller;
  final String portal;
  String get _seller => seller;
  final CreatePurchaseResponse result;
  final ReferenceData? refs;
  final VoidCallback onAgain;

  @override
  Widget build(BuildContext context) {
    final o = result.order;
    return SuccessPanel(
      title: 'Request ${o.id} sent',
      message:
          'The $_seller can now see your request for ${formatCount(o.requestedUnits)} units of ${refs?.productName(o.items.first.productId) ?? o.items.first.productId}. You will get a notification when it is reviewed.',
      actions: [
        FilledButton.icon(
          onPressed: () => context.go('/$portal/orders'),
          icon: const Icon(Icons.receipt_long_outlined),
          label: const Text('View my requests'),
        ),
        TextButton.icon(
          onPressed: onAgain,
          icon: const Icon(Icons.add),
          label: const Text('New request'),
        ),
      ],
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: StatusChip(o.status.label, tone: toneForOrder(o.status)),
        ),
        const SizedBox(height: Gap.sm),
        SummaryList(
          rows: [
            ('Request ID', o.id),
            ('Supplier', refs?.orgName(o.sellerOrgId) ?? o.sellerOrgId),
            ('Requested', formatDateTime(o.requestedAt)),
          ],
        ),
      ],
    );
  }
}
