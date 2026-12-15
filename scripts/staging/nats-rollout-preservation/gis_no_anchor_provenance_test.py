"""No-anchor GIS provenance: owner-record admission without a first-install anchor."""
import copy
import unittest
from unittest.mock import patch

import gis_first_install as gis
import gis_existing_update_test as fixtures
import gis_existing_update as existing


def no_anchor_pair():
    """A live GIS pair that was never first-install managed: the MARKER is
    absent on both rows, plus the owner-written provenance record binding
    their exact current identity and spec digests."""
    kube, _state, _receipt = fixtures.first_install()
    for key in (gis.SERVICE, gis.DEPLOYMENT):
        kube.objects[key]['metadata']['annotations'].pop(gis.MARKER, None)
    service, deployment = kube.objects[gis.SERVICE], kube.objects[gis.DEPLOYMENT]
    record = {'schema': existing.NO_ANCHOR_SCHEMA,
              'operation': 'eeeeeeeeeeee',
              'namespace_uid': kube.get('namespace', gis.NS)['metadata']['uid'],
              'service_uid': service['metadata']['uid'],
              'deployment_uid': deployment['metadata']['uid'],
              'service_sha256': gis.digest(gis.semantic(service)),
              'deployment_sha256': gis.digest(gis.semantic(deployment)),
              'recorded_at': '2026-12-15T00:00:00Z',
              'recorded_by': 'owner-ceremony'}
    return kube, record


def serve(files):
    """Patch the module-private JSON reader with a path-name dispatcher.

    files maps a file name to its value or an exception instance; any name
    absent from the mapping raises FileNotFoundError, mirroring the private
    root-owned store semantics."""
    def read(path, *_args, **_kwargs):
        if path.name not in files:
            raise FileNotFoundError(path.name)
        value = files[path.name]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)
    return patch.object(existing, 'private_json', side_effect=read)


def normalized_pair(binding, deployment, service):
    return {'deployment_mode': 'preserved-active',
            'deployment_uid': deployment['metadata']['uid'],
            'service_uid': service['metadata']['uid'],
            'deployment': gis.semantic(deployment), 'service': gis.semantic(service)}


class ProvenanceRecordTest(unittest.TestCase):
    def test_valid_record_roundtrips(self):
        _kube, record = no_anchor_pair()
        with serve({'gis-no-anchor-provenance.json': record}):
            self.assertEqual(existing.load_no_anchor_provenance(), record)

    def test_absent_record_is_none(self):
        with serve({}):
            self.assertIsNone(existing.load_no_anchor_provenance())

    def test_invalid_records_fail_closed(self):
        _kube, record = no_anchor_pair()
        mutations = {
            'wrong-schema': lambda row: row.update(schema='voice-gis-other-v1'),
            'extra-key': lambda row: row.update(extra=1),
            'missing-key': lambda row: row.pop('recorded_by'),
            'operation-uppercase': lambda row: row.update(operation='EEEEEEEEEEEE'),
            'operation-short': lambda row: row.update(operation='eee'),
            'operation-int': lambda row: row.update(operation=12),
            'service-sha-short': lambda row: row.update(service_sha256='a' * 63),
            'deployment-sha-uppercase': lambda row: row.update(deployment_sha256='A' * 64),
            'deployment-sha-int': lambda row: row.update(deployment_sha256=1),
            'namespace-uid-empty': lambda row: row.update(namespace_uid=''),
            'recorded-at-empty': lambda row: row.update(recorded_at=''),
            'recorded-by-int': lambda row: row.update(recorded_by=7),
            'not-a-dict': lambda row: None,
        }
        for fault, mutate in mutations.items():
            candidate = copy.deepcopy(record)
            mutated = mutate(candidate)
            payload = record if mutated is None and fault == 'not-a-dict' else candidate
            if fault == 'not-a-dict':
                payload = [1, 2, 3]
            with self.subTest(fault=fault), \
                    serve({'gis-no-anchor-provenance.json': payload}), \
                    self.assertRaisesRegex(gis.Blocked, 'gis_existing_no_anchor_provenance_invalid'):
                existing.load_no_anchor_provenance()


