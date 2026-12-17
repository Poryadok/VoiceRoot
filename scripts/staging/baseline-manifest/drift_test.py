"""Negative-first unittest suite for the M2 engine drift verifier.

``drift.py`` does not exist yet; the expected RED state of this suite is a
ModuleNotFoundError for the top-level ``drift`` import. The tests below are
the authoritative contract for the drift verifier (ExecPlan "M2
implementation plan" + the M2 test-author brief):

- ``DRIFT_VERIFIER_VERSION == '1.0.0'``; ``PHASES`` exact frozenset.
- ``DriftError(reason, message)`` carrying a stable snake_case ``.reason``.
- ``verify(manifest, snapshot, phase) -> report`` — the ONLY comparison entry
  point. FAIL-CLOSED: it raises ONLY ``DriftError`` (input-contract / shape
  violations) or returns a well-formed report. No other exception type may
  ever escape ``verify()``.

Run: ``python -m unittest drift_test -v`` from this directory.
"""

import copy
import unittest

import loader

import drift

# Every token drift.py is contractually allowed to raise. Any DriftError with
# a reason outside this set fails the fail-closed tests.
KNOWN_RAISE_TOKENS = frozenset({
    'drift_input_manifest_not_object',
    'drift_input_snapshot_not_object',
    'drift_input_bad_phase',
    'drift_manifest_missing_field',
    'drift_manifest_bad_type',
    'drift_manifest_empty',
    'drift_snapshot_missing_field',
    'drift_snapshot_unknown_field',
    'drift_snapshot_bad_type',
    'drift_snapshot_empty',
    'drift_snapshot_duplicate_workload',
    'drift_snapshot_duplicate_container',
    'drift_snapshot_unknown_kind',
    'drift_snapshot_bad_image',
})

REPORT_KEYS = frozenset({
    'ok', 'phase', 'manifest_revision', 'verifier_version', 'findings',
})

FINDING_KEYS = frozenset({
    'code', 'severity', 'workload', 'field', 'expected', 'observed',
})

SNAPSHOT_ENTRY_KEYS = (
    'kind', 'name', 'uid', 'replicas', 'generation', 'observedGeneration',
    'updatedReplicas', 'readyReplicas', 'availableReplicas', 'containers',
    'pvc',
)

MARKER_DATA_KEYS = ('knownRolloutOperation', 'generation', 'dataPVC')

_UNSET = object()


# ---------------------------------------------------------------------------
# Fixture helpers. All pure: every call builds fresh objects; no shared
# mutable state across tests.
# ---------------------------------------------------------------------------

def valid_manifest():
    """A loader-valid manifest dict (mirrors loader_test.valid_manifest()).

    Four workloads: voice-analytics (cohort rep-0), voice-admin (successor
    rep-1), voice-redis (infra rep-1), voice-clickhouse (StatefulSet, cohort
    rep-0, pvc). hub.name is 'voice-nats-pvc-candidate' (not a workload).
    Rosters/proofs/migrations are internally consistent (proof keys subset of
    actor_roster, leaf subset of actor, job databases subset of databases,
    hub name non-colliding).
    """
    return {
        'schema': loader.SCHEMA,
        'revision': 1,
        'supersedes': None,
        'generated_from': {
            'captured_at': '2026-12-16T12:00:00Z',
            'capture_digest': 'f' * 64,
            'source_sha': 'a' * 40,
            'verifier_version': '0.1.0',
        },
        'namespace': loader.NAMESPACE,
        'marker': {
            'name': loader.MARKER_NAME,
            'uid': 'cbafb90c-1111-2222-3333-444455556666',
            'data': {
                'knownRolloutOperation': 'd859e8ed8238',
                'generation': 'r20261210a',
                'dataPVC': 'voice-nats-jsdata-d20261014a83c5bdb',
            },
        },
        'workloads': [
            {
                'name': 'voice-analytics',
                'kind': 'Deployment',
                'class': 'cohort',
                'lifecycle': {
                    'ceremony_replicas': 0,
                    'steady_replicas': 0,
                },
                'uid': 'uid-voice-analytics',
                'containers': [
                    {
                        'name': 'analytics',
                        'image': 'ghcr.io/poryadok/voiceroot/analytics',
                        'digest': 'sha256:' + 'a' * 64,
                    },
                ],
                'pvc': None,
            },
            {
                'name': 'voice-admin',
                'kind': 'Deployment',
                'class': 'successor',
                'lifecycle': {
                    'ceremony_replicas': 1,
                    'steady_replicas': 1,
                },
                'uid': 'uid-voice-admin',
                'containers': [
                    {
                        'name': 'admin',
                        'image': 'ghcr.io/poryadok/voiceroot/admin',
                        'digest': 'sha256:' + 'b' * 64,
                    },
                ],
                'pvc': None,
            },
            {
                'name': 'voice-redis',
                'kind': 'Deployment',
                'class': 'infra',
                'lifecycle': {
                    'ceremony_replicas': 1,
                    'steady_replicas': 1,
                },
                'uid': 'uid-voice-redis',
                'containers': [
                    {
                        'name': 'redis',
                        'image': 'ghcr.io/poryadok/voiceroot/redis',
                        'digest': 'sha256:' + 'c' * 64,
                    },
                ],
                'pvc': None,
            },
            {
                'name': 'voice-clickhouse',
                'kind': 'StatefulSet',
                'class': 'cohort',
                'lifecycle': {
                    'ceremony_replicas': 0,
                    'steady_replicas': 0,
                },
                'uid': 'uid-voice-clickhouse',
                'containers': [
                    {
                        'name': 'clickhouse',
                        'image': 'ghcr.io/poryadok/voiceroot/clickhouse',
                        'digest': 'sha256:' + 'd' * 64,
                    },
                ],
                'pvc': {
                    'name': 'data-voice-clickhouse-0',
                    'uid': 'uid-ch-0',
                    'claimName': 'data-voice-clickhouse-0',
                },
            },
        ],
        'image_roster': ['analytics', 'admin', 'redis', 'clickhouse'],
        'actor_roster': ['gateway', 'analytics-worker', 'admin-worker'],
        'leaf_roster': ['analytics-worker', 'admin-worker'],
        'proof_requirements': {
            'analytics-worker': ['readiness'],
        },
        'migration': {
            'databases': ['bot', 'story', 'chat'],
            'jobs': [
                {
                    'name': 'bot-migrate',
                    'database': 'bot',
                    'files_hash': 'b' * 64,
                },
            ],
        },
        'consumer_contract': {
            'digest': 'c' * 64,
            'streams_subjects_durables': {
                'voice-analytics.v1': {
                    'voice.analytics': ['analytics-worker'],
                },
            },
            'additive_rule': 'contract-v1-additive',
        },
        'hub': {
            'name': 'voice-nats-pvc-candidate',
            'claim': 'voice-nats-jsdata-d20261014a83c5bdb',
            'pv': 'pvc-8c1f2e3a-0000-1111-2222-333344445555',
            'security': {
                'fsGroup': 10000,
                'fsGroupChangePolicy': 'OnRootMismatch',
                'runAsUser': 10000,
                'runAsGroup': 10000,
                'runAsNonRoot': True,
            },
        },
        'evidence_policy': {
            'retained_files': {
                'rollout-before.tar': {
                    'sha256': 'd' * 64,
                    'bytes': 1024,
                },
            },
        },
        'waivers': [],
        'review': {
            'reviewer': 'owner',
            'evidence': 'tt:attachment:e3661878',
            'gis_provenance_ref': 'e' * 64,
        },
    }


def _manifest_live_containers(workload):
    """Live-side containers: one string per manifest container, image@digest.

    Mirrors decision D-M2-3: the live image is ONE string
    ``<registry-ref>@sha256:<64hex>`` built from the manifest {image, digest}
    split.
    """
    return [
        {
            'name': container['name'],
            'image': container['image'] + '@' + container['digest'],
        }
        for container in workload['containers']
    ]


def _live_entry(kind, name, uid, *, replicas, generation,
                observed_generation, updated_replicas, ready_replicas,
                available_replicas, containers, pvc):
    """A snapshot workload entry with the exact snapshot key set."""
    return {
        'kind': kind,
        'name': name,
        'uid': uid,
        'replicas': replicas,
        'generation': generation,
        'observedGeneration': observed_generation,
        'updatedReplicas': updated_replicas,
        'readyReplicas': ready_replicas,
        'availableReplicas': available_replicas,
        'containers': containers,
        'pvc': pvc,
    }


