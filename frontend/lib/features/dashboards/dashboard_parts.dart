import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/charts.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/kpi_card.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../modules/oversight_views.dart';

class QuickAction {
  const QuickAction(
    this.label,
    this.icon,
    this.onPressed, {
    this.primary = false,
  });
  final String label;
  final IconData icon;
  final VoidCallback onPressed;
  final bool primary;
}

/// Greeting + organisation + quick actions.
class DashboardHeader extends ConsumerWidget {
  const DashboardHeader({
    super.key,
    required this.subtitle,
    required this.actions,
  });
  final String subtitle;
  final List<QuickAction> actions;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    final orgName = refs?.organizations[user?.organizationId]?.name;
    final name = greetingName(user?.displayName ?? '');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        PageHeader(
          title: 'Welcome back, $name',
          subtitle: [?orgName, subtitle].join(' · '),
          badge: const DemoTag(),
        ),
        const SizedBox(height: Gap.lg),
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          children: [
            for (final a in actions)
              a.primary
                  ? FilledButton.icon(
                      onPressed: a.onPressed,
                      icon: Icon(a.icon),
                      label: Text(a.label),
                    )
                  : OutlinedButton.icon(
                      onPressed: a.onPressed,
                      icon: Icon(a.icon),
                      label: Text(a.label),
                    ),
          ],
        ),
      ],
    );
  }
}

/// KPI grid + chart from the repository-computed [DashboardSummary].
class SummarySection extends ConsumerWidget {
  const SummarySection({super.key, required this.kpiRoutes});

  /// KPI id → route to open when tapped.
  final Map<String, String> kpiRoutes;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final summary = ref.watch(dashboardProvider);
    return AsyncValueView<DashboardSummary?>(
      value: summary,
      onRetry: () => ref.invalidate(dashboardProvider),
      builder: (s) => s == null
          ? const SizedBox.shrink()
          : KpiGrid(
              kpis: s.kpis,
              onTap: (k) {
                final route = kpiRoutes[k.id];
                if (route != null) context.go(route);
              },
            ),
    );
  }
}

class SummaryChartCard extends ConsumerWidget {
  const SummaryChartCard({super.key, this.color = AppColors.teal});
  final Color color;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final summary = ref.watch(dashboardProvider);
    return AsyncValueView<DashboardSummary?>(
      value: summary,
      builder: (s) => s == null
          ? const SizedBox.shrink()
          : SectionCard(
              title: s.chartTitle,
              subtitle: 'Derived from demo records',
              child: HorizontalBarChart(
                points: s.chart,
                unit: s.chartUnit,
                color: color,
              ),
            ),
    );
  }
}

/// Latest alerts (top [limit]) with a link to the full list.
class AlertsPreviewCard extends ConsumerWidget {
  const AlertsPreviewCard({
    super.key,
    required this.alertsRoute,
    this.limit = 3,
  });
  final String alertsRoute;
  final int limit;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final alerts = ref.watch(alertsProvider);
    final refs = ref.watch(referenceDataProvider);
    return SectionCard(
      title: 'Alerts',
      subtitle: 'Unresolved, newest first',
      action: TextButton(
        onPressed: () => context.go(alertsRoute),
        child: const Text('View all'),
      ),
      child: AsyncValueView<List<Alert>>(
        value: alerts,
        builder: (list) {
          final open = list
              .where((a) => a.status.isUnresolved)
              .take(limit)
              .toList();
          if (open.isEmpty) {
            return const Text(
              'No unresolved alerts – all clear.',
              style: TextStyle(color: AppColors.textMuted),
            );
          }
          final r = refs.asData?.value;
          if (r == null) return const LoadingView();
          return Column(
            children: [
              for (final a in open)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: AlertTile(alert: a, refs: r, compact: true),
                ),
            ],
          );
        },
      ),
    );
  }
}

class RecentActivityCard extends ConsumerWidget {
  const RecentActivityCard({
    super.key,
    required this.historyRoute,
    this.limit = 5,
    this.title = 'Recent activity',
  });
  final String historyRoute;
  final int limit;
  final String title;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final events = ref.watch(activityProvider);
    return SectionCard(
      title: title,
      action: TextButton(
        onPressed: () => context.go(historyRoute),
        child: const Text('View all'),
      ),
      child: AsyncValueView<List<ActivityEvent>>(
        value: events,
        builder: (list) => list.isEmpty
            ? const Text(
                'No activity yet.',
                style: TextStyle(color: AppColors.textMuted),
              )
            : Timeline(
                entries: [
                  for (final e in list.take(limit))
                    TimelineEntry(
                      title: e.action,
                      subtitle: e.actorLabel,
                      time: e.occurredAt,
                    ),
                ],
              ),
      ),
    );
  }
}
