package registry

// T51 signed game-event intake and the durable publication outbox. The ingress
// envelope follows docs/architecture/game-integration-api.md section T51: the
// canonical HMAC input carries method, exact path, timestamp, credential ID,
// nonce and body digest. Intake is one transaction: denied or conflicting
// requests roll back and leave no event, outbox, or nonce row behind.
// Claim/lease/ACK mirrors internal/registry/session_outbox.go.

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const (
	gameEventIngressPath   = "/api/v1/game-integrations/events"
	gameEventContentType   = "application/vnd.voice.game-event+json;version=1"
	gameEventWriteScope    = "game.events.write"
	gameEventSchemaVersion = 1
	gameEventMaxBodyBytes  = 16 << 10
	gameEventClockSkew     = 300
	gameEventLeaseDuration = 30 * time.Second
	gameEventClaimBatch    = 32
	gameEventWorkerTick    = 250 * time.Millisecond
	gameEventMaxRetryMS    = 300000
	gameEventMaxFallback   = 4000
	gameEventMaxStateVer   = 128
	gameEventMaxEventType  = 128
)

// GameEventMaxBodyBytes is the frozen T51 ingress cap (16 KiB) shared by the
// HTTP body reader and the registry canonicalization check.
const GameEventMaxBodyBytes = gameEventMaxBodyBytes

var (
	ErrGameEventInvalid      = errors.New("invalid game event")
	ErrGameEventAuthority    = errors.New("game event authority denied")
	ErrGameEventIdConflict   = errors.New("game event ID conflicts with a different payload")
	ErrGameEventNonceReuse   = errors.New("game event nonce was reused with a different event")
	ErrGameEventStoreUnwired = errors.New("game event store is not configured")
	ErrGameEventStateCorrupt = errors.New("game event stored state is inconsistent")
)

// GameEventIngress carries the exact authenticated envelope bytes to the
// intake store. The handler performs only header-shape checks; canonical
// JSON, MAC, schema, and authority validation all happen here so the stored
// digest and the verified bytes can never drift apart.
type GameEventIngress struct {
	Method         string
	RawPath        string
	RawQuery       string
	Fragment       string
	KeyID          string
	Timestamp      string
	Nonce          string
	Signature      string
	IdempotencyKey string
	Body           []byte
	Secret         []byte // raw 32-byte service credential secret from the bearer
}

// GameEventIntake is the public durable receipt for one accepted event.
// Replayed is true when the event identity already existed; the HTTP layer
// answers those with 200 instead of 202.
type GameEventIntake struct {
	Replayed    bool      `json:"-"`
	OperationID uuid.UUID `json:"operation_id"`
	EventID     uuid.UUID `json:"event_id"`
	Status      string    `json:"status"`
	PayloadHash string    `json:"payload_hash"`
}

// GameEventPublicationResult is what one Bot PublishGameEvent attempt returned.
// The Publisher seam (game_event_worker.go) fills it; tests may build it
// directly against the exported mapping function.
type GameEventPublicationResult struct {
	GRPCCode  string
	Published bool
	Expired   bool
	MessageID uuid.UUID
	RetryHint string // raw voice-retry-delay-ms trailing metadata, empty when absent
}

// GameEventPublicationClaim is one leased outbox row plus the immutable intent
// needed to (re)dispatch it. Retries always reuse these exact values.
type GameEventPublicationClaim struct {
	ApplicationID     uuid.UUID
	EnvironmentID     uuid.UUID
	EventID           uuid.UUID
	OperationID       uuid.UUID
	AppOwnerAccountID uuid.UUID
	InstallationID    uuid.UUID
	BotID             uuid.UUID
	ChatID            uuid.UUID
	ClientMessageID   uuid.UUID
	AuthorityRevision int64
	PayloadHash       []byte
	CanonicalPayload  []byte
	ExpiresAt         *time.Time
	LeaseToken        uuid.UUID
	LeaseExpiresAt    time.Time
	Attempts          int
}

// gameEventNonceRow is one stored ingress nonce replay record.
type gameEventNonceRow struct {
	eventID     uuid.UUID
	payloadHash []byte
}

// gameEventStoredOperation is the minimum operation state intake reads back.
type gameEventStoredOperation struct {
	operationID uuid.UUID
	status      string
	messageID   *uuid.UUID
	payloadHash []byte
}

func gameEventCanonicalUnixSeconds(value string) (int64, error) {
	if value == "" || (len(value) > 1 && value[0] == '0') {
		return 0, ErrGameEventInvalid
	}
	for _, char := range value {
		if char < '0' || char > '9' {
			return 0, ErrGameEventInvalid
		}
	}
	seconds, err := strconv.ParseInt(value, 10, 64)
	if err != nil || seconds < 0 || strconv.FormatInt(seconds, 10) != value {
		return 0, ErrGameEventInvalid
	}
	return seconds, nil
}

func gameEventWithinSkew(timestamp, now int64, maxSkew uint64) bool {
	if timestamp < 0 || now < 0 {
		return false
	}
	if timestamp >= now {
		return uint64(timestamp-now) <= maxSkew
	}
	return uint64(now-timestamp) <= maxSkew
}

func gameEventCanonicalUUID(value string) bool {
	if len(value) != 36 || value[8] != '-' || value[13] != '-' || value[18] != '-' || value[23] != '-' {
		return false
	}
	for index, char := range value {
		if index == 8 || index == 13 || index == 18 || index == 23 {
			continue
		}
		if (char < '0' || char > '9') && (char < 'a' || char > 'f') {
			return false
		}
	}
	return true
}

// gameEventCanonicalJSON mirrors internal/registry canonical JCS serialization:
// sorted-by-UTF-16 keys, shortest integer form, lowercase \u00xx escapes, and a
// single JSON document. Duplicate keys and trailing bytes are rejected here.
func gameEventCanonicalJSON(raw []byte) ([]byte, error) {
	if len(raw) == 0 || !utf8.Valid(raw) {
		return nil, ErrGameEventInvalid
	}
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	decoder.UseNumber()
	value, err := gameEventDecodeJSONValue(decoder)
	if err != nil {
		return nil, err
	}
	if _, err := decoder.Token(); err == nil {
		return nil, ErrGameEventInvalid
	} else if !errors.Is(err, io.EOF) {
		return nil, ErrGameEventInvalid
	}
	var output bytes.Buffer
	if err := gameEventAppendCanonicalJSON(&output, value); err != nil {
		return nil, err
	}
	return output.Bytes(), nil
}

