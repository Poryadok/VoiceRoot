package store

import (
	"context"
	"encoding/json"
	"strconv"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
)

func effectiveHeadFromPayload(raw []byte, cutover uuid.UUID) (effectiveHead, uuid.UUID, error) {
	var h effectiveHead
	if json.Unmarshal(raw, &h) != nil || !h.valid() || cutover == uuid.Nil {
		return effectiveHead{}, uuid.Nil, ErrEffectiveEpisodeUnavailable
	}
	return h, cutover, nil
}

type batchedEffectiveHead struct {
	head    effectiveHead
	cutover uuid.UUID
}

func loadEffectiveHeads(ctx context.Context, tx pgx.Tx, space uuid.UUID, profiles []uuid.UUID) (map[uuid.UUID]batchedEffectiveHead, error) {
	var ids []uuid.UUID
	for _, profile := range profiles {
		if profile != uuid.Nil {
			ids = append(ids, profile)
		}
	}
	result := map[uuid.UUID]batchedEffectiveHead{}
	if len(ids) == 0 {
		return result, nil
	}
	rows, err := tx.Query(ctx, `SELECT profile_id,jsonb_build_object(
 'Generation',generation,'RetiredThrough',retired_through,'Revision',ledger_revision,
 'EpisodeID',COALESCE(episode_id,'00000000-0000-0000-0000-000000000000'::uuid),
 'Active',state='ACTIVE','Known',boundary_state='KNOWN',
 'Since',COALESCE(history_visible_since,'0001-01-01 00:00:00+00'::timestamptz),
 'ObservedAt',observed_at,'Sources',jsonb_build_object('Ordinary',COALESCE(ordinary_witness,''),
 'Legacy',ordinary_legacy,'Community',COALESCE(community_witness,''),
 'CommunityUntil',COALESCE(community_until,'0001-01-01 00:00:00+00'::timestamptz))),cutover_id
 FROM space_effective_member_heads WHERE space_id=$1 AND profile_id = ANY($2) ORDER BY profile_id FOR UPDATE`, space, ids)
	if err != nil {
		return result, err
	}
	for rows.Next() {
		var profile uuid.UUID
		var raw []byte
		var cutover uuid.UUID
		if err = rows.Scan(&profile, &raw, &cutover); err != nil {
			rows.Close()
			return result, err
		}
		head, found, e := effectiveHeadFromPayload(raw, cutover)
		if e != nil {
			rows.Close()
			return result, e
		}
		if result[profile].cutover != uuid.Nil {
			rows.Close()
			return result, ErrEffectiveEpisodeUnavailable
		}
		result[profile] = batchedEffectiveHead{head: head, cutover: found}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return result, err
	}
	return result, nil
}

