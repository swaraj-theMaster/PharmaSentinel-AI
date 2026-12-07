import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../repositories/providers.dart';
import 'router.dart';
import 'theme.dart';

class PharmaSentinelApp extends ConsumerWidget {
  const PharmaSentinelApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // API mode: periodic refresh of shared data while signed in (no-op in mock mode).
    ref.watch(liveSyncProvider);
    return MaterialApp.router(
      title: 'PharmaSentinel AI',
      debugShowCheckedModeBanner: false,
      theme: buildAppTheme(),
      themeMode: ThemeMode.light,
      routerConfig: ref.watch(routerProvider),
    );
  }
}
