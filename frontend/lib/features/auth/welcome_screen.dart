import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../core/tokens.dart';
import '../../repositories/providers.dart';
import 'auth_scaffold.dart';
import 'demo_account_picker.dart';

class WelcomeScreen extends ConsumerWidget {
  const WelcomeScreen({super.key});

  void _openDemoPicker(BuildContext context) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      constraints: const BoxConstraints(maxWidth: 560),
      builder: (sheetContext) => SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(Gap.xl, 0, Gap.xl, Gap.xl),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Choose a demo account',
              style: Theme.of(sheetContext).textTheme.titleLarge,
            ),
            const SizedBox(height: Gap.xs),
            const Text(
              'Each role opens its own portal with fictional data.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.lg),
            // Signing in triggers a redirect, which also closes this sheet.
            const DemoAccountPicker(),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    // Stage 13: the public cloud app has no shared demo accounts and no
    // local-only data, so it neither offers the picker nor describes local mode.
    final cloud = ref.watch(appConfigProvider).isCloud;
    return AuthScaffold(
      title: 'Welcome to PharmaSentinel AI',
      subtitle:
          'A shared workspace for manufacturers, warehouses, drivers, distributors, '
          'pharmacies and the regulator to trace high-risk medicines.',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          FilledButton.icon(
            onPressed: () => context.go(Routes.login),
            icon: const Icon(Icons.login),
            label: const Text('Sign in'),
          ),
          const SizedBox(height: Gap.md),
          OutlinedButton.icon(
            onPressed: () => context.go(Routes.register),
            icon: const Icon(Icons.person_add_alt),
            label: const Text('Create an account'),
          ),
          if (!cloud) ...[
            const SizedBox(height: Gap.md),
            TextButton.icon(
              onPressed: () => _openDemoPicker(context),
              icon: const Icon(Icons.play_circle_outline),
              label: const Text('Try a demo account'),
            ),
          ],
          const SizedBox(height: Gap.xl),
          Container(
            padding: const EdgeInsets.all(Gap.lg),
            decoration: BoxDecoration(
              color: AppColors.slateBackground,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const Icon(Icons.school_outlined, color: AppColors.navy),
                    const SizedBox(width: Gap.sm),
                    Expanded(
                      child: Text(
                        'About this prototype',
                        style: theme.textTheme.titleSmall,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: Gap.sm),
                Text(
                  cloud
                      ? 'This is an academic prototype for a private demonstration. '
                            'All organisations, people, licences and medicine records are '
                            'fictional. It is not a government-authorised system and is not '
                            'connected to any government service. Data is kept in the '
                            "project's own Firebase project and a private project blockchain."
                      : 'This is an academic prototype. All organisations, people, licences '
                            'and medicine records are fictional. In Emulator/API mode the data stays '
                            'on this computer (local emulators, local test blockchain); nothing is '
                            'sent to any government system or public network.',
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
