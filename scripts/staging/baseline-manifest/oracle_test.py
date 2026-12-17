"""M5 differential oracle: the new drift engine must reproduce frozen verdicts.

Mandatory gate (AUDIT_stg_rearchitecture_plan_20261216.md fix #3; ExecPlan
"M5 implementation plan", decisions D-M5-1..6). The new verifier must
reproduce the frozen verdicts on historical inputs: HALT on the current
successor cluster, identical template/render results on frozen-cohort
inputs, identical fail-closed negatives — encoding the four incident-derived
fail-closed paths (revision-annotation, Gateway epoch, ``index.db``
retention, Bot004 duplicate-token).

Test-only module (D-M5-1): the frozen path stays byte-identical to master.
The oracle IMPORTS frozen pure modules from
``scripts/staging/nats-rollout-preservation`` and
``scripts/staging/nats-known-baseline`` and never modifies them. No
kubectl, no node, no root patches, no cluster access (D-M5-2).

The frozen dialect is per-gate exceptions (``Blocked``/``PlanError``/
``PrerequisiteError``); the new dialect is report findings plus
``DriftError``. Equivalence is therefore asserted per mapped pair through
``FROZEN_VERDICT_MAP`` (D-M5-3): the map is total over every verdict this
module exercises, pinned by ``TestMappingTable``.

Historical inputs are SYNTHESIZED from imported frozen constants
(D-M5-4): no fixture anywhere in the repository represents the current live
cluster (verified 2026-12-17: zero StatefulSet matches across every repo
fixture), so the manifest/snapshot builders carry placeholder identities
(uid/generation/digest values) that carry no verdict weight. The
equivalence claim is about VERDICTS, not identities; real identities come
from the M7 live capture, and real-input equivalence is re-proven by the M7
read-only dry run before any cutover (D-M5-5). Any expectation/behavior
divergence found here is a REAL finding (D-M5-6), never a silently adjusted
expectation.

Windows note: the frozen chain evaluates POSIX-only constructs at import
time (``nats-known-baseline/controller.py`` READ flags, ``root_main.py``
``fcntl``, ``root_cli.py`` ``grp``). ``_shim_posix`` supplies import-time
shims only; on Linux they are no-ops. The oracle drives only pure dict
functions that never open files or call POSIX APIs — the ``grp`` stub
raises ``RuntimeError`` if anything ever tries.
"""
import copy
import os
import sys
import types
import unittest
from pathlib import Path


def _shim_posix():
    """Import-time-only POSIX shims (see module docstring). No-op on Linux."""
    for name, value in (('O_NOFOLLOW', 0x1000), ('O_NONBLOCK', 0x2000),
                        ('O_NOATIME', 0x4000), ('O_DIRECTORY', 0x8000),
                        ('O_CLOEXEC', 0x10000)):
        if not hasattr(os, name):
            setattr(os, name, value)
    try:
        import fcntl  # noqa: F401
    except ModuleNotFoundError:
        stub = types.ModuleType('fcntl')
        stub.LOCK_SH = 1
        stub.LOCK_EX = 2
        stub.LOCK_NB = 4
        stub.LOCK_UN = 8
        stub.flock = lambda *a, **k: None
        sys.modules['fcntl'] = stub
    try:
        import grp  # noqa: F401
    except ModuleNotFoundError:
        def _no_posix(*args, **kwargs):
            raise RuntimeError(
                'POSIX grp access attempted; the oracle never calls it')
        gstub = types.ModuleType('grp')
        gstub.getgrgid = _no_posix
        gstub.getgrnam = _no_posix
        gstub.getgrall = _no_posix
        sys.modules['grp'] = gstub


_shim_posix()

_HERE = Path(__file__).resolve().parent
_STAGING = _HERE.parent
for _path in (str(_HERE),
              str(_STAGING / 'nats-rollout-preservation'),
              str(_STAGING / 'nats-known-baseline')):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# New engine (same package).
import archive  # noqa: E402  (REGISTRY_PREFIX)
import drift  # noqa: E402
import drift_test  # noqa: E402
import loader_test  # noqa: E402

# Frozen verdict surface (imported, never modified — D-M5-1).
import bot_migration  # noqa: E402
import controller  # noqa: E402
import migrations as frozen_migrations  # noqa: E402
import nonnats_plan  # noqa: E402
import operator_reset_test  # noqa: E402
import operator_retirement  # noqa: E402
import preserve  # noqa: E402
import source_plan  # noqa: E402
import source_plan_test  # noqa: E402