func gameEventDecodeJSONValue(decoder *json.Decoder) (any, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, ErrGameEventInvalid
	}
	switch value := token.(type) {
	case json.Delim:
		switch value {
		case '{':
			object := map[string]any{}
			for decoder.More() {
				keyToken, err := decoder.Token()
				if err != nil {
					return nil, ErrGameEventInvalid
				}
				key, ok := keyToken.(string)
				if !ok {
					return nil, ErrGameEventInvalid
				}
				if _, exists := object[key]; exists {
					return nil, ErrGameEventInvalid
				}
				item, err := gameEventDecodeJSONValue(decoder)
				if err != nil {
					return nil, err
				}
				object[key] = item
			}
			if closing, err := decoder.Token(); err != nil || closing != json.Delim('}') {
				return nil, ErrGameEventInvalid
			}
			return object, nil
		case '[':
			array := []any{}
			for decoder.More() {
				item, err := gameEventDecodeJSONValue(decoder)
				if err != nil {
					return nil, err
				}
				array = append(array, item)
			}
			if closing, err := decoder.Token(); err != nil || closing != json.Delim(']') {
				return nil, ErrGameEventInvalid
			}
			return array, nil
		default:
			return nil, ErrGameEventInvalid
		}
	case json.Number, string, bool, nil:
		return value, nil
	default:
		return nil, ErrGameEventInvalid
	}
}

func gameEventAppendCanonicalJSON(output *bytes.Buffer, value any) error {
	switch item := value.(type) {
	case map[string]any:
		keys := make([]string, 0, len(item))
		for key := range item {
			keys = append(keys, key)
		}
		sort.Slice(keys, func(i, j int) bool { return gameEventUTF16Less(keys[i], keys[j]) })
		output.WriteByte('{')
		for index, key := range keys {
			if index != 0 {
				output.WriteByte(',')
			}
			if err := gameEventAppendJSONString(output, key); err != nil {
				return err
			}
			output.WriteByte(':')
			if err := gameEventAppendCanonicalJSON(output, item[key]); err != nil {
				return err
			}
		}
		output.WriteByte('}')
	case []any:
		output.WriteByte('[')
		for index, element := range item {
			if index != 0 {
				output.WriteByte(',')
			}
			if err := gameEventAppendCanonicalJSON(output, element); err != nil {
				return err
			}
		}
		output.WriteByte(']')
	case string:
		return gameEventAppendJSONString(output, item)
	case json.Number:
		return gameEventAppendCanonicalInteger(output, item.String())
	case bool:
		if item {
			output.WriteString("true")
		} else {
			output.WriteString("false")
		}
	case nil:
		output.WriteString("null")
	default:
		return ErrGameEventInvalid
	}
	return nil
}

func gameEventAppendCanonicalInteger(output *bytes.Buffer, number string) error {
	value, err := strconv.ParseFloat(number, 64)
	if err != nil || math.IsInf(value, 0) || math.IsNaN(value) || math.Trunc(value) != value ||
		math.Abs(value) > 9007199254740991 {
		return ErrGameEventInvalid
	}
	if value == 0 {
		output.WriteByte('0')
		return nil
	}
	output.WriteString(strconv.FormatFloat(value, 'f', 0, 64))
	return nil
}

func gameEventAppendJSONString(output *bytes.Buffer, value string) error {
	if !utf8.ValidString(value) {
		return ErrGameEventInvalid
	}
	output.WriteByte('"')
	for _, char := range value {
		switch char {
		case '"', '\\':
			output.WriteByte('\\')
			output.WriteRune(char)
		case '\b':
			output.WriteString(`\b`)
		case '\t':
			output.WriteString(`\t`)
		case '\n':
			output.WriteString(`\n`)
		case '\f':
			output.WriteString(`\f`)
		case '\r':
			output.WriteString(`\r`)
		default:
			if char < 0x20 {
				output.WriteString(`\u00`)
				output.WriteByte("0123456789abcdef"[byte(char)>>4])
				output.WriteByte("0123456789abcdef"[byte(char)&0x0f])
			} else {
				output.WriteRune(char)
			}
		}
	}
	output.WriteByte('"')
	return nil
}

func gameEventUTF16Less(left, right string) bool {
	leftUnits := utf16.Encode([]rune(left))
	rightUnits := utf16.Encode([]rune(right))
	limit := len(leftUnits)
	if len(rightUnits) < limit {
		limit = len(rightUnits)
	}
	for index := 0; index < limit; index++ {
		if leftUnits[index] != rightUnits[index] {
			return leftUnits[index] < rightUnits[index]
		}
	}
	return len(leftUnits) < len(rightUnits)
}

// gameEventBody is the frozen schema-version-1 event body. Unknown JSON fields
// are rejected before decode; recipient is exactly one of binding_id or chat_id.
type gameEventBody struct {
	EventID            string             `json:"event_id"`
	InstallationID     string             `json:"installation_id"`
	EventType          string             `json:"event_type"`
	OccurredAt         string             `json:"occurred_at"`
	ExpiresAt          *string            `json:"expires_at,omitempty"`
	Recipient          gameEventRecipient `json:"recipient"`
	SchemaVersion      json.Number        `json:"schema_version"`
	FallbackText       string             `json:"fallback_text"`
	CharacterBindingID *string            `json:"character_binding_id,omitempty"`
	StateVersion       *string            `json:"state_version,omitempty"`
}

type gameEventRecipient struct {
	BindingID string `json:"binding_id,omitempty"`
	ChatID    string `json:"chat_id,omitempty"`
}

func gameEventValidIngressPath(rawPath, rawQuery, fragment string) bool {
	if rawPath != gameEventIngressPath || rawQuery != "" || fragment != "" ||
		strings.ContainsAny(rawPath, "?#%\\") || !utf8.ValidString(rawPath) {
		return false
	}
	parsed, err := url.ParseRequestURI(rawPath)
	return err == nil && parsed.Path == gameEventIngressPath && parsed.RawQuery == "" && parsed.Fragment == ""
}

// gameEventParseBody canonicalizes the raw body, demands byte equality, then
// decodes the strict schema. The canonical bytes are what intake stores and
// what the MAC digests, so validation order keeps them identical.
func gameEventParseBody(raw []byte) (gameEventBody, []byte, error) {
	if len(raw) == 0 || len(raw) > gameEventMaxBodyBytes {
		return gameEventBody{}, nil, ErrGameEventInvalid
	}
	canonical, err := gameEventCanonicalJSON(raw)
	if err != nil || !hmacEqualBytes(canonical, raw) {
		return gameEventBody{}, nil, ErrGameEventInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(canonical))
	decoder.UseNumber()
	decoder.DisallowUnknownFields()
	var body gameEventBody
	if err := decoder.Decode(&body); err != nil {
		return gameEventBody{}, nil, ErrGameEventInvalid
	}
	if err := decoder.Decode(new(any)); !errors.Is(err, io.EOF) {
		return gameEventBody{}, nil, ErrGameEventInvalid
	}
	if err := gameEventValidateSchema(body); err != nil {
		return gameEventBody{}, nil, err
	}
	return body, canonical, nil
}

