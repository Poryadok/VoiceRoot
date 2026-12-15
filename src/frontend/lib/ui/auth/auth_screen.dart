import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../l10n/app_localizations.dart';
import '../../state/auth_providers.dart';
import '../../theme/voice_colors.dart';
import '../../theme/voice_layout.dart';
import '../core/voice_primary_button.dart';
import '../core/voice_secondary_button.dart';
import 'auth_errors.dart';
import 'password_reset_screen.dart';
import 'register_screen.dart';

/// Register / login form; persists tokens and active [profile_id] via [AuthController].
class AuthScreen extends ConsumerStatefulWidget {
  const AuthScreen({super.key});

  static const Key screenKey = Key('auth_screen');
  static const Key emailFieldKey = Key('auth_email');
  static const Key passwordFieldKey = Key('auth_password');
  static const Key loginButtonKey = Key('auth_login');
  static const Key registerButtonKey = Key('auth_register');
  static const Key continueGuestButtonKey = Key('auth_continue_guest');
  static const Key forgotPasswordButtonKey = Key('auth_forgot_password');
  static const Key verificationCodeFieldKey = Key('auth_verification_code');
  static const Key verificationButtonKey = Key('auth_verify_email');
  static const Key verificationResendButtonKey = Key('auth_resend_email');
  static const Key promotionRetryButtonKey = Key('auth_retry_promotion');
  static const Key pendingLogoutButtonKey = Key('auth_pending_logout');

  static const int minPasswordLength = 8;

  @override
  ConsumerState<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends ConsumerState<AuthScreen> {
  final _formKey = GlobalKey<FormState>();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _totpController = TextEditingController();
  var _awaitingTotp = false;

  Future<void> _verifyEmail() async {
    final code = _totpController.text.trim();
    if (code.isEmpty) {
      ref
          .read(authControllerProvider.notifier)
          .setClientError(AuthErrorKeys.invalidOtp);
      return;
    }
    final error = await ref
        .read(authControllerProvider.notifier)
        .verifyEmailVerification(code);
    if (error != null && mounted) {
      ref.read(authControllerProvider.notifier).setClientError(error);
    }
  }

  Future<void> _resendEmail() async {
    final error = await ref
        .read(authControllerProvider.notifier)
        .resendEmailVerificationOtp();
    if (error != null && mounted) {
      ref.read(authControllerProvider.notifier).setClientError(error);
    }
  }

  Future<void> _retryPromotion() async {
    final error = await ref
        .read(authControllerProvider.notifier)
        .resumeEmailVerificationPromotion();
    if (error != null && mounted) {
      ref.read(authControllerProvider.notifier).setClientError(error);
    }
  }

  Future<void> _logout() async {
    await ref.read(authControllerProvider.notifier).logout();
  }

  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    _totpController.dispose();
    super.dispose();
  }

  Future<void> _submit(bool register) async {
    if (!(_formKey.currentState?.validate() ?? false)) {
      return;
    }
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    if (email.isEmpty || password.isEmpty) {
      ref
          .read(authControllerProvider.notifier)
          .setClientError(AuthErrorKeys.emptyFields);
      return;
    }
    final controller = ref.read(authControllerProvider.notifier);
    if (register) {
      await controller.register(email: email, password: password);
      return;
    }
    final totpCode = _awaitingTotp ? _totpController.text.trim() : null;
    await controller.login(
      email: email,
      password: password,
      totpCode: totpCode?.isEmpty == true ? null : totpCode,
    );
    if (!mounted) return;
    final errorKey = ref.read(authControllerProvider).errorKey;
    if (errorKey == AuthErrorKeys.totpRequired) {
      setState(() => _awaitingTotp = true);
    }
  }

  Future<void> _continueAsGuest() async {
    await ref.read(authControllerProvider.notifier).registerGuest();
  }

