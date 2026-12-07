import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../core/failures.dart';
import '../../core/tokens.dart';
import '../../core/validators.dart';
import '../../models/models.dart';
import '../../repositories/auth_repository.dart';
import '../../repositories/providers.dart';
import 'auth_scaffold.dart';

/// A role-specific registration field (blueprint section 04).
class _FieldSpec {
  const _FieldSpec(this.key, this.label, {this.hint, this.number = false});
  final String key;
  final String label;
  final String? hint;
  final bool number;
}

const Map<UserRole, List<_FieldSpec>> _roleFields = {
  UserRole.manufacturer: [
    _FieldSpec('organization', 'Organisation name'),
    _FieldSpec('facility', 'Manufacturing facility name'),
    _FieldSpec('location', 'Facility location (city, state)'),
    _FieldSpec(
      'licence',
      'Manufacturing licence number',
      hint: 'Fictional, e.g. DEMO-MFG-0000',
    ),
    _FieldSpec(
      'gmp',
      'GMP certificate number',
      hint: 'Fictional, e.g. DEMO-GMP-0000',
    ),
  ],
  UserRole.warehouse: [
    _FieldSpec('organization', 'Organisation name'),
    _FieldSpec('facility', 'Storage facility name'),
    _FieldSpec('location', 'Facility location (city, state)'),
    _FieldSpec('capacity', 'Storage capacity (cartons)', number: true),
    _FieldSpec('licence', 'Applicable licence number', hint: 'Fictional'),
  ],
  UserRole.driver: [
    _FieldSpec('phone', 'Phone number', hint: '10-digit number'),
    _FieldSpec(
      'drivingLicence',
      'Driving licence reference',
      hint: 'Fictional, e.g. DEMO-DL-0000',
    ),
    _FieldSpec(
      'truckRegistration',
      'Truck registration number',
      hint: 'e.g. MH-12-DEMO-0000',
    ),
    _FieldSpec('truckType', 'Truck type', hint: 'e.g. Insulated box truck'),
    _FieldSpec(
      'capacity',
      'Truck capacity (standardized cartons)',
      number: true,
    ),
  ],
  UserRole.distributor: [
    _FieldSpec('organization', 'Organisation name'),
    _FieldSpec('location', 'Depot location (city, state)'),
    _FieldSpec('licence', 'Wholesale licence number', hint: 'Fictional'),
  ],
  UserRole.pharmacy: [
    _FieldSpec('organization', 'Pharmacy name'),
    _FieldSpec('location', 'Store location (city, state)'),
    _FieldSpec('licence', 'Retail drug licence number', hint: 'Fictional'),
    _FieldSpec(
      'pharmacist',
      'Registered pharmacist reference',
      hint: 'Fictional',
    ),
  ],
};

