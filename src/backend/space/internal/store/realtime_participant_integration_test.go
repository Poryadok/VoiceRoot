//go:build realtimep3integration

package store

import (
	"context"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/stretchr/testify/require"
	"os"
	"testing"
)

// This suite requires the trusted Space chain provisioned by the real
// source-bound installer (native-migrate provision mode) into the owned target
// database, exactly as the dedicated CI proof does. It intentionally has no
// Testcontainers fallback and cannot silently skip: a fixture that is not the
// genuinely migrated, sealed native51 chain fails the source qualification
// below instead of relaxing any guard.
func TestRealtimeParticipantElevenSQLCannotHardDeleteWithTen(t *testing.T) {
	ctx := context.Background()
	dsn := os.Getenv("REALTIME_P3_TEST_DATABASE_URL")
	require.NotEmpty(t, dsn, "owned isolated PostgreSQL is required")
	pool, err := pgxpool.New(ctx, dsn)
	require.NoError(t, err)
	t.Cleanup(pool.Close)
	facts, err := (&SpaceStore{Pool: pool}).InspectNativeInstallerSource(ctx, 51)
	require.NoError(t, err, "fixture must be the genuinely migrated trusted native51 chain")
	require.NotNil(t, facts)
	require.EqualValues(t, 51, facts.Version)
	space, operation, manifest, profile := uuid.New(), uuid.New(), uuid.New(), uuid.New()

	// The native membership guard admits every fixture write only inside a
	// transaction that holds the same-backend Space mutation fence and an open
	// capture frame, exactly like the production store path: begin captures the
	// cohort, writes happen under the fence, complete proves and seals the
	// capture, and the deferred commit check only then releases the frame. One
	// dedicated transaction per fixture step keeps lock, capture and write on a
	// single connection; the guard never runs with relaxed semantics.
	captured := func(write func(tx pgx.Tx)) {
		tx, err := pool.Begin(ctx)
		require.NoError(t, err)
		defer tx.Rollback(ctx) // no-op after Commit
		_, err = tx.Exec(ctx, `SELECT pg_advisory_xact_lock($1::bigint)`, spaceMutationAdvisoryKey(space))
		require.NoError(t, err)
		var token uuid.UUID
		require.NoError(t, tx.QueryRow(ctx, `SELECT public.space_native_membership_begin($1, '{}'::uuid[])`, space).Scan(&token))
		require.NotEqual(t, uuid.Nil, token)
		write(tx)
		_, err = tx.Exec(ctx, `SELECT public.space_native_membership_complete($1, $2)`, space, token)
		require.NoError(t, err)
		require.NoError(t, tx.Commit(ctx))
	}

	captured(func(tx pgx.Tx) {
		_, err := tx.Exec(ctx, `INSERT INTO spaces(id,name,owner_profile_id) VALUES($1,'Realtime barrier',$2)`, space, profile)
		require.NoError(t, err)
	})
	captured(func(tx pgx.Tx) {
		_, err := tx.Exec(ctx, `INSERT INTO space_lifecycle_aggregates(space_id,deletion_operation_id,phase,generation,manifest_id,manifest_sha256,manifest_item_count,scheduled_at,purge_after,purge_decided_at,completed_at,local_purge_completed) VALUES($1,$2,'PURGED',2,$3,decode(repeat('ab',32),'hex'),0,now()-interval '2 hours',now()-interval '1 hour',now()-interval '1 hour',now(),true)`, space, operation, manifest)
		require.NoError(t, err)
		_, err = tx.Exec(ctx, `INSERT INTO space_deletion_tombstones(space_id,owner_account_hmac,actor_account_hmac,key_version,reason,scheduled_at,purge_after,purge_decided_at,purged_at,retain_until) VALUES($1,decode(repeat('ab',32),'hex'),decode(repeat('cd',32),'hex'),'test','OWNER_REQUESTED',now()-interval '2 hours',now()-interval '1 hour',now()-interval '1 hour',now(),now()+interval '365 days')`, space)
		require.NoError(t, err)
		for id := 1; id <= 10; id++ {
			_, err = tx.Exec(ctx, `INSERT INTO space_lifecycle_participants(space_id,deletion_operation_id,generation,participant_id,request_kind,progress,request_bytes,request_sha256,receipt_bytes,receipt_sha256,manifest_id,manifest_sha256,manifest_item_count,completed_at) VALUES($1,$2,2,$3::smallint,CASE WHEN $3::smallint=1 THEN 'ROLE_RETIREMENT' ELSE 'PURGE' END,'COMPLETE','x',decode(repeat('ab',32),'hex'),'y',decode(repeat('cd',32),'hex'),$4,decode(repeat('ab',32),'hex'),0,now())`, space, operation, id, manifest)
			require.NoError(t, err)
		}
	})
	var ready bool
	require.NoError(t, pool.QueryRow(ctx, `SELECT space_terminal_purge_ready($1)`, space).Scan(&ready))
	require.False(t, ready, "ten historical participants are not terminal P3 completion")

	// The rejected attempt keeps the fence and an open capture so the only
	// guard left that can refuse the delete is the terminal P3 completion
	// guard itself; nothing about the fixture bypasses the guard under test.
	removeFenced := func() error {
		tx, err := pool.Begin(ctx)
		if err != nil {
			return err
		}
		defer tx.Rollback(ctx)
		if _, err = tx.Exec(ctx, `SELECT pg_advisory_xact_lock($1::bigint)`, spaceMutationAdvisoryKey(space)); err != nil {
			return err
		}
		var token uuid.UUID
		if err = tx.QueryRow(ctx, `SELECT public.space_native_membership_begin($1, '{}'::uuid[])`, space).Scan(&token); err != nil {
			return err
		}
		if _, err = tx.Exec(ctx, `SET LOCAL voice.audit_delete_mode='space_purge'`); err != nil {
			return err
		}
		if _, err = tx.Exec(ctx, `DELETE FROM spaces WHERE id=$1`, space); err != nil {
			return err
		}
		// Only reached if the guard under test were broken; sealing keeps the
		// transaction shape honest so the failure stays attributable.
		if _, err = tx.Exec(ctx, `SELECT public.space_native_membership_complete($1, $2)`, space, token); err != nil {
			return err
		}
		return tx.Commit(ctx)
	}
	err = removeFenced()
	require.Error(t, err, "ten historical participants cannot hard-delete Space")
	require.Contains(t, err.Error(), "direct Space deletion requires terminal P3 completion")

	insert := func(id int) {
		captured(func(tx pgx.Tx) {
			_, err := tx.Exec(ctx, `INSERT INTO space_lifecycle_participants(space_id,deletion_operation_id,generation,participant_id,request_kind,progress,request_bytes,request_sha256,receipt_bytes,receipt_sha256,manifest_id,manifest_sha256,manifest_item_count,completed_at) VALUES($1,$2,2,$3::smallint,CASE WHEN $3::smallint=1 THEN 'ROLE_RETIREMENT' ELSE 'PURGE' END,'COMPLETE','x',decode(repeat('ab',32),'hex'),'y',decode(repeat('cd',32),'hex'),$4,decode(repeat('ab',32),'hex'),0,now())`, space, operation, id, manifest)
			require.NoError(t, err)
		})
	}
	insert(11)
	require.NoError(t, pool.QueryRow(ctx, `SELECT space_terminal_purge_ready($1)`, space).Scan(&ready))
	require.True(t, ready)
	captured(func(tx pgx.Tx) {
		_, err := tx.Exec(ctx, `INSERT INTO space_lifecycle_completions(space_id,deletion_operation_id,generation,participant_id,request_kind,request_sha256,receipt_sha256,manifest_sha256,completed_at) VALUES($1,$2,2,11,'PURGE',decode(repeat('ab',32),'hex'),decode(repeat('cd',32),'hex'),decode(repeat('ab',32),'hex'),now())`, space, operation)
		require.NoError(t, err)
	})
	// Canonical terminal retirement fence: the identity-free Space fence that
	// terminal P3 fixes once every canonical participant receipt has drained.
	captured(func(tx pgx.Tx) {
		_, err := tx.Exec(ctx, `INSERT INTO space_permanent_purge_fences(space_id,deletion_operation_id,purge_generation,purged_at) VALUES($1,$2,2,now())`, space, operation)
		require.NoError(t, err)
	})
	// The exact terminal workflow is the one designed bypass of interactive
	// capture (native_membership_guard.terminal); the purge delete therefore
	// carries no fence or frame of its own.
	remove := func() error {
		tx, err := pool.Begin(ctx)
		if err != nil {
			return err
		}
		defer tx.Rollback(ctx)
		if _, err = tx.Exec(ctx, `SET LOCAL voice.audit_delete_mode='space_purge'`); err != nil {
			return err
		}
		if _, err = tx.Exec(ctx, `DELETE FROM spaces WHERE id=$1`, space); err != nil {
			return err
		}
		return tx.Commit(ctx)
	}
	require.NoError(t, remove())
	var retained int
	require.NoError(t, pool.QueryRow(ctx, `SELECT count(*) FROM space_deletion_tombstones WHERE space_id=$1`, space).Scan(&retained))
	require.Equal(t, 1, retained)
	raw, err := os.ReadFile("../../../migrations/space_db/000034_realtime_lifecycle_participant.down.sql")
	require.NoError(t, err)
	_, err = pool.Exec(ctx, string(raw))
	require.Error(t, err, "rollback must not reintroduce an old ten-participant writer")
}
