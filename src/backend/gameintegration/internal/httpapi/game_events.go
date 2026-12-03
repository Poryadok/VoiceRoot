package httpapi

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"

	"voice/backend/gameintegration/internal/registry"
)

// T51 signed game-event ingress: POST /api/v1/game-integrations/events with the
// vgi1 credential, exactly one canonical X-Voice-* header set, and a body that
// is byte-identical RFC 8785 JCS. All cryptographic and authority validation
// happens in registry.AcceptGameEvent; this layer only shapes the envelope.

const gameEventIntakePath = "/api/v1/game-integrations/events"
const gameEventWriteScope = "game.events.write"
const gameEventContentTypeHeader = "application/vnd.voice.game-event+json;version=1"

type GameEventCredentialStore interface {
	VerifyCredential(context.Context, string, string, []byte) (registry.ServicePrincipal, error)
}

type GameEventCredentialVerifier interface {
	VerifyGameServer(*http.Request) (registry.ServicePrincipal, error)
}

type GameEventRouteOrchestrator interface {
	AcceptGameEvent(context.Context, registry.ServicePrincipal, registry.GameEventIngress) (registry.GameEventIntake, error)
}

// RegistryGameEventCredentialVerifier derives the game-event scope exclusively
// from GIS's live credential ledger; request headers never supply scope.
type RegistryGameEventCredentialVerifier struct {
	Store GameEventCredentialStore
	Key   []byte
}

func (v RegistryGameEventCredentialVerifier) VerifyGameServer(r *http.Request) (registry.ServicePrincipal, error) {
	if v.Store == nil || r == nil || len(v.Key) != 32 {
		// Verifier wiring is a service bug, never a client credential failure.
		return registry.ServicePrincipal{}, errors.New("game event credential verification unavailable")
	}
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(header, "Bearer ") || len(header) <= len("Bearer ") || strings.TrimSpace(header) != header {
		return registry.ServicePrincipal{}, registry.ErrInvalidServiceCredential
	}
	principal, err := v.Store.VerifyCredential(r.Context(), strings.TrimPrefix(header, "Bearer "),
		gameEventWriteScope, v.Key)
	if err != nil {
		return registry.ServicePrincipal{}, err
	}
	return principal, nil
}

type gameEventHandler struct {
	verifier     GameEventCredentialVerifier
	orchestrator GameEventRouteOrchestrator
}

func NewGameEventHandler(verifier GameEventCredentialVerifier, orchestrator GameEventRouteOrchestrator) http.Handler {
	return &gameEventHandler{verifier: verifier, orchestrator: orchestrator}
}

func (h *gameEventHandler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if h == nil || h.verifier == nil || h.orchestrator == nil {
		writeGameEventIntakeUnavailable(w)
		return
	}
	if r.Method != http.MethodPost || r.URL.Path != gameEventIntakePath {
		writeGameEventDenial(w, http.StatusNotFound, "NOT_FOUND")
		return
	}
	if r.URL.RawQuery != "" || r.URL.Fragment != "" {
		writeGameEventDenial(w, http.StatusBadRequest, "INVALID_ARGUMENT")
		return
	}
	if !hasExactlyOneHeader(r, "Content-Type") || r.Header.Get("Content-Type") != gameEventContentTypeHeader {
		writeGameEventDenial(w, http.StatusBadRequest, "INVALID_ARGUMENT")
		return
	}
	for _, name := range []string{"Authorization", "Idempotency-Key", "X-Voice-Key-Id", "X-Voice-Timestamp", "X-Voice-Nonce", "X-Voice-Signature"} {
		if !hasExactlyOneHeader(r, name) {
			writeGameEventDenial(w, http.StatusBadRequest, "INVALID_ARGUMENT")
			return
		}
	}
	principal, err := h.verifier.VerifyGameServer(r)
	if err != nil {
		writeGameEventDenial(w, http.StatusUnauthorized, "INVALID_GAME_SERVER_CREDENTIAL")
		return
	}
	secret, err := gameEventBearerSecret(r)
	if err != nil {
		writeGameEventDenial(w, http.StatusUnauthorized, "INVALID_GAME_SERVER_CREDENTIAL")
		return
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, registry.GameEventMaxBodyBytes))
	if err != nil || len(body) == 0 || len(body) > registry.GameEventMaxBodyBytes {
		writeGameEventDenial(w, http.StatusBadRequest, "INVALID_ARGUMENT")
		return
	}
	intake, err := h.orchestrator.AcceptGameEvent(r.Context(), principal, registry.GameEventIngress{
		Method:         http.MethodPost,
		RawPath:        r.URL.Path,
		RawQuery:       r.URL.RawQuery,
		Fragment:       r.URL.Fragment,
		KeyID:          r.Header.Get("X-Voice-Key-Id"),
		Timestamp:      r.Header.Get("X-Voice-Timestamp"),
		Nonce:          r.Header.Get("X-Voice-Nonce"),
		Signature:      r.Header.Get("X-Voice-Signature"),
		IdempotencyKey: r.Header.Get("Idempotency-Key"),
		Body:           body,
		Secret:         secret,
	})
	if err != nil {
		writeGameEventIntakeError(w, err)
		return
	}
	status := http.StatusAccepted
	if intake.Replayed {
		status = http.StatusOK
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(intake)
}

