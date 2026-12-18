"""M11 / P1 ceremony CLI tests — RED-first against the absent
``ceremony_cli`` module.

Grounded on the P1 implementation plan
(``.agent/execplans/PLAN_m11_p1_ceremony_cli_20261218.md``) and the proven
M7b/M8 reference flow (ExecPlan Progress, TT ``c3``/``c4``):

- the merged package is pure modules only; the ceremony flow lives in the
  temporary M7b dry-run scripts. P1 productizes it as a reviewed,
  sha-pinnable CLI: capture document -> assembled baseline -> candidate
  manifest -> diff -> terminal receipt -> ceremony evidence (phase carried,
  the receipt schema does not bind it);
- ``assemble_baseline(doc, frozen)`` is a tested PURE function ported from
  the M7b assembly (``m7b_dryrun.py:267-297`` derivation logic): frozen
  constants (a single reviewed records file) + the live capture document,
  never cluster I/O;
- exit codes are honest and distinct: ``0`` terminal verdict OK, ``1`` HALT
  verdict (a real result, recorded as HALT), ``2`` tooling/argument error —
  never conflated;
- unsupplied contract/evidence slots stay ``provided: false`` — never a
  silent pass (baseline_runner contract);
- artifacts are deterministic (sorted-key JSON/YAML; same inputs ->
  byte-identical outputs) and inputs are never mutated;
- the CLI does NOT sign or freeze the baseline — freezing baseline authority
  #2 is the owner's Phase 5 step (runbook section 4); the CLI produces the
  evidence for that decision.

Fixtures reuse ``capture_test`` shapes; the hub Deployment fixture comes
from ``baseline_runner_test`` (custody-carrying hub, live-verified values).
The synthetic frozen record below mirrors the shape of the reviewed
``frozen-records`` file the CLI consumes; the real committed record is
verified separately (shape test + the M7b regression pin recorded in the PR).
"""

import copy
import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import ceremony_cli
import capture_test
import baseline_runner_test
import capture
import drift
import loader

REGISTRY = capture_test.REGISTRY
CAPTURED_AT = capture_test.CAPTURED_AT
SOURCE_SHA = capture_test.SOURCE_SHA
HUB = capture_test.HUB
HUB_CLAIM = baseline_runner_test.HUB_CLAIM
HUB_PV = baseline_runner_test.HUB_PV
SECURITY = baseline_runner_test.SECURITY
LEAVES = capture_test.LEAVES
COHORT = capture_test.COHORT
SUCCESSORS = capture_test.SUCCESSORS
INFRA_DEPLOYS = capture_test.INFRA_DEPLOYS
STS_ROWS = capture_test.STS_ROWS

#: The reviewed frozen-records key contract (P1 plan). Pinned exactly so
#: that shrinking ceremony_cli.FROZEN_REQUIRED_KEYS cannot silently drop
#: enforcement of any key (reviewer-B round-1 M-2).
REVIEWED_FROZEN_KEYS = frozenset({
    'registry', 'renderer', 'cohort', 'successor', 'infra_deployments',
    'statefulsets', 'hub_name', 'hub_claim', 'hub_security', 'leaves',
    'proof_types', 'databases', 'migration_jobs',
    'media_abort_active_digest', 'additive_rule', 'contract_streams',
    'contract_consumer_pairs', 'review', 'revision',
})


def frozen_record():
    """Synthetic reviewed frozen record in the CLI's input shape."""
    return {
        'registry': REGISTRY,
        # Fixture mirror: minio runs live in the fixture document, so the
        # union stays == capture_test.ROSTER (26). The real committed
        # record carries the real renderer pin.
        'renderer': 'minio',
        'cohort': list(COHORT),
        'successor': list(SUCCESSORS),
        'infra_deployments': list(INFRA_DEPLOYS),
        'statefulsets': [name for name, _ in STS_ROWS],
        'hub_name': HUB,
        'hub_claim': HUB_CLAIM,
        'hub_security': dict(SECURITY),
        'leaves': list(LEAVES),
        'proof_types': ['ceremony-binding', 'steady-binding',
                        'scaled-binding', 'data-binding'],
        'databases': ['voice-postgres-db'],
        'migration_jobs': [],
        'media_abort_active_digest':
            'e' * 64,
        'additive_rule': 'additive-only',
        'contract_streams': ['voice-events'],
        'contract_consumer_pairs': [['voice-events', 'worker-a']],
        'review': {
            'reviewer': 'Opencode-Stg-Deploy',
            'evidence': 'tt:OPS-STG-SUCCESSOR-ADMISSION-R1-V1',
            'gis_provenance_ref': 'owner-record:d859e8ed8238',
        },
        'revision': 1,
        'supersedes': None,
    }


