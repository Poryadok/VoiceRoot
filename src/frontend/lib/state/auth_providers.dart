import 'dart:async';
import 'dart:math';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../backend/auth_client.dart';
import '../backend/auth_session.dart';
import '../backend/auth_session_storage.dart';
import '../backend/discover_hint_storage.dart';
import '../backend/guest_credentials_storage.dart';
import '../backend/users_client.dart';
import '../backend/jwt_claims.dart';
import '../backend/gateway_http.dart';
import '../ui/auth/auth_errors.dart';
import '../routing/deep_link_controller.dart';
import 'gateway_providers.dart';
import 'version_policy_providers.dart';

final discoverHintStorageProvider = Provider<DiscoverHintStorage>((ref) {
  throw UnimplementedError(
    'Override discoverHintStorageProvider in ProviderScope',
  );
});

class AuthState {
  const AuthState({
    this.session,
    this.isRestoring = false,
    this.isSubmitting = false,
    this.errorKey,
    this.pendingDiscoverHint = false,
    this.isGuest = false,
    this.needsGuestNickname = false,
    this.pendingGuestConversionEmail,
    this.isGuestConversionPromotionPending = false,
    this.emailVerificationRecoveryState,
  });

  final AuthSession? session;
  final bool isRestoring;
  final bool isSubmitting;

  /// API or client [AuthErrorKeys] value for localized UI message.
  final String? errorKey;

  /// True after login/register; cleared after discover snackbar is shown.
  final bool pendingDiscoverHint;

  /// Guest account created via auto-register (no email).
  final bool isGuest;

  /// Guest must set a nickname before entering the main shell.
  final bool needsGuestNickname;

  /// Email awaiting verification after a guest conversion submission.
  final String? pendingGuestConversionEmail;

  final bool isGuestConversionPromotionPending;

  /// Authoritative state recovered from the restricted session. This stays
  /// separate from a guest conversion, whose local email is only a UI label.
  final EmailVerificationRecoveryState? emailVerificationRecoveryState;

  bool get isEmailVerificationPending =>
      emailVerificationRecoveryState ==
      EmailVerificationRecoveryState.emailPending;

  bool get isEmailVerificationPromotionPending =>
      emailVerificationRecoveryState ==
      EmailVerificationRecoveryState.promotionPending;

  bool get isAuthenticated => session != null;

  String? get activeProfileId => session?.activeProfileId;

  AuthState copyWith({
    AuthSession? session,
    bool clearSession = false,
    bool? isRestoring,
    bool? isSubmitting,
    String? errorKey,
    bool clearError = false,
    bool? pendingDiscoverHint,
    bool clearDiscoverHint = false,
    bool? isGuest,
    bool clearGuest = false,
    bool? needsGuestNickname,
    bool clearGuestNickname = false,
    String? pendingGuestConversionEmail,
    bool clearPendingGuestConversionEmail = false,
    bool? isGuestConversionPromotionPending,
    EmailVerificationRecoveryState? emailVerificationRecoveryState,
    bool clearEmailVerificationRecoveryState = false,
  }) {
    return AuthState(
      session: clearSession ? null : (session ?? this.session),
      isRestoring: isRestoring ?? this.isRestoring,
      isSubmitting: isSubmitting ?? this.isSubmitting,
      errorKey: clearError ? null : (errorKey ?? this.errorKey),
      pendingDiscoverHint: clearDiscoverHint
          ? false
          : (pendingDiscoverHint ?? this.pendingDiscoverHint),
      isGuest: clearGuest ? false : (isGuest ?? this.isGuest),
      needsGuestNickname: clearGuestNickname
          ? false
          : (needsGuestNickname ?? this.needsGuestNickname),
      pendingGuestConversionEmail: clearPendingGuestConversionEmail
          ? null
          : (pendingGuestConversionEmail ?? this.pendingGuestConversionEmail),
      isGuestConversionPromotionPending:
          isGuestConversionPromotionPending ??
          this.isGuestConversionPromotionPending,
      emailVerificationRecoveryState: clearEmailVerificationRecoveryState
          ? null
          : (emailVerificationRecoveryState ??
                this.emailVerificationRecoveryState),
    );
  }
}

final authSessionStorageProvider = Provider<AuthSessionStorage>((ref) {
  throw UnimplementedError(
    'Override authSessionStorageProvider in ProviderScope',
  );
});

final guestCredentialsStorageProvider = Provider<GuestCredentialsStorage>((
  ref,
) {
  return InMemoryGuestCredentialsStorage();
});

class AuthController extends StateNotifier<AuthState> {
  AuthController({
    required VoiceAuthClient authClient,
    required AuthSessionStorage storage,
    required GuestCredentialsStorage guestCredentialsStorage,
    this.onAuthenticated,
    VoiceUsersClient? usersClient,
    Ref? ref,
  }) : _authClient = authClient,
       _storage = storage,
       _guestCredentialsStorage = guestCredentialsStorage,
       _usersClient = usersClient,
       _ref = ref,
       super(const AuthState()) {
    _scheduleProactiveRefresh();
  }

  final VoiceAuthClient _authClient;
  final AuthSessionStorage _storage;
  final GuestCredentialsStorage _guestCredentialsStorage;
  final VoiceUsersClient? _usersClient;
  final Ref? _ref;
  final Future<void> Function()? onAuthenticated;

  VoiceUsersClient? get _resolvedUsersClient =>
      _usersClient ??
      (_ref == null
          ? null
          : VoiceUsersClient(gateway: _ref.read(gatewayHttpClientProvider)));
  Timer? _refreshTimer;
  final Map<GatewayRequestIdentity, Future<bool>> _refreshInFlight = {};
  final Map<String, Future<AuthSessionResult>> _sessionRefreshes = {};
  Future<String?>? _emailPromotionInFlight;
  var _profileSwitchGeneration = 0;
  var _sessionInstallGeneration = 0;
  AuthSession? _latestProfileSession;
  var _latestProfileSessionGeneration = 0;
  int? _terminatedProfileSessionGeneration;
  var _convertingGuest = false;
  static final _random = Random.secure();

