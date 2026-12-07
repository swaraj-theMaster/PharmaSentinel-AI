import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/navigation/role_navigation.dart';
import '../../core/failures.dart';
import '../../core/formatters.dart';
import '../../core/tokens.dart';
import '../../models/models.dart';
import '../../repositories/distribution_repository.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/state_views.dart';
import '../../shared/widgets/status_chip.dart';
import '../../shared/widgets/workflow.dart';
import '../modules/module_scaffold.dart';

const privacyNote =
    'Fictional demo records only – never enter real names, ID numbers, contact details or medical history. '
    'Patients have no app account. Only this pharmacy sees them; the regulator sees pseudonymous references.';

Tone toneForRx(String e) => switch (e) {
  'valid' => Tone.success,
  'expired' || 'revoked' => Tone.danger,
  _ => Tone.warning,
};

Widget _needsApi() => const MessageBox(
  tone: Tone.warning,
  title: 'Needs Emulator/API mode',
  message: r'Patients, prescriptions and dispensing are stored on the local server. Start the app with scripts\start-all.ps1.',
);

// ======================================================================= patients list

/// Stage 11: wording for prescription checks (the shared card used to talk about documents).
const rxCheckNote =
    'Fictional prescription compared with the synthetic prescription registry: patient, referral, medicine, status, '
    'validity and remaining units. Not a real prescription or a medical verification.';

class PatientsView extends ConsumerStatefulWidget {
  const PatientsView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<PatientsView> createState() => _PatientsViewState();
}

class _PatientsViewState extends ConsumerState<PatientsView> {
  final _q = TextEditingController();
  List<PatientRecord>? _rows;
  Object? _error;

  @override
  void initState() {
    super.initState();
    if (ref.read(distributionRepositoryProvider).supported) _load();
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final r = await ref
          .read(distributionRepositoryProvider)
          .patients(query: _q.text.trim());
      if (!mounted) return;
      setState(() {
        _rows = r;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _create() async {
    final created = await showDialog<String>(
      context: context,
      builder: (_) => const _NewPatientDialog(),
    );
    if (created != null && mounted) {
      showMessage(
        context,
        'Fictional patient $created created.',
        success: true,
      );
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(distributionRepositoryProvider).supported;
    return ModulePage(
      module: widget.module,
      operationalNote: 'Working demo: $privacyNote',
      actions: [
        if (supported)
          FilledButton.icon(
            key: const Key('new-patient'),
            onPressed: _create,
            icon: const Icon(Icons.person_add_alt),
            label: const Text('New fictional patient'),
          ),
      ],
      children: [
        if (!supported)
          _needsApi()
        else ...[
          Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('patient-search'),
                  controller: _q,
                  decoration: const InputDecoration(
                    labelText: 'Search by patient ID, referral ID or name',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onSubmitted: (_) => _load(),
                ),
              ),
              const SizedBox(width: Gap.sm),
              OutlinedButton(onPressed: _load, child: const Text('Search')),
            ],
          ),
          const SizedBox(height: Gap.md),
          if (_error != null)
            ErrorView(error: _error!, onRetry: _load)
          else if (_rows == null)
            const LoadingView()
          else if (_rows!.isEmpty)
            const EmptyView(
              title: 'No patients',
              message: 'Create a fictional patient to start.',
            )
          else
            for (final p in _rows!)
              Card(
                child: ListTile(
                  key: Key('patient-${p.id}'),
                  leading: const Icon(
                    Icons.person_outline,
                    color: AppColors.teal,
                  ),
                  title: Text('${p.displayName} · ${p.id}'),
                  subtitle: Text(
                    'Referral ${p.referralIds.join(', ')} · reference ${p.patientRef ?? '–'}',
                  ),
                  trailing: StatusChip(
                    p.status == 'active' ? 'Active' : 'Inactive',
                    tone: p.status == 'active' ? Tone.success : Tone.neutral,
                  ),
                  onTap: () => context.go('/pharmacy/patients/${p.id}'),
                ),
              ),
        ],
      ],
    );
  }
}

class _NewPatientDialog extends ConsumerStatefulWidget {
  const _NewPatientDialog();

