package registry

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/netip"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/stretchr/testify/require"
)

// T51 intake/outbox vectors. The store clock is frozen via Store.Now so
// signatures, expiry, and skew are deterministic; Postgres lease columns keep
// using the DB clock, which the claim SQL compares directly. These vectors
// require Docker and skip under -short; the pure mapping and canonicalization
// vectors run in the short suite.

var gameEventTestNow = time.Date(2027, 6, 1, 0, 0, 0, 0, time.UTC)

var ctx0 = context.Background()

type gameEventFixture struct {
	store          *Store
	owner          uuid.UUID
	accountID      uuid.UUID
	appID          uuid.UUID
	envID          uuid.UUID
	installationID uuid.UUID
	botID          uuid.UUID
	bindingID      uuid.UUID
	chatID         uuid.UUID
	credentialID   uuid.UUID
	secret         []byte
	principal      ServicePrincipal
}

func startT51Postgres(t *testing.T, ctx context.Context) *pgxpool.Pool {
	t.Helper()
	// The T32 mapping harness layers the session tables that
	// CreateResourceMapping touches; T51 then adds its own event tables.
	pool := startT32ResourceMappingPostgres(t, ctx)
	migrations := filepath.Join("..", "..", "..", "migrations", "game_integration_db")
	t51Migration, err := os.ReadFile(filepath.Join(migrations, "000018_t51_game_events.up.sql"))
	require.NoError(t, err)
	_, err = pool.Exec(ctx, string(t51Migration))
	require.NoError(t, err)
	return pool
}

func newGameEventFixture(t *testing.T, ctx context.Context) *gameEventFixture {
	t.Helper()
	pool := startT51Postgres(t, ctx)
	fixture := &gameEventFixture{store: &Store{Pool: pool, Now: func() time.Time { return gameEventTestNow },
		CallbackResolver: installationResolverFunc(func(context.Context, string, string) ([]netip.Addr, error) {
			return []netip.Addr{netip.MustParseAddr("93.184.216.34")}, nil
		})}}
	fixture.owner = uuid.New()
	app, err := fixture.store.CreateApplication(ctx, CreateApplicationInput{
		OwnerAccountID: fixture.owner, Name: "T51", IdempotencyKey: "t51-app-" + uuid.NewString()})
	require.NoError(t, err)
	env, err := fixture.store.ApproveSandbox(ctx, ApproveSandboxInput{
		ApplicationID: app.ID, OperatorAccountID: uuid.New(), IdempotencyKey: "t51-env-" + uuid.NewString()})
	require.NoError(t, err)
	fixture.appID, fixture.envID = app.ID, env.ID
	fixture.botID = uuid.New()
	fixture.store.BotAuthority = botAuthorityFunc(func(context.Context, uuid.UUID, uuid.UUID) error { return nil })
	installation, err := fixture.store.CreateInstallation(ctx, CreateInstallationInput{
		OwnerAccountID: fixture.owner, ApplicationID: app.ID, EnvironmentID: env.ID, BotID: fixture.botID,
		CallbackURL: "https://callbacks.invalid/hook", IdempotencyKey: "t51-install-" + uuid.NewString()})
	require.NoError(t, err)
	fixture.installationID = installation.ID
	key := []byte("0123456789abcdef0123456789abcdef")
	credential, err := fixture.store.IssueCredential(ctx, IssueCredentialInput{
		OwnerAccountID: fixture.owner, ApplicationID: app.ID, EnvironmentID: env.ID,
		Scopes: []string{gameEventWriteScope}, IdempotencyKey: "t51-credential-" + uuid.NewString(), SecretKey: key})
	require.NoError(t, err)
	fixture.credentialID = credential.ID
	secret, err := base64.RawURLEncoding.DecodeString(credential.Secret)
	require.NoError(t, err)
	fixture.secret = secret
	principal, err := fixture.store.VerifyCredential(ctx,
		"vgi1_"+credential.ID.String()+"_"+credential.Secret, gameEventWriteScope, key)
	require.NoError(t, err)
	fixture.principal = principal
	fixture.insertActiveBinding()
	fixture.insertChatMappingAndBindingChat()
	original := gameEventTestNow
	t.Cleanup(func() { gameEventTestNow = original })
	return fixture
}

func (f *gameEventFixture) insertActiveBinding() {
	f.accountID = uuid.New()
	f.bindingID = uuid.New()
	_, err := f.store.Pool.Exec(ctx0, `INSERT INTO player_bindings
		(binding_id, application_id, environment_id, provider, provider_subject_digest,
		 account_id, actor_id, profile_id, device_id, status, authority_revision)
		VALUES ($1::uuid,$2,$3,'google','hmac-sha256-v1:current:'||repeat('a',32)||substr(replace($1::text,'-',''),1,32),$4,$5,$6,$7,'active',1)`,
		f.bindingID, f.appID, f.envID, f.accountID, uuid.New(), uuid.New(), uuid.New())
	if err != nil {
		panic(err)
	}
}

