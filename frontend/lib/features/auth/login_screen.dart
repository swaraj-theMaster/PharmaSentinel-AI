import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../app/route_guard.dart';
import '../../core/failures.dart';
import '../../core/tokens.dart';
import '../../core/validators.dart';
import '../../repositories/providers.dart';
import 'auth_scaffold.dart';
import 'demo_account_picker.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key, this.from});

  /// The page the user tried to open before being asked to sign in.
  final String? from;

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _obscure = true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() => _error = null);
    if (!_formKey.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      // On success the router redirects automatically (see route_guard.dart).
      await ref
          .read(sessionProvider.notifier)
          .signIn(_email.text, _password.text);
    } on AppFailure catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AuthScaffold(
      title: 'Sign in',
      subtitle: ref.watch(appConfigProvider).isCloud
          ? 'Use the account the project team created for you.'
          : 'Use your account or one of the demo accounts below.',
      onBack: () => context.go(Routes.welcome),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (ref.watch(appConfigProvider).isApi)
            _Notice(
              icon: Icons.dns_outlined,
              text: ref.watch(appConfigProvider).modeLabel,
              color: AppColors.info,
            ),
          if (ref.watch(startupProblemProvider) case final problem?)
            _Notice(
              icon: Icons.cloud_off_outlined,
              text: problem,
              color: AppColors.danger,
            ),
          if (widget.from != null)
            const _Notice(
              icon: Icons.lock_outline,
              text: 'Please sign in to open that page.',
              color: AppColors.info,
            ),
          if (_error != null)
            _Notice(
              icon: Icons.error_outline,
              text: _error!,
              color: AppColors.danger,
            ),
          Form(
            key: _formKey,
            child: AutofillGroup(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextFormField(
                    key: const ValueKey('login-email'),
                    controller: _email,
                    decoration: const InputDecoration(
                      labelText: 'Email',
                      hintText: 'name@example.com',
                      prefixIcon: Icon(Icons.mail_outline),
                    ),
                    keyboardType: TextInputType.emailAddress,
                    autofillHints: const [AutofillHints.email],
                    textInputAction: TextInputAction.next,
                    validator: Validators.email,
                  ),
                  const SizedBox(height: Gap.md),
                  TextFormField(
                    key: const ValueKey('login-password'),
                    controller: _password,
                    obscureText: _obscure,
                    decoration: InputDecoration(
                      labelText: 'Password',
                      prefixIcon: const Icon(Icons.lock_outline),
                      suffixIcon: IconButton(
                        tooltip: _obscure ? 'Show password' : 'Hide password',
                        icon: Icon(
                          _obscure
                              ? Icons.visibility_outlined
                              : Icons.visibility_off_outlined,
                        ),
                        onPressed: () => setState(() => _obscure = !_obscure),
                      ),
                    ),
                    autofillHints: const [AutofillHints.password],
                    textInputAction: TextInputAction.done,
                    onFieldSubmitted: (_) => _submit(),
                    validator: Validators.password,
                  ),
                ],
              ),
            ),
          ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              onPressed: () => context.go(Routes.forgotPassword),
              child: const Text('Forgot password?'),
            ),
          ),
          const SizedBox(height: Gap.sm),
          FilledButton(
            key: const ValueKey('login-submit'),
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
                : const Text('Sign in'),
          ),
          const SizedBox(height: Gap.md),
          Wrap(
            alignment: WrapAlignment.center,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              const Text('New here?'),
              TextButton(
                onPressed: () => context.go(Routes.register),
                child: const Text('Create an account'),
              ),
            ],
          ),
          // Stage 13: no shared demo accounts in the public cloud app.
          if (!ref.watch(appConfigProvider).isCloud) ...[
            const SizedBox(height: Gap.lg),
            const Row(
              children: [
                Expanded(child: Divider()),
                Flexible(
                  flex: 3,
                  child: Padding(
                    padding: EdgeInsets.symmetric(horizontal: Gap.md),
                    child: Text(
                      'or use a demo account',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: AppColors.textMuted),
                    ),
                  ),
                ),
                Expanded(child: Divider()),
              ],
            ),
            const SizedBox(height: Gap.lg),
            const DemoAccountPicker(),
          ],
        ],
      ),
    );
  }
}

class _Notice extends StatelessWidget {
  const _Notice({required this.icon, required this.text, required this.color});
  final IconData icon;
  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: Container(
        margin: const EdgeInsets.only(bottom: Gap.lg),
        padding: const EdgeInsets.all(Gap.md),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        child: Row(
          children: [
            Icon(icon, color: color),
            const SizedBox(width: Gap.sm),
            Expanded(child: Text(text)),
          ],
        ),
      ),
    );
  }
}
