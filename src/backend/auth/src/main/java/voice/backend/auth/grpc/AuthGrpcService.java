package voice.backend.auth.grpc;

import app.voice.auth.v1.DeleteAccountRequest;
import app.voice.auth.v1.DeleteAccountResponse;
import app.voice.auth.v1.RestoreAccountRequest;
import app.voice.auth.v1.RestoreAccountResponse;
import app.voice.auth.v1.VerifyOTPRequest;
import app.voice.auth.v1.VerifyOTPResponse;
import app.voice.auth.v1.ConvertGuestRequest;
import app.voice.auth.v1.ConvertGuestResponse;
import app.voice.auth.v1.GetE2EKeyBackupRequest;
import app.voice.auth.v1.GetE2EKeyBackupResponse;
import app.voice.auth.v1.GetGuestReminderRequest;
import app.voice.auth.v1.GetGuestReminderResponse;
import app.voice.auth.v1.GetVoiceSessionEpochFloorRequest;
import app.voice.auth.v1.GetVoiceSessionEpochFloorResponse;
import app.voice.auth.v1.GetRoleSessionEpochFloorRequest;
import app.voice.auth.v1.GetRoleSessionEpochFloorResponse;
import app.voice.auth.v1.GetEmailVerificationStatusRequest;
import app.voice.auth.v1.GetEmailVerificationStatusResponse;
import app.voice.auth.v1.EmailVerificationState;
import app.voice.auth.v1.EmailVerificationCodeState;
import app.voice.auth.v1.ListSessionsRequest;
import app.voice.auth.v1.ListSessionsResponse;
import app.voice.auth.v1.MarkGuestReminderShownRequest;
import app.voice.auth.v1.MarkGuestReminderShownResponse;
import app.voice.auth.v1.FilterDeletedAccountIDsRequest;
import app.voice.auth.v1.FilterDeletedAccountIDsResponse;
import app.voice.auth.v1.ResolvePhoneHashesRequest;
import app.voice.auth.v1.ResolvePhoneHashesResponse;
import app.voice.auth.v1.PhoneHashProfileMatch;
import app.voice.auth.v1.PutE2EKeyBackupRequest;
import app.voice.auth.v1.PutE2EKeyBackupResponse;
import app.voice.auth.v1.RevokeSessionRequest;
import app.voice.auth.v1.RevokeSessionResponse;
import app.voice.auth.v1.SessionInfo;
import app.voice.auth.v1.SetAccountStatusRequest;
import app.voice.auth.v1.SetAccountStatusResponse;
import app.voice.auth.v1.SwitchActiveProfileRequest;
import app.voice.auth.v1.SwitchActiveProfileResponse;
import app.voice.auth.v1.AuthServiceGrpc;
import app.voice.auth.v1.AuthSession;
import app.voice.auth.v1.Enable2FARequest;
import app.voice.auth.v1.Enable2FAResponse;
import app.voice.auth.v1.GetJWKSRequest;
import app.voice.auth.v1.GetJWKSResponse;
import app.voice.auth.v1.LoginRequest;
import app.voice.auth.v1.LoginResponse;
import app.voice.auth.v1.LogoutRequest;
import app.voice.auth.v1.LogoutResponse;
import app.voice.auth.v1.RefreshTokenRequest;
import app.voice.auth.v1.RefreshTokenResponse;
import app.voice.auth.v1.RegisterRequest;
import app.voice.auth.v1.RegisterResponse;
import app.voice.auth.v1.TokenClaims;
import app.voice.auth.v1.ValidateTokenRequest;
import app.voice.auth.v1.ValidateTokenResponse;
import app.voice.auth.v1.Verify2FARequest;
import app.voice.auth.v1.Verify2FAResponse;
import com.google.protobuf.Timestamp;
import io.grpc.Status;
import io.grpc.stub.StreamObserver;
import java.time.Instant;
import org.springframework.stereotype.Component;
import org.springframework.beans.factory.annotation.Autowired;
import voice.backend.auth.service.AuthException;
import voice.backend.auth.service.AuthService;
import voice.backend.auth.service.ConvertGuestCommand;
import voice.backend.auth.service.EmailVerificationStatusService;
import voice.backend.auth.service.GuestReminderState;
import voice.backend.auth.service.LoginCommand;
import voice.backend.auth.service.LogoutCommand;
import voice.backend.auth.service.RefreshCommand;
import voice.backend.auth.service.RegisterCommand;
import voice.backend.auth.service.OtpService;
import voice.backend.auth.service.SendOtpCommand;
import voice.backend.auth.service.VerifyOtpCommand;
import voice.backend.auth.repository.AccountRepository;
import voice.backend.auth.sessionepoch.SessionEpochFloorStore;

