import '../models/compliance.dart';
import 'failures.dart';

const _unsupported = AppFailure(
  'not_supported',
  'Saving and opening files works in the web app (Chrome).',
);

Future<void> saveFile(FileDownload file) async => throw _unsupported;

Future<bool> openFile(FileDownload file) async => throw _unsupported;
