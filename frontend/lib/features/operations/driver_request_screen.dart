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

/// `/driver/requests/:id` – Module F (FIFO acceptance).
class DriverRequestScreen extends ConsumerStatefulWidget {
  const DriverRequestScreen({super.key, required this.requestId});
  final String requestId;

  @override
  ConsumerState<DriverRequestScreen> createState() =>
      _DriverRequestScreenState();
}

class _DriverRequestScreenState extends ConsumerState<DriverRequestScreen> {
  bool _busy = false;
  Object? _failure;
  late final String _requestId = newClientRequestId('accept');
  AcceptTransportResponse? _result;

  Future<void> _accept(TransportRequestView v, Truck truck) async {
    final n = v.offerCartons ?? 0;
    final ok = await showConfirmDialog(
      context,
      title: 'Accept ${plural(n, 'carton')}?',
      message:
          'You will be assigned up to ${plural(n, 'carton')} for ${v.request.id} on truck ${truck.registrationNo}. If another driver accepts first, you get what is left. You can hold one active job at a time.',
      confirmLabel: 'Accept request',
    );
    if (!ok || !mounted) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      // The same request ID is reused on retry, so a double tap or a retry
      // after a timeout can never create a second allocation (idempotent).
      final res = await runOperation(
        ref,
        (repo, viewer) => repo.acceptTransportRequest(
          viewer,
          AcceptTransportRequest(
            clientRequestId: _requestId,
            requestId: v.request.id,
          ),
        ),
      );
      if (mounted) setState(() => _result = res);
    } on AppFailure catch (e) {
      if (mounted) setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final detail = ref.watch(transportRequestDetailProvider(widget.requestId));
    final work = ref.watch(driverWorkProvider).asData?.value;
    return PageBody(
      children: [
        const BackLink(label: 'Open requests', path: '/driver/requests'),
        PageHeader(
          title: 'Transport request ${widget.requestId}',
          subtitle: 'Pick-up and delivery job offered to available drivers.',
          badge: const DemoTag(),
        ),
        const DemoOperationNotice(
          text: 'Working demo of first-come, first-served truck allocation. Each accepting driver gets min(truck capacity, cartons still open). Pickup scanning (Stage 5) and the live truck simulation (Stage 6) are not built yet.',
        ),
        if (_result != null)
          _ResultPanel(result: _result!)
        else
          AsyncValueView<TransportRequestView?>(
            value: detail,
            builder: (v) {
              if (v == null || work == null) {
                return v == null
                    ? const EmptyView(
                        icon: Icons.search_off,
                        title: 'Request not available',
                        message: 'This request does not exist, or all of its cartons were already taken by other drivers.',
                      )
                    : const LoadingView();
              }
              return _body(v, work);
            },
          ),
      ],
    );
  }