# ---------------------------------------------------------------------------
# Synthesized historical inputs (D-M5-4: import, never restate).
# ---------------------------------------------------------------------------

def frozen_cohort_names():
    """The frozen membership set, derived only from imported constants.

    Mirrors the frozen definition site ``operator_retirement.py:1055``
    (``names=CORE|{'voice-web','voice-developer-portal'}``); the two extra
    names are workload names, not cluster-count literals.
    """
    return operator_retirement.CORE | {'voice-web', 'voice-developer-portal'}


# Real successor + StatefulSet names outside the frozen membership set
# (AUDIT:284-287; successor identities recorded in the TT census evidence;
# the StatefulSet names come from the frozen fixture builders in
# source_plan_test.py). The audit enumerates further infra deployments
# without naming them in-repo; the per-entry halt verdict does not depend
# on the full enumeration (every unexpected entry halts independently), and
# the M7 live capture pins the complete roster.
SUCCESSOR_CLUSTER_EXTRAS = (
    'voice-gameintegration',
    'voice-admin',
    'voice-p3-principal-jwks',
    'voice-postgres',
    'voice-clickhouse',
    'voice-minio',
)

_STATEFULSET_NAMES = frozenset({'voice-postgres', 'voice-clickhouse',
                                'voice-minio'})


def frozen_manifest():
    """A loader-valid manifest for the frozen membership set.

    Workload roster: the frozen names minus the hub (the hub is a custody
    record, never a manifest workload — drift.py D-M2-4 collision guard).
    Rosters/databases derive from imported constants (operator_retirement
    CORE/LEAVES, frozen_migrations.DATABASES). Image bare names are derived
    from workload names: the real deployable-image inventory
    (source_authority.IMAGE_NAMES) is pinned by the M7 capture; this
    synthesis keeps the manifest internally consistent (the roster-vs-
    containers check passes cleanly) without inventing a workload-to-image
    mapping the frozen constants do not define. Placeholder identities
    carry no verdict weight (D-M5-4).
    """
    manifest = loader_test.valid_manifest()
    names = sorted(frozen_cohort_names() - {operator_retirement.HUB})
    manifest['workloads'] = [
        {
            'name': name,
            'kind': 'Deployment',
            'class': 'cohort',
            'lifecycle': {'ceremony_replicas': 1, 'steady_replicas': 1},
            'uid': 'uid-' + name,
            'containers': [
                {
                    'name': 'app',
                    'image': archive.REGISTRY_PREFIX + name,
                    'digest': 'sha256:' + '0' * 64,
                },
            ],
            'pvc': None,
        }
        for name in names
    ]
    # The roster may legitimately hold non-container names (archive.py:57-58).
    manifest['image_roster'] = sorted(names) + ['nats-hub-config-renderer']
    manifest['actor_roster'] = sorted(
        set(operator_retirement.LEAVES) | {'gateway'})
    manifest['leaf_roster'] = sorted(operator_retirement.LEAVES)
    manifest['proof_requirements'] = {
        role: ['readiness'] for role in operator_retirement.LEAVES}
    manifest['migration'] = {
        'databases': sorted(frozen_migrations.DATABASES),
        'jobs': [
            {'name': database + '-migrate', 'database': database,
             'files_hash': '0' * 64}
            for database in sorted(frozen_migrations.DATABASES)
        ],
    }
    return manifest


def _frozen_template():
    """A minimal pod template with one container (the frozen gate rewrites
    every non-hub container image from ``old_images``)."""
    return {'spec': {
        'containers': [{'name': 'app', 'image': 'registry.invalid/app:old'}],
        'initContainers': [],
    }}


def frozen_snapshot(names):
    """The snapshot shape ``operator_retirement.media_abort_templates``
    consumes (verified pure/offline in the RED-phase probe):
    ``context.original_snapshots`` per member, ``context.snapshots`` with
    the retained HUB target, ``context.old_images`` per non-hub container."""
    hub = operator_retirement.HUB
    names = sorted(names)
    return {
        'context': {
            'original_snapshots': {
                name: {'spec': {'template': _frozen_template()}}
                for name in names
            },
            'snapshots': {hub: {'spec': {'template': _frozen_template()}}},
            'old_images': {
                name + '/app': 'registry.invalid/app@sha256:' + '0' * 64
                for name in names if name != hub
            },
        },
    }