// saveEffectiveHead is only a CAS persistence primitive. It neither admits a
// caller-supplied source nor proves native writer coverage/cutover by itself.
// No source transaction may commit until its final native revision/time fence
// succeeds. The protected report route is not activated by this primitive.
func saveEffectiveHead(ctx context.Context, tx pgx.Tx, space, profile, cutover uuid.UUID, oldRevision int64, h effectiveHead) error {
	if tx == nil || space == uuid.Nil || profile == uuid.Nil || cutover == uuid.Nil || !h.valid() || oldRevision < 0 || h.Revision != oldRevision+1 {
		return ErrEffectiveEpisodeUnavailable
	}
	var isolation string
	if err := tx.QueryRow(ctx, `SHOW transaction_isolation`).Scan(&isolation); err != nil || isolation != "read committed" {
		return ErrEffectiveEpisodeUnavailable
	}
	state := "NONE"
	if h.Active {
		state = "ACTIVE"
	} else if h.Generation > 0 {
		state = "RETIRED"
	}
	boundary := "UNKNOWN"
	if h.Known {
		boundary = "KNOWN"
	}
	var episode any
	if h.EpisodeID != uuid.Nil {
		episode = h.EpisodeID
	}
	var since any
	if h.Known {
		since = h.Since
	}
	var ordinary, community, communityUntil, covered any
	if h.Sources.Ordinary != "" {
		ordinary = h.Sources.Ordinary
		covered = pgtype.Timestamptz{InfinityModifier: pgtype.Infinity, Valid: true}
	}
	if h.Sources.Community != "" {
		community = h.Sources.Community
		communityUntil = h.Sources.CommunityUntil
		if covered == nil {
			covered = h.Sources.CommunityUntil
		}
	}
	args := []any{space, profile, h.Generation, h.RetiredThrough, h.Revision, episode, state, boundary, since, covered, h.ObservedAt, cutover, ordinary, h.Sources.Legacy, community, communityUntil}
	var err error
	var count int64
	if oldRevision == 0 {
		tag, e := tx.Exec(ctx, `INSERT INTO space_effective_member_heads(space_id,profile_id,generation,retired_through,ledger_revision,episode_id,state,boundary_state,history_visible_since,covered_until,observed_at,cutover_id,ordinary_witness,ordinary_legacy,community_witness,community_until)
 VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16) ON CONFLICT DO NOTHING`, args...)
		err = e
		count = tag.RowsAffected()
	} else {
		args = append(args, oldRevision)
		tag, e := tx.Exec(ctx, `UPDATE space_effective_member_heads SET generation=$3,retired_through=$4,ledger_revision=$5,episode_id=$6,state=$7,boundary_state=$8,history_visible_since=$9,covered_until=$10,observed_at=$11,ordinary_witness=$13,ordinary_legacy=$14,community_witness=$15,community_until=$16 WHERE space_id=$1 AND profile_id=$2 AND cutover_id=$12 AND ledger_revision=$17`, args...)
		err = e
		count = tag.RowsAffected()
	}
	if err != nil || count != 1 {
		return ErrEffectiveEpisodeUnavailable
	}
	// Final time is sampled after the write (which may have waited on a row).
	var finished time.Time
	if err = tx.QueryRow(ctx, `SELECT clock_timestamp()`).Scan(&finished); err != nil || finished.Before(h.ObservedAt) || !h.Sources.equal(h.Sources.at(finished)) || (!h.bridgeUntil.IsZero() && !finished.Before(h.bridgeUntil)) {
		return ErrEffectiveEpisodeUnavailable
	}
	return nil
}

type effectiveHeadWrite struct {
	profile, cutover uuid.UUID
	oldRevision      int64
	head             effectiveHead
}

// effectiveHeadWriteChunk keeps both batched write statements within the pgx
// bind-parameter limit: one shared space witness plus 16 witnesses per pending
// CAS at most.
const effectiveHeadWriteChunk = 250

// effectiveHeadRowValues mirrors the value construction of the single-row
// saveEffectiveHead primitive exactly, returning the 15 per-row witnesses in the
// batched statements' canonical column order.
func effectiveHeadRowValues(item effectiveHeadWrite) []any {
	h := item.head
	state := "NONE"
	if h.Active {
		state = "ACTIVE"
	} else if h.Generation > 0 {
		state = "RETIRED"
	}
	boundary := "UNKNOWN"
	if h.Known {
		boundary = "KNOWN"
	}
	var episode any
	if h.EpisodeID != uuid.Nil {
		episode = h.EpisodeID
	}
	var since any
	if h.Known {
		since = h.Since
	}
	var ordinary, community, communityUntil, covered any
	if h.Sources.Ordinary != "" {
		ordinary = h.Sources.Ordinary
		covered = pgtype.Timestamptz{InfinityModifier: pgtype.Infinity, Valid: true}
	}
	if h.Sources.Community != "" {
		community = h.Sources.Community
		communityUntil = h.Sources.CommunityUntil
		if covered == nil {
			covered = h.Sources.CommunityUntil
		}
	}
	return []any{item.profile, h.Generation, h.RetiredThrough, h.Revision, episode, state, boundary, since, covered, h.ObservedAt, item.cutover, ordinary, h.Sources.Legacy, community, communityUntil}
}