func (f *gameEventFixture) insertChatMappingAndBindingChat() {
	chatID := uuid.New()
	_, err := f.store.CreateResourceMapping(ctx0, ResourceMappingInput{
		ApplicationID: f.appID, EnvironmentID: f.envID, OperationID: uuid.New(),
		ResourceKind: "chat", ExternalKey: "t51-chat-key", ResourceID: chatID, ChatID: chatID,
		ChatOperationID: uuid.New(), ChatRequestHash: "sha256:" + strings.Repeat("0", 64)})
	if err != nil {
		panic(err)
	}
	f.chatID = chatID
	_, err = f.store.Pool.Exec(ctx0, `INSERT INTO game_resource_binding_chats
		(application_id, environment_id, binding_id, chat_id, roster_revision, status, lease_expires_at)
		VALUES ($1,$2,$3,$4,1,'active',clock_timestamp() + interval '600 seconds')`,
		f.appID, f.envID, f.bindingID, chatID)
	if err != nil {
		panic(err)
	}
}

// insertCharacterBinding adds an active character binding owned by accountID.
func (f *gameEventFixture) insertCharacterBinding(accountID uuid.UUID) uuid.UUID {
	characterID := uuid.New()
	_, err := f.store.Pool.Exec(ctx0, `INSERT INTO player_bindings
		(binding_id, application_id, environment_id, provider, provider_subject_digest,
		 account_id, actor_id, profile_id, device_id, status, authority_revision)
		VALUES ($1::uuid,$2,$3,'steam','hmac-sha256-v1:current:'||repeat('b',32)||substr(replace($1::text,'-',''),1,32),$4,$5,$6,$7,'active',1)`,
		characterID, f.appID, f.envID, accountID, uuid.New(), uuid.New(), uuid.New())
	if err != nil {
		panic(err)
	}
	return characterID
}

// canonicalBody builds the exact JCS serialization for schema v1 (keys sorted
// by UTF-16 code unit order; here plain ASCII ordering).
func (f *gameEventFixture) canonicalBody(t *testing.T, eventID uuid.UUID, expiresAt string, chatArm bool, characterID string) []byte {
	t.Helper()
	occurred := gameEventTestNow.Add(-time.Minute).UTC().Format(time.RFC3339)
	expiry := expiresAt
	if expiry == "" {
		expiry = gameEventTestNow.Add(time.Hour).UTC().Format(time.RFC3339)
	}
	recipientField := "binding_id"
	recipientID := f.bindingID.String()
	if chatArm {
		recipientField = "chat_id"
		recipientID = f.chatID.String()
	}
	var b strings.Builder
	b.WriteString("{")
	if characterID != "" {
		b.WriteString(`"character_binding_id":"` + characterID + `",`)
	}
	b.WriteString(`"event_id":"` + eventID.String() +
		`","event_type":"creature.discovered","expires_at":"` + expiry +
		`","fallback_text":"A creature was discovered.","installation_id":"` + f.installationID.String() +
		`","occurred_at":"` + occurred + `","recipient":{"` + recipientField + `":"` + recipientID +
		`"},"schema_version":1,"state_version":"encounter-42:v3"}`)
	raw := []byte(b.String())
	canonical, err := gameEventCanonicalJSON(raw)
	require.NoError(t, err)
	require.Equal(t, string(canonical), string(raw))
	return raw
}

func (f *gameEventFixture) sign(t *testing.T, body []byte, nonce uuid.UUID, timestamp time.Time) string {
	t.Helper()
	hash := sha256.Sum256(body)
	input := "v1\nPOST\n" + gameEventIngressPath + "\n" +
		strconv.FormatInt(timestamp.Unix(), 10) + "\n" + f.credentialID.String() + "\n" +
		nonce.String() + "\n" + hex.EncodeToString(hash[:])
	mac := hmac.New(sha256.New, f.secret)
	_, _ = mac.Write([]byte(input))
	return "v1=" + hex.EncodeToString(mac.Sum(nil))
}

func (f *gameEventFixture) ingressFor(t *testing.T, eventID uuid.UUID, body []byte, nonce uuid.UUID,
	timestamp time.Time, idempotency string) GameEventIngress {
	t.Helper()
	return GameEventIngress{
		Method: "POST", RawPath: gameEventIngressPath,
		KeyID: f.credentialID.String(), Timestamp: strconv.FormatInt(timestamp.Unix(), 10),
		Nonce: nonce.String(), Signature: f.sign(t, body, nonce, timestamp),
		IdempotencyKey: idempotency, Body: body, Secret: f.secret,
	}
}

func (f *gameEventFixture) accept(t *testing.T, ctx context.Context, eventID uuid.UUID) GameEventIntake {
	t.Helper()
	body := f.canonicalBody(t, eventID, "", false, "")
	intake, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	return intake
}