def successor_snapshot(manifest):
    """Census-mirror snapshot plus the successor-cluster extras."""
    snapshot = drift_test._census_snapshot(manifest)
    for name in SUCCESSOR_CLUSTER_EXTRAS:
        kind = ('StatefulSet' if name in _STATEFULSET_NAMES
                else 'Deployment')
        snapshot['workloads'].append(drift_test._live_entry(
            kind, name, 'uid-' + name,
            replicas=1, generation=40, observed_generation=40,
            updated_replicas=1, ready_replicas=1, available_replicas=1,
            containers=[{'name': 'app',
                         'image': 'registry.invalid/app@sha256:' + '0' * 64}],
            pvc=None))
    return snapshot


# ---------------------------------------------------------------------------
# Verdict normalizers (D-M5-3).
# ---------------------------------------------------------------------------

_FROZEN_ERRORS = (controller.Blocked, nonnats_plan.PlanError,
                  bot_migration.PrerequisiteError)


def frozen_gate(call, *args):
    """Drive a frozen gate; normalize to ``('pass', detail)`` or
    ``('blocked', reason)``.

    Only the frozen dialect's exception classes are caught; any other
    exception propagates — an unexpected exception type is a finding, never
    a silent normalization (D-M5-6).
    """
    try:
        return 'pass', call(*args)
    except _FROZEN_ERRORS as exc:
        return 'blocked', str(exc)


def drift_gate(manifest, snapshot, phase):
    """Drive the new engine; normalize to ``('pass', report)``,
    ``('halt', halt_findings)`` or ``('error', reason)``."""
    try:
        report = drift.verify(manifest, snapshot, phase)
    except drift.DriftError as exc:
        return 'error', exc.reason
    halt = [finding for finding in report['findings']
            if finding['severity'] == drift.SEVERITY_HALT]
    if report['ok']:
        return 'pass', report
    return 'halt', halt


def oracle_case(key):
    """Tag a verdict-producing test with its FROZEN_VERDICT_MAP key."""
    def decorate(method):
        method._oracle_case = key
        return method
    return decorate


# ---------------------------------------------------------------------------
# The mapping table (D-M5-3): total over every verdict this module
# exercises. 'equivalence' = both engines agree; 'boundary' = the frozen
# knowledge has NO drift counterpart by design, and the entry names where
# the knowledge is retained (D-M5-5 — no false equivalence claims).
# ---------------------------------------------------------------------------