def valid_snapshot():
    """Live snapshot matching valid_manifest() exactly (census shape).

    - rep-0 workloads (ceremony_replicas == 0): replicas=0, generation=5,
      observedGeneration=5, updated/ready/availableReplicas=None (rep-0
      deployments omit status replica fields — census evidence).
    - rep-1 workloads: replicas=1, generation=40, observedGeneration=40,
      updated/ready/availableReplicas=1.
    """
    manifest = valid_manifest()
    entries = []
    for workload in manifest['workloads']:
        if workload['lifecycle']['ceremony_replicas'] == 0:
            status = (None, None, None)
            replicas = 0
            generation = 5
            observed_generation = 5
        else:
            status = (1, 1, 1)
            replicas = 1
            generation = 40
            observed_generation = 40
        entries.append(_live_entry(
            workload['kind'], workload['name'], workload['uid'],
            replicas=replicas,
            generation=generation,
            observed_generation=observed_generation,
            updated_replicas=status[0],
            ready_replicas=status[1],
            available_replicas=status[2],
            containers=_manifest_live_containers(workload),
            pvc=copy.deepcopy(workload['pvc']),
        ))
    return {
        'namespace': loader.NAMESPACE,
        'marker': {
            'name': loader.MARKER_NAME,
            'uid': manifest['marker']['uid'],
            'data': copy.deepcopy(manifest['marker']['data']),
        },
        'workloads': entries,
    }


def _find_workload(manifest, name):
    for workload in manifest['workloads']:
        if workload['name'] == name:
            return workload
    raise AssertionError(f'manifest has no workload {name!r}')


def _find_live(snapshot, name):
    for entry in snapshot['workloads']:
        if entry['name'] == name:
            return entry
    raise AssertionError(f'snapshot has no live entry {name!r}')


def _remove_live(snapshot, name):
    snapshot['workloads'] = [
        entry for entry in snapshot['workloads'] if entry['name'] != name
    ]


def _del_path(value, path):
    current = value
    for part in path[:-1]:
        current = current[part]
    del current[path[-1]]


def _multi_finding_inputs():
    """Manifest + snapshot producing exactly four findings across different
    workloads, codes and severities (used for order/determinism/shape tests).

    Findings: namespace mismatch (workload None, halt), voice-admin uid
    mismatch (halt), voice-analytics digest mismatch (halt), voice-redis
    image mismatch (track).
    """
    manifest = valid_manifest()
    snapshot = valid_snapshot()
    snapshot['namespace'] = 'other'
    _find_live(snapshot, 'voice-admin')['uid'] = 'wrong-admin-uid'
    _find_live(snapshot, 'voice-analytics')['containers'][0]['image'] = (
        'ghcr.io/poryadok/voiceroot/analytics@sha256:' + 'e' * 64
    )
    _find_live(snapshot, 'voice-redis')['containers'][0]['image'] = (
        'ghcr.io/poryadok/voiceroot/redis-old@sha256:' + 'c' * 64
    )
    return manifest, snapshot


def _census_snapshot(manifest):
    """Snapshot mirroring the real 2026-12 census shape.

    - rep-0 cohort workloads (voice-analytics Deployment, voice-clickhouse
      StatefulSet): NO status replica fields, observedGeneration ==
      generation.
    - rep-1 successor (voice-admin) and infra (voice-redis): all five status
      ints present.
    - live images as single '<ref>@sha256:<64hex>' strings.
    - plus the hub custody record 'voice-nats-pvc-candidate' (not a manifest
      workload; exempt from the unexpected check via hub.name).
    """
    entries = []
    for workload in manifest['workloads']:
        if workload['lifecycle']['ceremony_replicas'] == 0:
            status = (None, None, None)
            replicas = 0
            generation = 5
            observed_generation = 5
        else:
            status = (1, 1, 1)
            replicas = 1
            generation = 40
            observed_generation = 40
        entries.append(_live_entry(
            workload['kind'], workload['name'], workload['uid'],
            replicas=replicas,
            generation=generation,
            observed_generation=observed_generation,
            updated_replicas=status[0],
            ready_replicas=status[1],
            available_replicas=status[2],
            containers=_manifest_live_containers(workload),
            pvc=copy.deepcopy(workload['pvc']),
        ))
    entries.append(_live_entry(
        'Deployment', 'voice-nats-pvc-candidate', 'uid-hub-record',
        replicas=1,
        generation=1,
        observed_generation=1,
        updated_replicas=1,
        ready_replicas=1,
        available_replicas=1,
        containers=[{
            'name': 'nats',
            'image': 'ghcr.io/poryadok/voiceroot/nats@sha256:' + 'd' * 64,
        }],
        pvc=None,
    ))
    return {
        'namespace': loader.NAMESPACE,
        'marker': {
            'name': loader.MARKER_NAME,
            'uid': manifest['marker']['uid'],
            'data': copy.deepcopy(manifest['marker']['data']),
        },
        'workloads': entries,
    }


