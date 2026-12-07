import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/tokens.dart';
import '../../repositories/providers.dart';

/// Persistent "mock banner" shown on every signed-in page. It also names the
/// application mode (Mock mode vs Emulator/API mode).
class DemoBanner extends ConsumerWidget {
  const DemoBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(appConfigProvider);
    final text =
        'Academic prototype · fictional demo data · no real verification or '
        'government connection · ${config.isApi ? 'local test blockchain · ' : ''}${config.modeLabel}';
    return Semantics(
      container: true,
      label:
          'Academic prototype. All data is fictional demo data. ${config.modeLabel}.',
      excludeSemantics: true,
      child: Container(
        key: ValueKey(config.isApi ? 'mode-api' : 'mode-mock'),
        width: double.infinity,
        color: const Color(0xFFFFF7E6),
        padding: const EdgeInsets.symmetric(horizontal: Gap.lg, vertical: 6),
        child: Row(
          children: [
            Icon(
              config.isApi ? Icons.dns_outlined : Icons.science_outlined,
              size: 16,
              color: AppColors.warning,
            ),
            const SizedBox(width: Gap.sm),
            Expanded(
              child: Text(
                text,
                style: const TextStyle(
                  fontSize: 12.5,
                  color: Color(0xFF7C4A03),
                ),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Small inline tag marking a value as demo / simulated.
class DemoTag extends StatelessWidget {
  const DemoTag({super.key, this.label = 'Demo data'});
  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(
        color: const Color(0xFFFFF7E6),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFFCD9A0)),
      ),
      child: Text(
        label,
        style: const TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          color: Color(0xFF7C4A03),
        ),
      ),
    );
  }
}
