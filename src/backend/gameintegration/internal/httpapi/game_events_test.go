package httpapi

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/google/uuid"
	"github.com/stretchr/testify/require"
	"voice/backend/gameintegration/internal/registry"
)

// T51 ingress HTTP vectors: envelope shaping only (the registry owns MAC and
// authority), status mapping, and coexistence with the reserved route table.

type gameEventVerifierStub struct {
	principal registry.ServicePrincipal
	err       error
}

func (v gameEventVerifierStub) VerifyGameServer(r *http.Request) (registry.ServicePrincipal, error) {
	if v.err != nil {
		return registry.ServicePrincipal{}, v.err
	}
	if r.Header.Get("Authorization") == "" {
		return registry.ServicePrincipal{}, registry.ErrInvalidServiceCredential
	}
	return v.principal, nil
}

type gameEventOrchestratorStub struct {
	ingress   registry.GameEventIngress
	principal registry.ServicePrincipal
	intake    registry.GameEventIntake
	err       error
	calls     int
}

func (s *gameEventOrchestratorStub) AcceptGameEvent(_ context.Context, principal registry.ServicePrincipal,
	ingress registry.GameEventIngress) (registry.GameEventIntake, error) {
	s.principal = principal
	s.ingress = ingress
	s.calls++
	if s.err != nil {
		return registry.GameEventIntake{}, s.err
	}
	return s.intake, nil
}

func gameEventSignedBearer() (registry.ServicePrincipal, string, []byte) {
	credentialID := uuid.MustParse("00000000-0000-4000-8000-00000000000a")
	secret := bytes.Repeat([]byte{0x01}, 32)
	bearer := "Bearer vgi1_" + credentialID.String() + "_" + base64.RawURLEncoding.EncodeToString(secret)
	return registry.ServicePrincipal{CredentialID: credentialID,
		ApplicationID: uuid.MustParse("00000000-0000-4000-8000-000000000005"),
		EnvironmentID: uuid.MustParse("00000000-0000-4000-8000-000000000006"),
		Scopes:        []string{"game.events.write"}}, bearer, secret
}