def garbage_variants():
    """(~20) (name, manifest, snapshot, phase) tuples; at least one input is
    garbage. Fresh objects per call (pure)."""
    variants = []

    def add(name, manifest=_UNSET, snapshot=_UNSET, phase='steady'):
        variants.append((
            name,
            valid_manifest() if manifest is _UNSET else manifest,
            valid_snapshot() if snapshot is _UNSET else snapshot,
            phase,
        ))

    add('manifest-none', manifest=None)
    add('manifest-list', manifest=[])
    add('manifest-str', manifest='x')
    add('snapshot-str', snapshot='x')

    snapshot = valid_snapshot()
    snapshot['workloads'] = ['x']
    add('snapshot-entry-not-mapping', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'] = 123
    add('snapshot-containers-not-list', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'] = None
    add('snapshot-containers-none', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'][0]['image'] = 123
    add('snapshot-image-int', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['replicas'] = True
    add('snapshot-replicas-bool', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][3]['pvc'] = 'string'
    add('snapshot-pvc-string', snapshot=snapshot)

    snapshot = valid_snapshot()
    del snapshot['marker']['data']['generation']
    add('snapshot-marker-data-missing-key', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'].append(copy.deepcopy(snapshot['workloads'][0]))
    add('snapshot-duplicate-workload', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'] = []
    add('snapshot-empty-containers', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['marker']['name'] = ''
    add('snapshot-empty-marker-name', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['kind'] = 'Job'
    add('snapshot-unknown-kind', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'][0]['image'] = (
        'ghcr.io/x@y@sha256:' + 'a' * 64
    )
    add('snapshot-image-two-at-signs', snapshot=snapshot)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'][0]['image'] = (
        'ghcr.io/x@sha256:' + 'A' * 64
    )
    add('snapshot-image-uppercase-hex', snapshot=snapshot)

    manifest = valid_manifest()
    manifest['workloads'][0]['class'] = []
    add('manifest-unhashable-class', manifest=manifest)

    snapshot = valid_snapshot()
    snapshot['workloads'][0]['containers'].append(
        copy.deepcopy(snapshot['workloads'][0]['containers'][0]))
    add('snapshot-duplicate-container-name', snapshot=snapshot)

    add('phase-int', phase=123)
    add('phase-none', phase=None)
    add('phase-true', phase=True)
    return variants


# ---------------------------------------------------------------------------
# Shared assertions
# ---------------------------------------------------------------------------

class DriftAssertions(unittest.TestCase):
    """Shared assertion helpers; carries no test methods of its own."""

    def assert_json_safe(self, value):
        self.assertTrue(
            value is None
            or isinstance(value, str)
            or isinstance(value, int)
            or (
                isinstance(value, list)
                and all(isinstance(item, str) for item in value)
            ),
            f'expected/observed not JSON-safe: {value!r}',
        )

    def assert_finding(self, finding, *, code, severity, workload=None,
                       field=None, expected=_UNSET, observed=_UNSET):
        self.assertIsInstance(finding, dict)
        self.assertEqual(FINDING_KEYS, set(finding))
        self.assertEqual(code, finding['code'])
        self.assertEqual(severity, finding['severity'])
        self.assertEqual(workload, finding['workload'])
        self.assertEqual(field, finding['field'])
        if expected is not _UNSET:
            self.assertEqual(expected, finding['expected'])
        if observed is not _UNSET:
            self.assertEqual(observed, finding['observed'])
        self.assert_json_safe(finding['expected'])
        self.assert_json_safe(finding['observed'])

    def assert_well_formed_report(self, report):
        self.assertIsInstance(report, dict)
        self.assertEqual(REPORT_KEYS, set(report))
        self.assertIsInstance(report['ok'], bool)
        self.assertIn(report['phase'], drift.PHASES)
        self.assertIsInstance(report['manifest_revision'], int)
        self.assertNotIsInstance(report['manifest_revision'], bool)
        self.assertEqual('1.0.0', report['verifier_version'])
        self.assertIsInstance(report['findings'], list)
        for finding in report['findings']:
            self.assertIsInstance(finding, dict)
            self.assertEqual(FINDING_KEYS, set(finding))
            self.assertIsInstance(finding['code'], str)
            self.assertIn(finding['severity'], ('halt', 'track'))
            self.assertTrue(
                finding['workload'] is None
                or isinstance(finding['workload'], str)
            )
            self.assertTrue(
                finding['field'] is None or isinstance(finding['field'], str)
            )
            self.assert_json_safe(finding['expected'])
            self.assert_json_safe(finding['observed'])


# ---------------------------------------------------------------------------
# 1. Constants
# ---------------------------------------------------------------------------

class TestConstants(DriftAssertions):
    def test_drift_verifier_version_exact(self):
        self.assertEqual('1.0.0', drift.DRIFT_VERIFIER_VERSION)

    def test_phases_exact_set(self):
        self.assertEqual(frozenset({'ceremony', 'steady', 'scaled'}),
                         drift.PHASES)

    def test_drift_error_contract(self):
        error = drift.DriftError('drift_input_bad_phase', 'bad phase')
        self.assertIsInstance(error, Exception)
        self.assertEqual('drift_input_bad_phase', error.reason)
        self.assertEqual('bad phase', str(error))


# ---------------------------------------------------------------------------
# 2. Input contract raises
# ---------------------------------------------------------------------------

class TestInputContract(DriftAssertions):
    def test_manifest_not_object_raises(self):
        for manifest in (None, [], 'x', 123):
            with self.subTest(manifest=manifest):
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_input_manifest_not_object',
                                 context.exception.reason)

    def test_snapshot_not_object_raises(self):
        for snapshot in (None, [], 'x', 123):
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_input_snapshot_not_object',
                                 context.exception.reason)

    def test_bad_phase_raises(self):
        phases = ('CEREMONY', 'steady ', 123, None, True, b'ceremony', 0,
                  '', 'scaled ')
        for phase in phases:
            with self.subTest(phase=phase):
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), valid_snapshot(), phase)
                self.assertEqual('drift_input_bad_phase',
                                 context.exception.reason)

    def test_valid_phases_accepted(self):
        for phase in ('ceremony', 'steady', 'scaled'):
            with self.subTest(phase=phase):
                report = drift.verify(valid_manifest(), valid_snapshot(),
                                      phase)
                self.assert_well_formed_report(report)
                self.assertTrue(report['ok'])
                self.assertEqual([], report['findings'])


# ---------------------------------------------------------------------------
# 4. Manifest shape raises
# ---------------------------------------------------------------------------

class TestManifestShape(DriftAssertions):
    def test_manifest_missing_top_level_key_raises(self):
        for key in sorted(loader.TOP_LEVEL_KEYS):
            with self.subTest(key=key):
                manifest = valid_manifest()
                del manifest[key]
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_missing_field',
                                 context.exception.reason)

    def test_manifest_bad_type_for_read_collections_raise(self):
        cases = {
            'workloads': lambda m: m.__setitem__('workloads', 'x'),
            'marker': lambda m: m.__setitem__('marker', 'x'),
            'actor_roster': lambda m: m.__setitem__('actor_roster', 'x'),
            'leaf_roster': lambda m: m.__setitem__('leaf_roster', 'x'),
            'proof_requirements':
                lambda m: m.__setitem__('proof_requirements', 'x'),
            'migration': lambda m: m.__setitem__('migration', 'x'),
            'hub': lambda m: m.__setitem__('hub', 'x'),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)

    def test_manifest_bad_type_for_revision_raise(self):
        for revision in (True, '1', None, 1.5):
            with self.subTest(revision=revision):
                manifest = valid_manifest()
                manifest['revision'] = revision
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)

    def test_manifest_missing_nested_field_raises(self):
        cases = {
            'marker.uid': lambda m: _del_path(m, ('marker', 'uid')),
            'marker.data.generation':
                lambda m: _del_path(m, ('marker', 'data', 'generation')),
            'workload.uid':
                lambda m: _del_path(m, ('workloads', 0, 'uid')),
            'container.digest':
                lambda m: _del_path(
                    m, ('workloads', 0, 'containers', 0, 'digest')),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_missing_field',
                                 context.exception.reason)

    def test_manifest_empty_workloads_list_raises(self):
        manifest = valid_manifest()
        manifest['workloads'] = []
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertEqual('drift_manifest_empty', context.exception.reason)

    def test_manifest_empty_containers_list_raises(self):
        manifest = valid_manifest()
        manifest['workloads'][0]['containers'] = []
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertEqual('drift_manifest_empty', context.exception.reason)

    def test_manifest_value_level_content_not_revalidated(self):
        # Names/digests etc. are loader territory; verify() only shape-checks
        # what it reads. A malformed digest VALUE must surface as a finding,
        # never as a raise.
        manifest = valid_manifest()
        manifest['workloads'][0]['containers'][0]['digest'] = 'not-a-digest'
        try:
            report = drift.verify(manifest, valid_snapshot(), 'steady')
        except drift.DriftError as exc:
            self.fail(
                'value-level manifest content must not raise, got '
                f'{exc.reason}'
            )
        self.assertIn(
            'drift_digest_mismatch',
            [finding['code'] for finding in report['findings']],
        )

    def test_manifest_unhashable_class_raises_bad_type(self):
        # The defensive manifest validation must stay total: an unhashable
        # 'class' value must raise DriftError, never leak a TypeError from the
        # enum membership test.
        for bad in ([], {}, set()):
            with self.subTest(bad=type(bad).__name__):
                manifest = valid_manifest()
                manifest['workloads'][0]['class'] = bad
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)

    def test_manifest_marker_uid_non_str_raises_bad_type(self):
        # marker.uid is read into a finding's `expected`; a non-str value
        # would make the report JSON-unsafe (dict / list-of-non-str / float /
        # bool). The defensive layer must type-check it. Fail-closed: a
        # non-str uid can never equal the validated snapshot uid, so the
        # finding would always fire — but the report type discipline (M8
        # binds to it) requires the raise instead.
        for bad in ({}, [1, 2], 1.5, True):
            with self.subTest(bad=type(bad).__name__):
                manifest = valid_manifest()
                manifest['marker']['uid'] = bad
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)

    def test_manifest_marker_name_non_str_raises_bad_type(self):
        # Symmetric guard for marker.name (round-2 review observation): the
        # defensive layer type-checks every marker identity field it accepts,
        # so a non-str name raises rather than slipping through as an
        # unchecked value. Drift compares the SNAPSHOT name against the
        # engine constant, so this guard is totality, not a read path.
        for bad in ({}, [1, 2], 1.5, True):
            with self.subTest(bad=type(bad).__name__):
                manifest = valid_manifest()
                manifest['marker']['name'] = bad
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)

    def test_manifest_image_roster_bad_entry_raises_bad_type(self):
        # M3 consumes image_roster in the roster-vs-containers check via
        # set(...): an unhashable/non-str entry must raise the manifest type
        # error instead of leaking a TypeError out of verify() (the D-M2-7
        # fail-closed class). image_roster must be a list, not any other
        # container.
        for bad in (['nested'], {}, 1.5, True):
            with self.subTest(bad=type(bad).__name__):
                manifest = valid_manifest()
                manifest['image_roster'].append(bad)
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(manifest, valid_snapshot(), 'steady')
                self.assertEqual('drift_manifest_bad_type',
                                 context.exception.reason)
        manifest = valid_manifest()
        manifest['image_roster'] = {'analytics'}
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertEqual('drift_manifest_bad_type', context.exception.reason)


# ---------------------------------------------------------------------------
# 3. Snapshot shape raises
# ---------------------------------------------------------------------------