  void _openPasswordReset() {
    final email = _emailController.text.trim();
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) =>
            PasswordResetScreen(initialEmail: email.isEmpty ? null : email),
      ),
    );
  }

  String? _emailValidator(String? value, AppLocalizations l10n) {
    if (value == null || value.trim().isEmpty) {
      return l10n.authErrorEmptyFields;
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

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final auth = ref.watch(authControllerProvider);
    final voice = VoiceColors.of(context);
    final guestBusy = auth.isRestoring || auth.isSubmitting;

    return Scaffold(
      key: AuthScreen.screenKey,
      backgroundColor: voice.canvas,
      body: SafeArea(
        child: SingleChildScrollView(
          child: Semantics(
            label: 'Sign in to Voice',
            container: true,
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxWidth: VoiceLayout.authFormMaxWidth,
                ),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Material(
                    color: voice.surface,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(8),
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
                              l10n.appTitle,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.headlineSmall,
                            ),
                            const SizedBox(height: 8),
                            Text(
                              l10n.authTagline,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                            const SizedBox(height: 24),
                            if (auth.isEmailVerificationPending ||
                                auth.isEmailVerificationPromotionPending) ...[
                              Text(
                                l10n.guestConvertCodeLabel,
                                style: Theme.of(context).textTheme.titleMedium,
                              ),
                              const SizedBox(height: 16),
                              if (auth.isEmailVerificationPromotionPending) ...[
                                Text(l10n.guestConvertPromotionPending),
                                const SizedBox(height: 20),
                                VoicePrimaryButton(
                                  key: AuthScreen.promotionRetryButtonKey,
                                  onPressed: auth.isSubmitting
                                      ? null
                                      : _retryPromotion,
                                  isLoading: auth.isSubmitting,
                                  child: Text(l10n.guestConvertRefreshStatus),
                                ),
                              ] else ...[
                                TextFormField(
                                  key: AuthScreen.verificationCodeFieldKey,
                                  controller: _totpController,
                                  keyboardType: TextInputType.number,
                                  autofillHints: const [
                                    AutofillHints.oneTimeCode,
                                  ],
                                  decoration: InputDecoration(
                                    labelText: l10n.guestConvertCodeLabel,
                                  ),
                                  onFieldSubmitted: (_) => _verifyEmail(),
                                ),
                                const SizedBox(height: 20),
                                VoicePrimaryButton(
                                  key: AuthScreen.verificationButtonKey,
                                  onPressed: auth.isSubmitting
                                      ? null
                                      : _verifyEmail,
                                  isLoading: auth.isSubmitting,
                                  child: Text(l10n.guestConvertVerify),
                                ),
                                const SizedBox(height: 8),
                                TextButton(
                                  key: AuthScreen.verificationResendButtonKey,
                                  onPressed: auth.isSubmitting
                                      ? null
                                      : _resendEmail,
                                  child: Text(l10n.guestConvertResend),
                                ),
                              ],
                              const SizedBox(height: 8),
                              TextButton(
                                key: AuthScreen.pendingLogoutButtonKey,
                                onPressed: auth.isSubmitting ? null : _logout,
                                child: Text(l10n.authLogout),
                              ),
                            ] else ...[
                              Text(
                                l10n.authTitle,
                                style: Theme.of(context).textTheme.titleMedium,
                              ),
                              const SizedBox(height: 16),
                              Semantics(
                                label: 'Email address',
                                textField: true,
                                child: TextFormField(
                                  key: AuthScreen.emailFieldKey,
                                  controller: _emailController,
                                  keyboardType: TextInputType.emailAddress,
                                  autofillHints: const [AutofillHints.email],
                                  decoration: InputDecoration(
                                    labelText: l10n.authEmailLabel,
                                  ),
                                  validator: (v) => _emailValidator(v, l10n),
                                ),
                              ),
                            ],
                            if (!auth.isEmailVerificationPending &&
                                !auth.isEmailVerificationPromotionPending) ...[
                              const SizedBox(height: 12),
                              Semantics(
                                label: 'Password',
                                textField: true,
                                child: TextFormField(
                                  key: AuthScreen.passwordFieldKey,
                                  controller: _passwordController,
                                  obscureText: true,
                                  autofillHints: const [AutofillHints.password],
                                  enabled: !_awaitingTotp,
                                  decoration: InputDecoration(
                                    labelText: l10n.authPasswordLabel,
                                    helperText: l10n.authPasswordHelper,
                                  ),
                                  validator: (v) => _passwordValidator(v, l10n),
                                  onFieldSubmitted: (_) => _submit(false),
                                ),
                              ),
                              Align(
                                alignment: Alignment.centerRight,
                                child: TextButton(
                                  key: AuthScreen.forgotPasswordButtonKey,
                                  onPressed: guestBusy
                                      ? null
                                      : _openPasswordReset,
                                  child: Text(l10n.authForgotPassword),
                                ),
                              ),
                              if (_awaitingTotp) ...[
                                const SizedBox(height: 12),
                                Text(
                                  l10n.authTotpStepTitle,
                                  style: Theme.of(context).textTheme.titleSmall,
                                ),
                                const SizedBox(height: 8),
                                TextFormField(
                                  key: const Key('auth_totp'),
                                  controller: _totpController,
                                  keyboardType: TextInputType.number,
                                  autofillHints: const [
                                    AutofillHints.oneTimeCode,
                                  ],
                                  decoration: InputDecoration(
                                    labelText: l10n.authTotpLabel,
                                    helperText: l10n.authTotpHelper,
                                  ),
                                  onFieldSubmitted: (_) => _submit(false),
                                ),
                              ],
                              if (auth.errorKey != null &&
                                  auth.errorKey !=
                                      AuthErrorKeys.totpRequired) ...[
                                const SizedBox(height: 12),
                                Text(
                                  authFormErrorMessage(l10n, auth.errorKey!),
                                  key: const Key('auth_error'),
                                  style: TextStyle(
                                    color: Theme.of(context).colorScheme.error,
                                  ),
                                ),
                              ],
                              const SizedBox(height: 24),
                              Semantics(
                                button: true,
                                label: 'Log in',
                                child: VoicePrimaryButton(
                                  key: AuthScreen.loginButtonKey,
                                  onPressed: auth.isSubmitting
                                      ? null
                                      : () => _submit(false),
                                  isLoading: auth.isSubmitting,
                                  child: Text(l10n.authLogin),
                                ),
                              ),
                              const SizedBox(height: 8),
                              Semantics(
                                button: true,
                                label: 'Create account',
                                child: VoiceSecondaryButton(
                                  key: AuthScreen.registerButtonKey,
                                  onPressed: guestBusy
                                      ? null
                                      : () => Navigator.of(context).push(
                                            MaterialPageRoute<void>(
                                              builder: (_) =>
                                                  const RegisterScreen(),
                                            ),
                                          ),
                                  child: Text(l10n.authRegister),
                                ),
                              ),
                              const SizedBox(height: 8),
                              Semantics(
                                button: true,
                                label: 'Continue as guest',
                                child: TextButton(
                                  key: AuthScreen.continueGuestButtonKey,
                                  onPressed: guestBusy
                                      ? null
                                      : _continueAsGuest,
                                  child: guestBusy
                                      ? const SizedBox(
                                          width: 20,
                                          height: 20,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                          ),
                                        )
                                      : Text(l10n.authContinueGuest),
                                ),
                              ),
                            ],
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
}
