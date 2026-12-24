package store

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"voice/backend/pkg/memberadmission"
	"voice/backend/role/internal/memberauthority"
)

var (
	ErrRoleOperationConflict    = errors.New("role operation identity already bound to another mutation")
	ErrOrdinaryBindingRequired  = errors.New("target has no eligible ordinary membership binding")
)

// MemberRoleOperation is a receiver-owned durable interactive Role mutation.
// The legacy three-field Assign/Revoke wire carries no operation identity, so
// the receiver owns one UUID per accepted request until the additive
// ROLE-MUTATION-OPERATION-v1 proto fields land. OperationID doubles as the
// contribution authorization id (1:1); AuditEventID is the fresh immutable
// audit-outbox identity committed atomically with the effect.
type MemberRoleOperation struct {
	SpaceID, ProfileID, RoleID uuid.UUID
	OperationID                uuid.UUID
	AuditEventID               uuid.UUID
	RequestBytes               []byte
}

func (op MemberRoleOperation) validate() error {
	if op.SpaceID == uuid.Nil || op.ProfileID == uuid.Nil || op.RoleID == uuid.Nil ||
		op.OperationID == uuid.Nil || op.AuditEventID == uuid.Nil || len(op.RequestBytes) == 0 {
		return fmt.Errorf("%w: incomplete member role operation", ErrScopeUnavailable)
	}
	return nil
}

// AssignQualifiedMemberRole publishes an interactive Role grant as a typed
// contribution bound to the target's exact current published ORDINARY
// selector. It never writes member_roles: an unresolved raw tuple cannot
// supply provenance and poisons every qualified reader. The operation runs
// inside the caller's fenced transaction; the fresh observation supplies
// lifecycle and availability only and is rechecked after lock acquisition.
func (s *RoleStore) AssignQualifiedMemberRole(ctx context.Context, operation MemberRoleOperation, observation memberauthority.Observation) error {
	return s.assignQualifiedMemberRole(ctx, operation, observation, func() error {
		if observation.SpaceID() != operation.SpaceID.String() || observation.ProfileID() != operation.ProfileID.String() || observation.ChatID() != "" || !observation.Available(time.Now()) {
			return ErrScopeUnavailable
		}
		return nil
	})
}

// RevokeQualifiedMemberRole retires the finite whole-role ordinary intent:
// every ORDINARY contribution of the exact (space, profile, role) is deleted
// and the request is always audited. Community contributions and historical
// admission evidence are out of scope. There is no receipt table and no
// conflict path; a revoke of an absent grant is an inert audited success.
func (s *RoleStore) RevokeQualifiedMemberRole(ctx context.Context, operation MemberRoleOperation, observation memberauthority.Observation) error {
	return s.revokeQualifiedMemberRole(ctx, operation, observation, func() error {
		if observation.SpaceID() != operation.SpaceID.String() || observation.ProfileID() != operation.ProfileID.String() || observation.ChatID() != "" || !observation.Available(time.Now()) {
			return ErrScopeUnavailable
		}
		return nil
	})
}