class TestSnapshotShape(DriftAssertions):
    def test_snapshot_missing_top_level_field_raises(self):
        for key in ('namespace', 'marker', 'workloads'):
            with self.subTest(key=key):
                snapshot = valid_snapshot()
                del snapshot[key]
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_missing_field',
                                 context.exception.reason)

    def test_snapshot_missing_marker_field_raises(self):
        for key in ('name', 'uid', 'data'):
            with self.subTest(key=key):
                snapshot = valid_snapshot()
                del snapshot['marker'][key]
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_missing_field',
                                 context.exception.reason)

    def test_snapshot_missing_marker_data_field_raises(self):
        for key in MARKER_DATA_KEYS:
            with self.subTest(key=key):
                snapshot = valid_snapshot()
                del snapshot['marker']['data'][key]
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_missing_field',
                                 context.exception.reason)

    def test_snapshot_missing_workload_entry_field_raises(self):
        for key in SNAPSHOT_ENTRY_KEYS:
            with self.subTest(key=key):
                snapshot = valid_snapshot()
                del snapshot['workloads'][0][key]
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_missing_field',
                                 context.exception.reason)

    def test_snapshot_unknown_top_level_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_unknown_marker_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['marker']['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_unknown_marker_data_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['marker']['data']['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_unknown_workload_entry_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_unknown_container_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_unknown_pvc_field_raises(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][3]['pvc']['extra'] = True
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_unknown_field',
                         context.exception.reason)

    def test_snapshot_bad_type_scalars_raise(self):
        cases = {
            'namespace': lambda s: s.__setitem__('namespace', 123),
            'marker': lambda s: s.__setitem__('marker', 'x'),
            'marker.data': lambda s: s['marker'].__setitem__('data', 'x'),
            'workloads': lambda s: s.__setitem__('workloads', 'x'),
            'workload entry':
                lambda s: s['workloads'].__setitem__(0, 'x'),
            'workload name':
                lambda s: s['workloads'][0].__setitem__('name', 123),
            'workload uid':
                lambda s: s['workloads'][0].__setitem__('uid', 123),
            'generation':
                lambda s: s['workloads'][0].__setitem__('generation', '5'),
            'observedGeneration bool':
                lambda s: s['workloads'][0].__setitem__(
                    'observedGeneration', True),
            'updatedReplicas':
                lambda s: s['workloads'][0].__setitem__('updatedReplicas',
                                                        '1'),
            'container image int':
                lambda s: s['workloads'][0]['containers'][0].__setitem__(
                    'image', 123),
            'pvc string':
                lambda s: s['workloads'][3].__setitem__('pvc', 'string'),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                snapshot = valid_snapshot()
                mutate(snapshot)
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_bad_type',
                                 context.exception.reason)

    def test_snapshot_bad_replicas_raise(self):
        # replicas: explicit int >= 0; bool is never an int; negative and
        # non-int are shape violations.
        for replicas in (True, -1, '1', 1.5):
            with self.subTest(replicas=replicas):
                snapshot = valid_snapshot()
                snapshot['workloads'][0]['replicas'] = replicas
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_bad_type',
                                 context.exception.reason)

    def test_snapshot_empty_strings_raise(self):
        cases = {
            'marker.name': lambda s: s['marker'].__setitem__('name', ''),
            'marker.uid': lambda s: s['marker'].__setitem__('uid', ''),
            'marker.data.generation':
                lambda s: s['marker']['data'].__setitem__('generation', ''),
            'workload name':
                lambda s: s['workloads'][0].__setitem__('name', ''),
            'workload uid':
                lambda s: s['workloads'][0].__setitem__('uid', ''),
            'container name':
                lambda s: s['workloads'][0]['containers'][0].__setitem__(
                    'name', ''),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                snapshot = valid_snapshot()
                mutate(snapshot)
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_empty',
                                 context.exception.reason)

    def test_snapshot_empty_containers_raise(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'] = []
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_empty', context.exception.reason)

    def test_snapshot_empty_pvc_fields_raise(self):
        for field in ('name', 'uid', 'claimName'):
            with self.subTest(field=field):
                snapshot = valid_snapshot()
                snapshot['workloads'][3]['pvc'][field] = ''
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_empty',
                                 context.exception.reason)

    def test_snapshot_duplicate_kind_name_raises(self):
        snapshot = valid_snapshot()
        snapshot['workloads'].append(copy.deepcopy(snapshot['workloads'][0]))
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_duplicate_workload',
                         context.exception.reason)

    def test_snapshot_duplicate_container_name_raises(self):
        # Kubernetes guarantees unique container names in a pod spec, so a
        # duplicate name in a live capture is a malformed capture. It must be
        # rejected (raise), not silently collapsed by the container comparison
        # (which would mask an image drift on the dropped duplicate).
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'].append(
            copy.deepcopy(snapshot['workloads'][0]['containers'][0]))
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_duplicate_container',
                         context.exception.reason)

    def test_snapshot_same_name_different_kind_not_duplicate(self):
        # Duplicate detection is on (kind, name) pairs only. A live twin with
        # the same name but a different kind is NOT a duplicate; it surfaces
        # as an unexpected workload finding instead.
        snapshot = valid_snapshot()
        twin = copy.deepcopy(snapshot['workloads'][0])
        twin['kind'] = 'StatefulSet'
        snapshot['workloads'].append(twin)
        try:
            report = drift.verify(valid_manifest(), snapshot, 'steady')
        except drift.DriftError as exc:
            self.fail(
                'same name with different kind must not raise duplicate, '
                f'got {exc.reason}'
            )
        self.assertIn(
            'drift_unexpected_workload',
            [finding['code'] for finding in report['findings']],
        )

    def test_snapshot_unknown_kind_raises(self):
        for kind in ('Job', 'ReplicaSet', 'deployment', 'CronJob'):
            with self.subTest(kind=kind):
                snapshot = valid_snapshot()
                snapshot['workloads'][0]['kind'] = kind
                with self.assertRaises(drift.DriftError) as context:
                    drift.verify(valid_manifest(), snapshot, 'steady')
                self.assertEqual('drift_snapshot_unknown_kind',
                                 context.exception.reason)

    def test_snapshot_bad_image_two_at_signs(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['image'] = (
            'ghcr.io/x@y@sha256:' + 'a' * 64
        )
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_bad_image',
                         context.exception.reason)

    def test_snapshot_bad_image_uppercase_hex(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['image'] = (
            'ghcr.io/x@sha256:' + 'A' * 64
        )
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_bad_image',
                         context.exception.reason)

    def test_snapshot_bad_image_no_at_sign(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['image'] = (
            'ghcr.io/x:1.2.3'
        )
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_bad_image',
                         context.exception.reason)

    def test_snapshot_bad_image_tag_form(self):
        # The live image shape is ONE no-tag string '<ref>@sha256:<64hex>'
        # (ExecPlan M2 context); the brief enumerates the tag+digest form as
        # a bad_image case.
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['image'] = (
            'ghcr.io/x:1.2.3@sha256:' + 'a' * 64
        )
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_bad_image',
                         context.exception.reason)

    def test_snapshot_bad_image_digest_too_short(self):
        snapshot = valid_snapshot()
        snapshot['workloads'][0]['containers'][0]['image'] = (
            'ghcr.io/x@sha256:' + 'a' * 63
        )
        with self.assertRaises(drift.DriftError) as context:
            drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertEqual('drift_snapshot_bad_image',
                         context.exception.reason)


# ---------------------------------------------------------------------------
# 5. Happy path
# ---------------------------------------------------------------------------

class TestHappyPath(DriftAssertions):
    def test_clean_inputs_ok_in_every_phase(self):
        for phase in ('ceremony', 'steady', 'scaled'):
            with self.subTest(phase=phase):
                report = drift.verify(valid_manifest(), valid_snapshot(),
                                      phase)
                self.assert_well_formed_report(report)
                self.assertTrue(report['ok'])
                self.assertEqual([], report['findings'])

    def test_report_exact_top_level_keys(self):
        report = drift.verify(valid_manifest(), valid_snapshot(), 'steady')
        self.assertEqual(
            {'ok', 'phase', 'manifest_revision', 'verifier_version',
             'findings'},
            set(report),
        )

    def test_report_echoes_phase_revision_and_verifier_version(self):
        for phase in ('ceremony', 'steady', 'scaled'):
            with self.subTest(phase=phase):
                report = drift.verify(valid_manifest(), valid_snapshot(),
                                      phase)
                self.assertEqual(phase, report['phase'])
                self.assertEqual(1, report['manifest_revision'])
                self.assertEqual('1.0.0', report['verifier_version'])


# ---------------------------------------------------------------------------
# 6. Workload checks
# ---------------------------------------------------------------------------

