import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/tokens.dart';
import '../../shared/widgets/brand.dart';
import '../../shared/widgets/state_views.dart';

class NotFoundScreen extends StatelessWidget {
  const NotFoundScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(Gap.xl),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const BrandWordmark(),
                const SizedBox(height: Gap.xl),
                EmptyView(
                  icon: Icons.travel_explore,
                  title: 'Page not found',
                  message: 'This page does not exist or is not available in this prototype.',
                  action: FilledButton.icon(
                    onPressed: () => context.go('/'),
                    icon: const Icon(Icons.home_outlined),
                    label: const Text('Go home'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