FROZEN_VERDICT_MAP = {
    'membership.frozen-cohort-pass': {
        'frozen_gate': 'operator_retirement.media_abort_templates '
                       '(frozen membership snapshot)',
        'frozen_verdict': 'pass: one template per member, HUB retained',
        'kind': 'equivalence',
        'drift_verdict': 'pass: clean report, no findings',
        'drift_codes': [],
        'tests': [
            'TestMembershipVerdict.'
            'test_frozen_cohort_exact_match_passes_both',
        ],
    },
    'membership.successor-cluster-halt': {
        'frozen_gate': 'operator_retirement.media_abort_templates '
                       '(successor-cluster snapshot)',
        'frozen_verdict': 'blocked: operator_retirement_binding_invalid',
        'kind': 'equivalence',
        'drift_verdict': 'halt',
        'drift_codes': ['drift_unexpected_workload'],
        'tests': [
            'TestMembershipVerdict.test_successor_cluster_halts_both',
        ],
    },
    'membership.missing-member-halt': {
        'frozen_gate': 'operator_retirement.media_abort_templates '
                       '(one member removed)',
        'frozen_verdict': 'blocked: operator_retirement_binding_invalid',
        'kind': 'equivalence',
        'drift_verdict': 'halt',
        'drift_codes': ['drift_workload_missing'],
        'tests': [
            'TestMembershipVerdict.test_missing_member_halts_both',
        ],
    },
    'membership.hub-present-exempt': {
        'frozen_gate': 'operator_retirement.media_abort_templates '
                       '(HUB retained in the membership snapshot)',
        'frozen_verdict': 'pass: HUB among the templates — the frozen half '
                          'is pinned by membership.frozen-cohort-pass '
                          '(assertIn(HUB, templates)); this entry pins the '
                          'drift-side exemption and the shape that makes it '
                          'hold (hub in snapshot, not in manifest workloads)',
        'kind': 'equivalence',
        'drift_verdict': 'pass: the hub custody record is exempt from the '
                         'unexpected-workload check via hub.name (D-M2-4)',
        'drift_codes': [],
        'tests': [
            'TestHubCustodyBoundary.test_hub_record_present_is_exempt',
        ],
    },
    'membership.hub-missing-boundary': {
        'frozen_gate': 'operator_retirement.media_abort_templates '
                       '(HUB removed; and the hub slot replaced by a '
                       'successor, isolating the HUB-in-result disjunct)',
        'frozen_verdict': 'blocked: operator_retirement_binding_invalid',
        'kind': 'boundary',
        'drift_verdict': 'pass: no finding (documented boundary)',
        'drift_codes': [],
        'retention': 'drift.py docstring D-M2-4: hub custody is the existing '
                     'engine\'s job (M8); the drift verifier tracks workload '
                     'membership only. The frozen HUB-in-result check '
                     '(operator_retirement.py:1312) stays with the frozen '
                     'path until the M11 disposition.',
        'tests': [
            'TestHubCustodyBoundary.'
            'test_hub_missing_frozen_blocks_new_engine_boundary',
        ],
    },
    'incident.revision-annotation': {
        'frozen_gate': 'nonnats_plan.semantic (Deployment revision bump; '
                       'README:125-131 incident)',
        'frozen_verdict': 'pass: semantic equal (the exemption); a Service '
                          'annotation bump remains drift (kind scope)',
        'kind': 'equivalence',
        'drift_verdict': 'pass: a revision bump is inexpressible in the '
                         'snapshot contract, so it can never produce a '
                         'drift finding; the exercised negative injects an '
                         'annotation field and normalizes to '
                         'error/drift_snapshot_unknown_field — a contract '
                         'violation, not silent drift',
        'drift_codes': [],
        'tests': [
            'TestIncidentRevisionAnnotation.'
            'test_deployment_revision_bump_is_not_drift',
        ],
    },
    'incident.gateway-epoch': {
        'frozen_gate': 'source_plan.compile_plan rendered-gateway validation '
                       '(README:154-164 incident)',
        'frozen_verdict': 'pass: canonical render strict=true; blocked: '
                          'canonical_gateway_delegated_config_invalid '
                          '(strict=false negative)',
        'kind': 'boundary',
        'drift_verdict': 'no counterpart',
        'drift_codes': [],
        'retention': 'render-time validation has no live-state analogue; '
                     'knowledge retained by source_plan_test.py:368-400 '
                     'until the M11 disposition.',
        'tests': [
            'TestIncidentGatewayEpoch.'
            'test_gateway_delegated_identity_render_contract',
        ],
    },
    'incident.index-db-retention': {
        'frozen_gate': 'preserve.native_message_files + '
                       'operator_reset.restored_baseline (README:180-183 '
                       'incident)',
        'frozen_verdict': 'blocked: rollout_native_store_changed '
                          '(duplicate paths) / operator_expiry_reset_refused '
                          '(expired index.db sha flip)',
        'kind': 'boundary',
        'drift_verdict': 'no counterpart',
        'drift_codes': [],
        'retention': 'byte custody is not workload drift (the drift engine '
                     'covers PVC binding only); knowledge retained by '
                     'operator_reset_test.py:58-71 until the M11 disposition.',
        'tests': [
            'TestIncidentIndexDbRetention.'
            'test_native_message_byte_custody_fail_closed',
        ],
    },
    'incident.bot004-duplicate-token': {
        'frozen_gate': 'bot_migration.verify / bot_migration.required '
                       '(README:250-258 incident)',
        'frozen_verdict': 'blocked: bot_forward_constraint_prerequisite_failed',
        'kind': 'boundary',
        'drift_verdict': 'no counterpart',
        'drift_codes': [],
        'retention': 'a SQL prerequisite has no live-workload analogue; '
                     'knowledge retained by bot_migration_test.py until the '
                     'M11 disposition.',
        'tests': [
            'TestIncidentBot004.'
            'test_bot004_prerequisite_fail_closed',
        ],
    },
    'failclosed.new-engine-contract': {
        'frozen_gate': 'the frozen per-gate exception dialect '
                       '(Blocked/PlanError/PrerequisiteError)',
        'frozen_verdict': 'exception',
        'kind': 'boundary',
        'drift_verdict': 'DriftError(reason) contract dialect',
        'drift_codes': ['drift_snapshot_duplicate_workload',
                        'drift_snapshot_bad_image',
                        'drift_input_bad_phase'],
        'retention': 'the two dialects are engine-specific vocabularies; '
                     'drift_test.KNOWN_RAISE_TOKENS pins the new one. The '
                     'audit requirement "identical fail-closed negatives" '
                     'means both engines reject garbage inputs, not token '
                     'equality.',
        'tests': [
            'TestFailClosedNegatives.test_duplicate_snapshot_workload_raises',
            'TestFailClosedNegatives.test_malformed_live_image_raises',
            'TestFailClosedNegatives.test_unknown_phase_raises',
        ],
    },
}


