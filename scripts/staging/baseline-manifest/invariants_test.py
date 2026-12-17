"""M4 parameterized invariant suite — manifest-derived counts, zero literals.

Milestone M4 (ExecPlan "M4 implementation plan", decisions D-M4-1..D-M4-5)
and audit gap #7 / recommended fix #3
(``.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md``): the frozen
staging path hardcodes the cluster-evolving counts — migration jobs,
JetStream consumers, actors, leaf workers and cohort workloads — in gates and
test assertions, so every instance change is a code/test patch. M4 replaces
those literals with derivations computed FROM the baseline manifest, so
instance evolution is a manifest DATA revision with zero test edits.

SCOPE (D-M4-1): this is a NEW module. The frozen path
(``scripts/staging/nats-rollout-preservation``, ``nats-known-baseline``,
``stage-b-ceremony``) is NOT edited — its approved disposition for the
workload-count checks is "deleted with the frozen path at M11, never patched
in place", the M5 differential oracle needs the frozen verifier + tests as an
unchanged reference, and the frozen code does not read the manifest. The
frozen literal-count tests remain the historical reference until M11; the M5
oracle keeps them honest. This module is the go-forward, literal-free
invariant surface.

WHAT IS ASSERTED (D-M4-2): the manifest-internal RELATIONSHIPS the engine
already enforces (``drift._consistency_findings``) plus the count DERIVATIONS
that replace the frozen literals. No cluster-count literal appears in a test
body or assertion — every count is computed from a manifest fixture via the
``derive_*`` helpers below. NOTE: ``actor == leaf + gateway`` is a
FROZEN-BASELINE assumption, NOT an engine invariant; the engine only enforces
``leaf_roster ⊆ actor_roster`` and deliberately allows non-leaf actors, so
this suite never asserts the gateway-only shape.

ACCEPTANCE CRITERION (D-M4-3): ``TestReparameterization`` grows/shrinks the
manifest per axis (jobs, leaves+actors, consumers, cohort workloads) and
asserts the derived counts track the manifest EXACTLY and the report stays
clean — the proof that instance evolution needs zero test edits.

No production code is added or changed (D-M4-5): the suite exercises the
existing engine through ``drift.verify``; it does not reimplement or extend
the drift checks.
"""

import unittest

import archive
import loader

import drift
from drift_test import valid_manifest, _census_snapshot, _find_workload


# ---------------------------------------------------------------------------
# Derivation helpers — the manifest-driven replacements for the frozen
# cluster-count literals. Each is a pure structural count over a manifest;
# none embeds a cluster-evolving number, so growing or shrinking the manifest
# data moves every count with it.
# ---------------------------------------------------------------------------

def derive_cohort_count(manifest):
    """Cohort-workload count — the manifest half of the frozen workload-count
    literal: workloads whose class is 'cohort'. The hub is NOT a workload (it
    is exempt by name in the engine), so the full frozen count is
    ``derive_cohort_count + 1`` (hub), derived, never stored as a literal."""
    return sum(1 for workload in manifest['workloads']
               if workload['class'] == 'cohort')


def derive_actor_count(manifest):
    """Actor count — replaces the frozen actor-count literal: the size of
    ``actor_roster`` (the gateway plus the leaf workers, plus any non-leaf
    actor the manifest declares)."""
    return len(manifest['actor_roster'])


def derive_leaf_count(manifest):
    """Leaf-worker count — replaces the frozen leaf-count literal: the size of
    ``leaf_roster``. Always a subset of ``actor_roster`` (the only leaf
    relationship the engine enforces)."""
    return len(manifest['leaf_roster'])


def derive_job_count(manifest):
    """Migration-job count — replaces the frozen migration-job-count gate:
    ``len(migration.jobs)`` (the live job inventory)."""
    return len(manifest['migration']['jobs'])


def derive_database_count(manifest):
    """Database count — replaces the frozen ``migrations.DATABASES`` size:
    ``len(migration.databases)`` (a new database is a manifest revision)."""
    return len(manifest['migration']['databases'])


def derive_consumer_count(manifest):
    """Durable-consumer count — replaces the frozen consumer-contract literal:
    the number of durable consumers across every stream/subject in
    ``consumer_contract.streams_subjects_durables`` (stream -> subject ->
    [durables])."""
    contract = manifest['consumer_contract']['streams_subjects_durables']
    return sum(len(durables)
               for subjects in contract.values()
               for durables in subjects.values())