  /// Changes for a new installed login/profile, but not for refresh rotation.
  int get sessionInstallGeneration => _sessionInstallGeneration;

  GatewayRequestIdentity? get gatewayRequestIdentity {
    if (_terminatedProfileSessionGeneration == _profileSwitchGeneration) {
      return null;
    }
    final session = state.session;
    if (session == null) return null;
    return GatewayRequestIdentity(
      generation: _profileSwitchGeneration,
      accountId: session.accountId,
      profileId: session.activeProfileId,
    );
  }

  bool _isDefinitiveAuthRejection(AuthSessionFailure failure) {
    final code = failure.errorCode?.trim();
    final status = failure.statusCode;
    if (status == 401 || status == 403) return true;
    const definitiveCodes = {
      'invalid_token',
      'token_revoked',
      'token_expired',
      'invalid_credentials',
      'unauthenticated',
    };
    if (code != null && definitiveCodes.contains(code)) return true;
    if (code == 'network_error' || code == 'auth_unavailable') return false;
    if (status != null && status >= 500) return false;
    return false;
  }

  Future<void> _finishRestoreWithSavedSession(
    AuthSession saved, {
    int? generation,
    AuthSession? expectedCurrent,
    bool resetGuestMetadata = false,
  }) async {
    final isGuest = await _resolveIsGuest(saved);
    final needsGuestNickname =
        isGuest &&
        !await _guestCredentialsStorage.isNicknameCompleted(saved.accountId);
    final pendingGuestConversionEmail = isGuest
        ? await _guestCredentialsStorage.readPendingConversionEmail()
        : null;
    final isGuestConversionPromotionPending =
        isGuest &&
        await _guestCredentialsStorage.isGuestConversionPromotionPending();
    if ((generation != null && generation != _profileSwitchGeneration) ||
        (expectedCurrent != null &&
            state.session?.refreshToken != expectedCurrent.refreshToken)) {
      return;
    }
    _sessionInstallGeneration++;
    state = state.copyWith(
      session: saved,
      isRestoring: false,
      clearError: true,
      clearDiscoverHint: true,
      isGuest: isGuest,
      needsGuestNickname: needsGuestNickname,
      pendingGuestConversionEmail: pendingGuestConversionEmail,
      isGuestConversionPromotionPending: isGuestConversionPromotionPending,
      clearGuestNickname: resetGuestMetadata && !needsGuestNickname,
      clearPendingGuestConversionEmail: resetGuestMetadata && !isGuest,
      clearEmailVerificationRecoveryState: resetGuestMetadata,
    );
    _scheduleProactiveRefresh();
    if (!needsGuestNickname) {
      await _notifyAuthenticated();
    }
  }

  Future<void> restore() async {
    final generation = _profileSwitchGeneration;
    final sessionBeforeRead = state.session;
    final saved = await _storage.read();
    if (generation != _profileSwitchGeneration ||
        !identical(state.session, sessionBeforeRead)) {
      return;
    }
    if (saved == null) {
      state = state.copyWith(isRestoring: false, clearError: true);
      return;
    }
    state = state.copyWith(session: saved, isRestoring: true, clearError: true);
    final refreshed = await _refreshSession(saved.refreshToken);
    switch (refreshed) {
      case AuthSessionOk(:final session):
        if (generation != _profileSwitchGeneration ||
            state.session?.refreshToken != saved.refreshToken) {
          return;
        }
        await _commitProfileSession(
          session: session,
          generation: generation,
          newSessionInstallation: true,
          nextState: (currentState) => currentState.copyWith(session: session),
        );
        if (generation != _profileSwitchGeneration ||
            state.session?.refreshToken != session.refreshToken) {
          return;
        }
        final isGuest = await _resolveIsGuest(session);
        final verificationRequired =
            isGuest && session.emailVerificationRequired != false;
        final verification = verificationRequired
            ? await _authClient.getEmailVerificationStatus(session: session)
            : null;
        if (verificationRequired && verification is AuthApiFailure) {
          if (_isDefinitiveAuthRejection(
            AuthSessionFailure(
              message: verification.message,
              errorCode: verification.errorCode,
              statusCode: verification.statusCode,
            ),
          )) {
            if (generation != _profileSwitchGeneration ||
                state.session?.refreshToken != session.refreshToken) {
              return;
            }
            await _storage.clear();
            state = state.copyWith(
              clearSession: true,
              isRestoring: false,
              clearError: true,
              clearGuest: true,
              clearGuestNickname: true,
              clearEmailVerificationRecoveryState: true,
            );
            return;
          }
          state = state.copyWith(
            session: session,
            isRestoring: false,
            isGuest: true,
            emailVerificationRecoveryState:
                EmailVerificationRecoveryState.promotionPending,
            errorKey:
                resolveAuthErrorKey(
                  errorCode: verification.errorCode,
                  statusCode: verification.statusCode,
                  message: verification.message,
                ) ??
                verification.message,
          );
          return;
        }
        var recoveryState =
            verification is AuthApiOk<EmailVerificationRecoveryState>
            ? verification.data
            : null;
        var promotionPending =
            verification is AuthApiOk<EmailVerificationRecoveryState> &&
            verification.data ==
                EmailVerificationRecoveryState.promotionPending;
        if (recoveryState == EmailVerificationRecoveryState.regular) {
          final replacement = await _refreshSession(session.refreshToken);
          if (generation != _profileSwitchGeneration ||
              state.session?.refreshToken != session.refreshToken) {
            return;
          }
          if (replacement case AuthSessionOk(
            :final session,
          ) when _isRegularSession(session)) {
            await _commitProfileSession(
              session: session,
              generation: generation,
              newSessionInstallation: true,
              nextState: (currentState) => currentState.copyWith(
                session: session,
                isRestoring: false,
                clearError: true,
                clearDiscoverHint: true,
                clearGuest: true,
                clearGuestNickname: true,
                clearPendingGuestConversionEmail: true,
                isGuestConversionPromotionPending: false,
                clearEmailVerificationRecoveryState: true,
              ),
            );
            if (generation != _profileSwitchGeneration ||
                state.session?.refreshToken != session.refreshToken) {
              return;
            }
            await _notifyAuthenticated();
            return;
          }
          recoveryState = EmailVerificationRecoveryState.promotionPending;
          promotionPending = true;
        }
        final needsGuestNickname =
            isGuest &&
            recoveryState == null &&
            !await _guestCredentialsStorage.isNicknameCompleted(
              session.accountId,
            );
        final pendingGuestConversionEmail = isGuest
            ? await _guestCredentialsStorage.readPendingConversionEmail()
            : null;
        final isGuestConversionPromotionPending =
            isGuest &&
            (promotionPending ||
                await _guestCredentialsStorage
                    .isGuestConversionPromotionPending());
        if (generation != _profileSwitchGeneration ||
            state.session?.refreshToken != session.refreshToken) {
          return;
        }
        state = state.copyWith(
          session: session,
          isRestoring: false,
          clearError: true,
          clearDiscoverHint: true,
          isGuest: isGuest,
          needsGuestNickname: needsGuestNickname,
          pendingGuestConversionEmail: pendingGuestConversionEmail,
          isGuestConversionPromotionPending: isGuestConversionPromotionPending,
          emailVerificationRecoveryState: recoveryState,
        );
        if (!needsGuestNickname &&
            recoveryState != EmailVerificationRecoveryState.emailPending &&
            recoveryState != EmailVerificationRecoveryState.promotionPending) {
          await _notifyAuthenticated();
        }
      case AuthSessionFailure(
        :final message,
        :final errorCode,
        :final statusCode,
      ):
        if (_isDefinitiveAuthRejection(
          AuthSessionFailure(
            message: message,
            errorCode: errorCode,
            statusCode: statusCode,
          ),
        )) {
          if (await _adoptNewerPersistedSession(saved, generation)) return;
          if (generation != _profileSwitchGeneration ||
              state.session?.refreshToken != saved.refreshToken) {
            return;
          }
          await _storage.clear();
          state = state.copyWith(
            clearSession: true,
            isRestoring: false,
            clearError: true,
            clearGuest: true,
          );
        } else {
          await _finishRestoreWithSavedSession(
            saved,
            generation: generation,
            expectedCurrent: saved,
          );
        }
    }
  }