  Widget _body(TransportRequestView v, DriverWork work) {
    final r = v.request;
    final truck = work.truck;
    final mine = v.allocations
        .where((a) => a.allocation.driverId == work.driver.id)
        .firstOrNull;
    final eligibility = v.eligibility!;
    final open = r.status.acceptsDrivers && r.remainingCartons > 0;
    final canAccept = open && mine == null && eligibility.eligible;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ResponsiveColumns(
          left: [
            SectionCard(
              title: 'The job',
              action: StatusChip(
                r.status.label,
                tone: toneForTransportRequest(r.status),
              ),
              child: SummaryList(
                rows: [
                  ('Pick up at', '${v.source.name}, ${v.source.city}'),
                  (
                    'Deliver to',
                    '${v.destination.name}, ${v.destination.city}',
                  ),
                  ('Order', r.orderId),
                  ('Total cartons', '${r.totalCartons}'),
                  ('Still open', plural(r.remainingCartons, 'carton')),
                  (
                    'Load type',
                    r.requiresColdChain
                        ? 'Cold chain (2–8 °C) – refrigerated truck needed'
                        : 'Standard (ambient)',
                  ),
                ],
              ),
            ),
            SectionCard(
              title: 'Drivers already assigned (${v.allocations.length})',
              subtitle: 'In the order they accepted.',
              child: v.allocations.isEmpty
                  ? const Text('Nobody yet – you could be first.')
                  : Column(
                      children: [
                        for (var i = 0; i < v.allocations.length; i++)
                          CartonRow(
                            id: '${i + 1}. ${v.allocations[i].allocation.driverId == work.driver.id ? 'You' : 'Another driver'}',
                            icon: Icons.local_shipping_outlined,
                            detail:
                                '${plural(v.allocations[i].allocation.cartonCount, 'carton')} on a ${v.allocations[i].truck.capacityCartons}-carton truck · ${formatRelative(v.allocations[i].allocation.acceptedAt)}',
                          ),
                      ],
                    ),
            ),
          ],
          right: [
            SectionCard(
              title: 'Your truck',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SummaryList(
                    rows: [
                      (
                        'Truck',
                        '${truck.registrationNo} · ${truck.vehicleType}',
                      ),
                      ('Capacity', plural(truck.capacityCartons, 'carton')),
                      ('Refrigerated', truck.refrigerated ? 'Yes' : 'No'),
                    ],
                  ),
                  const SizedBox(height: Gap.sm),
                  if (mine != null)
                    MessageBox(
                      tone: Tone.success,
                      title: 'You accepted this request',
                      message:
                          '${plural(mine.allocation.cartonCount, 'carton')} assigned to you (${mine.allocation.id}).',
                    )
                  else if (open)
                    MessageBox(
                      tone: Tone.info,
                      title:
                          'If you accept now: ${plural(v.offerCartons ?? 0, 'carton')}',
                      message:
                          'Your truck holds ${truck.capacityCartons} and ${r.remainingCartons} are still open, so you get the smaller number: ${v.offerCartons}.',
                    )
                  else
                    const MessageBox(
                      tone: Tone.neutral,
                      message: 'All cartons are already allocated.',
                    ),
                ],
              ),
            ),
            EligibilityCard(report: eligibility),
          ],
        ),
        const SizedBox(height: Gap.lg),
        if (_failure != null) ...[
          FailureBox(error: _failure!),
          const SizedBox(height: Gap.lg),
        ],
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          alignment: WrapAlignment.end,
          children: [
            if (mine != null)
              FilledButton.icon(
                onPressed: () => context.go('/driver/assignments'),
                icon: const Icon(Icons.fact_check_outlined),
                label: const Text('Open my manifest'),
              )
            else
              FilledButton.icon(
                key: const ValueKey('accept-request'),
                onPressed: canAccept && !_busy ? () => _accept(v, truck) : null,
                icon: _busy
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.white,
                        ),
                      )
                    : const Icon(Icons.check),
                label: Text(
                  open
                      ? 'Accept ${plural(v.offerCartons ?? 0, 'carton')}'
                      : 'Request closed',
                ),
              ),
          ],
        ),
        if (mine == null && open && !eligibility.eligible)
          Padding(
            padding: const EdgeInsets.only(top: Gap.sm),
            child: Text(
              'You cannot accept: ${eligibility.failed.map((c) => c.label.toLowerCase()).join(', ')} – see the checklist above.',
              textAlign: TextAlign.end,
              style: const TextStyle(color: AppColors.danger),
            ),
          ),
      ],
    );
  }
}

class _ResultPanel extends StatelessWidget {
  const _ResultPanel({required this.result});
  final AcceptTransportResponse result;

  @override
  Widget build(BuildContext context) {
    final a = result.allocation;
    final r = result.request;
    return SuccessPanel(
      title: 'You have ${plural(a.cartonCount, 'carton')} to collect',
      message:
          'Allocation ${a.id} for ${r.id}. ${r.remainingCartons == 0 ? 'All cartons of this request are now allocated – the request is closed.' : '${plural(r.remainingCartons, 'carton')} are still open for other drivers.'} Pickup scanning comes in Stage 5.',
      actions: [
        FilledButton.icon(
          onPressed: () => context.go('/driver/assignments'),
          icon: const Icon(Icons.fact_check_outlined),
          label: const Text('Open my manifest'),
        ),
        OutlinedButton.icon(
          onPressed: () => context.go('/driver/dashboard'),
          icon: const Icon(Icons.space_dashboard_outlined),
          label: const Text('Back to home'),
        ),
      ],
      children: [
        SummaryList(
          rows: [
            (
              'Shipment',
              '${result.shipment.id} · ${result.shipment.status.label}',
            ),
            ('Your cartons', a.packageIds.join(', ')),
            (
              'Request status',
              '${r.status.label} · ${r.allocatedCartons} of ${r.totalCartons} allocated',
            ),
          ],
        ),
      ],
    );
  }
}
