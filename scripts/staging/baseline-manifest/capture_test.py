"""M7 capture-tool tests — RED-first against the absent ``capture`` module.

Grounded on the live read-only shape probe of 2026-12-17 (ExecPlan "M7
implementation plan", fact base):

- marker ConfigMap carries five data keys; the engine contract keeps exactly
  three (projection drops ``phase`` / ``previousGeneration``);
- three live image forms: digest-only, tag+digest (tag must be stripped —
  ``drift._split_image`` rejects a tag before ``@``), tag-only (digest must be
  resolved by the caller via ``resolved_images``);
- rep-0 status keys are exactly ``{conditions, observedGeneration}``; rep-1
  carry all five status ints;
- StatefulSet PVCs carry no ownerReferences; resolution is the
  ``{vct}-{sts}-0`` naming convention;
- the hub Deployment appears live (snapshot) but is custody, never a manifest
  workload.

Fixtures are SYNTHESIZED in the probe's shapes (the real capture document
arrives with the dry run); names/digests are deterministic.

Purity note: ``capture`` must be pure — identical inputs yield identical
outputs and inputs are never mutated (M6 discipline).
"""

import copy
import hashlib
import os
import tempfile
import unittest

import yaml

import capture
import drift
import loader

REGISTRY = 'ghcr.io/poryadok/voiceroot/'

CAPTURED_AT = '2026-12-17T00:00:00Z'
SOURCE_SHA = 'a' * 40


def _hex(seed):
    return hashlib.sha256(seed.encode('utf-8')).hexdigest()


def _uid(name):
    return 'uid-' + hashlib.sha256(name.encode('utf-8')).hexdigest()[:12]


LEAVES = ('analytics', 'auth', 'bot', 'chat', 'file', 'matchmaking',
          'messaging', 'moderation', 'notification', 'realtime', 'role',
          'search', 'social', 'space', 'story', 'subscription', 'user',
          'voice')
COHORT = ('voice-gateway', 'voice-web', 'voice-developer-portal') + tuple(
    'voice-' + leaf for leaf in LEAVES)
SUCCESSORS = ('voice-admin', 'voice-gameintegration', 'voice-p3-principal-jwks')
INFRA_DEPLOYS = ('nats-exporter', 'postgres-exporter', 'redis-exporter',
                 'voice-federation', 'voice-clamav', 'voice-livekit',
                 'voice-redis')
STS_ROWS = (('voice-postgres', 'pgdata'), ('voice-clickhouse', 'chdata'),
            ('voice-minio', 'data'))
HUB = 'voice-nats-pvc-candidate'

INFRA_IMAGES = {
    'nats-exporter':
        'quay.io/prometheus/node-exporter:v1.0@sha256:' + _hex('nats-exp'),
    'postgres-exporter':
        'quay.io/prometheus-community/postgres-exporter@sha256:'
        + _hex('pg-exp'),
    'redis-exporter':
        'quay.io/oliver006/redis-exporter@sha256:' + _hex('redis-exp'),
    'voice-federation': REGISTRY + 'federation@sha256:' + _hex('federation'),
    'voice-clamav': 'docker.io/clamav/clamav:25-alpine',
    'voice-livekit': 'docker.io/livekit/livekit@sha256:' + _hex('livekit'),
    'voice-redis': 'docker.io/library/redis:7-alpine',
}
STS_IMAGES = {
    'voice-postgres': 'docker.io/library/postgres:17-alpine',
    'voice-clickhouse': 'clickhouse/clickhouse-server:25.8-alpine',
    'voice-minio': REGISTRY + 'minio:build@sha256:' + _hex('minio'),
}
RESOLVED_IMAGES = {
    'docker.io/clamav/clamav:25-alpine':
        'docker.io/clamav/clamav@sha256:' + _hex('clamav'),
    'docker.io/library/redis:7-alpine':
        'docker.io/library/redis@sha256:' + _hex('redis-resolved'),
    'docker.io/library/postgres:17-alpine':
        'docker.io/library/postgres@sha256:' + _hex('postgres'),
    'clickhouse/clickhouse-server:25.8-alpine':
        'clickhouse/clickhouse-server@sha256:' + _hex('clickhouse'),
}


def _container_of(name):
    return name[len('voice-'):] if name.startswith('voice-') else name


ROSTER = sorted({
    'gateway', 'web', 'developer-portal', 'admin', 'gameintegration',
    'p3-principal-jwks', 'federation', 'minio', *LEAVES})


