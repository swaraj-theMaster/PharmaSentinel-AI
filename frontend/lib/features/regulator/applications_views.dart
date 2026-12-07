import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../documents/document_widgets.dart';
import '../modules/module_scaffold.dart';

Tone toneForApplication(ApplicationStatus s) => switch (s) {
  ApplicationStatus.draft => Tone.neutral,
  ApplicationStatus.submitted => Tone.info,
  ApplicationStatus.correctionRequested => Tone.warning,
  ApplicationStatus.approved => Tone.success,
  ApplicationStatus.rejected => Tone.danger,
};

class ApplicationStatusChip extends StatelessWidget {
  const ApplicationStatusChip(this.status, {super.key});
  final ApplicationStatus status;

  @override
  Widget build(BuildContext context) =>
      StatusChip(status.label, tone: toneForApplication(status));
}

/// Regulator: pending account applications with search and filters.
class ApplicationsView extends ConsumerStatefulWidget {
  const ApplicationsView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<ApplicationsView> createState() => _ApplicationsViewState();
}

class _ApplicationsViewState extends ConsumerState<ApplicationsView> {
  String? _status = 'submitted';
  String? _role;
  final _search = TextEditingController();
  String _query = '';

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final api = ref.watch(complianceRepositoryProvider).supportsFiles;
    if (!api) {
      return ModulePage(
        module: widget.module,
        previewNote: 'Account applications are stored in the local Firebase emulators. Start the app with scripts\\start-all.ps1 (Emulator/API mode) to review them.',
        children: const [
          EmptyView(
            icon: Icons.how_to_reg_outlined,
            title: 'Needs Emulator/API mode',
            message: 'Mock mode has no shared account applications. Register a new account in Emulator/API mode to try the approval workflow.',
          ),
        ],
      );
    }
    final filter = (_status, _role, _query);
    return ModulePage(
      module: widget.module,
      operationalNote: 'Working demo: open an application, review its sample documents, then approve, request a correction or reject. Approval activates the account for the demo only.',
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
                  width: 240,
                  child: DropdownButtonFormField<String?>(
                    key: const Key('app-filter-status'),
                    initialValue: _status,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Status'),
                    items: [
                      const DropdownMenuItem(value: null, child: Text('All')),
                      for (final s in ApplicationStatus.values)
                        DropdownMenuItem(value: s.wire, child: Text(s.label)),
                    ],
                    onChanged: (v) => setState(() => _status = v),
                  ),
                ),
                SizedBox(
                  width: 200,
                  child: DropdownButtonFormField<String?>(
                    key: const Key('app-filter-role'),
                    initialValue: _role,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Requested role',
                    ),
                    items: [
                      const DropdownMenuItem(value: null, child: Text('All')),
                      for (final r in UserRole.values)
                        if (r != UserRole.regulator)
                          DropdownMenuItem(value: r.wire, child: Text(r.label)),
                    ],
                    onChanged: (v) => setState(() => _role = v),
                  ),
                ),
                SizedBox(
                  width: 240,
                  child: TextField(
                    key: const Key('app-filter-search'),
                    controller: _search,
                    decoration: const InputDecoration(
                      labelText: 'Search',
                      hintText: 'Name, e-mail, organisation…',
                      prefixIcon: Icon(Icons.search),
                    ),
                    onSubmitted: (v) => setState(() => _query = v),
                  ),
                ),
              ],
            ),
          ),
        ),
        AsyncValueView<List<AccountApplication>>(
          value: ref.watch(applicationsProvider(filter)),
          onRetry: () => ref.invalidate(applicationsProvider(filter)),
          builder: (apps) => apps.isEmpty
              ? EmptyView(
                  icon: Icons.inbox_outlined,
                  title: 'No applications',
                  message: _status == 'submitted'
                      ? 'No application is waiting for a decision. Choose "All" to see older ones.'
                      : 'Nothing matches these filters.',
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final a in apps)
                      Padding(
                        padding: const EdgeInsets.only(bottom: Gap.sm),
                        child: RecordTile(
                          leading: const LeadingIcon(Icons.person_add_alt),
                          title: '${a.applicantName} · ${a.role.label}',
                          subtitle: a.ownerName ?? a.email,
                          lines: [
                            '${a.id} · ${a.email}',
                            a.submittedAt == null
                                ? 'Registered ${formatDate(a.createdAt)} · not submitted yet'
                                : 'Submitted ${formatDateTime(a.submittedAt!)}${a.submissionCount > 1 ? ' (submission ${a.submissionCount})' : ''}',
                            'Required documents accepted: ${a.acceptedDocuments ?? 0} of ${a.requiredDocuments ?? 0}'
                                '${(a.documentsToReview ?? 0) > 0 ? ' · ${a.documentsToReview} to review' : ''}',
                          ],
                          trailing: ApplicationStatusChip(a.status),
                          onTap: () =>
                              context.go('/regulator/applications/${a.uid}'),
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }
}

/// Regulator: one application with documents, blockers, history and decisions.
class ApplicationDetailScreen extends ConsumerWidget {
  const ApplicationDetailScreen({super.key, required this.uid});
  final String uid;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return PageBody(
      children: [
        const BackLink(
          label: 'Account applications',
          path: '/regulator/applications',
        ),
        AsyncValueView<OnboardingState?>(
          value: ref.watch(applicationDetailProvider(uid)),
          onRetry: () => ref.invalidate(applicationDetailProvider(uid)),
          builder: (s) => s == null || s.application == null
              ? const EmptyView(
                  icon: Icons.person_search,
                  title: 'Application not found',
                  message: 'It may have been removed by a demo reset.',
                )
              : _ApplicationBody(state: s),
        ),
      ],
    );
  }
}

