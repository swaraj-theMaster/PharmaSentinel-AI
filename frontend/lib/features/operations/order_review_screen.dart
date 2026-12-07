import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';

/// `/warehouse/orders/:id` and (Stage 7) `/distributor/sales/:id` – Module E (review, FEFO reservation).
class OrderReviewScreen extends ConsumerStatefulWidget {
  const OrderReviewScreen({
    super.key,
    required this.orderId,
    this.listPath = '/warehouse/orders',
    this.listLabel = 'Distributor requests',
    this.transportPath = '/warehouse/transport',
  });
  final String orderId;

  /// Stage 7: the distributor reviews pharmacy requests with the same screen.
  final String listPath;
  final String listLabel;
  final String transportPath;

  @override
  ConsumerState<OrderReviewScreen> createState() => _OrderReviewScreenState();
}

class _OrderReviewScreenState extends ConsumerState<OrderReviewScreen> {
  bool _acceptPartial = false;
  bool _busy = false;
  Object? _failure;
  late String _requestId = newClientRequestId('review');
  ReviewOrderResponse? _result;

  Future<void> _run(ReviewOrderRequest Function(String key) build) async {
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final res = await runOperation(
        ref,
        (repo, viewer) => repo.reviewOrder(viewer, build(_requestId)),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      if (!e.outcomeUnknown) _requestId = newClientRequestId('review');
      if (mounted) setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _accept(OrderView o, ReservationPlan plan) async {
    final ok = await showConfirmDialog(
      context,
      title: 'Reserve ${plural(plan.cartons.length, 'carton')}?',
      message:
          '${formatCount(plan.plannedUnits)} units will be reserved for ${o.buyer.name} and can no longer be offered to anyone else. A transport request is then sent to available drivers.',
      confirmLabel: 'Accept and reserve',
    );
    if (!ok) return;
    await _run(
      (key) => ReviewOrderRequest(
        clientRequestId: key,
        orderId: o.order.id,
        decision: ReviewDecision.accept,
        plannedPackageIds: plan.packageIds,
        acceptPartial: _acceptPartial,
      ),
    );
  }

  Future<void> _reject(OrderView o) async {
    final reason = await showDialog<String>(
      context: context,
      builder: (context) => const _RejectDialog(),
    );
    if (reason == null) return;
    await _run(
      (key) => ReviewOrderRequest(
        clientRequestId: key,
        orderId: o.order.id,
        decision: ReviewDecision.reject,
        reason: reason,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final order = ref.watch(orderProvider(widget.orderId));
    final refs = ref.watch(referenceDataProvider).asData?.value;
    return PageBody(
      children: [
        BackLink(label: widget.listLabel, path: widget.listPath),
        PageHeader(
          title: 'Review request ${widget.orderId}',
          subtitle: 'Check the request, look at the recommended cartons and accept or reject.',
          badge: const DemoTag(),
        ),
        const DemoOperationNotice(
          text: 'Working demo. Stock is picked by FEFO – First Expired, First Out: the cartons that expire soonest are sent first. Expired, held, opened and already-reserved cartons are never used.',
        ),
        if (_result != null)
          _ResultPanel(
            result: _result!,
            listPath: widget.listPath,
            transportPath: widget.transportPath,
          )
        else
          AsyncValueView<OrderView?>(
            value: order,
            builder: (o) {
              if (o == null || refs == null) {
                return o == null
                    ? const EmptyView(
                        icon: Icons.search_off,
                        title: 'Request not found',
                        message: 'This request does not exist or was not sent to you.',
                      )
                    : const LoadingView();
              }
              return _body(o, refs);
            },
          ),
      ],
    );
  }

  Widget _body(OrderView o, ReferenceData refs) {
    final item = o.order.items.first;
    final product = refs.products[item.productId];
    final plan = ref.watch(reservationPlanProvider(o.order.id));
    final requestCard = SectionCard(
      title:
          '${o.buyer.name} asks for ${formatCount(item.requestedUnits)} units',
      subtitle: product == null
          ? null
          : '${product.name} · ${product.strength} ${product.form}',
      action: StatusChip(
        o.order.status.label,
        tone: toneForOrder(o.order.status),
      ),
      child: SummaryList(
        rows: [
          ('Request ID', o.order.id),
          ('Buyer', '${o.buyer.name}, ${o.buyer.city}'),
          ('Deliver to', '${o.destination.name}, ${o.destination.city}'),
          ('Requested', formatDateTime(o.order.requestedAt)),
          if (o.order.status != OrderStatus.pending)
            ('Approved', '${formatCount(item.approvedUnits)} units'),
          if (o.order.decisionNote != null) ('Note', o.order.decisionNote!),
        ],
      ),
    );
    return AsyncValueView<ReservationPlan?>(
      value: plan,
      builder: (p) {
        if (p == null) return const LoadingView();
        final pending = o.order.status == OrderStatus.pending;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            requestCard,
            const SizedBox(height: Gap.lg),
            if (_failure != null) ...[
              FailureBox(error: _failure!),
              const SizedBox(height: Gap.lg),
            ],
            if (!pending)
              MessageBox(
                tone: Tone.info,
                title: 'Already reviewed',
                message: o.order.status == OrderStatus.rejected
                    ? 'This request was rejected. Nothing was reserved.'
                    : 'Stock was reserved for this request. Drivers are allocated from the Transport page.',
              )
            else
              _outcomeBox(p),
            const SizedBox(height: Gap.lg),
            _PlanCard(plan: p, reserved: !pending),
            if (pending && p.excluded.isNotEmpty) ...[
              const SizedBox(height: Gap.lg),
              _ExcludedCard(plan: p),
            ],
            const SizedBox(height: Gap.lg),
            if (pending)
              _actions(o, p)
            else
              Align(
                alignment: Alignment.centerLeft,
                child: FilledButton.icon(
                  onPressed: () => context.go(widget.transportPath),
                  icon: const Icon(Icons.campaign_outlined),
                  label: const Text('View transport requests'),
                ),
              ),
          ],
        );
      },
    );
  }

  Widget _outcomeBox(ReservationPlan p) => switch (p.outcome) {
    PlanOutcome.full => MessageBox(
      tone: Tone.success,
      title: 'Can be fully supplied',
      message:
          '${plural(p.cartons.length, 'carton')} (${formatCount(p.plannedUnits)} units) match the request exactly.',
    ),
    PlanOutcome.partial => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        MessageBox(
          tone: Tone.warning,
          title: 'Only part of this request can be supplied',
          message:
              'Eligible stock covers ${formatCount(p.plannedUnits)} of ${formatCount(p.requestedUnits)} units in whole cartons (${formatCount(p.shortfallUnits)} short). Cartons are never split. You can accept the smaller amount or reject the request.',
        ),
        CheckboxListTile(
          key: const ValueKey('accept-partial'),
          contentPadding: EdgeInsets.zero,
          value: _acceptPartial,
          onChanged: (v) => setState(() => _acceptPartial = v ?? false),
          title: Text(
            'I accept a partial supply of ${formatCount(p.plannedUnits)} units',
          ),
          subtitle: const Text(
            'The buyer is told exactly how much was approved.',
          ),
        ),
      ],
    ),
    PlanOutcome.none => const MessageBox(
      tone: Tone.danger,
      title: 'No eligible stock',
      message: 'There are no sealed, unexpired, unreserved cartons of this product. You can only reject this request (with a reason).',
    ),
  };

