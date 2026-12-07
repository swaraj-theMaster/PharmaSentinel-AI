// Stage 14: Android file handling (downloaded documents, QR label PDFs,
// CSV/PDF reports).
//
// Files are written ONLY to the app's private cache folder
// (`cache/shared_files`, cleared by Android when space is needed) and handed
// to other apps through a FileProvider content:// link with a temporary
// read grant. No storage permission is used:
// * open  -> Android "Open with" (PDF viewer, image viewer, ...)
// * save  -> Android 10+: copied to the public Downloads folder through
//            MediaStore (no permission needed); Android 7-9: the share sheet
//            (e.g. "Save to Drive / Files").
import 'dart:io';

import 'package:flutter/services.dart';

import '../models/compliance.dart';
import 'failures.dart';

const _channel = MethodChannel('pharmasentinel/files');

/// Only a plain file name is used (no folders, no "..").
String safeFileName(String name) {
  final base = name.split(RegExp(r'[\\/]')).last;
  final cleaned = base.replaceAll(RegExp(r'[^A-Za-z0-9._ -]'), '_').trim();
  if (cleaned.isEmpty || cleaned == '.' || cleaned == '..') return 'file';
  return cleaned.length > 120
      ? cleaned.substring(cleaned.length - 120)
      : cleaned;
}

Future<String> _writePrivate(FileDownload file) async {
  if (!Platform.isAndroid) {
    throw const AppFailure(
      'not_supported',
      'Saving and opening files works in the Android app and the web app.',
    );
  }
  final dir = await _channel.invokeMethod<String>('cacheDir');
  if (dir == null) {
    throw const AppFailure('file_error', 'The app storage is not available.');
  }
  final folder = Directory('$dir${Platform.pathSeparator}shared_files');
  await folder.create(recursive: true);
  final out = File(
    '${folder.path}${Platform.pathSeparator}${safeFileName(file.fileName)}',
  );
  await out.writeAsBytes(file.bytes, flush: true);
  return out.path;
}

Future<void> saveFile(FileDownload file) async {
  final path = await _writePrivate(file);
  try {
    await _channel.invokeMethod<String>('save', {
      'path': path,
      'name': safeFileName(file.fileName),
      'mime': file.mimeType,
    });
  } on PlatformException catch (e) {
    throw AppFailure('file_error', 'The file could not be saved (${e.code}).');
  }
}

Future<bool> openFile(FileDownload file) async {
  final path = await _writePrivate(file);
  try {
    final opened = await _channel.invokeMethod<bool>('open', {
      'path': path,
      'mime': file.mimeType,
    });
    return opened ?? false;
  } on PlatformException catch (e) {
    throw AppFailure(
      'file_error',
      'No app on this phone can open this file type (${e.code}).',
    );
  }
}