func gameEventCount(t *testing.T, pool *pgxpool.Pool, ctx context.Context, query string, args ...any) int {
	t.Helper()
	var count int
	require.NoError(t, pool.QueryRow(ctx, query, args...).Scan(&count))
	return count
}

// gameEventOperationState reports status, message ID, outbox row count, and
// whether a publication remains pending (published_at IS NULL).
func gameEventOperationState(t *testing.T, pool *pgxpool.Pool, ctx context.Context, eventID uuid.UUID) (string, *uuid.UUID, int, bool) {
	t.Helper()
	var status string
	var messageID *uuid.UUID
	var pending bool
	err := pool.QueryRow(ctx, `SELECT op.status, op.message_id,
		EXISTS(SELECT 1 FROM game_event_publication_outbox o
			WHERE o.application_id=op.application_id AND o.environment_id=op.environment_id
			AND o.event_id=op.event_id AND o.published_at IS NULL)
		FROM game_event_operations op WHERE op.event_id=$1`, eventID).
		Scan(&status, &messageID, &pending)
	require.NoError(t, err)
	outboxRows := 0
	require.NoError(t, pool.QueryRow(ctx, `SELECT count(*) FROM game_event_publication_outbox
		WHERE event_id=$1`, eventID).Scan(&outboxRows))
	return status, messageID, outboxRows, pending
}

func TestT51GameEventIntakeQueuesOnceAndReplaysInertly(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	body := f.canonicalBody(t, eventID, "", false, "")
	nonce := uuid.New()
	ingress := f.ingressFor(t, eventID, body, nonce, gameEventTestNow, eventID.String())
	intake, err := f.store.AcceptGameEvent(ctx, f.principal, ingress)
	require.NoError(t, err)
	require.False(t, intake.Replayed)
	require.Equal(t, "queued", intake.Status)
	require.Equal(t, eventID, intake.EventID)
	require.Len(t, intake.PayloadHash, 64)
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_publication_outbox`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`))

	// Exact retry (same credential/nonce/event/hash) is inert: same operation,
	// no second event, no second outbox row.
	replay, err := f.store.AcceptGameEvent(ctx, f.principal, ingress)
	require.NoError(t, err)
	require.True(t, replay.Replayed)
	require.Equal(t, intake.OperationID, replay.OperationID)
	require.Equal(t, "queued", replay.Status)
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_publication_outbox`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`))

	// Fresh nonce with the same event ID and hash returns the saved operation.
	replay, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	require.True(t, replay.Replayed)
	require.Equal(t, intake.OperationID, replay.OperationID)
	require.Equal(t, 2, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`))

	// Same event ID with a different hash conflicts before publication, and
	// the rolled-back transaction leaves no nonce row behind.
	conflictBody := []byte(strings.Replace(string(body),
		`"fallback_text":"A creature was discovered."`,
		`"fallback_text":"Different canonical text."`, 1))
	nonceCount := gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`)
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, conflictBody, uuid.New(), gameEventTestNow, eventID.String()))
	require.ErrorIs(t, err, ErrGameEventIDConflict)
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_publication_outbox`))
	require.Equal(t, nonceCount, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`))
}

func TestT51NonceReuseAndIdempotencyDenialsLeaveZeroWrites(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	first := uuid.New()
	firstNonce := uuid.New()
	firstBody := f.canonicalBody(t, first, "", false, "")
	_, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, first, firstBody, firstNonce, gameEventTestNow, first.String()))
	require.NoError(t, err)

	// The same credential/nonce with another event or hash returns
	// EVENT_NONCE_REUSE and commits nothing.
	second := uuid.New()
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, second, f.canonicalBody(t, second, "", false, ""), firstNonce,
			gameEventTestNow, second.String()))
	require.ErrorIs(t, err, ErrGameEventNonceReuse)
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_publication_outbox`))
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_nonce_replays`))

	// Idempotency-Key must equal the body event_id.
	eventID := uuid.New()
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, f.canonicalBody(t, eventID, "", false, ""), uuid.New(),
			gameEventTestNow, uuid.NewString()))
	require.ErrorIs(t, err, ErrGameEventInvalid)

	// A stale signature beyond the ±300s window is rejected before any write.
	eventID = uuid.New()
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, f.canonicalBody(t, eventID, "", false, ""), uuid.New(),
			gameEventTestNow.Add(-301*time.Second), eventID.String()))
	require.ErrorIs(t, err, ErrGameEventInvalid)
	require.Equal(t, 0, gameEventCount(t, f.store.Pool, ctx,
		`SELECT count(*) FROM game_event_nonce_replays WHERE event_id=$1`, eventID))

	// A tampered MAC over canonical bytes fails constant-time comparison.
	eventID = uuid.New()
	ingress := f.ingressFor(t, eventID, f.canonicalBody(t, eventID, "", false, ""), uuid.New(),
		gameEventTestNow, eventID.String())
	ingress.Signature = "v1=" + strings.Repeat("0", 64)
	_, err = f.store.AcceptGameEvent(ctx, f.principal, ingress)
	require.ErrorIs(t, err, ErrGameEventInvalid)
	require.Equal(t, 1, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))
}

