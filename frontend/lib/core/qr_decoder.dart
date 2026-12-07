// Local QR decoding (Stage 5) – pure Dart, runs in the browser and in tests.
//
// No network service and no CDN is involved: images and camera frames are
// decoded on the device with the `zxing2` port of ZXing. Only the decoded
// TEXT is sent to the server, which validates it like a typed code.

import 'dart:typed_data';

import 'package:image/image.dart' as img;
import 'package:zxing2/qrcode.dart';

/// Result of decoding one picture.
class QrDecodeResult {
  const QrDecodeResult._(this.code, this.problem);

  /// The single QR text found, e.g. `QR-PKG-013`.
  final String? code;

  /// Plain-English reason when there is no single code.
  final String? problem;

  bool get ok => code != null;

  static const unreadable = QrDecodeResult._(
    null,
    'No QR code could be read in this picture. Use a sharp, straight image of one carton label.',
  );
  static const unsupported = QrDecodeResult._(
    null,
    'This file is not a PNG or JPEG image.',
  );
  static QrDecodeResult several(Set<String> codes) => QrDecodeResult._(
    null,
    'This picture contains several QR codes (${codes.join(', ')}). Use an image of ONE carton label.',
  );
}

/// Decodes RGBA pixels (camera frame / canvas). Returns the text or null.
String? decodeRgba(Uint8List rgba, int width, int height) {
  final pixels = Int32List(width * height);
  for (var i = 0, j = 0; i < pixels.length; i++, j += 4) {
    pixels[i] =
        (0xFF << 24) | (rgba[j] << 16) | (rgba[j + 1] << 8) | rgba[j + 2];
  }
  return _decodePixels(pixels, width, height);
}

String? _decodePixels(Int32List argb, int width, int height) {
  final source = RGBLuminanceSource(width, height, argb);
  for (final binarizer in [
    HybridBinarizer(source),
    GlobalHistogramBinarizer(source),
  ]) {
    try {
      final r = QRCodeReader().decode(
        BinaryBitmap(binarizer),
        hints: DecodeHints()..put(DecodeHintType.tryHarder),
      );
      return r.text;
    } on ReaderException {
      continue;
    } catch (_) {
      continue;
    }
  }
  return null;
}

String? _decodeImage(img.Image image) {
  final rgba = image
      .convert(format: img.Format.uint8, numChannels: 4)
      .getBytes(order: img.ChannelOrder.rgba);
  return decodeRgba(rgba, image.width, image.height);
}

/// Decodes a picked PNG / JPEG file. Several different codes in one picture are
/// reported as ambiguous (whole image + its four quarters are checked).
QrDecodeResult decodeQrImageBytes(Uint8List bytes) {
  final isPng =
      bytes.length > 8 &&
      bytes[0] == 0x89 &&
      bytes[1] == 0x50 &&
      bytes[2] == 0x4E;
  final isJpeg =
      bytes.length > 3 &&
      bytes[0] == 0xFF &&
      bytes[1] == 0xD8 &&
      bytes[2] == 0xFF;
  if (!isPng && !isJpeg) return QrDecodeResult.unsupported;
  img.Image? image;
  try {
    image = img.decodeImage(bytes);
  } catch (_) {
    image = null;
  }
  if (image == null) return QrDecodeResult.unsupported;
  // Large photos are scaled down: QR finder patterns survive, decoding is faster.
  if (image.width > 1400 || image.height > 1400) {
    image = img.copyResize(
      image,
      width: image.width >= image.height ? 1400 : null,
      height: image.height > image.width ? 1400 : null,
    );
  }
  final found = <String>{};
  final whole = _decodeImage(image);
  if (whole != null) found.add(whole);
  final w2 = image.width ~/ 2, h2 = image.height ~/ 2;
  if (w2 > 60 && h2 > 60) {
    for (final (x, y) in [(0, 0), (w2, 0), (0, h2), (w2, h2)]) {
      final part = _decodeImage(
        img.copyCrop(image, x: x, y: y, width: w2, height: h2),
      );
      if (part != null) found.add(part);
    }
  }
  if (found.isEmpty) return QrDecodeResult.unreadable;
  if (found.length > 1) return QrDecodeResult.several(found);
  return QrDecodeResult._(found.single, null);
}
