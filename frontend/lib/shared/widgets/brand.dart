import 'package:flutter/material.dart';

import '../../core/tokens.dart';

/// Simple shield + trace motif. No official logos (blueprint section 13).
class BrandMark extends StatelessWidget {
  const BrandMark({super.key, this.size = 40});
  final double size;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: AppColors.navy,
        borderRadius: BorderRadius.circular(size * 0.28),
      ),
      child: Stack(
        alignment: Alignment.center,
        children: [
          Icon(Icons.shield_outlined, color: AppColors.white, size: size * 0.7),
          Icon(Icons.add, color: AppColors.teal, size: size * 0.36),
        ],
      ),
    );
  }
}

class BrandWordmark extends StatelessWidget {
  const BrandWordmark({
    super.key,
    this.light = false,
    this.showTagline = true,
    this.markSize = 40,
  });

  final bool light;
  final bool showTagline;
  final double markSize;

  @override
  Widget build(BuildContext context) {
    final color = light ? AppColors.white : AppColors.navy;
    return Semantics(
      label: 'PharmaSentinel AI. Track. Verify. Protect.',
      excludeSemantics: true,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          BrandMark(size: markSize),
          const SizedBox(width: Gap.md),
          Flexible(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(
                        text: 'PharmaSentinel ',
                        style: TextStyle(color: color),
                      ),
                      const TextSpan(
                        text: 'AI',
                        style: TextStyle(color: AppColors.teal),
                      ),
                    ],
                  ),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
                if (showTagline)
                  Text(
                    'Track. Verify. Protect.',
                    style: TextStyle(
                      fontSize: 12,
                      letterSpacing: 0.4,
                      color: light
                          ? const Color(0xFFB6C6D9)
                          : AppColors.textMuted,
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