// newEffectiveHeadInsertSQL builds one INSERT VALUES statement for a chunk of fresh
// heads: the shared $1 space witness plus effectiveHeadRowValues witnesses per tuple,
// keeping the single-entry INSERT of the primitive in its exact column-typed context
// (no annotations needed: each VALUES parameter resolves against its column type).
func newEffectiveHeadInsertSQL(space uuid.UUID, items []effectiveHeadWrite) (string, []any) {
	sql := "INSERT INTO space_effective_member_heads(space_id,profile_id,generation,retired_through,ledger_revision,episode_id,state,boundary_state,history_visible_since,covered_until,observed_at,cutover_id,ordinary_witness,ordinary_legacy,community_witness,community_until) VALUES "
	args := []any{space}
	sep := ""
	for _, item := range items {
		sql += sep + "($1"
		idx := len(args)
		for k := 0; k < 15; k++ {
			sql += `,$` + strconv.Itoa(idx+1+k)
		}
		sql += ")"
		sep = ","
		args = append(args, effectiveHeadRowValues(item)...)
	}
	sql += " ON CONFLICT DO NOTHING"
	return sql, args
}

// effectiveHeadUpdateAnnotations declares every batched VALUES witness column type so
// a column that is NULL in every tuple of a chunk keeps its storage type instead of
// collapsing to text; the order is profile,generation,retired_through,ledger_revision,
// episode_id,state,boundary_state,history_visible_since,covered_until,observed_at,
// cutover_id,ordinary_witness,ordinary_legacy,community_witness,community_until,old_revision.
var effectiveHeadUpdateAnnotations = []string{
	"uuid", "int8", "int8", "int8", "uuid", "text", "text",
	"timestamptz", "timestamptz", "timestamptz", "uuid", "text", "boolean",
	"text", "timestamptz", "int8",
}

// newEffectiveHeadUpdateSQL builds one UPDATE FROM VALUES statement per chunk of pending
// CASes. The SET side reads the join columns and the WHERE keeps the exact same
// (space,profile,cutover_id,ledger_revision) match the single-row UPDATE used, so
// every tuple stays an independent CAS.
func newEffectiveHeadUpdateSQL(space uuid.UUID, items []effectiveHeadWrite) (string, []any) {
	sql := "UPDATE space_effective_member_heads AS h SET generation=e.generation,retired_through=e.retired_through,ledger_revision=e.ledger_revision,episode_id=e.episode_id,state=e.state,boundary_state=e.boundary_state,history_visible_since=e.history_visible_since,covered_until=e.covered_until,observed_at=e.observed_at,ordinary_witness=e.ordinary_witness,ordinary_legacy=e.ordinary_legacy,community_witness=e.community_witness,community_until=e.community_until FROM (VALUES "
	args := []any{space}
	sep := ""
	for _, item := range items {
		sql += sep + "("
		values := effectiveHeadRowValues(item)
		values = append(values, item.oldRevision)
		idx := len(args)
		inSep := ""
		for k := 0; k < 16; k++ {
			sql += inSep + `$` + strconv.Itoa(idx+1+k) + `::` + effectiveHeadUpdateAnnotations[k]
			inSep = ","
		}
		sql += ")"
		sep = ","
		args = append(args, values...)
	}
	sql += `) AS e(profile,generation,retired_through,ledger_revision,episode_id,state,boundary_state,history_visible_since,covered_until,observed_at,cutover_id,ordinary_witness,ordinary_legacy,community_witness,community_until,old_revision) WHERE h.space_id=$1 AND h.profile_id=e.profile AND h.cutover_id=e.cutover_id AND h.ledger_revision=e.old_revision`
	return sql, args
}