  Future<void> register({
    required String email,
    required String password,
    String? displayName,
  }) =>
      _authenticate(
        () => _authClient.register(email: email, password: password),
        recoverEmailVerification: true,
        postRegisterDisplayName: displayName,
      );

  /// Applies [displayName] to the current registration session through
  /// `PATCH /api/v1/users/me`, guarded by [installGeneration].
  /// Returns `null` on success, or an error key/message otherwise.
  Future<String?> applyRegistrationDisplayName(
    String displayName, {
    int? installGeneration,
  }) async {
    final session = state.session;
    if (session == null) return 'not_authenticated';
    final fence = installGeneration ?? _sessionInstallGeneration;
    final accountId = session.accountId;
    final profileId = session.activeProfileId;
    final refreshToken = session.refreshToken;
    final usersClient = _resolvedUsersClient;
    if (usersClient == null) return null;
    if (fence != _sessionInstallGeneration || state.session != session) {
      return 'actor_changed';
    }
    final result = await usersClient.updateProfile(
      authorization: session.authorizationHeader,
      displayName: displayName,
    );
    if (fence != _sessionInstallGeneration ||
        state.session != session ||
        state.session?.accountId != accountId ||
        state.session?.activeProfileId != profileId ||
        state.session?.refreshToken != refreshToken) {
      return 'actor_changed';
    }
    return switch (result) {
      UsersApiOk() => null,
      UsersApiFailure(:final message) => message,
    };
  }

  Future<String?> saveRegistrationDisplayName(
    String displayName, {
    int? installGeneration,
  }) => applyRegistrationDisplayName(
    displayName,
    installGeneration: installGeneration,
  );

  Future<String?> updateRegistrationDisplayName(
    String displayName, {
    int? installGeneration,
  }) => applyRegistrationDisplayName(
    displayName,
    installGeneration: installGeneration,
  );

  Future<void> registerGuest() async {
    if (state.session != null) return;
    final password = _generateGuestPassword();
    await _guestCredentialsStorage.writePassword(password);
    state = state.copyWith(isRestoring: true, clearError: true);
    final result = await _authClient.registerGuest(password: password);
    switch (result) {
      case AuthSessionOk(:final session):
        await _persist(session);
        state = state.copyWith(
          session: session,
          isRestoring: false,
          clearError: true,
          isGuest: await _resolveIsGuest(session),
          needsGuestNickname: true,
          clearEmailVerificationRecoveryState: true,
        );
      case AuthSessionFailure(
        :final message,
        :final errorCode,
        :final statusCode,
      ):
        state = state.copyWith(
          isRestoring: false,
          errorKey:
              resolveAuthErrorKey(
                errorCode: errorCode,
                statusCode: statusCode,
                message: message,
              ) ??
              message,
        );
    }
  }

  void requireGuestNickname() {
    if (!state.isGuest || state.session == null) return;
    state = state.copyWith(needsGuestNickname: true);
  }

  Future<void> completeGuestNickname() async {
    final accountId = state.session?.accountId;
    if (accountId == null) return;
    await _guestCredentialsStorage.markNicknameCompleted(accountId);
    state = state.copyWith(clearGuestNickname: true);
    await _notifyAuthenticated();
  }

