import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';
import 'document_widgets.dart';

/// Manufacturer / warehouse / distributor / pharmacy / driver: own documents.
class MyDocumentsView extends ConsumerWidget {
  const MyDocumentsView({super.key, required this.module, required this.role});
  final NavModule module;
  final UserRole role;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    final api = ref.watch(complianceRepositoryProvider).supportsFiles;
    return ModulePage(
      module: module,
      operationalNote: api
          ? 'Working demo: upload fictional sample documents (PDF, PNG or JPEG). Files go to the local Storage emulator through the API; the demo regulator reviews them. Nothing here is real verification.'
          : null,
      previewNote: api ? null : 'Mock mode shows the sample records only. Uploading, opening files and reviews need Emulator/API mode (scripts\\start-all.ps1).',
      actions: [
        if (user != null)
          FilledButton.icon(
            key: const Key('documents-upload'),
            onPressed: api
                ? () => context.go(uploadRoute(user))
                : () => showMessage(
                    context,
                    'Uploading needs Emulator/API mode (scripts\\start-all.ps1).',
                  ),
            icon: const Icon(Icons.upload_file_outlined),
            label: const Text('Upload document'),
          ),
      ],
      children: [
        if (role == UserRole.manufacturer) const _EligibilityEffect(),
        WithData<List<DocumentRecord>>(
          provider: documentsProvider,
          isEmpty: (_) => false,
          builder: (docs, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _RequiredChecklist(role: role, documents: docs),
              const SizedBox(height: Gap.lg),
              Text(
                'All my documents',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: Gap.sm),
              if (docs.isEmpty)
                const EmptyView(
                  icon: Icons.folder_open,
                  title: 'No documents yet',
                  message: 'Upload your sample licence or certificate to start the demo review.',
                ),
              for (final d in docs)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: DocumentTile(
                    document: d,
                    onTap: user == null
                        ? null
                        : api
                        ? () => context.go(documentRoute(user, d.id))
                        : () => showMessage(
                            context,
                            'Opening documents needs Emulator/API mode.',
                          ),
                  ),
                ),
            ],
          ),
        ),
        const _DocumentAlerts(),
      ],
    );
  }
}

class _EligibilityEffect extends ConsumerWidget {
  const _EligibilityEffect();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final report = ref.watch(batchEligibilityProvider).value;
    if (report == null) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        MessageBox(
          tone: report.eligible ? Tone.success : Tone.danger,
          title: report.eligible
              ? 'You can create batches'
              : 'Batch creation is blocked',
          message: report.eligible
              ? 'Your GMP certificate and manufacturing licence are on file and not rejected or expired (demo policy ${report.policyId}). This is not real verification.'
              : 'A required document is missing, rejected, needs correction or has expired. Fix it below to create batches again.',
        ),
        const SizedBox(height: Gap.md),
        EligibilityCard(report: report, title: 'Effect on batch creation'),
      ],
    );
  }
}

class _RequiredChecklist extends StatelessWidget {
  const _RequiredChecklist({required this.role, required this.documents});
  final UserRole role;
  final List<DocumentRecord> documents;

