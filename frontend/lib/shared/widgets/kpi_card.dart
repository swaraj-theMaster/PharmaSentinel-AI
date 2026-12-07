import 'package:flutter/material.dart';

import '../../core/tokens.dart';
import '../../models/models.dart';
import 'layout.dart';

Tone _tone(KpiEmphasis e) => switch (e) {
  KpiEmphasis.neutral => Tone.brand,
  KpiEmphasis.good => Tone.success,
  KpiEmphasis.attention => Tone.warning,
  KpiEmphasis.critical => Tone.danger,
};

class KpiCard extends StatelessWidget {
  const KpiCard({super.key, required this.kpi, required this.icon, this.onTap});

  final Kpi kpi;
  final IconData icon;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final tone = _tone(kpi.emphasis);
    final isText = int.tryParse(kpi.value.replaceAll(',', '')) == null;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Semantics(
          button: onTap != null,
          label: '${kpi.label}: ${kpi.value}. ${kpi.caption}',
          excludeSemantics: true,
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(6),
                      decoration: BoxDecoration(
                        color: tone.color.withValues(alpha: 0.10),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Icon(icon, size: 18, color: tone.color),
                    ),
                    const SizedBox(width: Gap.sm),
                    Expanded(
                      child: Text(
                        kpi.label,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelLarge?.copyWith(
                          color: AppColors.textMuted,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: Gap.md),
                Text(
                  kpi.value,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style:
                      (isText
                              ? theme.textTheme.titleLarge
                              : theme.textTheme.headlineMedium)
                          ?.copyWith(
                            color: AppColors.navy,
                            fontWeight: FontWeight.w800,
                          ),
                ),
                const SizedBox(height: 2),
                Text(
                  kpi.caption,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.textMuted,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// KPI grid with icons resolved by KPI id.
class KpiGrid extends StatelessWidget {
  const KpiGrid({super.key, required this.kpis, this.onTap});

  final List<Kpi> kpis;

  /// Optional: where tapping a KPI should go (by KPI id).
  final void Function(Kpi kpi)? onTap;

  static const _icons = <String, IconData>{
    'batches': Icons.inventory_2_outlined,
    'pending_dispatch': Icons.schedule_send_outlined,
    'awaiting_receipt': Icons.move_to_inbox_outlined,
    'active_trucks': Icons.local_shipping_outlined,
    'trucks': Icons.local_shipping_outlined,
    'near_expiry': Icons.event_busy_outlined,
    'alerts': Icons.notifications_active_outlined,
    'high_alerts': Icons.priority_high_rounded,
    'incoming': Icons.move_to_inbox_outlined,
    'outgoing': Icons.outbox_outlined,
    'available': Icons.inventory_outlined,
    'reserved': Icons.lock_clock_outlined,
    'requests': Icons.assignment_outlined,
    'pharmacy_requests': Icons.assignment_outlined,
    'purchases': Icons.shopping_cart_outlined,
    'pending_orders': Icons.shopping_cart_outlined,
    'sensors': Icons.thermostat_outlined,
    'capacity': Icons.view_in_ar_outlined,
    'load': Icons.all_inbox_outlined,
    'open_requests': Icons.campaign_outlined,
    'completed': Icons.task_alt,
    'dispensed': Icons.medical_services_outlined,
    'organizations': Icons.apartment_outlined,
    'active_shipments': Icons.local_shipping_outlined,
    'documents': Icons.rule_folder_outlined,
    'compliance': Icons.fact_check_outlined,
  };

  @override
  Widget build(BuildContext context) {
    return AdaptiveGrid(
      minItemWidth: 190,
      children: [
        for (final k in kpis)
          KpiCard(
            kpi: k,
            icon: _icons[k.id] ?? Icons.insights_outlined,
            onTap: onTap == null ? null : () => onTap!(k),
          ),
      ],
    );
  }
}
