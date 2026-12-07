import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../repositories/supply_repository.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/status_chip.dart';
import 'module_scaffold.dart';
import '../ledger/ledger_views.dart';

// ---------------------------------------------------------------- alerts

enum _AlertFilter { unresolved, all, resolved }

class AlertsView extends ConsumerStatefulWidget {
  const AlertsView({super.key, required this.module, required this.role});
  final NavModule module;
  final UserRole role;

  @override
  ConsumerState<AlertsView> createState() => _AlertsViewState();
}

class _AlertsViewState extends ConsumerState<AlertsView> {
  _AlertFilter _filter = _AlertFilter.unresolved;
  AlertSeverity? _severity;

  Future<void> _transition(Alert a, AlertStatus next) async {
    final viewer = ref.read(viewerProvider);
    if (viewer == null) return;
    try {
      await ref
          .read(supplyRepositoryProvider)
          .updateAlertStatus(viewer, a.id, next);
      ref.read(dataRevisionProvider.notifier).bump();
      if (mounted) {
        showMessage(
          context,
          '${a.id} is now "${next.label}" (demo record).',
          success: true,
        );
      }
    } on AppFailure catch (e) {
      if (mounted) showMessage(context, e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final regulator = widget.role == UserRole.regulator;
    return ModulePage(
      module: widget.module,
      previewNote: regulator
          ? 'Fictional alerts. You can move an alert through its review states; '
                'this changes demo records only and takes no real enforcement action.'
          : 'Fictional alerts linked to your organisation. Alert rules and '
                'live generation are planned for ${stageLabel(10)}.',
      children: [
        Wrap(
          spacing: Gap.sm,
          runSpacing: Gap.sm,
          children: [
            for (final f in _AlertFilter.values)
              ChoiceChip(
                label: Text(switch (f) {
                  _AlertFilter.unresolved => 'Unresolved',
                  _AlertFilter.all => 'All',
                  _AlertFilter.resolved => 'Resolved',
                }),
                selected: _filter == f,
                onSelected: (_) => setState(() => _filter = f),
              ),
            const SizedBox(width: Gap.md),
            for (final s in AlertSeverity.values)
              FilterChip(
                label: Text(s.label),
                selected: _severity == s,
                onSelected: (on) => setState(() => _severity = on ? s : null),
              ),
          ],
        ),
        WithData<List<Alert>>(
          provider: alertsProvider,
          emptyTitle: 'No alerts',
          emptyMessage: 'Nothing needs your attention.',
          builder: (alerts, refs) {
            final list = alerts.where((a) {
              final statusOk = switch (_filter) {
                _AlertFilter.all => true,
                _AlertFilter.unresolved => a.status.isUnresolved,
                _AlertFilter.resolved => !a.status.isUnresolved,
              };
              return statusOk && (_severity == null || a.severity == _severity);
            }).toList();
            if (list.isEmpty) {
              return const Padding(
                padding: EdgeInsets.all(Gap.xl),
                child: Text(
                  'No alerts match these filters.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: AppColors.textMuted),
                ),
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final a in list)
                  Padding(
                    padding: const EdgeInsets.only(bottom: Gap.sm),
                    child: AlertTile(
                      alert: a,
                      refs: refs,
                      actions: regulator
                          ? [
                              for (final next in a.status.allowedNext)
                                OutlinedButton(
                                  onPressed: () => _transition(a, next),
                                  child: Text(switch (next) {
                                    AlertStatus.acknowledged => 'Acknowledge',
                                    AlertStatus.investigating => 'Start review',
                                    AlertStatus.resolved => 'Resolve',
                                    AlertStatus.reopened => 'Reopen',
                                    AlertStatus.open => 'Open',
                                  }),
                                ),
                            ]
                          : const [],
                    ),
                  ),
              ],
            );
          },
        ),
      ],
    );
  }
}

class AlertTile extends StatelessWidget {
  const AlertTile({
    super.key,
    required this.alert,
    required this.refs,
    this.actions = const [],
    this.compact = false,
  });
  final Alert alert;
  final ReferenceData refs;
  final List<Widget> actions;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final a = alert;
    return RecordTile(
      leading: LeadingIcon(
        toneForSeverity(a.severity).icon,
        color: toneForSeverity(a.severity).color,
      ),
      title: a.title,
      subtitle: compact ? null : a.description,
      lines: [
        '${a.id} · ${a.category.label} · ${a.entityType} ${a.entityId} · '
            '${indianStateNames[a.stateCode] ?? a.stateCode} · ${formatRelative(a.raisedAt)}',
      ],
      trailing: Wrap(
        spacing: Gap.sm,
        runSpacing: Gap.sm,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          StatusChip(
            '${a.severity.label} severity',
            tone: toneForSeverity(a.severity),
          ),
          StatusChip(a.status.label, tone: toneForAlertStatus(a.status)),
          ...actions,
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------- activity

class ActivityView extends StatelessWidget {
  const ActivityView({super.key, required this.module, this.extra = const []});
  final NavModule module;
  final List<Widget> extra;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      children: [
        ...extra,
        WithData<List<ActivityEvent>>(
          provider: activityProvider,
          emptyTitle: 'No history yet',
          builder: (events, refs) => SectionCard(
            title: 'Movement and activity',
            subtitle: 'Newest first',
            child: Timeline(
              relative: false,
              entries: [
                for (final e in events)
                  TimelineEntry(
                    title: e.action,
                    subtitle: '${e.actorLabel} · ${e.entityId}',
                    time: e.occurredAt,
                  ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// Pharmacy: non-personal dispensing records.
class DispensingCard extends StatelessWidget {
  const DispensingCard({super.key});

  @override
  Widget build(BuildContext context) {
    return WithData<List<DispensingRecord>>(
      provider: dispensingProvider,
      emptyTitle: 'No dispensing records',
      builder: (records, refs) => SectionCard(
        title: 'Dispensing history',
        subtitle: 'Patient details are restricted and never shown in supply-chain views',
        child: Column(
          children: [
            for (final d in records)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(
                  Icons.medical_services_outlined,
                  color: AppColors.teal,
                ),
                title: Text(
                  '${d.units} units · ${refs.productName(d.productId)}',
                ),
                subtitle: Text(
                  '${d.id} · batch ${d.batchId} · prescription ${d.prescriptionRef} · '
                  'identity check: ${d.identityMode} · ${formatDate(d.dispensedAt)}',
                ),
                trailing: IconButton(
                  tooltip: 'Blockchain evidence (no patient data on-chain)',
                  onPressed: () => showEvidenceDialog(context, d.id),
                  icon: const Icon(Icons.link),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------- documents

class DocumentsView extends StatelessWidget {
  const DocumentsView({super.key, required this.module, required this.role});
  final NavModule module;
  final UserRole role;

  @override
  Widget build(BuildContext context) {
    final regulator = role == UserRole.regulator;
    return ModulePage(
      module: module,
      previewNote:
          'No document has been verified. OCR extraction and registry matching are '
          'planned for ${stageLabel(9)}; statuses below are seeded demo values.',
      actions: [
        if (!regulator)
          FilledButton.icon(
            onPressed: () => showFutureFeatureDialog(
              context,
              feature: 'Uploading a document',
              stage: 9,
            ),
            icon: const Icon(Icons.upload_file_outlined),
            label: const Text('Upload document'),
          ),
      ],
      children: [
        WithData<List<DocumentRecord>>(
          provider: documentsProvider,
          emptyTitle: 'No documents',
          emptyMessage: 'Upload your licence to start verification.',
          builder: (docs, refs) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final d in docs)
                Padding(
                  padding: const EdgeInsets.only(bottom: Gap.sm),
                  child: RecordTile(
                    leading: const LeadingIcon(Icons.description_outlined),
                    title: '${d.type} · ${d.number}',
                    subtitle: regulator ? refs.ownerName(d.ownerId) : null,
                    lines: [
                      '${d.id} · submitted ${formatDate(d.submittedAt)} · valid until ${formatDate(d.expiresAt)}',
                    ],
                    trailing: Wrap(
                      spacing: Gap.sm,
                      runSpacing: Gap.sm,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        StatusChip(
                          d.status.label,
                          tone: toneForDocument(d.status),
                        ),
                        OutlinedButton(
                          onPressed: () => showFutureFeatureDialog(
                            context,
                            feature: regulator
                                ? 'Reviewing OCR results'
                                : 'Verification result',
                            stage: 9,
                          ),
                          child: Text(regulator ? 'Review' : 'View result'),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

// ---------------------------------------------------------------- regulator

class OrganizationsView extends StatelessWidget {
  const OrganizationsView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      children: [
        WithData<List<Organization>>(
          provider: organizationsProvider,
          builder: (orgs, refs) => AdaptiveGrid(
            minItemWidth: 320,
            children: [
              for (final o in orgs)
                RecordTile(
                  leading: const LeadingIcon(Icons.apartment_outlined),
                  title: o.name,
                  subtitle:
                      '${o.type.label} · ${o.city}, ${indianStateNames[o.stateCode]}',
                  lines: ['${o.id} · registration ${o.registrationRef}'],
                  trailing: StatusChip(
                    o.status.label,
                    tone: o.status == AccountStatus.active
                        ? Tone.success
                        : Tone.warning,
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class HeatmapView extends StatelessWidget {
  const HeatmapView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) {
    return ModulePage(
      module: module,
      previewNote:
          'Illustrative data only. Shown as a ranked state list; a geographic map is '
          'planned for ${stageLabel(10)}. States with no demo activity show "no data", '
          'which does not mean zero risk.',
      children: [
        WithData<List<StateActivity>>(
          provider: stateActivityProvider,
          builder: (states, refs) {
            final max = states.fold(
              0,
              (m, s) => s.alertCount > m ? s.alertCount : m,
            );
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                AdaptiveGrid(
                  minItemWidth: 240,
                  children: [
                    for (final s in states) _StateTile(state: s, max: max),
                  ],
                ),
                const SizedBox(height: Gap.lg),
                const SectionCard(
                  title: 'All other states and union territories',
                  child: Text(
                    'No data – there is no demo activity there. This is not the same as zero risk.',
                  ),
                ),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _StateTile extends StatelessWidget {
  const _StateTile({required this.state, required this.max});
  final StateActivity state;
  final int max;

  @override
  Widget build(BuildContext context) {
    final intensity = max == 0 ? 0.0 : state.alertCount / max;
    final color = Color.lerp(AppColors.tealLight, AppColors.navy, intensity)!;
    final dark = intensity > 0.5;
    return Semantics(
      label:
          '${state.stateName}: ${plural(state.alertCount, 'alert')}, '
          '${state.organizationCount} organisations',
      excludeSemantics: true,
      child: Container(
        padding: const EdgeInsets.all(Gap.lg),
        decoration: BoxDecoration(
          color: color,
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${state.stateName} (${state.stateCode})',
              style: TextStyle(
                fontWeight: FontWeight.w700,
                color: dark ? AppColors.white : AppColors.navy,
              ),
            ),
            const SizedBox(height: Gap.sm),
            Text(
              plural(state.alertCount, 'alert'),
              style: TextStyle(
                fontSize: 22,
                fontWeight: FontWeight.w800,
                color: dark ? AppColors.white : AppColors.navy,
              ),
            ),
            Text(
              '${state.alertsPerOrganization.toStringAsFixed(1)} per organisation '
              '(${state.organizationCount} registered) · all time',
              style: TextStyle(
                color: dark ? const Color(0xFFD6E0EB) : AppColors.text,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