func gameEventValidateSchema(body gameEventBody) error {
	if body.SchemaVersion.String() != strconv.Itoa(gameEventSchemaVersion) {
		return ErrGameEventInvalid
	}
	for _, field := range []string{body.EventID, body.InstallationID} {
		if !gameEventCanonicalUUID(field) {
			return ErrGameEventInvalid
		}
	}
	if body.EventID == uuid.Nil.String() || body.InstallationID == uuid.Nil.String() {
		return ErrGameEventInvalid
	}
	if !gameEventValidEventType(body.EventType) {
		return ErrGameEventInvalid
	}
	occurredAt, err := gameEventParseCanonicalTime(body.OccurredAt)
	if err != nil {
		return err
	}
	if body.ExpiresAt != nil {
		expiresAt, err := gameEventParseCanonicalTime(*body.ExpiresAt)
		if err != nil || !expiresAt.After(occurredAt) {
			return ErrGameEventInvalid
		}
	}
	if body.FallbackText == "" || utf8.RuneCountInString(body.FallbackText) > gameEventMaxFallback ||
		strings.ContainsRune(body.FallbackText, 0) {
		return ErrGameEventInvalid
	}
	if body.StateVersion != nil && (utf8.RuneCountInString(*body.StateVersion) == 0 ||
		utf8.RuneCountInString(*body.StateVersion) > gameEventMaxStateVer) {
		return ErrGameEventInvalid
	}
	if body.CharacterBindingID != nil && !gameEventCanonicalUUID(*body.CharacterBindingID) {
		return ErrGameEventInvalid
	}
	bindingSet := body.Recipient.BindingID != ""
	chatSet := body.Recipient.ChatID != ""
	if bindingSet == chatSet {
		return ErrGameEventInvalid
	}
	if bindingSet && !gameEventCanonicalUUID(body.Recipient.BindingID) ||
		chatSet && !gameEventCanonicalUUID(body.Recipient.ChatID) {
		return ErrGameEventInvalid
	}
	return nil
}

// gameEventValidEventType accepts a lowercase dotted ASCII identifier of 1 to
// 128 bytes with nonempty [a-z0-9-] segments; it grants no authority.
func gameEventValidEventType(value string) bool {
	if value == "" || len(value) > gameEventMaxEventType {
		return false
	}
	segment := 0
	for index := 0; index < len(value); index++ {
		char := value[index]
		switch {
		case char == '.':
			if segment == 0 || index == len(value)-1 {
				return false
			}
			segment = 0
		case (char >= 'a' && char <= 'z') || (char >= '0' && char <= '9') || char == '-':
			segment++
		default:
			return false
		}
	}
	return segment > 0
}

func gameEventParseCanonicalTime(value string) (time.Time, error) {
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil || parsed.UTC().Format(time.RFC3339) != value || !strings.HasSuffix(value, "Z") {
		return time.Time{}, ErrGameEventInvalid
	}
	return parsed.UTC(), nil
}

func gameEventClientMessageID(appID, envID, eventID uuid.UUID) uuid.UUID {
	return uuid.NewSHA1(uuid.NameSpaceURL, []byte(fmt.Sprintf(
		"https://voice.app/game-events/v1/%s/%s/%s", appID.String(), envID.String(), eventID.String())))
}

func hmacEqualBytes(left, right []byte) bool {
	return hmac.Equal(left, right)
}

// gameEventVerifyEnvelope checks the frozen ingress envelope exactly as T51
// specifies: canonical headers, ±300s skew, and the HMAC-SHA256 over
// v1\nPOST\n{path}\n{timestamp}\n{credential_id}\n{nonce}\n{sha256_hex}
// with no trailing LF. The MAC key is the raw bearer secret bytes.
func (s *Store) gameEventVerifyEnvelope(ingress GameEventIngress, principal ServicePrincipal,
	bodyHash []byte) error {
	if ingress.Method != "POST" || !gameEventValidIngressPath(ingress.RawPath, ingress.RawQuery, ingress.Fragment) {
		return ErrGameEventInvalid
	}
	if len(ingress.Secret) != 32 || !gameEventCanonicalUUID(ingress.KeyID) || !gameEventCanonicalUUID(ingress.Nonce) {
		return ErrGameEventInvalid
	}
	if ingress.KeyID != principal.CredentialID.String() {
		return ErrGameEventInvalid
	}
	timestampSeconds, err := gameEventCanonicalUnixSeconds(ingress.Timestamp)
	if err != nil || !gameEventWithinSkew(timestampSeconds, s.now().Unix(), gameEventClockSkew) {
		return ErrGameEventInvalid
	}
	if len(ingress.Signature) != len("v1=")+sha256.Size*2 || !strings.HasPrefix(ingress.Signature, "v1=") {
		return ErrGameEventInvalid
	}
	supplied, err := hex.DecodeString(ingress.Signature[3:])
	if err != nil || hex.EncodeToString(supplied) != ingress.Signature[3:] {
		return ErrGameEventInvalid
	}
	input := strings.Join([]string{"v1", "POST", gameEventIngressPath, ingress.Timestamp,
		ingress.KeyID, ingress.Nonce, hex.EncodeToString(bodyHash)}, "\n")
	mac := hmac.New(sha256.New, ingress.Secret)
	_, _ = mac.Write([]byte(input))
	if !hmac.Equal(supplied, mac.Sum(nil)) {
		return ErrGameEventInvalid
	}
	return nil
}

