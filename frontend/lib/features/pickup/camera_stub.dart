// Non-browser builds (and widget tests): no camera. The dialog explains why.
import 'package:flutter/widgets.dart';

class CameraSession {
  CameraSession({required this.onCode, required this.onProblem});
  final void Function(String code) onCode;
  final void Function(String problem) onProblem;

  static bool get supported => false;

  Widget view() => const SizedBox.shrink();

  Future<void> start() async => onProblem(
    'Camera scanning works in the web app (Chrome). Use "Scan from image" or type the code.',
  );

  void stop() {}
}