class _CliTestCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.doc = baseline_runner_test.capture_doc()
        self.frozen = frozen_record()
        self.doc_path = self.root / 'capture_doc.json'
        self.frozen_path = self.root / 'frozen-records.json'
        self.out_dir = self.root / 'out'
        self._write_json(self.doc_path, {'doc': self.doc})
        self._write_json(self.frozen_path, self.frozen)

    def _write_json(self, path, value):
        path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n',
                        encoding='utf-8')

    def _argv(self, phase='ceremony', out=None, extra=()):
        return ['--capture-doc', str(self.doc_path),
                '--frozen-records', str(self.frozen_path),
                '--captured-at', CAPTURED_AT,
                '--source-sha', SOURCE_SHA,
                '--phase', phase,
                '--out-dir', str(out or self.out_dir),
                *extra]

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ceremony_cli.main(argv)
        return code, out.getvalue(), err.getvalue()


class TestHappyPath(_CliTestCase):

    def test_ceremony_run_exit_zero_and_artifacts(self):
        code, out, err = self._run(self._argv())
        self.assertEqual(code, 0, err or out)
        for name in ('candidate_manifest_v1.yaml', 'baseline_record.json',
                     'diff.json', 'terminal_receipt.json',
                     'ceremony_evidence.json', 'summary.txt'):
            self.assertTrue((self.out_dir / name).is_file(), name)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['ok'])
        self.assertEqual(receipt['schema'],
                         baseline_runner_test.baseline_runner
                         .RUNNER_RECEIPT_SCHEMA)
        self.assertEqual(receipt['manifest_revision'], 1)
        self.assertEqual(receipt['provenance']['captured_at'], CAPTURED_AT)
        self.assertEqual(receipt['provenance']['capture_digest'],
                         capture.capture_digest(self.doc))
        self.assertIn('OK', (self.out_dir / 'summary.txt').read_text(
            encoding='utf-8'))

    def test_baseline_record_carries_provenance(self):
        self._run(self._argv())
        record = json.loads(
            (self.out_dir / 'baseline_record.json').read_text(
                encoding='utf-8'))
        self.assertEqual(record['capture_digest'],
                         capture.capture_digest(self.doc))
        self.assertEqual(record['captured_at'], CAPTURED_AT)
        self.assertEqual(record['source_sha'], SOURCE_SHA)
        self.assertEqual(record['phase'], 'ceremony')
        self.assertEqual(record['verifier_version'],
                         capture.CAPTURE_VERIFIER_VERSION)

    def test_diff_lists_added_rows_for_first_run(self):
        self._run(self._argv())
        diff = json.loads((self.out_dir / 'diff.json').read_text(
            encoding='utf-8'))
        rows = diff['deltas'] if isinstance(diff, dict) else diff
        self.assertTrue(rows)
        self.assertTrue(all(row.get('op') == 'added' for row in rows))


class TestHaltVerdict(_CliTestCase):

    def _mutated_doc(self):
        doc = baseline_runner_test.capture_doc()
        for item in doc['deployments']['items']:
            if item['metadata']['name'] == 'voice-gateway':
                item['spec']['replicas'] = 2
                item['status'].update({'replicas': 2, 'updatedReplicas': 2,
                                       'readyReplicas': 2,
                                       'availableReplicas': 2})
                break
        return doc

    def test_halt_verdict_exit_one_not_two(self):
        mutated = self._mutated_doc()
        self._write_json(self.doc_path, {'doc': mutated})
        code, out, err = self._run(self._argv())
        self.assertEqual(code, 1, err or out)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertFalse(receipt['ok'])
        self.assertFalse(receipt['verdicts']['drift']['ok'])
        self.assertIn('HALT', (self.out_dir / 'summary.txt').read_text(
            encoding='utf-8'))

    def test_halt_still_writes_full_evidence(self):
        mutated = self._mutated_doc()
        self._write_json(self.doc_path, {'doc': mutated})
        code, _, _ = self._run(self._argv())
        self.assertEqual(code, 1)
        self.assertTrue((self.out_dir / 'candidate_manifest_v1.yaml'
                         ).is_file())
        self.assertTrue((self.out_dir / 'ceremony_evidence.json').is_file())


