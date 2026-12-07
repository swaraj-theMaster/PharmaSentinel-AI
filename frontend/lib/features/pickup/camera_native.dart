// Stage 14: native (Android) camera QR scanning with mobile_scanner (BSD-3,
// on-device Google ML Kit barcode model - nothing is uploaded).
//
// Only the decoded text leaves the scanner: it goes to the same backend scan
// endpoint as the web camera / image / typed code, which does ALL validation
// (unknown QR, wrong carton, not authorised, duplicate). A decoded QR code is
// never trusted by itself.
//
// On non-Android hosts (e.g. `flutter test` on Windows) there is no camera:
// the dialog shows the same fallback message as before.
import 'dart:async';
import 'dart:io' show Platform;

import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

class CameraSession {
  CameraSession({required this.onCode, required this.onProblem});
  final void Function(String code) onCode;
  final void Function(String problem) onProblem;

  static bool get supported => Platform.isAndroid;

  MobileScannerController? _controller;
  StreamSubscription<BarcodeCapture>? _sub;
  bool _reported = false;

  Widget view() {
    final c = _controller;
    if (c == null) return const SizedBox.shrink();
    return MobileScanner(
      controller: c,
      errorBuilder: (context, error) {
        _report(error);
        return const SizedBox.shrink();
      },
    );
  }

  Future<void> start() async {
    if (!supported) {
      onProblem(
        'Camera scanning works in the Android app and in the web app (Chrome). '
        'Use "Scan from image" or type the code.',
      );
      return;
    }
    final c = MobileScannerController(
      formats: const [BarcodeFormat.qrCode],
      detectionSpeed: DetectionSpeed.normal,
    );
    _controller = c;
    _sub = c.barcodes.listen((capture) {
      for (final b in capture.barcodes) {
        final v = b.rawValue?.trim();
        if (v != null && v.isNotEmpty) {
          onCode(v);
          return; // one label at a time
        }
      }
    });
  }

  void _report(MobileScannerException error) {
    if (_reported) return;
    _reported = true;
    final msg = switch (error.errorCode) {
      MobileScannerErrorCode.permissionDenied =>
        'Camera permission was not given. To scan with the camera, allow '
            'Camera for PharmaSentinel AI in Android Settings → Apps → '
            'PharmaSentinel AI → Permissions, then open this dialog again. '
            'You can also use "Scan from image" or type the code.',
      MobileScannerErrorCode.unsupported => 'This device has no usable camera. Use "Scan from image" or type the code.',
      _ =>
        'The camera could not be started. Close this dialog and try again, or '
            'use "Scan from image" / type the code.',
    };
    // errorBuilder runs during build: report after the frame.
    scheduleMicrotask(() => onProblem(msg));
  }

  void stop() {
    unawaited(_sub?.cancel());
    _sub = null;
    final c = _controller;
    _controller = null;
    if (c != null) unawaited(c.dispose());
  }
}
