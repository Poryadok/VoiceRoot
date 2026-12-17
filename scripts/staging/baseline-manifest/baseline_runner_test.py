"""M8 runner tests — RED-first against the absent ``baseline_runner``
module.

Naming note: the module was ``runner.py`` in the M8 plan, renamed here to
``baseline_runner.py`` because the frozen ``nats-rollout-preservation``
directory ships its own ``runner.py``/``runner_test.py`` and
``oracle_test.py`` puts that directory first on ``sys.path`` — an
unprefixed name resolves order-dependently (the combined suite would
silently run the frozen ``BootstrapAuthorityTests`` instead of these).

Grounded on the M8 implementation plan (ExecPlan "M8 implementation plan"):

- hub custody (D-M2-4) runs over the RAW capture document (kubectl List
  mappings), never the parsed snapshot (snapshot entries drop
  volumes/securityContext);
- structural checks (single broker/volume, jsdata mount path) are engine
  carve-outs (ExecPlan line 699) — the runner checks manifest-carried
  identity + security only;
- the consumer-contract check is digest-only:
  ``canonical(active_contract) == consumer_contract.digest`` with the
  frozen canonical form (sort_keys compact-JSON sha256,
  ``operator_retirement.py:42``);
- the terminal receipt binds ``manifest_revision`` +
  ``drift.DRIFT_VERIFIER_VERSION`` + the four verdicts + provenance;
  an unsupplied contract/evidence slot is ``provided: false`` — never a
  silent pass (the live feeds are M11 owner ceremony; the cluster is HALT
  and the files are root-owned);
- pure functions: identical inputs yield identical outputs; inputs are
  never mutated; only ``RunnerError`` escapes for input-contract
  violations — every value mismatch is a FINDING.

Fixtures reuse ``capture_test`` shapes; the hub Deployment fixture adds
the frozen custody structure AND values verified against the live capture
document of 2026-12-17 (probe: jsdata PVC volume, pod fsGroup 10000 +
policy OnRootMismatch, nats container uid/gid 10000/nonRoot true, Bound
PVC with the hub PV).
"""

import copy
import hashlib
import json
import unittest

import capture
import drift
import baseline_runner

REGISTRY = 'ghcr.io/poryadok/voiceroot/'

CAPTURED_AT = '2026-12-17T00:00:00Z'
SOURCE_SHA = 'a' * 40
HUB = 'voice-nats-pvc-candidate'
HUB_CLAIM = 'voice-nats-jsdata-x'
HUB_PV = 'pvc-hub-0'

SECURITY = {
    'fsGroup': 10000,
    'fsGroupChangePolicy': 'OnRootMismatch',
    'runAsUser': 10000,
    'runAsGroup': 10000,
    'runAsNonRoot': True,
}


def _hex(seed):
    return hashlib.sha256(seed.encode('utf-8')).hexdigest()


