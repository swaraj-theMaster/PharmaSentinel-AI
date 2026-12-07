import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../app/shell/app_shell.dart' show confirmAndSignOut;
import '../../core/failures.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/brand.dart';
import '../../shared/widgets/demo_banner.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../documents/document_widgets.dart';
import '../regulator/applications_views.dart'
    show ApplicationHistory, toneForApplication;

/// Frame for the pages a pending / suspended account may open
/// (`/account-status`, `/account-status/upload`, `/account-status/documents/:id`).
class OnboardingScaffold extends ConsumerWidget {
  const OnboardingScaffold({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(
        backgroundColor: AppColors.navy,
        foregroundColor: Colors.white,
        title: const BrandWordmark(
          light: true,
          showTagline: false,
          markSize: 30,
        ),
        actions: [
          TextButton.icon(
            key: const Key('onboarding-sign-out'),
            style: TextButton.styleFrom(foregroundColor: Colors.white),
            onPressed: () => confirmAndSignOut(context, ref),
            icon: const Icon(Icons.logout),
            label: const Text('Sign out'),
          ),
        ],
      ),
      body: Column(
        children: [
          const DemoBanner(),
          Expanded(child: child),
        ],
      ),
    );
  }
}

class AccountStatusScreen extends ConsumerWidget {
  const AccountStatusScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(sessionProvider);
    if (user == null) return const SizedBox.shrink(); // Redirected by router.
    final api = ref.watch(appConfigProvider).isApi;
    return OnboardingScaffold(
      child: PageBody(
        children: [
          PageHeader(
            title: user.status == AccountStatus.active
                ? 'Your account is active'
                : 'My account application',
            subtitle:
                '${user.displayName} · ${user.email} · ${user.role.label}',
            badge: const DemoTag(),
          ),
          if (user.status == AccountStatus.active)
            _ActiveCard(user: user)
          else if (!api)
            _MockPending(user: user)
          else
            const _OnboardingHub(),
        ],
      ),
    );
  }
}

class _ActiveCard extends StatelessWidget {
  const _ActiveCard({required this.user});
  final AppUser user;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      MessageBox(
        tone: Tone.success,
        title: 'Approved',
        message:
            'Your ${user.role.label.toLowerCase()} account is active. You can open your portal now.',
      ),
      const SizedBox(height: Gap.lg),
      Align(
        alignment: Alignment.centerLeft,
        child: FilledButton(
          key: const Key('go-dashboard'),
          onPressed: () => context.go(homeFor(user)),
          child: const Text('Go to my dashboard'),
        ),
      ),
    ],
  );
}

class _MockPending extends StatelessWidget {
  const _MockPending({required this.user});
  final AppUser user;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      StatusChip(
        user.status.label,
        tone: user.status == AccountStatus.suspended
            ? Tone.danger
            : Tone.warning,
      ),
      const SizedBox(height: Gap.md),
      const MessageBox(
        tone: Tone.warning,
        title: 'Your account is pending review',
        message: 'Mock mode: the application workflow (documents, regulator approval) needs Emulator/API mode. This mock demo keeps your registration in this browser tab only. Submitting documents and the regulator\'s approval are stored in the local Firebase emulators – start the app with scripts\\start-all.ps1 to try them. To explore a working portal now, sign out and use a demo account.',
      ),
    ],
  );
}

class _OnboardingHub extends ConsumerWidget {
  const _OnboardingHub();