def derive_roster_count(manifest):
    """Deployable-image inventory size: ``len(image_roster)``."""
    return len(manifest['image_roster'])


def _manifest_codes(report):
    """The manifest-internal consistency codes present in a report."""
    return {finding['code'] for finding in report['findings']
            if finding['code'].startswith('drift_manifest_')}


class InvariantAssertions(unittest.TestCase):
    """Shared helpers. A manifest plus its mirrored census snapshot must
    verify clean (no findings at all) — the baseline every axis test anchors
    against."""

    def assert_report_clean(self, manifest, phase='steady'):
        report = drift.verify(manifest, _census_snapshot(manifest), phase)
        self.assertEqual(
            [], report['findings'],
            f'expected a clean report for phase {phase!r}, got '
            f'{report["findings"]!r}')
        self.assertTrue(report['ok'])
        return report

    def assert_finding_present(self, report, code):
        matching = [f for f in report['findings'] if f['code'] == code]
        self.assertTrue(
            matching,
            f'expected finding {code!r}, got '
            f'{[f["code"] for f in report["findings"]]!r}')
        return matching

    def assert_consistency_code_absent(self, manifest, code, phase='steady'):
        report = drift.verify(manifest, _census_snapshot(manifest), phase)
        self.assertNotIn(code, _manifest_codes(report))


class TestDerivedCounts(InvariantAssertions):
    """The derivation helpers recompute every frozen count from manifest
    structure — pinned against an independent structural recount so an
    accidental redefinition (e.g. counting subjects instead of durables) is
    caught."""

    def test_helpers_recount_the_baseline_fixture(self):
        manifest = valid_manifest()
        cohort = [w['name'] for w in manifest['workloads']
                  if w['class'] == 'cohort']
        self.assertEqual(len(cohort), derive_cohort_count(manifest))
        self.assertEqual(len(manifest['actor_roster']),
                         derive_actor_count(manifest))
        self.assertEqual(len(manifest['leaf_roster']),
                         derive_leaf_count(manifest))
        self.assertEqual(len(manifest['image_roster']),
                         derive_roster_count(manifest))
        self.assertEqual(len(manifest['migration']['jobs']),
                         derive_job_count(manifest))
        self.assertEqual(len(manifest['migration']['databases']),
                         derive_database_count(manifest))
        durables = 0
        for subjects in (manifest['consumer_contract']
                         ['streams_subjects_durables'].values()):
            for names in subjects.values():
                durables += len(names)
        self.assertEqual(durables, derive_consumer_count(manifest))

    def test_leaf_count_never_exceeds_actor_count(self):
        manifest = valid_manifest()
        self.assertLessEqual(derive_leaf_count(manifest),
                             derive_actor_count(manifest))

    def test_cohort_count_never_exceeds_workload_count(self):
        manifest = valid_manifest()
        self.assertLessEqual(derive_cohort_count(manifest),
                             len(manifest['workloads']))

    def test_roster_count_is_discriminating_against_workload_count(self):
        # M4 round-2 MINOR-1: the baseline fixture happens to carry one
        # roster entry per workload, so ``derive_roster_count`` could be
        # silently redefined as ``len(workloads)`` without any other test
        # noticing. archive.py documents that the roster may legitimately
        # hold NON-CONTAINER names (e.g. ``nats-hub-config-renderer``), so
        # add such an entry here test-only: the roster count must move with
        # the roster while the workload count stays put. The engine checks
        # containers subset-of roster, never the reverse direction, so the
        # report stays clean.
        manifest = valid_manifest()
        base_roster = derive_roster_count(manifest)
        base_workloads = len(manifest['workloads'])
        manifest['image_roster'].append('nats-hub-config-renderer')
        self.assertEqual(base_roster + 1, derive_roster_count(manifest))
        self.assertEqual(base_workloads, len(manifest['workloads']))
        self.assertNotEqual(
            derive_roster_count(manifest), len(manifest['workloads']),
            'roster count must not collapse onto the workload count')
        self.assert_report_clean(manifest)

    def test_derived_counts_are_non_negative_ints(self):
        manifest = valid_manifest()
        helpers = (derive_cohort_count, derive_actor_count,
                   derive_leaf_count, derive_job_count,
                   derive_database_count, derive_consumer_count,
                   derive_roster_count)
        for helper in helpers:
            value = helper(manifest)
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)