class TestToolingErrors(_CliTestCase):

    def test_no_args_exit_two(self):
        code, _, err = self._run([])
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)

    def test_unknown_flag_exit_two(self):
        code, _, err = self._run(self._argv() + ['--bogus'])
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)

    def test_missing_capture_doc_file_exit_two(self):
        argv = self._argv()
        argv[argv.index('--capture-doc') + 1] = str(self.root / 'nope.json')
        code, _, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)
        self.assertIn('cannot read', err)

    def test_malformed_capture_doc_exit_two(self):
        doc = baseline_runner_test.capture_doc()
        del doc['marker']
        self._write_json(self.doc_path, {'doc': doc})
        code, _, err = self._run(self._argv())
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)

    def test_malformed_pvcs_exit_two(self):
        # Reviewer-B M-1/M-5: a non-mapping pvcs (or non-list items)
        # must surface as exit 2 (tooling error) — never an uncaught
        # traceback conflated with the HALT verdict code.
        for shape in ([], {'items': 'not-a-list'}):
            with self.subTest(pvcs=shape):
                doc = baseline_runner_test.capture_doc()
                doc['pvcs'] = shape
                self._write_json(self.doc_path, {'doc': doc})
                code, _, err = self._run(self._argv())
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)

    def test_invalid_phase_exit_two(self):
        code, _, err = self._run(self._argv(phase='bogus'))
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)
        self.assertIn('--phase', err)

    def test_bad_source_sha_exit_two(self):
        argv = self._argv()
        argv[argv.index('--source-sha') + 1] = 'not-a-sha'
        code, _, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertIn('tooling error', err)

    def test_noncanonical_captured_at_exit_two(self):
        argv = self._argv()
        argv[argv.index('--captured-at') + 1] = '2026-12-17T00:00:00z'
        code, _, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertIn('tooling error', err)

    def test_frozen_record_missing_key_exit_two(self):
        frozen = frozen_record()
        del frozen['databases']
        self._write_json(self.frozen_path, frozen)
        code, _, err = self._run(self._argv())
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)
        self.assertIn('missing required keys', err)

    def test_manifest_flag_requires_verify_only(self):
        # Reviewer-B N-2: unpaired flags must not be silently ignored.
        code, _, err = self._run(
            self._argv(extra=['--manifest', str(self.root / 'x.yaml')]))
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)

    def test_verify_only_rejects_regeneration_flags(self):
        self._run(self._argv())  # produce a real candidate manifest
        candidate = self.out_dir / 'candidate_manifest_v1.yaml'
        base = ['--capture-doc', str(self.doc_path),
                '--captured-at', CAPTURED_AT,
                '--phase', 'steady',
                '--out-dir', str(self.root / 'out-pair'),
                '--manifest', str(candidate), '--verify-only']
        for extra in (['--frozen-records', str(self.frozen_path)],
                      ['--source-sha', SOURCE_SHA]):
            with self.subTest(flag=extra[0]):
                code, _, err = self._run(base + extra)
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)

    def test_keyboard_interrupt_exit_two(self):
        # Reviewer-D round-2 D-1: KeyboardInterrupt is a BaseException,
        # NOT caught by `except Exception`; an escape from main() would
        # surface an out-of-contract exit code (POSIX: 130 for
        # KeyboardInterrupt, 1 for other BaseException subclasses — the
        # latter conflates with the HALT verdict) plus a raw traceback.
        # Every such escape must be a clean exit 2 (tooling error),
        # never a verdict.
        class CustomCrash(BaseException):
            pass

        cases = (('KeyboardInterrupt', KeyboardInterrupt),
                 ('CustomCrash', lambda: CustomCrash('boom')))
        for label, factory in cases:
            original = ceremony_cli.assemble_baseline

            def boom(*args, _factory=factory, **kwargs):
                raise _factory()

            ceremony_cli.assemble_baseline = boom
            try:
                code, _, err = self._run(self._argv())
            finally:
                ceremony_cli.assemble_baseline = original
            with self.subTest(exc=label):
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)

    def test_impossible_captured_at_exit_two(self):
        # Reviewer-D round-2 D-2: the canonical-shape regex is not
        # calendar validation, and its unicode-aware \d let non-ASCII
        # digits through (capture.py's frozen policy rejects unicode
        # digits at the shape gate with explicit [0-9] classes). Both
        # classes of bad input must be rejected by the CLI itself, in
        # ceremony mode too (previously only the downstream loader
        # gate caught them, with a different message).
        bogus = ('2026-02-30T00:00:00Z',  # day out of range
                 '2026-13-01T00:00:00Z',  # month out of range
                 '2026-12-17T25:00:00Z',  # hour out of range
                 '\u0662\u0660\u0662\u0666-12-17T00:00:00Z')
        for value in bogus:
            with self.subTest(captured_at=ascii(value)):
                argv = self._argv()
                argv[argv.index('--captured-at') + 1] = value
                code, _, err = self._run(argv)
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)
                self.assertIn('--captured-at', err)

    def test_verify_only_impossible_captured_at_exit_two(self):
        # Reviewer-D round-2 D-2 (the actual gap): verify-only mode has
        # no downstream loader gate on the CLI-supplied --captured-at —
        # impossible timestamps used to land in receipt provenance with
        # exit 0 (the OK-verdict code).
        self._run(self._argv())  # produce a real candidate manifest
        candidate = self.out_dir / 'candidate_manifest_v1.yaml'
        bogus = ('2026-02-30T00:00:00Z',
                 '2026-13-01T00:00:00Z',
                 '\u0662\u0660\u0662\u0666-12-17T00:00:00Z')
        for value in bogus:
            with self.subTest(captured_at=ascii(value)):
                argv = ['--capture-doc', str(self.doc_path),
                        '--captured-at', value,
                        '--phase', 'steady',
                        '--out-dir', str(self.root / 'out-bogus-ts'),
                        '--manifest', str(candidate), '--verify-only']
                code, _, err = self._run(argv)
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)
                self.assertIn('--captured-at', err)

    def test_empty_path_flags_exit_two(self):
        # Reviewer-D round-2 D-4: an explicitly supplied empty path is
        # a tooling error, never a silent "not supplied" — an unset
        # shell variable must not silently degrade the owner's
        # invocation (--evidence-files '' used to exit 0 with
        # provided:false; the required path flags used to fail with a
        # raw OS-specific message instead of CLI validation).
        for flag in ('--evidence-files', '--active-contract',
                     '--capture-doc', '--frozen-records', '--out-dir'):
            with self.subTest(flag=flag):
                argv = self._argv(extra=[flag, ''])
                code, _, err = self._run(argv)
                self.assertEqual(code, 2)
                self.assertNotIn('Traceback', err)
                self.assertIn('tooling error', err)
                self.assertIn('empty value not allowed', err)

    def test_exit_codes_never_conflated(self):
        # 0 = OK verdict, 1 = HALT verdict, 2 = tooling error.
        ok_code, _, _ = self._run(self._argv())
        mutated = self._mutated_doc_for_distinct()
        self._write_json(self.doc_path, {'doc': mutated})
        halt_code, _, _ = self._run(self._argv())
        self._write_json(self.doc_path, {'doc': baseline_runner_test
                                         .capture_doc()})
        bad = self._argv()
        bad[bad.index('--phase') + 1] = 'bogus'
        tool_code, _, _ = self._run(bad)
        self.assertEqual((ok_code, halt_code, tool_code), (0, 1, 2))

    def _mutated_doc_for_distinct(self):
        doc = baseline_runner_test.capture_doc()
        for item in doc['deployments']['items']:
            if item['metadata']['name'] == 'voice-gateway':
                item['spec']['replicas'] = 2
                item['status'].update({'replicas': 2, 'updatedReplicas': 2,
                                       'readyReplicas': 2,
                                       'availableReplicas': 2})
                break
        return doc


