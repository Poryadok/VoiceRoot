package store

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"sort"
	"strconv"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
	spacev1 "voice.app/voice/space/v1"
	userv1 "voice.app/voice/user/v1"
	"voice/backend/pkg/spaceaccountcapture"
	"voice/backend/space/internal/lifecycleprincipal"
)

// SpaceAccountCaptureClient must be constructed with the protected Space-only
// capture transport, including full request binding, mTLS, replay and deadlines.
// This interface is not an authorization grant to an ordinary User client.
type SpaceAccountCaptureClient interface {
	CaptureSpaceMemberAccountBindings(context.Context, *userv1.CaptureSpaceMemberAccountBindingsRequest) (*userv1.CaptureSpaceMemberAccountBindingsResponse, error)
}

var ErrAccountBanUnavailable = errors.New("complete account ban authority unavailable")

// AccountBanInput uses a durable intent identity, never a transport request/JTI.
// A retry must preserve every field. Public producer identity is a separate ABI.
type AccountBanInput struct {
	OperationID, SpaceID, AccountID, ActorProfileID uuid.UUID
	Reason                                          *string
	ProfileHint                                     *uuid.UUID
	DecisionStarted                                 time.Time                                 `json:"-"`
	InitiatingCall                                  *lifecycleprincipal.VerifiedAdmissionCall `json:"-"`
	Request                                         *spacev1.BanMemberRequest                 `json:"-"`
	Authorize                                       func(context.Context) error               `json:"-"`
}

type accountBanSource struct {
	entry         *userv1.SpaceAccountCaptureEntry
	nativeAccount uuid.UUID
}

type accountBanSnapshot struct {
	owner    uuid.UUID
	revision uint64
	sources  []accountBanSource
	request  *userv1.CaptureSpaceMemberAccountBindingsRequest
}

func deterministicBanBytes(m proto.Message) []byte {
	b, _ := (proto.MarshalOptions{Deterministic: true}).Marshal(m)
	return b
}

// Exact-episode qualification augments identity only. Unknown old episodes keep
// their original provenance, while a positive disagreement fails closed locally.
func readQualifiedSourceAccount(ctx context.Context, tx pgx.Tx, space uuid.UUID, entry *userv1.SpaceAccountCaptureEntry, known *uuid.UUID) (*uuid.UUID, error) {
	var version int64
	if err := tx.QueryRow(ctx, `SELECT version FROM schema_migrations WHERE NOT dirty`).Scan(&version); err != nil {
		return nil, err
	}
	if version != 50 && version != 51 {
		return known, nil
	}
	var account uuid.UUID
	err := tx.QueryRow(ctx, `SELECT account_id FROM space_account_qualifications WHERE space_id=$1 AND source_bytes=$2`, space, deterministicBanBytes(entry)).Scan(&account)
	if errors.Is(err, pgx.ErrNoRows) {
		return known, nil
	}
	if err != nil {
		return nil, err
	}
	if account == uuid.Nil || (known != nil && *known != account) {
		return nil, ErrAccountBanUnavailable
	}
	return &account, nil
}

// A pre50 partial ban may have left unknown LEGACY0 sources behind. Removing
// its flag would make those sources eligible again. Only exact local episode
// qualifications or immutable native account facts can prove that every still
// active/preparing source belongs to another account. Full Ban reconciliation
// supplies missing qualifications and retires the target sources; Unban never
// guesses identity or retires unrelated membership as a side effect.
func (s *SpaceStore) requireRetiredUnbanSources(ctx context.Context, space, target uuid.UUID) error {
	if s == nil || s.tx == nil {
		return ErrAccountBanUnavailable
	}
	rows, err := s.tx.Query(ctx, `SELECT true,profile_id,generation,publication_id,account_id,0::bigint
 FROM space_ordinary_member_heads WHERE space_id=$1 AND state IN ('ACTIVE','PREPARING')
 UNION ALL SELECT false,profile_id,generation,episode_id,NULL::uuid,owner_generation
 FROM space_community_member_heads WHERE space_id=$1 AND state='ACTIVE'`, space)
	if err != nil {
		return err
	}
	type source struct {
		entry *userv1.SpaceAccountCaptureEntry
		known *uuid.UUID
	}
	var sources []source
	for rows.Next() {
		var ordinary bool
		var profile, identity uuid.UUID
		var generation, owner uint64
		var known *uuid.UUID
		if err = rows.Scan(&ordinary, &profile, &generation, &identity, &known, &owner); err != nil {
			rows.Close()
			return err
		}
		entry := &userv1.SpaceAccountCaptureEntry{ProfileId: profile.String()}
		if ordinary {
			entry.Source = &userv1.SpaceAccountCaptureEntry_Ordinary{Ordinary: &userv1.SpaceOrdinaryPublicationIdentity{Generation: generation, PublicationId: identity.String()}}
		} else {
			entry.Source = &userv1.SpaceAccountCaptureEntry_Community{Community: &userv1.SpaceCommunityPublicationIdentity{OwnerGeneration: owner, MemberGeneration: generation, EpisodeId: identity.String()}}
		}
		sources = append(sources, source{entry: entry, known: known})
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return err
	}
	for _, source := range sources {
		account, err := readQualifiedSourceAccount(ctx, s.tx, space, source.entry, source.known)
		if err != nil {
			return err
		}
		if account == nil || *account == uuid.Nil || *account == target {
			return ErrAccountBanUnavailable
		}
	}
	return nil
}