@Component
public class AuthGrpcService extends AuthServiceGrpc.AuthServiceImplBase {
  private voice.backend.auth.admission.AdmissionObservation admissionObservation;
  @Autowired(required = false)
  public void setAdmissionObservation(voice.backend.auth.admission.AdmissionObservation observation) {
    this.admissionObservation = observation;
  }
  @Override public void observeSpaceAdmissionSubject(app.voice.auth.v1.ObserveSpaceAdmissionSubjectRequest request,
      StreamObserver<app.voice.auth.v1.ObserveSpaceAdmissionSubjectResponse> observer) {
    runProof(observer, () -> voice.backend.auth.admission.AdmissionGrpcAdapter.observe(request, admissionObservation));
  }
  private final AuthService authService;
  private final OtpService otpService;
  private final EmailVerificationStatusService emailVerificationStatus;
  private AccountRepository accountRepository;
  private SessionEpochFloorStore sessionEpochFloorStore;

  public AuthGrpcService(AuthService authService, OtpService otpService) {
    this(authService, otpService, null);
  }

  @Autowired
  public AuthGrpcService(
      AuthService authService,
      OtpService otpService,
      EmailVerificationStatusService emailVerificationStatus) {
    this.authService = authService;
    this.otpService = otpService;
    this.emailVerificationStatus = emailVerificationStatus;
  }

  @Autowired(required = false)
  public void setVoiceSessionFloorSources(
      AccountRepository accountRepository, SessionEpochFloorStore sessionEpochFloorStore) {
    this.accountRepository = accountRepository;
    this.sessionEpochFloorStore = sessionEpochFloorStore;
  }