  Widget _actions(OrderView o, ReservationPlan p) {
    final canAccept =
        p.outcome == PlanOutcome.full ||
        (p.outcome == PlanOutcome.partial && _acceptPartial);
    return Wrap(
      spacing: Gap.sm,
      runSpacing: Gap.sm,
      alignment: WrapAlignment.end,
      children: [
        OutlinedButton.icon(
          key: const ValueKey('reject-order'),
          style: OutlinedButton.styleFrom(foregroundColor: AppColors.danger),
          onPressed: _busy ? null : () => _reject(o),
          icon: const Icon(Icons.close),
          label: const Text('Reject request'),
        ),
        FilledButton.icon(
          key: const ValueKey('accept-order'),
          onPressed: _busy || !canAccept ? null : () => _accept(o, p),
          icon: _busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white,
                  ),
                )
              : const Icon(Icons.lock_outline),
          label: Text(
            p.outcome == PlanOutcome.partial
                ? 'Accept ${formatCount(p.plannedUnits)} units and reserve'
                : 'Accept and reserve stock',
          ),
        ),
      ],
    );
  }
}

class _PlanCard extends StatelessWidget {
  const _PlanCard({required this.plan, required this.reserved});
  final ReservationPlan plan;
  final bool reserved;

  @override
  Widget build(BuildContext context) {
    return SectionCard(
      title: reserved ? 'Reserved cartons' : 'Recommended cartons (FEFO)',
      subtitle: reserved
          ? '${plural(plan.cartons.length, 'carton')} · ${formatCount(plan.plannedUnits)} units'
          : 'Earliest expiry first. ${formatCount(plan.eligibleUnits)} eligible units of this product are in stock.',
      child: plan.cartons.isEmpty
          ? const Text('No cartons.')
          : Column(
              children: [
                for (var i = 0; i < plan.cartons.length; i++)
                  CartonRow(
                    id: '${i + 1}. ${plan.cartons[i].packageId}',
                    icon: Icons.inventory_2_outlined,
                    iconColor: AppColors.teal,
                    detail:
                        '${plan.cartons[i].batchId} (${plan.cartons[i].batchNumber}) · expires ${formatDate(plan.cartons[i].expiresAt)} · ${formatCount(plan.cartons[i].units)} units',
                  ),
                const Divider(),
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    '${reserved ? 'Reserved' : 'Reserving'} ${formatCount(plan.plannedUnits)} of ${formatCount(plan.requestedUnits)} units in ${plural(plan.cartons.length, 'carton')}',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
    );
  }
}

class _ExcludedCard extends StatelessWidget {
  const _ExcludedCard({required this.plan});
  final ReservationPlan plan;

  @override
  Widget build(BuildContext context) {
    return SectionCard(
      title: 'Cartons that cannot be used (${plan.excluded.length})',
      subtitle: 'Shown so you can see why they were skipped.',
      child: Column(
        children: [
          for (final e in plan.excluded)
            CartonRow(
              id: e.packageId,
              icon: Icons.block,
              iconColor: AppColors.textMuted,
              detail: e.batchId,
              trailing: StatusChip(e.reason.label, tone: Tone.neutral),
            ),
        ],
      ),
    );
  }
}

class _RejectDialog extends StatefulWidget {
  const _RejectDialog();

  @override
  State<_RejectDialog> createState() => _RejectDialogState();
}

class _RejectDialogState extends State<_RejectDialog> {
  final _reason = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Reject this request?'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('The buyer will see your reason. Nothing is reserved.'),
          const SizedBox(height: Gap.md),
          TextField(
            key: const ValueKey('reject-reason'),
            controller: _reason,
            autofocus: true,
            maxLines: 2,
            decoration: InputDecoration(
              labelText: 'Reason',
              hintText: 'e.g. Not enough stock this week',
              errorText: _error,
            ),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: AppColors.danger),
          onPressed: () {
            final r = _reason.text.trim();
            if (r.length < 5) {
              setState(() => _error = 'Please write at least 5 characters.');
              return;
            }
            Navigator.of(context).pop(r);
          },
          child: const Text('Reject request'),
        ),
      ],
    );
  }
}