  Future<String?> convertGuest({
    required String email,
    required String password,
  }) async {
    final current = state.session;
    if (current == null) return 'not_authenticated';
    final generation = _profileSwitchGeneration;
    final installGeneration = _sessionInstallGeneration;
    _convertingGuest = true;
    final result = await _authClient.convertGuest(
      session: current,
      email: email,
      password: password,
    );
    if (!_isCurrentSessionInstall(current, generation, installGeneration)) {
      _convertingGuest = false;
      return 'not_authenticated';
    }
    switch (result) {
      case AuthSessionOk(:final session):
        if (session.accessToken.isEmpty || session.refreshToken.isEmpty) {
          _convertingGuest = false;
          return AuthErrorKeys.validationFailed;
        }
        await _guestCredentialsStorage.writePendingConversionEmail(email);
        if (!_isCurrentSessionInstall(current, generation, installGeneration)) {
          _convertingGuest = false;
          return 'not_authenticated';
        }
        await _guestCredentialsStorage.setGuestConversionPromotionPending(
          false,
        );
        if (!_isCurrentSessionInstall(current, generation, installGeneration)) {
          _convertingGuest = false;
          return 'not_authenticated';
        }
        await _commitProfileSession(
          session: session,
          generation: generation,
          newSessionInstallation: true,
          nextState: (currentState) => currentState.copyWith(
            session: session,
            isGuest: true,
            pendingGuestConversionEmail: email,
            isGuestConversionPromotionPending: false,
            clearError: true,
          ),
        );
        final convertedInstallGeneration = _sessionInstallGeneration;
        if (!_isCurrentSessionInstall(
          session,
          generation,
          convertedInstallGeneration,
        )) {
          _convertingGuest = false;
          return 'not_authenticated';
        }
        // Conversion creates a pending email identity but does not send OTP.
        // Keep the returned restricted session so a failed send can be retried
        // without converting the account again.
        final sendError = await _sendEmailVerificationOtp(session);
        if (!_isCurrentSessionInstall(
          session,
          generation,
          convertedInstallGeneration,
        )) {
          _convertingGuest = false;
          return 'not_authenticated';
        }
        _convertingGuest = false;
        return sendError;
      case AuthSessionFailure(
        :final message,
        :final errorCode,
        :final statusCode,
      ):
        _convertingGuest = false;
        return resolveAuthErrorKey(
              errorCode: errorCode,
              statusCode: statusCode,
              message: message,
            ) ??
            message;
    }
  }

  Future<String?> resendGuestConversionEmailOtp() async {
    final current = state.session;
    if (current == null || state.pendingGuestConversionEmail == null) {
      return 'not_authenticated';
    }
    final result = await _authClient.sendGuestConversionEmailOtp(
      session: current,
    );
    return switch (result) {
      AuthApiOk<void>() => null,
      AuthApiFailure(:final message, :final errorCode, :final statusCode) =>
        resolveAuthErrorKey(
              errorCode: errorCode,
              statusCode: statusCode,
              message: message,
            ) ??
            message,
    };
  }

  Future<String?> verifyGuestConversionEmail(String code) async {
    final current = state.session;
    if (current == null || state.pendingGuestConversionEmail == null) {
      return 'not_authenticated';
    }
    _convertingGuest = true;
    final credentials = await _guestCredentialsStorage.snapshot();
    final verified = await _authClient.verifyGuestConversionEmailOtp(
      session: current,
      code: code,
    );
    if (verified case GuestConversionOtpFailure(
      :final message,
      :final errorCode,
      :final statusCode,
    )) {
      _convertingGuest = false;
      return resolveAuthErrorKey(
            errorCode: errorCode,
            statusCode: statusCode,
            message: message,
          ) ??
          message;
    }
    if (verified case GuestConversionOtpSession(
      :final session,
    ) when _isRegularSession(session)) {
      final completed = await _finishGuestConversion(
        session: session,
        expected: current,
        generation: _profileSwitchGeneration,
        credentials: credentials,
      );
      if (!completed) {
        _convertingGuest = false;
        return 'not_authenticated';
      }
      _convertingGuest = false;
      await _notifyAuthenticated();
      return null;
    }
    if (verified is GuestConversionOtpAccepted &&
        !await _markGuestConversionPromotionPending(
          current,
          _profileSwitchGeneration,
        )) {
      _convertingGuest = false;
      return 'not_authenticated';
    }
    return _refreshGuestConversionUntilRegular(
      current,
      _profileSwitchGeneration,
    );
  }

  /// Rechecks promotion after an accepted OTP without replaying that OTP.
  Future<String?> resumeGuestConversionPromotion() async {
    final current = state.session;
    if (current == null || !state.isGuestConversionPromotionPending) {
      return 'not_authenticated';
    }
    _convertingGuest = true;
    return _refreshGuestConversionUntilRegular(
      current,
      _profileSwitchGeneration,
    );
  }

  Future<String?> _refreshGuestConversionUntilRegular(
    AuthSession initialSession,
    int generation,
  ) async {
    var current = initialSession;
    for (var attempt = 0; attempt < 4; attempt++) {
      final credentials = await _guestCredentialsStorage.snapshot();
      final refreshed = await _refreshSession(current.refreshToken);
      if (!_isGuestConversionCurrent(current, generation)) {
        _convertingGuest = false;
        return 'not_authenticated';
      }
      switch (refreshed) {
        case AuthSessionOk(:final session) when _isRegularSession(session):
          final completed = await _finishGuestConversion(
            session: session,
            expected: current,
            generation: generation,
            credentials: credentials,
          );
          if (!completed) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          _convertingGuest = false;
          await _notifyAuthenticated();
          return null;
        case AuthSessionOk(:final session):
          final previous = current;
          if (!_isGuestConversionCurrent(previous, generation)) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          await _guestCredentialsStorage.setGuestConversionPromotionPending(
            true,
          );
          if (!_isGuestConversionCurrent(previous, generation)) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          current = session;
          await _commitProfileSession(
            session: current,
            generation: generation,
            newSessionInstallation: true,
            nextState: (currentState) => currentState.copyWith(
              session: current,
              isGuest: true,
              isGuestConversionPromotionPending: true,
              clearError: true,
            ),
          );
          if (generation != _profileSwitchGeneration) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          if (attempt < 3) {
            await Future<void>.delayed(
              Duration(milliseconds: 150 * (attempt + 1)),
            );
            if (!_isGuestConversionCurrent(current, generation)) {
              _convertingGuest = false;
              return 'not_authenticated';
            }
          }
        case AuthSessionFailure(
          :final message,
          :final errorCode,
          :final statusCode,
        ):
          _convertingGuest = false;
          return resolveAuthErrorKey(
                errorCode: errorCode,
                statusCode: statusCode,
                message: message,
              ) ??
              message;
      }
    }
    _convertingGuest = false;
    return 'guest_conversion_pending';
  }