# ---------------------------------------------------------------------------
# Membership verdicts (the load-bearing equivalence).
# ---------------------------------------------------------------------------

class TestMembershipVerdict(unittest.TestCase):

    @oracle_case('membership.frozen-cohort-pass')
    def test_frozen_cohort_exact_match_passes_both(self):
        names = frozen_cohort_names()
        verdict, templates = frozen_gate(
            operator_retirement.media_abort_templates,
            frozen_snapshot(names))
        self.assertEqual('pass', verdict)
        self.assertEqual(len(names), len(templates))
        self.assertIn(operator_retirement.HUB, templates)
        manifest = frozen_manifest()
        drift_verdict, report = drift_gate(
            manifest, drift_test._census_snapshot(manifest), 'steady')
        self.assertEqual('pass', drift_verdict)
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])
        # The manifest really carries the frozen roster: every member is
        # either a workload or the hub custody record (derived, no literal).
        self.assertEqual(len(names), len(manifest['workloads']) + 1)

    @oracle_case('membership.successor-cluster-halt')
    def test_successor_cluster_halts_both(self):
        names = frozen_cohort_names() | set(SUCCESSOR_CLUSTER_EXTRAS)
        verdict, reason = frozen_gate(
            operator_retirement.media_abort_templates,
            frozen_snapshot(names))
        self.assertEqual('blocked', verdict)
        self.assertEqual('operator_retirement_binding_invalid', reason)
        manifest = frozen_manifest()
        drift_verdict, findings = drift_gate(
            manifest, successor_snapshot(manifest), 'steady')
        self.assertEqual('halt', drift_verdict)
        self.assertEqual({'drift_unexpected_workload'},
                         {finding['code'] for finding in findings})
        self.assertEqual(set(SUCCESSOR_CLUSTER_EXTRAS),
                         {finding['workload'] for finding in findings})

    @oracle_case('membership.missing-member-halt')
    def test_missing_member_halts_both(self):
        names = frozen_cohort_names() - {'voice-search'}
        verdict, reason = frozen_gate(
            operator_retirement.media_abort_templates,
            frozen_snapshot(names))
        self.assertEqual('blocked', verdict)
        self.assertEqual('operator_retirement_binding_invalid', reason)
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        drift_test._remove_live(snapshot, 'voice-search')
        drift_verdict, findings = drift_gate(manifest, snapshot, 'steady')
        self.assertEqual('halt', drift_verdict)
        self.assertEqual(['drift_workload_missing'],
                         [finding['code'] for finding in findings])
        self.assertEqual(['voice-search'],
                         [finding['workload'] for finding in findings])


class TestHubCustodyBoundary(unittest.TestCase):

    @oracle_case('membership.hub-present-exempt')
    def test_hub_record_present_is_exempt(self):
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        # The hub custody record is present in the snapshot (census shape)
        # ...
        self.assertTrue(any(entry['name'] == operator_retirement.HUB
                            for entry in snapshot['workloads']))
        # ... and is NOT a manifest workload (D-M2-4 collision guard) ...
        self.assertNotIn(operator_retirement.HUB,
                         [workload['name'] for workload in manifest['workloads']])
        # ... so it must not fire drift_unexpected_workload.
        drift_verdict, report = drift_gate(manifest, snapshot, 'steady')
        self.assertEqual('pass', drift_verdict)
        self.assertEqual([], report['findings'])

    @oracle_case('membership.hub-missing-boundary')
    def test_hub_missing_frozen_blocks_new_engine_boundary(self):
        names = frozen_cohort_names() - {operator_retirement.HUB}
        verdict, reason = frozen_gate(
            operator_retirement.media_abort_templates,
            frozen_snapshot(names))
        self.assertEqual('blocked', verdict)
        self.assertEqual('operator_retirement_binding_invalid', reason)
        # Review round 1 MINOR-1: isolate the frozen `HUB not in result`
        # disjunct (operator_retirement.py:1312). The input above trips the
        # membership-size half of the gate first, so deleting the HUB
        # disjunct would go unnoticed. This input keeps the frozen membership
        # COUNT intact and occupies the hub slot with a real successor name:
        # only the HUB-in-result check can block it (verified both ways
        # 2026-12-17: blocks on the frozen path, passes on a
        # disjunct-removed copy).
        replaced = ((frozen_cohort_names() - {operator_retirement.HUB})
                    | {'voice-gameintegration'})
        self.assertEqual(len(frozen_cohort_names()), len(replaced))
        verdict, reason = frozen_gate(
            operator_retirement.media_abort_templates,
            frozen_snapshot(replaced))
        self.assertEqual('blocked', verdict)
        self.assertEqual('operator_retirement_binding_invalid', reason)
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        drift_test._remove_live(snapshot, operator_retirement.HUB)
        drift_verdict, report = drift_gate(manifest, snapshot, 'steady')
        # DOCUMENTED BOUNDARY, not an equivalence claim: D-M2-4 assigns hub
        # custody to the existing engine (M8); the drift verifier tracks
        # workload membership only. Pinned here so the boundary cannot
        # drift silently; the M8/M11 disposition may tighten it.
        self.assertEqual('pass', drift_verdict)
        self.assertEqual([], report['findings'])