  Future<void> _refresh(BuildContext context, WidgetRef ref) async {
    try {
      final fresh = await ref.read(sessionProvider.notifier).refreshAccount();
      ref.invalidate(onboardingProvider);
      if (fresh != null &&
          fresh.status == AccountStatus.active &&
          context.mounted) {
        showMessage(context, 'Your account is active now.', success: true);
      }
    } catch (e) {
      if (context.mounted) showMessage(context, describeError(e));
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AsyncValueView<OnboardingState?>(
      value: ref.watch(onboardingProvider),
      onRetry: () => ref.invalidate(onboardingProvider),
      builder: (s) {
        if (s == null) return const LoadingView();
        final a = s.application;
        final suspended = s.user.status == AccountStatus.suspended;
        final (tone, title, message) = switch (s.status) {
          ApplicationStatus.draft => (
            Tone.info,
            'Complete your application',
            'Three steps: (1) save your ${s.user.role == UserRole.driver ? 'driver and truck' : 'organisation and facility'} details, (2) upload the required sample documents, (3) submit. A pending account cannot use any portal feature until the demo regulator approves it.',
          ),
          ApplicationStatus.submitted => (
            Tone.info,
            'Waiting for the regulator',
            'Your application was submitted. The demo regulator reviews your documents and decides. Press "Refresh status" to check for a decision.',
          ),
          ApplicationStatus.correctionRequested => (
            Tone.warning,
            'Correction requested',
            'The regulator asked for changes. Read the remarks, fix your details or upload corrected documents (open a document and press "Upload a corrected version"), then submit again.',
          ),
          ApplicationStatus.approved => (
            Tone.success,
            'Approved',
            'Your account was approved. Press "Refresh status" to open your dashboard.',
          ),
          ApplicationStatus.rejected => (
            Tone.danger,
            'Application rejected',
            'The regulator rejected this application and the account is suspended. Read the reason below.',
          ),
        };
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                StatusChip(
                  s.user.status.label,
                  tone: suspended ? Tone.danger : Tone.warning,
                ),
                StatusChip(
                  'Application: ${s.status.label}',
                  tone: toneForApplication(s.status),
                ),
                if (a != null)
                  Text(
                    a.id,
                    style: const TextStyle(color: AppColors.textMuted),
                  ),
              ],
            ),
            const SizedBox(height: Gap.md),
            MessageBox(tone: tone, title: title, message: message),
            if (a?.decisionRemarks != null) ...[
              const SizedBox(height: Gap.md),
              MessageBox(
                key: const Key('application-remarks-box'),
                tone: tone,
                title: 'Remarks from ${a!.decidedByLabel ?? 'the regulator'}',
                message: a.decisionRemarks!,
              ),
            ],
            const SizedBox(height: Gap.md),
            Wrap(
              spacing: Gap.sm,
              runSpacing: Gap.sm,
              children: [
                FilledButton.tonalIcon(
                  key: const Key('refresh-account-status'),
                  onPressed: () => _refresh(context, ref),
                  icon: const Icon(Icons.refresh),
                  label: const Text('Refresh status'),
                ),
              ],
            ),
            const SizedBox(height: Gap.lg),
            _DetailsStep(state: s),
            const SizedBox(height: Gap.lg),
            _DocumentsStep(state: s),
            const SizedBox(height: Gap.lg),
            _SubmitStep(state: s),
            if (a != null && a.history.isNotEmpty) ...[
              const SizedBox(height: Gap.lg),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(Gap.lg),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        'Application history',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      const SizedBox(height: Gap.sm),
                      ApplicationHistory(events: a.history),
                    ],
                  ),
                ),
              ),
            ],
          ],
        );
      },
    );
  }
}

Widget _stepTitle(BuildContext context, int n, String title, bool done) => Row(
  children: [
    CircleAvatar(
      radius: 14,
      backgroundColor: done ? AppColors.success : AppColors.teal,
      child: done
          ? const Icon(Icons.check, size: 16, color: Colors.white)
          : Text('$n', style: const TextStyle(color: Colors.white)),
    ),
    const SizedBox(width: Gap.sm),
    Expanded(
      child: Text(title, style: Theme.of(context).textTheme.titleMedium),
    ),
  ],
);

/// Step 1: organisation + facility, or driver + truck (server creates the IDs).
class _DetailsStep extends ConsumerStatefulWidget {
  const _DetailsStep({required this.state});
  final OnboardingState state;

  @override
  ConsumerState<_DetailsStep> createState() => _DetailsStepState();
}

class _DetailsStepState extends ConsumerState<_DetailsStep> {
  final _c = <String, TextEditingController>{};
  String? _state;
  bool _refrigerated = false;
  bool _busy = false;
  Map<String, String> _errors = const {};
  Object? _failure;

  bool get _driver => widget.state.user.role == UserRole.driver;

  TextEditingController _ctl(String key) =>
      _c.putIfAbsent(key, TextEditingController.new);