  @Override
  public void getVoiceSessionEpochFloor(
      GetVoiceSessionEpochFloorRequest request,
      StreamObserver<GetVoiceSessionEpochFloorResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "voice");
      rejectUnknownFields(request);
      return GetVoiceSessionEpochFloorResponse.newBuilder()
          .setSessionEpochFloor(readSessionEpochFloor(request.getAccountId()))
          .build();
    });
  }

  @Override
  public void getRoleSessionEpochFloor(
      GetRoleSessionEpochFloorRequest request,
      StreamObserver<GetRoleSessionEpochFloorResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "role");
      rejectUnknownFields(request);
      return GetRoleSessionEpochFloorResponse.newBuilder()
          .setSessionEpochFloor(readSessionEpochFloor(request.getAccountId())).build();
    });
  }

  @Override
  public void getSpaceSessionEpochFloor(
      app.voice.auth.v1.GetSpaceSessionEpochFloorRequest request,
      StreamObserver<app.voice.auth.v1.GetSpaceSessionEpochFloorResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "space");
      rejectUnknownFields(request);
      return app.voice.auth.v1.GetSpaceSessionEpochFloorResponse.newBuilder()
          .setSessionEpochFloor(readSessionEpochFloor(request.getAccountId(), true)).build();
    });
  }

  @Override
  public void getBotSessionEpochFloor(
      app.voice.auth.v1.GetBotSessionEpochFloorRequest request,
      StreamObserver<app.voice.auth.v1.GetBotSessionEpochFloorResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "bot");
      rejectUnknownFields(request);
      return app.voice.auth.v1.GetBotSessionEpochFloorResponse.newBuilder()
          .setSessionEpochFloor(readSessionEpochFloor(request.getAccountId(), true)).build();
    });
  }

  @Override
  public void getChatSessionEpochFloor(
      app.voice.auth.v1.GetChatSessionEpochFloorRequest request,
      StreamObserver<app.voice.auth.v1.GetChatSessionEpochFloorResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "chat");
      rejectUnknownFields(request);
      return app.voice.auth.v1.GetChatSessionEpochFloorResponse.newBuilder()
          .setSessionEpochFloor(readSessionEpochFloor(request.getAccountId(), true)).build();
    });
  }

  private long readSessionEpochFloor(String rawAccountId) {
    return readSessionEpochFloor(rawAccountId, false);
  }

  private long readSessionEpochFloor(String rawAccountId, boolean rejectDeleted) {
    java.util.UUID accountId = deletionUuid(rawAccountId);
    if (accountId.getMostSignificantBits() == 0 && accountId.getLeastSignificantBits() == 0) {
      throw Status.INVALID_ARGUMENT.withDescription("account id is required").asRuntimeException();
    }
    if (accountRepository == null || sessionEpochFloorStore == null) {
      throw Status.UNAVAILABLE.withDescription("session epoch floor unavailable").asRuntimeException();
    }
    var account = accountRepository.findById(accountId.toString())
        .orElseThrow(() -> Status.NOT_FOUND.withDescription("account not found").asRuntimeException());
    if (rejectDeleted && (account.deletedAt() != null || "deleted".equals(account.status()))) {
      throw Status.NOT_FOUND.withDescription("account not found").asRuntimeException();
    }
    long durableEpoch = account.sessionEpoch();
    long floorEpoch = sessionEpochFloorStore.requireFloor(accountId);
    long currentEpoch = Math.max(durableEpoch, floorEpoch);
    if (durableEpoch <= 0 || floorEpoch <= 0 || currentEpoch <= 0) {
      throw Status.UNAVAILABLE.withDescription("session epoch floor unavailable").asRuntimeException();
    }
    return currentEpoch;
  }

  @Override
  public void register(RegisterRequest request, StreamObserver<RegisterResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = authService.register(
          new RegisterCommand(request.getEmail(), request.getPhone(), request.getPassword(), request.getGuest(), "{}"));
      sendInitialEmailVerificationIfPending(session, request.getEmail());
      return RegisterResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void login(LoginRequest request, StreamObserver<LoginResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = authService.login(
          new LoginCommand(request.getEmail(), request.getPhone(), request.getPassword(), request.getTotpCode(), request.getDeviceInfoJson()));
      return LoginResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void refreshToken(RefreshTokenRequest request, StreamObserver<RefreshTokenResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = authService.refresh(
          new RefreshCommand(request.getRefreshToken(), request.getDeviceInfoJson()));
      return RefreshTokenResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void enable2FA(Enable2FARequest request, StreamObserver<Enable2FAResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.TotpEnrollment enrollment =
          authService.enable2FA(resolveAccessToken(), request.getPassword());
      return Enable2FAResponse.newBuilder()
          .setTotpUri(enrollment.totpUri())
          .setSecretBackupHint(enrollment.secretBackupHint())
          .addAllBackupCodes(enrollment.backupCodes())
          .build();
    });
  }

  @Override
  public void verify2FA(Verify2FARequest request, StreamObserver<Verify2FAResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = authService.verify2FA(resolveAccessToken(), request.getTotpCode());
      return Verify2FAResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void disable2FA(
      app.voice.auth.v1.Disable2FARequest request,
      StreamObserver<app.voice.auth.v1.Disable2FAResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.disable2FA(resolveAccessToken(), request.getPassword(), request.getTotpCode());
      return app.voice.auth.v1.Disable2FAResponse.getDefaultInstance();
    });
  }

  @Override
  public void verifyOTP(VerifyOTPRequest request, StreamObserver<VerifyOTPResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = otpService.verifyOtp(
          new VerifyOtpCommand(
              null,
              null,
              request.getCode(),
              request.getOtpType(),
              resolveAccessToken()),
          authService);
      if (session == null) {
        return VerifyOTPResponse.getDefaultInstance();
      }
      return VerifyOTPResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void getEmailVerificationStatus(
      GetEmailVerificationStatusRequest request,
      StreamObserver<GetEmailVerificationStatusResponse> responseObserver) {
    run(responseObserver, () -> {
      if (emailVerificationStatus == null) {
        throw new AuthException("auth_unavailable");
      }
      var status = emailVerificationStatus.status(authService.validate(resolveAccessToken()));
      return GetEmailVerificationStatusResponse.newBuilder()
          .setState(EmailVerificationState.valueOf("EMAIL_VERIFICATION_STATE_" + status.state()))
          .setCodeState(
              EmailVerificationCodeState.valueOf(
                  "EMAIL_VERIFICATION_CODE_STATE_" + status.codeState()))
          .build();
    });
  }

  @Override
  public void deleteAccount(DeleteAccountRequest request, StreamObserver<DeleteAccountResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.deleteAccount(resolveAccessToken(), request.getPassword(), request.getTotpCode());
      return DeleteAccountResponse.getDefaultInstance();
    });
  }

  @Override
  public void restoreAccount(
      RestoreAccountRequest request, StreamObserver<RestoreAccountResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session = authService.restoreAccount(request.getToken());
      return RestoreAccountResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void convertGuest(ConvertGuestRequest request, StreamObserver<ConvertGuestResponse> responseObserver) {
    run(responseObserver, () -> {
      voice.backend.auth.service.AuthSession session =
          authService.convertGuest(
              resolveAccessToken(),
              new ConvertGuestCommand(
                  request.hasEmail() ? request.getEmail() : null,
                  request.hasPhone() ? request.getPhone() : null,
                  request.getPassword()));
      sendInitialEmailVerificationIfPending(session, request.hasEmail() ? request.getEmail() : null);
      return ConvertGuestResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  // Mirrors AuthRestController: the issued restricted session sends one email_verify
  // code through its own principal; OTP send/verify carry no public email identifier.
  private void sendInitialEmailVerificationIfPending(
      voice.backend.auth.service.AuthSession session, String email) {
    if (!"guest".equals(session.accountType()) || email == null || email.isBlank()) {
      return;
    }
    otpService.sendOtp(
        new SendOtpCommand(null, null, "email_verify", "Bearer " + session.accessToken()), authService);
  }

  @Override
  public void logout(LogoutRequest request, StreamObserver<LogoutResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.logout(new LogoutCommand(null, request.getRefreshToken()));
      return LogoutResponse.getDefaultInstance();
    });
  }

  @Override
  public void validateToken(ValidateTokenRequest request, StreamObserver<ValidateTokenResponse> responseObserver) {
    run(responseObserver, () -> ValidateTokenResponse.newBuilder().setClaims(toProto(authService.validate(request.getAccessToken()))).build());
  }

  @Override
  public void getJWKS(GetJWKSRequest request, StreamObserver<GetJWKSResponse> responseObserver) {
    run(responseObserver, () -> GetJWKSResponse.newBuilder().setKeysJson(authService.jwksJson()).build());
  }

  @Override
  public void resolvePhoneHashes(
      ResolvePhoneHashesRequest request, StreamObserver<ResolvePhoneHashesResponse> responseObserver) {
    run(responseObserver, () -> {
      ResolvePhoneHashesResponse.Builder builder = ResolvePhoneHashesResponse.newBuilder();
      authService
          .resolvePhoneHashes(request.getPhoneHashesList())
          .forEach(
              (hash, profileId) ->
                  builder.addMatches(
                      PhoneHashProfileMatch.newBuilder()
                          .setPhoneHash(hash)
                          .setProfileId(profileId)
                          .build()));
      return builder.build();
    });
  }

  @Override
  public void filterDeletedAccountIDs(
      FilterDeletedAccountIDsRequest request,
      StreamObserver<FilterDeletedAccountIDsResponse> responseObserver) {
    run(
        responseObserver,
        () ->
            FilterDeletedAccountIDsResponse.newBuilder()
                .addAllDeletedAccountIds(authService.filterDeletedAccountIds(request.getAccountIdsList()))
                .build());
  }

  @Override
  public void putE2EKeyBackup(
      PutE2EKeyBackupRequest request, StreamObserver<PutE2EKeyBackupResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.putE2EKeyBackup(
          resolveAccessToken(), request.getEncryptedBlob(), request.getPasswordHint());
      return PutE2EKeyBackupResponse.getDefaultInstance();
    });
  }

  @Override
  public void getE2EKeyBackup(
      GetE2EKeyBackupRequest request, StreamObserver<GetE2EKeyBackupResponse> responseObserver) {
    run(responseObserver, () -> {
      var backup = authService.getE2EKeyBackup(resolveAccessToken());
      var builder = GetE2EKeyBackupResponse.newBuilder().setEncryptedBlob(backup.encryptedBlob());
      if (backup.passwordHint() != null && !backup.passwordHint().isBlank()) {
        builder.setPasswordHint(backup.passwordHint());
      }
      return builder.build();
    });
  }

  @Override
  public void deleteE2EKeyBackup(
      app.voice.auth.v1.DeleteE2EKeyBackupRequest request,
      StreamObserver<app.voice.auth.v1.DeleteE2EKeyBackupResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.deleteE2EKeyBackup(resolveAccessToken());
      return app.voice.auth.v1.DeleteE2EKeyBackupResponse.getDefaultInstance();
    });
  }

  @Override
  public void setAccountStatus(SetAccountStatusRequest request, StreamObserver<SetAccountStatusResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.setAccountStatus(request.getAccountId(), request.getStatus());
      return SetAccountStatusResponse.getDefaultInstance();
    });
  }

  @Override
  public void switchActiveProfile(
      SwitchActiveProfileRequest request, StreamObserver<SwitchActiveProfileResponse> responseObserver) {
    run(responseObserver, () -> {
      String token = request.getAccessToken();
      if (token == null || token.isBlank()) {
        token = resolveAccessToken();
      } else if (!token.regionMatches(true, 0, "Bearer ", 0, 7)) {
        token = "Bearer " + token.trim();
      }
      String deviceInfo = request.getDeviceInfoJson();
      if (deviceInfo == null || deviceInfo.isBlank()) {
        deviceInfo = "{}";
      }
      voice.backend.auth.service.AuthSession session =
          authService.switchActiveProfile(token, request.getProfileId(), deviceInfo);
      return SwitchActiveProfileResponse.newBuilder().setSession(toProto(session)).build();
    });
  }

  @Override
  public void getGuestReminder(
      GetGuestReminderRequest request, StreamObserver<GetGuestReminderResponse> responseObserver) {
    run(responseObserver, () -> {
      GuestReminderState state = authService.getGuestReminder(resolveAccessToken());
      GetGuestReminderResponse.Builder builder =
          GetGuestReminderResponse.newBuilder().setShouldShow(state.shouldShow());
      if (state.lastShownAt() != null) {
        builder.setLastShownAt(toTimestamp(state.lastShownAt()));
      }
      return builder.build();
    });
  }

  @Override
  public void markGuestReminderShown(
      MarkGuestReminderShownRequest request,
      StreamObserver<MarkGuestReminderShownResponse> responseObserver) {
    run(responseObserver, () -> {
      GuestReminderState state = authService.markGuestReminderShown(resolveAccessToken());
      return MarkGuestReminderShownResponse.newBuilder()
          .setLastShownAt(toTimestamp(state.lastShownAt()))
          .build();
    });
  }

  @Override
  public void listSessions(
      ListSessionsRequest request, StreamObserver<ListSessionsResponse> responseObserver) {
    run(responseObserver, () -> {
      ListSessionsResponse.Builder builder = ListSessionsResponse.newBuilder();
      for (voice.backend.auth.service.ActiveSession session :
          authService.listSessions(resolveAccessToken())) {
        builder.addSessions(
            SessionInfo.newBuilder()
                .setId(session.id())
                .setDeviceInfoJson(session.deviceInfoJson() == null ? "{}" : session.deviceInfoJson())
                .setCreatedAt(toTimestamp(session.createdAt()))
                .setExpiresAt(toTimestamp(session.expiresAt()))
                .setCurrent(session.current())
                .build());
      }
      return builder.build();
    });
  }

  @Override
  public void revokeSession(
      RevokeSessionRequest request, StreamObserver<RevokeSessionResponse> responseObserver) {
    run(responseObserver, () -> {
      authService.revokeSession(resolveAccessToken(), request.getSessionId());
      return RevokeSessionResponse.getDefaultInstance();
    });
  }

  private voice.backend.auth.ownershipproof.OwnershipTransferProofService ownershipProofs;
  private voice.backend.auth.spacedeletionproof.SpaceDeletionProofService spaceDeletionProofs;

  @org.springframework.beans.factory.annotation.Autowired(required = false)
  public void configureOwnershipProofService(voice.backend.auth.ownershipproof.OwnershipTransferProofService service) {
    this.ownershipProofs = service;
  }

  @org.springframework.beans.factory.annotation.Autowired(required = false)
  public void configureSpaceDeletionProofService(
      voice.backend.auth.spacedeletionproof.SpaceDeletionProofService service) {
    this.spaceDeletionProofs = service;
  }

  @Override
  public void issueSpaceDeletionProof(
      app.voice.auth.v1.IssueSpaceDeletionProofRequest request,
      StreamObserver<app.voice.auth.v1.IssueSpaceDeletionProofResponse> responseObserver) {
    runSpaceDeletionProof(responseObserver, () -> {
      rejectUnknownFields(request);
      var actor = authService.spaceDeletionProofActor(currentAuthorization());
      var binding = new voice.backend.auth.spacedeletionproof.DeletionProofBinding(
          actor.accountId(), actor.profileId(), actor.sessionEpoch(),
          deletionUuid(request.getSpaceId()), deletionUuid(request.getOperationId()));
      var issued = requireSpaceDeletionProofService().issue(
          binding, request.getConfirmationName(), request.getPassword(),
          request.getTotpCode(), request.getBackupCode());
      return app.voice.auth.v1.IssueSpaceDeletionProofResponse.newBuilder()
          .setProof(issued.proof()).setExpiresAt(toTimestamp(issued.expiresAt())).build();
    });
  }

  @Override
  public void consumeSpaceDeletionProof(
      app.voice.auth.v1.ConsumeSpaceDeletionProofRequest request,
      StreamObserver<app.voice.auth.v1.ConsumeSpaceDeletionProofResponse> responseObserver) {
    runSpaceDeletionProof(responseObserver, () -> {
      rejectUnknownFields(request);
      requireProtocolVersion(request.getProtocolVersion());
      requireProofPrincipal("service", "space");
      var binding = new voice.backend.auth.spacedeletionproof.DeletionProofBinding(
          deletionUuid(request.getAccountId()), deletionUuid(request.getProfileId()),
          request.getSessionEpoch(), deletionUuid(request.getSpaceId()),
          deletionUuid(request.getOperationId()));
      var receipt = requireSpaceDeletionProofService().consume(
          binding, request.getConfirmationName(), request.getProof());
      return app.voice.auth.v1.ConsumeSpaceDeletionProofResponse.newBuilder()
          .setReceipt(receipt).build();
    });
  }

  @Override
  public void getSpaceDeletionProofReceipt(
      app.voice.auth.v1.GetSpaceDeletionProofReceiptRequest request,
      StreamObserver<app.voice.auth.v1.GetSpaceDeletionProofReceiptResponse> responseObserver) {
    runSpaceDeletionProof(responseObserver, () -> {
      rejectUnknownFields(request);
      requireProtocolVersion(request.getProtocolVersion());
      requireProofPrincipal("service", "space");
      var lookup = new voice.backend.auth.spacedeletionproof.DeletionProofLookup(
          deletionUuid(request.getAccountId()), deletionUuid(request.getProfileId()),
          request.getSessionEpoch(), deletionUuid(request.getSpaceId()),
          deletionUuid(request.getOperationId()), request.getConfirmationNameSha256().toByteArray(),
          request.getProofDigestSha256().toByteArray());
      return app.voice.auth.v1.GetSpaceDeletionProofReceiptResponse.newBuilder()
          .setReceipt(requireSpaceDeletionProofService().lookup(lookup)).build();
    });
  }

  @Override
  public void acknowledgeSpaceDeletionProofReceipt(
      app.voice.auth.v1.AcknowledgeSpaceDeletionProofReceiptRequest request,
      StreamObserver<app.voice.auth.v1.AcknowledgeSpaceDeletionProofReceiptResponse> responseObserver) {
    runSpaceDeletionProof(responseObserver, () -> {
      rejectUnknownFields(request);
      requireProtocolVersion(request.getProtocolVersion());
      requireProofPrincipal("service", "space");
      var acknowledgement = new voice.backend.auth.spacedeletionproof.DeletionProofAcknowledgement(
          deletionUuid(request.getReceiptId()), deletionUuid(request.getSpaceId()),
          deletionUuid(request.getOperationId()), request.getReceiptSha256().toByteArray());
      Instant acknowledgedAt = requireSpaceDeletionProofService().acknowledge(acknowledgement);
      return app.voice.auth.v1.AcknowledgeSpaceDeletionProofReceiptResponse.newBuilder()
          .setAcknowledgedAt(toTimestamp(acknowledgedAt)).build();
    });
  }

  @Override
  public void issueOwnershipTransferProof(app.voice.auth.v1.IssueOwnershipTransferProofRequest request,
      StreamObserver<app.voice.auth.v1.IssueOwnershipTransferProofResponse> responseObserver) {
    runProof(responseObserver, () -> {
      var principal = requireProofPrincipal("delegated_user", "gateway");
      var binding = new voice.backend.auth.ownershipproof.ProofBinding(principal.accountId(), principal.profileId(),
          proofUuid(request.getSpaceId()), proofUuid(request.getNewOwnerProfileId()),
          proofUuid(request.getOperationId()), principal.sessionEpoch());
      var issued = requireProofService().issue(binding, request.getPassword(), request.getTotpCode(), request.getBackupCode());
      return app.voice.auth.v1.IssueOwnershipTransferProofResponse.newBuilder()
          .setProof(issued.proof()).setExpiresAt(toTimestamp(issued.expiresAt())).build();
    });
  }

  @Override
  public void consumeOwnershipTransferProof(app.voice.auth.v1.ConsumeOwnershipTransferProofRequest request,
      StreamObserver<app.voice.auth.v1.ConsumeOwnershipTransferProofResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "space");
      var binding = new voice.backend.auth.ownershipproof.ProofBinding(proofUuid(request.getAccountId()),
          proofUuid(request.getProfileId()), proofUuid(request.getSpaceId()), proofUuid(request.getNewOwnerProfileId()),
          proofUuid(request.getOperationId()), request.getSessionEpoch());
      var receipt = requireProofService().consume(binding, request.getProof());
      var bound = receipt.binding();
      return app.voice.auth.v1.ConsumeOwnershipTransferProofResponse.newBuilder()
          .setReceiptId(receipt.receiptId().toString()).setAccountId(bound.accountId().toString())
          .setProfileId(bound.profileId().toString()).setSpaceId(bound.spaceId().toString())
          .setNewOwnerProfileId(bound.newOwnerProfileId().toString()).setOperationId(bound.operationId().toString())
          .setSessionEpoch(bound.sessionEpoch()).setConsumedAt(toTimestamp(receipt.consumedAt()))
          .addAllVerifiedFactors(receipt.factors()).build();
    });
  }

  @Override
  public void getOwnershipTransferReceipt(app.voice.auth.v1.GetOwnershipTransferReceiptRequest request,
      StreamObserver<app.voice.auth.v1.GetOwnershipTransferReceiptResponse> responseObserver) {
    runProof(responseObserver, () -> {
      requireProofPrincipal("service", "space");
      var binding = new voice.backend.auth.ownershipproof.ProofBinding(proofUuid(request.getAccountId()),
          proofUuid(request.getProfileId()), proofUuid(request.getSpaceId()), proofUuid(request.getNewOwnerProfileId()),
          proofUuid(request.getOperationId()), request.getSessionEpoch());
      if (!request.getProofDigest().matches("[0-9a-f]{64}")) throw new IllegalArgumentException("invalid proof digest");
      var receipt = requireProofService().lookup(binding, request.getProofDigest());
      var bound = receipt.binding();
      return app.voice.auth.v1.GetOwnershipTransferReceiptResponse.newBuilder()
          .setReceiptId(receipt.receiptId().toString()).setAccountId(bound.accountId().toString())
          .setProfileId(bound.profileId().toString()).setSpaceId(bound.spaceId().toString())
          .setNewOwnerProfileId(bound.newOwnerProfileId().toString()).setOperationId(bound.operationId().toString())
          .setSessionEpoch(bound.sessionEpoch()).setConsumedAt(toTimestamp(receipt.consumedAt()))
          .addAllVerifiedFactors(receipt.factors()).build();
    });
  }

  private static voice.backend.auth.principal.VerifiedPrincipal requireProofPrincipal(String kind, String issuer) {
    var principal = voice.backend.auth.principal.VerifiedPrincipal.current();
    if (principal == null) throw Status.UNAUTHENTICATED.withDescription("verified principal required").asRuntimeException();
    if (!kind.equals(principal.kind()) || !issuer.equals(principal.issuer())) {
      throw Status.PERMISSION_DENIED.withDescription("caller denied").asRuntimeException();
    }
    return principal;
  }

  private voice.backend.auth.ownershipproof.OwnershipTransferProofService requireProofService() {
    if (ownershipProofs == null) throw Status.UNAVAILABLE.withDescription("ownership proof unavailable").asRuntimeException();
    return ownershipProofs;
  }

  private voice.backend.auth.spacedeletionproof.SpaceDeletionProofService
      requireSpaceDeletionProofService() {
    if (spaceDeletionProofs == null) {
      throw Status.UNAVAILABLE.withDescription("space deletion proof unavailable").asRuntimeException();
    }
    return spaceDeletionProofs;
  }

  private static void rejectUnknownFields(com.google.protobuf.Message request) {
    if (!request.getUnknownFields().asMap().isEmpty()) {
      throw new IllegalArgumentException("unknown authority fields");
    }
  }

  private static void requireProtocolVersion(int version) {
    if (version != 1) throw new IllegalArgumentException("invalid protocol version");
  }

  private static java.util.UUID deletionUuid(String value) {
    try {
      java.util.UUID parsed = java.util.UUID.fromString(value);
      if (!parsed.toString().equals(value)) throw new IllegalArgumentException();
      return parsed;
    } catch (RuntimeException malformed) {
      throw new IllegalArgumentException("invalid deletion proof binding");
    }
  }

  private static java.util.UUID proofUuid(String value) {
    if (value == null || !value.matches("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")) {
      throw new IllegalArgumentException("invalid proof binding");
    }
    return java.util.UUID.fromString(value);
  }

  private <T> void runProof(StreamObserver<T> observer, GrpcCall<T> call) {
    try {
      T result = call.execute();
      observer.onNext(result);
      observer.onCompleted();
    } catch (voice.backend.auth.ownershipproof.ProofErasedException erased) {
      observer.onError(Status.FAILED_PRECONDITION.withDescription("operation_erased").asRuntimeException());
    } catch (voice.backend.auth.ownershipproof.ProofDeniedException denied) {
      observer.onError(Status.PERMISSION_DENIED.withDescription("ownership proof denied").asRuntimeException());
    } catch (io.grpc.StatusRuntimeException status) {
      observer.onError(status);
    } catch (IllegalArgumentException malformed) {
      observer.onError(Status.INVALID_ARGUMENT.withDescription("invalid proof binding").asRuntimeException());
    } catch (RuntimeException unavailable) {
      // Never disclose factor/proof material, JDBC details or request payloads.
      observer.onError(Status.UNAVAILABLE.withDescription("ownership proof unavailable").asRuntimeException());
    }
  }

  private <T> void runSpaceDeletionProof(StreamObserver<T> observer, GrpcCall<T> call) {
    try {
      T result = call.execute();
      observer.onNext(result);
      observer.onCompleted();
    } catch (voice.backend.auth.spacedeletionproof.DeletionProofDeniedException denied) {
      observer.onError(Status.PERMISSION_DENIED
          .withDescription("space deletion proof denied").asRuntimeException());
    } catch (io.grpc.StatusRuntimeException status) {
      observer.onError(status);
    } catch (AuthException credential) {
      observer.onError(toGrpcStatus(credential).asRuntimeException());
    } catch (IllegalArgumentException malformed) {
      observer.onError(Status.INVALID_ARGUMENT
          .withDescription("invalid space deletion proof request").asRuntimeException());
    } catch (RuntimeException unavailable) {
      observer.onError(Status.UNAVAILABLE
          .withDescription("space deletion proof unavailable").asRuntimeException());
    }
  }
  private <T> void run(StreamObserver<T> observer, GrpcCall<T> call) {
    try {
      observer.onNext(call.execute());
      observer.onCompleted();
    } catch (AuthException ex) {
      observer.onError(toGrpcStatus(ex).asRuntimeException());
    }
  }

  private static Status toGrpcStatus(AuthException ex) {
    return switch (ex.getMessage()) {
      case "capability_unavailable" -> Status.FAILED_PRECONDITION.withDescription(ex.getMessage());
      case "validation_failed" -> Status.INVALID_ARGUMENT.withDescription(ex.getMessage());
      case "registration_conflict", "operation_erased" -> Status.FAILED_PRECONDITION.withDescription(ex.getMessage());
      case "guest_reminder_already_shown", "totp_already_enabled" -> Status.ALREADY_EXISTS.withDescription(ex.getMessage());
      case "auth_unavailable" -> Status.UNAVAILABLE.withDescription(ex.getMessage());
      case "not_found" -> Status.NOT_FOUND.withDescription(ex.getMessage());
      default -> Status.UNAUTHENTICATED.withDescription(ex.getMessage());
    };
  }

  private AuthSession toProto(voice.backend.auth.service.AuthSession session) {
    AuthSession.Builder builder = AuthSession.newBuilder()
        .setAccessToken(session.accessToken())
        .setRefreshToken(session.refreshToken())
        .setExpiresInSeconds(session.expiresInSeconds())
        .setAccountId(session.accountId())
        .setProfileId(session.profileId())
        .setAccountType(session.accountType() == null ? "regular" : session.accountType());
    if (session.emailVerificationRequired() != null) {
      builder.setEmailVerificationRequired(session.emailVerificationRequired());
    }
    return builder.build();
  }

  private TokenClaims toProto(voice.backend.auth.service.TokenClaims claims) {
    return TokenClaims.newBuilder()
        .setUserId(claims.userId())
        .setProfileId(claims.profileId() == null ? "" : claims.profileId())
        .addAllRoles(claims.roles())
        .setSubscriptionTier(claims.subscriptionTier())
        .setExpiresAt(Timestamp.newBuilder().setSeconds(claims.expiresAt().getEpochSecond()).setNanos(claims.expiresAt().getNano()))
        .setAccountType(claims.normalizedAccountType())
        .build();
  }

  private static Timestamp toTimestamp(Instant instant) {
    return Timestamp.newBuilder()
        .setSeconds(instant.getEpochSecond())
        .setNanos(instant.getNano())
        .build();
  }

  private interface GrpcCall<T> {
    T execute();
  }

  private String resolveAccessToken() {
    String authorization = AuthorizationServerInterceptor.AUTHORIZATION.get();
    if (authorization != null && !authorization.isBlank()) {
      return authorization;
    }
    throw new AuthException("invalid_token");
  }

  private static String currentAuthorization() {
    String authorization = AuthorizationServerInterceptor.AUTHORIZATION.get();
    if (authorization == null || authorization.isBlank()) {
      throw new AuthException("invalid_token");
    }
    return authorization;
  }
}