  Future<bool> _finishGuestConversion({
    required AuthSession session,
    required AuthSession expected,
    required int generation,
    required GuestCredentialsSnapshot credentials,
  }) async {
    if (!_isGuestConversionCurrent(expected, generation)) return false;
    if (!await _guestCredentialsStorage.clearIfUnchanged(credentials)) {
      return false;
    }
    if (!_isGuestConversionCurrent(expected, generation)) return false;
    await _commitProfileSession(
      session: session,
      generation: generation,
      newSessionInstallation: true,
      nextState: (currentState) => currentState.copyWith(
        session: session,
        clearGuest: true,
        clearGuestNickname: true,
        clearPendingGuestConversionEmail: true,
        isGuestConversionPromotionPending: false,
        clearError: true,
      ),
    );
    return generation == _profileSwitchGeneration &&
        state.session?.refreshToken == session.refreshToken &&
        !state.isGuest;
  }

  Future<bool> _markGuestConversionPromotionPending(
    AuthSession expected,
    int generation,
  ) async {
    if (!_isGuestConversionCurrent(expected, generation)) return false;
    await _guestCredentialsStorage.setGuestConversionPromotionPending(true);
    if (!_isGuestConversionCurrent(expected, generation)) return false;
    state = state.copyWith(
      isGuest: true,
      isGuestConversionPromotionPending: true,
      clearError: true,
    );
    return true;
  }

  Future<String?> verifyEmailVerification(String code) async {
    final current = state.session;
    if (current == null || !state.isEmailVerificationPending) {
      return 'not_authenticated';
    }
    final generation = _profileSwitchGeneration;
    _convertingGuest = true;
    final verified = await _authClient.verifyGuestConversionEmailOtp(
      session: current,
      code: code,
    );
    if (verified case GuestConversionOtpFailure(
      :final message,
      :final errorCode,
      :final statusCode,
    )) {
      _convertingGuest = false;
      return resolveAuthErrorKey(
            errorCode: errorCode,
            statusCode: statusCode,
            message: message,
          ) ??
          message;
    }
    if (verified case GuestConversionOtpSession(
      :final session,
    ) when _isRegularSession(session)) {
      if (!await _finishEmailVerification(
        session: session,
        expected: current,
        generation: generation,
      )) {
        _convertingGuest = false;
        return 'not_authenticated';
      }
      _convertingGuest = false;
      return null;
    }
    if (!_isEmailVerificationCurrent(current, generation)) {
      _convertingGuest = false;
      return 'not_authenticated';
    }
    state = state.copyWith(
      emailVerificationRecoveryState:
          EmailVerificationRecoveryState.promotionPending,
      clearError: true,
    );
    _convertingGuest = false;
    return 'email_verification_promotion_pending';
  }

  Future<String?> resendEmailVerificationOtp() async {
    final current = state.session;
    if (current == null || !state.isEmailVerificationPending) {
      return 'not_authenticated';
    }
    return _sendEmailVerificationOtp(current);
  }

  Future<String?> _sendEmailVerificationOtp(AuthSession session) async {
    final result = await _authClient.sendGuestConversionEmailOtp(
      session: session,
    );
    return switch (result) {
      AuthApiOk<void>() => null,
      AuthApiFailure(:final message, :final errorCode, :final statusCode) =>
        resolveAuthErrorKey(
              errorCode: errorCode,
              statusCode: statusCode,
              message: message,
            ) ??
            message,
    };
  }

  /// Retries only the documented refresh-based recovery; it never replays OTP.
  Future<String?> resumeEmailVerificationPromotion() async {
    final inFlight = _emailPromotionInFlight;
    if (inFlight != null) return inFlight;
    if (!state.isEmailVerificationPromotionPending) {
      return 'not_authenticated';
    }
    state = state.copyWith(isSubmitting: true, clearError: true);
    final future = _resumeEmailVerificationPromotion();
    _emailPromotionInFlight = future;
    return future.whenComplete(() {
      if (identical(_emailPromotionInFlight, future)) {
        _emailPromotionInFlight = null;
        state = state.copyWith(isSubmitting: false);
      }
    });
  }

  Future<String?> _resumeEmailVerificationPromotion() async {
    final initial = state.session;
    if (initial == null || !state.isEmailVerificationPromotionPending) {
      return 'not_authenticated';
    }
    final generation = _profileSwitchGeneration;
    _convertingGuest = true;
    var current = initial;
    for (var attempt = 0; attempt < 4; attempt++) {
      final refreshed = await _refreshSession(current.refreshToken);
      if (!_isEmailVerificationCurrent(current, generation)) {
        _convertingGuest = false;
        return 'not_authenticated';
      }
      switch (refreshed) {
        case AuthSessionOk(:final session) when _isRegularSession(session):
          if (!await _finishEmailVerification(
            session: session,
            expected: current,
            generation: generation,
          )) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          _convertingGuest = false;
          return null;
        case AuthSessionOk(:final session):
          final previous = current;
          if (!_isEmailVerificationCurrent(previous, generation)) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          current = session;
          await _persist(session);
          if (generation != _profileSwitchGeneration) {
            final repair = state.session;
            if (repair == null) {
              await _storage.clear();
            } else {
              await _storage.write(repair);
            }
            _convertingGuest = false;
            return 'not_authenticated';
          }
          state = state.copyWith(
            session: session,
            isGuest: true,
            emailVerificationRecoveryState:
                EmailVerificationRecoveryState.promotionPending,
            clearError: true,
          );
          if (!_isEmailVerificationCurrent(current, generation)) {
            _convertingGuest = false;
            return 'not_authenticated';
          }
          if (attempt < 3) {
            await Future<void>.delayed(
              Duration(milliseconds: 150 * (attempt + 1)),
            );
          }
        case AuthSessionFailure(
          :final message,
          :final errorCode,
          :final statusCode,
        ):
          _convertingGuest = false;
          return resolveAuthErrorKey(
                errorCode: errorCode,
                statusCode: statusCode,
                message: message,
              ) ??
              message;
      }
    }
    _convertingGuest = false;
    return 'email_verification_promotion_pending';
  }