func TestT51AuthorityDenialsAndExpiredIntake(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)

	// Unknown installation fails closed with no rows written.
	eventID := uuid.New()
	body := f.canonicalBody(t, eventID, "", false, "")
	body = []byte(strings.Replace(string(body), f.installationID.String(), uuid.NewString(), 1))
	_, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.ErrorIs(t, err, ErrGameEventAuthority)
	require.Equal(t, 0, gameEventCount(t, f.store.Pool, ctx, `SELECT count(*) FROM game_event_operations`))

	// Unmapped recipient binding is denied.
	eventID = uuid.New()
	body = f.canonicalBody(t, eventID, "", false, "")
	body = []byte(strings.Replace(string(body), f.bindingID.String(), uuid.NewString(), 1))
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.ErrorIs(t, err, ErrGameEventAuthority)

	// A foreign character binding (other account, not in the resolved chat)
	// is denied even though the recipient binding itself is valid.
	foreignCharacter := f.insertCharacterBinding(uuid.New())
	eventID = uuid.New()
	body = f.canonicalBody(t, eventID, "", false, foreignCharacter.String())
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.ErrorIs(t, err, ErrGameEventAuthority)

	// The same character under the recipient account is permitted.
	ownedCharacter := f.insertCharacterBinding(f.accountID)
	eventID = uuid.New()
	body = f.canonicalBody(t, eventID, "", false, ownedCharacter.String())
	intake, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	require.Equal(t, "queued", intake.Status)

	// A chat-armed recipient resolves through the active mapping.
	eventID = uuid.New()
	body = f.canonicalBody(t, eventID, "", true, "")
	intake, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	require.Equal(t, "queued", intake.Status)

	// An event expired at intake stores the terminal tombstone and no
	// publication outbox row.
	expiredID := uuid.New()
	body = f.canonicalBody(t, expiredID, gameEventTestNow.Format(time.RFC3339), false, "")
	intake, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, expiredID, body, uuid.New(), gameEventTestNow, expiredID.String()))
	require.NoError(t, err)
	require.False(t, intake.Replayed)
	require.Equal(t, "expired", intake.Status)
	status, _, outboxRows, _ := gameEventOperationState(t, f.store.Pool, ctx, expiredID)
	require.Equal(t, "expired", status)
	require.Equal(t, 0, outboxRows)
}

func TestT51ClaimLeasesOnceAndCompleteFencesLease(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	body := f.canonicalBody(t, eventID, "", false, "")
	intake := f.accept(t, ctx, eventID)
	require.Equal(t, "queued", intake.Status)

	claims, err := f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 1)
	claim := claims[0]
	require.Equal(t, eventID, claim.EventID)
	require.Equal(t, intake.OperationID, claim.OperationID)
	require.Equal(t, f.botID, claim.BotID)
	require.Equal(t, f.chatID, claim.ChatID)
	require.Equal(t, int64(1), claim.AuthorityRevision)
	require.Equal(t, gameEventClientMessageID(f.appID, f.envID, eventID), claim.ClientMessageID)
	require.Equal(t, body, claim.CanonicalPayload)
	require.Equal(t, intake.PayloadHash, hex.EncodeToString(claim.PayloadHash))
	require.NotEqual(t, uuid.Nil, claim.LeaseToken)
	require.Equal(t, 1, claim.Attempts)
	status, _, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "processing", status)
	require.True(t, pending)

	// The live lease blocks any second concurrent claim.
	claims, err = f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 0)

	// A stale lease token never applies an outcome.
	err = f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
		uuid.New(), GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: uuid.New()})
	require.ErrorIs(t, err, ErrIdempotencyConflict)

	messageID := uuid.New()
	require.NoError(t, f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
		claim.LeaseToken, GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: messageID}))
	status, saved, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "succeeded", status)
	require.NotNil(t, saved)
	require.Equal(t, messageID, *saved)
	require.False(t, pending)

	// Replaying the same terminal outcome is an ACK no-op; claims find nothing.
	require.NoError(t, f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
		claim.LeaseToken, GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: messageID}))
	claims, err = f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 0)
}

