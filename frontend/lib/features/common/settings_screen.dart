import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/shell/app_shell.dart' show confirmAndSignOut;
import '../../core/tokens.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  bool _resetting = false;

  Future<void> _reset() async {
    final ok = await showConfirmDialog(
      context,
      title: 'Reset demo data?',
      message:
          'All demo records (alerts, notifications, profile edits and new '
          'registrations) return to their original state. This cannot be undone.',
      confirmLabel: 'Reset demo',
      destructive: true,
    );
    if (!ok) return;
    setState(() => _resetting = true);
    await ref.read(sessionProvider.notifier).resetDemo();
    if (!mounted) return;
    setState(() => _resetting = false);
    showMessage(context, 'Demo data has been reset.', success: true);
  }

  Widget _apiModeDemoData() {
    return const SectionCard(
      title: 'Demo data (Emulator/API mode)',
      subtitle: 'Shared by every browser session on this computer.',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Records are stored in the local Firestore emulator, so they stay after a page '
            'reload and every signed-in session sees the same data (refreshed every few '
            'seconds, or with the refresh button at the top).',
          ),
          SizedBox(height: Gap.md),
          Text(
            'Resetting the shared database is a developer action, not an app button: on '
            r'this computer run scripts\reset-demo-data.ps1. It asks for confirmation and '
            'then reloads the exact demo baseline.',
            key: ValueKey('reset-demo-api-note'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isApi = ref.watch(appConfigProvider).isApi;
    return PageBody(
      children: [
        const PageHeader(
          title: 'Settings',
          subtitle: 'Appearance, demo data and sign out.',
        ),
        SectionCard(
          title: 'Appearance',
          child: ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.palette_outlined),
            title: const Text('Theme'),
            subtitle: const Text(
              'Light theme. A dark theme is planned for a later stage.',
            ),
            trailing: TextButton(
              onPressed: () => showFutureFeatureDialog(
                context,
                feature: 'Dark theme',
                stage: 2,
              ),
              child: const Text('Learn more'),
            ),
          ),
        ),
        if (isApi) _apiModeDemoData(),
        if (!isApi)
          SectionCard(
            title: 'Demo data',
            subtitle: 'All data lives in this browser tab only.',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  'Use "Reset demo" before a presentation to restore every record to '
                  'its original seeded state.',
                ),
                const SizedBox(height: Gap.md),
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    key: const ValueKey('reset-demo'),
                    style: OutlinedButton.styleFrom(
                      foregroundColor: AppColors.danger,
                    ),
                    onPressed: _resetting ? null : _reset,
                    icon: const Icon(Icons.restart_alt),
                    label: Text(_resetting ? 'Resetting…' : 'Reset demo'),
                  ),
                ),
              ],
            ),
          ),
        SectionCard(
          title: 'Session',
          child: Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.icon(
              key: const ValueKey('settings-sign-out'),
              onPressed: () => confirmAndSignOut(context, ref),
              icon: const Icon(Icons.logout),
              label: const Text('Sign out'),
            ),
          ),
        ),
      ],
    );
  }
}