  Future<bool> _finishEmailVerification({
    required AuthSession session,
    required AuthSession expected,
    required int generation,
  }) async {
    if (!_isEmailVerificationCurrent(expected, generation)) return false;
    await _persist(session);
    if (generation != _profileSwitchGeneration) {
      final repair = state.session;
      if (repair == null) {
        await _storage.clear();
      } else {
        await _storage.write(repair);
      }
      return false;
    }
    state = state.copyWith(
      session: session,
      clearGuest: true,
      clearGuestNickname: true,
      clearPendingGuestConversionEmail: true,
      isGuestConversionPromotionPending: false,
      clearEmailVerificationRecoveryState: true,
      clearError: true,
    );
    await _notifyAuthenticated();
    return generation == _profileSwitchGeneration &&
        state.session?.refreshToken == session.refreshToken;
  }

  Future<void> login({
    required String email,
    required String password,
    String? totpCode,
  }) => _authenticate(
    () =>
        _authClient.login(email: email, password: password, totpCode: totpCode),
    recoverEmailVerification: true,
    sendPendingVerificationOtp: true,
  );

  Future<void> applySession(AuthSession session) async {
    _profileSwitchGeneration++;
    await _persist(session);
    state = state.copyWith(
      session: session,
      clearError: true,
      clearEmailVerificationRecoveryState: true,
    );
  }

  Future<String?> switchActiveProfile(String profileId) async {
    final current = state.session;
    if (current == null) return 'not_authenticated';
    if (_terminatedProfileSessionGeneration != null) {
      return 'not_authenticated';
    }
    if (current.activeProfileId == profileId) return null;
    final generation = ++_profileSwitchGeneration;
    _sessionInstallGeneration++;
    _terminatedProfileSessionGeneration = null;

    final result = await _authClient.switchActiveProfile(
      session: current,
      profileId: profileId,
    );
    switch (result) {
      case AuthSessionOk(:final session):
        await _commitProfileSession(
          session: session,
          generation: generation,
          nextState: (currentState) =>
              currentState.copyWith(session: session, clearError: true),
        );
        return null;
      case AuthSessionFailure(:final message):
        return message;
    }
  }

  void setClientError(String errorKey) {
    state = state.copyWith(errorKey: errorKey, isSubmitting: false);
  }

  Future<void> logout() async {
    final current = state.session;
    _terminateProfileSession();
    state = state.copyWith(isSubmitting: true, clearError: true);
    if (current != null) {
      await _authClient.logout(session: current);
    }
    await _storage.clear();
    await _guestCredentialsStorage.clear();
    state = state.copyWith(
      clearSession: true,
      isSubmitting: false,
      clearError: true,
      clearGuest: true,
      clearGuestNickname: true,
      clearEmailVerificationRecoveryState: true,
    );
  }

  /// Logs out only the exact session whose authenticated action just completed.
  /// A late response must never clear a replacement account/session.
  Future<bool> logoutIfCurrent(
    AuthSession expected, {
    bool serverAlreadyRevoked = false,
    int? sessionInstallGeneration,
  }) async {
    final installGeneration =
        sessionInstallGeneration ?? _sessionInstallGeneration;
    final current = state.session;
    if (current == null ||
        installGeneration != _sessionInstallGeneration ||
        (sessionInstallGeneration == null && current != expected) ||
        current.accountId != expected.accountId ||
        current.activeProfileId != expected.activeProfileId) {
      return false;
    }
    // Invalidate session-bound work as soon as this logout claims the current
    // install, before snapshot or network awaits can let a stale response win.
    final profileGeneration = ++_profileSwitchGeneration;
    bool isStillCurrent() =>
        _isCurrentSessionInstall(current, profileGeneration, installGeneration);

    final guestSnapshot = state.isGuest
        ? await _guestCredentialsStorage.snapshot()
        : null;
    if (!isStillCurrent()) return false;

    if (!serverAlreadyRevoked) {
      await _authClient.logout(session: expected);
      if (!isStillCurrent()) return false;
    }

    final storage = _storage;
    if (storage is! ConditionalAuthSessionStorage) return false;
    final conditionalStorage = storage as ConditionalAuthSessionStorage;
    final cleared = await conditionalStorage.clearIfUnchanged(current);
    if (!cleared) return false;
    if (!isStillCurrent()) return false;

    if (guestSnapshot != null &&
        !await _guestCredentialsStorage.clearIfUnchanged(guestSnapshot)) {
      return false;
    }
    if (!isStillCurrent()) return false;

    _terminateProfileSession();
    state = state.copyWith(
      clearSession: true,
      isSubmitting: false,
      clearError: true,
      clearGuest: true,
      clearGuestNickname: true,
      clearPendingGuestConversionEmail: true,
      isGuestConversionPromotionPending: false,
      clearEmailVerificationRecoveryState: true,
    );
    return true;
  }

  bool _isCurrentSessionInstall(
    AuthSession expected,
    int profileGeneration,
    int installGeneration,
  ) =>
      profileGeneration == _profileSwitchGeneration &&
      installGeneration == _sessionInstallGeneration &&
      state.session == expected;

