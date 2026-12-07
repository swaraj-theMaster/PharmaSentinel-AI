import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:qr_flutter/qr_flutter.dart';

import '../../core/file_actions.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/dialogs.dart';
import '../documents/document_widgets.dart' show describeError;

/// Exactly what is encoded in each carton's QR code: its existing stable
/// `qrId` (e.g. `QR-PKG-013`). The same text is accepted by the warehouse
/// receipt screen. Nothing else (no tokens, no personal data) is encoded.
List<CartonLabel> cartonLabels(BatchTrace trace) {
  final pkgs = [...trace.packages]..sort((a, b) => a.id.compareTo(b.id));
  return [
    for (var i = 0; i < pkgs.length; i++)
      CartonLabel(
        packageId: pkgs[i].id,
        qrPayload: pkgs[i].qrId,
        sequence: i + 1,
        cartonCount: pkgs.length,
        units: pkgs[i].initialUnits,
      ),
  ];
}

/// A real, machine-readable QR code with the human-readable text below it.
class QrBox extends StatelessWidget {
  const QrBox({super.key, required this.data, this.size = 160});
  final String data;
  final double size;

  @override
  Widget build(BuildContext context) => Column(
    mainAxisSize: MainAxisSize.min,
    children: [
      Container(
        color: Colors.white,
        padding: const EdgeInsets.all(4),
        child: QrImageView(
          data: data,
          size: size,
          version: QrVersions.auto,
          errorCorrectionLevel: QrErrorCorrectLevel.M,
          backgroundColor: Colors.white,
          semanticsLabel: 'QR code containing $data',
        ),
      ),
      const SizedBox(height: Gap.xs),
      SelectableText(
        data,
        style: const TextStyle(
          fontFamily: 'monospace',
          fontWeight: FontWeight.w700,
          letterSpacing: 0.5,
        ),
      ),
    ],
  );
}

/// Runs a download / print action with honest messages in both modes.
Future<void> runFileAction(
  BuildContext context,
  WidgetRef ref,
  Future<FileDownload> Function() fetch, {
  required bool open,
}) async {
  if (!ref.read(complianceRepositoryProvider).supportsFiles) {
    showMessage(
      context,
      'Downloading and printing labels needs Emulator/API mode '
      r'(scripts\start-all.ps1). The QR preview on screen works in both modes.',
    );
    return;
  }
  try {
    final file = await fetch();
    if (open) {
      final opened = await openDownloadedFile(file);
      if (context.mounted) {
        showMessage(
          context,
          opened
              ? 'Opened ${file.fileName} in a new tab – use the browser\'s Print button.'
              : 'Your browser blocked the new tab, so ${file.fileName} was downloaded instead.',
          success: opened,
        );
      }
    } else {
      await saveDownloadedFile(file);
      if (context.mounted) {
        showMessage(context, 'Downloaded ${file.fileName}.', success: true);
      }
    }
  } catch (e) {
    if (context.mounted) showMessage(context, describeError(e));
  }
}

/// Batch detail section: batch QR, carton QR previews, PNG download, label PDFs.
class BatchQrSection extends ConsumerWidget {
  const BatchQrSection({super.key, required this.trace});
  final BatchTrace trace;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final b = trace.batch;
    final repo = ref.watch(complianceRepositoryProvider);
    final labels = cartonLabels(trace);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Center(child: QrBox(data: b.qrPayload, size: 150)),
        const SizedBox(height: Gap.sm),
        Text(
          'The batch code contains only "${b.qrPayload}". Each carton code contains only its ID (e.g. ${labels.isEmpty ? 'QR-PKG-001' : labels.first.qrPayload}). A QR code is a traceability reference – it does not prove that a product is genuine.',
          style: Theme.of(context).textTheme.bodySmall
              ?.copyWith(color: AppColors.textMuted),
        ),
        if (!repo.supportsFiles) ...[
          const SizedBox(height: Gap.sm),
          const Text(
            'Mock mode: the QR preview works; downloads and printable labels need Emulator/API mode.',
            style: TextStyle(color: AppColors.warning),
          ),
        ],
        const SizedBox(height: Gap.md),
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          children: [
            FilledButton.icon(
              key: const Key('print-all-labels'),
              onPressed: () => runFileAction(
                context,
                ref,
                () => repo.batchLabelsPdf(b.id),
                open: true,
              ),
              icon: const Icon(Icons.print_outlined),
              label: Text('Print all ${labels.length} carton labels'),
            ),
            OutlinedButton.icon(
              key: const Key('download-all-labels'),
              onPressed: () => runFileAction(
                context,
                ref,
                () => repo.batchLabelsPdf(b.id),
                open: false,
              ),
              icon: const Icon(Icons.picture_as_pdf_outlined),
              label: const Text('Download labels (PDF)'),
            ),
            OutlinedButton.icon(
              key: const Key('download-batch-qr'),
              onPressed: () => runFileAction(
                context,
                ref,
                () => repo.batchQrPng(b.id),
                open: false,
              ),
              icon: const Icon(Icons.qr_code_2),
              label: const Text('Batch QR (PNG)'),
            ),
          ],
        ),
        const SizedBox(height: Gap.md),
        const Divider(),
        Text('Carton labels', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: Gap.xs),
        for (final l in labels)
          ListTile(
            key: Key('carton-qr-${l.packageId}'),
            contentPadding: EdgeInsets.zero,
            dense: true,
            leading: const Icon(Icons.qr_code_2, color: AppColors.teal),
            title: Text(
              '${l.packageId} · carton ${l.sequence} of ${l.cartonCount}',
            ),
            subtitle: Text('${l.qrPayload} · ${formatCount(l.units)} units'),
            trailing: TextButton(
              onPressed: () => showCartonQrDialog(context, trace, l),
              child: const Text('Show QR'),
            ),
          ),
      ],
    );
  }
}

Future<void> showCartonQrDialog(
  BuildContext context,
  BatchTrace trace,
  CartonLabel label,
) => showDialog<void>(
  context: context,
  builder: (context) => Consumer(
    builder: (context, ref, _) {
      final repo = ref.read(complianceRepositoryProvider);
      return AlertDialog(
        title: Text('Carton ${label.packageId}'),
        // Fixed width: the QR widget cannot report an intrinsic size.
        content: SizedBox(
          width: 300,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                QrBox(data: label.qrPayload, size: 220),
                const SizedBox(height: Gap.md),
                Text(
                  '${trace.product.name} · batch ${trace.batch.id} (${trace.batch.batchNumber})\n'
                  'Carton ${label.sequence} of ${label.cartonCount} · ${formatCount(label.units)} units\n'
                  'Mfd ${formatDate(trace.batch.manufacturedAt)} · Exp ${formatDate(trace.batch.expiresAt)}',
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: Gap.sm),
                const Text(
                  'Academic demo – not a real product label.',
                  style: TextStyle(color: AppColors.textMuted),
                ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => runFileAction(
              context,
              ref,
              () => repo.cartonQrPng(label.packageId),
              open: false,
            ),
            child: const Text('Download QR (PNG)'),
          ),
          TextButton(
            key: const Key('print-carton-label'),
            onPressed: () => runFileAction(
              context,
              ref,
              () => repo.cartonLabelPdf(label.packageId),
              open: true,
            ),
            child: const Text('Print label'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Close'),
          ),
        ],
      );
    },
  ),
);
