import '../models/compliance.dart';
import 'file_actions_stub.dart'
    if (dart.library.js_interop) 'file_actions_web.dart'
    if (dart.library.io) 'file_actions_native.dart'
    as impl;

/// Saves a downloaded file to the user's Downloads folder (web; Android 10+:
/// Downloads via MediaStore, older Android: share sheet).
Future<void> saveDownloadedFile(FileDownload file) => impl.saveFile(file);

/// Opens a downloaded file in a new browser tab / Android viewer app, e.g. to
/// print labels. Falls back to saving when the browser blocks the new tab.
/// Returns false when it had to fall back.
Future<bool> openDownloadedFile(FileDownload file) => impl.openFile(file);