// hasExactlyOneHeader rejects absent and multi-valued (array) headers, so a
// duplicated auth or signature header can never shadow the checked value.
func hasExactlyOneHeader(r *http.Request, name string) bool {
	return len(r.Header.Values(name)) == 1
}

// gameEventBearerSecret extracts the raw 32-byte credential secret from the
// vgi1 bearer. VerifyCredential has already validated this bearer against the
// live ledger; the MAC key is the same secret bytes, never the ledger digest.
func gameEventBearerSecret(r *http.Request) ([]byte, error) {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(header, "Bearer ") {
		return nil, registry.ErrInvalidServiceCredential
	}
	credentialID, secret, ok := strings.Cut(strings.TrimPrefix(strings.TrimPrefix(header, "Bearer "), "vgi1_"), "_")
	if !ok || credentialID == "" {
		return nil, registry.ErrInvalidServiceCredential
	}
	raw, err := base64.RawURLEncoding.DecodeString(secret)
	if err != nil || len(raw) != 32 || base64.RawURLEncoding.EncodeToString(raw) != secret {
		return nil, registry.ErrInvalidServiceCredential
	}
	return raw, nil
}

// writeGameEventDenial keeps one error envelope shape with the rest of GIS:
// error_code plus the retryable flag derived from the status.
func writeGameEventDenial(w http.ResponseWriter, status int, code string) {
	writeError(w, status, code)
}

func writeGameEventIntakeUnavailable(w http.ResponseWriter) {
	writeError(w, http.StatusServiceUnavailable, "INVALID_GAME_EVENT_INTAKE_UNAVAILABLE")
}

// writeGameEventIntakeError freezes the public T51 mapping. Authority denials
// (foreign installation, unmapped recipient, revoked binding) collapse into
// INVALID_ARGUMENT so intake never leaks which authority layer failed; every
// other registry failure is a retryable unavailable.
func writeGameEventIntakeError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, registry.ErrGameEventIDConflict):
		writeError(w, http.StatusConflict, "EVENT_ID_CONFLICT")
	case errors.Is(err, registry.ErrGameEventNonceReuse):
		writeError(w, http.StatusConflict, "EVENT_NONCE_REUSE")
	case errors.Is(err, registry.ErrGameEventInvalid), errors.Is(err, registry.ErrGameEventAuthority):
		writeError(w, http.StatusBadRequest, "INVALID_ARGUMENT")
	case errors.Is(err, registry.ErrInvalidServiceCredential):
		writeError(w, http.StatusUnauthorized, "INVALID_GAME_SERVER_CREDENTIAL")
	default:
		writeGameEventIntakeUnavailable(w)
	}
}