class TestWorkloadChecks(DriftAssertions):
    def test_missing_workload_finds_halt(self):
        snapshot = valid_snapshot()
        _remove_live(snapshot, 'voice-admin')
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_workload_missing',
            severity='halt',
            workload='voice-admin',
            field=None,
        )

    def test_unexpected_workload_finds_halt(self):
        snapshot = valid_snapshot()
        snapshot['workloads'].append(_live_entry(
            'Deployment', 'voice-extra', 'uid-voice-extra',
            replicas=1, generation=1, observed_generation=1,
            updated_replicas=1, ready_replicas=1, available_replicas=1,
            containers=[{
                'name': 'extra',
                'image': 'ghcr.io/poryadok/voiceroot/extra@sha256:'
                         + 'e' * 64,
            }],
            pvc=None,
        ))
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_unexpected_workload',
            severity='halt',
            workload='voice-extra',
            field=None,
        )

    def test_hub_named_live_record_is_exempt(self):
        # A live record named exactly the hub name is skipped silently
        # (hub custody is the existing engine's job; not a manifest workload).
        snapshot = valid_snapshot()
        snapshot['workloads'].append(_live_entry(
            'Deployment', 'voice-nats-pvc-candidate', 'uid-hub-record',
            replicas=1, generation=1, observed_generation=1,
            updated_replicas=1, ready_replicas=1, available_replicas=1,
            containers=[{
                'name': 'nats',
                'image': 'ghcr.io/poryadok/voiceroot/nats@sha256:'
                         + 'd' * 64,
            }],
            pvc=None,
        ))
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_hub_named_live_record_different_kind_exempt_by_name(self):
        # The exemption keys on NAME only (D-M2-4): a live record named the
        # hub name is exempt from the unexpected check even when its kind
        # differs from anything in the manifest.
        snapshot = valid_snapshot()
        snapshot['workloads'].append(_live_entry(
            'StatefulSet', 'voice-nats-pvc-candidate', 'uid-hub-record-ss',
            replicas=0, generation=1, observed_generation=1,
            updated_replicas=None, ready_replicas=None,
            available_replicas=None,
            containers=[{
                'name': 'nats',
                'image': 'ghcr.io/poryadok/voiceroot/nats@sha256:'
                         + 'd' * 64,
            }],
            pvc=None,
        ))
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_uid_mismatch_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['uid'] = 'wrong-admin-uid'
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_uid_mismatch',
            severity='halt',
            workload='voice-admin',
            field='uid',
            expected='uid-voice-admin',
            observed='wrong-admin-uid',
        )

    def test_container_set_mismatch_drop_finds_halt(self):
        manifest = valid_manifest()
        # M3 (D-M3-1): image_roster is now consumed by the drift verifier, so
        # the fixture must stay roster-consistent for this test to isolate the
        # container-set mismatch. Without this, the new admin-sidecar container
        # (registry-prefixed image) would ALSO trip
        # drift_manifest_image_roster_mismatch, adding a second finding.
        manifest['image_roster'].append('admin-sidecar')
        admin = _find_workload(manifest, 'voice-admin')
        admin['containers'].append({
            'name': 'admin-sidecar',
            'image': 'ghcr.io/poryadok/voiceroot/admin-sidecar',
            'digest': 'sha256:' + 'f' * 64,
        })
        snapshot = valid_snapshot()
        live = _find_live(snapshot, 'voice-admin')
        live['containers'] = _manifest_live_containers(admin)[:1]
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_container_set_mismatch',
            severity='halt',
            workload='voice-admin',
            field='containers',
        )

    def test_container_set_mismatch_extra_container_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['containers'].append({
            'name': 'extra-sidecar',
            'image': 'ghcr.io/poryadok/voiceroot/extra@sha256:'
                     + 'e' * 64,
        })
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_container_set_mismatch',
            severity='halt',
            workload='voice-admin',
            field='containers',
        )

    def test_image_mismatch_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/admin-old@sha256:' + 'b' * 64
        )
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_image_mismatch',
            severity='halt',
            workload='voice-admin',
            field='image',
            expected='ghcr.io/poryadok/voiceroot/admin',
            observed='ghcr.io/poryadok/voiceroot/admin-old',
        )

    def test_digest_mismatch_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/admin@sha256:' + 'e' * 64
        )
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_digest_mismatch',
            severity='halt',
            workload='voice-admin',
            field='digest',
            expected='sha256:' + 'b' * 64,
            observed='sha256:' + 'e' * 64,
        )

    def test_pvc_manifest_null_live_present_finds_halt(self):
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-clickhouse')['pvc'] = None
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_pvc_mismatch',
            severity='halt',
            workload='voice-clickhouse',
            field='pvc',
        )

    def test_pvc_manifest_present_live_null_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-clickhouse')['pvc'] = None
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_pvc_mismatch',
            severity='halt',
            workload='voice-clickhouse',
            field='pvc',
        )

    def test_pvc_field_drift_finds_halt(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-clickhouse')['pvc']['uid'] = (
            'wrong-ch-uid'
        )
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_pvc_mismatch',
            severity='halt',
            workload='voice-clickhouse',
            field='uid',
            expected='uid-ch-0',
            observed='wrong-ch-uid',
        )


# ---------------------------------------------------------------------------
# 7. Phase math
# ---------------------------------------------------------------------------

class TestPhaseMath(DriftAssertions):
    def _admin_lifecycle(self, manifest, ceremony, steady):
        _find_workload(manifest, 'voice-admin')['lifecycle'] = {
            'ceremony_replicas': ceremony,
            'steady_replicas': steady,
        }

    def _admin_live(self, snapshot, replicas, *, generation=40,
                    observed_generation=40, updated=1, ready=1,
                    available=1):
        entry = _find_live(snapshot, 'voice-admin')
        entry['replicas'] = replicas
        entry['generation'] = generation
        entry['observedGeneration'] = observed_generation
        entry['updatedReplicas'] = updated
        entry['readyReplicas'] = ready
        entry['availableReplicas'] = available

    def test_ceremony_zero_steady_one_live_one_mismatch_in_ceremony_ok_in_steady(self):
        manifest = valid_manifest()
        self._admin_lifecycle(manifest, 0, 1)
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 1)

        report = drift.verify(manifest, snapshot, 'ceremony')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_replicas_mismatch',
            severity='halt',
            workload='voice-admin',
            field='replicas',
            expected=0,
            observed=1,
        )

        report = drift.verify(manifest, snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_ceremony_zero_steady_one_live_zero_ok_in_ceremony(self):
        manifest = valid_manifest()
        self._admin_lifecycle(manifest, 0, 1)
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 0, generation=5, observed_generation=5,
                         updated=None, ready=None, available=None)

        report = drift.verify(manifest, snapshot, 'ceremony')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_ceremony_zero_steady_one_live_zero_mismatch_in_steady(self):
        manifest = valid_manifest()
        self._admin_lifecycle(manifest, 0, 1)
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 0, generation=5, observed_generation=5,
                         updated=None, ready=None, available=None)

        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        # Steady expects 1: replicas mismatch, and readiness also fails
        # (effective expected > 0, status fields are None). Readiness is NOT
        # gated on the replicas match.
        self.assertEqual(
            ['drift_not_ready', 'drift_replicas_mismatch'],
            [finding['code'] for finding in report['findings']],
        )
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='updatedReplicas',
        )
        self.assert_finding(
            report['findings'][1],
            code='drift_replicas_mismatch',
            severity='halt',
            workload='voice-admin',
            field='replicas',
            expected=1,
            observed=0,
        )

    def test_steady_live_two_replicas_mismatch(self):
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 2)
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_replicas_mismatch',
            severity='halt',
            workload='voice-admin',
            field='replicas',
            expected=1,
            observed=2,
        )

    def test_scaled_live_three_ok(self):
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 3, updated=3, ready=3, available=3)
        report = drift.verify(valid_manifest(), snapshot, 'scaled')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_scaled_live_zero_mismatch(self):
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 0, generation=5, observed_generation=5,
                         updated=None, ready=None, available=None)
        report = drift.verify(valid_manifest(), snapshot, 'scaled')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_replicas_mismatch',
            severity='halt',
            workload='voice-admin',
            field='replicas',
            expected=1,
            observed=0,
        )

    def test_scaled_expected_is_steady_lower_bound(self):
        manifest = valid_manifest()
        self._admin_lifecycle(manifest, 1, 2)
        snapshot = valid_snapshot()
        self._admin_live(snapshot, 1)
        report = drift.verify(manifest, snapshot, 'scaled')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_replicas_mismatch',
            severity='halt',
            workload='voice-admin',
            field='replicas',
            expected=2,
            observed=1,
        )


