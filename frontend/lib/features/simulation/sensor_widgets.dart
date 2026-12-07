import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../repositories/providers.dart';
import '../../repositories/simulation_repository.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/status_chip.dart';

Tone toneForHealth(String h) => switch (h) {
  'normal' => Tone.success,
  'excursion' => Tone.danger,
  _ => Tone.warning,
};

String healthLabel(String h) => switch (h) {
  'normal' => 'Normal',
  'excursion' => 'Outside limits',
  _ => 'Not reporting',
};

/// One virtual sensor: current values, limits, chart, optional test controls.
class SensorCard extends ConsumerWidget {
  const SensorCard({
    super.key,
    required this.sensor,
    this.onChanged,
    this.compact = false,
  });
  final VirtualSensor sensor;
  final VoidCallback? onChanged;
  final bool compact;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = sensor;
    final l = s.limits;
    final theme = Theme.of(context);
    final stale = s.health == 'stale';
    String value(double? v, String unit) =>
        v == null || stale ? '–' : '${v.toStringAsFixed(1)} $unit';
    return Card(
      key: Key('sensor-${s.deviceId}'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.sensors, color: AppColors.teal),
                const SizedBox(width: Gap.xs),
                Expanded(
                  child: Text(
                    s.label,
                    style: theme.textTheme.titleSmall,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                StatusChip(
                  healthLabel(s.health),
                  tone: toneForHealth(s.health),
                ),
              ],
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.xl,
              runSpacing: Gap.sm,
              children: [
                _Big(
                  'Temperature',
                  value(s.temperatureC, '°C'),
                  'limits ${l['minTempC']!.toStringAsFixed(0)}–${l['maxTempC']!.toStringAsFixed(0)} °C',
                ),
                _Big(
                  'Humidity',
                  value(s.humidityPct, '% RH'),
                  'limits ${l['minHumidityPct']!.toStringAsFixed(0)}–${l['maxHumidityPct']!.toStringAsFixed(0)} %',
                ),
              ],
            ),
            const SizedBox(height: Gap.xs),
            Text(
              stale
                  ? 'No reading for ${s.ageSeconds?.round() ?? '?'} s – the last values are NOT shown as current.'
                  : 'Simulated reading${s.readingAt != null ? ' · ${formatDateTime(s.readingAt!)}' : ''}'
                        '${s.scenario != 'normal' ? ' · test scenario: ${s.scenario.replaceAll('_', ' ')}' : ''}',
              style: TextStyle(
                color: stale ? AppColors.warning : AppColors.textMuted,
                fontSize: 12,
              ),
            ),
            if (!compact && s.history.length > 1) ...[
              const SizedBox(height: Gap.sm),
              SizedBox(
                height: 120,
                child: SensorChart(
                  samples: s.history,
                  minLimit: l['minTempC']!,
                  maxLimit: l['maxTempC']!,
                  pick: (x) => x.temperatureC,
                  unit: '°C',
                ),
              ),
              const SizedBox(height: Gap.xs),
              SizedBox(
                height: 90,
                child: SensorChart(
                  samples: s.history,
                  minLimit: l['minHumidityPct']!,
                  maxLimit: l['maxHumidityPct']!,
                  pick: (x) => x.humidityPct,
                  unit: '% RH',
                  color: AppColors.info,
                ),
              ),
            ],
            if (s.canSetScenario && !compact) ...[
              const SizedBox(height: Gap.sm),
              ScenarioPanel(sensor: s, onChanged: onChanged),
            ],
          ],
        ),
      ),
    );
  }
}

class _Big extends StatelessWidget {
  const _Big(this.label, this.value, this.sub);
  final String label;
  final String value;
  final String sub;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        label,
        style: const TextStyle(color: AppColors.textMuted, fontSize: 12),
      ),
      Text(
        value,
        style: Theme.of(context).textTheme.headlineSmall
            ?.copyWith(fontWeight: FontWeight.w700),
      ),
      Text(
        sub,
        style: const TextStyle(color: AppColors.textMuted, fontSize: 11),
      ),
    ],
  );
}

/// Simple line chart with the allowed band, time axis labels and units.
class SensorChart extends StatelessWidget {
  const SensorChart({
    super.key,
    required this.samples,
    required this.minLimit,
    required this.maxLimit,
    required this.pick,
    required this.unit,
    this.color = AppColors.teal,
  });
  final List<SensorSample> samples;
  final double minLimit;
  final double maxLimit;
  final double Function(SensorSample) pick;
  final String unit;
  final Color color;

  @override
  Widget build(BuildContext context) => Semantics(
    label: 'Chart of simulated $unit readings, ${samples.length} samples',
    child: CustomPaint(
      painter: _ChartPainter(this),
      child: const SizedBox.expand(),
    ),
  );
}