class TestPhaseAndEvidence(_CliTestCase):

    def test_phase_carried_in_ceremony_evidence(self):
        self._run(self._argv(phase='steady'))
        evidence = json.loads(
            (self.out_dir / 'ceremony_evidence.json').read_text(
                encoding='utf-8'))
        self.assertEqual(evidence['phase'], 'steady')
        self.assertEqual(evidence['receipt_schema'],
                         baseline_runner_test.baseline_runner
                         .RUNNER_RECEIPT_SCHEMA)

    def test_ceremony_phase_evidence_field(self):
        self._run(self._argv(phase='ceremony'))
        evidence = json.loads(
            (self.out_dir / 'ceremony_evidence.json').read_text(
                encoding='utf-8'))
        self.assertEqual(evidence['phase'], 'ceremony')

    def test_unsupplied_contract_evidence_slots_provided_false(self):
        self._run(self._argv())
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertFalse(
            receipt['verdicts']['contract']['provided'])
        self.assertFalse(
            receipt['verdicts']['evidence']['provided'])

    def test_supplied_contract_digest_match_slot_ok(self):
        contract = {'streams': {'voice-events': {}},
                    'note': 'test active contract'}
        digest = baseline_runner_test.canonical(contract)
        self.frozen['media_abort_active_digest'] = digest
        self._write_json(self.frozen_path, self.frozen)
        contract_path = self.root / 'active-contract.json'
        self._write_json(contract_path, contract)
        code, _, err = self._run(
            self._argv(extra=['--active-contract', str(contract_path)]))
        self.assertEqual(code, 0, err)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['verdicts']['contract']['provided'])
        self.assertTrue(receipt['verdicts']['contract']['ok'])
        self.assertTrue(receipt['ok'])

    def test_supplied_contract_digest_mismatch_halt(self):
        contract_path = self.root / 'active-contract.json'
        self._write_json(contract_path, {'streams': {}})
        code, _, err = self._run(
            self._argv(extra=['--active-contract', str(contract_path)]))
        self.assertEqual(code, 1, err)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['verdicts']['contract']['provided'])
        self.assertFalse(receipt['verdicts']['contract']['ok'])
        self.assertFalse(receipt['ok'])

    def test_supplied_empty_evidence_files_slot_ok(self):
        # Reviewer-B M-6: the evidence-files provided path. An empty
        # mapping trivially satisfies the recorded retained_files gap
        # ({}) -> provided:true, ok:true, exit 0.
        evidence_path = self.root / 'evidence-files.json'
        self._write_json(evidence_path, {})
        code, _, err = self._run(
            self._argv(extra=['--evidence-files', str(evidence_path)]))
        self.assertEqual(code, 0, err)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['verdicts']['evidence']['provided'])
        self.assertTrue(receipt['verdicts']['evidence']['ok'])
        self.assertTrue(receipt['ok'])

    def test_nonmapping_evidence_files_exit_two(self):
        # Reviewer-B M-6: a non-mapping evidence-files document is a
        # tooling error (RunnerError), exit 2 - not a verdict.
        evidence_path = self.root / 'evidence-files.json'
        evidence_path.write_text('[1, 2]', encoding='utf-8')
        code, _, err = self._run(
            self._argv(extra=['--evidence-files', str(evidence_path)]))
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)
        self.assertIn('tooling error', err)

    def test_lifecycle_override_makes_phase_decisive(self):
        # Reviewer-B M-4: the SAME document must yield opposite verdicts
        # across phases when the frozen record overrides one workload's
        # lifecycle (kills a hardcoded-phase mutant). voice-gateway is
        # cohort (default 0/0); the override sets ceremony=1/steady=0
        # and the doc carries gateway at replicas=1 with consistent
        # status -> ceremony OK (exit 0), steady HALT (exit 1).
        self.frozen['lifecycle_overrides'] = {
            'voice-gateway': {'ceremony_replicas': 1,
                              'steady_replicas': 0}}
        self._write_json(self.frozen_path, self.frozen)
        doc = baseline_runner_test.capture_doc()
        for item in doc['deployments']['items']:
            if item['metadata']['name'] == 'voice-gateway':
                item['spec']['replicas'] = 1
                item['status'].update({'replicas': 1,
                                       'updatedReplicas': 1,
                                       'readyReplicas': 1,
                                       'availableReplicas': 1})
                break
        self._write_json(self.doc_path, {'doc': doc})

        code_ceremony, _, err_c = self._run(self._argv(phase='ceremony'))
        self.assertEqual(code_ceremony, 0, err_c)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['ok'])

        code_steady, _, err_s = self._run(self._argv(phase='steady'))
        self.assertEqual(code_steady, 1, err_s)
        receipt = json.loads(
            (self.out_dir / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertFalse(receipt['ok'])
        self.assertFalse(receipt['verdicts']['drift']['ok'])


class TestAssembleBaseline(unittest.TestCase):

    def test_derives_fixture_values(self):
        doc = baseline_runner_test.capture_doc()
        assembled = ceremony_cli.assemble_baseline(doc, frozen_record())
        self.assertEqual(assembled['cohort'], list(COHORT))
        self.assertEqual(assembled['successor'], list(SUCCESSORS))
        self.assertEqual(assembled['infra'],
                         sorted(list(INFRA_DEPLOYS)
                                + [name for name, _ in STS_ROWS]))
        self.assertEqual(assembled['hub']['name'], HUB)
        self.assertEqual(assembled['hub']['claim'], HUB_CLAIM)
        self.assertEqual(assembled['hub']['pv'], HUB_PV)
        self.assertEqual(assembled['hub']['security'], dict(SECURITY))
        self.assertEqual(assembled['image_roster'],
                         list(capture_test.ROSTER))
        self.assertEqual(assembled['expected_image_roster_size'],
                         len(capture_test.ROSTER))
        self.assertEqual(assembled['actor_roster'],
                         ['gateway', *LEAVES])
        self.assertEqual(assembled['leaf_roster'], list(LEAVES))
        self.assertEqual(set(assembled['proof_requirements']),
                         {'gateway', *LEAVES})
        self.assertEqual(
            assembled['proof_requirements']['gateway'],
            frozen_record()['proof_types'])
        self.assertEqual(assembled['migration']['databases'],
                         ['voice-postgres-db'])
        self.assertEqual(assembled['migration']['jobs'], [])
        self.assertEqual(
            assembled['consumer_contract']['streams_subjects_durables'],
            {'voice-events': {'worker-a': {}}})
        self.assertEqual(assembled['evidence_policy'],
                         {'retained_files': {}})
        self.assertEqual(assembled['revision'], 1)
        self.assertIsNone(assembled['supersedes'])

    def test_purity_inputs_not_mutated(self):
        doc = baseline_runner_test.capture_doc()
        frozen = frozen_record()
        doc_before = copy.deepcopy(doc)
        frozen_before = copy.deepcopy(frozen)
        ceremony_cli.assemble_baseline(doc, frozen)
        self.assertEqual(doc, doc_before)
        self.assertEqual(frozen, frozen_before)

    def test_missing_leaf_deployment_raises(self):
        doc = baseline_runner_test.capture_doc()
        doc['deployments']['items'] = [
            item for item in doc['deployments']['items']
            if item['metadata']['name'] != 'voice-analytics']
        with self.assertRaises(ceremony_cli.AssemblyError):
            ceremony_cli.assemble_baseline(doc, frozen_record())

    def test_missing_hub_claim_pvc_raises(self):
        doc = baseline_runner_test.capture_doc()
        doc['pvcs']['items'] = [
            item for item in doc['pvcs']['items']
            if item['metadata']['name'] != HUB_CLAIM]
        with self.assertRaises(ceremony_cli.AssemblyError):
            ceremony_cli.assemble_baseline(doc, frozen_record())

    def test_frozen_required_keys_enforced(self):
        # Pin the reviewed contract exactly, then enforce EVERY key: a
        # missing required key must raise AssemblyError (exit 2), never
        # an uncaught KeyError conflated with a verdict (reviewer-B M-2).
        self.assertEqual(ceremony_cli.FROZEN_REQUIRED_KEYS,
                         REVIEWED_FROZEN_KEYS)
        for key in sorted(REVIEWED_FROZEN_KEYS):
            frozen = frozen_record()
            del frozen[key]
            with self.assertRaises(ceremony_cli.AssemblyError):
                ceremony_cli.assemble_baseline(
                    baseline_runner_test.capture_doc(), frozen)

    def test_lifecycle_overrides_passthrough(self):
        # Optional frozen key passthrough (reviewer-B M-4 support):
        # present -> carried as a defensive copy; absent -> the key is
        # never invented. Shape validation is capture's job.
        doc = baseline_runner_test.capture_doc()
        frozen = frozen_record()
        self.assertNotIn('lifecycle_overrides',
                         ceremony_cli.assemble_baseline(doc, frozen))
        frozen['lifecycle_overrides'] = {
            'voice-gateway': {'ceremony_replicas': 1,
                              'steady_replicas': 0}}
        assembled = ceremony_cli.assemble_baseline(doc, frozen)
        self.assertEqual(assembled['lifecycle_overrides'],
                         frozen['lifecycle_overrides'])
        assembled['lifecycle_overrides']['voice-gateway'][
            'ceremony_replicas'] = 9
        self.assertEqual(
            frozen['lifecycle_overrides']['voice-gateway'][
                'ceremony_replicas'], 1)

    def test_assembled_baseline_passes_full_capture(self):
        doc = baseline_runner_test.capture_doc()
        assembled = ceremony_cli.assemble_baseline(doc, frozen_record())
        result = capture.capture(doc, assembled, CAPTURED_AT, SOURCE_SHA)
        self.assertIsInstance(result['manifest'], dict)
        report = drift.verify(result['manifest'], result['snapshot'],
                              'ceremony')
        self.assertTrue(report['ok'], report['findings'])


class TestDeterminismAndRoundTrip(_CliTestCase):

    def test_same_inputs_byte_identical_artifacts(self):
        out_a = self.root / 'out-a'
        out_b = self.root / 'out-b'
        self._run(self._argv(out=out_a))
        # Reviewer-B M-3: a real second must elapse between the runs so
        # a wall-clock (second-granularity) timestamp mutant cannot make
        # two consecutive same-process runs compare equal.
        time.sleep(1.05)
        self._run(self._argv(out=out_b))
        for name in ('candidate_manifest_v1.yaml', 'baseline_record.json',
                     'diff.json', 'terminal_receipt.json',
                     'ceremony_evidence.json', 'summary.txt'):
            self.assertEqual((out_a / name).read_bytes(),
                             (out_b / name).read_bytes(), name)

    def test_inputs_not_mutated_by_cli(self):
        doc_before = copy.deepcopy(self.doc)
        frozen_before = copy.deepcopy(self.frozen)
        self._run(self._argv())
        self.assertEqual(self.doc, doc_before)
        self.assertEqual(self.frozen, frozen_before)
        on_disk_doc = json.loads(self.doc_path.read_text(encoding='utf-8'))
        self.assertEqual(on_disk_doc, {'doc': doc_before})

    def test_candidate_yaml_roundtrips_via_loader(self):
        self._run(self._argv())
        result = capture.capture(self.doc,
                                 ceremony_cli.assemble_baseline(
                                     self.doc, self.frozen),
                                 CAPTURED_AT, SOURCE_SHA)
        reloaded = loader.load_manifest(
            self.out_dir / 'candidate_manifest_v1.yaml')
        self.assertEqual(reloaded, result['manifest'])

    def test_wrapped_and_bare_doc_same_digest(self):
        bare_path = self.root / 'bare_doc.json'
        self._write_json(bare_path, self.doc)
        out_bare = self.root / 'out-bare'
        argv_bare = self._argv(out=out_bare)
        argv_bare[argv_bare.index('--capture-doc') + 1] = str(bare_path)
        code_a, _, err_a = self._run(self._argv())
        code_b, _, err_b = self._run(argv_bare)
        self.assertEqual((code_a, code_b), (0, 0), err_a or err_b)
        record_a = json.loads((self.out_dir / 'baseline_record.json')
                              .read_text(encoding='utf-8'))
        record_b = json.loads((out_bare / 'baseline_record.json')
                              .read_text(encoding='utf-8'))
        self.assertEqual(record_a['capture_digest'],
                         record_b['capture_digest'])


class TestCommittedFrozenRecords(unittest.TestCase):
    """Shape validation of the committed reviewed frozen-records file.

    Structural checks only — counts are manifest/invariant territory
    (invariants_test.py), not literals in this test body. The real
    assembly regression pin (M7b capture document) is a manual
    verification recorded in the PR (P1 plan Q2).
    """

    def _record(self):
        path = Path(__file__).resolve().parent / 'frozen-records.json'
        self.assertTrue(path.is_file(),
                        'frozen-records.json must be committed')
        return json.loads(path.read_text(encoding='utf-8'))

    def test_required_keys_present(self):
        record = self._record()
        for key in sorted(ceremony_cli.FROZEN_REQUIRED_KEYS):
            self.assertIn(key, record)

    def test_name_lists_are_string_lists(self):
        record = self._record()
        for key in ('cohort', 'successor', 'infra_deployments',
                    'statefulsets', 'leaves', 'proof_types', 'databases',
                    'contract_streams'):
            value = record[key]
            self.assertIsInstance(value, list, key)
            self.assertTrue(value, key)
            self.assertTrue(all(isinstance(x, str) and x for x in value),
                            key)

    def test_migration_jobs_is_a_list(self):
        record = self._record()
        self.assertIsInstance(record['migration_jobs'], list)

    def test_scalar_pins(self):
        record = self._record()
        for key in ('registry', 'renderer', 'hub_name', 'hub_claim',
                    'additive_rule'):
            self.assertIsInstance(record[key], str, key)
            self.assertTrue(record[key], key)
        digest = record['media_abort_active_digest']
        self.assertRegex(digest, r'^[0-9a-f]{64}$')
        revision = record['revision']
        self.assertIsInstance(revision, int)
        self.assertNotIsInstance(revision, bool)
        self.assertGreaterEqual(revision, 1)
        self.assertIn(record['supersedes'], (None, int))

    def test_hub_security_fields(self):
        security = self._record()['hub_security']
        self.assertIsInstance(security, dict)
        for field in ('fsGroup', 'fsGroupChangePolicy', 'runAsUser',
                      'runAsGroup', 'runAsNonRoot'):
            self.assertIn(field, security)

    def test_review_block(self):
        review = self._record()['review']
        self.assertIsInstance(review, dict)
        for key in ('reviewer', 'evidence', 'gis_provenance_ref'):
            self.assertIn(key, review)
            self.assertTrue(review[key], key)

    def test_consumer_pairs_consistent_with_streams(self):
        record = self._record()
        streams = set(record['contract_streams'])
        pairs = record['contract_consumer_pairs']
        self.assertIsInstance(pairs, list)
        self.assertTrue(pairs)
        for pair in pairs:
            self.assertIsInstance(pair, list)
            self.assertEqual(len(pair), 2)
            self.assertTrue(all(isinstance(x, str) and x for x in pair))
            self.assertIn(pair[0], streams)


class TestVerifyOnly(_CliTestCase):

    def test_verify_only_skips_regeneration_and_verifies(self):
        self._run(self._argv())
        candidate = self.out_dir / 'candidate_manifest_v1.yaml'
        self.assertTrue(candidate.is_file())
        verify_out = self.root / 'out-verify'
        argv = ['--capture-doc', str(self.doc_path),
                '--captured-at', CAPTURED_AT,
                '--phase', 'steady',
                '--out-dir', str(verify_out),
                '--manifest', str(candidate),
                '--verify-only']
        code, _, err = self._run(argv)
        self.assertEqual(code, 0, err)
        self.assertFalse((verify_out / 'candidate_manifest_v1.yaml'
                          ).exists())
        self.assertFalse((verify_out / 'baseline_record.json').exists())
        self.assertFalse((verify_out / 'diff.json').exists())
        self.assertTrue((verify_out / 'terminal_receipt.json').is_file())
        self.assertTrue((verify_out / 'ceremony_evidence.json').is_file())
        receipt = json.loads(
            (verify_out / 'terminal_receipt.json').read_text(
                encoding='utf-8'))
        self.assertTrue(receipt['ok'])
        evidence = json.loads(
            (verify_out / 'ceremony_evidence.json').read_text(
                encoding='utf-8'))
        self.assertEqual(evidence['phase'], 'steady')

    def test_verify_only_requires_manifest(self):
        argv = ['--capture-doc', str(self.doc_path),
                '--captured-at', CAPTURED_AT,
                '--phase', 'steady',
                '--out-dir', str(self.root / 'out-x'),
                '--verify-only']
        code, _, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)

    def test_verify_only_missing_manifest_file_exit_two(self):
        argv = ['--capture-doc', str(self.doc_path),
                '--captured-at', CAPTURED_AT,
                '--phase', 'steady',
                '--out-dir', str(self.root / 'out-y'),
                '--manifest', str(self.root / 'nope.yaml'),
                '--verify-only']
        code, _, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)


if __name__ == '__main__':
    unittest.main()
