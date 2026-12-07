import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import 'demo_banner.dart';

/// "Step 2 of 3 · Cartons" with a row of numbered steps on wider screens.
class WorkflowSteps extends StatelessWidget {
  const WorkflowSteps({super.key, required this.steps, required this.current});

  final List<String> steps;
  final int current;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      label: 'Step ${current + 1} of ${steps.length}: ${steps[current]}',
      child: Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: Gap.lg,
            vertical: Gap.md,
          ),
          child: LayoutBuilder(
            builder: (context, constraints) {
              // Show every label only when they really fit: measure them.
              var needed = 0.0;
              for (final label in steps) {
                final painter = TextPainter(
                  text: TextSpan(
                    text: label,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  textDirection: TextDirection.ltr,
                  textScaler: MediaQuery.textScalerOf(context),
                )..layout();
                needed += painter.width + 28 + Gap.sm;
                painter.dispose();
              }
              needed += (steps.length - 1) * (Gap.sm * 2 + 24);
              final compact = constraints.maxWidth < needed;
              return compact
                  ? Row(
                      children: [
                        _Dot(index: current, state: _StepState.current),
                        const SizedBox(width: Gap.md),
                        Expanded(
                          child: Text(
                            'Step ${current + 1} of ${steps.length} · ${steps[current]}',
                            style: theme.textTheme.titleSmall,
                          ),
                        ),
                      ],
                    )
                  : Row(
                      children: [
                        for (var i = 0; i < steps.length; i++) ...[
                          if (i > 0)
                            Expanded(
                              child: Container(
                                height: 2,
                                margin: const EdgeInsets.symmetric(
                                  horizontal: Gap.sm,
                                ),
                                color: i <= current
                                    ? AppColors.teal
                                    : AppColors.border,
                              ),
                            ),
                          _Dot(
                            index: i,
                            state: i < current
                                ? _StepState.done
                                : i == current
                                ? _StepState.current
                                : _StepState.todo,
                          ),
                          const SizedBox(width: Gap.sm),
                          Text(
                            steps[i],
                            style: theme.textTheme.bodyMedium?.copyWith(
                              fontWeight: i == current
                                  ? FontWeight.w700
                                  : FontWeight.w400,
                              color: i <= current
                                  ? AppColors.navy
                                  : AppColors.textMuted,
                            ),
                          ),
                        ],
                      ],
                    );
            },
          ),
        ),
      ),
    );
  }
}

enum _StepState { done, current, todo }

class _Dot extends StatelessWidget {
  const _Dot({required this.index, required this.state});
  final int index;
  final _StepState state;

  @override
  Widget build(BuildContext context) {
    final filled = state != _StepState.todo;
    return Container(
      width: 28,
      height: 28,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: filled ? AppColors.teal : AppColors.white,
        border: Border.all(color: filled ? AppColors.teal : AppColors.border),
      ),
      child: state == _StepState.done
          ? const Icon(Icons.check, size: 16, color: Colors.white)
          : Text(
              '${index + 1}',
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: filled ? Colors.white : AppColors.textMuted,
              ),
            ),
    );
  }
}

/// Teal notice on operational (working) demo pages.
class DemoOperationNotice extends StatelessWidget {
  const DemoOperationNotice({super.key, required this.text});
  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(Gap.md),
      decoration: BoxDecoration(
        color: AppColors.teal.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppColors.teal.withValues(alpha: 0.3)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.science_outlined, size: 18, color: AppColors.teal),
          const SizedBox(width: Gap.sm),
          Expanded(child: Text(text, style: const TextStyle(fontSize: 13.5))),
        ],
      ),
    );
  }
}

/// Coloured message box (success, warning, error, info).
class MessageBox extends StatelessWidget {
  const MessageBox({
    super.key,
    required this.tone,
    required this.message,
    this.title,
  });

  final Tone tone;
  final String? title;
  final String message;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.all(Gap.md),
        decoration: BoxDecoration(
          color: tone.color.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: tone.color.withValues(alpha: 0.35)),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(tone.icon, color: tone.color, size: 20),
            const SizedBox(width: Gap.sm),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (title != null)
                    Text(
                      title!,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  Text(message),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Shows why an operation failed, in plain English.
class FailureBox extends StatelessWidget {
  const FailureBox({super.key, required this.error});
  final Object error;

  @override
  Widget build(BuildContext context) {
    final message = error is AppFailure
        ? (error as AppFailure).message
        : 'Something went wrong. Nothing was changed. Please try again.';
    return MessageBox(tone: Tone.danger, title: 'Not done', message: message);
  }
}

/// Large confirmation panel shown after a successful operation.
class SuccessPanel extends StatelessWidget {
  const SuccessPanel({
    super.key,
    required this.title,
    required this.message,
    this.children = const [],
    this.actions = const [],
    this.tone = Tone.success,
  });

  final String title;
  final String message;
  final List<Widget> children;
  final List<Widget> actions;
  final Tone tone;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.xl),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: tone.color.withValues(alpha: 0.12),
                    shape: BoxShape.circle,
                  ),
                  child: Icon(
                    tone == Tone.success ? Icons.check_circle : tone.icon,
                    color: tone.color,
                    size: 28,
                  ),
                ),
                const SizedBox(width: Gap.md),
                Expanded(
                  child: Wrap(
                    spacing: Gap.sm,
                    runSpacing: Gap.xs,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Semantics(
                        header: true,
                        liveRegion: true,
                        child: Text(title, style: theme.textTheme.titleLarge),
                      ),
                      const DemoTag(),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.md),
            Text(message),
            if (children.isNotEmpty) ...[
              const SizedBox(height: Gap.lg),
              ...children,
            ],
            if (actions.isNotEmpty) ...[
              const SizedBox(height: Gap.lg),
              Wrap(spacing: Gap.sm, runSpacing: Gap.sm, children: actions),
            ],
          ],
        ),
      ),
    );
  }
}