// gameEventRequest builds the fully-shaped T51 ingress with frozen test values.
func gameEventRequest(t *testing.T, body string, mutate func(*http.Request)) *http.Request {
	t.Helper()
	principal, bearer, secret := gameEventSignedBearer()
	_ = principal
	_ = secret
	req := httptest.NewRequest(http.MethodPost, gameEventIntakePath, bytes.NewBufferString(body))
	req.Header.Set("Authorization", bearer)
	req.Header.Set("Content-Type", gameEventContentTypeHeader)
	req.Header.Set("Idempotency-Key", "00000000-0000-4000-8000-000000000001")
	req.Header.Set("X-Voice-Key-Id", "00000000-0000-4000-8000-00000000000a")
	req.Header.Set("X-Voice-Timestamp", "1811808000")
	req.Header.Set("X-Voice-Nonce", "00000000-0000-4000-8000-000000000009")
	req.Header.Set("X-Voice-Signature", "v1=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
	if mutate != nil {
		mutate(req)
	}
	return req
}

const gameEventTestBody = `{"event_id":"00000000-0000-4000-8000-000000000001","event_type":"creature.discovered",` +
	`"expires_at":"2027-06-01T01:00:00Z","fallback_text":"A creature was discovered.",` +
	`"installation_id":"00000000-0000-4000-8000-000000000002",` +
	`"occurred_at":"2027-06-01T00:00:00Z","recipient":{"binding_id":"00000000-0000-4000-8000-000000000003"},` +
	`"schema_version":1,"state_version":"encounter-42:v3"}`

func TestGameEventIngressAnswersQueuedWithReceiptAndNoStore(t *testing.T) {
	principal, _, secret := gameEventSignedBearer()
	orchestrator := &gameEventOrchestratorStub{intake: registry.GameEventIntake{
		OperationID: uuid.MustParse("00000000-0000-4000-8000-00000000000b"),
		EventID:     uuid.MustParse("00000000-0000-4000-8000-000000000001"),
		Status:      "queued",
		PayloadHash: "9b3f1c2d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f809",
	}}
	handler := NewGameEventHandler(gameEventVerifierStub{principal: principal}, orchestrator)
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
	require.Equal(t, http.StatusAccepted, recorder.Code)
	require.Equal(t, "no-store", recorder.Header().Get("Cache-Control"))
	require.Equal(t, "application/json", recorder.Header().Get("Content-Type"))
	var decoded map[string]any
	require.NoError(t, json.Unmarshal(recorder.Body.Bytes(), &decoded))
	require.Equal(t, "00000000-0000-4000-8000-00000000000b", decoded["operation_id"])
	require.Equal(t, "00000000-0000-4000-8000-000000000001", decoded["event_id"])
	require.Equal(t, "queued", decoded["status"])
	require.Len(t, decoded["payload_hash"], 64)

	// The registry receives the exact envelope: path, headers, body bytes, and
	// the raw 32-byte bearer secret used as the MAC key.
	require.Equal(t, 1, orchestrator.calls)
	require.Equal(t, http.MethodPost, orchestrator.ingress.Method)
	require.Equal(t, gameEventIntakePath, orchestrator.ingress.RawPath)
	require.Empty(t, orchestrator.ingress.RawQuery)
	require.Empty(t, orchestrator.ingress.Fragment)
	require.Equal(t, "1811808000", orchestrator.ingress.Timestamp)
	require.Equal(t, "00000000-0000-4000-8000-000000000009", orchestrator.ingress.Nonce)
	require.Equal(t, "00000000-0000-4000-8000-000000000001", orchestrator.ingress.IdempotencyKey)
	require.Equal(t, gameEventTestBody, string(orchestrator.ingress.Body))
	require.Equal(t, secret, orchestrator.ingress.Secret)
	require.Equal(t, principal.CredentialID, orchestrator.principal.CredentialID)
}

func TestGameEventIngressReplayedUsesOK(t *testing.T) {
	principal, _, _ := gameEventSignedBearer()
	handler := NewGameEventHandler(gameEventVerifierStub{principal: principal},
		&gameEventOrchestratorStub{intake: registry.GameEventIntake{Replayed: true,
			OperationID: uuid.New(), EventID: uuid.New(), Status: "succeeded", PayloadHash: "ab"}})
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
	require.Equal(t, http.StatusOK, recorder.Code)
}

func TestGameEventIngressMapsRegistryErrors(t *testing.T) {
	principal, _, _ := gameEventSignedBearer()
	cases := []struct {
		name   string
		err    error
		status int
		code   string
	}{
		{"credential", registry.ErrInvalidServiceCredential, http.StatusUnauthorized, "INVALID_GAME_SERVER_CREDENTIAL"},
		{"nonce reuse", registry.ErrGameEventNonceReuse, http.StatusConflict, "EVENT_NONCE_REUSE"},
		{"id conflict", registry.ErrGameEventIdConflict, http.StatusConflict, "EVENT_ID_CONFLICT"},
		{"invalid body", registry.ErrGameEventInvalid, http.StatusBadRequest, "INVALID_ARGUMENT"},
		{"authority", registry.ErrGameEventAuthority, http.StatusBadRequest, "INVALID_ARGUMENT"},
		{"unwired", registry.ErrGameEventStoreUnwired, http.StatusServiceUnavailable, "INVALID_GAME_EVENT_INTAKE_UNAVAILABLE"},
		{"db failure", errors.New("pool down"), http.StatusServiceUnavailable, "INVALID_GAME_EVENT_INTAKE_UNAVAILABLE"},
	}
	for _, item := range cases {
		t.Run(item.name, func(t *testing.T) {
			handler := NewGameEventHandler(gameEventVerifierStub{principal: principal},
				&gameEventOrchestratorStub{err: item.err})
			recorder := httptest.NewRecorder()
			handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
			require.Equal(t, item.status, recorder.Code)
			require.Equal(t, "no-store", recorder.Header().Get("Cache-Control"))
			require.Equal(t, item.code, sessionResponse(t, recorder)["error_code"])
		})
	}
}

func TestGameEventVerifierFailureIs401(t *testing.T) {
	handler := NewGameEventHandler(gameEventVerifierStub{err: registry.ErrInvalidServiceCredential},
		&gameEventOrchestratorStub{})
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
	require.Equal(t, http.StatusUnauthorized, recorder.Code)
	require.Equal(t, "INVALID_GAME_SERVER_CREDENTIAL", sessionResponse(t, recorder)["error_code"])
}

func TestGameEventUnwiredHandlerIs503(t *testing.T) {
	principal, _, _ := gameEventSignedBearer()
	require.Equal(t, http.StatusServiceUnavailable,
		serveGameEvent(t, NewGameEventHandler(nil, &gameEventOrchestratorStub{}), principal).Code)
	require.Equal(t, http.StatusServiceUnavailable,
		serveGameEvent(t, NewGameEventHandler(gameEventVerifierStub{principal: principal}, nil), principal).Code)
}

func serveGameEvent(t *testing.T, handler http.Handler, principal registry.ServicePrincipal) *httptest.ResponseRecorder {
	t.Helper()
	_ = principal
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
	return recorder
}

func TestGameEventEnvelopeDenialsBeforeOrchestrator(t *testing.T) {
	principal, _, _ := gameEventSignedBearer()
	denied := map[string]func(*http.Request){
		"wrong content type": func(r *http.Request) { r.Header.Set("Content-Type", "application/json") },
		"content type casing": func(r *http.Request) {
			r.Header.Set("Content-Type", "application/vnd.voice.game-event+json;version=1;charset=utf-8")
		},
		"duplicate signature": func(r *http.Request) {
			r.Header.Add("X-Voice-Signature", "v1=0000000000000000000000000000000000000000000000000000000000000000")
		},
		"duplicate key id": func(r *http.Request) {
			r.Header.Add("X-Voice-Key-Id", "00000000-0000-4000-8000-00000000000a")
		},
		"duplicate authorization": func(r *http.Request) {
			r.Header.Add("Authorization", "Bearer vgi1_forged_forged")
		},
		"missing timestamp":       func(r *http.Request) { r.Header.Del("X-Voice-Timestamp") },
		"missing nonce":           func(r *http.Request) { r.Header.Del("X-Voice-Nonce") },
		"missing idempotency key": func(r *http.Request) { r.Header.Del("Idempotency-Key") },
		"query string":            func(r *http.Request) { r.URL.RawQuery = "dry=true" },
		"body over cap": func(r *http.Request) {
			r.Body = io.NopCloser(bytes.NewReader(bytes.Repeat([]byte("x"), registry.GameEventMaxBodyBytes+1)))
		},
	}
	for name, mutate := range denied {
		t.Run(name, func(t *testing.T) {
			orchestrator := &gameEventOrchestratorStub{}
			handler := NewGameEventHandler(gameEventVerifierStub{principal: principal}, orchestrator)
			recorder := httptest.NewRecorder()
			handler.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, mutate))
			require.NotEqual(t, http.StatusAccepted, recorder.Code)
			require.NotEqual(t, http.StatusOK, recorder.Code)
			require.Equal(t, 0, orchestrator.calls, "denial must not reach intake")
		})
	}
}

