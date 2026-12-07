import 'package:flutter/material.dart';

import '../../core/tokens.dart';

/// Scrollable page body with consistent padding and a max content width.
class PageBody extends StatelessWidget {
  const PageBody({super.key, required this.children});
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final compact = context.screenSize == ScreenSize.compact;
    final pad = compact ? Gap.lg : Gap.xl;
    return ListView(
      padding: EdgeInsets.fromLTRB(pad, pad, pad, Gap.xxl),
      children: [
        Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(
              maxWidth: Breakpoints.maxContentWidth,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: _spaced(children),
            ),
          ),
        ),
      ],
    );
  }

  static List<Widget> _spaced(List<Widget> items) => [
    for (var i = 0; i < items.length; i++) ...[
      if (i > 0) const SizedBox(height: Gap.lg),
      items[i],
    ],
  ];
}

/// Page title, short explanation and optional actions.
class PageHeader extends StatelessWidget {
  const PageHeader({
    super.key,
    required this.title,
    this.subtitle,
    this.actions = const [],
    this.badge,
  });

  final String title;
  final String? subtitle;
  final List<Widget> actions;
  final Widget? badge;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final heading = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Semantics(
              header: true,
              child: Text(title, style: theme.textTheme.headlineSmall),
            ),
            ?badge,
          ],
        ),
        if (subtitle != null) ...[
          const SizedBox(height: Gap.xs),
          Text(
            subtitle!,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: AppColors.textMuted,
            ),
          ),
        ],
      ],
    );
    if (actions.isEmpty) return heading;
    return Wrap(
      spacing: Gap.lg,
      runSpacing: Gap.md,
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.end,
      children: [
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: heading,
        ),
        Wrap(spacing: Gap.sm, runSpacing: Gap.sm, children: actions),
      ],
    );
  }
}

/// Two columns on wide screens, a single stacked column on narrow screens.
class ResponsiveColumns extends StatelessWidget {
  const ResponsiveColumns({
    super.key,
    required this.left,
    required this.right,
    this.breakpoint = 900,
    this.leftFlex = 3,
    this.rightFlex = 2,
  });

  final List<Widget> left;
  final List<Widget> right;
  final double breakpoint;
  final int leftFlex;
  final int rightFlex;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < breakpoint) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: PageBody._spaced([...left, ...right]),
          );
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              flex: leftFlex,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: PageBody._spaced(left),
              ),
            ),
            const SizedBox(width: Gap.lg),
            Expanded(
              flex: rightFlex,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: PageBody._spaced(right),
              ),
            ),
          ],
        );
      },
    );
  }
}

/// Picks a column count ≤ [max] that avoids a lonely last row
/// (e.g. 6 cards → 3 + 3 instead of 5 + 1).
int _balancedColumns(int count, int max) {
  if (count <= max) return count == 0 ? 1 : count;
  var best = max;
  var bestEmpty = (max - count % max) % max;
  for (var c = max - 1; c >= (max / 2).ceil() && c > 1; c--) {
    final empty = (c - count % c) % c;
    if (empty < bestEmpty) {
      best = c;
      bestEmpty = empty;
    }
  }
  return best;
}

/// Grid whose column count adapts to the available width.
class AdaptiveGrid extends StatelessWidget {
  const AdaptiveGrid({
    super.key,
    required this.children,
    this.minItemWidth = 200,
    this.spacing = Gap.md,
  });

  final List<Widget> children;
  final double minItemWidth;
  final double spacing;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final maxColumns = (constraints.maxWidth / minItemWidth).floor().clamp(
          1,
          6,
        );
        final columns = _balancedColumns(children.length, maxColumns);
        final width =
            (constraints.maxWidth - spacing * (columns - 1)) / columns;
        return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: [
            for (final c in children) SizedBox(width: width, child: c),
          ],
        );
      },
    );
  }
}

/// A titled white card used for every dashboard / list section.
class SectionCard extends StatelessWidget {
  const SectionCard({
    super.key,
    required this.title,
    required this.child,
    this.subtitle,
    this.action,
    this.padding = const EdgeInsets.all(Gap.lg),
  });

  final String title;
  final String? subtitle;
  final Widget? action;
  final Widget child;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: padding,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Semantics(
                        header: true,
                        child: Text(title, style: theme.textTheme.titleMedium),
                      ),
                      if (subtitle != null)
                        Text(
                          subtitle!,
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: AppColors.textMuted,
                          ),
                        ),
                    ],
                  ),
                ),
                ?action,
              ],
            ),
            const SizedBox(height: Gap.md),
            child,
          ],
        ),
      ),
    );
  }
}