func TestT51RevokedAuthorityCancelsBeforeDispatch(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	f.accept(t, ctx, eventID)

	// Installation revoke between intake and dispatch cancels with a safe
	// reason; the row never reaches the publisher.
	_, err := f.store.Pool.Exec(ctx, `UPDATE installations SET status='revoked' WHERE id=$1`, f.installationID)
	require.NoError(t, err)
	claims, err := f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 0)
	status, messageID, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "cancelled", status)
	require.Nil(t, messageID)
	require.False(t, pending)

	// A revoked binding relation blocks the next attempt for another event.
	second := uuid.New()
	_, err = f.store.Pool.Exec(ctx, `UPDATE installations SET status='active' WHERE id=$1`, f.installationID)
	require.NoError(t, err)
	f.accept(t, ctx, second)
	_, err = f.store.Pool.Exec(ctx, `UPDATE game_resource_binding_chats SET status='revoked'
		WHERE application_id=$1 AND environment_id=$2 AND binding_id=$3`, f.appID, f.envID, f.bindingID)
	require.NoError(t, err)
	claims, err = f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 0)
	status, _, _, pending = gameEventOperationState(t, f.store.Pool, ctx, second)
	require.Equal(t, "cancelled", status)
	require.False(t, pending)
}

func TestT51ExpiredWhileQueuedBecomesTerminalWithoutDispatch(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	body := f.canonicalBody(t, eventID, gameEventTestNow.Add(time.Hour).UTC().Format(time.RFC3339), false, "")
	_, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	gameEventTestNow = gameEventTestNow.Add(2 * time.Hour)
	claims, err := f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 0)
	status, messageID, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "expired", status)
	require.Nil(t, messageID)
	require.False(t, pending)
}

// gameEventFakePublisher implements the seam against the real claim/complete
// store methods without any gRPC transport.
type gameEventFakePublisher struct {
	calls  int
	claim  GameEventPublicationClaim
	err    error
	result GameEventPublicationResult
}

func (p *gameEventFakePublisher) PublishGameEvent(_ context.Context, claim GameEventPublicationClaim) (GameEventPublicationResult, error) {
	p.calls++
	p.claim = claim
	if p.err != nil {
		return GameEventPublicationResult{}, p.err
	}
	return p.result, nil
}

func TestT51WorkerDispatchThroughPublisherSeam(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	f.accept(t, ctx, eventID)

	// A nil seam never touches the queue: intake-only leaves the row pending.
	unwired := NewGameEventOrchestrator(f.store)
	require.NoError(t, unwired.PublishGameEventClaims(ctx))
	_, _, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.True(t, pending)

	messageID := uuid.New()
	publisher := &gameEventFakePublisher{result: GameEventPublicationResult{
		GRPCCode: "OK", Published: true, MessageID: messageID}}
	orchestrator := NewGameEventOrchestrator(f.store)
	orchestrator.Publisher = publisher
	require.NoError(t, orchestrator.PublishGameEventClaims(ctx))
	require.Equal(t, 1, publisher.calls)
	require.Equal(t, eventID, publisher.claim.EventID)
	require.Equal(t, f.botID, publisher.claim.BotID)
	require.Equal(t, f.chatID, publisher.claim.ChatID)
	require.NotEmpty(t, publisher.claim.CanonicalPayload)
	status, saved, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "succeeded", status)
	require.NotNil(t, saved)
	require.Equal(t, messageID, *saved)
	require.False(t, pending)

	// A transport error is ambiguous: the frozen mapping requeues the row.
	second := uuid.New()
	f.accept(t, ctx, second)
	publisher.err = errors.New("transport lost")
	require.NoError(t, orchestrator.PublishGameEventClaims(ctx))
	require.Equal(t, 2, publisher.calls)
	status, saved, _, pending = gameEventOperationState(t, f.store.Pool, ctx, second)
	require.Equal(t, "queued", status)
	require.Nil(t, saved)
	require.True(t, pending)
}

// gameEventClaimEvent leases the queue until the wanted event surfaces. Other
// (older) rows in the same database may claim-and-lease alongside it, so tests
// assert only their own event's claim instead of batch sizes.
func gameEventClaimEvent(t *testing.T, store *Store, ctx context.Context, eventID uuid.UUID) GameEventPublicationClaim {
	t.Helper()
	for round := 0; round < 3; round++ {
		claims, err := store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
		require.NoError(t, err)
		for _, claim := range claims {
			if claim.EventID == eventID {
				return claim
			}
		}
	}
	t.Fatalf("event %s never became claimable", eventID)
	return GameEventPublicationClaim{}
}