func TestGameEventRouteCoexistsWithReservedNamespace(t *testing.T) {
	principal, _, _ := gameEventSignedBearer()
	orchestrator := &gameEventOrchestratorStub{intake: registry.GameEventIntake{Status: "queued"}}
	prefixHits := 0
	mux := http.NewServeMux()
	mux.Handle("/api/v1/game-integrations/events", NewGameEventHandler(gameEventVerifierStub{principal: principal}, orchestrator))
	mux.Handle("/api/v1/game-integrations/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		prefixHits++
		w.WriteHeader(http.StatusTeapot)
	}))
	mux.Handle("/api/v1/operations/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusLocked)
	}))
	recorder := httptest.NewRecorder()
	mux.ServeHTTP(recorder, gameEventRequest(t, gameEventTestBody, nil))
	require.Equal(t, http.StatusAccepted, recorder.Code)
	require.Equal(t, 1, orchestrator.calls)
	require.Equal(t, 0, prefixHits)

	// Other game-integration paths keep flowing to the existing owner handler.
	recorder = httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodPost, "/api/v1/game-integrations/applications", nil))
	require.Equal(t, http.StatusTeapot, recorder.Code)
	require.Equal(t, 1, prefixHits)

	// Operations lookups remain on their own handler; GET events is not routed.
	recorder = httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/operations/"+uuid.NewString(), nil))
	require.Equal(t, http.StatusLocked, recorder.Code)
	recorder = httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, gameEventIntakePath, nil))
	require.Equal(t, http.StatusNotFound, recorder.Code)
}