def _marker():
    return {
        'metadata': {
            'name': 'voice-nats-generation',
            'uid': 'cbafb90c-6974-4642-86d6-09b2eef1c843',
            'resourceVersion': '4817027',
        },
        'data': {
            'dataPVC': 'voice-nats-jsdata-x',
            'generation': 'r20260930a4',
            'knownRolloutOperation': '0e2be62a3326',
            'phase': 'rollout-capturing',
            'previousGeneration': 'r20260930a3',
        },
    }


def _deploy_item(name, image, replicas, generation=None):
    generation = generation if generation is not None else 100 + replicas
    status = {'conditions': [], 'observedGeneration': generation}
    if replicas:
        status.update({'replicas': replicas, 'updatedReplicas': replicas,
                       'readyReplicas': replicas,
                       'availableReplicas': replicas})
    return {
        'kind': 'Deployment', 'apiVersion': 'apps/v1',
        'metadata': {'name': name, 'uid': _uid(name),
                     'generation': generation},
        'spec': {'replicas': replicas,
                 'template': {'spec': {'containers': [
                     {'name': _container_of(name), 'image': image}]}}},
        'status': status,
    }


def _sts_item(name, vct, image):
    return {
        'kind': 'StatefulSet', 'apiVersion': 'apps/v1',
        'metadata': {'name': name, 'uid': _uid(name), 'generation': 7},
        'spec': {'replicas': 1,
                 'volumeClaimTemplates': [{'metadata': {'name': vct}}],
                 'template': {'spec': {'containers': [
                     {'name': _container_of(name), 'image': image}]}}},
        # A live replicas=1 StatefulSet carries the full status int set
        # (same shape as a rep-1 Deployment); conditions are outside the
        # engine snapshot contract and are dropped by the parser.
        'status': {'replicas': 1, 'updatedReplicas': 1, 'readyReplicas': 1,
                   'availableReplicas': 1, 'observedGeneration': 7},
    }


def _pvc_item(name, phase='Bound'):
    return {'metadata': {'name': name, 'uid': _uid('pvc/' + name)},
            'status': {'phase': phase}}


def capture_document():
    """Synthesized capture document in the live probe's shapes."""
    deps = []
    for name in COHORT:
        deps.append(_deploy_item(
            name, REGISTRY + _container_of(name) + '@sha256:' + _hex(name),
            0))
    for name in SUCCESSORS:
        deps.append(_deploy_item(
            name, REGISTRY + _container_of(name) + '@sha256:' + _hex(name),
            1))
    for name in INFRA_DEPLOYS:
        deps.append(_deploy_item(name, INFRA_IMAGES[name], 1))
    deps.append(_deploy_item(
        HUB, 'docker.io/library/nats:2.10@sha256:' + _hex('hub'), 0))
    stss = [_sts_item(name, vct, STS_IMAGES[name])
            for name, vct in STS_ROWS]
    pvcs = [_pvc_item(f'{vct}-{name}-0') for name, vct in STS_ROWS]
    pvcs.append(_pvc_item('voice-nats-jsdata-x'))
    return {
        'namespace': 'voice-staging',
        'marker': _marker(),
        'deployments': {'kind': 'DeploymentList', 'apiVersion': 'apps/v1',
                        'items': deps},
        'statefulsets': {'kind': 'StatefulSetList', 'apiVersion': 'apps/v1',
                         'items': stss},
        'pvcs': {'kind': 'List', 'apiVersion': 'v1', 'items': pvcs},
        'resolved_images': dict(RESOLVED_IMAGES),
    }