# ---------------------------------------------------------------------------
# 8. Readiness
# ---------------------------------------------------------------------------

class TestReadiness(DriftAssertions):
    def test_updated_replicas_zero_not_ready(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['updatedReplicas'] = 0
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='updatedReplicas',
        )

    def test_ready_replicas_zero_not_ready(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['readyReplicas'] = 0
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='readyReplicas',
        )

    def test_available_replicas_none_not_ready(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['availableReplicas'] = None
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='availableReplicas',
        )

    def test_observed_generation_below_generation_not_ready(self):
        snapshot = valid_snapshot()
        entry = _find_live(snapshot, 'voice-admin')
        entry['observedGeneration'] = entry['generation'] - 1
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='observedGeneration',
        )

    def test_observed_generation_none_not_ready(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['observedGeneration'] = None
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='observedGeneration',
        )

    def test_generation_none_while_readiness_applies_not_ready(self):
        # generation=None while readiness applies (live replicas 1): the
        # observedGeneration >= generation comparison is undefined, so the
        # workload must be reported not-ready (fail-closed), not skipped.
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['generation'] = None
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='observedGeneration',
        )

    def test_rep_zero_workload_all_status_none_ok_every_phase(self):
        # voice-analytics: cohort, ceremony=0/steady=0, live replicas=0 with
        # ALL status fields None. Expected==0 -> NO readiness requirement at
        # all (frozen initial() mirror); ok in every phase.
        for phase in ('ceremony', 'steady', 'scaled'):
            with self.subTest(phase=phase):
                report = drift.verify(valid_manifest(), valid_snapshot(),
                                      phase)
                self.assertTrue(report['ok'])
                self.assertEqual([], report['findings'])

    def test_scaled_live_three_status_three_ok(self):
        snapshot = valid_snapshot()
        entry = _find_live(snapshot, 'voice-admin')
        entry['replicas'] = 3
        entry['updatedReplicas'] = 3
        entry['readyReplicas'] = 3
        entry['availableReplicas'] = 3
        report = drift.verify(valid_manifest(), snapshot, 'scaled')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_scaled_live_three_status_one_not_ready(self):
        snapshot = valid_snapshot()
        entry = _find_live(snapshot, 'voice-admin')
        entry['replicas'] = 3
        # status stays 1/1/1 -> live replicas > 0 in scaled means the status
        # ints must equal the live count (3).
        report = drift.verify(valid_manifest(), snapshot, 'scaled')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_not_ready',
            severity='halt',
            workload='voice-admin',
            field='updatedReplicas',
        )


# ---------------------------------------------------------------------------
# 9. Class severity
# ---------------------------------------------------------------------------

class TestClassSeverity(DriftAssertions):
    def test_infra_drift_is_track_and_ok_true(self):
        snapshot = valid_snapshot()
        redis = _find_live(snapshot, 'voice-redis')
        redis['uid'] = 'wrong-redis-uid'
        redis['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/redis-old@sha256:' + 'c' * 64
        )
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual({'drift_uid_mismatch', 'drift_image_mismatch'},
                         {finding['code'] for finding in report['findings']})
        for finding in report['findings']:
            self.assertEqual('track', finding['severity'])
            self.assertEqual('voice-redis', finding['workload'])

    def test_cohort_drift_is_halt_and_ok_false(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-analytics')['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/analytics@sha256:' + 'e' * 64
        )
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_digest_mismatch',
            severity='halt',
            workload='voice-analytics',
            field='digest',
        )

    def test_successor_drift_is_halt_and_ok_false(self):
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['uid'] = 'wrong-admin-uid'
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_uid_mismatch',
            severity='halt',
            workload='voice-admin',
            field='uid',
        )

    def test_ignored_workload_with_live_drift_zero_findings(self):
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-redis')['class'] = 'ignored'
        snapshot = valid_snapshot()
        redis = _find_live(snapshot, 'voice-redis')
        redis['uid'] = 'wrong-redis-uid'
        redis['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/redis-old@sha256:' + 'c' * 64
        )
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_ignored_workload_missing_zero_findings(self):
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-redis')['class'] = 'ignored'
        snapshot = valid_snapshot()
        _remove_live(snapshot, 'voice-redis')
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_infra_workload_missing_is_track_not_halt(self):
        # D-M2-1: infra drift never halts. A MISSING infra workload is the
        # most severe infra drift, yet it stays severity track and ok=True.
        snapshot = valid_snapshot()
        _remove_live(snapshot, 'voice-redis')
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_workload_missing',
            severity='track',
            workload='voice-redis',
        )

    def test_infra_pvc_drift_is_track_not_halt(self):
        # Class severity governs PVC drift too: an infra workload's PVC
        # mismatch is track. ("NEVER waivable" is an M6 waiver rule, not a
        # severity rule — it constrains waivers, not the halt/track split.)
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-redis')['pvc'] = {
            'name': 'data-voice-redis-0',
            'uid': 'uid-redis-0',
            'claimName': 'data-voice-redis-0',
        }
        snapshot = valid_snapshot()  # live redis pvc stays None -> mismatch
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertTrue(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_pvc_mismatch',
            severity='track',
            workload='voice-redis',
            field='pvc',
        )


# ---------------------------------------------------------------------------
# 10. Marker / global
# ---------------------------------------------------------------------------

class TestMarkerGlobal(DriftAssertions):
    def test_namespace_mismatch_halt(self):
        snapshot = valid_snapshot()
        snapshot['namespace'] = 'other'
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_namespace_mismatch',
            severity='halt',
            workload=None,
            expected=loader.NAMESPACE,
            observed='other',
        )

    def test_marker_name_mismatch_halt(self):
        snapshot = valid_snapshot()
        snapshot['marker']['name'] = 'voice-nats-generation-old'
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_marker_name_mismatch',
            severity='halt',
            workload=None,
            expected=loader.MARKER_NAME,
            observed='voice-nats-generation-old',
        )

    def test_marker_uid_mismatch_halt(self):
        snapshot = valid_snapshot()
        snapshot['marker']['uid'] = 'wrong-marker-uid'
        report = drift.verify(valid_manifest(), snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_marker_uid_mismatch',
            severity='halt',
            workload=None,
            expected='cbafb90c-1111-2222-3333-444455556666',
            observed='wrong-marker-uid',
        )

    def test_marker_data_mismatch_each_key_halt(self):
        manifest = valid_manifest()
        for key in MARKER_DATA_KEYS:
            with self.subTest(key=key):
                snapshot = valid_snapshot()
                snapshot['marker']['data'][key] = 'tampered'
                report = drift.verify(manifest, snapshot, 'steady')
                self.assertFalse(report['ok'])
                self.assertEqual(1, len(report['findings']))
                self.assert_finding(
                    report['findings'][0],
                    code='drift_marker_data_mismatch',
                    severity='halt',
                    workload=None,
                    field=key,
                    expected=manifest['marker']['data'][key],
                    observed='tampered',
                )

    def test_marker_globals_halt_even_when_all_workloads_infra(self):
        manifest = valid_manifest()
        for workload in manifest['workloads']:
            workload['class'] = 'infra'
        snapshot = valid_snapshot()
        snapshot['namespace'] = 'other'
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_namespace_mismatch',
            severity='halt',
            workload=None,
            expected=loader.NAMESPACE,
            observed='other',
        )


# ---------------------------------------------------------------------------
# 11. Manifest-internal consistency
# ---------------------------------------------------------------------------

