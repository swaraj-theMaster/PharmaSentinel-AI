import 'dart:typed_data';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/demo_clock.dart';
import '../../core/failures.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/workflow.dart';
import 'document_widgets.dart';

/// Proposed default; the server enforces its configured limit
/// (MAX_UPLOAD_BYTES, default 10 MiB) again and checks the file content.
const maxUploadBytes = 10 * 1024 * 1024;

/// Upload (or replace) a sample document. Used by active accounts
/// (`/{role}/documents/upload`) and by pending applicants
/// (`/account-status/upload`).
class UploadDocumentScreen extends ConsumerStatefulWidget {
  const UploadDocumentScreen({super.key, this.typeCode, this.replacesId});
  final String? typeCode;
  final String? replacesId;

  @override
  ConsumerState<UploadDocumentScreen> createState() =>
      _UploadDocumentScreenState();
}

class _UploadDocumentScreenState extends ConsumerState<UploadDocumentScreen> {
  final _number = TextEditingController();
  final _authority = TextEditingController();
  String? _type;
  DateTime? _issued;
  DateTime? _expires;
  PickedFile? _file;
  String? _fileError;
  Map<String, String> _errors = const {};
  Object? _failure;
  double? _progress;
  bool _dragging = false;
  DocumentRecord? _done;
  late String _requestId = newClientRequestId('upload');

  @override
  void initState() {
    super.initState();
    _type = widget.typeCode;
  }

  @override
  void dispose() {
    _number.dispose();
    _authority.dispose();
    super.dispose();
  }

  bool get _busy => _progress != null;

  void _setFile(String name, List<int> bytes) {
    final file = PickedFile(name: name, bytes: Uint8List.fromList(bytes));
    String? error;
    if (file.size == 0) {
      error = 'The file is empty.';
    } else if (file.size > maxUploadBytes) {
      error =
          'The file is ${formatBytes(file.size)}. The limit is ${formatBytes(maxUploadBytes)}.';
    } else if (file.sniffedMime == null) {
      error = 'This is not a PDF, PNG or JPEG file (checked from its content, not its name).';
    }
    setState(() {
      _file = error == null ? file : null;
      _fileError = error;
    });
  }

  Future<void> _pick() async {
    final f = await FilePicker.pickFile(
      type: FileType.custom,
      allowedExtensions: const ['pdf', 'png', 'jpg', 'jpeg'],
    );
    if (f == null) return;
    final Uint8List bytes;
    try {
      bytes = await f.readAsBytes();
    } catch (_) {
      setState(() => _fileError = 'The file could not be read.');
      return;
    }
    if (!mounted) return;
    _setFile(f.name, bytes);
  }

  Map<String, String> _localErrors() {
    final e = <String, String>{};
    if (_type == null) e['typeCode'] = 'Choose the document type.';
    final n = _number.text.trim();
    if (n.length < 3 || n.length > 40) {
      e['number'] = 'Enter the reference number printed on the document.';
    }
    if (_authority.text.trim().length < 3) {
      e['issuingAuthority'] = 'Enter the (fictional) issuing authority.';
    }
    final today = DemoClock.now;
    if (_issued == null) {
      e['issuedOn'] = 'Choose the issue date.';
    } else if (_issued!.isAfter(today)) {
      e['issuedOn'] = 'The issue date cannot be in the future.';
    }
    if (_expires == null) {
      e['expiresOn'] = 'Choose the expiry date.';
    } else if (_issued != null && !_expires!.isAfter(_issued!)) {
      e['expiresOn'] = 'The expiry date must be after the issue date.';
    } else if (!_expires!.isAfter(today)) {
      e['expiresOn'] = 'This document has already expired. Upload a valid one.';
    }
    if (_file == null) e['file'] = _fileError ?? 'Choose a file to upload.';
    return e;
  }