func TestT51RetryableAndBlockedOutcomesReschedule(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	cases := []struct {
		name     string
		code     string
		hint     string
		minDelay string
	}{
		{"hint_above_local", "UNAVAILABLE", "5000", "4 seconds"},
		{"garbage_hint_uses_local", "UNAVAILABLE", "05", "500 milliseconds"},
		{"blocked_five_minutes", "UNIMPLEMENTED", "", "4 minutes 55 seconds"},
	}
	for _, item := range cases {
		t.Run(item.name, func(t *testing.T) {
			eventID := uuid.New()
			f.accept(t, ctx, eventID)
			claim := gameEventClaimEvent(t, f.store, ctx, eventID)
			require.NoError(t, f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
				claim.LeaseToken, GameEventPublicationResult{GRPCCode: item.code, RetryHint: item.hint}))
			status, _, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
			require.Equal(t, "queued", status)
			require.True(t, pending)
			var due bool
			require.NoError(t, f.store.Pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1
				FROM game_event_publication_outbox
				WHERE event_id=$1 AND lease_token IS NULL AND lease_expires_at IS NULL
				AND next_attempt_at > clock_timestamp() + interval '`+item.minDelay+`')`, eventID).Scan(&due))
			require.True(t, due)
		})
	}
}

func TestT51TerminalOutcomeMapping(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	cases := []struct {
		code   string
		status string
	}{
		{"ALREADY_EXISTS", "reconciliation_required"},
		{"PERMISSION_DENIED", "cancelled"},
		{"NOT_FOUND", "cancelled"},
		{"INVALID_ARGUMENT", "reconciliation_required"},
		{"FAILED_PRECONDITION", "reconciliation_required"},
		{"OUT_OF_RANGE", "reconciliation_required"},
		{"DATA_LOSS", "reconciliation_required"},
		{"OK_UNDECLARED_COMBINATION", "reconciliation_required"},
	}
	for _, item := range cases {
		t.Run(item.code, func(t *testing.T) {
			eventID := uuid.New()
			f.accept(t, ctx, eventID)
			claim := gameEventClaimEvent(t, f.store, ctx, eventID)
			code := item.code
			result := GameEventPublicationResult{GRPCCode: code}
			if code == "OK_UNDECLARED_COMBINATION" {
				result = GameEventPublicationResult{GRPCCode: "OK", Expired: true, MessageID: uuid.New()}
			}
			require.NoError(t, f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
				claim.LeaseToken, result))
			status, messageID, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
			require.Equal(t, item.status, status)
			require.Nil(t, messageID)
			require.False(t, pending)
		})
	}
}

func TestT51StaleLeaseCompleteKeepsRowAndErrors(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	f.accept(t, ctx, eventID)
	claims, err := f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 1)
	// Another process took over the lease fence; the old token must not write.
	_, err = f.store.Pool.Exec(ctx, `UPDATE game_event_publication_outbox
		SET lease_token=$4, lease_expires_at=clock_timestamp() + interval '30 seconds'
		WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`,
		f.appID, f.envID, eventID, uuid.New())
	require.NoError(t, err)
	err = f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
		claims[0].LeaseToken, GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: uuid.New()})
	require.ErrorIs(t, err, ErrIdempotencyConflict)
	status, messageID, _, pending := gameEventOperationState(t, f.store.Pool, ctx, eventID)
	require.Equal(t, "processing", status)
	require.Nil(t, messageID)
	require.True(t, pending)
}

// Exact retries must keep returning the saved operation (and its terminal
// status) even after installation/binding authority was revoked afterwards;
// only credentials are revalidated for replays, never recipient liveness.
func TestT51ReplaySurvivesAuthorityRevoke(t *testing.T) {
	ctx := context.Background()
	f := newGameEventFixture(t, ctx)
	eventID := uuid.New()
	body := f.canonicalBody(t, eventID, "", false, "")
	firstNonce := uuid.New()
	intake, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, firstNonce, gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	claims, err := f.store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	require.NoError(t, err)
	require.Len(t, claims, 1)
	messageID := uuid.New()
	require.NoError(t, f.store.CompleteGameEventPublication(ctx, f.appID, f.envID, eventID,
		claims[0].LeaseToken, GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: messageID}))

	// Authority disappears after publication; the game server's transport
	// retry (fresh nonce, same event/hash) must still see the succeeded receipt.
	_, err = f.store.Pool.Exec(ctx, `UPDATE installations SET status='revoked' WHERE id=$1`, f.installationID)
	require.NoError(t, err)
	replay, err := f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, eventID, body, uuid.New(), gameEventTestNow, eventID.String()))
	require.NoError(t, err)
	require.True(t, replay.Replayed)
	require.Equal(t, intake.OperationID, replay.OperationID)
	require.Equal(t, "succeeded", replay.Status)

	// A NEW event under the same revoked installation is still denied.
	fresh := uuid.New()
	_, err = f.store.AcceptGameEvent(ctx, f.principal,
		f.ingressFor(t, fresh, f.canonicalBody(t, fresh, "", false, ""), uuid.New(),
			gameEventTestNow, fresh.String()))
	require.ErrorIs(t, err, ErrGameEventAuthority)
}

func TestT51PublicationDecisionMappingIsPureAndFrozen(t *testing.T) {
	messageID := uuid.New()
	cases := []struct {
		name     string
		result   GameEventPublicationResult
		attempts int
		status   string
		terminal bool
		delay    time.Duration
		message  *uuid.UUID
	}{
		{"ok_published", GameEventPublicationResult{GRPCCode: "OK", Published: true, MessageID: messageID}, 1, "succeeded", true, 0, &messageID},
		{"ok_expired", GameEventPublicationResult{GRPCCode: "OK", Expired: true}, 1, "expired", true, 0, nil},
		{"ok_published_without_message_is_not_success", GameEventPublicationResult{GRPCCode: "OK", Published: true}, 1, "reconciliation_required", true, 0, nil},
		{"ok_expired_with_message_is_invalid", GameEventPublicationResult{GRPCCode: "OK", Expired: true, Published: true, MessageID: messageID}, 1, "reconciliation_required", true, 0, nil},
		{"ok_unspecified_never_success", GameEventPublicationResult{GRPCCode: "OK"}, 1, "reconciliation_required", true, 0, nil},
		{"unavailable_local", GameEventPublicationResult{GRPCCode: "UNAVAILABLE"}, 1, "queued", false, time.Second, nil},
		{"deadline_local", GameEventPublicationResult{GRPCCode: "DEADLINE_EXCEEDED"}, 2, "queued", false, 5 * time.Second, nil},
		{"exhausted_local", GameEventPublicationResult{GRPCCode: "RESOURCE_EXHAUSTED"}, 3, "queued", false, 30 * time.Second, nil},
		{"aborted_capped", GameEventPublicationResult{GRPCCode: "ABORTED"}, 4, "queued", false, 5 * time.Minute, nil},
		{"internal_capped_forever", GameEventPublicationResult{GRPCCode: "INTERNAL"}, 999, "queued", false, 5 * time.Minute, nil},
		{"unknown_code_local", GameEventPublicationResult{GRPCCode: "UNKNOWN"}, 1, "queued", false, time.Second, nil},
		{"cancelled_is_ambiguous_retry", GameEventPublicationResult{GRPCCode: "CANCELLED"}, 1, "queued", false, time.Second, nil},
		{"hint_zero_allowed", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "0"}, 2, "queued", false, 5 * time.Second, nil},
		{"hint_above_local_wins", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "300000"}, 1, "queued", false, 5 * time.Minute, nil},
		{"hint_below_local_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "100"}, 3, "queued", false, 30 * time.Second, nil},
		{"hint_over_cap_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "300001"}, 2, "queued", false, 5 * time.Second, nil},
		{"hint_sign_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "+1000"}, 2, "queued", false, 5 * time.Second, nil},
		{"hint_space_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "1000 "}, 2, "queued", false, 5 * time.Second, nil},
		{"hint_leading_zero_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "01000"}, 2, "queued", false, 5 * time.Second, nil},
		{"hint_words_ignored", GameEventPublicationResult{GRPCCode: "UNAVAILABLE", RetryHint: "soon"}, 2, "queued", false, 5 * time.Second, nil},
		{"unauthenticated_blocks_five_minutes", GameEventPublicationResult{GRPCCode: "UNAUTHENTICATED"}, 1, "queued", false, 5 * time.Minute, nil},
		{"unimplemented_blocks_five_minutes", GameEventPublicationResult{GRPCCode: "UNIMPLEMENTED"}, 1, "queued", false, 5 * time.Minute, nil},
		{"already_exists_never_success", GameEventPublicationResult{GRPCCode: "ALREADY_EXISTS"}, 1, "reconciliation_required", true, 0, nil},
		{"permission_denied_cancelled", GameEventPublicationResult{GRPCCode: "PERMISSION_DENIED"}, 1, "cancelled", true, 0, nil},
		{"not_found_cancelled", GameEventPublicationResult{GRPCCode: "NOT_FOUND"}, 1, "cancelled", true, 0, nil},
		{"invalid_argument_reconciles", GameEventPublicationResult{GRPCCode: "INVALID_ARGUMENT"}, 1, "reconciliation_required", true, 0, nil},
		{"empty_code_reconciles", GameEventPublicationResult{}, 1, "reconciliation_required", true, 0, nil},
	}
	for _, item := range cases {
		t.Run(item.name, func(t *testing.T) {
			decision := GameEventPublicationDecision(item.result, item.attempts)
			require.Equal(t, item.status, decision.Status)
			require.Equal(t, item.terminal, decision.Terminal)
			require.Equal(t, item.delay, decision.RetryDelay)
			if item.message == nil {
				require.Nil(t, decision.MessageID)
			} else {
				require.NotNil(t, decision.MessageID)
				require.Equal(t, *item.message, *decision.MessageID)
			}
		})
	}
}

func TestT51CanonicalizationVectors(t *testing.T) {
	// Sorted-key equality and shortest integer forms.
	canonical, err := gameEventCanonicalJSON([]byte(`{"b":1,"a":"x"}`))
	require.NoError(t, err)
	require.Equal(t, `{"a":"x","b":1}`, string(canonical))

	// Duplicate keys inside one object are rejected.
	_, err = gameEventCanonicalJSON([]byte(`{"a":1,"a":2}`))
	require.ErrorIs(t, err, ErrGameEventInvalid)

	// Trailing data and BOM are rejected before any byte comparison.
	_, err = gameEventCanonicalJSON([]byte(`{}{}`))
	require.ErrorIs(t, err, ErrGameEventInvalid)
	_, err = gameEventCanonicalJSON(append([]byte{0xef, 0xbb, 0xbf}, []byte(`{}`)...))
	require.ErrorIs(t, err, ErrGameEventInvalid)

	// RFC 8785 normalizes 1.0/1e2 to "1"/"100": raw bytes would differ, so
	// gameEventParseBody rejects them while canonicalization succeeds. The
	// leading-zero form is not valid JSON at all.
	for _, number := range []string{"1.0", "1e2"} {
		normalized, err := gameEventCanonicalJSON([]byte(`{"schema_version":` + number + `}`))
		require.NoError(t, err)
		require.NotEqual(t, `{"schema_version":`+number+`}`, string(normalized))
	}
	_, err = gameEventCanonicalJSON([]byte(`{"schema_version":01}`))
	require.ErrorIs(t, err, ErrGameEventInvalid)

	// Alternate escapes are re-serialized lowercase; equality then fails.
	escapes, err := gameEventCanonicalJSON([]byte(`{"a":"\u001F"}`))
	require.NoError(t, err)
	require.Equal(t, `{"a":"\u001f"}`, string(escapes))

	// A full valid schema-v1 body parses and equals its canonical form.
	valid := `{"event_id":"00000000-0000-4000-8000-000000000001","event_type":"creature.discovered",` +
		`"expires_at":"2027-06-01T01:00:00Z","fallback_text":"A creature was discovered.",` +
		`"installation_id":"00000000-0000-4000-8000-000000000002",` +
		`"occurred_at":"2027-06-01T00:00:00Z","recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"},` +
		`"schema_version":1,"state_version":"encounter-42:v3"}`
	body, canonical, err := gameEventParseBody([]byte(valid))
	require.NoError(t, err)
	require.Equal(t, valid, string(canonical))
	require.Equal(t, "creature.discovered", body.EventType)

	denied := []string{
		strings.Replace(valid, `"schema_version":1`, `"schema_version":2`, 1),
		strings.Replace(valid, `"schema_version":1`, `"schema_version":1,"card":{}`, 1),
		strings.Replace(valid, `"event_type":"creature.discovered"`, `"event_type":"Creature.Discovered"`, 1),
		strings.Replace(valid, `"event_type":"creature.discovered"`, `"event_type":"dots.."`, 1),
		strings.Replace(valid, `"recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"}`,
			`"recipient":{"binding_id":"00000000-0000-4000-8000-000000000003","chat_id":"00000000-0000-4000-8000-000000000004"}`, 1),
		strings.Replace(valid, `"recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"}`, `"recipient":{}`, 1),
		strings.Replace(valid, `"expires_at":"2027-06-01T01:00:00Z"`, `"expires_at":"2027-06-01T00:00:00Z"`, 1),
		strings.Replace(valid, `"fallback_text":"A creature was discovered."`, `"fallback_text":""`, 1),
		strings.Replace(valid, `"recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"}`,
			`"recipient":{"binding_id":"00000000-0000-4000-8000-00000000000A"}`, 1),
		strings.Replace(valid, `"occurred_at":"2027-06-01T00:00:00Z"`, `"occurred_at":"2027-06-01T03:00:00Z"`, 1),
		strings.Replace(valid, `"state_version":"encounter-42:v3"`, `"state_version":"`+strings.Repeat("v", 129)+`"`, 1),
		`{"a":1} ` + valid[1:],
	}
	for index, raw := range denied {
		_, _, err := gameEventParseBody([]byte(raw))
		require.ErrorIs(t, err, ErrGameEventInvalid, "denied vector %d", index)
	}

	// expires_at equal to occurred_at violates the strict "later than" order.
	boundary := strings.Replace(valid, `"expires_at":"2027-06-01T01:00:00Z"`, `"expires_at":"2027-06-01T00:00:00Z"`, 1)
	_, _, err = gameEventParseBody([]byte(boundary))
	require.ErrorIs(t, err, ErrGameEventInvalid)

	// The chat arm parses as the alternate recipient selection.
	chatArm := strings.Replace(valid, `"recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"}`,
		`"recipient":{"chat_id":"00000000-0000-4000-8000-000000000004"}`, 1)
	body, _, err = gameEventParseBody([]byte(chatArm))
	require.NoError(t, err)
	require.Equal(t, "00000000-0000-4000-8000-000000000004", body.Recipient.ChatID)

	// client_message_id is UUIDv5 over the exact documented URL name.
	app, env, event := uuid.New(), uuid.New(), uuid.New()
	stable := gameEventClientMessageID(app, env, event)
	require.Equal(t, stable, gameEventClientMessageID(app, env, event))
	require.NotEqual(t, stable, gameEventClientMessageID(app, env, uuid.New()))
	require.Equal(t, uuid.NewSHA1(uuid.NameSpaceURL, []byte(fmt.Sprintf(
		"https://voice.app/game-events/v1/%s/%s/%s", app, env, event))), stable)
}
