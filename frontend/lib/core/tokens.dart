import 'package:flutter/material.dart';

/// Brand colours from blueprint section 13. Keep every colour used by the UI
/// here so the palette can be changed in one place.
abstract final class AppColors {
  static const navy = Color(0xFF102D4F);
  static const navyDark = Color(0xFF0A1F38);
  static const teal = Color(0xFF0D9488);
  static const tealLight = Color(0xFFCCFBF1);
  static const slateBackground = Color(0xFFF1F5F9);
  static const white = Color(0xFFFFFFFF);
  static const text = Color(0xFF334155);
  static const textMuted = Color(0xFF64748B);
  static const border = Color(0xFFE2E8F0);

  // Semantic states (always paired with text and an icon, never colour alone).
  static const info = Color(0xFF2563EB);
  static const success = Color(0xFF16A34A);
  static const warning = Color(0xFFD97706);
  static const danger = Color(0xFFDC2626);
}

/// Spacing scale in logical pixels.
abstract final class Gap {
  static const xs = 4.0;
  static const sm = 8.0;
  static const md = 12.0;
  static const lg = 16.0;
  static const xl = 24.0;
  static const xxl = 32.0;
}

/// Layout breakpoints from blueprint section 13.
abstract final class Breakpoints {
  /// Below this width: mobile layout with bottom navigation.
  static const medium = 600.0;

  /// From this width: desktop layout with sidebar.
  static const expanded = 1024.0;

  /// Maximum width of page content on very large screens.
  static const maxContentWidth = 1280.0;
}

enum ScreenSize { compact, medium, expanded }

ScreenSize screenSizeForWidth(double width) {
  if (width < Breakpoints.medium) return ScreenSize.compact;
  if (width < Breakpoints.expanded) return ScreenSize.medium;
  return ScreenSize.expanded;
}

extension ScreenSizeContext on BuildContext {
  ScreenSize get screenSize =>
      screenSizeForWidth(MediaQuery.sizeOf(this).width);
}

/// Visual tone of a status. Each tone has a colour AND an icon so that status
/// is never communicated by colour alone.
enum Tone {
  neutral(AppColors.textMuted, Icons.circle_outlined),
  info(AppColors.info, Icons.info_outline),
  success(AppColors.success, Icons.check_circle_outline),
  warning(AppColors.warning, Icons.warning_amber_rounded),
  danger(AppColors.danger, Icons.error_outline),
  brand(AppColors.teal, Icons.verified_outlined);

  const Tone(this.color, this.icon);
  final Color color;
  final IconData icon;
}
