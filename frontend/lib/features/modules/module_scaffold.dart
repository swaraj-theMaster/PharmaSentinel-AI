import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show ProviderListenable;
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/workflow.dart';

/// Standard page for a module: title, explanation, "preview" notice, content.
class ModulePage extends StatelessWidget {
  const ModulePage({
    super.key,
    required this.module,
    required this.children,
    this.actions = const [],
    this.previewNote,
    this.operationalNote,
  });

  final NavModule module;
  final List<Widget> children;
  final List<Widget> actions;

  /// Overrides the default notice text.
  final String? previewNote;

  /// When set, the page is a working Stage 2 feature: a teal "working demo"
  /// notice replaces the read-only preview notice.
  final String? operationalNote;

  @override
  Widget build(BuildContext context) {
    return PageBody(
      children: [
        PageHeader(
          title: module.label,
          subtitle: module.summary,
          badge: const DemoTag(),
          actions: actions,
        ),
        if (operationalNote != null)
          DemoOperationNotice(text: operationalNote!)
        else
          PreviewNotice(
            text:
                previewNote ??
                'Read-only preview of fictional demo records. The full workflow is '
                    'planned for ${stageLabel(module.stage)}.',
          ),
        ...children,
      ],
    );
  }
}

class PreviewNotice extends StatelessWidget {
  const PreviewNotice({super.key, required this.text});
  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(Gap.md),
      decoration: BoxDecoration(
        color: AppColors.info.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: AppColors.info.withValues(alpha: 0.25)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(
            Icons.visibility_outlined,
            size: 18,
            color: AppColors.info,
          ),
          const SizedBox(width: Gap.sm),
          Expanded(child: Text(text, style: const TextStyle(fontSize: 13.5))),
        ],
      ),
    );
  }
}

/// Honest placeholder for a module that is not implemented in Stage 1.
/// Shows no invented data.
class FutureModuleView extends StatelessWidget {
  const FutureModuleView({
    super.key,
    required this.role,
    required this.module,
    this.points = const [],
  });

  final UserRole role;
  final NavModule module;

  /// Extra plain-English points about what the module will do.
  final List<String> points;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return PageBody(
      children: [
        PageHeader(title: module.label, subtitle: module.summary),
        Card(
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
                        color: AppColors.warning.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: const Icon(
                        Icons.construction_outlined,
                        color: AppColors.warning,
                      ),
                    ),
                    const SizedBox(width: Gap.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Coming in a later stage',
                            style: theme.textTheme.titleMedium,
                          ),
                          Text(
                            stageLabel(module.stage),
                            style: const TextStyle(color: AppColors.textMuted),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: Gap.lg),
                Text(
                  'What this module will do',
                  style: theme.textTheme.titleSmall,
                ),
                const SizedBox(height: Gap.xs),
                Text(module.summary),
                for (final p in points)
                  Padding(
                    padding: const EdgeInsets.only(top: Gap.xs),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Padding(
                          padding: EdgeInsets.only(top: 3),
                          child: Icon(
                            Icons.check,
                            size: 16,
                            color: AppColors.teal,
                          ),
                        ),
                        const SizedBox(width: Gap.sm),
                        Expanded(child: Text(p)),
                      ],
                    ),
                  ),
                const SizedBox(height: Gap.lg),
                const Text(
                  'No data is shown here on purpose: showing invented results for '
                  'an unbuilt feature would be misleading.',
                  style: TextStyle(color: AppColors.textMuted, fontSize: 13),
                ),
                const SizedBox(height: Gap.lg),
                FilledButton.icon(
                  onPressed: () => context.go(role.homePath),
                  icon: const Icon(Icons.space_dashboard_outlined),
                  label: const Text('Back to dashboard'),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// Loads [ReferenceData] (names for IDs) and an extra async value together.
class WithData<T> extends ConsumerWidget {
  const WithData({
    super.key,
    required this.provider,
    required this.builder,
    this.emptyTitle = 'Nothing to show yet',
    this.emptyMessage = 'There are no demo records for your account here.',
    this.isEmpty,
  });

  final ProviderListenable<AsyncValue<T>> provider;
  final Widget Function(T data, ReferenceData refs) builder;
  final bool Function(T data)? isEmpty;
  final String emptyTitle;
  final String emptyMessage;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final refs = ref.watch(referenceDataProvider);
    final value = ref.watch(provider);
    return AsyncValueView<ReferenceData>(
      value: refs,
      onRetry: () => ref.invalidate(referenceDataProvider),
      builder: (r) => AsyncValueView<T>(
        value: value,
        onRetry: () => ref.read(dataRevisionProvider.notifier).bump(),
        builder: (data) {
          final empty =
              isEmpty?.call(data) ??
              (data is List && data.isEmpty) || data == null;
          if (empty) {
            return EmptyView(title: emptyTitle, message: emptyMessage);
          }
          return builder(data, r);
        },
      ),
    );
  }
}