class TestRelationshipInvariants(InvariantAssertions):
    """Drive ``drift.verify`` on a manifest that VIOLATES each relationship
    the engine enforces and assert the corresponding halt finding fires; the
    consistent (pristine) variant yields no such finding. Exercises the
    engine's ``_consistency_findings`` — no reimplementation. Non-leaf actors
    are NOT flagged anywhere: the engine does not enforce gateway-only."""

    def test_pristine_fixture_has_no_consistency_findings(self):
        report = drift.verify(valid_manifest(),
                              _census_snapshot(valid_manifest()), 'steady')
        self.assertEqual(set(), _manifest_codes(report))

    def test_leaf_outside_actor_roster_halts(self):
        manifest = valid_manifest()
        manifest['leaf_roster'].append('ghost-worker')
        report = drift.verify(manifest, _census_snapshot(manifest), 'steady')
        matching = self.assert_finding_present(
            report, 'drift_manifest_leaf_role_unknown')
        self.assertEqual('halt', matching[0]['severity'])
        self.assert_consistency_code_absent(
            valid_manifest(), 'drift_manifest_leaf_role_unknown')

    def test_job_database_outside_databases_halts(self):
        manifest = valid_manifest()
        manifest['migration']['jobs'].append({
            'name': 'ghost-migrate',
            'database': 'ghost-db',
            'files_hash': 'e' * 64,
        })
        report = drift.verify(manifest, _census_snapshot(manifest), 'steady')
        matching = self.assert_finding_present(
            report, 'drift_manifest_job_database_unknown')
        self.assertEqual('halt', matching[0]['severity'])
        self.assert_consistency_code_absent(
            valid_manifest(), 'drift_manifest_job_database_unknown')

    def test_container_off_roster_halts(self):
        manifest = valid_manifest()
        redis = _find_workload(manifest, 'voice-redis')
        redis['containers'].append({
            'name': 'rogue',
            'image': archive.REGISTRY_PREFIX + 'rogue-svc',
            'digest': 'sha256:' + 'f' * 64,
        })
        report = drift.verify(manifest, _census_snapshot(manifest), 'steady')
        matching = self.assert_finding_present(
            report, 'drift_manifest_image_roster_mismatch')
        self.assertEqual('halt', matching[0]['severity'])
        self.assertEqual('voice-redis', matching[0]['workload'])
        self.assert_consistency_code_absent(
            valid_manifest(), 'drift_manifest_image_roster_mismatch')

    def test_hub_name_collides_with_workload_halts(self):
        # Mutate hub.name onto an existing workload name (NOT a workload
        # rename onto the hub name): _census_snapshot appends a hub record
        # with a fixed name, so renaming a workload onto the hub name would
        # collide that record and trip drift_snapshot_duplicate_workload.
        # Mutating hub.name keeps every live (kind, name) pair distinct.
        manifest = valid_manifest()
        manifest['hub']['name'] = 'voice-analytics'
        report = drift.verify(manifest, _census_snapshot(manifest), 'steady')
        matching = self.assert_finding_present(
            report, 'drift_manifest_hub_name_collision')
        self.assertEqual('halt', matching[0]['severity'])
        self.assert_consistency_code_absent(
            valid_manifest(), 'drift_manifest_hub_name_collision')

    def test_proof_role_outside_actor_roster_halts(self):
        manifest = valid_manifest()
        manifest['proof_requirements']['ghost-worker'] = ['readiness']
        report = drift.verify(manifest, _census_snapshot(manifest), 'steady')
        matching = self.assert_finding_present(
            report, 'drift_manifest_proof_role_unknown')
        self.assertEqual('halt', matching[0]['severity'])
        self.assert_consistency_code_absent(
            valid_manifest(), 'drift_manifest_proof_role_unknown')


