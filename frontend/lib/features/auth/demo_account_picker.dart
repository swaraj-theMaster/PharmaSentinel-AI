import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/shell/app_shell.dart' show roleIcon;
import '../../core/failures.dart';
import '../../core/tokens.dart';
import '../../mock_data/seed.dart' show demoPassword;
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';

/// Lists the six pre-seeded demo identities. Selecting one signs in with the
/// shared local-only demo password. This is an explicit demo facility, not a
/// real authentication bypass (blueprint section 04).
class DemoAccountPicker extends ConsumerStatefulWidget {
  const DemoAccountPicker({super.key});

  @override
  ConsumerState<DemoAccountPicker> createState() => _DemoAccountPickerState();
}

class _DemoAccountPickerState extends ConsumerState<DemoAccountPicker> {
  String? _busyEmail;

  Future<void> _signIn(AppUser account) async {
    setState(() => _busyEmail = account.email);
    try {
      await ref
          .read(sessionProvider.notifier)
          .signIn(account.email, demoPassword);
    } on AppFailure catch (e) {
      if (mounted) showMessage(context, e.message);
    } finally {
      if (mounted) setState(() => _busyEmail = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    // Stage 13: the public cloud app never shows shared demo accounts or the
    // local demo password.
    if (ref.watch(appConfigProvider).isCloud) return const SizedBox.shrink();
    final accounts = ref.watch(authRepositoryProvider).demoAccounts;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final a in accounts)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.sm),
            child: Material(
              color: AppColors.white,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(12),
                side: const BorderSide(color: AppColors.border),
              ),
              child: ListTile(
                key: ValueKey('demo-${a.role.wire}'),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
                leading: CircleAvatar(
                  backgroundColor: AppColors.tealLight,
                  child: Icon(
                    roleIcon(a.role),
                    color: AppColors.navy,
                    size: 20,
                  ),
                ),
                title: Text(
                  a.role.label,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                subtitle: Text(a.email),
                trailing: _busyEmail == a.email
                    ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.login),
                enabled: _busyEmail == null,
                onTap: () => _signIn(a),
              ),
            ),
          ),
        Theme(
          data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
          child: ExpansionTile(
            key: const ValueKey('more-demo-drivers'),
            tilePadding: EdgeInsets.zero,
            title: const Text(
              'More demo drivers (for testing truck allocation)',
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
            ),
            children: [
              for (final a
                  in ref.watch(authRepositoryProvider).extraDemoAccounts)
                ListTile(
                  key: ValueKey('demo-extra-${a.driverId}'),
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.local_shipping_outlined),
                  title: Text(a.displayName),
                  subtitle: Text(a.email),
                  trailing: _busyEmail == a.email
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.login, size: 20),
                  enabled: _busyEmail == null,
                  onTap: () => _signIn(a),
                ),
            ],
          ),
        ),
        const Text(
          'Demo password for every account: DemoOnly123!  (local only, never a real credential)',
          style: TextStyle(fontSize: 12.5, color: AppColors.textMuted),
        ),
      ],
    );
  }
}