class TestConsistency(DriftAssertions):
    def test_proof_role_unknown_halt(self):
        manifest = valid_manifest()
        manifest['proof_requirements']['ghost-worker'] = ['readiness']
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_manifest_proof_role_unknown',
            severity='halt',
            workload=None,
            field=None,
        )

    def test_leaf_role_unknown_halt(self):
        manifest = valid_manifest()
        manifest['leaf_roster'].append('ghost-leaf')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_manifest_leaf_role_unknown',
            severity='halt',
            workload=None,
            field=None,
        )

    def test_job_database_unknown_halt(self):
        manifest = valid_manifest()
        manifest['migration']['jobs'].append({
            'name': 'ghost-job',
            'database': 'ghost-db',
            'files_hash': 'e' * 64,
        })
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_manifest_job_database_unknown',
            severity='halt',
            workload=None,
            field=None,
        )

    def test_hub_name_collision_halt(self):
        manifest = valid_manifest()
        manifest['hub']['name'] = 'voice-admin'
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_manifest_hub_name_collision',
            severity='halt',
            workload=None,
            field=None,
        )

    def test_hub_name_collision_does_not_skip_workload_comparison(self):
        # The collision check flags the bad manifest, but the colliding
        # workload must STILL be compared: drift on it is reported too.
        manifest = valid_manifest()
        manifest['hub']['name'] = 'voice-admin'
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-admin')['uid'] = 'wrong-admin-uid'
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(2, len(report['findings']))
        self.assertEqual(
            {('drift_manifest_hub_name_collision', None),
             ('drift_uid_mismatch', 'voice-admin')},
            {(finding['code'], finding['workload'])
             for finding in report['findings']},
        )

    def test_consistency_sorts_before_workload_findings(self):
        manifest = valid_manifest()
        manifest['proof_requirements']['ghost-worker'] = ['readiness']
        snapshot = valid_snapshot()
        _find_live(snapshot, 'voice-analytics')['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/analytics@sha256:' + 'e' * 64
        )
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(
            [
                ('drift_manifest_proof_role_unknown', None),
                ('drift_digest_mismatch', 'voice-analytics'),
            ],
            [(finding['code'], finding['workload'])
             for finding in report['findings']],
        )


# ---------------------------------------------------------------------------
# 11.5 Manifest-internal consistency (roster-vs-containers, M3)
# ---------------------------------------------------------------------------

class TestRosterConsistency(DriftAssertions):
    """Roster-vs-container consistency (decision D-M3-1, M3 hardening).

    Contract under test: for EVERY manifest workload container (ALL classes,
    including ``ignored``) whose ``image`` string starts with the registry
    prefix ``ghcr.io/poryadok/voiceroot/``, the bare suffix after the prefix
    MUST be a member of ``manifest['image_roster']``. Otherwise exactly one
    halt finding per offending container:

    - ``code`` = ``drift_manifest_image_roster_mismatch``
    - ``severity`` = ``halt`` (so ``ok`` is False when it fires)
    - ``workload`` = the manifest workload name (same semantics as every
      other workload-scoped finding)
    - ``field`` = ``image_roster``
    - ``expected`` = None, ``observed`` = the offending container's full
      image reference (str)

    Semantics pinned by the tests below:

    - Manifest-internal: the check runs in every phase and never depends on
      the snapshot (like the section-11 consistency checks).
    - Direction is containers-subset-of-roster ONLY: a roster that is a
      strict superset of the container services is tolerated.
    - Images NOT starting with the prefix (foreign registries, e.g. nginx)
      are exempt.
    - Fail-closed edges: an image exactly equal to the prefix (empty bare
      name) fires; a nested-path image under the prefix (bare name
      ``sub/img``) fires.
    - ``ignored``-class workloads are still checked: the roster is the
      deployable-image inventory, not the live-comparison scope.

    This is a FINDING, never a raise — the 14 KNOWN_RAISE_TOKENS are
    unchanged. The presence tests pin the halt semantics; the absence tests
    (clean fixture, foreign image, roster superset) are sanity anchors. The
    round-1 characterization tests pin phase-independence, infra-class
    halt-not-track, and coexistence with a container-set mismatch; the
    round-2 tests pin no-case-folding and per-container (no same-workload
    dedup) semantics.
    """

    def test_clean_fixture_no_roster_finding(self):
        # Sanity anchor: the pristine fixture is roster-consistent, so the
        # code must never appear (passes before AND after implementation).
        report = drift.verify(valid_manifest(), valid_snapshot(), 'steady')
        codes = {finding['code'] for finding in report['findings']}
        self.assertNotIn('drift_manifest_image_roster_mismatch', codes)

    def test_container_service_missing_from_roster_halts(self):
        manifest = valid_manifest()
        manifest['image_roster'].remove('analytics')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_manifest_image_roster_mismatch',
            severity='halt',
            workload='voice-analytics',
            field='image_roster',
            expected=None,
            observed='ghcr.io/poryadok/voiceroot/analytics',
        )

    def test_foreign_image_exempt(self):
        # The exemption under test: a foreign image is NOT roster-checked,
        # so removing 'analytics' from the roster must not fire the code.
        # The snapshot stays pristine (it still matches the PRISTINE
        # manifest), so other findings (e.g. image mismatch) may coexist;
        # overall ok is NOT asserted on purpose — only the absence of the
        # roster code.
        manifest = valid_manifest()
        analytics = _find_workload(manifest, 'voice-analytics')
        analytics['containers'][0]['image'] = 'docker.io/library/nginx'
        manifest['image_roster'].remove('analytics')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        codes = {finding['code'] for finding in report['findings']}
        self.assertNotIn('drift_manifest_image_roster_mismatch', codes)

    def test_registry_prefix_empty_bare_name_halts(self):
        # Fail-closed edge: image exactly equal to the prefix -> bare name
        # '' is not in the roster -> the finding fires. The snapshot stays
        # pristine, so other findings (e.g. image mismatch) may coexist;
        # assert on the roster-findings subset.
        manifest = valid_manifest()
        analytics = _find_workload(manifest, 'voice-analytics')
        analytics['containers'][0]['image'] = 'ghcr.io/poryadok/voiceroot/'
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assert_finding(
            roster_findings[0],
            code='drift_manifest_image_roster_mismatch',
            severity='halt',
            workload='voice-analytics',
            field='image_roster',
            expected=None,
            observed='ghcr.io/poryadok/voiceroot/',
        )
        self.assertFalse(report['ok'])

    def test_roster_superset_tolerated(self):
        # Direction is containers-subset-of-roster ONLY: an extra roster
        # entry with no matching container is tolerated — no finding at
        # all, clean report.
        manifest = valid_manifest()
        manifest['image_roster'].append('nats-hub-config-renderer')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        codes = {finding['code'] for finding in report['findings']}
        self.assertNotIn('drift_manifest_image_roster_mismatch', codes)
        self.assertEqual([], report['findings'])
        self.assertTrue(report['ok'])

    def test_nested_path_under_prefix_not_in_roster_halts(self):
        # Fail-closed edge: a nested-path image under the prefix has bare
        # name 'sub/img', which is not a roster member -> the finding
        # fires. Snapshot stays pristine; assert on the roster subset.
        manifest = valid_manifest()
        analytics = _find_workload(manifest, 'voice-analytics')
        analytics['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/sub/img'
        )
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assert_finding(
            roster_findings[0],
            code='drift_manifest_image_roster_mismatch',
            severity='halt',
            workload='voice-analytics',
            field='image_roster',
            expected=None,
            observed='ghcr.io/poryadok/voiceroot/sub/img',
        )
        self.assertFalse(report['ok'])

    def test_ignored_class_workload_still_checked(self):
        # The roster is the deployable-image inventory, not the comparison
        # scope: an ignored-class workload is skipped for live comparison
        # but its containers are STILL roster-checked (all classes).
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-redis')['class'] = 'ignored'
        manifest['image_roster'].remove('redis')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assert_finding(
            roster_findings[0],
            code='drift_manifest_image_roster_mismatch',
            severity='halt',
            workload='voice-redis',
            field='image_roster',
            expected=None,
            observed='ghcr.io/poryadok/voiceroot/redis',
        )
        self.assertFalse(report['ok'])

    def test_multiple_offending_containers_one_finding_each(self):
        # One finding per offending container; the pair-set assertion is
        # order-independent (the report's deterministic sort must not be
        # relied on for these two).
        manifest = valid_manifest()
        manifest['image_roster'].remove('analytics')
        manifest['image_roster'].remove('admin')
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(2, len(roster_findings))
        self.assertEqual(
            {('voice-analytics', 'ghcr.io/poryadok/voiceroot/analytics'),
             ('voice-admin', 'ghcr.io/poryadok/voiceroot/admin')},
            {(finding['workload'], finding['observed'])
             for finding in roster_findings},
        )
        self.assertFalse(report['ok'])

    def test_roster_check_phase_independent(self):
        # The roster check is manifest-internal (it lives in
        # _consistency_findings, which takes no phase): it fires identically
        # in every lifecycle phase and never depends on the snapshot. Round-1
        # review observation: pin phase-independence explicitly.
        manifest = valid_manifest()
        manifest['image_roster'].remove('analytics')
        for phase in ('ceremony', 'steady', 'scaled'):
            with self.subTest(phase=phase):
                report = drift.verify(manifest, valid_snapshot(), phase)
                codes = {finding['code'] for finding in report['findings']}
                self.assertIn('drift_manifest_image_roster_mismatch', codes)
                self.assertFalse(report['ok'])

    def test_infra_class_roster_violation_is_halt_not_track(self):
        # Subtle distinction (round-1 review observation): infra workload
        # DRIFT is track (ok stays True, audit S5), but the roster check is a
        # manifest-internal consistency check that is ALWAYS halt regardless
        # of the workload's class. So an infra container missing from the
        # roster halts the report.
        manifest = valid_manifest()
        manifest['image_roster'].remove('redis')  # voice-redis is infra
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assertEqual('halt', roster_findings[0]['severity'])
        self.assertEqual('voice-redis', roster_findings[0]['workload'])
        self.assertFalse(report['ok'])

    def test_roster_finding_coexists_with_container_set_mismatch(self):
        # No masking (round-1 review observation): a container-set mismatch
        # and a roster violation on the SAME workload both fire independently.
        # The set mismatch suppresses per-CONTAINER pin checks, not the
        # manifest-internal consistency check, so the two codes coexist.
        manifest = valid_manifest()
        admin = _find_workload(manifest, 'voice-admin')
        admin['containers'].append({
            'name': 'admin-sidecar',
            'image': 'ghcr.io/poryadok/voiceroot/admin-sidecar',
            'digest': 'sha256:' + 'f' * 64,
        })
        # Deliberately NOT added to image_roster -> roster violation.
        snapshot = valid_snapshot()
        live = _find_live(snapshot, 'voice-admin')
        live['containers'] = _manifest_live_containers(admin)[:1]  # drop it
        report = drift.verify(manifest, snapshot, 'steady')
        codes = {finding['code'] for finding in report['findings']}
        self.assertIn('drift_container_set_mismatch', codes)
        self.assertIn('drift_manifest_image_roster_mismatch', codes)
        self.assertFalse(report['ok'])

    def test_no_case_folding(self):
        # Round-2 review observation (mutation probe M-D): membership is
        # exact — no case folding in either direction. A roster entry that
        # differs only in case from the bare image name does NOT match, so
        # the finding fires; a case-shifted image does not silently match a
        # correctly-cased roster entry.
        manifest = valid_manifest()
        manifest['image_roster'][0] = 'Analytics'  # wrong case
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assertEqual('voice-analytics', roster_findings[0]['workload'])
        self.assertEqual(
            'ghcr.io/poryadok/voiceroot/analytics',
            roster_findings[0]['observed'])
        self.assertFalse(report['ok'])

        # Reverse direction: case-shifted image vs correctly-cased roster.
        manifest = valid_manifest()
        _find_workload(manifest, 'voice-analytics')['containers'][0][
            'image'] = 'ghcr.io/poryadok/voiceroot/Analytics'
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(1, len(roster_findings))
        self.assertEqual(
            'ghcr.io/poryadok/voiceroot/Analytics',
            roster_findings[0]['observed'])
        self.assertFalse(report['ok'])

    def test_two_offending_containers_same_workload_two_findings(self):
        # Round-2 review observation (mutation probe M-E): findings are
        # per-CONTAINER, never deduplicated by workload. Two offending
        # containers on ONE workload produce two findings (distinct
        # observed refs), even though the workload field is identical.
        manifest = valid_manifest()
        admin = _find_workload(manifest, 'voice-admin')
        admin['containers'].append({
            'name': 'sidecar-a',
            'image': 'ghcr.io/poryadok/voiceroot/sidecar-a',
            'digest': 'sha256:' + 'a' * 64,
        })
        admin['containers'].append({
            'name': 'sidecar-b',
            'image': 'ghcr.io/poryadok/voiceroot/sidecar-b',
            'digest': 'sha256:' + 'b' * 64,
        })
        # Neither sidecar is in image_roster -> two roster violations.
        # The snapshot stays pristine (a container-set mismatch coexists;
        # it does not suppress the consistency check).
        report = drift.verify(manifest, valid_snapshot(), 'steady')
        roster_findings = [
            finding for finding in report['findings']
            if finding['code'] == 'drift_manifest_image_roster_mismatch'
        ]
        self.assertEqual(2, len(roster_findings))
        self.assertEqual(
            {('voice-admin', 'ghcr.io/poryadok/voiceroot/sidecar-a'),
             ('voice-admin', 'ghcr.io/poryadok/voiceroot/sidecar-b')},
            {(finding['workload'], finding['observed'])
             for finding in roster_findings},
        )
        self.assertFalse(report['ok'])