  @override
  ConsumerState<_NewPatientDialog> createState() => _NewPatientDialogState();
}

class _NewPatientDialogState extends ConsumerState<_NewPatientDialog> {
  final _name = TextEditingController();
  final _issuer = TextEditingController(text: 'Fictional Mysuru Clinic');
  final _crid = newClientRequestId('patient');
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _name.dispose();
    _issuer.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _busy = true);
    try {
      final (p, _) = await ref
          .read(distributionRepositoryProvider)
          .createPatient(
            _name.text.trim(),
            _crid,
            referralIssuer: _issuer.text.trim(),
          );
      if (mounted) Navigator.of(context).pop(p.id);
    } on AppFailure catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('New fictional patient'),
    content: SizedBox(
      width: 400,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const MessageBox(tone: Tone.warning, message: privacyNote),
          const SizedBox(height: Gap.sm),
          TextField(
            key: const Key('patient-name'),
            controller: _name,
            decoration: InputDecoration(
              labelText: 'Fictional display name',
              errorText: _error,
            ),
          ),
          TextField(
            controller: _issuer,
            decoration: const InputDecoration(
              labelText: 'Fictional referral issuer',
            ),
          ),
          const SizedBox(height: Gap.xs),
          const Text(
            'The server creates the patient ID and a referral ID.',
            style: TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Cancel'),
      ),
      FilledButton(
        key: const Key('patient-save'),
        onPressed: _busy ? null : _save,
        child: const Text('Create'),
      ),
    ],
  );
}

// ======================================================================= patient detail

class PatientDetailScreen extends ConsumerStatefulWidget {
  const PatientDetailScreen({super.key, required this.patientId});
  final String patientId;

  @override
  ConsumerState<PatientDetailScreen> createState() =>
      _PatientDetailScreenState();
}

class _PatientDetailScreenState extends ConsumerState<PatientDetailScreen> {
  PatientDetail? _d;
  Object? _error;

  @override
  void initState() {
    super.initState();
    if (ref.read(distributionRepositoryProvider).supported) _load();
  }

