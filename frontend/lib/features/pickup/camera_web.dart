// Browser camera for QR scanning (Chrome). Frames are drawn into an off-screen
// canvas and decoded LOCALLY in Dart (core/qr_decoder.dart). No video is
// stored, uploaded or sent anywhere, the microphone is never requested, and
// no third-party script or CDN is loaded.

import 'dart:async';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';
import 'dart:typed_data';
import 'dart:ui_web' as ui_web;

import 'package:flutter/widgets.dart';
import 'package:web/web.dart' as web;

import '../../core/qr_decoder.dart';

int _views = 0;

class CameraSession {
  CameraSession({required this.onCode, required this.onProblem});

  /// Called with each decoded text (the widget de-duplicates).
  final void Function(String code) onCode;

  /// Plain-English problem (permission denied, no camera, unsupported …).
  final void Function(String problem) onProblem;

  late final String viewType = 'pharmasentinel-qr-camera-${_views++}';
  final web.HTMLVideoElement _video = web.HTMLVideoElement();
  final web.HTMLCanvasElement _canvas = web.HTMLCanvasElement();
  web.MediaStream? _stream;
  Timer? _timer;
  bool _stopped = false;

  static bool get supported {
    try {
      return web.window.isSecureContext &&
          (web.window.navigator as JSObject).has('mediaDevices');
    } catch (_) {
      return false;
    }
  }

  Widget view() {
    ui_web.platformViewRegistry.registerViewFactory(viewType, (int _) {
      _video
        ..autoplay = true
        ..muted = true
        ..setAttribute('playsinline', 'true')
        ..style.width = '100%'
        ..style.height = '100%'
        ..style.objectFit = 'cover';
      return _video;
    });
    return HtmlElementView(viewType: viewType);
  }

  /// Asks for camera permission (only now – when the scanner opens).
  Future<void> start() async {
    if (!supported) {
      onProblem(
        'This browser cannot use a camera here. Use "Scan from image" or type the code.',
      );
      return;
    }
    try {
      final constraints = web.MediaStreamConstraints(
        video: {'facingMode': 'environment'}.jsify()!,
        audio: false.toJS,
      );
      _stream = await web.window.navigator.mediaDevices
          .getUserMedia(constraints)
          .toDart;
      if (_stopped) {
        _release();
        return;
      }
      _video.srcObject = _stream;
      await _video.play().toDart;
      _timer = Timer.periodic(
        const Duration(milliseconds: 400),
        (_) => _grab(),
      );
    } catch (e) {
      final text = e.toString();
      onProblem(
        text.contains('NotAllowed') || text.contains('Permission')
            ? 'Camera permission was refused. Allow the camera in the browser (the icon in the address bar), '
                  'or use "Scan from image" or type the code.'
            : text.contains('NotFound') || text.contains('Overconstrained')
            ? 'No camera was found on this computer. Use "Scan from image" or type the code.'
            : text.contains('NotReadable')
            ? 'The camera is being used by another program. Close it and try again.'
            : 'The camera could not be started. Use "Scan from image" or type the code.',
      );
    }
  }

  bool _busy = false;

  void _grab() {
    if (_busy || _stopped || _video.readyState < 2) return;
    final vw = _video.videoWidth, vh = _video.videoHeight;
    if (vw == 0 || vh == 0) return;
    _busy = true;
    try {
      final scale = vw > 640 ? 640 / vw : 1.0;
      final w = (vw * scale).round(), h = (vh * scale).round();
      _canvas
        ..width = w
        ..height = h;
      final ctx = _canvas.getContext('2d') as web.CanvasRenderingContext2D;
      ctx.drawImage(_video, 0, 0, w, h);
      final data = ctx.getImageData(0, 0, w, h).data.toDart;
      final code = decodeRgba(Uint8List.view(data.buffer), w, h);
      if (code != null) onCode(code);
    } catch (_) {
      // A single bad frame is ignored; the next one is tried.
    } finally {
      _busy = false;
    }
  }

  void _release() {
    final s = _stream;
    if (s != null) {
      for (final t in s.getTracks().toDart) {
        t.stop();
      }
    }
    _stream = null;
    _video.srcObject = null;
  }

  /// Releases the camera (also when the dialog closes or the page changes).
  void stop() {
    _stopped = true;
    _timer?.cancel();
    _release();
  }
}