  @override
  void initState() {
    super.initState();
    final s = widget.state;
    final reg = s.registrationDetails;
    String loc(int i) {
      final parts = (reg['location'] ?? '').split(',');
      return parts.length > i ? parts[i].trim() : '';
    }

    if (_driver) {
      _ctl('licenceRef').text =
          s.driver?.demoLicenseRef ?? reg['drivingLicence'] ?? '';
      _ctl('truckRegistrationNo').text =
          s.truck?.registrationNo ?? reg['truckRegistration'] ?? '';
      _ctl('vehicleType').text = s.truck?.vehicleType ?? reg['truckType'] ?? '';
      _ctl('capacityCartons').text =
          '${s.truck?.capacityCartons ?? reg['capacity'] ?? ''}';
      _refrigerated = s.truck?.refrigerated ?? false;
    } else {
      _ctl('organizationName').text =
          s.organization?.name ?? reg['organization'] ?? '';
      _ctl('registrationRef').text =
          s.organization?.registrationRef ?? reg['licence'] ?? '';
      _ctl('city').text = s.organization?.city ?? loc(0);
      _ctl('facilityName').text =
          s.facility?.name ?? reg['facility'] ?? reg['organization'] ?? '';
      _ctl('capacityCartons').text =
          '${s.facility?.capacityCartons ?? reg['capacity'] ?? ''}';
    }
    final savedState = _driver ? null : s.organization?.stateCode;
    _state = savedState;
    if (_state == null) {
      final guess = loc(1).toLowerCase();
      for (final (code, name) in s.states) {
        if (name.toLowerCase() == guess || code.toLowerCase() == guess) {
          _state = code;
        }
      }
    }
  }