# ---------------------------------------------------------------------------
# The four incident-derived fail-closed paths (D-M5-5).
# ---------------------------------------------------------------------------

class TestIncidentRevisionAnnotation(unittest.TestCase):

    @oracle_case('incident.revision-annotation')
    def test_deployment_revision_bump_is_not_drift(self):
        base = {'kind': 'Deployment',
                'metadata': {'name': 'voice-gateway'}, 'spec': {'x': 1}}
        bump = {'kind': 'Deployment',
                'metadata': {'name': 'voice-gateway',
                             'annotations': {
                                 'deployment.kubernetes.io/revision': '42',
                                 'kubectl.kubernetes.io/last-applied-configuration': '{}'}},
                'spec': {'x': 1}}
        # Frozen: the controller revision bump is exempt (README:125-131).
        self.assertEqual(nonnats_plan.semantic(base),
                         nonnats_plan.semantic(bump))
        # Kind scope: the exemption is Deployment-only; a Service annotation
        # bump REMAINS desired-configuration drift for the frozen comparator.
        svc_base = {'kind': 'Service',
                    'metadata': {'name': 'voice-gateway'}, 'spec': {'x': 1}}
        svc_bump = {'kind': 'Service',
                    'metadata': {'name': 'voice-gateway',
                                 'annotations': {
                                     'deployment.kubernetes.io/revision': '42'}},
                    'spec': {'x': 1}}
        self.assertNotEqual(nonnats_plan.semantic(svc_base),
                            nonnats_plan.semantic(svc_bump))
        # New engine: annotations are outside the snapshot contract entirely,
        # so a revision bump cannot even be expressed — it can never produce
        # a drift finding. Pin the mechanism boundary: an unknown annotation
        # field on a snapshot entry is a contract violation, not silent
        # drift.
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        drift_test._find_live(snapshot, 'voice-gateway')['annotations'] = {
            'deployment.kubernetes.io/revision': '42'}
        drift_verdict, reason = drift_gate(manifest, snapshot, 'steady')
        self.assertEqual('error', drift_verdict)
        self.assertEqual('drift_snapshot_unknown_field', reason)


class TestIncidentGatewayEpoch(unittest.TestCase):

    @oracle_case('incident.gateway-epoch')
    def test_gateway_delegated_identity_render_contract(self):
        # The canonical fixture is the frozen test's own offline fixture
        # (source_plan_test.py:402+): repo templates + fake kube, no
        # kubectl/node (D-M5-2).
        instance = source_plan_test.SourceTests.__new__(
            source_plan_test.SourceTests)
        kube, params = instance.canonical_fixture()
        plan = source_plan.compile_plan(source_plan_test.SOURCE, params,
                                        source_plan_test.decoder, kube)
        gateway = next(object_ for check in plan['checks']
                       for object_ in check['objects']
                       if object_['kind'] == 'Deployment'
                       and object_['name'] == 'voice-gateway')
        container = gateway['desired']['spec']['template']['spec'][
            'containers'][0]
        env = {entry['name']: entry for entry in container['env']}
        # Frozen positive (the incident knowledge is executable): the
        # canonical render carries the strict epoch and the delegated
        # identity refs (source_plan_test.py:368-380 pattern).
        self.assertEqual('true',
                         env['GATEWAY_SESSION_EPOCH_STRICT']['value'])
        self.assertEqual({'name': 'voice-app-config', 'key': 'REDIS_ADDR'},
                         env['GATEWAY_REDIS_ADDR']['valueFrom'][
                             'configMapKeyRef'])
        self.assertEqual(
            {'name': 'voice-gateway-principal-signing', 'key': 'active-kid'},
            env['GATEWAY_PRINCIPAL_ACTIVE_KID']['valueFrom']['secretKeyRef'])
        # Frozen negative (the historical incident input): strict=false is
        # fail-closed (source_plan_test.py:382-400 pattern).
        kube, params = instance.canonical_fixture()

        def invalid(raw):
            object_ = source_plan_test.decoder(raw)
            if (object_['kind'] == 'Deployment'
                    and object_['metadata']['name'] == 'voice-gateway'):
                entries = object_['spec']['template']['spec'][
                    'containers'][0]['env']
                entries[:] = [entry for entry in entries
                              if entry['name'] != 'GATEWAY_SESSION_EPOCH_STRICT']
                entries.append({'name': 'GATEWAY_SESSION_EPOCH_STRICT',
                                'value': 'false'})
            return object_

        verdict, reason = frozen_gate(source_plan.compile_plan,
                                      source_plan_test.SOURCE, params,
                                      invalid, kube)
        self.assertEqual('blocked', verdict)
        self.assertEqual('canonical_gateway_delegated_config_invalid',
                         reason)
        # no drift counterpart: render-time validation has no live-state
        # analogue (FROZEN_VERDICT_MAP 'incident.gateway-epoch').


