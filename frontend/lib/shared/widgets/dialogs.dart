import 'package:flutter/material.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/tokens.dart';

/// Confirmation dialog. Returns true when the user confirms.
Future<bool> showConfirmDialog(
  BuildContext context, {
  required String title,
  required String message,
  required String confirmLabel,
  bool destructive = false,
}) async {
  final result = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(title),
      content: Text(message),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(false),
          child: const Text('Cancel'),
        ),
        FilledButton(
          style: destructive
              ? FilledButton.styleFrom(backgroundColor: AppColors.danger)
              : null,
          onPressed: () => Navigator.of(context).pop(true),
          child: Text(confirmLabel),
        ),
      ],
    ),
  );
  return result ?? false;
}

/// Honest explanation for an action that is not built yet. Never pretends
/// that something succeeded.
Future<void> showFutureFeatureDialog(
  BuildContext context, {
  required String feature,
  required int stage,
  String? detail,
}) {
  return showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      icon: const Icon(Icons.construction_outlined, color: AppColors.warning),
      title: Text('$feature is not available yet'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            detail ??
                'This action is part of the full PharmaSentinel AI design but is '
                    'not implemented in this Stage 1 prototype. Nothing was changed.',
          ),
          const SizedBox(height: Gap.md),
          Text(
            'Planned for ${stageLabel(stage)}.',
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
        ],
      ),
      actions: [
        FilledButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('OK, got it'),
        ),
      ],
    ),
  );
}

void showMessage(BuildContext context, String message, {bool success = false}) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(
      SnackBar(
        content: Row(
          children: [
            Icon(
              success ? Icons.check_circle_outline : Icons.info_outline,
              color: Colors.white,
            ),
            const SizedBox(width: Gap.sm),
            Expanded(child: Text(message)),
          ],
        ),
      ),
    );
}
