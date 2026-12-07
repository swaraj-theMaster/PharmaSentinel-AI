import 'dart:async';
import 'dart:js_interop';

import 'package:web/web.dart' as web;

import '../models/compliance.dart';

String _objectUrl(FileDownload file) {
  final blob = web.Blob(
    [file.bytes.toJS].toJS,
    web.BlobPropertyBag(type: file.mimeType),
  );
  final url = web.URL.createObjectURL(blob);
  // The tab / download keeps its own copy; free the memory a little later.
  Timer(const Duration(minutes: 2), () => web.URL.revokeObjectURL(url));
  return url;
}

Future<void> saveFile(FileDownload file) async {
  final a = web.HTMLAnchorElement()
    ..href = _objectUrl(file)
    ..download = file.fileName
    ..style.display = 'none';
  web.document.body!.append(a);
  a.click();
  a.remove();
}

Future<bool> openFile(FileDownload file) async {
  final tab = web.window.open(_objectUrl(file), '_blank');
  if (tab == null) {
    await saveFile(file);
    return false;
  }
  return true;
}