class NoAnchorBindingTest(unittest.TestCase):
    def test_reference_binds_exact_record_contents(self):
        _kube, record = no_anchor_pair()
        reference = existing.no_anchor_reference(record)
        self.assertEqual(reference, {'operation': record['operation'],
                                     'receipt_sha256': gis.digest(record)})
        self.assertEqual(existing.no_anchor_reference(copy.deepcopy(record)), reference)

    def test_no_anchor_original_pins_record_digest_and_ready_shape(self):
        _kube, record = no_anchor_pair()
        original = existing.no_anchor_original(record)
        self.assertEqual(set(original), {'receipt_sha256', 'namespace_uid', 'ready'})
        self.assertEqual(original['receipt_sha256'], gis.digest(record))
        self.assertEqual(original['namespace_uid'], record['namespace_uid'])
        self.assertEqual(original['ready'], {
            'deployment_uid': record['deployment_uid'],
            'service_uid': record['service_uid'],
            'deployment_spec_sha256': record['deployment_sha256'],
            'service_spec_sha256': record['service_sha256']})
        # load_successors checks original_receipt['receipt_sha256'] against
        # the anchor reference: the genesis shapes must agree.
        self.assertEqual(original['receipt_sha256'],
                         existing.no_anchor_reference(record)['receipt_sha256'])

    def test_admit_binding_is_recognized(self):
        kube, record = no_anchor_pair()
        binding = existing.no_anchor_admit(record, kube)
        existing.validate(binding)
        self.assertTrue(existing.is_no_anchor_binding(binding, record))
        self.assertEqual(binding['anchor_sha256'], gis.digest(record))
        self.assertEqual(binding['operation'], record['operation'])
        self.assertIsNone(binding['target'])
        self.assertIsNone(binding['target_service'])

    def test_foreign_binding_or_record_is_not_no_anchor(self):
        kube, record = no_anchor_pair()
        binding = existing.no_anchor_admit(record, kube)
        foreign = copy.deepcopy(record)
        foreign['recorded_at'] = '2026-12-16T00:00:00Z'
        self.assertFalse(existing.is_no_anchor_binding(binding, foreign))
        other_operation = copy.deepcopy(record)
        other_operation['operation'] = 'ffffffffffff'
        self.assertFalse(existing.is_no_anchor_binding(binding, other_operation))
        self.assertFalse(existing.is_no_anchor_binding(binding, None))
        self.assertFalse(existing.is_no_anchor_binding(None, record))
        legacy_kube, legacy_state, legacy_receipt = fixtures.first_install()
        legacy = existing.enroll_first_install(legacy_receipt, legacy_state, legacy_kube)
        self.assertFalse(existing.is_no_anchor_binding(legacy, record))


class NoAnchorAdmitTest(unittest.TestCase):
    def reject(self, fault, mutate_record=None, mutate_kube=None):
        kube, record = no_anchor_pair()
        if mutate_record is not None:
            mutate_record(record)
        if mutate_kube is not None:
            mutate_kube(kube)
        with self.subTest(fault=fault), self.assertRaisesRegex(
                gis.Blocked, 'gis_existing_no_anchor_pair_changed'):
            existing.no_anchor_admit(record, kube)

    def test_marker_on_either_row_rejected(self):
        def stamp(key):
            def mutate(kube):
                kube.objects[key]['metadata']['annotations'][gis.MARKER] = 'eeeeeeeeeeee'
            return mutate
        self.reject('service-marked', mutate_kube=stamp(gis.SERVICE))
        self.reject('deployment-marked', mutate_kube=stamp(gis.DEPLOYMENT))

    def test_uid_mismatch_rejected(self):
        self.reject('service-uid', mutate_record=lambda row: row.update(
            service_uid='00000000-0000-0000-0000-000000000099'))
        self.reject('deployment-uid', mutate_record=lambda row: row.update(
            deployment_uid='00000000-0000-0000-0000-000000000098'))
        self.reject('namespace-uid', mutate_record=lambda row: row.update(
            namespace_uid='00000000-0000-0000-0000-000000000097'))

    def test_spec_digest_mismatch_rejected(self):
        self.reject('service-sha', mutate_record=lambda row: row.update(service_sha256='b' * 64))
        self.reject('deployment-sha', mutate_record=lambda row: row.update(deployment_sha256='c' * 64))

    def test_terminating_rows_rejected(self):
        def stamp(key):
            def mutate(kube):
                kube.objects[key]['metadata']['deletionTimestamp'] = '2026-12-15T00:00:00Z'
            return mutate
        self.reject('service-terminating', mutate_kube=stamp(gis.SERVICE))
        self.reject('deployment-terminating', mutate_kube=stamp(gis.DEPLOYMENT))

    def test_namespace_terminating_rejected(self):
        def mutate(kube):
            kube.objects[('Namespace', gis.NS)] = {
                'metadata': {'uid': '00000000-0000-0000-0000-000000000001',
                             'deletionTimestamp': '2026-12-15T00:00:00Z'}}
        self.reject('namespace-terminating', mutate_kube=mutate)

    def test_row_namespace_mismatch_rejected(self):
        def mutate(kube):
            kube.objects[gis.SERVICE]['metadata']['namespace'] = 'other-namespace'
        self.reject('row-namespace', mutate_kube=mutate)

    def test_absent_row_rejected(self):
        def mutate(kube):
            kube.objects.pop(gis.DEPLOYMENT)
        self.reject('deployment-absent', mutate_kube=mutate)


