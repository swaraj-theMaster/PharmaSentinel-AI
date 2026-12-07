import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../core/tokens.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/brand.dart';

/// Initialises the local mock session, then routes to the welcome screen or
/// the signed-in user's dashboard.
class SplashScreen extends ConsumerStatefulWidget {
  const SplashScreen({super.key});

  static const duration = Duration(milliseconds: 900);

  @override
  ConsumerState<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends ConsumerState<SplashScreen> {
  @override
  void initState() {
    super.initState();
    Future<void>.delayed(SplashScreen.duration, () {
      if (!mounted) return;
      final user = ref.read(sessionProvider);
      context.go(user == null ? Routes.welcome : homeFor(user));
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.navy,
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const BrandWordmark(light: true, markSize: 56),
            const SizedBox(height: Gap.xl),
            SizedBox(
              width: 180,
              // Determinate animation so it always finishes.
              child: TweenAnimationBuilder<double>(
                tween: Tween(begin: 0, end: 1),
                duration: SplashScreen.duration,
                builder: (_, v, _) => LinearProgressIndicator(
                  value: v,
                  color: AppColors.teal,
                  backgroundColor: AppColors.navyDark,
                ),
              ),
            ),
            const SizedBox(height: Gap.md),
            const Text(
              'Preparing demo workspace…',
              style: TextStyle(color: Color(0xFFB6C6D9)),
            ),
          ],
        ),
      ),
    );
  }
}
