import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/failures.dart';
import '../../core/file_actions.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';

/// Status → tone. "Accepted for demo" is green but never says "verified".
Tone toneForDisplay(DocumentDisplayStatus s) => switch (s) {
  DocumentDisplayStatus.submitted => Tone.info,
  DocumentDisplayStatus.underReview => Tone.info,
  DocumentDisplayStatus.acceptedForDemo => Tone.success,
  DocumentDisplayStatus.correctionRequested => Tone.warning,
  DocumentDisplayStatus.rejected => Tone.danger,
  DocumentDisplayStatus.expired => Tone.danger,
  DocumentDisplayStatus.replaced => Tone.neutral,
};

IconData iconForDisplay(DocumentDisplayStatus s) => switch (s) {
  DocumentDisplayStatus.submitted => Icons.schedule,
  DocumentDisplayStatus.underReview => Icons.manage_search,
  DocumentDisplayStatus.acceptedForDemo => Icons.task_alt,
  DocumentDisplayStatus.correctionRequested => Icons.edit_note,
  DocumentDisplayStatus.rejected => Icons.block,
  DocumentDisplayStatus.expired => Icons.event_busy,
  DocumentDisplayStatus.replaced => Icons.history,
};

/// Plain-English explanation of each status for document owners.
String explainStatus(DocumentDisplayStatus s) => switch (s) {
  DocumentDisplayStatus.submitted =>
    'Uploaded. The demo regulator has not looked at it yet.',
  DocumentDisplayStatus.underReview => 'The demo regulator is looking at it.',
  DocumentDisplayStatus.acceptedForDemo =>
    'A person accepted it for this academic demo. This is NOT real GMP, licence '
        'or government verification – OCR and registry checks come in Stage 9.',
  DocumentDisplayStatus.correctionRequested =>
    'Something needs fixing. Read the remarks and upload a corrected version '
        'with "Replace".',
  DocumentDisplayStatus.rejected => 'Not accepted. Read the reason. You can upload a new document with "Replace".',
  DocumentDisplayStatus.expired =>
    'The expiry date has passed. Upload a renewed document with "Replace".',
  DocumentDisplayStatus.replaced =>
    'A newer version was uploaded. This version is kept for the history.',
};

class DocumentStatusChip extends StatelessWidget {
  const DocumentStatusChip(this.status, {super.key});
  final DocumentDisplayStatus status;

  @override
  Widget build(BuildContext context) => StatusChip(
    status.label,
    tone: toneForDisplay(status),
    icon: iconForDisplay(status),
  );
}

String formatBytes(int? bytes) {
  if (bytes == null) return '–';
  if (bytes < 1024) return '$bytes bytes';
  if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(0)} KB';
  return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
}

/// Where a document opens for the signed-in user.
String documentRoute(AppUser user, String id) =>
    user.status == AccountStatus.active
    ? '/${user.role.wire}/documents/$id'
    : '/account-status/documents/$id';

String uploadRoute(AppUser user, {String? typeCode, String? replaces}) {
  final base = user.status == AccountStatus.active
      ? '/${user.role.wire}/documents/upload'
      : '/account-status/upload';
  final q = {'type': ?typeCode, 'replaces': ?replaces};
  return Uri(path: base, queryParameters: q.isEmpty ? null : q).toString();
}

class DocumentTile extends StatelessWidget {
  const DocumentTile({
    super.key,
    required this.document,
    this.onTap,
    this.showOwner = false,
  });
  final DocumentRecord document;
  final VoidCallback? onTap;
  final bool showOwner;

  @override
  Widget build(BuildContext context) {
    final d = document;
    return RecordTile(
      leading: LeadingIcon(
        d.isImage ? Icons.image_outlined : Icons.picture_as_pdf_outlined,
        color: toneForDisplay(d.displayStatus).color,
      ),
      title: '${d.type} · ${d.number}',
      subtitle: showOwner ? (d.ownerName ?? d.ownerId) : null,
      lines: [
        '${d.id}${d.version > 1 ? ' (version ${d.version})' : ''} · uploaded '
            '${formatDate(d.uploadedAt ?? d.submittedAt)} · valid until ${formatDate(d.expiresAt)}',
        if (d.reviewRemarks != null) 'Remarks: ${d.reviewRemarks}',
      ],
      trailing: DocumentStatusChip(d.displayStatus),
      onTap: onTap,
    );
  }
}

