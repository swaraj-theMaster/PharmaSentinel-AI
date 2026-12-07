import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/workflow.dart';
import '../intel/intel_views.dart' show OcrPanel;
import 'document_widgets.dart';

/// One document: status explanation, metadata, file, versions, review history
/// and – for the regulator – the demo review decision panel.
class DocumentDetailScreen extends ConsumerWidget {
  const DocumentDetailScreen({super.key, required this.documentId});
  final String documentId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    if (user == null) return const SizedBox.shrink();
    final regulator = user.role == UserRole.regulator;
    final pending = user.status != AccountStatus.active;
    final back = regulator
        ? '/regulator/documents'
        : pending
        ? '/account-status'
        : '/${user.role.wire}/documents';
    final repo = ref.watch(complianceRepositoryProvider);
    return PageBody(
      children: [
        BackLink(
          label: regulator
              ? 'Document review'
              : pending
              ? 'Back to my application'
              : 'All documents',
          path: back,
        ),
        if (!repo.supportsFiles)
          const MessageBox(
            tone: Tone.warning,
            title: 'Needs Emulator/API mode',
            message: r'Document files, review decisions and history are stored in the local Firebase emulators. Start the app with scripts\start-all.ps1 to open documents. Mock mode only lists the sample records.',
          )
        else
          AsyncValueView<DocumentDetail?>(
            value: ref.watch(documentDetailProvider(documentId)),
            onRetry: () => ref.invalidate(documentDetailProvider(documentId)),
            builder: (detail) => detail == null
                ? const EmptyView(
                    icon: Icons.find_in_page_outlined,
                    title: 'Document not found',
                    message:
                        'It does not exist or belongs to another organisation.',
                  )
                : _DetailBody(detail: detail, user: user),
          ),
      ],
    );
  }
}

class _DetailBody extends StatelessWidget {
  const _DetailBody({required this.detail, required this.user});
  final DocumentDetail detail;
  final AppUser user;

  @override
  Widget build(BuildContext context) {
    final d = detail.document;
    final status = d.displayStatus;
    final regulator = user.role == UserRole.regulator;
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        PageHeader(
          title: '${d.type} · ${d.number}',
          subtitle:
              '${d.id}${d.version > 1 ? ' · version ${d.version}' : ''} · ${detail.owner.name}',
          badge: const DemoTag(),
        ),
        const SizedBox(height: Gap.md),
        Align(
          alignment: Alignment.centerLeft,
          child: DocumentStatusChip(status),
        ),
        const SizedBox(height: Gap.md),
        MessageBox(
          tone: toneForDisplay(status),
          title: status.label,
          message: [
            explainStatus(status),
            if (d.reviewRemarks != null)
              'Remarks from ${d.reviewedByLabel ?? 'the reviewer'}: "${d.reviewRemarks}"',
          ].join('\n\n'),
        ),
        const SizedBox(height: Gap.md),
        const MessageBox(
          tone: Tone.info,
          title: 'Not verified',
          message: verificationDisclaimer,
        ),
        const SizedBox(height: Gap.lg),
        ResponsiveColumns(
          left: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(Gap.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Details', style: theme.textTheme.titleMedium),
                    const SizedBox(height: Gap.sm),
                    SummaryList(
                      rows: [
                        ('Document ID', d.id),
                        ('Type', d.type),
                        ('Reference number', d.number),
                        (
                          'Belongs to',
                          '${detail.owner.name} (${detail.owner.id ?? d.ownerId})',
                        ),
                        ('Issuing authority', d.issuingAuthority ?? '–'),
                        (
                          'Issued',
                          d.issuedAt == null ? '–' : formatDate(d.issuedAt!),
                        ),
                        ('Valid until', formatDate(d.expiresAt)),
                        (
                          'Uploaded',
                          '${formatDateTime(d.uploadedAt ?? d.submittedAt)}${d.uploadedByLabel == null ? '' : ' by ${d.uploadedByLabel}'}',
                        ),
                        (
                          'File',
                          d.hasFile
                              ? '${d.fileName ?? '–'} · ${formatBytes(d.sizeBytes)}'
                              : 'No file',
                        ),
                        if (d.reviewedAt != null)
                          (
                            'Reviewed',
                            '${formatDateTime(d.reviewedAt!)} by ${d.reviewedByLabel ?? '–'}',
                          ),
                        ('Version', '${d.version}'),
                      ],
                    ),
                    const SizedBox(height: Gap.md),
                    DocumentFileButtons(document: d),
                    if (d.isImage) ...[
                      const SizedBox(height: Gap.md),
                      DocumentImagePreview(document: d),
                    ],
                    if (detail.canReplace) ...[
                      const SizedBox(height: Gap.lg),
                      FilledButton.icon(
                        key: const Key('replace-document'),
                        onPressed: () => context.go(
                          uploadRoute(
                            user,
                            typeCode: d.typeCode,
                            replaces: d.id,
                          ),
                        ),
                        icon: const Icon(Icons.restart_alt),
                        label: Text(
                          status == DocumentDisplayStatus.correctionRequested ||
                                  status == DocumentDisplayStatus.rejected ||
                                  status == DocumentDisplayStatus.expired
                              ? 'Upload a corrected version'
                              : 'Replace with a new version',
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            if (regulator && detail.canReview) ...[
              const SizedBox(height: Gap.lg),
              _ReviewPanel(document: d),
            ],
          ],
          right: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(Gap.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text('Versions', style: theme.textTheme.titleMedium),
                    const SizedBox(height: Gap.sm),
                    for (final v in detail.versions.reversed)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        dense: true,
                        selected: v.id == d.id,
                        title: Text('Version ${v.version} · ${v.id}'),
                        subtitle: Text(
                          '${v.displayStatus.label} · ${formatDate(v.uploadedAt ?? v.submittedAt)}',
                        ),
                        trailing: v.id == d.id
                            ? const Text('Viewing')
                            : const Icon(Icons.chevron_right),
                        onTap: v.id == d.id
                            ? null
                            : () => context.go(
                                regulator
                                    ? '/regulator/documents/${v.id}'
                                    : documentRoute(user, v.id),
                              ),
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: Gap.lg),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(Gap.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text('Review history', style: theme.textTheme.titleMedium),
                    const SizedBox(height: Gap.sm),
                    DocumentHistory(events: detail.history),
                  ],
                ),
              ),
            ),
          ],
        ),
        if (d.hasFile) ...[
          const SizedBox(height: Gap.lg),
          OcrPanel(key: ValueKey('ocr-${d.id}'), documentId: d.id),
        ],
      ],
    );
  }
}