class TestIncidentIndexDbRetention(unittest.TestCase):

    @oracle_case('incident.index-db-retention')
    def test_native_message_byte_custody_fail_closed(self):
        # (1) preserve.native_message_files: closed record-file bytes.
        good = {'mechanism': 'm', 'file_count': 1, 'bytes': 3,
                'dirs': ['jetstream/x/streams/A/msgs'],
                'files': [{'path': 'jetstream/x/streams/A/msgs/0.blk',
                           'size': 3, 'sha256': 'a' * 64}]}
        result = preserve.native_message_files(good)
        self.assertEqual(1, result['file_count'])
        duplicate = copy.deepcopy(good)
        duplicate['files'].append(
            {'path': 'jetstream/x/streams/A/msgs/0.blk', 'size': 4,
             'sha256': 'b' * 64})
        verdict, reason = frozen_gate(preserve.native_message_files,
                                      duplicate)
        self.assertEqual('blocked', verdict)
        self.assertEqual('rollout_native_store_changed', reason)
        # (2) Caller-level retention (operator_reset_test.py:68-71): the
        # expired index.db sha flip is NOT exempted.
        before, after = operator_reset_test.baseline()
        old = {'files': [{'path': 'streams/user_events/msgs/index.db',
                          'sha256': 'a' * 64}]}
        new = {'files': [{'path': 'streams/user_events/msgs/index.db',
                          'sha256': 'b' * 64}]}
        verdict, reason = frozen_gate(
            operator_reset_test.reset.restored_baseline,
            before, after, copy.deepcopy(after),
            copy.deepcopy(old), copy.deepcopy(new))
        self.assertEqual('blocked', verdict)
        self.assertEqual('operator_expiry_reset_refused', reason)
        # no drift counterpart: byte custody is not workload drift (the
        # drift engine covers PVC binding only — FROZEN_VERDICT_MAP entry).


class TestIncidentBot004(unittest.TestCase):

    @oracle_case('incident.bot004-duplicate-token')
    def test_bot004_prerequisite_fail_closed(self):
        good = {'database': 'bot_db', 'version': 5, 'dirty': False,
                'duplicate_token_groups': 0}
        self.assertEqual(good, bot_migration.verify(good))
        bad_rows = (
            dict(good, duplicate_token_groups=1),  # duplicate tokens
            dict(good, dirty=True),                # dirty schema
            dict(good, version=10),                # out of supported range
            dict(good, database='other'),          # wrong database
            dict(good, extra=1),                   # unknown field
        )
        for row in bad_rows:
            with self.subTest(row=row):
                verdict, reason = frozen_gate(bot_migration.verify, row)
                self.assertEqual('blocked', verdict)
                self.assertEqual(
                    'bot_forward_constraint_prerequisite_failed', reason)
        # required() gates on the Bot004 migration filename for the bot db.
        self.assertTrue(bot_migration.required(
            [{'database': 'bot',
              'files': ['000004_slash_interaction_outbox.up.sql']}]))
        self.assertFalse(bot_migration.required([]))
        self.assertFalse(bot_migration.required(
            [{'database': 'chat',
              'files': ['000004_slash_interaction_outbox.up.sql']}]))
        # no drift counterpart: a SQL prerequisite has no live-workload
        # analogue (FROZEN_VERDICT_MAP 'incident.bot004-duplicate-token').


# ---------------------------------------------------------------------------
# Fail-closed negatives through the new engine (new contract dialect).
# ---------------------------------------------------------------------------