/// Review timeline (audit events of every version of the document).
class DocumentHistory extends StatelessWidget {
  const DocumentHistory({super.key, required this.events});
  final List<ActivityEvent> events;

  @override
  Widget build(BuildContext context) {
    if (events.isEmpty) {
      return const Text(
        'No history yet.',
        style: TextStyle(color: AppColors.textMuted),
      );
    }
    return Timeline(
      relative: false,
      entries: [
        for (final e in events.reversed)
          TimelineEntry(
            title: e.action,
            subtitle: e.actorLabel,
            time: e.occurredAt,
            icon: e.action.startsWith('Review decision')
                ? Icons.gavel
                : e.action.startsWith('Uploaded')
                ? Icons.upload_file
                : Icons.circle,
          ),
      ],
    );
  }
}

const verificationDisclaimer =
    'Not verified. Stage 4 only records a human demo review of sample files. '
    'OCR extraction and fictional-registry matching are planned for Stage 9; '
    'until then no document is ever shown as "verified".';

/// Buttons to open (new tab) and download a document's file.
class DocumentFileButtons extends ConsumerStatefulWidget {
  const DocumentFileButtons({super.key, required this.document});
  final DocumentRecord document;

  @override
  ConsumerState<DocumentFileButtons> createState() =>
      _DocumentFileButtonsState();
}

class _DocumentFileButtonsState extends ConsumerState<DocumentFileButtons> {
  bool _busy = false;

  Future<void> _go(bool open) async {
    setState(() => _busy = true);
    try {
      final file = await ref
          .read(complianceRepositoryProvider)
          .documentFile(widget.document.id);
      if (open) {
        final opened = await openDownloadedFile(file);
        if (!opened && mounted) {
          showMessage(
            context,
            'Your browser blocked the new tab, so the file was downloaded instead.',
          );
        }
      } else {
        await saveDownloadedFile(file);
        if (mounted) {
          showMessage(context, 'Downloaded ${file.fileName}.', success: true);
        }
      }
    } catch (e) {
      if (mounted) {
        showMessage(context, describeError(e));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.document.hasFile) {
      return const Text(
        'No file attached.',
        style: TextStyle(color: AppColors.textMuted),
      );
    }
    return Wrap(
      spacing: Gap.sm,
      runSpacing: Gap.sm,
      children: [
        FilledButton.tonalIcon(
          key: const Key('open-document-file'),
          onPressed: _busy ? null : () => _go(true),
          icon: const Icon(Icons.open_in_new),
          label: const Text('Open file'),
        ),
        OutlinedButton.icon(
          key: const Key('download-document-file'),
          onPressed: _busy ? null : () => _go(false),
          icon: const Icon(Icons.download),
          label: const Text('Download'),
        ),
        if (_busy)
          const Padding(
            padding: EdgeInsets.all(8),
            child: SizedBox(
              width: 18,
              height: 18,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
          ),
      ],
    );
  }
}

String describeError(Object e) =>
    e is AppFailure ? e.message : 'Something went wrong. Please try again.';

/// Small preview of an image document (loaded through the authenticated API).
class DocumentImagePreview extends ConsumerWidget {
  const DocumentImagePreview({super.key, required this.document});
  final DocumentRecord document;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!document.isImage || !document.hasFile) return const SizedBox.shrink();
    return FutureBuilder<FileDownload>(
      future: ref.read(complianceRepositoryProvider).documentFile(document.id),
      builder: (context, snap) {
        if (snap.hasError) {
          return FailureBox(error: snap.error!);
        }
        if (!snap.hasData) {
          return const SizedBox(
            height: 120,
            child: Center(child: CircularProgressIndicator()),
          );
        }
        return ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 420),
            child: Image.memory(
              snap.data!.bytes,
              fit: BoxFit.contain,
              semanticLabel: 'Preview of ${document.type} ${document.number}',
            ),
          ),
        );
      },
    );
  }
}