class LoadAuthorityNoAnchorTest(unittest.TestCase):
    def test_missing_record_with_live_pair_fails_closed(self):
        kube, _record = no_anchor_pair()
        with serve({}), self.assertRaisesRegex(gis.Blocked, 'gis_existing_anchor_missing'):
            existing.load_authority(kube)

    def test_fresh_cluster_without_pair_returns_none(self):
        from gis_prerequisite_test import ReadyKube
        with serve({}):
            self.assertIsNone(existing.load_authority(ReadyKube()))

    def test_record_admits_fresh_unmarked_pair(self):
        kube, record = no_anchor_pair()
        with serve({'gis-no-anchor-provenance.json': record}):
            binding = existing.load_authority(kube)
        existing.validate(binding)
        self.assertTrue(existing.is_no_anchor_binding(binding, record))

    def test_latest_transition_with_record_is_invalid(self):
        kube, record = no_anchor_pair()
        active = {'gis_latest_transition': {'operation': 'ffffffffffff', 'receipt_sha256': 'd' * 64}}
        files = {'active-release.json': active, 'gis-no-anchor-provenance.json': record}
        with serve(files), self.assertRaisesRegex(gis.Blocked, 'gis_existing_active_reference_invalid'):
            existing.load_authority(kube)

    def test_chain_without_checkpoint_is_missing(self):
        kube, record = no_anchor_pair()
        files = {'active-release.json': {'operation': 'ffffffffffff'},
                 'gis-no-anchor-provenance.json': record}
        with serve(files), self.assertRaisesRegex(gis.Blocked, 'gis_existing_successor_missing'):
            existing.load_authority(kube)

    def test_chain_without_receipt_section_is_invalid(self):
        kube, record = no_anchor_pair()
        files = {'active-release.json': {'operation': 'ffffffffffff'},
                 'gis-no-anchor-provenance.json': record,
                 'checkpoint.json': {'status': 'PASS', 'operation': 'ffffffffffff'}}
        with serve(files), self.assertRaisesRegex(gis.Blocked, 'gis_existing_successor_invalid'):
            existing.load_authority(kube)