// applyBanQualification is the shared per-entry validation core for Ban
// qualification facts: the batched cohort loader and the snapshot application
// loop run exactly this logic per entry, so batching changes no decision.
func applyBanQualification(source *accountBanSource, association string, revision uint64, qualifiedAccount uuid.UUID) error {
	if source.nativeAccount != uuid.Nil && source.nativeAccount != qualifiedAccount {
		return ErrAccountBanUnavailable
	}
	source.nativeAccount = qualifiedAccount
	source.entry.ExpectedAssociationId = association
	source.entry.ExpectedAssociationRevision = revision
	return nil
}

// banQualificationRow is one row of a batched Ban-internal qualification read:
// a single consistent snapshot query over the whole cohort replaces one QueryRow
// per entry. Per-entry validation still runs in applyBanQualification, so batching
// changes no decision. Duplicate source_bytes rows are recorded as duplicate so the
// caller can fail closed with pgx.ErrTooManyRows, exactly like a single QueryRow.
type banQualificationRow struct {
	association string
	revision    uint64
	account     uuid.UUID
	found       bool
	duplicate   bool
}

// loadBanQualificationBatch performs the batched Ban-internal qualification read:
// one consistent snapshot query per whole cohort instead of one QueryRow per entry.
// Per-entry validation stays in applyBanQualification so no decision changes, and
// duplicate source_bytes rows are recorded as duplicate so the caller can fail closed
// with pgx.ErrTooManyRows exactly like a single QueryRow would.
func loadBanQualificationBatch(ctx context.Context, tx pgx.Tx, space uuid.UUID, sources []accountBanSource) (map[string]banQualificationRow, error) {
	keys := [][]byte{}
	seen := map[string]bool{}
	for _, source := range sources {
		key := deterministicBanBytes(source.entry)
		encoded := hex.EncodeToString(key)
		if seen[encoded] {
			continue
		}
		seen[encoded] = true
		keys = append(keys, key)
	}
	batch := map[string]banQualificationRow{}
	if len(keys) == 0 {
		return batch, nil
	}
	rows, err := tx.Query(ctx, `SELECT source_bytes,association_id::text,association_revision,account_id FROM space_account_qualifications WHERE space_id=$1 AND source_bytes = ANY($2)`, space, keys)
	if err != nil {
		return map[string]banQualificationRow{}, err
	}
	for rows.Next() {
		var raw []byte
		var association string
		var revision uint64
		var account uuid.UUID
		if err = rows.Scan(&raw, &association, &revision, &account); err != nil {
			rows.Close()
			return map[string]banQualificationRow{}, err
		}
		key := hex.EncodeToString(raw)
		if prior, ok := batch[key]; ok && prior.found {
			prior.duplicate = true
			batch[key] = prior
		} else {
			batch[key] = banQualificationRow{association: association, revision: revision, account: account, found: true}
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return map[string]banQualificationRow{}, err
	}
	return batch, nil
}

// banPendingAdmissionRow is one row of the batched Ban-internal pending-admission
// read: one consistent snapshot query over the whole profile set replaces one
// FindCurrent QueryRow per profile. FindCurrent's exact obstruction shape is
// preserved so batching changes no decision, and duplicate PREPARING rows are
// recorded as duplicate so the caller can fail closed with pgx.ErrTooManyRows
// exactly like a single QueryRow.
type banPendingAdmissionRow struct {
	intent    *MemberAdmissionIntent
	duplicate bool
}

// loadBanPendingAdmissions performs the batched Ban-internal pending-admission
// read: one consistent snapshot query per whole profile set instead of FindCurrent
// per profile. The per-entry writes stay in invalidateMemberAdmission so no
// decision changes, and duplicate PREPARING rows for one profile are recorded as
// duplicate so the caller can fail closed with pgx.ErrTooManyRows exactly like a
// single QueryRow would.
func loadBanPendingAdmissions(ctx context.Context, tx pgx.Tx, space uuid.UUID, profiles []uuid.UUID) (map[uuid.UUID]banPendingAdmissionRow, error) {
	batch := map[uuid.UUID]banPendingAdmissionRow{}
	if len(profiles) == 0 {
		return batch, nil
	}
	rows, err := tx.Query(ctx, `SELECT `+memberAdmissionColumns+` FROM space_member_admission_intents i
 WHERE i.space_id=$1 AND i.profile_id=ANY($2::uuid[]) AND i.state='PREPARING' AND EXISTS(
 SELECT 1 FROM space_ordinary_member_heads h WHERE h.space_id=i.space_id AND h.profile_id=i.profile_id
 AND h.generation=i.generation AND h.publication_id=i.operation_id AND h.state='PREPARING')`, space, profiles)
	if err != nil {
		return map[uuid.UUID]banPendingAdmissionRow{}, err
	}
	for rows.Next() {
		intent, _, err := scanMemberAdmission(rows)
		if err != nil {
			rows.Close()
			return map[uuid.UUID]banPendingAdmissionRow{}, err
		}
		if prior, ok := batch[intent.Input.ProfileID]; ok {
			prior.duplicate = true
			batch[intent.Input.ProfileID] = prior
		} else {
			batch[intent.Input.ProfileID] = banPendingAdmissionRow{intent: intent}
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return map[uuid.UUID]banPendingAdmissionRow{}, err
	}
	return batch, nil
}

// Snapshot is short and local. ALL current/potential sources, including retired
// community heads retained by a roster, are included without a page limit.
func (s *SpaceStore) accountBanSnapshot(ctx context.Context, space, operation uuid.UUID) (*accountBanSnapshot, error) {
	if s.tx == nil {
		return nil, ErrAccountBanUnavailable
	}
	var version int64
	if err := s.tx.QueryRow(ctx, `SELECT version FROM schema_migrations WHERE NOT dirty`).Scan(&version); err != nil || version != 50 && version != 51 {
		return nil, ErrAccountBanUnavailable
	}
	if err := checkMemberAuthorityCatalog(ctx, s.tx); err != nil {
		return nil, err
	}
	b := &accountBanSnapshot{}
	if err := s.tx.QueryRow(ctx, `SELECT owner_profile_id FROM spaces WHERE id=$1`, space).Scan(&b.owner); err != nil {
		return nil, err
	}
	var err error
	b.revision, err = spaceSourceRevision(ctx, s.tx, space.String())
	if err != nil {
		return nil, err
	}
	rows, err := s.tx.Query(ctx, `SELECT profile_id,generation,publication_id,account_id FROM space_ordinary_member_heads
 WHERE space_id=$1 AND state IN ('ACTIVE','PREPARING') ORDER BY profile_id`, space)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var profile, publication uuid.UUID
		var generation uint64
		var account *uuid.UUID
		if err = rows.Scan(&profile, &generation, &publication, &account); err != nil {
			rows.Close()
			return nil, err
		}
		source := accountBanSource{entry: &userv1.SpaceAccountCaptureEntry{ProfileId: profile.String(), Source: &userv1.SpaceAccountCaptureEntry_Ordinary{Ordinary: &userv1.SpaceOrdinaryPublicationIdentity{Generation: generation, PublicationId: publication.String()}}}}
		if account != nil {
			source.nativeAccount = *account
		}
		b.sources = append(b.sources, source)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	rows, err = s.tx.Query(ctx, `SELECT h.profile_id,h.owner_generation,h.generation,h.episode_id FROM space_community_member_heads h
 WHERE h.space_id=$1 AND (h.state='ACTIVE' OR EXISTS(SELECT 1 FROM community_roster_members m WHERE m.space_id=h.space_id AND m.profile_id=h.profile_id)) ORDER BY h.profile_id`, space)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var profile, episode uuid.UUID
		var owner, generation uint64
		if err = rows.Scan(&profile, &owner, &generation, &episode); err != nil {
			rows.Close()
			return nil, err
		}
		b.sources = append(b.sources, accountBanSource{entry: &userv1.SpaceAccountCaptureEntry{ProfileId: profile.String(), Source: &userv1.SpaceAccountCaptureEntry_Community{Community: &userv1.SpaceCommunityPublicationIdentity{OwnerGeneration: owner, MemberGeneration: generation, EpisodeId: episode.String()}}}})
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	qualifications, loadErr := loadBanQualificationBatch(ctx, s.tx, space, b.sources)
	if loadErr != nil {
		return nil, loadErr
	}
	ownerPresent := false
	for i := range b.sources {
		source := &b.sources[i]
		if source.entry.ProfileId == b.owner.String() {
			ownerPresent = true
		}
		qualification := qualifications[hex.EncodeToString(deterministicBanBytes(source.entry))]
		if qualification.duplicate {
			return nil, pgx.ErrTooManyRows
		}
		if qualification.found {
			applyErr := applyBanQualification(source, qualification.association, qualification.revision, qualification.account)
			if applyErr != nil {
				return nil, applyErr
			}
		}
	}
	if !ownerPresent || b.revision <= 0 {
		return nil, ErrAccountBanUnavailable
	}
	sort.Slice(b.sources, func(i, j int) bool {
		return bytes.Compare(deterministicBanBytes(b.sources[i].entry), deterministicBanBytes(b.sources[j].entry)) < 0
	})
	cohort := &userv1.SpaceAccountCaptureCohort{}
	for _, source := range b.sources {
		cohort.Entries = append(cohort.Entries, source.entry)
	}
	b.request = &userv1.CaptureSpaceMemberAccountBindingsRequest{Protocol: 1, OperationId: operation.String(), SpaceId: space.String(), Purpose: userv1.SpaceAccountCapturePurpose_SPACE_ACCOUNT_CAPTURE_PURPOSE_BAN_PREFLIGHT, Cohort: cohort, CohortDigest: spaceaccountcapture.CohortDigest(cohort)}
	if spaceaccountcapture.ValidateRequest(b.request) != nil {
		return nil, ErrAccountBanUnavailable
	}
	return b, nil
}

// accountBanCoverage validates identity independently of profile eligibility:
// frozen/soft-deleted ASSOCIATED rows still match. A genuine terminal fact needs
// its separate exact-source reconciliation before a ban retry; it is not a
// license to retire unrelated sources inside an otherwise invalid account ban.
func accountBanCoverage(in AccountBanInput, snapshot *accountBanSnapshot, response *userv1.CaptureSpaceMemberAccountBindingsResponse) ([]uuid.UUID, error) {
	if snapshot == nil || spaceaccountcapture.ValidateResponse(snapshot.request, response) != nil {
		return nil, ErrAccountBanUnavailable
	}
	accounts := map[uuid.UUID]uuid.UUID{}
	for i, result := range response.Results {
		if result.Outcome != userv1.SpaceAccountCaptureOutcome_SPACE_ACCOUNT_CAPTURE_OUTCOME_ASSOCIATED {
			return nil, ErrAccountBanUnavailable
		}
		profile := uuid.MustParse(result.Entry.ProfileId)
		account := uuid.MustParse(result.AccountId)
		if known := snapshot.sources[i].nativeAccount; known != uuid.Nil && known != account {
			return nil, ErrAccountBanUnavailable
		}
		if prior, ok := accounts[profile]; ok && prior != account {
			return nil, ErrAccountBanUnavailable
		}
		accounts[profile] = account
	}
	ownerAccount, ok := accounts[snapshot.owner]
	if !ok {
		return nil, ErrAccountBanUnavailable
	}
	if ownerAccount == in.AccountID {
		return nil, ErrCannotBanOwner
	}
	if in.ProfileHint != nil {
		if account, ok := accounts[*in.ProfileHint]; !ok {
			// The hinted profile is absent from this capture. Legacy callers
			// fail closed; a chunked caller may legitimately be here because an
			// earlier committed chunk of THIS operation retired the hinted
			// profile, so the qualification-history check in the retirement TX
			// decides (accountBanHintDeferred). A present-but-wrong hint stays
			// fail-closed for both.
			if !in.Request.GetChunkedRetirementSupported() {
				return nil, ErrMemberAdmissionConflict
			}
		} else if account != in.AccountID {
			return nil, ErrMemberAdmissionConflict
		}
	}
	var matches []uuid.UUID
	for profile, account := range accounts {
		if account == in.AccountID {
			matches = append(matches, profile)
		}
	}
	return normalizedOwnershipSpaceIDs(matches), nil
}

// accountBanHintDeferred reports whether a chunked ban may proceed with the
// hinted profile absent from the current capture response: an earlier
// committed chunk of THIS operation retired it, so the retirement TX must
// qualify that history before any retire write. Legacy callers never defer —
// an unknown hint stays fail-closed inside accountBanCoverage — and a hint
// that is present but wrong fails closed before this helper matters.
func accountBanHintDeferred(in AccountBanInput, response *userv1.CaptureSpaceMemberAccountBindingsResponse) bool {
	if in.ProfileHint == nil || !in.Request.GetChunkedRetirementSupported() || response == nil {
		return false
	}
	for _, result := range response.Results {
		if result.Entry.ProfileId == in.ProfileHint.String() {
			return false
		}
	}
	return true
}

// reconstructAccountBanMatched rebuilds the full matched set for a chunked
// account ban at its final COMMITTED: every profile qualified for the target
// account under any capture attempt of THIS operation, unioned with the final
// window's live matches, deduplicated and normalized exactly like the
// single-shot coverage result (profile_id ASC). The live union compensates
// the P4 re-ban edge: qualifications are never deleted outside permanent
// purge, so a re-ban of a previously banned association reuses the old row
// via ON CONFLICT DO NOTHING and its operation_id stays with the earlier
// operation.
func reconstructAccountBanMatched(ctx context.Context, tx pgx.Tx, intent *moderationIntent, target uuid.UUID, live []uuid.UUID) ([]uuid.UUID, error) {
	rows, err := tx.Query(ctx, `SELECT DISTINCT profile_id FROM space_account_qualifications
 WHERE space_id=$1 AND account_id=$2
 AND operation_id IN (SELECT capture_id FROM space_account_ban_captures WHERE actor_profile_id=$3 AND client_operation_id=$4 AND space_id=$1)
 UNION SELECT unnest($5::uuid[])`, intent.space, target, intent.actor, intent.operation, live)
	if err != nil {
		return nil, err
	}
	var profiles []uuid.UUID
	for rows.Next() {
		var profile uuid.UUID
		if err = rows.Scan(&profile); err != nil {
			rows.Close()
			return nil, err
		}
		profiles = append(profiles, profile)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	return normalizedOwnershipSpaceIDs(profiles), nil
}

// BanAccount owns the stable public intent, immutable private capture attempts,
// and one guarded retirement. No remote observation runs under a Space fence.
// accountBanChunkSize caps how many matched profiles one Ban RPC retires when
// the caller set BanMemberRequest.chunked_retirement_supported. Calibration
// (ExecPlan space-ban-schema-trigger-reduction M2): ~0.5s fixed per RPC plus
// ~44ms per profile keeps a 35-profile chunk near ~2s, inside the 5s admission
// observation lease with margin to the 3.5s receipt bar. Integration tests may
// override it; the bar is fixed, the chunk size is not.
var accountBanChunkSize = 35

// BanAccount retires every source qualified for in.AccountID under one stable
// logical intent and reports whether the operation is complete. A caller that
// set chunked_retirement_supported may receive (false, nil) after one committed
// chunk: the chunk's identity facts, retirements and progress release are
// durable, the operation stays CAPTURING, and repeating the byte-identical
// request drives the next chunk. (true, nil) publishes the ban head, audit and
// the COMMITTED intent; a legacy single-shot caller always receives (true, nil)
// on success.
func (s *SpaceStore) BanAccount(ctx context.Context, in AccountBanInput) (bool, error) {
	if s == nil || s.Pool == nil || s.tx != nil || in.InitiatingCall == nil || in.Request == nil {
		return false, ErrAccountBanUnavailable
	}
	if in.SpaceID == uuid.Nil || in.AccountID == uuid.Nil || in.ActorProfileID == uuid.Nil || (in.ProfileHint != nil && *in.ProfileHint == uuid.Nil) {
		return false, status.Error(codes.InvalidArgument, "invalid ban selector")
	}
	in.Request = proto.Clone(in.Request).(*spacev1.BanMemberRequest)
	if in.Reason != nil {
		value := *in.Reason
		in.Reason = &value
	}
	if in.ProfileHint != nil {
		value := *in.ProfileHint
		in.ProfileHint = &value
	}
	intent, err := newModerationIntent(in.InitiatingCall, in.Request, in.SpaceID, "BAN")
	if err != nil {
		return false, err
	}
	if intent.actor != in.ActorProfileID || (in.OperationID != uuid.Nil && intent.operation != in.OperationID) {
		return false, ErrMemberAdmissionConflict
	}
	want := &spacev1.BanMemberRequest{SpaceId: in.SpaceID.String(), AccountId: in.AccountID.String(), Reason: in.Reason}
	want.ChunkedRetirementSupported = in.Request.GetChunkedRetirementSupported()
	if in.ProfileHint != nil {
		value := in.ProfileHint.String()
		want.ProfileId = &value
	}
	field := want.ProtoReflect().Descriptor().Fields().ByName("operation_id")
	if field == nil {
		return false, ErrAccountBanUnavailable
	}
	want.ProtoReflect().Set(field, in.Request.ProtoReflect().Get(field))
	if !proto.Equal(want, in.Request) {
		return false, status.Error(codes.InvalidArgument, "invalid ban request")
	}
	replay, err := s.probeModerationIntent(ctx, intent)
	if err != nil {
		return false, err
	}
	if replay {
		return true, nil
	}
	if in.Authorize == nil || s.AccountCaptures == nil {
		return false, ErrAccountBanUnavailable
	}
	if err = in.Authorize(ctx); err != nil {
		return false, err
	}
	replay, err = s.claimModerationIntent(ctx, intent)
	if err != nil {
		return false, err
	}
	if replay {
		return true, nil
	}
	committed := false
	complete := false
	defer func() {
		if !committed {
			s.releaseModerationIntent(ctx, intent)
		}
	}()
	for {
		if _, err = in.InitiatingCall.Remaining(in.Request); err != nil {
			return false, err
		}
		var snapshot *accountBanSnapshot
		var sequence int64
		err = s.withModerationIntentScope(ctx, intent, func(scoped *SpaceStore) error {
			root, err := scoped.requireCurrentModerationExecution(ctx, intent)
			if err != nil {
				return err
			}
			if err = scoped.requireModerationActor(ctx, intent); err != nil {
				return err
			}
			captureID := uuid.New()
			if root.selected != nil {
				captureID = *root.selected
			}
			snapshot, err = scoped.accountBanSnapshot(ctx, in.SpaceID, captureID)
			if err != nil {
				return err
			}
			sequence = root.sequence
			if root.selected != nil {
				var manifest []byte
				var revision uint64
				var owner uuid.UUID
				err = scoped.tx.QueryRow(ctx, `SELECT cohort_bytes,source_revision,owner_profile_id FROM space_account_ban_captures
     WHERE capture_id=$1 AND actor_profile_id=$2 AND client_operation_id=$3 AND space_id=$4 AND attempt_seq=$5`, captureID, intent.actor, intent.operation, intent.space, sequence).Scan(&manifest, &revision, &owner)
				if err != nil {
					return err
				}
				if revision == snapshot.revision && owner == snapshot.owner && bytes.Equal(manifest, deterministicBanBytes(snapshot.request)) {
					return nil
				}
				captureID = uuid.New()
				snapshot.request.OperationId = captureID.String()
			}
			sequence++
			_, err = scoped.tx.Exec(ctx, `INSERT INTO space_account_ban_captures(capture_id,actor_profile_id,client_operation_id,space_id,attempt_seq,cohort_bytes,cohort_digest,source_revision,owner_profile_id)
    VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9)`, captureID, intent.actor, intent.operation, intent.space, sequence, deterministicBanBytes(snapshot.request), snapshot.request.CohortDigest, snapshot.revision, snapshot.owner)
			if err != nil {
				return err
			}
			tag, err := scoped.tx.Exec(ctx, `UPDATE space_account_ban_operations SET selected_capture_id=$5,selected_attempt_seq=$6
    WHERE actor_profile_id=$1 AND client_operation_id=$2 AND body_sha256=$3 AND execution_id=$4 AND state='CAPTURING'
    AND selected_capture_id IS NOT DISTINCT FROM $7::uuid AND selected_attempt_seq=$8 AND clock_timestamp()<execution_expires_at`, intent.actor, intent.operation, intent.body, intent.execution, captureID, sequence, root.selected, root.sequence)
			if err != nil {
				return err
			}
			if tag.RowsAffected() != 1 {
				return ErrAccountBanUnavailable
			}
			return nil
		})
		if err != nil {
			return false, err
		}
		remaining, err := in.InitiatingCall.Remaining(in.Request)
		if err != nil {
			return false, err
		}
		callStarted := time.Now()
		callCtx, cancel := context.WithTimeout(ctx, min(2*time.Second, remaining))
		response, err := s.AccountCaptures.CaptureSpaceMemberAccountBindings(callCtx, proto.Clone(snapshot.request).(*userv1.CaptureSpaceMemberAccountBindingsRequest))
		callErr := callCtx.Err()
		cancel()
		if err != nil || callErr != nil || time.Since(callStarted) >= 2*time.Second {
			return false, ErrAccountBanUnavailable
		}
		if response != nil {
			response = proto.Clone(response).(*userv1.CaptureSpaceMemberAccountBindingsResponse)
		}
		profiles, err := accountBanCoverage(in, snapshot, response)
		if err != nil {
			if errors.Is(err, ErrAccountBanUnavailable) {
				if diagnostic := s.recordAccountBanReconciliation(ctx, intent, snapshot, response); diagnostic != nil {
					return false, errors.Join(ErrAccountBanUnavailable, diagnostic)
				}
			}
			return false, err
		}
		// Chunked retirement: one RPC retires at most accountBanChunkSize matched
		// profiles — the first min(K, len) of the deterministic profile_id ASC set.
		// The operation is final when the whole matched set fits (including the
		// empty set); the legacy path always retires in one shot. Qualifications
		// still cover the whole capture response: excluding operation-attributed
		// profiles would empty a later chunk while earlier retirements are durable.
		chunked := in.Request.GetChunkedRetirementSupported()
		slice, final := profiles, true
		if chunked && len(profiles) > accountBanChunkSize {
			slice, final = profiles[:accountBanChunkSize], false
		}
		selected := uuid.MustParse(snapshot.request.OperationId)
		err = s.withModerationIntentScope(ctx, intent, func(scoped *SpaceStore) error {
			root, err := scoped.requireCurrentModerationExecution(ctx, intent)
			if err != nil {
				return err
			}
			if root.selected == nil || *root.selected != selected || root.sequence != sequence {
				return ErrAccountBanUnavailable
			}
			if err = scoped.requireModerationActor(ctx, intent); err != nil {
				return err
			}
			current, err := scoped.accountBanSnapshot(ctx, in.SpaceID, selected)
			if err != nil {
				return err
			}
			if current.owner != snapshot.owner || current.revision != snapshot.revision || !proto.Equal(current.request, snapshot.request) {
				return errAccountBanReplan
			}
			if accountBanHintDeferred(in, response) {
				// The hinted profile is absent from this chunk's coverage because an
				// earlier committed chunk of THIS operation retired it. Require its
				// qualification history under this operation's captures before any
				// retire write; a genuinely wrong or unknown hint still fails closed.
				var hinted bool
				if err = scoped.tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM space_account_qualifications WHERE space_id=$1 AND profile_id=$2 AND account_id=$3 AND operation_id IN (SELECT capture_id FROM space_account_ban_captures WHERE actor_profile_id=$4 AND client_operation_id=$5 AND space_id=$1))`, in.SpaceID, *in.ProfileHint, in.AccountID, intent.actor, intent.operation).Scan(&hinted); err != nil {
					return err
				}
				if !hinted {
					return ErrMemberAdmissionConflict
				}
			}
			capture, err := scoped.captureMemberMutationIfPresent(ctx, in.SpaceID, slice)
			if err != nil {
				return err
			}
			// The whole qualified cohort publishes identity facts with one INSERT VALUES
			// statement per 500-entry chunk instead of one Exec per entry. ON CONFLICT
			// stays DO NOTHING exactly per VALUES tuple, and as before the write count
			// is not inspected (the per-entry Exec discarded RowsAffected). INSERT VALUES
			// keeps every byte[]/uuid/string witness in the same column-typed context as
			// the single-entry INSERT. The batched SELECT verification that follows still
			// revalidates every written row, so no decision changes, and the INSERT
			// trigger set still fires once per actually written row.
			var qualSources []accountBanSource
			for _, result := range response.Results {
				entry := proto.Clone(result.Entry).(*userv1.SpaceAccountCaptureEntry)
				entry.ExpectedAssociationId = ""
				entry.ExpectedAssociationRevision = 0
				qualSources = append(qualSources, accountBanSource{entry: entry})
			}
			for start := 0; start < len(response.Results); start += 500 {
				end := start + 500
				if end > len(response.Results) {
					end = len(response.Results)
				}
				qualSQL := "INSERT INTO space_account_qualifications(space_id,source_bytes,profile_id,account_id,association_id,association_revision,owner_receipt_digest,result_bytes,operation_id) VALUES "
				qualArgs := []any{in.SpaceID, snapshot.request.OperationId}
				qualSep := ""
				for i := start; i < end; i++ {
					result := response.Results[i]
					qualSQL += qualSep + `($1,$` + strconv.Itoa(len(qualArgs)+1) + `,$` + strconv.Itoa(len(qualArgs)+2) + `,$` + strconv.Itoa(len(qualArgs)+3) + `,$` + strconv.Itoa(len(qualArgs)+4) + `,$` + strconv.Itoa(len(qualArgs)+5) + `,$` + strconv.Itoa(len(qualArgs)+6) + `,$` + strconv.Itoa(len(qualArgs)+7) + `,$2)`
					qualSep = ","
					qualArgs = append(qualArgs, deterministicBanBytes(qualSources[i].entry), result.Entry.ProfileId, result.AccountId, result.AssociationId, result.AssociationRevision, result.OwnerReceiptDigest, deterministicBanBytes(result))
				}
				qualSQL += " ON CONFLICT(space_id,source_bytes) DO NOTHING"
				if _, err = scoped.tx.Exec(ctx, qualSQL, qualArgs...); err != nil {
					return err
				}
			}
			verifications, qualErr := loadBanQualificationBatch(ctx, scoped.tx, in.SpaceID, qualSources)
			if qualErr != nil {
				// loadBanQualificationBatch returns the raw query error; the per-entry verify
				// mapped any read failure to ErrAccountBanUnavailable, so keep that mapping.
				return ErrAccountBanUnavailable
			}
			// The batched SELECT revalidates each written row against its expected identity;
			// an absent row, a duplicate row or any field mismatch is the same
			// ErrAccountBanUnavailable the per-entry QueryRow returned.
			for i := range response.Results {
				qualification := verifications[hex.EncodeToString(deterministicBanBytes(qualSources[i].entry))]
				expected := response.Results[i]
				accountExpected, accountErr := uuid.Parse(expected.AccountId)
				if accountErr != nil || qualification.duplicate || !qualification.found || qualification.account != accountExpected || qualification.association != expected.AssociationId || qualification.revision != expected.AssociationRevision {
					return ErrAccountBanUnavailable
				}
			}
			// One batched pending-admission read replaces the FindCurrent QueryRow per
			// profile; the per-entry invalidate writes stay exactly as before, so no
			// decision changes. A duplicate PREPARING row for one profile fails closed
			// with pgx.ErrTooManyRows just like a single QueryRow did.
			pendingAdmissions, pendingErr := loadBanPendingAdmissions(ctx, scoped.tx, in.SpaceID, slice)
			if pendingErr != nil {
				// loadBanPendingAdmissions passes the raw query error through, matching
				// the FindCurrent per-profile passthrough.
				return pendingErr
			}
			for _, profile := range slice {
				admission := pendingAdmissions[profile]
				if admission.duplicate {
					// More than one PREPARING obstruction for one profile: a single
					// FindCurrent QueryRow returned pgx.ErrTooManyRows.
					return pgx.ErrTooManyRows
				}
				if admission.intent == nil {
					// No PREPARING obstruction: FindCurrent returned pgx.ErrNoRows and
					// retirePendingMemberAdmission skipped the writes.
					continue
				}
				if err = scoped.invalidateMemberAdmission(ctx, admission.intent); err != nil {
					// The raw write error passes through unchanged.
					return err
				}
			}
			// One statement still invokes every source guard/observer for the
			// chunk's qualified slice; no trigger or profile is bypassed.
			if _, err = scoped.tx.Exec(ctx, `DELETE FROM space_members WHERE space_id=$1 AND profile_id=ANY($2::uuid[])`, in.SpaceID, slice); err != nil {
				return err
			}
			// The suppression INSERT, the roster revocation UPDATE and the timeouts
			// DELETE now address the chunk's qualified slice through one statement
			// each (profile_id=ANY(...)) instead of three statements per profile.
			// The three statements only touch rows owned by their own profile and
			// keep their original per-profile relative order, every guard/observer
			// trigger still runs for every affected row, and all three tags were
			// discarded, so slice batching changes no decision.
			if _, err = scoped.tx.Exec(ctx, `INSERT INTO space_account_ban_suppressions(space_id,profile_id,account_id,owner_generation,source_revision,episode_id,member_generation)
 SELECT h.space_id,h.profile_id,$3,h.owner_generation,COALESCE(a.roster_source_revision,0),h.episode_id,h.generation FROM space_community_member_heads h
 LEFT JOIN community_owner_authority a ON a.space_id=h.space_id WHERE h.space_id=$1 AND h.profile_id=ANY($2::uuid[])
 ON CONFLICT(space_id,profile_id) DO UPDATE SET owner_generation=EXCLUDED.owner_generation,source_revision=CASE WHEN EXCLUDED.owner_generation>space_account_ban_suppressions.owner_generation THEN EXCLUDED.source_revision ELSE GREATEST(space_account_ban_suppressions.source_revision,EXCLUDED.source_revision) END,episode_id=EXCLUDED.episode_id,member_generation=EXCLUDED.member_generation`, in.SpaceID, slice, in.AccountID); err != nil {
				return err
			}
			if _, err = scoped.tx.Exec(ctx, `UPDATE community_roster_members SET revoked_at=COALESCE(revoked_at,clock_timestamp()) WHERE space_id=$1 AND profile_id=ANY($2::uuid[])`, in.SpaceID, slice); err != nil {
				return err
			}
			if _, err = scoped.tx.Exec(ctx, `DELETE FROM space_member_timeouts WHERE space_id=$1 AND profile_id=ANY($2::uuid[])`, in.SpaceID, slice); err != nil {
				return err
			}
			if !final {
				// Committed progress marker for a non-final chunk: close this chunk's
				// mutation frame, then release the execution lease inside the same TX
				// (state stays CAPTURING, selection unchanged, legal per
				// space_account_ban_guard.links()). The ban head, audit and COMMITTED
				// transition publish only at the final chunk; a repeat of the
				// byte-identical request re-claims the same selection and retires the
				// next chunk.
				if capture == nil {
					return ErrAccountBanUnavailable
				}
				if err = scoped.finishEffectiveMemberMutations(ctx, capture); err != nil {
					return err
				}
				tag, err := scoped.tx.Exec(ctx, `UPDATE space_account_ban_operations SET execution_id=NULL,execution_expires_at=NULL
 WHERE actor_profile_id=$1 AND client_operation_id=$2 AND body_sha256=$3 AND execution_id=$4 AND state='CAPTURING'`, intent.actor, intent.operation, intent.body, intent.execution)
				if err != nil {
					return err
				}
				if tag.RowsAffected() != 1 {
					return ErrAccountBanUnavailable
				}
				return nil
			}
			if _, err = scoped.tx.Exec(ctx, `INSERT INTO space_bans(space_id,account_id,banned_by_profile_id,reason) VALUES($1,$2,$3,$4) ON CONFLICT(space_id,account_id) DO UPDATE SET banned_by_profile_id=EXCLUDED.banned_by_profile_id,reason=EXCLUDED.reason,banned_at=clock_timestamp()`, in.SpaceID, in.AccountID, in.ActorProfileID, in.Reason); err != nil {
				return err
			}
			if err = scoped.refreshEffectiveMemberCount(ctx, in.SpaceID); err != nil {
				return err
			}
			details, _ := json.Marshal(struct {
				Reason *string `json:"reason,omitempty"`
			}{in.Reason})
			if _, err = scoped.tx.Exec(ctx, `INSERT INTO audit_log(space_id,actor_profile_id,action,target_type,target_id,details) VALUES($1,$2,'member_banned','account',$3,$4::jsonb)`, in.SpaceID, in.ActorProfileID, in.AccountID, details); err != nil {
				return err
			}

			// A chunked ban commits the reconstructed full matched set (Option 2):
			// every profile qualified for the target account under any capture of
			// this operation, unioned with the final window's live matches. The
			// legacy single-shot path commits its coverage result unchanged.
			matched := profiles
			if chunked {
				matched, err = reconstructAccountBanMatched(ctx, scoped.tx, intent, in.AccountID, profiles)
				if err != nil {
					return err
				}
			}
			// Root commit is guarded while the native frame still exists. A deferred
			// database trigger repeats exact lease/selection/body checks at COMMIT.
			if err = scoped.commitModerationIntent(ctx, intent, &selected, sequence, deterministicBanBytes(response), matched); err != nil {
				return err
			}
			if capture == nil {
				return ErrAccountBanUnavailable
			}
			if err = scoped.finishEffectiveMemberMutations(ctx, capture); err != nil {
				return err
			}
			_, err = in.InitiatingCall.Remaining(in.Request)
			return err
		})
		if errors.Is(err, errAccountBanReplan) {
			continue
		}
		if err == nil {
			committed = true
			complete = final
		}
		return complete, err
	}
}

var errAccountBanReplan = errors.New("account ban cohort changed; replan same intent")

// Evidence failures produce only bounded private diagnostics for the exact
// selected manifest. They never turn terminal/unknown into an account guess or
// retire unrelated sources as a side effect of a failed public Ban.
func (s *SpaceStore) recordAccountBanReconciliation(ctx context.Context, intent *moderationIntent, snapshot *accountBanSnapshot, response *userv1.CaptureSpaceMemberAccountBindingsResponse) error {
	return s.withModerationIntentScope(ctx, intent, func(scoped *SpaceStore) error {
		root, err := scoped.requireCurrentModerationExecution(ctx, intent)
		if err != nil {
			return err
		}
		capture := uuid.MustParse(snapshot.request.OperationId)
		if root.selected == nil || *root.selected != capture {
			return ErrAccountBanUnavailable
		}
		valid := spaceaccountcapture.ValidateResponse(snapshot.request, response) == nil
		accounts := map[string]string{}
		for i, source := range snapshot.sources {
			reason := "INVALID_RESPONSE"
			var resultBytes []byte
			if valid {
				result := response.Results[i]
				switch result.Outcome {
				case userv1.SpaceAccountCaptureOutcome_SPACE_ACCOUNT_CAPTURE_OUTCOME_INCOMPLETE:
					reason = "INCOMPLETE"
				case userv1.SpaceAccountCaptureOutcome_SPACE_ACCOUNT_CAPTURE_OUTCOME_TERMINAL_PROFILE:
					reason = "TERMINAL_PROFILE"
				default:
					previous, seen := accounts[result.Entry.ProfileId]
					accounts[result.Entry.ProfileId] = result.AccountId
					if (source.nativeAccount == uuid.Nil || source.nativeAccount.String() == result.AccountId) && (!seen || previous == result.AccountId) {
						continue
					}
					reason = "CONTRADICTION"
				}
				resultBytes = deterministicBanBytes(result)
			}
			_, err = scoped.tx.Exec(ctx, `INSERT INTO space_account_ban_reconciliation(capture_id,space_id,execution_id,source_bytes,profile_id,reason,result_bytes)
 VALUES($1,$2,$3,$4,$5,$6,$7) ON CONFLICT(capture_id,source_bytes) DO NOTHING`, capture, intent.space, intent.execution, deterministicBanBytes(source.entry), source.entry.ProfileId, reason, resultBytes)
			if err != nil {
				return err
			}
		}
		return nil
	})
}

func (s *SpaceStore) UnbanAccount(ctx context.Context, call *lifecycleprincipal.VerifiedAdmissionCall, request *spacev1.UnbanMemberRequest, authorize func(context.Context) error) error {
	if s == nil || s.Pool == nil || s.tx != nil || call == nil || request == nil {
		return ErrAccountBanUnavailable
	}
	request = proto.Clone(request).(*spacev1.UnbanMemberRequest)
	space, err := canonicalLifecycleUUID(request.SpaceId)
	if err != nil {
		return err
	}
	account, err := canonicalLifecycleUUID(request.AccountId)
	if err != nil {
		return err
	}
	intent, err := newModerationIntent(call, request, space, "UNBAN")
	if err != nil {
		return err
	}
	replay, err := s.probeModerationIntent(ctx, intent)
	if err != nil || replay {
		return err
	}
	if authorize == nil {
		return ErrAccountBanUnavailable
	}
	if err = authorize(ctx); err != nil {
		return err
	}
	replay, err = s.claimModerationIntent(ctx, intent)
	if err != nil || replay {
		return err
	}
	committed := false
	defer func() {
		if !committed {
			s.releaseModerationIntent(ctx, intent)
		}
	}()
	err = s.withModerationIntentScope(ctx, intent, func(scoped *SpaceStore) error {
		if _, err := scoped.requireCurrentModerationExecution(ctx, intent); err != nil {
			return err
		}
		if err := scoped.requireModerationActor(ctx, intent); err != nil {
			return err
		}
		return scoped.unbanAccountWithOutcome(ctx, space, account, intent.actor, func() error {
			return scoped.commitModerationIntent(ctx, intent, nil, 0, []byte{}, nil)
		})
	})
	if err == nil {
		committed = true
	}
	return err
}