def baseline():
    """Caller-supplied classification + data record (dry-run assembled)."""
    return {
        'cohort': list(COHORT),
        'successor': list(SUCCESSORS),
        'infra': list(INFRA_DEPLOYS) + [name for name, _ in STS_ROWS],
        'hub': {
            'name': HUB,
            'claim': 'voice-nats-jsdata-x',
            'pv': 'pvc-hub-0',
            'security': {
                'fsGroup': 1000,
                'fsGroupChangePolicy': 'OnRootMismatch',
                'runAsUser': 1000,
                'runAsGroup': 1000,
                'runAsNonRoot': True,
            },
        },
        'image_roster': list(ROSTER),
        'actor_roster': ['gateway', *LEAVES],
        'leaf_roster': list(LEAVES),
        'proof_requirements': {'gateway': ['ceremony-binding']},
        'migration': {
            'databases': ['voice-postgres-db'],
            'jobs': [{'name': 'pg-migrate', 'database': 'voice-postgres-db',
                      'files_hash': _hex('migrate')}],
        },
        'consumer_contract': {
            'digest': _hex('contract'),
            'streams_subjects_durables': {'voice-events': {'worker-a': {}}},
            'additive_rule': 'additive-only',
        },
        'evidence_policy': {
            'retained_files': {
                'census-dump.json': {'sha256': _hex('evidence'),
                                     'bytes': 4096},
            },
        },
        'review': {
            'reviewer': 'Opencode-Stg-Deploy',
            'evidence': 'tt:OPS-STG-SUCCESSOR-ADMISSION-R1-V1',
            'gis_provenance_ref': 'owner-record:d859e8ed8238',
        },
        'revision': 1,
        'supersedes': None,
    }


def _capture():
    return capture.capture(capture_document(), baseline(), CAPTURED_AT,
                           SOURCE_SHA)


def _entry(snapshot, name):
    for entry in snapshot['workloads']:
        if entry['name'] == name:
            return entry
    raise AssertionError(f'no snapshot entry {name!r}')


class TestCaptureDocumentShape(unittest.TestCase):
    def test_valid_document_parses(self):
        snapshot = capture.parse_snapshot(capture_document())
        self.assertEqual('voice-staging', snapshot['namespace'])
        self.assertEqual({'namespace', 'marker', 'workloads'},
                         set(snapshot))

    def test_verifier_version_constant(self):
        self.assertEqual('0.1.0', capture.CAPTURE_VERIFIER_VERSION)

    def test_missing_top_key(self):
        for key in ('namespace', 'marker', 'deployments', 'statefulsets',
                    'pvcs', 'resolved_images'):
            doc = capture_document()
            del doc[key]
            with self.assertRaises(capture.CaptureError) as ctx:
                capture.parse_snapshot(doc)
            self.assertEqual('capture_input_missing', ctx.exception.reason)

    def test_unknown_top_key(self):
        doc = capture_document()
        doc['secrets'] = {'items': []}
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_unknown', ctx.exception.reason)

    def test_namespace_must_match_engine_constant(self):
        doc = capture_document()
        doc['namespace'] = 'voice-production'
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_namespace_mismatch',
                         ctx.exception.reason)

    def test_marker_projection_drops_live_extra_keys(self):
        snapshot = capture.parse_snapshot(capture_document())
        marker = snapshot['marker']
        self.assertEqual({'name', 'uid', 'data'}, set(marker))
        self.assertEqual('voice-nats-generation', marker['name'])
        self.assertEqual(
            {'dataPVC': 'voice-nats-jsdata-x', 'generation': 'r20260930a4',
             'knownRolloutOperation': '0e2be62a3326'},
            marker['data'])

    def test_marker_missing_contract_key_fails(self):
        for key in ('dataPVC', 'generation', 'knownRolloutOperation'):
            doc = capture_document()
            del doc['marker']['data'][key]
            with self.assertRaises(capture.CaptureError) as ctx:
                capture.parse_snapshot(doc)
            self.assertEqual('capture_input_bad_marker',
                             ctx.exception.reason)

    def test_marker_empty_value_fails(self):
        doc = capture_document()
        doc['marker']['data']['generation'] = ''
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_marker', ctx.exception.reason)

    def test_marker_uid_missing_fails(self):
        doc = capture_document()
        del doc['marker']['metadata']['uid']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_marker', ctx.exception.reason)

    def test_list_shapes(self):
        for key in ('deployments', 'statefulsets', 'pvcs'):
            doc = capture_document()
            doc[key] = {'items': 'nope'}
            with self.assertRaises(capture.CaptureError) as ctx:
                capture.parse_snapshot(doc)
            self.assertEqual('capture_input_bad_type', ctx.exception.reason)
            doc = capture_document()
            doc[key] = 'nope'
            with self.assertRaises(capture.CaptureError) as ctx:
                capture.parse_snapshot(doc)
            self.assertEqual('capture_input_bad_type', ctx.exception.reason)

    def test_resolved_images_must_be_mapping(self):
        doc = capture_document()
        doc['resolved_images'] = []
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_type', ctx.exception.reason)


