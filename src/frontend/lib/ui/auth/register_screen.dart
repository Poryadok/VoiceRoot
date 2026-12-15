import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../l10n/app_localizations.dart';
import '../../state/auth_providers.dart';
import '../../theme/voice_colors.dart';
import '../../theme/voice_layout.dart';
import '../core/voice_primary_button.dart';
import '../core/voice_secondary_button.dart';
import 'auth_errors.dart';
import 'auth_screen.dart';

/// Separate registration screen (Screen/Auth/Register).
class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});

  static const Key screenKey = Key('register_screen');
  static const Key displayNameFieldKey = Key('register_display_name');
  static const Key tagFieldKey = Key('register_tag');
  static const Key emailFieldKey = Key('register_email');
  static const Key passwordFieldKey = Key('register_password');
  static const Key confirmPasswordFieldKey = Key('register_confirm_password');
  static const Key submitButtonKey = Key('register_submit');
  static const Key backToLoginButtonKey = Key('register_back_to_login');
  static const Key retryNameSaveButtonKey = Key('register_retry_name');
  static const Key personalTabKey = Key('register_tab_personal');
  static const Key organizationTabKey = Key('register_tab_organization');

  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final _formKey = GlobalKey<FormState>();
  final _displayNameController = TextEditingController();
  final _tagController = TextEditingController();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();

  var _busy = false;
  String? _errorKey;
  var _nameSaveFailed = false;
  var _nameSaveBusy = false;
  int? _pendingInstallGeneration;
  String? _pendingDisplayName;

  @override
  void dispose() {
    _displayNameController.dispose();
    _tagController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  String? _validateRequired(String? value, AppLocalizations l10n) {
    if (value == null || value.trim().isEmpty) {
      return l10n.authErrorEmptyFields;
    }
    return null;
  }

  String? _emailValidator(String? value, AppLocalizations l10n) {
    if (value == null || value.trim().isEmpty) {
      return l10n.authErrorEmailRequired;
    }
    return null;
  }

  String? _passwordValidator(String? value, AppLocalizations l10n) {
    if (value == null || value.isEmpty) {
      return l10n.authErrorEmptyFields;
    }
    if (value.length < AuthScreen.minPasswordLength) {
      return l10n.authErrorPasswordTooShort;
    }
    return null;
  }

  String? _confirmPasswordValidator(String? value, AppLocalizations l10n) {
    if (value == null || value.isEmpty) {
      return l10n.authErrorEmptyFields;
    }
    if (value != _passwordController.text) {
      return l10n.registerPasswordMismatch;
    }
    return null;
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    final displayName = _displayNameController.text.trim();
    if (email.isEmpty || password.isEmpty) {
      setState(() => _errorKey = AuthErrorKeys.emptyFields);
      return;
    }
    if (password != _confirmPasswordController.text) {
      setState(() => _errorKey = AuthErrorKeys.passwordMismatch);
      return;
    }

    setState(() {
      _busy = true;
      _errorKey = null;
      _nameSaveFailed = false;
    });

    await ref.read(authControllerProvider.notifier).register(
          email: email,
          password: password,
          displayName: displayName.isEmpty ? null : displayName,
        );

    if (!mounted) return;
    final auth = ref.read(authControllerProvider);
    if (auth.errorKey == 'register_name_save_failed') {
      setState(() {
        _busy = false;
        _nameSaveFailed = true;
        _pendingDisplayName = displayName;
        _pendingInstallGeneration =
            ref.read(authControllerProvider.notifier).sessionInstallGeneration;
      });
      return;
    }
    if (auth.errorKey != null) {
      setState(() {
        _busy = false;
        _errorKey = auth.errorKey;
      });
      return;
    }
    setState(() => _busy = false);
  }

  Future<void> _retryNameSave() async {
    final name = (_pendingDisplayName ?? _displayNameController.text).trim();
    if (name.isEmpty) return;
    setState(() => _nameSaveBusy = true);
    final gen = _pendingInstallGeneration;
    final err = await ref
        .read(authControllerProvider.notifier)
        .applyRegistrationDisplayName(name, installGeneration: gen);
    if (!mounted) return;
    if (err == null) {
      setState(() {
        _nameSaveBusy = false;
        _nameSaveFailed = false;
        _pendingDisplayName = null;
        _pendingInstallGeneration = null;
      });
    } else {
      // If the session was replaced, clear the stale draft/failure state.
      if (err == 'actor_changed') {
        setState(() {
          _nameSaveBusy = false;
          _nameSaveFailed = false;
          _pendingDisplayName = null;
          _pendingInstallGeneration = null;
          _displayNameController.clear();
        });
      } else {
        setState(() => _nameSaveBusy = false);
      }
    }
  }

  void _backToLogin() {
    Navigator.of(context).maybePop();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final voice = VoiceColors.of(context);
    final auth = ref.watch(authControllerProvider);
    final isWide = MediaQuery.of(context).size.width >= VoiceLayout.narrowBreakpoint;

    return Scaffold(
      key: RegisterScreen.screenKey,
      backgroundColor: voice.canvas,
      body: SafeArea(
        child: SingleChildScrollView(
          child: Semantics(
            label: 'Create account',
            container: true,
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 520),
                child: Padding(
                  padding: EdgeInsets.symmetric(
                    horizontal: isWide ? 24 : 16,
                    vertical: isWide ? 24 : 32,
                  ),
                  child: Material(
                    color: voice.surface,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(6),
                      side: BorderSide(color: voice.borderDefault),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Form(
                        key: _formKey,
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              l10n.registerTitle,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.headlineSmall,
                            ),
                            const SizedBox(height: 8),
                            Text(
                              l10n.registerLead,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                            const SizedBox(height: 16),
                            // Account type tabs.
                            Semantics(
                              label: l10n.registerAccountTypeLabel,
                              container: true,
                              child: Row(
                                children: [
                                  Expanded(
                                    child: Semantics(
                                      button: true,
                                      selected: true,
                                      label: l10n.registerAccountTypePersonal,
                                      child: InkWell(
                                        key: RegisterScreen.personalTabKey,
                                        onTap: null,
                                        child: Container(
                                          padding: const EdgeInsets.symmetric(
                                            vertical: 10,
                                          ),
                                          decoration: BoxDecoration(
                                            border: Border(
                                              bottom: BorderSide(
                                                color: voice.profileAccent,
                                                width: 2,
                                              ),
                                            ),
                                          ),
                                          child: Text(
                                            l10n.registerAccountTypePersonal,
                                            textAlign: TextAlign.center,
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodyMedium
                                                ?.copyWith(fontWeight: FontWeight.w600),
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                                  Expanded(
                                    child: Semantics(
                                      button: true,
                                      selected: false,
                                      label: l10n.registerAccountTypeOrganization,
                                      child: InkWell(
                                        key: RegisterScreen.organizationTabKey,
                                        onTap: null,
                                        child: Container(
                                          padding: const EdgeInsets.symmetric(
                                            vertical: 10,
                                          ),
                                          child: Text(
                                            l10n.registerAccountTypeOrganization,
                                            textAlign: TextAlign.center,
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodyMedium
                                                ?.copyWith(color: voice.textSecondary),
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(height: 8),
                            Container(
                              padding: const EdgeInsets.all(8),
                              decoration: BoxDecoration(
                                color: voice.surface,
                                border: Border.all(color: voice.borderDefault),
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                l10n.registerOrganizationUnavailableNotice,
                                style: Theme.of(context).textTheme.bodySmall,
                              ),
                            ),
                            const SizedBox(height: 12),
                            // Two-column grid on wide screens.
                            if (isWide)
                              Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Expanded(
                                    child: Padding(
                                      padding: const EdgeInsets.only(right: 6),
                                      child: _buildDisplayNameField(l10n),
                                    ),
                                  ),
                                  Expanded(
                                    child: Padding(
                                      padding: const EdgeInsets.only(left: 6),
                                      child: _buildTagField(l10n),
                                    ),
                                  ),
                                ],
                              )
                            else ...[
                              _buildDisplayNameField(l10n),
                              const SizedBox(height: 8),
                              _buildTagField(l10n),
                            ],
                            const SizedBox(height: 8),
                            Semantics(
                              label: 'Email address',
                              textField: true,
                              child: TextFormField(
                                key: RegisterScreen.emailFieldKey,
                                controller: _emailController,
                                keyboardType: TextInputType.emailAddress,
                                autofillHints: const [AutofillHints.email],
                                decoration: InputDecoration(
                                  labelText: l10n.registerEmailLabel,
                                ),
                                validator: (v) => _emailValidator(v, l10n),
                              ),
                            ),
                            const SizedBox(height: 8),
                            Semantics(
                              label: 'Password',
                              textField: true,
                              child: TextFormField(
                                key: RegisterScreen.passwordFieldKey,
                                controller: _passwordController,
                                obscureText: true,
                                autofillHints: const [AutofillHints.newPassword],
                                decoration: InputDecoration(
                                  labelText: l10n.authPasswordLabel,
                                  helperText: l10n.authPasswordHelper,
                                ),
                                validator: (v) => _passwordValidator(v, l10n),
                              ),
                            ),
                            const SizedBox(height: 8),
                            Semantics(
                              label: 'Confirm password',
                              textField: true,
                              child: TextFormField(
                                key: RegisterScreen.confirmPasswordFieldKey,
                                controller: _confirmPasswordController,
                                obscureText: true,
                                autofillHints: const [AutofillHints.newPassword],
                                decoration: InputDecoration(
                                  labelText: l10n.registerConfirmPasswordLabel,
                                ),
                                validator: (v) =>
                                    _confirmPasswordValidator(v, l10n),
                              ),
                            ),
                            // Tag hint row.
                            const SizedBox(height: 8),
                            Row(
                              children: [
                                Expanded(
                                  child: Text(
                                    l10n.registerTagHintLabel,
                                    style: Theme.of(context).textTheme.bodySmall,
                                  ),
                                ),
                                Flexible(
                                  child: Text(
                                    l10n.registerTagUnavailableHint,
                                    textAlign: TextAlign.end,
                                    style: Theme.of(context)
                                        .textTheme
                                        .bodySmall
                                        ?.copyWith(color: voice.textSecondary),
                                  ),
                                ),
                              ],
                            ),
                            if (_errorKey != null) ...[
                              const SizedBox(height: 12),
                              Text(
                                authFormErrorMessage(l10n, _errorKey!),
                                key: const Key('register_error'),
                                style: TextStyle(
                                  color: Theme.of(context).colorScheme.error,
                                ),
                              ),
                            ],
                            if (_nameSaveFailed) ...[
                              const SizedBox(height: 12),
                              Text(
                                l10n.registerNameSaveFailed,
                                key: const Key('register_name_save_error'),
                                style: TextStyle(
                                  color: Theme.of(context).colorScheme.error,
                                ),
                              ),
                              const SizedBox(height: 8),
                              VoiceSecondaryButton(
                                key: RegisterScreen.retryNameSaveButtonKey,
                                onPressed: _nameSaveBusy ? null : _retryNameSave,
                                child: Text(l10n.registerNameSaveRetry),
                              ),
                            ],
                            const SizedBox(height: 24),
                            VoicePrimaryButton(
                              key: RegisterScreen.submitButtonKey,
                              onPressed: _busy ? null : _submit,
                              isLoading: _busy || auth.isSubmitting,
                              child: Text(l10n.registerSubmit),
                            ),
                            const SizedBox(height: 8),
                            VoiceSecondaryButton(
                              key: RegisterScreen.backToLoginButtonKey,
                              onPressed: _busy ? null : _backToLogin,
                              child: Text(l10n.registerBackToLogin),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildDisplayNameField(AppLocalizations l10n) {
    return Semantics(
      label: 'Display name',
      textField: true,
      child: TextFormField(
        key: RegisterScreen.displayNameFieldKey,
        controller: _displayNameController,
        autofillHints: const [AutofillHints.name],
        decoration: InputDecoration(
          labelText: l10n.registerDisplayNameLabel,
        ),
        validator: (v) => _validateRequired(v, l10n),
      ),
    );
  }

  Widget _buildTagField(AppLocalizations l10n) {
    return Semantics(
      label: 'Profile tag',
      textField: true,
      child: TextFormField(
        key: RegisterScreen.tagFieldKey,
        controller: _tagController,
        enabled: false,
        decoration: InputDecoration(
          labelText: l10n.registerTagLabel,
          helperText: l10n.registerTagUnavailableHint,
        ),
      ),
    );
  }
}