  @override
  void dispose() {
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final cap = int.tryParse(_ctl('capacityCartons').text.trim());
    final body = <String, Object?>{
      'stateCode': _state,
      'capacityCartons': ?cap,
      if (_driver) ...{
        'licenceRef': _ctl('licenceRef').text.trim(),
        'truckRegistrationNo': _ctl('truckRegistrationNo').text.trim(),
        'vehicleType': _ctl('vehicleType').text.trim(),
        'refrigerated': _refrigerated,
      } else ...{
        'organizationName': _ctl('organizationName').text.trim(),
        'registrationRef': _ctl('registrationRef').text.trim(),
        'city': _ctl('city').text.trim(),
        'facilityName': _ctl('facilityName').text.trim(),
      },
    };
    setState(() {
      _busy = true;
      _failure = null;
      _errors = const {};
    });
    try {
      await ref.read(complianceRepositoryProvider).saveOnboardingProfile(body);
      ref.invalidate(onboardingProvider);
      if (mounted) showMessage(context, 'Details saved.', success: true);
    } on AppFailure catch (e) {
      setState(() {
        _failure = e;
        _errors = e.fieldErrors;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _field(
    String key,
    String label, {
    String? hint,
    bool number = false,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: Gap.md),
    child: TextField(
      key: Key('onboarding-$key'),
      controller: _ctl(key),
      enabled: widget.state.canEdit && !_busy,
      keyboardType: number ? TextInputType.number : TextInputType.text,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        errorText: _errors[key],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final s = widget.state;
    final saved = s.detailsSaved;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _stepTitle(
              context,
              1,
              _driver
                  ? 'Driver and truck details'
                  : 'Organisation and facility',
              saved,
            ),
            const SizedBox(height: Gap.xs),
            Text(
              saved
                  ? 'Saved as ${_driver ? '${s.driver!.id} / ${s.truck?.id}' : '${s.organization!.id} / ${s.facility?.id}'} (created by the server for your account only).'
                  : 'The server creates your own ${_driver ? 'driver and truck records' : 'organisation and facility'}. You cannot join an existing organisation.',
              style: const TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.md),
            if (_failure != null) ...[
              FailureBox(error: _failure!),
              const SizedBox(height: Gap.md),
            ],
            if (_driver) ...[
              _field(
                'licenceRef',
                'Driving licence reference',
                hint: 'Fictional, e.g. DEMO-DL-0107',
              ),
              _field(
                'truckRegistrationNo',
                'Truck registration number',
                hint: 'e.g. MH-12-DEMO-0107',
              ),
              _field('vehicleType', 'Truck type', hint: 'e.g. Box truck'),
              _field(
                'capacityCartons',
                'Truck capacity (cartons, 1–60)',
                number: true,
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Refrigerated truck'),
                value: _refrigerated,
                onChanged: s.canEdit && !_busy
                    ? (v) => setState(() => _refrigerated = v)
                    : null,
              ),
            ] else ...[
              _field('organizationName', 'Organisation name'),
              _field(
                'registrationRef',
                'Registration reference',
                hint: 'Fictional, e.g. DEMO-MFG-0103',
              ),
              _field('facilityName', 'Facility name'),
              _field('city', 'City'),
              _field(
                'capacityCartons',
                'Facility capacity (cartons)',
                number: true,
              ),
            ],
            DropdownButtonFormField<String>(
              key: const Key('onboarding-stateCode'),
              initialValue: _state,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: 'State',
                errorText: _errors['stateCode'],
              ),
              items: [
                for (final (code, name) in s.states)
                  DropdownMenuItem(value: code, child: Text('$name ($code)')),
              ],
              onChanged: s.canEdit && !_busy
                  ? (v) => setState(() => _state = v)
                  : null,
            ),
            const SizedBox(height: Gap.md),
            if (s.canEdit)
              Align(
                alignment: Alignment.centerRight,
                child: FilledButton.icon(
                  key: const Key('onboarding-save'),
                  onPressed: _busy ? null : _save,
                  icon: const Icon(Icons.save_outlined),
                  label: Text(saved ? 'Save changes' : 'Save details'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _DocumentsStep extends ConsumerWidget {
  const _DocumentsStep({required this.state});
  final OnboardingState state;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = state.user;
    final required = state.checklist.where((c) => c.required);
    final allUploaded = required.every((c) => c.uploaded);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _stepTitle(context, 2, 'Sample documents', allUploaded),
            const SizedBox(height: Gap.xs),
            const Text(
              'Upload fictional sample files only (PDF, PNG or JPEG). Never upload real licences or identity documents.',
              style: TextStyle(color: AppColors.textMuted),
            ),
            const SizedBox(height: Gap.sm),
            for (final c in state.checklist)
              Padding(
                padding: const EdgeInsets.only(bottom: Gap.sm),
                child: c.document != null
                    ? DocumentTile(
                        document: c.document!,
                        onTap: () =>
                            context.go(documentRoute(user, c.document!.id)),
                      )
                    : Card(
                        child: ListTile(
                          leading: const Icon(Icons.radio_button_unchecked),
                          title: Text(
                            '${c.label}${c.required ? ' (required)' : ' (optional)'}',
                          ),
                          subtitle: const Text('Not uploaded yet'),
                          trailing: state.canEdit && state.detailsSaved
                              ? FilledButton.tonal(
                                  key: Key('onboarding-upload-${c.typeCode}'),
                                  onPressed: () => context.go(
                                    uploadRoute(user, typeCode: c.typeCode),
                                  ),
                                  child: const Text('Upload'),
                                )
                              : null,
                        ),
                      ),
              ),
            if (!state.detailsSaved)
              const Text(
                'Save step 1 first: documents are attached to your organisation or driver record.',
                style: TextStyle(color: AppColors.textMuted),
              ),
          ],
        ),
      ),
    );
  }
}

class _SubmitStep extends ConsumerStatefulWidget {
  const _SubmitStep({required this.state});
  final OnboardingState state;

  @override
  ConsumerState<_SubmitStep> createState() => _SubmitStepState();
}

class _SubmitStepState extends ConsumerState<_SubmitStep> {
  bool _busy = false;
  Object? _failure;
  late String _requestId = newClientRequestId('submit-application');

  Future<void> _submit() async {
    final again = widget.state.status == ApplicationStatus.correctionRequested;
    final ok = await showConfirmDialog(
      context,
      title: again ? 'Submit again?' : 'Submit your application?',
      message: 'The demo regulator will review your details and documents. You cannot change them while the application is being reviewed.',
      confirmLabel: 'Submit',
    );
    if (!ok) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      await ref
          .read(complianceRepositoryProvider)
          .submitApplication(_requestId);
      ref.invalidate(onboardingProvider);
      if (mounted) {
        showMessage(context, 'Application submitted.', success: true);
      }
    } on AppFailure catch (e) {
      setState(() => _failure = e);
      if (!e.outcomeUnknown) {
        _requestId = newClientRequestId('submit-application');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.state;
    final done =
        s.status == ApplicationStatus.submitted ||
        s.status == ApplicationStatus.approved;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _stepTitle(context, 3, 'Submit for review', done),
            const SizedBox(height: Gap.sm),
            if (_failure != null) ...[
              FailureBox(error: _failure!),
              const SizedBox(height: Gap.sm),
            ],
            if (s.canEdit && s.missing.isNotEmpty)
              MessageBox(
                tone: Tone.neutral,
                title: 'Still needed',
                message: s.missing.map((m) => '• $m').join('\n'),
              ),
            if (done)
              Text(
                s.status == ApplicationStatus.approved
                    ? 'Approved.'
                    : 'Submitted. Waiting for the regulator.',
              ),
            if (s.canEdit) ...[
              const SizedBox(height: Gap.md),
              Align(
                alignment: Alignment.centerRight,
                child: FilledButton.icon(
                  key: const Key('onboarding-submit'),
                  onPressed: _busy || !s.canSubmit ? null : _submit,
                  icon: const Icon(Icons.send),
                  label: Text(
                    s.status == ApplicationStatus.correctionRequested
                        ? 'Submit again'
                        : 'Submit application',
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