class _ApplicationBody extends StatelessWidget {
  const _ApplicationBody({required this.state});
  final OnboardingState state;

  @override
  Widget build(BuildContext context) {
    final a = state.application!;
    final theme = Theme.of(context);
    final o = state.organization;
    final f = state.facility;
    final d = state.driver;
    final t = state.truck;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        PageHeader(
          title: '${a.applicantName} · ${a.role.label}',
          subtitle: '${a.id} · ${a.email}',
          badge: const DemoTag(),
        ),
        const SizedBox(height: Gap.md),
        Align(
          alignment: Alignment.centerLeft,
          child: ApplicationStatusChip(a.status),
        ),
        if (a.decisionRemarks != null) ...[
          const SizedBox(height: Gap.md),
          MessageBox(
            tone: toneForApplication(a.status),
            title: 'Last decision remarks',
            message: a.decisionRemarks!,
          ),
        ],
        const SizedBox(height: Gap.lg),
        ResponsiveColumns(
          left: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(Gap.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Submitted information',
                      style: theme.textTheme.titleMedium,
                    ),
                    const SizedBox(height: Gap.sm),
                    SummaryList(
                      rows: [
                        ('Applicant', a.applicantName),
                        ('E-mail', a.email),
                        ('Requested role', a.role.label),
                        ('Account', state.user.status.label),
                        if (o != null) ...[
                          ('Organisation', '${o.name} (${o.id})'),
                          ('Registration ref.', o.registrationRef),
                          ('Location', '${o.city}, ${o.stateCode}'),
                        ],
                        if (f != null)
                          (
                            'Facility',
                            '${f.name} (${f.id}) · ${formatCount(f.capacityCartons)} cartons',
                          ),
                        if (d != null) ...[
                          ('Driver record', d.id),
                          ('Licence ref.', d.demoLicenseRef),
                        ],
                        if (t != null)
                          (
                            'Truck',
                            '${t.registrationNo} · ${t.vehicleType} · ${t.capacityCartons} cartons${t.refrigerated ? ' · refrigerated' : ''}',
                          ),
                        if (a.submittedAt != null)
                          ('Submitted', formatDateTime(a.submittedAt!)),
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
                    Text('Documents', style: theme.textTheme.titleMedium),
                    const SizedBox(height: Gap.sm),
                    for (final c in state.checklist)
                      if (c.document != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: Gap.sm),
                          child: DocumentTile(
                            document: c.document!,
                            onTap: () => context.go(
                              '/regulator/documents/${c.document!.id}',
                            ),
                          ),
                        )
                      else
                        ListTile(
                          contentPadding: EdgeInsets.zero,
                          leading: const Icon(Icons.radio_button_unchecked),
                          title: Text(
                            '${c.label}${c.required ? '' : ' (optional)'}',
                          ),
                          subtitle: const Text('Not uploaded'),
                        ),
                  ],
                ),
              ),
            ),
            if (state.canDecide) ...[
              const SizedBox(height: Gap.lg),
              _DecisionPanel(state: state),
            ],
          ],
          right: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(Gap.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text('History', style: theme.textTheme.titleMedium),
                    const SizedBox(height: Gap.sm),
                    ApplicationHistory(events: a.history),
                  ],
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class ApplicationHistory extends StatelessWidget {
  const ApplicationHistory({super.key, required this.events});
  final List<ApplicationEvent> events;

  @override
  Widget build(BuildContext context) => Timeline(
    relative: false,
    entries: [
      for (final e in events.reversed)
        TimelineEntry(
          title: e.label,
          subtitle: [
            if (e.byLabel != null) e.byLabel!,
            if (e.remarks != null) '"${e.remarks}"',
          ].join(' · '),
          time: e.at,
          icon: switch (e.action) {
            'approved' => Icons.verified_user_outlined,
            'rejected' => Icons.block,
            'correction_requested' => Icons.edit_note,
            'submitted' || 'resubmitted' => Icons.send,
            _ => Icons.circle,
          },
          color: switch (e.action) {
            'approved' => AppColors.success,
            'rejected' => AppColors.danger,
            'correction_requested' => AppColors.warning,
            _ => AppColors.teal,
          },
        ),
    ],
  );
}