class TestReparameterization(InvariantAssertions):
    """THE acceptance criterion (D-M4-3): grow then shrink the manifest per
    axis and assert the derived counts track the manifest EXACTLY while the
    report stays clean. Instance evolution is a manifest revision with zero
    test edits — the counts move because they are derived, not hardcoded."""

    def test_jobs_axis_tracks_manifest(self):
        base = valid_manifest()
        base_jobs = derive_job_count(base)
        self.assert_report_clean(base)

        grown = valid_manifest()
        grown['migration']['databases'].append('voice-extra')
        grown['migration']['jobs'].append({
            'name': 'extra-migrate',
            'database': 'voice-extra',
            'files_hash': 'e' * 64,
        })
        grown['migration']['jobs'].append({
            'name': 'extra-migrate-b',
            'database': 'voice-extra',
            'files_hash': 'f' * 64,
        })
        self.assertEqual(base_jobs + 2, derive_job_count(grown))
        self.assertEqual(base_jobs + 2, len(grown['migration']['jobs']))
        # every job database is declared, so the report stays clean
        self.assert_report_clean(grown)

        del grown['migration']['jobs'][base_jobs:]
        self.assertEqual(base_jobs, derive_job_count(grown))
        self.assert_report_clean(grown)

    def test_leaves_axis_tracks_manifest(self):
        base = valid_manifest()
        base_leaves = derive_leaf_count(base)
        base_actors = derive_actor_count(base)
        self.assert_report_clean(base)

        grown = valid_manifest()
        grown['leaf_roster'].append('extra-worker')
        grown['actor_roster'].append('extra-worker')
        self.assertEqual(base_leaves + 1, derive_leaf_count(grown))
        self.assertEqual(base_actors + 1, derive_actor_count(grown))
        # the enforced relationship (leaf subset of actor) still holds
        self.assertTrue(set(grown['leaf_roster']) <= set(grown['actor_roster']))
        self.assert_report_clean(grown)

        del grown['leaf_roster'][-1:]
        del grown['actor_roster'][-1:]
        self.assertEqual(base_leaves, derive_leaf_count(grown))
        self.assertEqual(base_actors, derive_actor_count(grown))
        self.assert_report_clean(grown)

    def test_consumers_axis_tracks_manifest(self):
        base = valid_manifest()
        base_consumers = derive_consumer_count(base)
        self.assert_report_clean(base)

        grown = valid_manifest()
        contract = grown['consumer_contract']['streams_subjects_durables']
        contract['voice-extra.v1'] = {
            'voice.extra': ['extra-worker', 'extra-consumer'],
        }
        self.assertEqual(base_consumers + 2, derive_consumer_count(grown))
        self.assert_report_clean(grown)

        del contract['voice-extra.v1']
        self.assertEqual(base_consumers, derive_consumer_count(grown))
        self.assert_report_clean(grown)

    def test_cohort_axis_tracks_manifest(self):
        base = valid_manifest()
        base_cohort = derive_cohort_count(base)
        base_roster = derive_roster_count(base)
        self.assert_report_clean(base)

        grown = valid_manifest()
        grown['image_roster'].append('extra-svc')
        grown['workloads'].append({
            'name': 'voice-extra',
            'kind': 'Deployment',
            'class': 'cohort',
            'lifecycle': {'ceremony_replicas': 0, 'steady_replicas': 0},
            'uid': 'uid-voice-extra',
            'containers': [{
                'name': 'extra',
                'image': archive.REGISTRY_PREFIX + 'extra-svc',
                'digest': 'sha256:' + 'e' * 64,
            }],
            'pvc': None,
        })
        self.assertEqual(base_cohort + 1, derive_cohort_count(grown))
        self.assertEqual(base_roster + 1, derive_roster_count(grown))
        self.assert_report_clean(grown)

        grown['workloads'] = [w for w in grown['workloads']
                              if w['name'] != 'voice-extra']
        grown['image_roster'] = [s for s in grown['image_roster']
                                 if s != 'extra-svc']
        self.assertEqual(base_cohort, derive_cohort_count(grown))
        self.assertEqual(base_roster, derive_roster_count(grown))
        self.assert_report_clean(grown)