def canonical(row):
    """Frozen canonical form (operator_retirement.py:42)."""
    return hashlib.sha256(
        json.dumps(row, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()


def _hub_deployment():
    """Hub Deployment carrying the frozen custody structure (live-verified
    2026-12-17): jsdata PVC volume, pod securityContext, nats container
    securityContext. Non-custody volumes mirror the live pod."""
    return {
        'kind': 'Deployment', 'apiVersion': 'apps/v1',
        'metadata': {'name': HUB, 'uid': 'uid-hub', 'generation': 100},
        'spec': {
            'replicas': 0,
            'template': {'spec': {
                'securityContext': {
                    'fsGroup': SECURITY['fsGroup'],
                    'fsGroupChangePolicy': SECURITY['fsGroupChangePolicy'],
                },
                'containers': [{
                    'name': 'nats',
                    'image': 'docker.io/library/nats:2.10@sha256:'
                             + _hex('hub'),
                    'securityContext': {
                        'runAsUser': SECURITY['runAsUser'],
                        'runAsGroup': SECURITY['runAsGroup'],
                        'runAsNonRoot': SECURITY['runAsNonRoot'],
                    },
                    'volumeMounts': [{'name': 'jsdata',
                                      'mountPath': '/data'}],
                }],
                'volumes': [
                    {'name': 'jsdata',
                     'persistentVolumeClaim': {'claimName': HUB_CLAIM}},
                    {'name': 'nats-config-template',
                     'configMap': {'name': 'voice-nats-hub-config'}},
                ],
            }},
        },
        'status': {'conditions': [], 'observedGeneration': 100},
    }


def _pvc_item(name, phase='Bound', volume_name=HUB_PV):
    item = {
        'metadata': {'name': name, 'uid': 'uid-pvc/' + name},
        'status': {'phase': phase},
    }
    if volume_name is not None:
        item['spec'] = {'volumeName': volume_name}
    return item


def capture_doc():
    """Capture document = capture_test shapes + custody-carrying hub."""
    import capture_test

    doc = capture_test.capture_document()
    deps = doc['deployments']['items']
    hub_index = next(i for i, d in enumerate(deps)
                     if d['metadata']['name'] == HUB)
    deps[hub_index] = _hub_deployment()
    pvcs = doc['pvcs']['items']
    claim_index = next(i for i, p in enumerate(pvcs)
                       if p['metadata']['name'] == HUB_CLAIM)
    pvcs[claim_index] = _pvc_item(HUB_CLAIM)
    return doc


def baseline():
    import capture_test

    manifest = capture_test.baseline()
    manifest['hub'] = {
        'name': HUB,
        'claim': HUB_CLAIM,
        'pv': HUB_PV,
        'security': dict(SECURITY),
    }
    return manifest


def _manifest(doc):
    """The captured (loader-validated) manifest for the fixture document.

    ``drift.verify`` and the runner consume the captured manifest (with
    ``workloads``/``marker``/``hub``/...), never the classification record.
    """
    return capture.capture(doc, baseline(), CAPTURED_AT,
                           SOURCE_SHA)['manifest']


def _verdict_keys(verdict):
    return set(verdict)


class HubCustodyTest(unittest.TestCase):

    def setUp(self):
        self.doc = capture_doc()
        self.manifest = _manifest(self.doc)

    def test_clean_custody_ok(self):
        verdict = baseline_runner.verify_hub_custody(self.manifest, self.doc)
        self.assertTrue(verdict['ok'])
        self.assertEqual(verdict['findings'], [])

    def test_hub_missing(self):
        doc = copy.deepcopy(self.doc)
        deps = doc['deployments']['items']
        doc['deployments']['items'] = [
            d for d in deps if d['metadata']['name'] != HUB]
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_missing', codes)

    def test_jsdata_volume_claim_mismatch(self):
        doc = copy.deepcopy(self.doc)
        pod = next(d for d in doc['deployments']['items']
                   if d['metadata']['name'] == HUB
                   )['spec']['template']['spec']
        vol = next(v for v in pod['volumes'] if v['name'] == 'jsdata')
        vol['persistentVolumeClaim']['claimName'] = 'other-claim'
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_claim_mismatch', codes)

    def test_jsdata_volume_absent_is_claim_mismatch(self):
        doc = copy.deepcopy(self.doc)
        pod = next(d for d in doc['deployments']['items']
                   if d['metadata']['name'] == HUB
                   )['spec']['template']['spec']
        pod['volumes'] = [v for v in pod['volumes']
                          if v['name'] != 'jsdata']
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_claim_mismatch', codes)

    def test_pvc_missing(self):
        doc = copy.deepcopy(self.doc)
        doc['pvcs']['items'] = [
            p for p in doc['pvcs']['items']
            if p['metadata']['name'] != HUB_CLAIM]
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_pvc_missing', codes)

    def test_pvc_not_bound(self):
        doc = copy.deepcopy(self.doc)
        pvc = next(p for p in doc['pvcs']['items']
                   if p['metadata']['name'] == HUB_CLAIM)
        pvc['status']['phase'] = 'Pending'
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_pvc_not_bound', codes)

    def test_pv_mismatch(self):
        doc = copy.deepcopy(self.doc)
        pvc = next(p for p in doc['pvcs']['items']
                   if p['metadata']['name'] == HUB_CLAIM)
        pvc['spec']['volumeName'] = 'pvc-somebody-else'
        verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_hub_pv_mismatch', codes)

    def test_security_mismatch_each_field(self):
        mutations = {
            'fsGroup': {'fsGroup': 2000},
            'fsGroupChangePolicy': {'fsGroupChangePolicy': 'Always'},
            'runAsUser': {'runAsUser': 2000},
            'runAsGroup': {'runAsGroup': 2000},
            'runAsNonRoot': {'runAsNonRoot': False},
        }
        for field, mutation in mutations.items():
            with self.subTest(field=field):
                doc = copy.deepcopy(self.doc)
                pod = next(d for d in doc['deployments']['items']
                           if d['metadata']['name'] == HUB
                           )['spec']['template']['spec']
                if field in ('fsGroup', 'fsGroupChangePolicy'):
                    pod['securityContext'].update(mutation)
                else:
                    container = next(
                        c for c in pod['containers']
                        if c['name'] == 'nats')
                    container['securityContext'].update(mutation)
                verdict = baseline_runner.verify_hub_custody(self.manifest, doc)
                self.assertFalse(verdict['ok'], field)
                codes = [f['code'] for f in verdict['findings']]
                self.assertIn('runner_hub_security_mismatch', codes)
                fields = [f['field'] for f in verdict['findings']
                          if f['code'] == 'runner_hub_security_mismatch']
                self.assertIn(field, fields)

    def test_does_not_mutate_inputs(self):
        manifest_before = copy.deepcopy(self.manifest)
        doc_before = copy.deepcopy(self.doc)
        baseline_runner.verify_hub_custody(self.manifest, self.doc)
        self.assertEqual(self.manifest, manifest_before)
        self.assertEqual(self.doc, doc_before)

    def test_runner_error_on_bad_inputs(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_hub_custody(None, self.doc)
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_hub_custody(self.manifest, None)
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_hub_custody(self.manifest, {'no': 'doc'})

    def test_manifest_without_hub_key_raises(self):
        manifest = copy.deepcopy(self.manifest)
        del manifest['hub']
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_hub_custody(manifest, self.doc)

    def test_manifest_without_hub_security_raises(self):
        manifest = copy.deepcopy(self.manifest)
        del manifest['hub']['security']
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_hub_custody(manifest, self.doc)


class ConsumerContractTest(unittest.TestCase):

    def setUp(self):
        self.doc = capture_doc()
        self.manifest = _manifest(self.doc)
        self.contract = {'streams': ['voice-events'], 'scripts': {}}
        self.manifest['consumer_contract']['digest'] = canonical(
            self.contract)

    def test_digest_match_ok(self):
        verdict = baseline_runner.verify_consumer_contract(
            self.manifest, self.contract)
        self.assertTrue(verdict['ok'])
        self.assertEqual(verdict['findings'], [])

    def test_digest_mismatch(self):
        verdict = baseline_runner.verify_consumer_contract(
            self.manifest, {'streams': ['different']})
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_contract_digest_mismatch', codes)
        finding = next(f for f in verdict['findings']
                       if f['code'] == 'runner_contract_digest_mismatch')
        self.assertEqual(finding['expected'],
                         self.manifest['consumer_contract']['digest'])
        self.assertEqual(finding['observed'], canonical({'streams': ['different']}))

    def test_runner_error_on_bad_inputs(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_consumer_contract(None, self.contract)
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_consumer_contract(
                self.manifest, 'not-a-document')


class EvidencePolicyTest(unittest.TestCase):

    def setUp(self):
        self.doc = capture_doc()
        self.manifest = _manifest(self.doc)

    def test_match_ok(self):
        files = {
            'census-dump.json': {
                'sha256': _hex('evidence'),
                'bytes': 4096,
            },
        }
        verdict = baseline_runner.verify_evidence_policy(self.manifest, files)
        self.assertTrue(verdict['ok'])
        self.assertEqual(verdict['findings'], [])

    def test_missing_file(self):
        verdict = baseline_runner.verify_evidence_policy(self.manifest, {})
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_evidence_missing', codes)

    def test_sha256_mismatch(self):
        files = {
            'census-dump.json': {
                'sha256': _hex('other'),
                'bytes': 4096,
            },
        }
        verdict = baseline_runner.verify_evidence_policy(self.manifest, files)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_evidence_sha256_mismatch', codes)

    def test_bytes_mismatch(self):
        files = {
            'census-dump.json': {
                'sha256': _hex('evidence'),
                'bytes': 4097,
            },
        }
        verdict = baseline_runner.verify_evidence_policy(self.manifest, files)
        self.assertFalse(verdict['ok'])
        codes = [f['code'] for f in verdict['findings']]
        self.assertIn('runner_evidence_bytes_mismatch', codes)

    def test_empty_policy_trivially_satisfied(self):
        manifest = _manifest(self.doc)
        manifest['evidence_policy'] = {'retained_files': {}}
        verdict = baseline_runner.verify_evidence_policy(manifest, {})
        self.assertTrue(verdict['ok'])
        self.assertEqual(verdict['findings'], [])

    def test_runner_error_on_bad_inputs(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_evidence_policy(None, {})
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.verify_evidence_policy(self.manifest, 'not-a-mapping')


class ReceiptTest(unittest.TestCase):

    def setUp(self):
        self.doc = capture_doc()
        self.manifest = _manifest(self.doc)
        self.snapshot = capture.parse_snapshot(self.doc)
        self.drift_report = drift.verify(
            self.manifest, self.snapshot, 'steady')
        self.custody = baseline_runner.verify_hub_custody(self.manifest, self.doc)

    def test_receipt_schema_and_bindings(self):
        receipt = baseline_runner.build_receipt(
            self.manifest, self.drift_report, self.custody,
            None, None,
            capture_digest='d' * 64, captured_at=CAPTURED_AT)
        self.assertEqual(
            receipt['schema'], baseline_runner.RUNNER_RECEIPT_SCHEMA)
        self.assertEqual(receipt['manifest_revision'],
                         self.manifest['revision'])
        self.assertEqual(receipt['verifier_version'],
                         drift.DRIFT_VERIFIER_VERSION)
        self.assertEqual(receipt['provenance']['capture_digest'],
                         'd' * 64)
        self.assertEqual(receipt['provenance']['captured_at'],
                         CAPTURED_AT)

    def test_receipt_ok_is_and_of_verdicts(self):
        receipt = baseline_runner.build_receipt(
            self.manifest, self.drift_report, self.custody,
            None, None,
            capture_digest='d' * 64, captured_at=CAPTURED_AT)
        self.assertTrue(receipt['ok'])
        self.assertTrue(receipt['verdicts']['drift']['ok'])
        self.assertTrue(receipt['verdicts']['custody']['ok'])
        self.assertFalse(receipt['verdicts']['contract']['provided'])
        self.assertFalse(receipt['verdicts']['evidence']['provided'])

    def test_receipt_not_ok_when_any_verdict_fails(self):
        bad_drift = dict(self.drift_report, ok=False)
        receipt = baseline_runner.build_receipt(
            self.manifest, bad_drift, self.custody,
            None, None,
            capture_digest='d' * 64, captured_at=CAPTURED_AT)
        self.assertFalse(receipt['ok'])

    def test_runner_error_on_bad_inputs(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.build_receipt(
                None, self.drift_report, self.custody,
                None, None,
                capture_digest='d' * 64, captured_at=CAPTURED_AT)

    def test_receipt_rejects_inconsistent_drift_revision(self):
        bad = dict(self.drift_report, manifest_revision=99)
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.build_receipt(
                self.manifest, bad, self.custody,
                None, None,
                capture_digest='d' * 64, captured_at=CAPTURED_AT)

    def test_receipt_rejects_inconsistent_verifier_version(self):
        bad = dict(self.drift_report, verifier_version='0.0.1')
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.build_receipt(
                self.manifest, bad, self.custody,
                None, None,
                capture_digest='d' * 64, captured_at=CAPTURED_AT)


class RunOrchestrationTest(unittest.TestCase):

    def setUp(self):
        self.doc = capture_doc()
        self.manifest = _manifest(self.doc)

    def test_clean_run_produces_ok_receipt(self):
        receipt = baseline_runner.run(self.manifest, self.doc, 'steady',
                             CAPTURED_AT)
        self.assertTrue(receipt['ok'])
        self.assertEqual(
            receipt['schema'], baseline_runner.RUNNER_RECEIPT_SCHEMA)
        self.assertEqual(receipt['manifest_revision'],
                         self.manifest['revision'])
        self.assertEqual(receipt['provenance']['captured_at'],
                         CAPTURED_AT)
        self.assertEqual(
            receipt['provenance']['capture_digest'],
            capture.capture_digest(self.doc))
        self.assertTrue(receipt['verdicts']['drift']['ok'])
        self.assertTrue(receipt['verdicts']['custody']['ok'])
        self.assertFalse(receipt['verdicts']['contract']['provided'])
        self.assertFalse(receipt['verdicts']['evidence']['provided'])

    def test_run_with_supplied_contract_and_evidence(self):
        contract = {'streams': ['voice-events']}
        self.manifest['consumer_contract']['digest'] = canonical(contract)
        files = {
            'census-dump.json': {
                'sha256': _hex('evidence'),
                'bytes': 4096,
            },
        }
        receipt = baseline_runner.run(self.manifest, self.doc, 'steady',
                             CAPTURED_AT,
                             active_contract=contract,
                             evidence_files=files)
        self.assertTrue(receipt['ok'])
        self.assertTrue(receipt['verdicts']['contract']['provided'])
        self.assertTrue(receipt['verdicts']['contract']['ok'])
        self.assertTrue(receipt['verdicts']['evidence']['provided'])
        self.assertTrue(receipt['verdicts']['evidence']['ok'])

    def test_run_with_bad_contract_not_ok(self):
        receipt = baseline_runner.run(
            self.manifest, self.doc, 'steady', CAPTURED_AT,
            active_contract={'streams': ['different']})
        self.assertFalse(receipt['ok'])
        self.assertFalse(
            receipt['verdicts']['contract']['ok'])

    def test_run_missing_cohort_surfaces_drift(self):
        doc = copy.deepcopy(self.doc)
        doc['deployments']['items'] = [
            d for d in doc['deployments']['items']
            if d['metadata']['name'] != 'voice-gateway']
        receipt = baseline_runner.run(self.manifest, doc, 'steady', CAPTURED_AT)
        self.assertFalse(receipt['ok'])
        codes = [f['code'] for f in receipt['verdicts']['drift']['findings']]
        self.assertIn('drift_workload_missing', codes)
        self.assertTrue(receipt['verdicts']['custody']['ok'])

    def test_run_missing_hub_surfaces_custody_only(self):
        # The hub is custody, never a manifest workload (D-M2-4): removing
        # it fires the custody check but leaves drift clean.
        doc = copy.deepcopy(self.doc)
        doc['deployments']['items'] = [
            d for d in doc['deployments']['items']
            if d['metadata']['name'] != HUB]
        receipt = baseline_runner.run(self.manifest, doc, 'steady', CAPTURED_AT)
        self.assertFalse(receipt['ok'])
        custody_codes = [
            f['code'] for f in receipt['verdicts']['custody']['findings']]
        self.assertIn('runner_hub_missing', custody_codes)
        self.assertTrue(receipt['verdicts']['drift']['ok'])

    def test_run_bad_phase_raises(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.run(self.manifest, self.doc, 'bogus', CAPTURED_AT)

    def test_run_bad_manifest_raises(self):
        with self.assertRaises(baseline_runner.RunnerError):
            baseline_runner.run(None, self.doc, 'steady', CAPTURED_AT)

    def test_run_does_not_mutate_inputs(self):
        manifest_before = copy.deepcopy(self.manifest)
        doc_before = copy.deepcopy(self.doc)
        baseline_runner.run(self.manifest, self.doc, 'steady', CAPTURED_AT)
        self.assertEqual(self.manifest, manifest_before)
        self.assertEqual(self.doc, doc_before)


if __name__ == '__main__':
    unittest.main()