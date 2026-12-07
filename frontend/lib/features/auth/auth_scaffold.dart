import 'package:flutter/material.dart';

import '../../core/tokens.dart';
import '../../shared/widgets/brand.dart';
import '../../shared/widgets/demo_banner.dart';

/// Layout for signed-out pages: a navy brand panel beside the form on wide
/// screens, a single centred column on phones.
class AuthScaffold extends StatelessWidget {
  const AuthScaffold({
    super.key,
    required this.title,
    required this.child,
    this.subtitle,
    this.onBack,
  });

  final String title;
  final String? subtitle;
  final Widget child;
  final VoidCallback? onBack;

  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= Breakpoints.expanded;
    final theme = Theme.of(context);

    final form = Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(
          horizontal: Gap.xl,
          vertical: Gap.xl,
        ),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 460),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (!wide) ...[
                const Align(
                  alignment: Alignment.centerLeft,
                  child: BrandWordmark(),
                ),
                const SizedBox(height: Gap.xl),
              ],
              if (onBack != null)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: onBack,
                    icon: const Icon(Icons.arrow_back),
                    label: const Text('Back'),
                  ),
                ),
              Semantics(
                header: true,
                child: Text(title, style: theme.textTheme.headlineSmall),
              ),
              if (subtitle != null) ...[
                const SizedBox(height: Gap.xs),
                Text(
                  subtitle!,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    color: AppColors.textMuted,
                  ),
                ),
              ],
              const SizedBox(height: Gap.xl),
              child,
            ],
          ),
        ),
      ),
    );

    return Scaffold(
      backgroundColor: AppColors.white,
      body: SafeArea(
        child: Column(
          children: [
            const DemoBanner(),
            Expanded(
              child: wide
                  ? Row(
                      children: [
                        const Expanded(flex: 5, child: _BrandPanel()),
                        Expanded(flex: 6, child: form),
                      ],
                    )
                  : form,
            ),
          ],
        ),
      ),
    );
  }
}

class _BrandPanel extends StatelessWidget {
  const _BrandPanel();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      color: AppColors.navy,
      padding: const EdgeInsets.all(48),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const BrandWordmark(light: true, markSize: 44),
          const Spacer(),
          Text(
            'Trace every carton of high-risk medicine – from factory to patient.',
            style: theme.textTheme.headlineSmall?.copyWith(
              color: AppColors.white,
              height: 1.3,
            ),
          ),
          const SizedBox(height: Gap.xl),
          for (final (icon, text) in const [
            (
              Icons.qr_code_2,
              'Track batches and cartons through every handover',
            ),
            (
              Icons.verified_outlined,
              'Verify licences, scans and prescriptions',
            ),
            (
              Icons.shield_outlined,
              'Protect patients with live surveillance alerts',
            ),
          ])
            Padding(
              padding: const EdgeInsets.only(bottom: Gap.md),
              child: Row(
                children: [
                  Icon(icon, color: AppColors.teal),
                  const SizedBox(width: Gap.md),
                  Expanded(
                    child: Text(
                      text,
                      style: const TextStyle(
                        color: Color(0xFFD6E0EB),
                        fontSize: 15,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          const Spacer(),
          const Text(
            'Academic prototype · Vishwakarma Institute of Technology, Pune · '
            'CSE (Data Science) · Group TY-C16',
            style: TextStyle(color: Color(0xFF8FA6C1), fontSize: 12),
          ),
        ],
      ),
    );
  }
}