class TestFailClosedNegatives(unittest.TestCase):
    """Historical-shape negatives: garbage inputs fail closed with the
    DriftError contract dialect (the frozen counterpart is its per-gate
    exception dialect — see FROZEN_VERDICT_MAP 'failclosed.new-engine-
    contract')."""

    @oracle_case('failclosed.new-engine-contract')
    def test_duplicate_snapshot_workload_raises(self):
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        snapshot['workloads'].append(copy.deepcopy(snapshot['workloads'][0]))
        verdict, reason = drift_gate(manifest, snapshot, 'steady')
        self.assertEqual('error', verdict)
        self.assertEqual('drift_snapshot_duplicate_workload', reason)

    @oracle_case('failclosed.new-engine-contract')
    def test_malformed_live_image_raises(self):
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        drift_test._find_live(snapshot, 'voice-gateway')['containers'][0][
            'image'] = 'no-digest'
        verdict, reason = drift_gate(manifest, snapshot, 'steady')
        self.assertEqual('error', verdict)
        self.assertEqual('drift_snapshot_bad_image', reason)

    @oracle_case('failclosed.new-engine-contract')
    def test_unknown_phase_raises(self):
        manifest = frozen_manifest()
        snapshot = drift_test._census_snapshot(manifest)
        verdict, reason = drift_gate(manifest, snapshot, 'bogus')
        self.assertEqual('error', verdict)
        self.assertEqual('drift_input_bad_phase', reason)


# ---------------------------------------------------------------------------
# Mapping-table closure (D-M5-3).
# ---------------------------------------------------------------------------

class TestMappingTable(unittest.TestCase):
    """FROZEN_VERDICT_MAP is total over every verdict this module
    exercises, in both directions."""

    def _case_tags(self):
        exercised = {}
        for class_name, value in vars(sys.modules[__name__]).items():
            if (isinstance(value, type)
                    and issubclass(value, unittest.TestCase)):
                for method_name, member in vars(value).items():
                    case = getattr(member, '_oracle_case', None)
                    if case is not None:
                        exercised.setdefault(case, set()).add(
                            f'{class_name}.{method_name}')
        return exercised

    def test_map_is_total_and_well_formed(self):
        for key, entry in FROZEN_VERDICT_MAP.items():
            with self.subTest(key=key):
                self.assertIn(entry['kind'], ('equivalence', 'boundary'))
                self.assertTrue(entry['frozen_gate'])
                self.assertTrue(entry['frozen_verdict'])
                self.assertTrue(entry['drift_verdict'])
                self.assertIsInstance(entry['drift_codes'], list)
                self.assertTrue(entry['tests'])
                if entry['kind'] == 'boundary':
                    self.assertTrue(
                        entry.get('retention'),
                        'boundary entries must name where the knowledge is '
                        'retained')

    def test_closure_over_test_methods(self):
        exercised = self._case_tags()
        self.assertEqual(set(FROZEN_VERDICT_MAP), set(exercised),
                         'every map key must be exercised by a tagged test '
                         'and every tagged test must name a map key')
        for key, entry in FROZEN_VERDICT_MAP.items():
            with self.subTest(key=key):
                self.assertEqual(set(entry['tests']), exercised[key])

    def test_entry_test_references_resolve(self):
        for key, entry in FROZEN_VERDICT_MAP.items():
            for ref in entry['tests']:
                with self.subTest(key=key, ref=ref):
                    class_name, method_name = ref.split('.')
                    test_class = getattr(sys.modules[__name__], class_name)
                    self.assertTrue(
                        callable(getattr(test_class, method_name, None)))

    def test_every_verdict_test_outside_the_meta_class_is_tagged(self):
        # Review round 1 OBSERVATION-2: the bijection above pins the
        # map<->tag correspondence, but a NEW untagged verdict test would
        # leave the map silently claiming totality. Guard: every test
        # method outside TestMappingTable (the map-inspection meta class,
        # whose methods produce no engine verdict) must carry an
        # @oracle_case tag naming a map key.
        for class_name, value in vars(sys.modules[__name__]).items():
            if (isinstance(value, type)
                    and issubclass(value, unittest.TestCase)
                    and value is not TestMappingTable):
                for method_name, member in vars(value).items():
                    if method_name.startswith('test'):
                        with self.subTest(test=f'{class_name}.{method_name}'):
                            self.assertTrue(
                                hasattr(member, '_oracle_case'),
                                'verdict test without an @oracle_case tag; '
                                'add it to FROZEN_VERDICT_MAP or move it '
                                'into TestMappingTable')