class _ChartPainter extends CustomPainter {
  _ChartPainter(this.c);
  final SensorChart c;

  @override
  void paint(Canvas canvas, Size size) {
    const left = 40.0, bottom = 16.0;
    final w = size.width - left, h = size.height - bottom;
    final values = c.samples.map(c.pick).toList();
    var lo = math.min(values.reduce(math.min), c.minLimit) - 1;
    var hi = math.max(values.reduce(math.max), c.maxLimit) + 1;
    if (hi - lo < 1) hi = lo + 1;
    double y(double v) => h - (v - lo) / (hi - lo) * h;
    final band = Paint()..color = AppColors.success.withValues(alpha: 0.10);
    canvas.drawRect(
      Rect.fromLTRB(left, y(c.maxLimit), size.width, y(c.minLimit)),
      band,
    );
    final limitPaint = Paint()
      ..color = AppColors.success.withValues(alpha: 0.6)
      ..strokeWidth = 1;
    for (final v in [c.minLimit, c.maxLimit]) {
      canvas.drawLine(Offset(left, y(v)), Offset(size.width, y(v)), limitPaint);
      _label(
        canvas,
        '${v.toStringAsFixed(0)}${c.unit.startsWith('%') ? '%' : '°'}',
        Offset(2, y(v) - 6),
      );
    }
    final path = Path();
    for (var i = 0; i < values.length; i++) {
      final x = left + (values.length == 1 ? 0 : i / (values.length - 1) * w);
      i == 0 ? path.moveTo(x, y(values[i])) : path.lineTo(x, y(values[i]));
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = c.color
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2,
    );
    _label(canvas, formatTimeOnly(c.samples.first.at), Offset(left, h + 2));
    _label(
      canvas,
      '${formatTimeOnly(c.samples.last.at)} · ${c.unit} (simulated)',
      Offset(size.width - 150, h + 2),
    );
  }

  void _label(Canvas canvas, String s, Offset at) {
    (TextPainter(
      text: TextSpan(
        text: s,
        style: const TextStyle(fontSize: 9, color: AppColors.textMuted),
      ),
      textDirection: TextDirection.ltr,
    )..layout(maxWidth: 160)).paint(canvas, at);
  }

  @override
  bool shouldRepaint(covariant _ChartPainter old) => true;
}

String formatTimeOnly(DateTime d) {
  final l = d.toLocal();
  return '${l.hour.toString().padLeft(2, '0')}:${l.minute.toString().padLeft(2, '0')}:${l.second.toString().padLeft(2, '0')}';
}

/// SYNTHETIC TEST CONTROLS – only shown to users allowed to steer this device.
class ScenarioPanel extends ConsumerStatefulWidget {
  const ScenarioPanel({super.key, required this.sensor, this.onChanged});
  final VirtualSensor sensor;
  final VoidCallback? onChanged;

  @override
  ConsumerState<ScenarioPanel> createState() => _ScenarioPanelState();
}

class _ScenarioPanelState extends ConsumerState<ScenarioPanel> {
  bool _busy = false;

  Future<void> _set(String scenario) async {
    setState(() => _busy = true);
    try {
      await ref
          .read(simulationRepositoryProvider)
          .setScenario(
            widget.sensor.deviceId,
            scenario,
            newClientRequestId('scenario'),
          );
      widget.onChanged?.call();
      if (mounted) {
        showMessage(
          context,
          'Test scenario "${scenario.replaceAll('_', ' ')}" set. Readings change gradually; an alert needs 3 readings in a row outside the limits.',
          success: true,
        );
      }
    } on AppFailure catch (e) {
      if (mounted) showMessage(context, e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(Gap.sm),
    decoration: BoxDecoration(
      color: const Color(0xFFFFF7E6),
      borderRadius: BorderRadius.circular(8),
      border: Border.all(color: AppColors.warning.withValues(alpha: 0.5)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'Synthetic test controls (demo only – not real measurements)',
          style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12),
        ),
        const SizedBox(height: Gap.xs),
        Wrap(
          spacing: Gap.xs,
          runSpacing: Gap.xs,
          children: [
            for (final (s, label) in const [
              ('normal', 'Normal'),
              ('temperature_excursion', 'Too warm'),
              ('humidity_excursion', 'Too humid'),
              ('disconnect', 'Disconnect'),
            ])
              ChoiceChip(
                key: Key('scenario-${widget.sensor.deviceId}-$s'),
                label: Text(label),
                selected: widget.sensor.scenario == s,
                onSelected: _busy ? null : (_) => _set(s),
              ),
          ],
        ),
      ],
    ),
  );
}