class _DecisionPanel extends ConsumerStatefulWidget {
  const _DecisionPanel({required this.state});
  final OnboardingState state;

  @override
  ConsumerState<_DecisionPanel> createState() => _DecisionPanelState();
}

class _DecisionPanelState extends ConsumerState<_DecisionPanel> {
  final _remarks = TextEditingController();
  bool _busy = false;
  Object? _failure;
  String? _remarksError;
  late String _requestId = newClientRequestId('application');

  @override
  void dispose() {
    _remarks.dispose();
    super.dispose();
  }

  Future<void> _decide(ApplicationDecision decision) async {
    final a = widget.state.application!;
    final remarks = _remarks.text.trim();
    if (decision != ApplicationDecision.approve && remarks.length < 5) {
      setState(
        () => _remarksError =
            'Explain the reason to the applicant (at least 5 characters).',
      );
      return;
    }
    setState(() => _remarksError = null);
    final ok = await showConfirmDialog(
      context,
      title: '${decision.label} ${a.id}?',
      message: switch (decision) {
        ApplicationDecision.approve =>
          '${a.applicantName} becomes an ACTIVE ${a.role.label.toLowerCase()} account and can use the portal. This is a demo approval, not a real licence check.',
        ApplicationDecision.requestCorrection =>
          '${a.applicantName} stays pending and can change details and documents, then resubmit.',
        ApplicationDecision.reject =>
          '${a.applicantName}\'s account becomes suspended. They can still sign in to read your reason.',
      },
      confirmLabel: decision.label,
      destructive: decision == ApplicationDecision.reject,
    );
    if (!ok) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      await ref
          .read(complianceRepositoryProvider)
          .decideApplication(a.uid, decision, remarks, _requestId);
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
      if (!e.outcomeUnknown) _requestId = newClientRequestId('application');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.state;
    final submitted = s.status == ApplicationStatus.submitted;
    return Card(
      key: const Key('application-decision-panel'),
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('Decision', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: Gap.sm),
            if (submitted && s.approvalBlockers.isNotEmpty)
              MessageBox(
                tone: Tone.warning,
                title: 'Approval is not possible yet',
                message: s.approvalBlockers.map((b) => '• $b').join('\n'),
              )
            else if (submitted)
              const MessageBox(
                tone: Tone.success,
                title: 'Ready to approve',
                message: 'All required details exist and every required document is accepted for the demo.',
              ),
            if (_failure != null) ...[
              const SizedBox(height: Gap.md),
              FailureBox(error: _failure!),
            ],
            const SizedBox(height: Gap.md),
            TextField(
              key: const Key('application-remarks'),
              controller: _remarks,
              maxLines: 3,
              maxLength: 500,
              decoration: InputDecoration(
                labelText: 'Remarks for the applicant',
                errorText: _remarksError,
              ),
            ),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              children: [
                FilledButton.icon(
                  key: const Key('application-approve'),
                  onPressed: _busy || !s.canApprove
                      ? null
                      : () => _decide(ApplicationDecision.approve),
                  icon: const Icon(Icons.how_to_reg),
                  label: const Text('Approve'),
                ),
                if (submitted)
                  OutlinedButton.icon(
                    key: const Key('application-correction'),
                    onPressed: _busy
                        ? null
                        : () => _decide(ApplicationDecision.requestCorrection),
                    icon: const Icon(Icons.edit_note),
                    label: const Text('Request correction'),
                  ),
                OutlinedButton.icon(
                  key: const Key('application-reject'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: AppColors.danger,
                  ),
                  onPressed: _busy
                      ? null
                      : () => _decide(ApplicationDecision.reject),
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