# ---------------------------------------------------------------------------
# 12. Report shape + determinism
# ---------------------------------------------------------------------------

class TestReportShape(DriftAssertions):
    def test_multi_finding_scenario_sorted_order(self):
        manifest, snapshot = _multi_finding_inputs()
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(
            [
                ('drift_namespace_mismatch', None),
                ('drift_uid_mismatch', 'voice-admin'),
                ('drift_digest_mismatch', 'voice-analytics'),
                ('drift_image_mismatch', 'voice-redis'),
            ],
            [(finding['code'], finding['workload'])
             for finding in report['findings']],
        )

    def test_two_calls_return_equal_findings(self):
        manifest, snapshot = _multi_finding_inputs()
        first = drift.verify(manifest, snapshot, 'steady')
        second = drift.verify(manifest, snapshot, 'steady')
        self.assertEqual(first['findings'], second['findings'])
        self.assertEqual(4, len(first['findings']))

    def test_finding_exact_keys(self):
        manifest, snapshot = _multi_finding_inputs()
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertTrue(report['findings'])
        for finding in report['findings']:
            self.assertEqual(
                {'code', 'severity', 'workload', 'field', 'expected',
                 'observed'},
                set(finding),
            )

    def test_severity_values_only_halt_or_track(self):
        manifest, snapshot = _multi_finding_inputs()
        report = drift.verify(manifest, snapshot, 'steady')
        severities = {finding['severity']
                      for finding in report['findings']}
        self.assertEqual({'halt', 'track'}, severities)


# ---------------------------------------------------------------------------
# 13. Fail-closed escape hatch
# ---------------------------------------------------------------------------

class TestFailClosed(DriftAssertions):
    def test_garbage_variants_never_leak_non_drift_exceptions(self):
        for name, manifest, snapshot, phase in garbage_variants():
            with self.subTest(variant=name):
                try:
                    drift.verify(manifest, snapshot, phase)
                except drift.DriftError:
                    pass  # token/report dichotomy asserted below
                except Exception as exc:
                    self.fail(
                        f'verify() leaked {type(exc).__name__} for garbage '
                        f'input {name!r}: {exc}'
                    )

    def test_garbage_variants_raise_known_token_or_well_formed_report(self):
        for name, manifest, snapshot, phase in garbage_variants():
            with self.subTest(variant=name):
                try:
                    report = drift.verify(manifest, snapshot, phase)
                except drift.DriftError as exc:
                    self.assertIsInstance(exc.reason, str)
                    self.assertIn(exc.reason, KNOWN_RAISE_TOKENS)
                    self.assertTrue(str(exc))
                else:
                    self.assert_well_formed_report(report)


# ---------------------------------------------------------------------------
# 14. Census-shaped integration
# ---------------------------------------------------------------------------

class TestCensusIntegration(DriftAssertions):
    def test_census_shaped_snapshot_ok_in_steady(self):
        manifest = valid_manifest()
        snapshot = _census_snapshot(manifest)
        report = drift.verify(manifest, snapshot, 'steady')
        self.assert_well_formed_report(report)
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_census_flip_successor_digest_halts_with_one_finding(self):
        manifest = valid_manifest()
        snapshot = _census_snapshot(manifest)
        admin = _find_live(snapshot, 'voice-admin')
        admin['containers'][0]['image'] = (
            'ghcr.io/poryadok/voiceroot/admin@sha256:' + 'c' * 64
        )
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertFalse(report['ok'])
        self.assertEqual(1, len(report['findings']))
        self.assert_finding(
            report['findings'][0],
            code='drift_digest_mismatch',
            severity='halt',
            workload='voice-admin',
            field='digest',
            expected='sha256:' + 'b' * 64,
            observed='sha256:' + 'c' * 64,
        )


if __name__ == '__main__':
    unittest.main()