/// Regulator: start review, then accept for demo / request correction / reject.
class _ReviewPanel extends ConsumerStatefulWidget {
  const _ReviewPanel({required this.document});
  final DocumentRecord document;

  @override
  ConsumerState<_ReviewPanel> createState() => _ReviewPanelState();
}

class _ReviewPanelState extends ConsumerState<_ReviewPanel> {
  final _remarks = TextEditingController();
  bool _busy = false;
  Object? _failure;
  String? _remarksError;
  late String _requestId = newClientRequestId('review');

  @override
  void dispose() {
    _remarks.dispose();
    super.dispose();
  }

  Future<void> _startReview() async {
    setState(() => _busy = true);
    try {
      await ref
          .read(complianceRepositoryProvider)
          .startReview(widget.document.id);
      ref.read(dataRevisionProvider.notifier).bump();
    } catch (e) {
      setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _decide(DocumentDecision decision) async {
    final remarks = _remarks.text.trim();
    if (decision != DocumentDecision.acceptForDemo && remarks.length < 5) {
      setState(
        () => _remarksError = 'Explain what is wrong so the owner can fix it (at least 5 characters).',
      );
      return;
    }
    setState(() => _remarksError = null);
    final ok = await showConfirmDialog(
      context,
      title: '${decision.label}?',
      message: switch (decision) {
        DocumentDecision.acceptForDemo =>
          'Accept ${widget.document.id} for the academic demo. This is not real verification and the document will still be shown as "not verified".',
        DocumentDecision.requestCorrection =>
          'Ask the owner to upload a corrected version of ${widget.document.id}. They will see your remarks.',
        DocumentDecision.reject =>
          'Reject ${widget.document.id}. It will no longer count for the demo eligibility rules.',
      },
      confirmLabel: decision.label,
      destructive: decision == DocumentDecision.reject,
    );
    if (!ok) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      await ref
          .read(complianceRepositoryProvider)
          .reviewDocument(widget.document.id, decision, remarks, _requestId);
      ref.read(dataRevisionProvider.notifier).bump();
      if (mounted) {
        showMessage(
          context,
          'Decision saved: ${decision.label}.',
          success: true,
        );
      }
    } on AppFailure catch (e) {
      setState(() => _failure = e);
      if (!e.outcomeUnknown) _requestId = newClientRequestId('review');
      ref.read(dataRevisionProvider.notifier).bump();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final submitted =
        widget.document.displayStatus == DocumentDisplayStatus.submitted;
    return Card(
      key: const Key('review-panel'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Demo review decision',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.xs),
            const Text(
              'Open the file, compare it with the details, then decide. Remarks are required to request a correction or reject.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            if (_failure != null) ...[
              const SizedBox(height: Gap.md),
              FailureBox(error: _failure!),
            ],
            if (submitted) ...[
              const SizedBox(height: Gap.md),
              OutlinedButton.icon(
                key: const Key('start-review'),
                onPressed: _busy ? null : _startReview,
                icon: const Icon(Icons.manage_search),
                label: const Text('Mark as under review'),
              ),
            ],
            const SizedBox(height: Gap.md),
            TextField(
              key: const Key('review-remarks'),
              controller: _remarks,
              maxLines: 3,
              maxLength: 500,
              decoration: InputDecoration(
                labelText: 'Remarks for the owner',
                hintText: 'e.g. The reference number on the file is blank.',
                errorText: _remarksError,
              ),
            ),
            const SizedBox(height: Gap.sm),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              children: [
                FilledButton.icon(
                  key: const Key('decision-accept'),
                  onPressed: _busy
                      ? null
                      : () => _decide(DocumentDecision.acceptForDemo),
                  icon: const Icon(Icons.task_alt),
                  label: const Text('Accept for demo'),
                ),
                OutlinedButton.icon(
                  key: const Key('decision-correction'),
                  onPressed: _busy
                      ? null
                      : () => _decide(DocumentDecision.requestCorrection),
                  icon: const Icon(Icons.edit_note),
                  label: const Text('Request correction'),
                ),
                OutlinedButton.icon(
                  key: const Key('decision-reject'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: AppColors.danger,
                  ),
                  onPressed: _busy
                      ? null
                      : () => _decide(DocumentDecision.reject),
                  icon: const Icon(Icons.block),
                  label: const Text('Reject'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
