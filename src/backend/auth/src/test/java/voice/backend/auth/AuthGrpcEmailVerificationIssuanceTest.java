package voice.backend.auth;

import static org.assertj.core.api.Assertions.assertThat;

import app.voice.auth.v1.AuthServiceGrpc;
import app.voice.auth.v1.ConvertGuestRequest;
import app.voice.auth.v1.RegisterRequest;
import io.grpc.ManagedChannel;
import io.grpc.Metadata;
import io.grpc.Server;
import io.grpc.ServerInterceptors;
import io.grpc.inprocess.InProcessChannelBuilder;
import io.grpc.inprocess.InProcessServerBuilder;
import io.grpc.stub.MetadataUtils;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import voice.backend.auth.grpc.AuthGrpcService;
import voice.backend.auth.grpc.AuthorizationServerInterceptor;
import voice.backend.auth.support.CapturingMailSender;

/**
 * Session-bound contract (docs/microservices/auth-service.md): registration and convert
 * issue the restricted session, then send one email_verify code through that principal.
 * The proof here is the gRPC transport used by Gateway transcode; REST parity is already
 * pinned by SessionBoundEmailVerificationIntegrationTest.
 */
@SpringBootTest
@ActiveProfiles("test")
class AuthGrpcEmailVerificationIssuanceTest {
  private static final Metadata.Key<String> AUTHORIZATION =
      Metadata.Key.of("authorization", Metadata.ASCII_STRING_MARSHALLER);

  @Autowired AuthGrpcService grpcService;
  @Autowired CapturingMailSender mailSender;

  @Test
  void convertedGuestConversionOverGrpcSendsInitialEmailWithoutAnyClientSend() throws Exception {
    String serverName = InProcessServerBuilder.generateName();
    Server server = InProcessServerBuilder.forName(serverName)
        .directExecutor()
        .addService(ServerInterceptors.intercept(grpcService, new AuthorizationServerInterceptor()))
        .build()
        .start();
    ManagedChannel channel = InProcessChannelBuilder.forName(serverName).directExecutor().build();
    var client = AuthServiceGrpc.newBlockingStub(channel);
    try {
      var guest = client.register(RegisterRequest.newBuilder()
          .setPassword("Correct horse battery staple")
          .setGuest(true)
          .build()).getSession();
      assertThat(guest.hasEmailVerificationRequired()).isTrue();
      assertThat(guest.getEmailVerificationRequired()).isFalse();

      mailSender.clear();
      var converted = withBearer(client, guest.getAccessToken())
          .convertGuest(ConvertGuestRequest.newBuilder()
              .setEmail("grpc-initial-send@example.com")
              .setPassword("New account password 1")
              .build())
          .getSession();
      assertThat(converted.getAccessToken()).isNotBlank();
      assertThat(converted.hasEmailVerificationRequired()).isTrue();
      assertThat(converted.getEmailVerificationRequired()).isTrue();
      // No otp/send RPC ran after ConvertGuest; the code below came from the send
      // Auth performed through the just-issued restricted session principal.
      assertThat(mailSender.lastCode()).matches("\\d{6}");
    } finally {
      channel.shutdownNow();
      server.shutdownNow();
    }
  }

  @Test
  void pendingEmailRegistrationOverGrpcSendsOneCodeThroughIssuedSession() throws Exception {
    String serverName = InProcessServerBuilder.generateName();
    Server server = InProcessServerBuilder.forName(serverName)
        .directExecutor()
        .addService(ServerInterceptors.intercept(grpcService, new AuthorizationServerInterceptor()))
        .build()
        .start();
    ManagedChannel channel = InProcessChannelBuilder.forName(serverName).directExecutor().build();
    var client = AuthServiceGrpc.newBlockingStub(channel);
    try {
      mailSender.clear();
      var registered = client.register(RegisterRequest.newBuilder()
          .setEmail("grpc-register-initial-send@example.com")
          .setPassword("Correct horse battery staple")
          .build()).getSession();
      assertThat(registered.getAccessToken()).isNotBlank();
      assertThat(registered.getEmailVerificationRequired()).isTrue();
      assertThat(mailSender.lastCode()).matches("\\d{6}");
    } finally {
      channel.shutdownNow();
      server.shutdownNow();
    }
  }

  @Test
  void anonymousGuestRegistrationOverGrpcSendsNoCode() throws Exception {
    String serverName = InProcessServerBuilder.generateName();
    Server server = InProcessServerBuilder.forName(serverName)
        .directExecutor()
        .addService(ServerInterceptors.intercept(grpcService, new AuthorizationServerInterceptor()))
        .build()
        .start();
    ManagedChannel channel = InProcessChannelBuilder.forName(serverName).directExecutor().build();
    var client = AuthServiceGrpc.newBlockingStub(channel);
    try {
      mailSender.clear();
      var guest = client.register(RegisterRequest.newBuilder()
          .setPassword("Correct horse battery staple")
          .setGuest(true)
          .build()).getSession();
      assertThat(guest.getAccessToken()).isNotBlank();
      assertThat(mailSender.lastCode()).isNull();
    } finally {
      channel.shutdownNow();
      server.shutdownNow();
    }
  }

  private static AuthServiceGrpc.AuthServiceBlockingStub withBearer(
      AuthServiceGrpc.AuthServiceBlockingStub client, String accessToken) {
    Metadata headers = new Metadata();
    headers.put(AUTHORIZATION, "Bearer " + accessToken);
    return client.withInterceptors(MetadataUtils.newAttachHeadersInterceptor(headers));
  }
}