class LoadExpectedActiveTest(unittest.TestCase):
    def test_legacy_active_row_returned(self):
        active = {'gis_first_install_transition': {'operation': 'dddddddddddd',
                                                   'receipt_sha256': 'a' * 64}}
        with serve({'active-release.json': active}):
            self.assertEqual(existing.load_expected_active(), active)

    def test_latest_transition_row_returned(self):
        active = {'gis_latest_transition': {'operation': 'ffffffffffff', 'receipt_sha256': 'b' * 64}}
        with serve({'active-release.json': active}):
            self.assertEqual(existing.load_expected_active(), active)

    def test_first_no_anchor_rollout_returns_record(self):
        _kube, record = no_anchor_pair()
        with serve({'gis-no-anchor-provenance.json': record}):
            self.assertEqual(existing.load_expected_active(), record)

    def test_published_base_row_returned(self):
        _kube, record = no_anchor_pair()
        base = {'schema': 'voice-gis-existing-update-v1', 'operation': record['operation'],
                'anchor_sha256': gis.digest(record)}
        with serve({'active-release.json': base, 'gis-no-anchor-provenance.json': record}):
            self.assertEqual(existing.load_expected_active(), base)

    def test_missing_record_and_active_fails_closed(self):
        with serve({}), self.assertRaisesRegex(gis.Blocked, 'gis_existing_anchor_missing'):
            existing.load_expected_active()

    def test_non_dict_active_is_invalid(self):
        with serve({'active-release.json': [1]}), \
                self.assertRaisesRegex(gis.Blocked, 'gis_existing_active_reference_invalid'):
            existing.load_expected_active()


class NoAnchorExpectedActiveGateTest(unittest.TestCase):
    def test_gate_accepts_record_and_base_row_shapes(self):
        _kube, record = no_anchor_pair()
        anchor = existing.no_anchor_reference(record)
        self.assertTrue(existing.no_anchor_expected_active(record, anchor))
        self.assertTrue(existing.no_anchor_expected_active(
            {'operation': record['operation']}, anchor))

    def test_gate_rejects_tampered_and_foreign_shapes(self):
        _kube, record = no_anchor_pair()
        anchor = existing.no_anchor_reference(record)
        tampered = copy.deepcopy(record)
        tampered['recorded_at'] = '2026-12-16T00:00:00Z'
        self.assertFalse(existing.no_anchor_expected_active(tampered, anchor))
        self.assertFalse(existing.no_anchor_expected_active(
            {'schema': 'voice-gis-existing-update-v1', 'operation': record['operation']}, anchor))
        self.assertFalse(existing.no_anchor_expected_active(
            {'operation': 'EEEEEEEEEEEE'}, anchor))
        self.assertFalse(existing.no_anchor_expected_active({'operation': 12}, anchor))
        self.assertFalse(existing.no_anchor_expected_active({}, anchor))


class BindNormalizedTargetNoAnchorTest(unittest.TestCase):
    def bind(self, binding, deployment, service, *, no_anchor):
        pair = normalized_pair(binding, deployment, service)
        return existing.bind_normalized_target(binding, deployment, service, False,
                                               'app-only', gis.digest(pair), no_anchor=no_anchor)

    def test_no_anchor_requires_marker_absent_on_both_rows(self):
        kube, record = no_anchor_pair()
        binding = existing.no_anchor_admit(record, kube)
        deployment = copy.deepcopy(kube.objects[gis.DEPLOYMENT])
        service = copy.deepcopy(kube.objects[gis.SERVICE])
        bound = self.bind(binding, deployment, service, no_anchor=True)
        existing.validate(bound)
        self.assertIsNotNone(bound['target'])
        stamped = copy.deepcopy(deployment)
        stamped['metadata']['annotations'][gis.MARKER] = record['operation']
        with self.assertRaisesRegex(gis.Blocked, 'gis_existing_target_invalid'):
            self.bind(binding, stamped, service, no_anchor=True)
        stamped_service = copy.deepcopy(service)
        stamped_service['metadata']['annotations'][gis.MARKER] = record['operation']
        with self.assertRaisesRegex(gis.Blocked, 'gis_existing_target_invalid'):
            self.bind(binding, deployment, stamped_service, no_anchor=True)

    def test_legacy_requires_marker_equal_to_operation(self):
        kube, state, receipt = fixtures.first_install()
        binding = existing.enroll_first_install(receipt, state, kube)
        deployment = copy.deepcopy(kube.objects[gis.DEPLOYMENT])
        service = copy.deepcopy(kube.objects[gis.SERVICE])
        bound = self.bind(binding, deployment, service, no_anchor=False)
        existing.validate(bound)
        stripped = copy.deepcopy(deployment)
        stripped['metadata']['annotations'].pop(gis.MARKER)
        with self.assertRaisesRegex(gis.Blocked, 'gis_existing_target_invalid'):
            self.bind(binding, stripped, service, no_anchor=False)


if __name__ == '__main__':
    unittest.main()