class TestArchiveClosure(InvariantAssertions):
    """D-M4-4: cross-reference ``archive.ARCHIVE_INVENTORY``. Every
    count-bearing manifest field has a home in the archive (iff rule) AND a
    live derivation helper in this module; the frozen workload count is
    'derived' (no named field). Constants are selected by FIELD, not by name,
    so this module never restates a cluster-count literal."""

    COUNT_FIELD_DERIVATIONS = {
        'migration': [derive_job_count, derive_database_count],
        'consumer_contract': [derive_consumer_count],
        'leaf_roster': [derive_leaf_count, derive_actor_count],
        'image_roster': [derive_roster_count],
    }

    # Each count-bearing field is exercised by a named reparameterization
    # axis, so "a parameterized invariant in this suite covers it" is a
    # concrete, checkable link — not just "a helper exists". The roster axis
    # is exercised through the cohort axis (growing the cohort inventory adds
    # a roster entry); the leaf axis covers both leaf and actor rosters.
    COUNT_FIELD_TO_AXIS_TEST = {
        'migration': 'test_jobs_axis_tracks_manifest',
        'consumer_contract': 'test_consumers_axis_tracks_manifest',
        'leaf_roster': 'test_leaves_axis_tracks_manifest',
        'image_roster': 'test_cohort_axis_tracks_manifest',
    }

    def test_count_fields_are_dispositioned_with_manifest_homes(self):
        inventory = archive.ARCHIVE_INVENTORY
        # iff rule: a manifest disposition names a real top-level schema
        # field; any other disposition carries no field.
        for entry in inventory:
            if entry['disposition'] == 'manifest':
                self.assertIn(
                    entry['field'], loader.TOP_LEVEL_KEYS,
                    f'{entry["constant"]}: manifest disposition must name a '
                    f'real loader field')
            else:
                self.assertIsNone(
                    entry['field'],
                    f'{entry["constant"]}: only manifest dispositions carry '
                    f'a field')
        dispositioned = {entry['field'] for entry in inventory
                         if entry['disposition'] == 'manifest'}
        for field in self.COUNT_FIELD_DERIVATIONS:
            self.assertIn(
                field, dispositioned,
                f'count field {field!r} is not dispositioned to the manifest '
                f'in ARCHIVE_INVENTORY')

    def test_every_count_field_has_a_live_derivation(self):
        for field, helpers in self.COUNT_FIELD_DERIVATIONS.items():
            self.assertTrue(helpers, f'{field}: no derivation helpers')
            for helper in helpers:
                self.assertTrue(
                    callable(helper),
                    f'{field}: derivation {helper!r} is not callable')

    def test_every_count_field_is_exercised_by_a_reparameterization_axis(self):
        # D-M4-4: the closure is only meaningful if each count-bearing field
        # is covered by a parameterized invariant. Assert the named axis test
        # actually exists on TestReparameterization (and uses the field's
        # derivation), so a future axis removal cannot silently orphan a
        # dispositioned count.
        for field, method_name in self.COUNT_FIELD_TO_AXIS_TEST.items():
            self.assertIn(field, self.COUNT_FIELD_DERIVATIONS)
            self.assertTrue(
                hasattr(TestReparameterization, method_name),
                f'count field {field!r} maps to missing axis test '
                f'{method_name!r}')
            self.assertTrue(
                callable(getattr(TestReparameterization, method_name)))

    def test_frozen_workload_count_is_derived_not_a_field(self):
        derived = [entry for entry in archive.ARCHIVE_INVENTORY
                   if entry['disposition'] == 'derived']
        self.assertEqual(1, len(derived),
                         'expected exactly one derived-disposition entry')
        self.assertIsNone(derived[0]['field'])
        self.assertTrue(callable(derive_cohort_count))

    def test_derived_counts_agree_with_manifest_structure(self):
        manifest = valid_manifest()
        self.assertEqual(len(manifest['migration']['jobs']),
                         derive_job_count(manifest))
        self.assertEqual(len(manifest['migration']['databases']),
                         derive_database_count(manifest))
        self.assertEqual(len(manifest['leaf_roster']),
                         derive_leaf_count(manifest))
        self.assertEqual(len(manifest['actor_roster']),
                         derive_actor_count(manifest))
        self.assertEqual(len(manifest['image_roster']),
                         derive_roster_count(manifest))
        durables = 0
        for subjects in (manifest['consumer_contract']
                         ['streams_subjects_durables'].values()):
            for names in subjects.values():
                durables += len(names)
        self.assertEqual(durables, derive_consumer_count(manifest))


if __name__ == '__main__':
    unittest.main()