// AcceptGameEvent admits one signed game event in a single transaction. Header,
// JCS, MAC, and schema denials happen before BeginTx; authority denials, nonce
// reuse, and event conflicts roll back so nothing (event, outbox, nonce) is
// committed. The stored payload hash is the SHA-256 of the exact canonical body.
func (s *Store) AcceptGameEvent(ctx context.Context, principal ServicePrincipal,
	ingress GameEventIngress) (GameEventIntake, error) {
	if s == nil || s.Pool == nil {
		return GameEventIntake{}, ErrGameEventStoreUnwired
	}
	if principal.ApplicationID == uuid.Nil || principal.EnvironmentID == uuid.Nil {
		return GameEventIntake{}, ErrInvalidServiceCredential
	}
	body, canonical, err := gameEventParseBody(ingress.Body)
	if err != nil {
		return GameEventIntake{}, err
	}
	bodyHash := sha256.Sum256(canonical)
	if err := s.gameEventVerifyEnvelope(ingress, principal, bodyHash[:]); err != nil {
		return GameEventIntake{}, err
	}
	if ingress.IdempotencyKey != body.EventID {
		return GameEventIntake{}, ErrGameEventInvalid
	}
	eventID, err := uuid.Parse(body.EventID)
	if err != nil {
		return GameEventIntake{}, ErrGameEventInvalid
	}
	installationID, err := uuid.Parse(body.InstallationID)
	if err != nil {
		return GameEventIntake{}, ErrGameEventInvalid
	}
	nonceID, err := uuid.Parse(ingress.Nonce)
	if err != nil || nonceID == uuid.Nil {
		return GameEventIntake{}, ErrGameEventInvalid
	}
	timestampSeconds, err := gameEventCanonicalUnixSeconds(ingress.Timestamp)
	if err != nil {
		return GameEventIntake{}, err
	}
	var expiresAt *time.Time
	if body.ExpiresAt != nil {
		parsed, err := gameEventParseCanonicalTime(*body.ExpiresAt)
		if err != nil {
			return GameEventIntake{}, err
		}
		expiresAt = &parsed
	}
	tx, err := s.Pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return GameEventIntake{}, fmt.Errorf("begin game event intake: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var ownerAccountID uuid.UUID
	var appStatus, envStatus string
	err = tx.QueryRow(ctx, `SELECT a.owner_account_id, a.status, e.status FROM applications a
		JOIN environments e ON e.application_id=a.id WHERE a.id=$1 AND e.id=$2 FOR SHARE OF a,e`,
		principal.ApplicationID, principal.EnvironmentID).Scan(&ownerAccountID, &appStatus, &envStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return GameEventIntake{}, ErrGameEventAuthority
	}
	if err != nil {
		return GameEventIntake{}, fmt.Errorf("lock game event scope: %w", err)
	}
	if appStatus != "sandbox" && appStatus != "active" || envStatus != "active" {
		return GameEventIntake{}, ErrGameEventAuthority
	}

	// A stored event replays with its current status even after authority was
	// revoked afterwards: the contract revalidates only credentials for saved
	// operations, never recipient liveness. Exact retries must not lose the
	// delivery evidence recorded by a committed publication.
	stored, found, err := gameEventPeekOperation(ctx, tx, principal.ApplicationID, principal.EnvironmentID, eventID)
	if err != nil {
		return GameEventIntake{}, err
	}
	if found {
		if !hmacEqualBytes(stored.payloadHash, bodyHash[:]) {
			return GameEventIntake{}, ErrGameEventIdConflict
		}
		tag, err := tx.Exec(ctx, `INSERT INTO game_event_nonce_replays
			(credential_id, nonce, event_id, payload_hash, retain_until)
			VALUES ($1,$2,$3,$4,to_timestamp($5::double precision) + interval '300 seconds')
			ON CONFLICT (credential_id, nonce) DO NOTHING`,
			principal.CredentialID, nonceID, eventID, bodyHash[:], timestampSeconds)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("record game event replay nonce: %w", err)
		}
		if tag.RowsAffected() == 0 {
			var prior gameEventNonceRow
			err = tx.QueryRow(ctx, `SELECT event_id, payload_hash FROM game_event_nonce_replays
				WHERE credential_id=$1 AND nonce=$2`, principal.CredentialID, nonceID).
				Scan(&prior.eventID, &prior.payloadHash)
			if err != nil {
				return GameEventIntake{}, fmt.Errorf("read game event replay nonce: %w", err)
			}
			if prior.eventID != eventID || !hmacEqualBytes(prior.payloadHash, bodyHash[:]) {
				return GameEventIntake{}, ErrGameEventNonceReuse
			}
		}
		if err := tx.Commit(ctx); err != nil {
			return GameEventIntake{}, fmt.Errorf("commit game event replay: %w", err)
		}
		return GameEventIntake{Replayed: true, OperationID: stored.operationID, EventID: eventID,
			Status: stored.status, PayloadHash: hex.EncodeToString(bodyHash[:])}, nil
	}

	var botID *uuid.UUID
	var installationApp, installationEnv uuid.UUID
	var installationStatus string
	err = tx.QueryRow(ctx, `SELECT application_id, environment_id, bot_id, status FROM installations
		WHERE id=$1 FOR UPDATE`, installationID).
		Scan(&installationApp, &installationEnv, &botID, &installationStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return GameEventIntake{}, ErrGameEventAuthority
	}
	if err != nil {
		return GameEventIntake{}, fmt.Errorf("lock game event installation: %w", err)
	}
	if installationApp != principal.ApplicationID || installationEnv != principal.EnvironmentID ||
		installationStatus != "active" || botID == nil || *botID == uuid.Nil {
		return GameEventIntake{}, ErrGameEventAuthority
	}

	var chatID uuid.UUID
	var authorityRevision int64
	var recipientAccountID uuid.UUID
	bindingArm := body.Recipient.BindingID != ""
	if bindingArm {
		bindingID, err := uuid.Parse(body.Recipient.BindingID)
		if err != nil {
			return GameEventIntake{}, ErrGameEventInvalid
		}
		rows, err := tx.Query(ctx, `SELECT r.chat_id, m.mapping_revision, b.account_id
			FROM game_resource_binding_chats r
			JOIN player_bindings b ON b.application_id=r.application_id AND b.environment_id=r.environment_id
				AND b.binding_id=r.binding_id AND b.status='active'
			JOIN game_resource_mappings m ON m.application_id=r.application_id AND m.environment_id=r.environment_id
				AND m.resource_kind='chat' AND m.chat_id=r.chat_id AND m.status='active'
			WHERE r.application_id=$1 AND r.environment_id=$2 AND r.binding_id=$3
			AND r.status='active' AND r.lease_expires_at > clock_timestamp()
			LIMIT 2 FOR UPDATE OF r`, principal.ApplicationID, principal.EnvironmentID, bindingID)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("resolve game event binding: %w", err)
		}
		var resolved []gameEventBindingRow
		for rows.Next() {
			var item gameEventBindingRow
			if err := rows.Scan(&item.chatID, &item.revision, &item.accountID); err != nil {
				rows.Close()
				return GameEventIntake{}, fmt.Errorf("read game event binding: %w", err)
			}
			resolved = append(resolved, item)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return GameEventIntake{}, fmt.Errorf("read game event binding: %w", err)
		}
		rows.Close()
		if len(resolved) != 1 {
			return GameEventIntake{}, ErrGameEventAuthority
		}
		chatID, authorityRevision, recipientAccountID = resolved[0].chatID, resolved[0].revision, resolved[0].accountID
	} else {
		chatID, err = uuid.Parse(body.Recipient.ChatID)
		if err != nil {
			return GameEventIntake{}, ErrGameEventInvalid
		}
		count := 0
		rows, err := tx.Query(ctx, `SELECT m.mapping_revision FROM game_resource_mappings m
			WHERE m.application_id=$1 AND m.environment_id=$2 AND m.chat_id=$3
			AND m.resource_kind='chat' AND m.status='active' LIMIT 2 FOR UPDATE OF m`,
			principal.ApplicationID, principal.EnvironmentID, chatID)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("resolve game event chat: %w", err)
		}
		for rows.Next() {
			if err := rows.Scan(&authorityRevision); err != nil {
				rows.Close()
				return GameEventIntake{}, fmt.Errorf("read game event chat: %w", err)
			}
			count++
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return GameEventIntake{}, fmt.Errorf("read game event chat: %w", err)
		}
		rows.Close()
		if count != 1 {
			return GameEventIntake{}, ErrGameEventAuthority
		}
	}
	if authorityRevision <= 0 {
		return GameEventIntake{}, ErrGameEventAuthority
	}
	if body.CharacterBindingID != nil {
		characterID, err := uuid.Parse(*body.CharacterBindingID)
		if err != nil {
			return GameEventIntake{}, ErrGameEventInvalid
		}
		var permitted bool
		err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM player_bindings c
			WHERE c.application_id=$1 AND c.environment_id=$2 AND c.binding_id=$3 AND c.status='active'
			AND (($4 <> $5::uuid AND c.account_id=$4) OR EXISTS(SELECT 1 FROM game_resource_binding_chats k
				WHERE k.application_id=$1 AND k.environment_id=$2 AND k.binding_id=$3 AND k.chat_id=$6
				AND k.status='active' AND k.lease_expires_at > clock_timestamp())))`,
			principal.ApplicationID, principal.EnvironmentID, characterID, recipientAccountID, uuid.Nil, chatID).
			Scan(&permitted)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("authorize game event character: %w", err)
		}
		if !permitted {
			return GameEventIntake{}, ErrGameEventAuthority
		}
	}

	nonceInserted, err := tx.Exec(ctx, `INSERT INTO game_event_nonce_replays
		(credential_id, nonce, event_id, payload_hash, retain_until)
		VALUES ($1,$2,$3,$4,to_timestamp($5::double precision) + interval '300 seconds')
		ON CONFLICT (credential_id, nonce) DO NOTHING`,
		principal.CredentialID, nonceID, eventID, bodyHash[:], timestampSeconds)
	if err != nil {
		return GameEventIntake{}, fmt.Errorf("claim game event nonce: %w", err)
	}
	if nonceInserted.RowsAffected() == 0 {
		var prior gameEventNonceRow
		err = tx.QueryRow(ctx, `SELECT event_id, payload_hash FROM game_event_nonce_replays
			WHERE credential_id=$1 AND nonce=$2`, principal.CredentialID, nonceID).
			Scan(&prior.eventID, &prior.payloadHash)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("read game event nonce: %w", err)
		}
		if prior.eventID != eventID || !hmacEqualBytes(prior.payloadHash, bodyHash[:]) {
			return GameEventIntake{}, ErrGameEventNonceReuse
		}
		stored, err := gameEventLoadOperation(ctx, tx, principal.ApplicationID, principal.EnvironmentID, eventID)
		if err != nil {
			return GameEventIntake{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return GameEventIntake{}, fmt.Errorf("commit game event replay: %w", err)
		}
		return GameEventIntake{Replayed: true, OperationID: stored.operationID, EventID: eventID,
			Status: stored.status, PayloadHash: hex.EncodeToString(bodyHash[:])}, nil
	}

	stored, found, err = gameEventPeekOperation(ctx, tx, principal.ApplicationID, principal.EnvironmentID, eventID)
	if err != nil {
		return GameEventIntake{}, err
	}
	if found {
		if !hmacEqualBytes(stored.payloadHash, bodyHash[:]) {
			return GameEventIntake{}, ErrGameEventIdConflict
		}
		if err := tx.Commit(ctx); err != nil {
			return GameEventIntake{}, fmt.Errorf("commit game event re-nonce replay: %w", err)
		}
		return GameEventIntake{Replayed: true, OperationID: stored.operationID, EventID: eventID,
			Status: stored.status, PayloadHash: hex.EncodeToString(bodyHash[:])}, nil
	}

	status := "queued"
	if expiresAt != nil && !s.now().Before(*expiresAt) {
		status = "expired"
	}
	operationID := uuid.New()
	tag, err := tx.Exec(ctx, `INSERT INTO game_event_operations
		(application_id, environment_id, event_id, operation_id, application_owner_account_id,
		 installation_id, bot_id, chat_id, client_message_id, payload_hash, canonical_payload,
		 authority_revision, status)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
		ON CONFLICT (application_id, environment_id, event_id) DO NOTHING`,
		principal.ApplicationID, principal.EnvironmentID, eventID, operationID, ownerAccountID,
		installationID, *botID, chatID, gameEventClientMessageID(principal.ApplicationID, principal.EnvironmentID, eventID),
		bodyHash[:], canonical, authorityRevision, status)
	if err != nil {
		return GameEventIntake{}, fmt.Errorf("insert game event operation: %w", err)
	}
	if tag.RowsAffected() == 0 {
		stored, found, err := gameEventPeekOperation(ctx, tx, principal.ApplicationID, principal.EnvironmentID, eventID)
		if err != nil {
			return GameEventIntake{}, err
		}
		if !found {
			return GameEventIntake{}, ErrGameEventStateCorrupt
		}
		if !hmacEqualBytes(stored.payloadHash, bodyHash[:]) {
			return GameEventIntake{}, ErrGameEventIdConflict
		}
		if err := tx.Commit(ctx); err != nil {
			return GameEventIntake{}, fmt.Errorf("commit concurrent game event replay: %w", err)
		}
		return GameEventIntake{Replayed: true, OperationID: stored.operationID, EventID: eventID,
			Status: stored.status, PayloadHash: hex.EncodeToString(bodyHash[:])}, nil
	}
	if status == "queued" {
		_, err = tx.Exec(ctx, `INSERT INTO game_event_publication_outbox
			(application_id, environment_id, event_id) VALUES ($1,$2,$3)`,
			principal.ApplicationID, principal.EnvironmentID, eventID)
		if err != nil {
			return GameEventIntake{}, fmt.Errorf("insert game event outbox: %w", err)
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return GameEventIntake{}, fmt.Errorf("commit game event intake: %w", err)
	}
	return GameEventIntake{Replayed: false, OperationID: operationID, EventID: eventID,
		Status: status, PayloadHash: hex.EncodeToString(bodyHash[:])}, nil
}

type gameEventBindingRow struct {
	chatID    uuid.UUID
	revision  int64
	accountID uuid.UUID
}

func gameEventPeekOperation(ctx context.Context, tx pgx.Tx, appID, envID, eventID uuid.UUID) (gameEventStoredOperation, bool, error) {
	var stored gameEventStoredOperation
	err := tx.QueryRow(ctx, `SELECT operation_id, status, payload_hash FROM game_event_operations
		WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`, appID, envID, eventID).
		Scan(&stored.operationID, &stored.status, &stored.payloadHash)
	if errors.Is(err, pgx.ErrNoRows) {
		return stored, false, nil
	}
	if err != nil {
		return stored, false, fmt.Errorf("read game event operation: %w", err)
	}
	return stored, true, nil
}

func gameEventLoadOperation(ctx context.Context, tx pgx.Tx, appID, envID, eventID uuid.UUID) (gameEventStoredOperation, error) {
	stored, found, err := gameEventPeekOperation(ctx, tx, appID, envID, eventID)
	if err != nil {
		return stored, err
	}
	if !found || stored.payloadHash == nil {
		return stored, ErrGameEventStateCorrupt
	}
	return stored, nil
}

// GameEventDecision is the queued/terminal queue effect of one publication
// result. GameEventPublicationDecision is pure so tests can freeze the gRPC
// status mapping without a database or a fake transport.
type GameEventDecision struct {
	Status     string
	ReasonCode string
	MessageID  *uuid.UUID
	RetryDelay time.Duration
	Terminal   bool
}

// GameEventPublicationDecision implements the frozen T51 mapping: OK PUBLISHED
// with a message ID succeeds, OK EXPIRED is terminal expired, retryable codes
// return to the queue honoring a valid voice-retry-delay-ms hint,
// UNAUTHENTICATED/UNIMPLEMENTED block for five minutes, PERMISSION_DENIED and
// NOT_FOUND cancel as revoked authority, and everything ambiguous moves to
// reconciliation. No mapping is ever reported as success without a message ID.
func GameEventPublicationDecision(result GameEventPublicationResult, attempts int) GameEventDecision {
	if attempts < 1 {
		attempts = 1
	}
	switch result.GRPCCode {
	case "OK":
		switch {
		case result.Published && !result.Expired && result.MessageID != uuid.Nil:
			messageID := result.MessageID
			return GameEventDecision{Status: "succeeded", MessageID: &messageID, Terminal: true}
		case result.Expired && !result.Published && result.MessageID == uuid.Nil:
			return GameEventDecision{Status: "expired", ReasonCode: "expired", Terminal: true}
		default:
			return GameEventDecision{Status: "reconciliation_required", ReasonCode: "invalid_result", Terminal: true}
		}
	case "UNAVAILABLE", "DEADLINE_EXCEEDED", "RESOURCE_EXHAUSTED", "ABORTED", "INTERNAL", "UNKNOWN", "CANCELLED":
		delay := gameEventLocalDelay(attempts)
		if hint, ok := gameEventParseRetryHint(result.RetryHint); ok && hint > delay {
			delay = hint
		}
		return GameEventDecision{Status: "queued", RetryDelay: delay}
	case "UNAUTHENTICATED", "UNIMPLEMENTED":
		return GameEventDecision{Status: "queued", RetryDelay: 5 * time.Minute}
	case "ALREADY_EXISTS":
		return GameEventDecision{Status: "reconciliation_required", ReasonCode: "message_conflict", Terminal: true}
	case "PERMISSION_DENIED":
		return GameEventDecision{Status: "cancelled", ReasonCode: "revoked", Terminal: true}
	case "NOT_FOUND":
		return GameEventDecision{Status: "cancelled", ReasonCode: "authority_unavailable", Terminal: true}
	case "INVALID_ARGUMENT", "FAILED_PRECONDITION", "OUT_OF_RANGE", "DATA_LOSS":
		return GameEventDecision{Status: "reconciliation_required",
			ReasonCode: strings.ToLower(result.GRPCCode), Terminal: true}
	default:
		return GameEventDecision{Status: "reconciliation_required", ReasonCode: "unknown_code", Terminal: true}
	}
}

// gameEventLocalDelay is the frozen schedule: immediate first attempt, then
// 1s, 5s, 30s, capped at 5m with no attempt-count drop. attempts is the value
// after the claim that just failed.
func gameEventLocalDelay(attempts int) time.Duration {
	switch {
	case attempts <= 1:
		return time.Second
	case attempts == 2:
		return 5 * time.Second
	case attempts == 3:
		return 30 * time.Second
	default:
		return 5 * time.Minute
	}
}

// gameEventParseRetryHint accepts exactly one ASCII base-10 integer 0..300000
// without sign, whitespace, or leading zeros (except "0"). Anything else is
// ignored so the local schedule applies.
func gameEventParseRetryHint(value string) (time.Duration, bool) {
	if value == "" || len(value) > 6 || (len(value) > 1 && value[0] == '0') {
		return 0, false
	}
	for index := 0; index < len(value); index++ {
		if value[index] < '0' || value[index] > '9' {
			return 0, false
		}
	}
	seconds, err := strconv.ParseInt(value, 10, 64)
	if err != nil || seconds < 0 || seconds > gameEventMaxRetryMS {
		return 0, false
	}
	return time.Duration(seconds) * time.Millisecond, true
}

// gameEventMarkTerminalTx writes one terminal operation state and consumes the
// outbox row under the caller's lock. Succeeded requires its message ID.
func gameEventMarkTerminalTx(ctx context.Context, tx pgx.Tx, appID, envID, eventID uuid.UUID,
	decision GameEventDecision) error {
	_, err := tx.Exec(ctx, `UPDATE game_event_operations
		SET status=$4, reason_code=$5, message_id=$6, updated_at=clock_timestamp()
		WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`,
		appID, envID, eventID, decision.Status, nullableString(decision.ReasonCode), decision.MessageID)
	if err != nil {
		return fmt.Errorf("mark game event terminal: %w", err)
	}
	_, err = tx.Exec(ctx, `UPDATE game_event_publication_outbox
		SET published_at=clock_timestamp(), lease_token=NULL, lease_expires_at=NULL
		WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`, appID, envID, eventID)
	if err != nil {
		return fmt.Errorf("consume game event outbox: %w", err)
	}
	return nil
}

// ClaimGameEventPublications leases one batch of due outbox rows. Before any
// row is handed out it rechecks the live authority tuple and event expiry in
// the same transaction; revoked authority becomes cancelled and expiry becomes
// expired without ever calling the publisher. Lease fences follow
// ClaimSessionEvent in internal/registry/session_outbox.go.
func (s *Store) ClaimGameEventPublications(ctx context.Context, batch int) ([]GameEventPublicationClaim, error) {
	if s == nil || s.Pool == nil {
		return nil, ErrGameEventStoreUnwired
	}
	if batch <= 0 {
		batch = gameEventClaimBatch
	}
	if batch > gameEventClaimBatch {
		batch = gameEventClaimBatch
	}
	tx, err := s.Pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, fmt.Errorf("begin game event claim: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	rows, err := tx.Query(ctx, `SELECT o.application_id, o.environment_id, o.event_id,
		op.operation_id, op.application_owner_account_id, op.installation_id, op.bot_id,
		op.chat_id, op.client_message_id, op.authority_revision, op.payload_hash,
		op.canonical_payload, o.attempts
		FROM game_event_publication_outbox o
		JOIN game_event_operations op ON op.application_id=o.application_id
			AND op.environment_id=o.environment_id AND op.event_id=o.event_id
		WHERE o.published_at IS NULL AND o.next_attempt_at <= clock_timestamp()
		AND (o.lease_token IS NULL OR o.lease_expires_at <= clock_timestamp())
		AND op.status IN ('queued','processing')
		ORDER BY o.next_attempt_at, o.created_at, o.event_id
		FOR UPDATE OF o SKIP LOCKED LIMIT $1`, batch)
	if err != nil {
		return nil, fmt.Errorf("select game event claims: %w", err)
	}
	type pendingClaim struct {
		claim GameEventPublicationClaim
		body  gameEventBody
	}
	var pending []pendingClaim
	for rows.Next() {
		var item pendingClaim
		err := rows.Scan(&item.claim.ApplicationID, &item.claim.EnvironmentID, &item.claim.EventID,
			&item.claim.OperationID, &item.claim.AppOwnerAccountID, &item.claim.InstallationID,
			&item.claim.BotID, &item.claim.ChatID, &item.claim.ClientMessageID,
			&item.claim.AuthorityRevision, &item.claim.PayloadHash, &item.claim.CanonicalPayload,
			&item.claim.Attempts)
		if err != nil {
			rows.Close()
			return nil, fmt.Errorf("read game event claim: %w", err)
		}
		pending = append(pending, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, fmt.Errorf("read game event claims: %w", err)
	}
	rows.Close()

	var claims []GameEventPublicationClaim
	for _, item := range pending {
		body, _, err := gameEventParseBody(item.claim.CanonicalPayload)
		if err != nil {
			err = gameEventMarkTerminalTx(ctx, tx, item.claim.ApplicationID, item.claim.EnvironmentID,
				item.claim.EventID, GameEventDecision{Status: "reconciliation_required",
					ReasonCode: "state_corrupt", Terminal: true})
			if err != nil {
				return nil, err
			}
			continue
		}
		if body.ExpiresAt != nil {
			expiresAt, err := gameEventParseCanonicalTime(*body.ExpiresAt)
			if err != nil {
				err = gameEventMarkTerminalTx(ctx, tx, item.claim.ApplicationID, item.claim.EnvironmentID,
					item.claim.EventID, GameEventDecision{Status: "reconciliation_required",
						ReasonCode: "state_corrupt", Terminal: true})
				if err != nil {
					return nil, err
				}
				continue
			}
			if !s.now().Before(expiresAt) {
				mark := expiresAt
				item.claim.ExpiresAt = &mark
				err = gameEventMarkTerminalTx(ctx, tx, item.claim.ApplicationID, item.claim.EnvironmentID,
					item.claim.EventID, GameEventDecision{Status: "expired", ReasonCode: "expired", Terminal: true})
				if err != nil {
					return nil, err
				}
				continue
			}
			mark := expiresAt
			item.claim.ExpiresAt = &mark
		}
		live, err := s.gameEventAuthorityStillLive(ctx, tx, item.claim, body)
		if err != nil {
			return nil, err
		}
		if !live {
			err = gameEventMarkTerminalTx(ctx, tx, item.claim.ApplicationID, item.claim.EnvironmentID,
				item.claim.EventID, GameEventDecision{Status: "cancelled", ReasonCode: "revoked", Terminal: true})
			if err != nil {
				return nil, err
			}
			continue
		}
		leaseToken := uuid.New()
		err = tx.QueryRow(ctx, `UPDATE game_event_publication_outbox
			SET lease_token=$4, lease_expires_at=clock_timestamp()+make_interval(secs=>$5/1000.0),
				attempts=attempts+1, next_attempt_at=clock_timestamp()
			WHERE application_id=$1 AND environment_id=$2 AND event_id=$3 AND published_at IS NULL
			AND (lease_token IS NULL OR lease_expires_at <= clock_timestamp())
			RETURNING lease_expires_at, attempts`,
			item.claim.ApplicationID, item.claim.EnvironmentID, item.claim.EventID, leaseToken,
			int64(gameEventLeaseDuration/time.Millisecond)).
			Scan(&item.claim.LeaseExpiresAt, &item.claim.Attempts)
		if err != nil {
			return nil, fmt.Errorf("lease game event publication: %w", err)
		}
		item.claim.LeaseToken = leaseToken
		if _, err = tx.Exec(ctx, `UPDATE game_event_operations
			SET status='processing', updated_at=clock_timestamp()
			WHERE application_id=$1 AND environment_id=$2 AND event_id=$3 AND status='queued'`,
			item.claim.ApplicationID, item.claim.EnvironmentID, item.claim.EventID); err != nil {
			return nil, fmt.Errorf("mark game event processing: %w", err)
		}
		claims = append(claims, item.claim)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit game event claim: %w", err)
	}
	return claims, nil
}

// gameEventAuthorityStillLive rechecks, under the claim transaction, that the
// installation, app/env, and recipient tuple still resolve to the exact stored
// bot ID, chat ID, and authority revision. Any drift means authority was
// revoked after intake and the event must never be published.
func (s *Store) gameEventAuthorityStillLive(ctx context.Context, tx pgx.Tx, claim GameEventPublicationClaim,
	body gameEventBody) (bool, error) {
	// Lock in the intake order (applications/environments SHARE, then
	// installation, then binding/mapping rows) so revoke transactions serialize
	// against the claim instead of slipping between the recheck and its commit.
	var appStatus, envStatus string
	err := tx.QueryRow(ctx, `SELECT a.status, e.status FROM applications a
		JOIN environments e ON e.application_id=a.id WHERE a.id=$1 AND e.id=$2 FOR SHARE OF a,e`,
		claim.ApplicationID, claim.EnvironmentID).Scan(&appStatus, &envStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("recheck game event scope: %w", err)
	}
	if envStatus != "active" || appStatus != "sandbox" && appStatus != "active" {
		return false, nil
	}
	var botID *uuid.UUID
	var installationStatus string
	err = tx.QueryRow(ctx, `SELECT i.bot_id, i.status FROM installations i
		WHERE i.id=$1 FOR UPDATE OF i`, claim.InstallationID).
		Scan(&botID, &installationStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("recheck game event installation: %w", err)
	}
	if botID == nil || *botID != claim.BotID || installationStatus != "active" {
		return false, nil
	}
	if body.Recipient.BindingID != "" {
		bindingID, err := uuid.Parse(body.Recipient.BindingID)
		if err != nil {
			return false, nil
		}
		var chatID uuid.UUID
		var revision int64
		var accountID uuid.UUID
		err = tx.QueryRow(ctx, `SELECT r.chat_id, m.mapping_revision, b.account_id
			FROM game_resource_binding_chats r
			JOIN player_bindings b ON b.application_id=r.application_id AND b.environment_id=r.environment_id
				AND b.binding_id=r.binding_id AND b.status='active'
			JOIN game_resource_mappings m ON m.application_id=r.application_id AND m.environment_id=r.environment_id
				AND m.resource_kind='chat' AND m.chat_id=r.chat_id AND m.status='active'
			WHERE r.application_id=$1 AND r.environment_id=$2 AND r.binding_id=$3
			AND r.status='active' AND r.lease_expires_at > clock_timestamp() LIMIT 1
			FOR UPDATE OF r, m`,
			claim.ApplicationID, claim.EnvironmentID, bindingID).Scan(&chatID, &revision, &accountID)
		if errors.Is(err, pgx.ErrNoRows) {
			return false, nil
		}
		if err != nil {
			return false, fmt.Errorf("recheck game event binding: %w", err)
		}
		if chatID != claim.ChatID || revision != claim.AuthorityRevision {
			return false, nil
		}
		if body.CharacterBindingID == nil {
			return true, nil
		}
		characterID, err := uuid.Parse(*body.CharacterBindingID)
		if err != nil {
			return false, nil
		}
		return s.gameEventCharacterAllowed(ctx, tx, claim, characterID, accountID)
	}
	var revision int64
	err = tx.QueryRow(ctx, `SELECT m.mapping_revision FROM game_resource_mappings m
		WHERE m.application_id=$1 AND m.environment_id=$2 AND m.chat_id=$3
		AND m.resource_kind='chat' AND m.status='active' LIMIT 1
		FOR UPDATE OF m`,
		claim.ApplicationID, claim.EnvironmentID, claim.ChatID).Scan(&revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("recheck game event chat mapping: %w", err)
	}
	if revision != claim.AuthorityRevision {
		return false, nil
	}
	if body.CharacterBindingID == nil {
		return true, nil
	}
	characterID, err := uuid.Parse(*body.CharacterBindingID)
	if err != nil {
		return false, nil
	}
	return s.gameEventCharacterAllowed(ctx, tx, claim, characterID, uuid.Nil)
}

func (s *Store) gameEventCharacterAllowed(ctx context.Context, tx pgx.Tx, claim GameEventPublicationClaim,
	characterID, recipientAccountID uuid.UUID) (bool, error) {
	var permitted bool
	err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM player_bindings c
		WHERE c.application_id=$1 AND c.environment_id=$2 AND c.binding_id=$3 AND c.status='active'
		AND (($4 <> $5::uuid AND c.account_id=$4) OR EXISTS(SELECT 1 FROM game_resource_binding_chats k
			WHERE k.application_id=$1 AND k.environment_id=$2 AND k.binding_id=$3 AND k.chat_id=$6
			AND k.status='active' AND k.lease_expires_at > clock_timestamp())))`,
		claim.ApplicationID, claim.EnvironmentID, characterID, recipientAccountID, uuid.Nil, claim.ChatID).
		Scan(&permitted)
	if err != nil {
		return false, fmt.Errorf("recheck game event character: %w", err)
	}
	return permitted, nil
}

