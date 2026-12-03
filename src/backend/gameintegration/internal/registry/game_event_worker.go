package registry

import (
	"context"
	"errors"
	"time"

	"github.com/google/uuid"
)

// GameEventPublisher is the seam to the future GIS→Bot service-principal
// client for voice.bot.v1.BotService/PublishGameEvent. It is nil until the
// transport (mTLS endpoint, issuer/audience, JWKS pinning) is configured per
// ARCHITECTURE_REQUIREMENTS.md, so outbox rows durably wait instead of being
// dropped. A transport error must be reported as result.GRPCCode "UNAVAILABLE"
// with no message ID; the frozen mapping in GameEventPublicationDecision owns
// every other gRPC status.
type GameEventPublisher interface {
	PublishGameEvent(context.Context, GameEventPublicationClaim) (GameEventPublicationResult, error)
}

// GameEventOrchestrator owns intake and durable publication for T51 events.
// Publisher nil is the documented fail-closed state: intake queues rows and
// RunGameEventWorker is never started for the orchestrator.
type GameEventOrchestrator struct {
	Store     *Store
	Publisher GameEventPublisher
}

func NewGameEventOrchestrator(store *Store) *GameEventOrchestrator {
	return &GameEventOrchestrator{Store: store}
}

func (o *GameEventOrchestrator) AcceptGameEvent(ctx context.Context, principal ServicePrincipal,
	ingress GameEventIngress) (GameEventIntake, error) {
	if o == nil || o.Store == nil {
		return GameEventIntake{}, ErrGameEventStoreUnwired
	}
	return o.Store.AcceptGameEvent(ctx, principal, ingress)
}

func (o *GameEventOrchestrator) ClaimGameEventPublications(ctx context.Context, batch int) ([]GameEventPublicationClaim, error) {
	if o == nil || o.Store == nil {
		return nil, ErrGameEventStoreUnwired
	}
	return o.Store.ClaimGameEventPublications(ctx, batch)
}

func (o *GameEventOrchestrator) CompleteGameEventPublication(ctx context.Context, appID, envID, eventID,
	leaseToken uuid.UUID, result GameEventPublicationResult) error {
	if o == nil || o.Store == nil {
		return ErrGameEventStoreUnwired
	}
	return o.Store.CompleteGameEventPublication(ctx, appID, envID, eventID, leaseToken, result)
}

// PublishGameEventClaims performs one dispatch pass: it claims leased rows,
// sends each immutable intent through the publisher seam, and applies the
// frozen outcome mapping. Errors from the publisher are treated as transport
// failures (retryable UNAVAILABLE) because a lost response must never be
// reported as success. Returns ErrGameEventStoreUnwired without touching the
// queue when no store is configured.
func (o *GameEventOrchestrator) PublishGameEventClaims(ctx context.Context) error {
	if o == nil || o.Store == nil {
		return ErrGameEventStoreUnwired
	}
	if o.Publisher == nil {
		return nil
	}
	claims, err := o.Store.ClaimGameEventPublications(ctx, gameEventClaimBatch)
	if err != nil {
		return err
	}
	for _, claim := range claims {
		result, err := o.Publisher.PublishGameEvent(ctx, claim)
		if err != nil || result.GRPCCode == "" {
			result = GameEventPublicationResult{GRPCCode: "UNAVAILABLE"}
		}
		if err := o.Store.CompleteGameEventPublication(ctx, claim.ApplicationID, claim.EnvironmentID,
			claim.EventID, claim.LeaseToken, result); err != nil {
			if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
				return err
			}
			// A lost complete just means the lease fences a later retry; keep
			// draining the remaining claimed batch.
			continue
		}
	}
	return nil
}

// RunGameEventWorker polls the durable publication outbox. The database lease
// is the cross-process single-worker guard; cancellation never erases a
// claimed publication. Mirrors RunSessionWorker.
func RunGameEventWorker(ctx context.Context, orchestrator *GameEventOrchestrator, interval time.Duration) {
	if orchestrator == nil || orchestrator.Publisher == nil {
		return
	}
	if interval <= 0 {
		interval = gameEventWorkerTick
	}
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		if ctx.Err() != nil {
			return
		}
		_ = orchestrator.PublishGameEventClaims(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
