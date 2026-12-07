import 'package:flutter/material.dart';

import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';

/// Minimal, accessible horizontal bar chart: one hue, direct value labels,
/// no legend needed. Works at every width without horizontal scrolling.
class HorizontalBarChart extends StatelessWidget {
  const HorizontalBarChart({
    super.key,
    required this.points,
    required this.unit,
    this.color = AppColors.teal,
  });

  final List<ChartPoint> points;
  final String unit;
  final Color color;

  @override
  Widget build(BuildContext context) {
    if (points.isEmpty) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: Gap.lg),
        child: Text(
          'No data to chart yet.',
          style: TextStyle(color: AppColors.textMuted),
        ),
      );
    }
    final max = points.map((p) => p.value).fold(0, (a, b) => a > b ? a : b);
    final theme = Theme.of(context);
    return Semantics(
      label: points.map((p) => '${p.label}: ${p.value} $unit').join('; '),
      excludeSemantics: true,
      child: Column(
        children: [
          for (final p in points)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          p.label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.bodySmall,
                        ),
                      ),
                      const SizedBox(width: Gap.sm),
                      Text(
                        '${formatCount(p.value)} ${p.value == 1 && unit.endsWith('s') ? unit.substring(0, unit.length - 1) : unit}',
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w700,
                          color: AppColors.navy,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(4),
                    child: LinearProgressIndicator(
                      value: max == 0 ? 0 : p.value / max,
                      minHeight: 10,
                      color: color,
                      backgroundColor: AppColors.slateBackground,
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