class TestImageNormalization(unittest.TestCase):
    def _snapshot_with(self, image):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['template']['spec'][
            'containers'][0]['image'] = image
        return capture.parse_snapshot(doc)

    def test_digest_form_passes_through(self):
        image = REGISTRY + 'gateway@sha256:' + _hex('gateway')
        entry = _entry(self._snapshot_with(image), 'voice-gateway')
        self.assertEqual(image, entry['containers'][0]['image'])

    def test_tag_plus_digest_strips_tag(self):
        digest = _hex('minio')
        image = REGISTRY + 'minio:build@sha256:' + digest
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-minio')
        self.assertEqual(REGISTRY + 'minio@sha256:' + digest,
                         entry['containers'][0]['image'])

    def test_tag_only_resolved(self):
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-postgres')
        self.assertEqual('docker.io/library/postgres@sha256:'
                         + _hex('postgres'),
                         entry['containers'][0]['image'])

    def test_tag_only_unresolved_fails(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['template']['spec'][
            'containers'][0]['image'] = 'nginx:latest'
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_unresolved_image', ctx.exception.reason)

    def test_unparseable_image_fails(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['template']['spec'][
            'containers'][0]['image'] = 'not-an-image-at-all'
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_image', ctx.exception.reason)

    def test_non_string_image_fails(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['template']['spec'][
            'containers'][0]['image'] = 7
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_image', ctx.exception.reason)

    def test_manifest_splits_ref_and_digest(self):
        result = _capture()
        entry = result['manifest']['workloads']
        gateway = next(w for w in entry if w['name'] == 'voice-gateway')
        container = gateway['containers'][0]
        self.assertEqual({'name', 'image', 'digest'}, set(container))
        self.assertEqual(REGISTRY + 'gateway', container['image'])
        self.assertEqual('sha256:' + _hex('voice-gateway'),
                         container['digest'])

    def test_manifest_tag_plus_digest_ref_is_tag_free(self):
        result = _capture()
        minio = next(w for w in result['manifest']['workloads']
                     if w['name'] == 'voice-minio')
        self.assertEqual(REGISTRY + 'minio', minio['containers'][0]['image'])
        self.assertEqual('sha256:' + _hex('minio'),
                         minio['containers'][0]['digest'])


class TestSnapshotAssembly(unittest.TestCase):
    def test_rep0_entry_has_no_status_ints(self):
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-gateway')
        self.assertEqual(0, entry['replicas'])
        self.assertIsNone(entry['updatedReplicas'])
        self.assertIsNone(entry['readyReplicas'])
        self.assertIsNone(entry['availableReplicas'])
        self.assertEqual(entry['generation'], entry['observedGeneration'])

    def test_rep1_entry_carries_all_status_ints(self):
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-admin')
        self.assertEqual(1, entry['replicas'])
        for field in ('updatedReplicas', 'readyReplicas',
                      'availableReplicas'):
            self.assertEqual(1, entry[field])

    def test_entry_exact_keys(self):
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-gateway')
        self.assertEqual(
            {'kind', 'name', 'uid', 'replicas', 'generation',
             'observedGeneration', 'updatedReplicas', 'readyReplicas',
             'availableReplicas', 'containers', 'pvc'},
            set(entry))

    def test_entries_sorted_and_complete(self):
        snapshot = capture.parse_snapshot(capture_document())
        names = [(e['kind'], e['name']) for e in snapshot['workloads']]
        self.assertEqual(sorted(names), names)
        # every deployment + every sts + the hub appears exactly once
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(('Deployment', HUB), names)
        self.assertEqual(len(names), len(COHORT) + len(SUCCESSORS)
                         + len(INFRA_DEPLOYS) + len(STS_ROWS) + 1)

    def test_missing_replicas_fails_without_default(self):
        doc = capture_document()
        del doc['deployments']['items'][0]['spec']['replicas']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_replicas', ctx.exception.reason)

    def test_boolean_replicas_fails(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['replicas'] = True
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_replicas', ctx.exception.reason)

    def test_negative_replicas_fails(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['replicas'] = -1
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_replicas', ctx.exception.reason)

    def test_missing_uid_fails(self):
        doc = capture_document()
        del doc['deployments']['items'][0]['metadata']['uid']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_workload', ctx.exception.reason)

    def test_duplicate_container_names_fail(self):
        doc = capture_document()
        containers = doc['deployments']['items'][0]['spec']['template'][
            'spec']['containers']
        containers.append(dict(containers[0]))
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_duplicate_container',
                         ctx.exception.reason)

    def test_empty_containers_fail(self):
        doc = capture_document()
        doc['deployments']['items'][0]['spec']['template']['spec'][
            'containers'] = []
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_bad_workload', ctx.exception.reason)

    def test_statefulset_pvc_resolved_by_convention(self):
        snapshot = capture.parse_snapshot(capture_document())
        entry = _entry(snapshot, 'voice-postgres')
        self.assertEqual({'name', 'uid', 'claimName'}, set(entry['pvc']))
        self.assertEqual('pgdata-voice-postgres-0', entry['pvc']['name'])
        self.assertEqual('pgdata-voice-postgres-0', entry['pvc']['claimName'])
        self.assertEqual(_uid('pvc/pgdata-voice-postgres-0'),
                         entry['pvc']['uid'])

    def test_deployment_pvc_is_none(self):
        snapshot = capture.parse_snapshot(capture_document())
        self.assertIsNone(_entry(snapshot, 'voice-gateway')['pvc'])

    def test_statefulset_pvc_missing_fails(self):
        doc = capture_document()
        doc['pvcs']['items'] = [item for item in doc['pvcs']['items']
                                if item['metadata']['name']
                                != 'pgdata-voice-postgres-0']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_pvc_missing', ctx.exception.reason)

    def test_statefulset_pvc_unbound_fails(self):
        doc = capture_document()
        for item in doc['pvcs']['items']:
            if item['metadata']['name'] == 'pgdata-voice-postgres-0':
                item['status']['phase'] = 'Pending'
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_pvc_missing', ctx.exception.reason)

    def test_statefulset_without_vct_has_no_pvc(self):
        doc = capture_document()
        doc['statefulsets']['items'][0]['spec']['volumeClaimTemplates'] = []
        snapshot = capture.parse_snapshot(doc)
        self.assertIsNone(_entry(snapshot, 'voice-postgres')['pvc'])

    def test_ambiguous_volume_claim_templates_fail(self):
        doc = capture_document()
        vcts = doc['statefulsets']['items'][0]['spec']['volumeClaimTemplates']
        vcts.append({'metadata': {'name': 'extra'}})
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.parse_snapshot(doc)
        self.assertEqual('capture_input_ambiguous_pvc', ctx.exception.reason)


class TestClassification(unittest.TestCase):
    def test_classes_assigned(self):
        result = _capture()
        by_name = {w['name']: w for w in result['manifest']['workloads']}
        self.assertEqual('cohort', by_name['voice-gateway']['class'])
        self.assertEqual('successor', by_name['voice-admin']['class'])
        self.assertEqual('infra', by_name['voice-redis']['class'])
        self.assertEqual('infra', by_name['voice-postgres']['class'])
        self.assertNotIn(HUB, by_name)

    def test_hub_in_snapshot_but_not_in_manifest_workloads(self):
        result = _capture()
        self.assertIn(HUB,
                      {e['name'] for e in result['snapshot']['workloads']})
        self.assertNotIn(HUB,
                         {w['name'] for w in result['manifest']['workloads']})

    def test_hub_record_passthrough(self):
        result = _capture()
        self.assertEqual(baseline()['hub'], result['manifest']['hub'])

    def test_unclassified_workload_fails(self):
        doc = capture_document()
        doc['deployments']['items'].append(
            _deploy_item('voice-stranger', REGISTRY + 'stranger@sha256:'
                         + _hex('stranger'), 1))
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(doc, baseline(), CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_unclassified_workload',
                         ctx.exception.reason)

    def test_double_listed_workload_fails(self):
        base = baseline()
        base['infra'].append('voice-admin')
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_hub_name_in_class_list_fails(self):
        base = baseline()
        base['cohort'].append(HUB)
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_lifecycle_defaults_by_class(self):
        result = _capture()
        by_name = {w['name']: w for w in result['manifest']['workloads']}
        self.assertEqual({'ceremony_replicas': 0, 'steady_replicas': 0},
                         by_name['voice-gateway']['lifecycle'])
        self.assertEqual({'ceremony_replicas': 1, 'steady_replicas': 1},
                         by_name['voice-admin']['lifecycle'])
        self.assertEqual({'ceremony_replicas': 1, 'steady_replicas': 1},
                         by_name['voice-redis']['lifecycle'])

    def test_lifecycle_override(self):
        base = baseline()
        base['lifecycle_overrides'] = {
            'voice-admin': {'ceremony_replicas': 0, 'steady_replicas': 1}}
        result = capture.capture(capture_document(), base, CAPTURED_AT,
                                 SOURCE_SHA)
        by_name = {w['name']: w for w in result['manifest']['workloads']}
        self.assertEqual({'ceremony_replicas': 0, 'steady_replicas': 1},
                         by_name['voice-admin']['lifecycle'])

    def test_lifecycle_override_unknown_workload_fails(self):
        base = baseline()
        base['lifecycle_overrides'] = {
            'voice-stranger': {'ceremony_replicas': 0,
                               'steady_replicas': 1}}
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_lifecycle_override_bad_shape_fails(self):
        base = baseline()
        base['lifecycle_overrides'] = {
            'voice-admin': {'ceremony_replicas': 0}}
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_baseline_missing_key_fails(self):
        base = baseline()
        del base['leaf_roster']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_baseline_unknown_key_fails(self):
        base = baseline()
        base['surprise'] = 1
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)

    def test_baseline_lists_must_be_unique_str_lists(self):
        base = baseline()
        base['cohort'].append('voice-gateway')
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_input_bad_baseline', ctx.exception.reason)


class TestCandidateManifest(unittest.TestCase):
    def test_candidate_passes_loader_validation(self):
        result = _capture()
        loader._validate(result['manifest'])  # raises on failure

    def test_candidate_shape(self):
        result = _capture()
        manifest = result['manifest']
        self.assertEqual(loader.SCHEMA, manifest['schema'])
        self.assertEqual(loader.NAMESPACE, manifest['namespace'])
        self.assertEqual(loader.TOP_LEVEL_KEYS, set(manifest))
        self.assertEqual([], manifest['waivers'])
        self.assertEqual(1, manifest['revision'])
        self.assertIsNone(manifest['supersedes'])

    def test_generated_from(self):
        doc = capture_document()
        result = capture.capture(doc, baseline(), CAPTURED_AT, SOURCE_SHA)
        generated = result['manifest']['generated_from']
        self.assertEqual(
            {'captured_at', 'capture_digest', 'source_sha',
             'verifier_version'}, set(generated))
        self.assertEqual(CAPTURED_AT, generated['captured_at'])
        self.assertEqual(SOURCE_SHA, generated['source_sha'])
        self.assertEqual(capture.CAPTURE_VERIFIER_VERSION,
                         generated['verifier_version'])
        self.assertEqual(capture.capture_digest(doc),
                         generated['capture_digest'])

    def test_capture_digest_deterministic_and_order_insensitive(self):
        doc = capture_document()
        digest_a = capture.capture_digest(doc)
        digest_b = capture.capture_digest(copy.deepcopy(doc))
        self.assertEqual(digest_a, digest_b)
        self.assertRegex(digest_a, r'^[0-9a-f]{64}$')
        reordered = {key: doc[key] for key in reversed(list(doc))}
        self.assertEqual(digest_a, capture.capture_digest(reordered))

    def test_marker_from_capture(self):
        result = _capture()
        self.assertEqual(
            {'name': 'voice-nats-generation',
             'uid': 'cbafb90c-6974-4642-86d6-09b2eef1c843',
             'data': {'dataPVC': 'voice-nats-jsdata-x',
                      'generation': 'r20260930a4',
                      'knownRolloutOperation': '0e2be62a3326'}},
            result['manifest']['marker'])

    def test_workload_uids_from_capture(self):
        result = _capture()
        for workload in result['manifest']['workloads']:
            entry = _entry(result['snapshot'], workload['name'])
            self.assertEqual(entry['uid'], workload['uid'])

    def test_workloads_sorted_by_kind_and_name(self):
        result = _capture()
        keys = [(w['kind'], w['name'])
                for w in result['manifest']['workloads']]
        self.assertEqual(sorted(keys), keys)

    def test_bad_captured_at_fails(self):
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), baseline(), '', SOURCE_SHA)
        self.assertEqual('capture_input_bad_type', ctx.exception.reason)

    def test_bad_source_sha_fails(self):
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), baseline(), CAPTURED_AT, '')
        self.assertEqual('capture_input_bad_type', ctx.exception.reason)

    def test_registry_image_missing_from_roster_fails(self):
        base = baseline()
        base['image_roster'] = [name for name in base['image_roster']
                                if name != 'gateway']
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_image_not_in_roster',
                         ctx.exception.reason)

    def test_foreign_images_exempt_from_roster_check(self):
        # postgres/clickhouse/redis refs are not under the registry prefix;
        # removing nothing from the roster keeps them valid. A roster that
        # lacks ONLY foreign names must still pass.
        base = baseline()
        base['image_roster'] = ['gateway', 'web', 'developer-portal',
                                'admin', 'gameintegration',
                                'p3-principal-jwks', 'federation', 'minio',
                                *LEAVES]
        loader._validate(capture.capture(capture_document(), base,
                                         CAPTURED_AT, SOURCE_SHA)['manifest'])

    def test_expected_roster_size_enforced(self):
        base = baseline()
        base['expected_image_roster_size'] = len(base['image_roster']) + 1
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_image_roster_size_mismatch',
                         ctx.exception.reason)

    def test_expected_roster_size_match_passes(self):
        base = baseline()
        base['expected_image_roster_size'] = len(base['image_roster'])
        result = capture.capture(capture_document(), base, CAPTURED_AT,
                                 SOURCE_SHA)
        loader._validate(result['manifest'])

    def test_invalid_baseline_surfaces_as_manifest_invalid(self):
        # A baseline that passes capture shape checks but violates a loader
        # invariant (revision must be >= 1) is wrapped by the loader gate.
        base = baseline()
        base['revision'] = 0
        with self.assertRaises(capture.CaptureError) as ctx:
            capture.capture(capture_document(), base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual('capture_manifest_invalid', ctx.exception.reason)


class TestDiff(unittest.TestCase):
    def _candidate(self):
        return _capture()['manifest']

    def test_identical_manifests_produce_no_rows(self):
        candidate = self._candidate()
        self.assertEqual([], capture.diff_manifests(candidate,
                                                    copy.deepcopy(candidate)))

    def test_first_run_mode_marks_everything_added(self):
        candidate = self._candidate()
        rows = capture.diff_manifests(None, candidate)
        self.assertTrue(rows)
        self.assertEqual({'added'}, set(row['op'] for row in rows))
        paths = {row['path'] for row in rows}
        self.assertIn('workloads', paths)
        self.assertIn('marker', paths)
        self.assertEqual(sorted(paths), sorted(set(row['path'] for row in rows)))

    def test_class_change_row(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        for workload in other['workloads']:
            if workload['name'] == 'voice-admin':
                workload['class'] = 'cohort'
        rows = capture.diff_manifests(candidate, other)
        self.assertEqual(
            [{'op': 'changed',
              'path': 'workloads/Deployment/voice-admin/class',
              'before': 'successor', 'after': 'cohort'}],
            rows)

    def test_workload_added_and_removed_rows(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['workloads'] = [w for w in other['workloads']
                              if w['name'] != 'voice-admin']
        other['workloads'].append(dict(next(
            w for w in candidate['workloads'] if w['name'] == 'voice-redis'),
            name='voice-brave-new'))
        rows = capture.diff_manifests(candidate, other)
        ops = {(row['op'], row['path']) for row in rows}
        self.assertIn(('removed', 'workloads/Deployment/voice-admin'), ops)
        self.assertIn(('added', 'workloads/Deployment/voice-brave-new'), ops)

    def test_marker_data_change_row(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['marker']['data']['generation'] = 'rX'
        rows = capture.diff_manifests(candidate, other)
        self.assertEqual(
            [{'op': 'changed', 'path': 'marker/data/generation',
              'before': 'r20260930a4', 'after': 'rX'}],
            rows)

    def test_roster_change_row(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['image_roster'] = other['image_roster'][:-1]
        rows = capture.diff_manifests(candidate, other)
        self.assertEqual(['image_roster'], [row['path'] for row in rows])
        self.assertEqual('changed', rows[0]['op'])

    def test_revision_change_row(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['revision'] = 2
        rows = capture.diff_manifests(candidate, other)
        self.assertEqual(
            [{'op': 'changed', 'path': 'revision', 'before': 1,
              'after': 2}],
            rows)

    def test_rows_sorted_by_op_then_path(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['revision'] = 2
        other['marker']['data']['generation'] = 'rX'
        rows = capture.diff_manifests(candidate, other)
        keys = [(row['op'], row['path']) for row in rows]
        self.assertEqual(sorted(keys), keys)
        self.assertGreater(len(rows), 1)

    def test_purity_inputs_unmutated(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['revision'] = 2
        before_a = copy.deepcopy(candidate)
        before_b = copy.deepcopy(other)
        capture.diff_manifests(candidate, other)
        self.assertEqual(before_a, candidate)
        self.assertEqual(before_b, other)

    def test_determinism(self):
        candidate = self._candidate()
        other = copy.deepcopy(candidate)
        other['revision'] = 2
        first = capture.diff_manifests(candidate, other)
        second = capture.diff_manifests(copy.deepcopy(candidate),
                                        copy.deepcopy(other))
        self.assertEqual(first, second)


class TestPurity(unittest.TestCase):
    def test_capture_does_not_mutate_inputs(self):
        doc = capture_document()
        base = baseline()
        doc_before = copy.deepcopy(doc)
        base_before = copy.deepcopy(base)
        capture.capture(doc, base, CAPTURED_AT, SOURCE_SHA)
        self.assertEqual(doc_before, doc)
        self.assertEqual(base_before, base)

    def test_identical_inputs_identical_outputs(self):
        first = _capture()
        second = _capture()
        self.assertEqual(first, second)

    def test_parse_snapshot_purity(self):
        doc = capture_document()
        before = copy.deepcopy(doc)
        capture.parse_snapshot(doc)
        self.assertEqual(before, doc)


class TestRealInputEquivalence(unittest.TestCase):
    """Closes the HARD GAP: real-shape capture document -> candidate ->
    drift verdicts behave as documented on SYNTHESIZED census data."""

    def test_steady_phase_is_clean(self):
        result = _capture()
        report = drift.verify(result['manifest'], result['snapshot'],
                              'steady')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_ceremony_phase_is_clean(self):
        result = _capture()
        report = drift.verify(result['manifest'], result['snapshot'],
                              'ceremony')
        self.assertTrue(report['ok'])
        self.assertEqual([], report['findings'])

    def test_report_binds_manifest_revision(self):
        result = _capture()
        report = drift.verify(result['manifest'], result['snapshot'],
                              'steady')
        self.assertEqual(1, report['manifest_revision'])
        self.assertEqual('1.0.0', report['verifier_version'])

    def test_mutated_image_digest_halts(self):
        result = _capture()
        snapshot = result['snapshot']
        entry = _entry(snapshot, 'voice-admin')
        entry['containers'][0]['image'] = entry['containers'][0]['image'] \
            .replace(_hex('voice-admin'), 'f' * 64)
        report = drift.verify(result['manifest'], snapshot, 'steady')
        self.assertFalse(report['ok'])
        codes = {finding['code'] for finding in report['findings']}
        self.assertIn('drift_digest_mismatch', codes)

    def test_missing_workload_halts(self):
        result = _capture()
        snapshot = result['snapshot']
        snapshot['workloads'] = [entry for entry in snapshot['workloads']
                                 if entry['name'] != 'voice-analytics']
        report = drift.verify(result['manifest'], snapshot, 'steady')
        self.assertFalse(report['ok'])
        codes = {finding['code'] for finding in report['findings']}
        self.assertIn('drift_workload_missing', codes)

    def test_extra_workload_halts(self):
        result = _capture()
        # An extra live Deployment the manifest does not know: re-parse a
        # capture document carrying it so the snapshot entry has the full
        # parsed shape drift.verify expects.
        doc = capture_document()
        doc['deployments']['items'].append(_deploy_item(
            'voice-stranger', REGISTRY + 'stranger@sha256:'
            + _hex('stranger'), 1))
        snapshot = capture.parse_snapshot(doc)
        report = drift.verify(result['manifest'], snapshot, 'steady')
        self.assertFalse(report['ok'])
        codes = {finding['code'] for finding in report['findings']}
        self.assertIn('drift_unexpected_workload', codes)

    def test_yaml_roundtrip_via_loader(self):
        result = _capture()
        manifest = result['manifest']
        handle, path = tempfile.mkstemp(suffix='.yaml')
        try:
            with os.fdopen(handle, 'w', encoding='utf-8') as stream:
                yaml.safe_dump(manifest, stream, sort_keys=False)
            loaded = loader.load_manifest(path)
        finally:
            os.unlink(path)
        self.assertEqual(manifest, loaded)


if __name__ == '__main__':
    unittest.main()