  Future<void> _submit() async {
    final local = _localErrors();
    setState(() {
      _errors = local;
      _failure = null;
    });
    if (local.isNotEmpty) return;
    setState(() => _progress = 0);
    try {
      final doc = await ref
          .read(complianceRepositoryProvider)
          .uploadDocument(
            UploadDocumentRequest(
              clientRequestId: _requestId,
              typeCode: _type!,
              number: _number.text.trim().toUpperCase(),
              issuingAuthority: _authority.text.trim(),
              issuedOn: _issued!,
              expiresOn: _expires!,
              file: _file!,
              replacesDocumentId: widget.replacesId,
            ),
            onProgress: (p) {
              if (mounted) setState(() => _progress = p);
            },
          );
      ref.read(dataRevisionProvider.notifier).bump();
      setState(() => _done = doc);
    } on AppFailure catch (e) {
      setState(() {
        _failure = e;
        _errors = e.fieldErrors;
      });
      if (!e.outcomeUnknown) _requestId = newClientRequestId('upload');
    } catch (e) {
      setState(() => _failure = e);
    } finally {
      if (mounted) setState(() => _progress = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(sessionProvider);
    if (user == null) return const SizedBox.shrink();
    final repo = ref.watch(complianceRepositoryProvider);
    final pending = user.status != AccountStatus.active;
    final back = pending ? '/account-status' : '/${user.role.wire}/documents';
    final replacing = widget.replacesId != null;
    return PageBody(
      children: [
        BackLink(
          label: pending ? 'Back to my application' : 'All documents',
          path: back,
        ),
        PageHeader(
          title: replacing
              ? 'Replace ${widget.replacesId}'
              : 'Upload a sample document',
          subtitle: replacing
              ? 'Upload the corrected or renewed file. The old version stays in the history.'
              : 'Use only fictional sample documents (PDF, PNG or JPEG, up to ${formatBytes(maxUploadBytes)}).',
          badge: const DemoTag(),
        ),
        if (!repo.supportsFiles)
          const MessageBox(
            tone: Tone.warning,
            title: 'Needs Emulator/API mode',
            message: r'Mock mode has no file store, so documents cannot be uploaded here. Start the app with scripts\start-all.ps1 (Emulator/API mode) to upload files to the local Storage emulator.',
          )
        else if (_done != null)
          _success(user, _done!)
        else
          _form(user),
      ],
    );
  }

  Widget _success(AppUser user, DocumentRecord d) => SuccessPanel(
    title: 'Uploaded',
    message:
        '${d.type} ${d.id} was saved (file + record). Status: ${d.displayStatus.label}. '
        'It is not verified – a demo reviewer will look at it.',
    actions: [
      FilledButton(
        onPressed: () => context.go(documentRoute(user, d.id)),
        child: const Text('View document'),
      ),
      OutlinedButton(
        onPressed: () => context.go(
          user.status == AccountStatus.active
              ? '/${user.role.wire}/documents'
              : '/account-status',
        ),
        child: Text(
          user.status == AccountStatus.active
              ? 'All documents'
              : 'Back to my application',
        ),
      ),
    ],
  );

  Widget _form(AppUser user) {
    final types = ref.watch(documentTypesProvider).value ?? const [];
    // The owner always comes from the signed-in account (server side as well);
    // pending applicants see the organisation / driver record they just saved.
    final ob = ref.watch(onboardingProvider).value;
    final owner = user.role == UserRole.driver
        ? (ob?.driver?.id ?? user.driverId ?? 'your driver record')
        : ob?.organization != null
        ? '${ob!.organization!.name} (${ob.organization!.id})'
        : (user.organizationId ?? 'your organisation');
    final today = DemoClock.now;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_failure != null) ...[
          FailureBox(error: _failure!),
          const SizedBox(height: Gap.lg),
        ],
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  '1. About the document',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: Gap.md),
                DropdownButtonFormField<String>(
                  key: const Key('upload-type'),
                  initialValue: _type,
                  isExpanded: true,
                  decoration: InputDecoration(
                    labelText: 'Document type',
                    errorText: _errors['typeCode'],
                  ),
                  items: [
                    for (final t in types)
                      DropdownMenuItem(
                        value: t.code,
                        child: Text(
                          t.required ? '${t.label} (required)' : t.label,
                        ),
                      ),
                  ],
                  onChanged: widget.replacesId != null
                      ? null
                      : (v) => setState(() => _type = v),
                ),
                const SizedBox(height: Gap.md),
                TextField(
                  key: const Key('upload-number'),
                  controller: _number,
                  textCapitalization: TextCapitalization.characters,
                  decoration: InputDecoration(
                    labelText: 'Document reference number',
                    hintText: 'Fictional, e.g. DEMO-GMP-0103',
                    errorText: _errors['number'],
                  ),
                ),
                const SizedBox(height: Gap.md),
                InputDecorator(
                  decoration: const InputDecoration(
                    labelText: 'Belongs to (from your sign-in)',
                  ),
                  child: Text(owner),
                ),
                const SizedBox(height: Gap.md),
                TextField(
                  key: const Key('upload-authority'),
                  controller: _authority,
                  decoration: InputDecoration(
                    labelText: 'Issuing authority',
                    hintText: 'Fictional, e.g. Demo State Drug Control Board (fictional)',
                    errorText: _errors['issuingAuthority'],
                  ),
                ),
                const SizedBox(height: Gap.md),
                Wrap(
                  spacing: Gap.md,
                  runSpacing: Gap.md,
                  children: [
                    SizedBox(
                      width: 260,
                      child: DateField(
                        fieldKey: const Key('upload-issued'),
                        label: 'Issue date',
                        value: _issued,
                        errorText: _errors['issuedOn'],
                        firstDate: DateTime.utc(1990),
                        lastDate: today,
                        onChanged: (d) => setState(() => _issued = d),
                      ),
                    ),
                    SizedBox(
                      width: 260,
                      child: DateField(
                        fieldKey: const Key('upload-expires'),
                        label: 'Expiry date',
                        value: _expires,
                        errorText: _errors['expiresOn'],
                        firstDate: today.add(const Duration(days: 1)),
                        lastDate: DateTime.utc(2060),
                        onChanged: (d) => setState(() => _expires = d),
                      ),
                    ),
                  ],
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
                Text(
                  '2. The file',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: Gap.md),
                // Drag and drop is a browser feature here (the app runs on the web).
                if (kIsWeb)
                  DropTarget(
                    onDragEntered: (_) => setState(() => _dragging = true),
                    onDragExited: (_) => setState(() => _dragging = false),
                    onDragDone: (details) async {
                      setState(() => _dragging = false);
                      if (details.files.isEmpty || _busy) return;
                      final f = details.files.first;
                      _setFile(f.name, await f.readAsBytes());
                    },
                    child: _dropZone(),
                  )
                else
                  _dropZone(),
                if (_errors['file'] != null || _fileError != null) ...[
                  const SizedBox(height: Gap.sm),
                  Text(
                    _fileError ?? _errors['file']!,
                    style: const TextStyle(color: AppColors.danger),
                  ),
                ],
                if (_file != null) ...[
                  const SizedBox(height: Gap.md),
                  _preview(_file!),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: Gap.lg),
        if (_progress != null) ...[
          LinearProgressIndicator(
            key: const Key('upload-progress'),
            value: _progress! >= 1 ? null : _progress,
          ),
          const SizedBox(height: Gap.xs),
          Text(
            _progress! >= 1
                ? 'Saving the record…'
                : 'Uploading… ${(_progress! * 100).round()}%',
            style: const TextStyle(color: AppColors.textMuted),
          ),
          const SizedBox(height: Gap.md),
        ],
        Align(
          alignment: Alignment.centerRight,
          child: FilledButton.icon(
            key: const Key('upload-submit'),
            onPressed: _busy ? null : _submit,
            icon: const Icon(Icons.cloud_upload_outlined),
            label: Text(
              widget.replacesId != null ? 'Upload new version' : 'Upload',
            ),
          ),
        ),
      ],
    );
  }

  Widget _dropZone() => Container(
    padding: const EdgeInsets.all(Gap.xl),
    decoration: BoxDecoration(
      color: _dragging ? AppColors.tealLight : AppColors.slateBackground,
      borderRadius: BorderRadius.circular(12),
      border: Border.all(
        color: _dragging
            ? AppColors.teal
            : AppColors.textMuted.withValues(alpha: 0.4),
        width: _dragging ? 2 : 1,
      ),
    ),
    child: Column(
      children: [
        const Icon(Icons.upload_file, size: 40, color: AppColors.teal),
        const SizedBox(height: Gap.sm),
        Text(
          kIsWeb
              ? 'Drag a PDF, PNG or JPEG file here'
              : 'Choose a PDF, PNG or JPEG file',
          textAlign: TextAlign.center,
          style: TextStyle(fontWeight: FontWeight.w600),
        ),
        if (kIsWeb) ...[
          const SizedBox(height: Gap.xs),
          const Text('or', style: TextStyle(color: AppColors.textMuted)),
        ],
        const SizedBox(height: Gap.xs),
        OutlinedButton.icon(
          key: const Key('upload-choose-file'),
          onPressed: _busy ? null : _pick,
          icon: const Icon(Icons.folder_open),
          label: const Text('Choose file'),
        ),
      ],
    ),
  );

  Widget _preview(PickedFile f) {
    final mime = f.sniffedMime;
    return Container(
      padding: const EdgeInsets.all(Gap.md),
      decoration: BoxDecoration(
        border: Border.all(color: AppColors.textMuted.withValues(alpha: 0.3)),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                mime == 'application/pdf'
                    ? Icons.picture_as_pdf_outlined
                    : Icons.image_outlined,
                color: AppColors.teal,
              ),
              const SizedBox(width: Gap.sm),
              Expanded(
                child: Text(
                  '${f.name} · ${formatBytes(f.size)} · ${mime == 'application/pdf'
                      ? 'PDF'
                      : mime == 'image/png'
                      ? 'PNG image'
                      : 'JPEG image'}',
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              TextButton(
                onPressed: _busy
                    ? null
                    : () => setState(() {
                        _file = null;
                        _fileError = null;
                      }),
                child: const Text('Remove'),
              ),
            ],
          ),
          if (mime != 'application/pdf') ...[
            const SizedBox(height: Gap.sm),
            ClipRRect(
              borderRadius: BorderRadius.circular(8),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 280),
                child: Image.memory(
                  f.bytes,
                  fit: BoxFit.contain,
                  semanticLabel: 'Preview of the selected file',
                  errorBuilder: (_, _, _) => const Text(
                    'The image could not be shown. The server will check it again.',
                  ),
                ),
              ),
            ),
          ] else
            const Padding(
              padding: EdgeInsets.only(top: Gap.sm),
              child: Text(
                'PDF selected. After uploading you can open it in a new tab.',
                style: TextStyle(color: AppColors.textMuted),
              ),
            ),
        ],
      ),
    );
  }
}
