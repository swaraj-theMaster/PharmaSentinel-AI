import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/tokens.dart';
import '../../core/validators.dart';
import '../../repositories/providers.dart';
import '../../shared/widgets/dialogs.dart';
import '../../shared/widgets/layout.dart';
import '../../shared/widgets/lists.dart';
import '../../shared/widgets/status_chip.dart';

class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _name;
  late final TextEditingController _phone;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    final user = ref.read(sessionProvider);
    _name = TextEditingController(text: user?.displayName);
    _phone = TextEditingController(text: user?.phone);
  }

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() => _busy = true);
    await ref
        .read(sessionProvider.notifier)
        .updateProfile(displayName: _name.text, phone: _phone.text);
    if (!mounted) return;
    setState(() => _busy = false);
    showMessage(context, 'Profile saved for this demo session.', success: true);
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(sessionProvider);
    final refs = ref.watch(referenceDataProvider).asData?.value;
    if (user == null) return const SizedBox.shrink();
    final org = refs?.organizations[user.organizationId];
    final driver = refs?.drivers[user.driverId];

    return PageBody(
      children: [
        const PageHeader(
          title: 'Your profile',
          subtitle: 'Name and phone can be edited. Role and organisation are managed by the platform.',
        ),
        ResponsiveColumns(
          left: [
            SectionCard(
              title: 'Editable details',
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    TextFormField(
                      controller: _name,
                      decoration: const InputDecoration(
                        labelText: 'Display name',
                      ),
                      validator: (v) =>
                          Validators.required(v, field: 'Display name'),
                    ),
                    const SizedBox(height: Gap.md),
                    TextFormField(
                      controller: _phone,
                      decoration: const InputDecoration(
                        labelText: 'Phone (optional)',
                        hintText: '+91 90000 00000',
                      ),
                      keyboardType: TextInputType.phone,
                      validator: Validators.phone,
                    ),
                    const SizedBox(height: Gap.lg),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: FilledButton.icon(
                        onPressed: _busy ? null : _save,
                        icon: _busy
                            ? const SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: AppColors.white,
                                ),
                              )
                            : const Icon(Icons.save_outlined),
                        label: const Text('Save changes'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
          right: [
            SectionCard(
              title: 'Account',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  InfoRow('Email', user.email),
                  InfoRow('Role', user.role.label),
                  if (org != null)
                    InfoRow('Organisation', '${org.name} (${org.id})'),
                  if (org != null)
                    InfoRow('Location', '${org.city}, ${org.stateCode}'),
                  if (driver != null) InfoRow('Driver ID', driver.id),
                  if (driver != null)
                    InfoRow('Licence reference', driver.demoLicenseRef),
                  InfoRow('User ID', user.uid),
                  const SizedBox(height: Gap.sm),
                  StatusChip(
                    'Account ${user.status.label.toLowerCase()}',
                    tone: Tone.success,
                  ),
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }
}