  Future<void> _authenticate(
    Future<AuthSessionResult> Function() call, {
    bool recoverEmailVerification = false,
    bool sendPendingVerificationOtp = false,
    String? postRegisterDisplayName,
  }) async {
    _profileSwitchGeneration++;
    state = state.copyWith(isSubmitting: true, clearError: true);
    final result = await call();
    switch (result) {
      case AuthSessionOk(:final session):
        await _persist(session);
        final installGeneration = _sessionInstallGeneration;
        final accountId = session.accountId;
        final profileId = session.activeProfileId;
        final refreshToken = session.refreshToken;
        final displayNameToSave = postRegisterDisplayName?.trim();
        if (displayNameToSave != null && displayNameToSave.isNotEmpty) {
          final usersClient = _resolvedUsersClient;
          if (usersClient != null &&
              installGeneration == _sessionInstallGeneration &&
              state.session == session) {
            final result = await usersClient.updateProfile(
              authorization: session.authorizationHeader,
              displayName: displayNameToSave,
            );
            if (installGeneration == _sessionInstallGeneration &&
                state.session == session &&
                state.session?.accountId == accountId &&
                state.session?.activeProfileId == profileId &&
                state.session?.refreshToken == refreshToken) {
              if (result is UsersApiFailure) {
                state = state.copyWith(errorKey: 'register_name_save_failed');
              }
            }
          }
        }
        final isGuest = await _resolveIsGuest(session);
        final verificationRequired =
            recoverEmailVerification &&
            isGuest &&
            session.emailVerificationRequired != false;
        final verification = verificationRequired
            ? await _authClient.getEmailVerificationStatus(session: session)
            : null;
        if (verificationRequired && verification is AuthApiFailure) {
          if (_isDefinitiveAuthRejection(
            AuthSessionFailure(
              message: verification.message,
              errorCode: verification.errorCode,
              statusCode: verification.statusCode,
            ),
          )) {
            await _storage.clear();
            state = state.copyWith(
              clearSession: true,
              isSubmitting: false,
              clearError: true,
              clearGuest: true,
              clearGuestNickname: true,
              clearEmailVerificationRecoveryState: true,
            );
            return;
          }
          state = state.copyWith(
            session: session,
            isSubmitting: false,
            isGuest: true,
            emailVerificationRecoveryState:
                EmailVerificationRecoveryState.promotionPending,
            errorKey:
                resolveAuthErrorKey(
                  errorCode: verification.errorCode,
                  statusCode: verification.statusCode,
                  message: verification.message,
                ) ??
                verification.message,
          );
          return;
        }
        var recoveryState =
            verification is AuthApiOk<EmailVerificationRecoveryState>
            ? verification.data
            : null;
        if (recoveryState == EmailVerificationRecoveryState.regular) {
          final replacement = await _refreshSession(session.refreshToken);
          if (replacement case AuthSessionOk(
            :final session,
          ) when _isRegularSession(session)) {
            await _persist(session);
            state = state.copyWith(
              session: session,
              isSubmitting: false,
              clearError: true,
              pendingDiscoverHint: true,
              clearGuest: true,
              clearGuestNickname: true,
              clearEmailVerificationRecoveryState: true,
            );
            await _notifyAuthenticated();
            return;
          }
          recoveryState = EmailVerificationRecoveryState.promotionPending;
        }
        final resendError =
            sendPendingVerificationOtp &&
                recoveryState == EmailVerificationRecoveryState.emailPending
            ? await _sendEmailVerificationOtp(session)
            : null;
        state = state.copyWith(
          session: session,
          isSubmitting: false,
          pendingDiscoverHint: true,
          isGuest: isGuest,
          emailVerificationRecoveryState: recoveryState,
          clearEmailVerificationRecoveryState: !recoverEmailVerification,
          clearError: resendError == null,
          errorKey: resendError,
        );
        if (recoveryState != EmailVerificationRecoveryState.emailPending &&
            recoveryState != EmailVerificationRecoveryState.promotionPending) {
          await _notifyAuthenticated();
        }
      case AuthSessionFailure(
        :final message,
        :final errorCode,
        :final statusCode,
      ):
        state = state.copyWith(
          isSubmitting: false,
          errorKey:
              resolveAuthErrorKey(
                errorCode: errorCode,
                statusCode: statusCode,
                message: message,
              ) ??
              message,
        );
    }
  }

  void clearPendingDiscoverHint() {
    if (!state.pendingDiscoverHint) return;
    state = state.copyWith(clearDiscoverHint: true);
  }

  Future<void> _persist(AuthSession session) async {
    _sessionInstallGeneration++;
    _terminatedProfileSessionGeneration = null;
    await _storage.write(session);
    _scheduleProactiveRefresh();
  }

  Future<AuthSessionResult> _refreshSession(String refreshToken) {
    final inFlight = _sessionRefreshes[refreshToken];
    if (inFlight != null) return inFlight;
    final future = _authClient.refresh(refreshToken: refreshToken);
    _sessionRefreshes[refreshToken] = future;
    return future.whenComplete(() {
      if (identical(_sessionRefreshes[refreshToken], future)) {
        _sessionRefreshes.remove(refreshToken);
      }
    });
  }

  Future<bool> _adoptNewerPersistedSession(
    AuthSession rejected,
    int generation,
  ) async {
    final persisted = await _storage.read();
    if (persisted == null || persisted.refreshToken == rejected.refreshToken) {
      return false;
    }
    if (generation == _profileSwitchGeneration &&
        state.session?.refreshToken == rejected.refreshToken) {
      await _finishRestoreWithSavedSession(
        persisted,
        generation: generation,
        expectedCurrent: rejected,
        resetGuestMetadata: true,
      );
    }
    return true;
  }

  void _terminateProfileSession() {
    _refreshTimer?.cancel();
    _refreshTimer = null;
    _profileSwitchGeneration++;
    _sessionInstallGeneration++;
    _latestProfileSession = null;
    _latestProfileSessionGeneration = -1;
    _terminatedProfileSessionGeneration = _profileSwitchGeneration;
  }

  Future<void> _commitProfileSession({
    required AuthSession session,
    required int generation,
    bool newSessionInstallation = false,
    required AuthState Function(AuthState currentState) nextState,
  }) {
    if (generation != _profileSwitchGeneration) {
      return Future<void>.value();
    }

    if (newSessionInstallation) _sessionInstallGeneration++;
    _latestProfileSession = session;
    _latestProfileSessionGeneration = generation;
    return _storage.write(session).then((_) async {
      if (generation == _profileSwitchGeneration) {
        state = nextState(state);
        _scheduleProactiveRefresh();
        return;
      }

      if (_terminatedProfileSessionGeneration == _profileSwitchGeneration &&
          generation < _profileSwitchGeneration) {
        await _storage.clear();
        return;
      }

      final repair = _latestProfileSessionGeneration == _profileSwitchGeneration
          ? _latestProfileSession
          : state.session;
      if (repair != null) {
        await _storage.write(repair);
      }
    });
  }