class _ResultPanel extends StatelessWidget {
  const _ResultPanel({
    required this.result,
    required this.listPath,
    required this.transportPath,
  });
  final ReviewOrderResponse result;
  final String listPath;
  final String transportPath;

  @override
  Widget build(BuildContext context) {
    final o = result.order;
    if (o.status == OrderStatus.rejected) {
      return SuccessPanel(
        tone: Tone.info,
        title: 'Request ${o.id} rejected',
        message:
            'The buyer has been told why: "${o.decisionNote}". Nothing was reserved.',
        actions: [
          FilledButton.icon(
            onPressed: () => context.go(listPath),
            icon: const Icon(Icons.assignment_outlined),
            label: const Text('Back to requests'),
          ),
        ],
      );
    }
    final t = result.transportRequest!;
    return SuccessPanel(
      title: 'Stock reserved for ${o.id}',
      message:
          '${plural(result.reservation!.packageIds.length, 'carton')} (${formatCount(result.reservation!.units)} units) are reserved. Transport request ${t.id} was sent to available drivers${t.requiresColdChain ? ' with refrigerated trucks' : ''}: each accepting driver gets as many cartons as their truck holds, first come, first served.',
      actions: [
        FilledButton.icon(
          onPressed: () => context.go(transportPath),
          icon: const Icon(Icons.campaign_outlined),
          label: const Text('Watch driver allocation'),
        ),
        OutlinedButton.icon(
          onPressed: () => context.go(listPath),
          icon: const Icon(Icons.assignment_outlined),
          label: const Text('Back to requests'),
        ),
      ],
      children: [
        SummaryList(
          rows: [
            ('Reservation', result.reservation!.id),
            ('Reserved cartons', result.reservation!.packageIds.join(', ')),
            (
              'Transport request',
              '${t.id} · ${t.status.label} · ${plural(t.totalCartons, 'carton')}',
            ),
            if (o.decisionNote != null) ('Note to buyer', o.decisionNote!),
          ],
        ),
      ],
    );
  }
}