  Future<void> _load() async {
    try {
      final d = await ref
          .read(distributionRepositoryProvider)
          .patient(widget.patientId);
      if (!mounted) return;
      setState(() {
        _d = d;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _toggle() async {
    final p = _d!.patient;
    try {
      await ref
          .read(distributionRepositoryProvider)
          .updatePatient(
            p.id,
            newClientRequestId('patient-upd'),
            status: p.status == 'active' ? 'inactive' : 'active',
          );
      await _load();
    } on AppFailure catch (e) {
      if (mounted) showMessage(context, e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(distributionRepositoryProvider).supported;
    final d = _d;
    return PageBody(
      children: [
        const BackLink(label: 'Patients', path: '/pharmacy/patients'),
        PageHeader(title: 'Patient ${widget.patientId}', subtitle: privacyNote),
        if (!supported)
          _needsApi()
        else if (_error != null)
          ErrorView(error: _error!, onRetry: _load)
        else if (d == null)
          const LoadingView()
        else ...[
          Card(
            child: Padding(
              padding: const EdgeInsets.all(Gap.lg),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SummaryList(
                    rows: [
                      ('Fictional name', d.patient.displayName),
                      ('Patient ID', d.patient.id),
                      ('Pseudonymous reference', d.patient.patientRef ?? '–'),
                      (
                        'Referrals',
                        d.referrals
                            .map((r) => '${r['id']} (${r['issuerRef']})')
                            .join(', '),
                      ),
                      ('Record status', d.patient.status),
                    ],
                  ),
                  const SizedBox(height: Gap.sm),
                  Wrap(
                    spacing: Gap.sm,
                    children: [
                      FilledButton.icon(
                        key: const Key('patient-dispense'),
                        onPressed: d.patient.status == 'active'
                            ? () => context.go(
                                '/pharmacy/dispense?patient=${d.patient.id}',
                              )
                            : null,
                        icon: const Icon(Icons.medication_outlined),
                        label: const Text('Dispense for this patient'),
                      ),
                      OutlinedButton(
                        onPressed: _toggle,
                        child: Text(
                          d.patient.status == 'active'
                              ? 'Mark inactive'
                              : 'Mark active',
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: Gap.md),
          SectionCard(
            title: 'Fictional prescriptions',
            child: Column(
              children: [
                if (d.prescriptions.isEmpty)
                  const Text('No prescriptions in the synthetic registry.'),
                for (final rx in d.prescriptions) PrescriptionTile(rx: rx),
              ],
            ),
          ),
          const SizedBox(height: Gap.md),
          SectionCard(
            title: 'Dispensing history',
            child: Column(
              children: [
                if (d.dispensing.isEmpty) const Text('Nothing dispensed yet.'),
                for (final x in d.dispensing)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(
                      Icons.medication,
                      color: AppColors.teal,
                    ),
                    title: Text(
                      '${x['units']} units · ${x['prescriptionId'] ?? x['prescriptionRef']} · carton ${x['packageId'] ?? '–'}',
                    ),
                    subtitle: Text(
                      '${x['dispensingRef'] ?? x['id']} · ${formatDateTime(DateTime.parse(x['dispensedAt'] as String))}',
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(height: Gap.sm),
          Text(
            d.note,
            style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
          ),
        ],
      ],
    );
  }
}

class PrescriptionTile extends StatelessWidget {
  const PrescriptionTile({
    super.key,
    required this.rx,
    this.onTap,
    this.selected = false,
  });
  final PrescriptionRecord rx;
  final VoidCallback? onTap;
  final bool selected;

  @override
  Widget build(BuildContext context) => ListTile(
    key: Key('rx-${rx.id}'),
    selected: selected,
    contentPadding: EdgeInsets.zero,
    onTap: onTap,
    leading: Icon(
      selected ? Icons.radio_button_checked : Icons.description_outlined,
      color: AppColors.teal,
    ),
    title: Text('${rx.id} · ${rx.productName ?? rx.productId}'),
    subtitle: Text(
      '${formatCount(rx.remainingUnits)} of ${formatCount(rx.authorizedUnits)} units left · valid until '
      '${rx.validUntil == null ? '–' : formatDate(rx.validUntil!)} · referral ${rx.referralId ?? '–'}'
      '${rx.caseLabel != null ? ' · demo case: ${rx.caseLabel}' : ''}',
    ),
    trailing: StatusChip(rx.eligibility, tone: toneForRx(rx.eligibility)),
  );
}

// ======================================================================= prescription check + identity info

class PrescriptionCheckView extends ConsumerStatefulWidget {
  const PrescriptionCheckView({super.key, required this.module});
  final NavModule module;

  @override
  ConsumerState<PrescriptionCheckView> createState() =>
      _PrescriptionCheckViewState();
}

class _PrescriptionCheckViewState extends ConsumerState<PrescriptionCheckView> {
  final _patient = TextEditingController();
  final _rx = TextEditingController();
  EligibilityReport? _report;
  PrescriptionRecord? _found;
  Object? _error;

  @override
  void dispose() {
    _patient.dispose();
    _rx.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    try {
      final (rep, rx) = await ref
          .read(distributionRepositoryProvider)
          .checkPrescription(
            prescriptionId: _rx.text,
            patientId: _patient.text.trim().toUpperCase(),
          );
      setState(() {
        _report = rep;
        _found = rx;
        _error = null;
      });
    } catch (e) {
      setState(() => _error = e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final supported = ref.watch(distributionRepositoryProvider).supported;
    return ModulePage(
      module: widget.module,
      operationalNote: 'Working demo: a deterministic match against a SYNTHETIC prescription registry – not a medical, legal or government verification. The app never calculates or changes a dose.',
      children: [
        if (!supported)
          _needsApi()
        else ...[
          ResponsiveColumns(
            left: [
              TextField(
                key: const Key('check-patient'),
                controller: _patient,
                decoration: const InputDecoration(
                  labelText: 'Patient ID (e.g. PAT-0001)',
                ),
              ),
              const SizedBox(height: Gap.sm),
              TextField(
                key: const Key('check-rx'),
                controller: _rx,
                decoration: const InputDecoration(
                  labelText: 'Prescription ID (e.g. RX-01)',
                ),
              ),
              const SizedBox(height: Gap.md),
              FilledButton(
                key: const Key('check-go'),
                onPressed: _check,
                child: const Text('Check prescription'),
              ),
            ],
            right: [
              if (_error != null) FailureBox(error: _error!),
              if (_report != null)
                EligibilityCard(
                  report: _report!,
                  title: 'Synthetic prescription check',
                  note: rxCheckNote,
                ),
              if (_found != null) ...[
                const SizedBox(height: Gap.sm),
                PrescriptionTile(rx: _found!),
                if (_found!.dosageText != null)
                  MessageBox(
                    tone: Tone.info,
                    title: 'Dosage text (copied from the fictional record)',
                    message: _found!.dosageText!,
                  ),
              ],
            ],
          ),
        ],
      ],
    );
  }
}

class IdentityInfoView extends StatelessWidget {
  const IdentityInfoView({super.key, required this.module});
  final NavModule module;

  @override
  Widget build(BuildContext context) => ModulePage(
    module: module,
    operationalNote: 'Working demo: the identity step is part of the dispensing wizard. It is SIMULATED – no fingerprint sensor is used, no image or template is captured or stored, and no real biometric match takes place.',
    children: [
      Card(
        child: Padding(
          padding: const EdgeInsets.all(Gap.xl),
          child: Column(
            children: [
              const Icon(Icons.fingerprint, size: 72, color: AppColors.teal),
              const SizedBox(height: Gap.sm),
              const Text(
                'A confirmation is stored only as a flag-like event (who, which patient, referral and prescription, when). It is valid for 30 minutes and for ONE dispensing of exactly that prescription.',
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: Gap.md),
              FilledButton(
                onPressed: () => context.go('/pharmacy/dispense'),
                child: const Text('Open the dispensing wizard'),
              ),
            ],
          ),
        ),
      ),
    ],
  );
}

// ======================================================================= dispensing wizard

class DispenseScreen extends ConsumerStatefulWidget {
  const DispenseScreen({
    super.key,
    required this.module,
    this.initialPatientId,
  });
  final NavModule module;
  final String? initialPatientId;

  @override
  ConsumerState<DispenseScreen> createState() => _DispenseScreenState();
}

class _DispenseScreenState extends ConsumerState<DispenseScreen> {
  List<PatientRecord>? _patients;
  PatientDetail? _detail;
  String? _referral;
  PrescriptionRecord? _rx;
  EligibilityReport? _rxReport;
  String? _identityId;
  StockOptions? _stock;
  StockCarton? _carton;
  final _units = TextEditingController();
  Map<String, Object?>? _preview;
  Map<String, Object?>? _done;
  Object? _error;
  bool _busy = false;
  String _crid = newClientRequestId('dispense');

  DistributionRepository get _repo => ref.read(distributionRepositoryProvider);

  @override
  void initState() {
    super.initState();
    if (_repo.supported) _start();
  }

  @override
  void dispose() {
    _units.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    try {
      final ps = await _repo.patients();
      setState(
        () => _patients = ps.where((p) => p.status == 'active').toList(),
      );
      final initial = widget.initialPatientId;
      if (initial != null && ps.any((p) => p.id == initial)) {
        await _pickPatient(initial);
      }
    } catch (e) {
      setState(() => _error = e);
    }
  }

  Future<void> _run(Future<void> Function() f) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await f();
    } catch (e) {
      setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickPatient(String id) => _run(() async {
    final d = await _repo.patient(id);
    setState(() {
      _detail = d;
      _referral = d.patient.referralIds.firstOrNull;
      _rx = null;
      _rxReport = null;
      _identityId = null;
      _stock = null;
      _carton = null;
      _preview = null;
      _done = null;
    });
  });

  Future<void> _pickRx(PrescriptionRecord rx) => _run(() async {
    final (rep, found) = await _repo.checkPrescription(
      prescriptionId: rx.id,
      patientId: _detail!.patient.id,
      referralId: _referral,
      productId: rx.productId,
    );
    setState(() {
      _rx = found ?? rx;
      _rxReport = rep;
      _identityId = null;
      _carton = null;
      _preview = null;
      _stock = null;
    });
    if (rep.eligible) {
      final st = await _repo.stock(rx.productId);
      setState(() {
        _stock = st;
        _carton = st.cartons.firstOrNull;
      });
    }
  });

  Future<void> _identify() => _run(() async {
    final r = await _repo.confirmIdentity(
      _detail!.patient.id,
      _referral!,
      _rx!.id,
      newClientRequestId('identity'),
    );
    setState(() => _identityId = (r['confirmation'] as Map)['id'] as String);
  });

  DispenseRequestData _data() => DispenseRequestData(
    patientId: _detail!.patient.id,
    referralId: _referral!,
    prescriptionId: _rx!.id,
    packageId: _carton!.package.id,
    units: int.tryParse(_units.text.trim()) ?? 0,
    identityConfirmationId: _identityId,
  );

  Future<void> _review() => _run(() async {
    final p = await _repo.preview(_data());
    setState(() => _preview = p);
  });

  Future<void> _confirm() async {
    final ok = await showConfirmDialog(
      context,
      title: 'Dispense ${_units.text} units?',
      message:
          '${_units.text} units leave carton ${_carton!.package.id} and are counted against ${_rx!.id}. This is recorded once.',
      confirmLabel: 'Dispense',
    );
    if (!ok) return;
    await _run(() async {
      try {
        final r = await _repo.dispense(_data(), _crid);
        ref.read(dataRevisionProvider.notifier).bump();
        setState(() => _done = r);
        _crid = newClientRequestId('dispense');
      } on AppFailure catch (e) {
        if (!e.outcomeUnknown) _crid = newClientRequestId('dispense');
        rethrow;
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!_repo.supported) {
      return ModulePage(module: widget.module, children: [_needsApi()]);
    }
    final done = _done;
    return ModulePage(
      module: widget.module,
      operationalNote: 'Working demo: every check is repeated on the server. Fictional patients and prescriptions only; the identity step is SIMULATED; the dose text is copied from the fictional prescription, never calculated.',
      children: [
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.md),
            child: FailureBox(error: _error!),
          ),
        if (done != null)
          SuccessPanel(
            key: const Key('dispense-done'),
            title: 'Dispensed',
            message:
                '${(done['dispensing'] as Map)['units']} units recorded as ${(done['dispensing'] as Map)['dispensingRef']}. '
                'Carton ${(done['package'] as Map)['id']} has ${(done['package'] as Map)['remainingUnits']} of '
                '${(done['package'] as Map)['initialUnits']} units left; prescription ${(done['prescription'] as Map)['id']} has '
                '${(done['prescription'] as Map)['remainingUnits']} units left.',
            actions: [
              FilledButton(
                onPressed: () {
                  final id = _detail!.patient.id;
                  setState(() => _done = null);
                  _pickPatient(id);
                },
                child: const Text('New dispensing'),
              ),
              OutlinedButton(
                onPressed: () => context.go('/pharmacy/history'),
                child: const Text('Dispensing history'),
              ),
            ],
          )
        else ...[
          _step(1, 'Patient and referral', _patientStep()),
          if (_detail != null)
            _step(2, 'Prescription (synthetic registry check)', _rxStep()),
          if (_rx != null && (_rxReport?.eligible ?? false))
            _step(3, 'Simulated identity confirmation', _identityStep()),
          if (_identityId != null)
            _step(4, 'Product, batch and carton (FEFO)', _stockStep()),
          if (_identityId != null && _carton != null)
            _step(5, 'Quantity and review', _qtyStep()),
        ],
      ],
    );
  }

  Widget _step(int n, String title, Widget child) => Padding(
    padding: const EdgeInsets.only(bottom: Gap.md),
    child: Card(
      child: Padding(
        padding: const EdgeInsets.all(Gap.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                CircleAvatar(
                  radius: 14,
                  backgroundColor: AppColors.teal,
                  child: Text(
                    '$n',
                    style: const TextStyle(color: Colors.white),
                  ),
                ),
                const SizedBox(width: Gap.sm),
                Expanded(
                  child: Text(
                    title,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
              ],
            ),
            const SizedBox(height: Gap.sm),
            child,
          ],
        ),
      ),
    ),
  );

  Widget _patientStep() {
    final ps = _patients;
    if (ps == null) return const LoadingView();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        DropdownButtonFormField<String>(
          isExpanded: true,
          key: const Key('dispense-patient'),
          initialValue: _detail?.patient.id,
          decoration: const InputDecoration(labelText: 'Fictional patient'),
          items: [
            for (final p in ps)
              DropdownMenuItem(
                value: p.id,
                child: Text(
                  '${p.id} · ${p.displayName}',
                  overflow: TextOverflow.ellipsis,
                ),
              ),
          ],
          onChanged: _busy ? null : (v) => v == null ? null : _pickPatient(v),
        ),
        if (_detail != null)
          DropdownButtonFormField<String>(
            isExpanded: true,
            key: const Key('dispense-referral'),
            initialValue: _referral,
            decoration: const InputDecoration(labelText: 'Referral'),
            items: [
              for (final r in _detail!.patient.referralIds)
                DropdownMenuItem(value: r, child: Text(r)),
            ],
            onChanged: (v) => setState(() => _referral = v),
          ),
      ],
    );
  }

  Widget _rxStep() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (_detail!.prescriptions.isEmpty)
        const Text(
          'This patient has no prescriptions in the synthetic registry.',
        ),
      for (final rx in _detail!.prescriptions)
        PrescriptionTile(
          rx: rx,
          selected: _rx?.id == rx.id,
          onTap: _busy ? null : () => _pickRx(rx),
        ),
      if (_rxReport != null) ...[
        const SizedBox(height: Gap.sm),
        EligibilityCard(
          report: _rxReport!,
          title: 'Synthetic prescription check (not a real verification)',
          note: rxCheckNote,
        ),
      ],
      if (_rx?.dosageText != null && (_rxReport?.eligible ?? false))
        MessageBox(
          tone: Tone.info,
          title: 'Dosage text copied from the fictional record',
          message: _rx!.dosageText!,
        ),
    ],
  );

  Widget _identityStep() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      SummaryList(
        rows: [
          ('Patient', _detail!.patient.id),
          ('Referral', _referral ?? '–'),
          ('Prescription', _rx!.id),
        ],
      ),
      const SizedBox(height: Gap.sm),
      Icon(
        Icons.fingerprint,
        size: 64,
        color: _identityId == null ? AppColors.textMuted : AppColors.success,
      ),
      const Text(
        'SIMULATED – no fingerprint is read, captured, stored or matched. This button only records that the pharmacist confirmed the patient in this demo.',
        textAlign: TextAlign.center,
        style: TextStyle(fontSize: 12, color: AppColors.textMuted),
      ),
      const SizedBox(height: Gap.sm),
      if (_identityId == null)
        FilledButton.icon(
          key: const Key('simulate-fingerprint'),
          onPressed: _busy ? null : _identify,
          icon: const Icon(Icons.fingerprint),
          label: const Text('Simulate fingerprint confirmation'),
        )
      else
        MessageBox(
          key: const Key('identity-ok'),
          tone: Tone.success,
          title: 'Simulated confirmation $_identityId',
          message:
              'Valid for 30 minutes and only for ${_detail!.patient.id} / ${_rx!.id}.',
        ),
    ],
  );

  Widget _stockStep() {
    final st = _stock;
    if (st == null) return const LoadingView();
    if (st.cartons.isEmpty) {
      return const MessageBox(
        tone: Tone.warning,
        message: 'No eligible stock of this medicine (expired, held, reserved or empty cartons are excluded).',
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          st.policy,
          style: const TextStyle(fontSize: 12, color: AppColors.textMuted),
        ),
        RadioGroup<String>(
          groupValue: _carton?.package.id,
          onChanged: (id) => setState(() {
            _carton = st.cartons.firstWhere((x) => x.package.id == id);
            _preview = null;
          }),
          child: Column(
            children: [
              for (final c in st.cartons)
                RadioListTile<String>(
                  key: Key('carton-${c.package.id}'),
                  contentPadding: EdgeInsets.zero,
                  value: c.package.id,
                  title: Text(
                    '${c.package.id} · batch ${c.batch.batchNumber}${c.recommended ? ' · FEFO recommended' : ''}',
                  ),
                  subtitle: Text(
                    '${formatCount(c.package.remainingUnits)} of ${formatCount(c.package.initialUnits)} units left'
                    '${c.opened ? ' (opened)' : ''} · expires ${formatDate(c.batch.expiresAt)}',
                  ),
                ),
            ],
          ),
        ),
        if (st.excluded.isNotEmpty)
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: Text('${st.excluded.length} carton(s) not allowed'),
            children: [
              for (final c in st.excluded)
                ListTile(
                  dense: true,
                  title: Text(c.package.id),
                  subtitle: Text(c.reason ?? ''),
                ),
            ],
          ),
      ],
    );
  }

  Widget _qtyStep() {
    final p = _preview;
    final carton = _carton!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextField(
          key: const Key('dispense-units'),
          controller: _units,
          keyboardType: TextInputType.number,
          decoration: InputDecoration(
            labelText: 'Units to dispense',
            helperText:
                'At most ${formatCount(carton.package.remainingUnits)} from this carton and ${formatCount(_rx!.remainingUnits)} on the prescription.',
          ),
          onChanged: (_) => setState(() => _preview = null),
        ),
        const SizedBox(height: Gap.sm),
        OutlinedButton(
          key: const Key('dispense-review'),
          onPressed: _busy ? null : _review,
          child: const Text('Review'),
        ),
        if (p != null) ...[
          const SizedBox(height: Gap.sm),
          SummaryList(
            rows: [
              (
                'Patient',
                '${_detail!.patient.id} (${_detail!.patient.patientRef ?? ''})',
              ),
              ('Prescription', '${_rx!.id} · ${_rx!.productName ?? ''}'),
              (
                'Carton',
                '${carton.package.id} · batch ${carton.batch.batchNumber}',
              ),
              ('Units now', '${p['units']}'),
              (
                'Carton after',
                '${p['cartonUnitsAfter']} of ${carton.package.initialUnits} units',
              ),
              (
                'Prescription after',
                '${p['prescriptionUnitsAfter']} units left',
              ),
              (
                'Identity',
                (p['identityConfirmed'] == true)
                    ? 'Simulated confirmation recorded'
                    : 'Missing',
              ),
            ],
          ),
          if (p['dosageText'] != null)
            MessageBox(
              tone: Tone.info,
              title: 'Dosage text (from the fictional prescription)',
              message: '${p['dosageText']}',
            ),
          const SizedBox(height: Gap.sm),
          FilledButton.icon(
            key: const Key('dispense-confirm'),
            onPressed: _busy || p['canConfirm'] != true ? null : _confirm,
            icon: const Icon(Icons.medication),
            label: const Text('Confirm dispensing'),
          ),
        ],
      ],
    );
  }
}