/// Back / Next bar at the bottom of a step.
class StepButtons extends StatelessWidget {
  const StepButtons({
    super.key,
    this.onBack,
    required this.onNext,
    required this.nextLabel,
    this.busy = false,
    this.nextIcon = Icons.arrow_forward,
  });

  final VoidCallback? onBack;
  final VoidCallback? onNext;
  final String nextLabel;
  final IconData nextIcon;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: Gap.sm,
      runSpacing: Gap.sm,
      alignment: WrapAlignment.end,
      children: [
        if (onBack != null)
          OutlinedButton.icon(
            onPressed: busy ? null : onBack,
            icon: const Icon(Icons.arrow_back),
            label: const Text('Back'),
          ),
        FilledButton.icon(
          onPressed: busy ? null : onNext,
          icon: busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(
                    strokeWidth: 2,
                    color: Colors.white,
                  ),
                )
              : Icon(nextIcon),
          label: Text(nextLabel),
        ),
      ],
    );
  }
}

/// Lists the demo eligibility checks with pass / fail icons.
class EligibilityCard extends StatelessWidget {
  const EligibilityCard({
    super.key,
    required this.report,
    this.title = 'Can you do this? (demo eligibility check)',
    this.note,
  });

  final EligibilityReport report;
  final String title;

  /// Explanation under the title; defaults to the document-eligibility wording.
  final String? note;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: theme.textTheme.titleMedium),
            const SizedBox(height: Gap.xs),
            Text(
              note ??
                  'Demo-only policy (${report.policyId}): documents count if they are on file and not rejected or expired. They are NOT verified – the automatic OCR only compares them with a synthetic academic registry.',
              style: theme.textTheme.bodySmall?.copyWith(
                color: AppColors.textMuted,
              ),
            ),
            const SizedBox(height: Gap.sm),
            for (final c in report.checks)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: Gap.xs),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      c.passed ? Icons.check_circle : Icons.cancel,
                      size: 20,
                      color: c.passed ? AppColors.success : AppColors.danger,
                    ),
                    const SizedBox(width: Gap.sm),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            c.label,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          Text(
                            c.detail,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: AppColors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// "← All batches" style link.
class BackLink extends StatelessWidget {
  const BackLink({super.key, required this.label, required this.path});
  final String label;
  final String path;

  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.centerLeft,
    child: TextButton.icon(
      onPressed: () => context.go(path),
      icon: const Icon(Icons.arrow_back),
      label: Text(label),
    ),
  );
}

/// A tappable date field that opens the Material date picker.
class DateField extends StatelessWidget {
  const DateField({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
    required this.firstDate,
    required this.lastDate,
    this.errorText,
    this.helperText,
    this.fieldKey,
  });

  final String label;
  final DateTime? value;
  final ValueChanged<DateTime> onChanged;
  final DateTime firstDate;
  final DateTime lastDate;
  final String? errorText;
  final String? helperText;
  final Key? fieldKey;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      key: fieldKey,
      borderRadius: BorderRadius.circular(8),
      onTap: () async {
        final picked = await showDatePicker(
          context: context,
          initialDate: value ?? firstDate,
          firstDate: firstDate,
          lastDate: lastDate,
          helpText: label,
        );
        if (picked != null) {
          onChanged(DateTime.utc(picked.year, picked.month, picked.day));
        }
      },
      child: InputDecorator(
        decoration: InputDecoration(
          labelText: label,
          errorText: errorText,
          helperText: helperText,
          suffixIcon: const Icon(Icons.calendar_today_outlined),
        ),
        child: Text(value == null ? 'Choose a date' : formatDate(value!)),
      ),
    );
  }
}

/// Simple table-like list of label/value rows for reviews.
class SummaryList extends StatelessWidget {
  const SummaryList({super.key, required this.rows});
  final List<(String, String)> rows;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      children: [
        for (final (label, value) in rows)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(
                  width: 140,
                  child: Text(
                    label,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: AppColors.textMuted,
                    ),
                  ),
                ),
                Expanded(
                  child: Text(
                    value,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

/// One carton row: icon, ID, QR, details, optional trailing widget.
class CartonRow extends StatelessWidget {
  const CartonRow({
    super.key,
    required this.id,
    required this.detail,
    this.qr,
    this.icon = Icons.inventory_2_outlined,
    this.iconColor = AppColors.navy,
    this.trailing,
  });

  final String id;
  final String? qr;
  final String detail;
  final IconData icon;
  final Color iconColor;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Icon(icon, size: 20, color: iconColor),
          const SizedBox(width: Gap.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  qr == null ? id : '$id  ·  $qr',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                Text(
                  detail,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.textMuted,
                  ),
                ),
              ],
            ),
          ),
          ?trailing,
        ],
      ),
    );
  }
}