  Future<void> _notifyAuthenticated() async {
    final callback = onAuthenticated;
    if (callback == null) return;
    await callback();
  }

  /// Refreshes the current session for non-Gateway callers.
  Future<bool> refreshOn401() {
    final identity = gatewayRequestIdentity;
    if (identity == null) return Future.value(false);
    return refreshOn401ForIdentity(identity);
  }

  /// Called by [GatewayHttpClient] on 401 for the identity captured at request start.
  Future<bool> refreshOn401ForIdentity(GatewayRequestIdentity identity) {
    if (gatewayRequestIdentity != identity) return Future.value(false);
    final inFlight = _refreshInFlight[identity];
    if (inFlight != null) return inFlight;
    final future = _refreshOn401Once(identity);
    _refreshInFlight[identity] = future;
    return future.whenComplete(() {
      if (identical(_refreshInFlight[identity], future)) {
        _refreshInFlight.remove(identity);
      }
    });
  }

  Future<bool> _refreshOn401Once(GatewayRequestIdentity identity) async {
    if (gatewayRequestIdentity != identity) return false;
    final current = state.session;
    if (current == null) return false;
    final refreshed = await _refreshSession(current.refreshToken);
    switch (refreshed) {
      case AuthSessionOk(:final session):
        if (gatewayRequestIdentity != identity) return false;
        if (state.session?.refreshToken != current.refreshToken) return true;
        final isGuest = await _resolveIsGuest(session);
        if (gatewayRequestIdentity != identity) return false;
        if (state.session?.refreshToken != current.refreshToken) return true;
        await _commitProfileSession(
          session: session,
          generation: identity.generation,
          nextState: (currentState) => currentState.copyWith(
            session: session,
            clearError: true,
            isGuest: isGuest,
          ),
        );
        return true;
      case AuthSessionFailure(
        :final message,
        :final errorCode,
        :final statusCode,
      ):
        if (_convertingGuest) return false;
        if (gatewayRequestIdentity != identity) return false;
        if (_isDefinitiveAuthRejection(
          AuthSessionFailure(
            message: message,
            errorCode: errorCode,
            statusCode: statusCode,
          ),
        )) {
          if (await _adoptNewerPersistedSession(current, identity.generation)) {
            return true;
          }
          if (gatewayRequestIdentity != identity ||
              state.session?.refreshToken != current.refreshToken) {
            return false;
          }
          _terminateProfileSession();
          await _storage.clear();
          state = state.copyWith(clearSession: true, clearError: true);
        }
        return false;
    }
  }

  bool _isRegularSession(AuthSession session) {
    final type =
        session.accountType ?? accountTypeFromAccessToken(session.accessToken);
    return type == 'regular';
  }

  bool _isGuestConversionCurrent(AuthSession expected, int generation) {
    return generation == _profileSwitchGeneration &&
        state.session?.refreshToken == expected.refreshToken &&
        state.isGuest &&
        state.pendingGuestConversionEmail != null;
  }

  bool _isEmailVerificationCurrent(AuthSession expected, int generation) {
    return generation == _profileSwitchGeneration &&
        state.session?.refreshToken == expected.refreshToken &&
        (state.isEmailVerificationPending ||
            state.isEmailVerificationPromotionPending);
  }

  void _scheduleProactiveRefresh() {
    _refreshTimer?.cancel();
    final session = state.session;
    if (session == null) return;
    final delaySeconds = session.expiresInSeconds - 60;
    if (delaySeconds <= 0) return;
    _refreshTimer = Timer(Duration(seconds: delaySeconds), () async {
      await refreshOn401();
    });
  }

  String _generateGuestPassword() {
    const chars =
        'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
    return List.generate(
      32,
      (_) => chars[_random.nextInt(chars.length)],
    ).join();
  }

  Future<bool> _resolveIsGuest(AuthSession session) async {
    final accountType =
        session.accountType ?? accountTypeFromAccessToken(session.accessToken);
    if (accountType != null) return isGuestAccountType(accountType);
    final guestPassword = await _guestCredentialsStorage.readPassword();
    return guestPassword != null && guestPassword.isNotEmpty;
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    super.dispose();
  }
}

final voiceAuthClientProvider = Provider<VoiceAuthClient>((ref) {
  return VoiceAuthClient(
    gateway: GatewayHttpClient(
      httpClient: ref.watch(httpClientProvider),
      config: ref.watch(gatewayConfigProvider),
    ),
  );
});

final profileSwitchInProgressProvider = StateProvider<bool>((ref) => false);

final StateNotifierProvider<AuthController, AuthState> authControllerProvider =
    StateNotifierProvider<AuthController, AuthState>((ref) {
      return AuthController(
        authClient: ref.watch(voiceAuthClientProvider),
        storage: ref.watch(authSessionStorageProvider),
        guestCredentialsStorage: ref.watch(guestCredentialsStorageProvider),
        usersClient: VoiceUsersClient(gateway: ref.watch(gatewayHttpClientProvider)),
        ref: ref,
        onAuthenticated: () async {
          await ref
              .read(deepLinkControllerProvider.notifier)
              .flushPendingAfterAuth();
        },
      );
    });

/// Bearer value for protected Gateway routes, or null when logged out.
final authorizationHeaderProvider = Provider<String?>((ref) {
  return ref.watch(authControllerProvider).session?.authorizationHeader;
});

final Provider<GatewayHttpClient> gatewayHttpClientProvider =
    Provider<GatewayHttpClient>((ref) {
      return GatewayHttpClient(
        httpClient: ref.watch(httpClientProvider),
        config: ref.watch(gatewayConfigProvider),
        authorizationProvider: () =>
            ref.read(authControllerProvider).session?.authorizationHeader,
        requestIdentityProvider: () =>
            ref.read(authControllerProvider.notifier).gatewayRequestIdentity,
        onUnauthorized: (identity) => ref
            .read(authControllerProvider.notifier)
            .refreshOn401ForIdentity(identity),
        onUpgradeRequired: (error) => ref
            .read(versionPolicyProvider.notifier)
            .onGatewayUpgradeRequired(error),
      );
    });
