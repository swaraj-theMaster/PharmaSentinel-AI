import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/state_views.dart';

class ForbiddenScreen extends ConsumerWidget {
  const ForbiddenScreen({super.key, this.from});
  final String? from;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    final role = from == null ? null : roleForPath(from!);
    return SingleChildScrollView(
      child: AccessDeniedView(
        message: role == null
            ? 'Your account cannot open that page.'
            : 'That page belongs to the ${role.label} portal. Your account '
                  '(${user?.role.label ?? 'signed out'}) can only open its own portal.',
        action: FilledButton.icon(
          onPressed: () =>
              context.go(user == null ? Routes.welcome : homeFor(user)),
          icon: const Icon(Icons.home_outlined),
          label: const Text('Go to my dashboard'),
        ),
      ),
    );
  }
}