  @override
  Widget build(BuildContext context) {
    final types = documentTypesForRole(role);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Documents for your role',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.xs),
            const Text(
              'Academic prototype policy – not a statement of real legal requirements.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.sm),
            for (final t in types)
              Builder(
                builder: (context) {
                  final mine = documents
                      .where(
                        (d) =>
                            (d.typeCode ?? _codeFor(d.type)) == t.code &&
                            d.displayStatus != DocumentDisplayStatus.replaced,
                      )
                      .toList();
                  final latest = mine.isEmpty ? null : mine.last;
                  return ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      latest == null
                          ? Icons.radio_button_unchecked
                          : iconForDisplay(latest.displayStatus),
                      color: latest == null
                          ? AppColors.textMuted
                          : toneForDisplay(latest.displayStatus).color,
                    ),
                    title: Text('${t.label}${t.required ? '' : ' (optional)'}'),
                    subtitle: Text(
                      latest == null
                          ? 'Not uploaded yet'
                          : '${latest.id} · ${latest.displayStatus.label} · valid until ${formatDate(latest.expiresAt)}',
                    ),
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}

String? _codeFor(String label) {
  for (final e in documentTypeLabels.entries) {
    if (e.value.toLowerCase() == label.toLowerCase()) return e.key;
  }
  return null;
}

/// Open certificate / document alerts for the signed-in organisation.
class _DocumentAlerts extends ConsumerWidget {
  const _DocumentAlerts();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final alerts = (ref.watch(alertsProvider).value ?? const <Alert>[])
        .where(
          (a) =>
              a.category == AlertCategory.certificate &&
              a.status != AlertStatus.resolved,
        )
        .toList();
    if (alerts.isEmpty) return const SizedBox.shrink();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Document alerts',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: Gap.sm),
            for (final a in alerts)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  Icons.warning_amber_rounded,
                  color: toneForSeverity(a.severity).color,
                ),
                title: Text(a.title),
                subtitle: Text(
                  '${a.description} · ${formatRelative(a.raisedAt)}',
                ),
              ),
          ],
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------- regulator

/// Regulator: every submitted document with filters, review and expiry check.
class DocumentReviewView extends ConsumerStatefulWidget {
  const DocumentReviewView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<DocumentReviewView> createState() => _DocumentReviewViewState();
}

class _DocumentReviewViewState extends ConsumerState<DocumentReviewView> {
  String? _status;
  String? _type;
  String? _owner;
  final _search = TextEditingController();
  String _query = '';
  bool _checking = false;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _expiryCheck() async {
    setState(() => _checking = true);
    try {
      final r = await ref.read(complianceRepositoryProvider).runExpiryCheck();
      ref.read(dataRevisionProvider.notifier).bump();
      if (mounted) {
        showMessage(
          context,
          'Expiry check done. Expired now: ${r.expired.isEmpty ? 'none' : r.expired.join(', ')}. '
          'Expiring within 30 days: ${r.expiringSoon.isEmpty ? 'none' : r.expiringSoon.join(', ')}. '
          'New alerts: ${r.alertsCreated.length}.',
          success: true,
        );
      }
    } catch (e) {
      if (mounted) showMessage(context, describeError(e));
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = ref.watch(complianceRepositoryProvider).supportsFiles;
    if (!api) {
      return ModulePage(
        module: widget.module,
        previewNote: 'Mock mode: read-only sample records. Opening files and review decisions need Emulator/API mode (scripts\\start-all.ps1).',
        children: [
          WithData<List<DocumentRecord>>(
            provider: documentsProvider,
            builder: (docs, refs) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final d in docs)
                  Padding(
                    padding: const EdgeInsets.only(bottom: Gap.sm),
                    child: DocumentTile(
                      document: d,
                      showOwner: true,
                      onTap: () => showMessage(
                        context,
                        'Reviewing needs Emulator/API mode.',
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ],
      );
    }
    final filter = (_status, _type, _owner, _query);
    final refs = ref.watch(referenceDataProvider).value;
    return ModulePage(
      module: widget.module,
      operationalNote: 'Working demo: open a document, look at the sample file and accept it for the demo, request a correction or reject it. Accepting is NOT GMP, licence or government verification.',
      actions: [
        OutlinedButton.icon(
          key: const Key('run-expiry-check'),
          onPressed: _checking ? null : _expiryCheck,
          icon: const Icon(Icons.event_repeat),
          label: const Text('Run expiry check'),
        ),
      ],
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(Gap.md),
            child: Wrap(
              spacing: Gap.md,
              runSpacing: Gap.md,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                SizedBox(
                  width: 220,
                  child: DropdownButtonFormField<String?>(
                    key: const Key('filter-status'),
                    initialValue: _status,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Status'),
                    items: [
                      const DropdownMenuItem(value: null, child: Text('All')),
                      for (final s in DocumentDisplayStatus.values)
                        if (s != DocumentDisplayStatus.replaced)
                          DropdownMenuItem(value: s.wire, child: Text(s.label)),
                    ],
                    onChanged: (v) => setState(() => _status = v),
                  ),
                ),
                SizedBox(
                  width: 240,
                  child: DropdownButtonFormField<String?>(
                    key: const Key('filter-type'),
                    initialValue: _type,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Type'),
                    items: [
                      const DropdownMenuItem(value: null, child: Text('All')),
                      for (final e in documentTypeLabels.entries)
                        DropdownMenuItem(value: e.key, child: Text(e.value)),
                    ],
                    onChanged: (v) => setState(() => _type = v),
                  ),
                ),
                SizedBox(
                  width: 260,
                  child: DropdownButtonFormField<String?>(
                    key: const Key('filter-owner'),
                    initialValue: _owner,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Organisation / driver',
                    ),
                    items: [
                      const DropdownMenuItem(value: null, child: Text('All')),
                      if (refs != null) ...[
                        for (final o in refs.organizations.values)
                          DropdownMenuItem(value: o.id, child: Text(o.name)),
                        for (final d in refs.drivers.values)
                          DropdownMenuItem(
                            value: d.id,
                            child: Text(d.displayName),
                          ),
                      ],
                    ],
                    onChanged: (v) => setState(() => _owner = v),
                  ),
                ),
                SizedBox(
                  width: 240,
                  child: TextField(
                    key: const Key('filter-search'),
                    controller: _search,
                    decoration: const InputDecoration(
                      labelText: 'Search',
                      hintText: 'ID, number, owner…',
                      prefixIcon: Icon(Icons.search),
                    ),
                    onSubmitted: (v) => setState(() => _query = v),
                  ),
                ),
                TextButton(
                  onPressed: () => setState(() {
                    _status = _type = _owner = null;
                    _query = '';
                    _search.clear();
                  }),
                  child: const Text('Clear filters'),
                ),
              ],
            ),
          ),
        ),
        AsyncValueView<List<DocumentRecord>>(
          value: ref.watch(regulatorDocumentsProvider(filter)),
          onRetry: () => ref.invalidate(regulatorDocumentsProvider(filter)),
          builder: (docs) => docs.isEmpty
              ? const EmptyView(
                  icon: Icons.inbox_outlined,
                  title: 'No documents match',
                  message: 'Change or clear the filters.',
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      '${plural(docs.length, 'document')} · '
                      '${docs.where((d) => d.displayStatus == DocumentDisplayStatus.submitted || d.displayStatus == DocumentDisplayStatus.underReview).length} waiting for a decision',
                      style: const TextStyle(color: AppColors.textMuted),
                    ),
                    const SizedBox(height: Gap.sm),
                    for (final d in docs)
                      Padding(
                        padding: const EdgeInsets.only(bottom: Gap.sm),
                        child: DocumentTile(
                          document: d,
                          showOwner: true,
                          onTap: () =>
                              context.go('/regulator/documents/${d.id}'),
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }
}

/// Small status legend reused on the application pages.
class DocumentStatusLegend extends StatelessWidget {
  const DocumentStatusLegend({super.key});

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: Gap.sm,
    runSpacing: Gap.sm,
    children: [
      for (final s in DocumentDisplayStatus.values)
        StatusChip(s.label, tone: toneForDisplay(s), icon: iconForDisplay(s)),
    ],
  );
}

/// Used by tests and the dashboard: recent document records as tiles.
class DocumentTileList extends StatelessWidget {
  const DocumentTileList({super.key, required this.documents});
  final List<DocumentRecord> documents;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      for (final d in documents)
        RecordTile(
          title: '${d.type} · ${d.number}',
          trailing: DocumentStatusChip(d.displayStatus),
        ),
    ],
  );
}