// saveEffectiveHeads batches the saveEffectiveHead CAS primitive over a whole cohort:
// one isolation witness, one INSERT VALUES statement per fresh-head chunk (ON CONFLICT
// DO NOTHING still per VALUES tuple, and a written-row count under the chunk size
// fails exactly like the single-row RowsAffected==1 check did), one UPDATE FROM
// VALUES statement per chunk whose per-tuple WHERE keeps the same (space,profile,
// cutover_id,ledger_revision) CAS match, and one final clock fence checked against
// every write with the primitive-same predicates. No admission decision, cutover
// identity or protected report route changes, and the 5s product observation leases
// stay untouched.
func saveEffectiveHeads(ctx context.Context, tx pgx.Tx, space uuid.UUID, writes []effectiveHeadWrite) error {
	if tx == nil || space == uuid.Nil || writes == nil {
		// An empty batch attempted no CAS at all.
		return nil
	}
	for _, item := range writes {
		if item.profile == uuid.Nil || item.cutover == uuid.Nil || !item.head.valid() || item.oldRevision < 0 || item.head.Revision != item.oldRevision+1 {
			return ErrEffectiveEpisodeUnavailable
		}
	}
	// The singleton batch delegates to the single-row reference primitive: identical
	// contract for one write (one witness, one CAS, one fence), and it keeps the
	// reference reachable from its batched counterpart instead of dead code.
	if len(writes) == 1 {
		item := writes[0]
		return saveEffectiveHead(ctx, tx, space, item.profile, item.cutover, item.oldRevision, item.head)
	}

	// One isolation witness covers every write in this transaction.
	var isolation string
	if err := tx.QueryRow(ctx, `SHOW transaction_isolation`).Scan(&isolation); err != nil || isolation != "read committed" {
		return ErrEffectiveEpisodeUnavailable
	}
	fresh := make([]effectiveHeadWrite, 0, len(writes))
	advanced := make([]effectiveHeadWrite, 0, len(writes))
	for _, item := range writes {
		if item.oldRevision == 0 {
			fresh = append(fresh, item)
		} else {
			advanced = append(advanced, item)
		}
	}
	for start := 0; start < len(fresh); start += effectiveHeadWriteChunk {
		end := start + effectiveHeadWriteChunk
		if end > len(fresh) {
			end = len(fresh)
		}
		insertSQL, insertArgs := newEffectiveHeadInsertSQL(space, fresh[start:end])
		tag, e := tx.Exec(ctx, insertSQL, insertArgs...)
		if e != nil || tag.RowsAffected() != int64(end-start) {
			return ErrEffectiveEpisodeUnavailable
		}
	}
	for start := 0; start < len(advanced); start += effectiveHeadWriteChunk {
		end := start + effectiveHeadWriteChunk
		if end > len(advanced) {
			end = len(advanced)
		}
		updateSQL, updateArgs := newEffectiveHeadUpdateSQL(space, advanced[start:end])
		tag, e := tx.Exec(ctx, updateSQL, updateArgs...)
		if e != nil || tag.RowsAffected() != int64(end-start) {
			return ErrEffectiveEpisodeUnavailable
		}
	}
	// One clock fence after all writes replaces one clock read per CAS; the predicates are
	// the single-row primitive's per-write fence predicates, checked per write
	// against this single sampled time.
	var finished time.Time
	if err := tx.QueryRow(ctx, `SELECT clock_timestamp()`).Scan(&finished); err != nil {
		return ErrEffectiveEpisodeUnavailable
	}
	for _, item := range writes {
		head := item.head
		if finished.Before(head.ObservedAt) || !head.Sources.equal(head.Sources.at(finished)) || (!head.bridgeUntil.IsZero() && !finished.Before(head.bridgeUntil)) {
			return ErrEffectiveEpisodeUnavailable
		}
	}
	return nil
}