func (s *RoleStore) assignQualifiedMemberRole(ctx context.Context, op MemberRoleOperation, observation memberauthority.Observation, guard func() error) error {
	if err := op.validate(); err != nil {
		return err
	}
	if guard == nil {
		return fmt.Errorf("%w: missing member role authority guard", ErrScopeUnavailable)
	}
	space, profile, role := op.SpaceID, op.ProfileID, op.RoleID
	return s.WithinSpaces(ctx, []uuid.UUID{space}, func(scoped *RoleStore) error {
		if err := scoped.checkQualifiedRoleCatalog(ctx); err != nil {
			return err
		}
		if err := guard(); err != nil {
			return err
		}
		// Replay is keyed by the receiver-owned operation id alone. The stored
		// binding is durable historical evidence (c5): never compare it against
		// a source that has since moved on, and never re-enqueue the audit of
		// an already committed fact. A different identity under the same id is
		// a conflict, never a replacement.
		var boundSpace, boundProfile, boundRole uuid.UUID
		var sourceKind string
		var ownerGeneration int64
		err := scoped.db().QueryRow(ctx, `SELECT space_id,profile_id,role_id,source_kind,owner_generation FROM role_member_contributions WHERE id=$1`, op.OperationID).Scan(&boundSpace, &boundProfile, &boundRole, &sourceKind, &ownerGeneration)
		if err == nil {
			if boundSpace != space || boundProfile != profile || boundRole != role || sourceKind != "ORDINARY" || ownerGeneration != 0 {
				return ErrRoleOperationConflict
			}
			return guard()
		}
		if !errors.Is(err, pgx.ErrNoRows) {
			return err
		}
		binding, err := ordinaryMembershipBinding(observation, time.Now())
		if err != nil {
			return err
		}
		canonical, err := memberadmission.CanonicalMembershipBinding(binding)
		if err != nil {
			return err
		}
		generation := int64(binding.Ordinary.MembershipGeneration)
		var duplicate bool
		if err := scoped.db().QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM role_member_contributions WHERE space_id=$1 AND profile_id=$2 AND role_id=$3 AND source_kind='ORDINARY' AND source_binding=$4)`, space, profile, role, canonical).Scan(&duplicate); err != nil {
			return err
		}
		if duplicate {
			// The exact role is already contributed through the same current
			// binding under another authorization: this operation is audited,
			// but no second contribution row is manufactured.
			if err := scoped.EnqueueAuditEffect(ctx, op.AuditEventID, space, op.RequestBytes); err != nil {
				return err
			}
			return guard()
		}
		if err := guard(); err != nil {
			return err
		}
		if _, err := scoped.db().Exec(ctx, `INSERT INTO role_member_contributions(id,authorization_id,space_id,profile_id,role_id,source_binding,source_kind,membership_generation,owner_generation) VALUES($1,$1,$2,$3,$4,$5,'ORDINARY',$6,0)`, op.OperationID, space, profile, role, canonical, generation); err != nil {
			return err
		}
		if err := scoped.EnqueueAuditEffect(ctx, op.AuditEventID, space, op.RequestBytes); err != nil {
			return err
		}
		return guard()
	})
}

func (s *RoleStore) revokeQualifiedMemberRole(ctx context.Context, op MemberRoleOperation, observation memberauthority.Observation, guard func() error) error {
	if err := op.validate(); err != nil {
		return err
	}
	if guard == nil {
		return fmt.Errorf("%w: missing member role authority guard", ErrScopeUnavailable)
	}
	space, profile, role := op.SpaceID, op.ProfileID, op.RoleID
	return s.WithinSpaces(ctx, []uuid.UUID{space}, func(scoped *RoleStore) error {
		if err := scoped.checkQualifiedRoleCatalog(ctx); err != nil {
			return err
		}
		if err := guard(); err != nil {
			return err
		}
		// Finite whole-role intent (c5): one qualified revoke retires every
		// ordinary contribution of this exact role. Community contributions are
		// never compared or modified. The DELETE is permitted on the otherwise
		// insert-only contributions table and always audits.
		if _, err := scoped.db().Exec(ctx, `DELETE FROM role_member_contributions WHERE space_id=$1 AND profile_id=$2 AND role_id=$3 AND source_kind='ORDINARY'`, space, profile, role); err != nil {
			return err
		}
		if err := scoped.EnqueueAuditEffect(ctx, op.AuditEventID, space, op.RequestBytes); err != nil {
			return err
		}
		return guard()
	})
}

// ordinaryMembershipBinding resolves the target's single current published
// ORDINARY selector. Community-only targets have no interactive Role origin
// and are rejected; a retired or moved-on source is never substituted.
// memberauthority.ErrUnavailable never leaks: readers map it to Internal,
// while every scope failure here must surface as Unavailable.
func ordinaryMembershipBinding(observation memberauthority.Observation, now time.Time) (memberadmission.MembershipBinding, error) {
	bindings, err := observation.Bindings(now)
	if err != nil {
		return memberadmission.MembershipBinding{}, fmt.Errorf("%w: %w", ErrScopeUnavailable, err)
	}
	for _, binding := range bindings {
		if binding.Ordinary == nil {
			continue
		}
		if !observation.BindingEligible(binding, now) {
			return memberadmission.MembershipBinding{}, ErrOrdinaryBindingRequired
		}
		return binding, nil
	}
	return memberadmission.MembershipBinding{}, ErrOrdinaryBindingRequired
}