// CompleteGameEventPublication applies one publication outcome under the live
// claim lease. Losing the fence returns ErrIdempotencyConflict after reading
// the current saved state, mirroring AckSessionEvent's consumer ACK fence.
// Terminal outcomes consume the outbox row; retryable outcomes return the
// operation to queued with the mapped next-attempt schedule.
func (s *Store) CompleteGameEventPublication(ctx context.Context, appID, envID, eventID,
	leaseToken uuid.UUID, result GameEventPublicationResult) error {
	if s == nil || s.Pool == nil || appID == uuid.Nil || envID == uuid.Nil ||
		eventID == uuid.Nil || leaseToken == uuid.Nil {
		return ErrIdempotencyConflict
	}
	tx, err := s.Pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return fmt.Errorf("begin game event complete: %w", err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var attempts int
	var publishedAt *time.Time
	var operationStatus string
	var savedMessageID *uuid.UUID
	err = tx.QueryRow(ctx, `SELECT o.attempts, o.published_at, op.status, op.message_id
		FROM game_event_publication_outbox o
		JOIN game_event_operations op ON op.application_id=o.application_id
			AND op.environment_id=o.environment_id AND op.event_id=o.event_id
		WHERE o.application_id=$1 AND o.environment_id=$2 AND o.event_id=$3 FOR UPDATE`,
		appID, envID, eventID).Scan(&attempts, &publishedAt, &operationStatus, &savedMessageID)
	if err != nil {
		return fmt.Errorf("lock game event publication: %w", err)
	}
	decision := GameEventPublicationDecision(result, attempts)
	if publishedAt != nil {
		if decision.Terminal && decision.Status == operationStatus &&
			(decision.MessageID == nil || savedMessageID != nil && *decision.MessageID == *savedMessageID) {
			return nil
		}
		return ErrIdempotencyConflict
	}
	var leaseValid bool
	err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM game_event_publication_outbox
		WHERE application_id=$1 AND environment_id=$2 AND event_id=$3
		AND lease_token=$4 AND lease_expires_at > clock_timestamp() AND published_at IS NULL)`,
		appID, envID, eventID, leaseToken).Scan(&leaseValid)
	if err != nil {
		return fmt.Errorf("fence game event lease: %w", err)
	}
	if !leaseValid || operationStatus != "processing" {
		return ErrIdempotencyConflict
	}
	if decision.Terminal {
		if err := gameEventMarkTerminalTx(ctx, tx, appID, envID, eventID, decision); err != nil {
			return err
		}
	} else {
		if _, err = tx.Exec(ctx, `UPDATE game_event_operations
			SET status='queued', reason_code=NULL, updated_at=clock_timestamp()
			WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`, appID, envID, eventID); err != nil {
			return fmt.Errorf("requeue game event: %w", err)
		}
		if _, err = tx.Exec(ctx, `UPDATE game_event_publication_outbox
			SET lease_token=NULL, lease_expires_at=NULL,
				next_attempt_at=clock_timestamp()+make_interval(secs=>$4/1000.0)
			WHERE application_id=$1 AND environment_id=$2 AND event_id=$3`,
			appID, envID, eventID, int64(decision.RetryDelay/time.Millisecond)); err != nil {
			return fmt.Errorf("reschedule game event: %w", err)
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("commit game event complete: %w", err)
	}
	return nil
}