class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});

  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final _formKey = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  final Map<String, TextEditingController> _details = {};
  UserRole? _role;
  bool _acknowledged = false;
  bool _ackError = false;
  bool _busy = false;
  String? _error;
  String? _emailError;

  @override
  void dispose() {
    for (final c in [_name, _email, _password, _confirm, ..._details.values]) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _controller(String key) =>
      _details.putIfAbsent(key, TextEditingController.new);

  Future<void> _submit() async {
    setState(() {
      _error = null;
      _emailError = null;
      _ackError = !_acknowledged;
    });
    final valid = _formKey.currentState!.validate();
    if (!valid || !_acknowledged) return;
    setState(() => _busy = true);
    try {
      final fields = _roleFields[_role]!;
      await ref
          .read(sessionProvider.notifier)
          .register(
            RegistrationRequest(
              displayName: _name.text,
              email: _email.text,
              password: _password.text,
              role: _role!,
              details: {
                for (final f in fields) f.key: _controller(f.key).text.trim(),
              },
            ),
          );
      // Router redirects the new (pending) account to /account-status.
    } on AppFailure catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _emailError = e.fieldErrors['email'];
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const gap = SizedBox(height: Gap.md);
    return AuthScaffold(
      title: 'Create an account',
      subtitle: 'New accounts start as "pending" until documents are reviewed.',
      onBack: () => context.go(Routes.welcome),
      child: Form(
        key: _formKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: Gap.lg),
                child: Text(
                  _error!,
                  style: const TextStyle(color: AppColors.danger),
                ),
              ),
            Text('Your details', style: theme.textTheme.titleMedium),
            gap,
            TextFormField(
              controller: _name,
              decoration: const InputDecoration(labelText: 'Full name'),
              textInputAction: TextInputAction.next,
              validator: (v) => Validators.required(v, field: 'Full name'),
            ),
            gap,
            TextFormField(
              key: const ValueKey('register-email'),
              controller: _email,
              decoration: InputDecoration(
                labelText: 'Email',
                errorText: _emailError,
              ),
              keyboardType: TextInputType.emailAddress,
              textInputAction: TextInputAction.next,
              validator: Validators.email,
            ),
            gap,
            TextFormField(
              controller: _password,
              obscureText: true,
              decoration: const InputDecoration(
                labelText: 'Password',
                helperText: 'At least 8 characters with a letter and a number.',
              ),
              textInputAction: TextInputAction.next,
              validator: Validators.newPassword,
            ),
            gap,
            TextFormField(
              controller: _confirm,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Confirm password'),
              textInputAction: TextInputAction.next,
              validator: (v) =>
                  v != _password.text ? 'Passwords do not match.' : null,
            ),
            const SizedBox(height: Gap.xl),
            Text('Your role', style: theme.textTheme.titleMedium),
            gap,
            DropdownButtonFormField<UserRole>(
              key: const ValueKey('register-role'),
              initialValue: _role,
              isExpanded: true,
              decoration: const InputDecoration(
                labelText: 'I am registering as',
              ),
              items: [
                // Regulator is intentionally NOT offered (blueprint R01 / S1-02).
                for (final r in UserRole.publiclyRegistrable)
                  DropdownMenuItem(value: r, child: Text(r.label)),
              ],
              onChanged: (r) => setState(() => _role = r),
              validator: (r) => r == null ? 'Please choose a role.' : null,
            ),
            const SizedBox(height: Gap.sm),
            const Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline, size: 16, color: AppColors.textMuted),
                SizedBox(width: Gap.xs),
                Expanded(
                  child: Text(
                    'Regulator accounts are created by administrators only and '
                    'cannot be chosen here.',
                    style: TextStyle(
                      fontSize: 12.5,
                      color: AppColors.textMuted,
                    ),
                  ),
                ),
              ],
            ),
            if (_role != null) ...[
              const SizedBox(height: Gap.xl),
              Text(
                '${_role!.label} details',
                style: theme.textTheme.titleMedium,
              ),
              gap,
              for (final f in _roleFields[_role]!) ...[
                TextFormField(
                  key: ValueKey('register-${_role!.wire}-${f.key}'),
                  controller: _controller(f.key),
                  decoration: InputDecoration(
                    labelText: f.label,
                    hintText: f.hint,
                  ),
                  keyboardType: f.number ? TextInputType.number : null,
                  textInputAction: TextInputAction.next,
                  validator: (v) {
                    if (f.key == 'phone') {
                      return Validators.required(v, field: f.label) ??
                          Validators.phone(v);
                    }
                    if (f.number) {
                      return Validators.positiveInt(v, field: f.label);
                    }
                    return Validators.required(v, field: f.label);
                  },
                ),
                gap,
              ],
            ],
            const SizedBox(height: Gap.sm),
            CheckboxListTile(
              value: _acknowledged,
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              onChanged: (v) => setState(() {
                _acknowledged = v ?? false;
                _ackError = false;
              }),
              title: const Text(
                'I understand this is an academic prototype and I will only enter fictional data.',
              ),
              subtitle: _ackError
                  ? const Text(
                      'Please confirm to continue.',
                      style: TextStyle(color: AppColors.danger),
                    )
                  : null,
            ),
            const SizedBox(height: Gap.lg),
            FilledButton(
              key: const ValueKey('register-submit'),
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? const SizedBox(
                      width: 22,
                      height: 22,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.5,
                        color: AppColors.white,
                      ),
                    )
                  : const Text('Create account'),
            ),
            const SizedBox(height: Gap.md),
            Wrap(
              alignment: WrapAlignment.center,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                const Text('Already registered?'),
                TextButton(
                  onPressed: () => context.go(Routes.login),
                  child: const Text('Sign in'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
