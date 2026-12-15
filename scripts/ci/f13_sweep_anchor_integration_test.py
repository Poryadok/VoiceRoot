"""M2 Scope A integration tests for the F13 sweep-anchor qualification (A6-A7).

Drives the real ``qualify``/``main`` entry points against the synthetic
foundation + record-commit fixture from ``f13_sweep_anchor_test`` (same history
shape the M3 ceremony will publish: foundation -> record commit with the record
JSON at ``docs/testing/f13-sweep-anchor-v1.json`` and evidence under
``docs/testing/f13-sweep-anchor-v1/``). Asserts the frozen binding shape
(SCHEMA.md "Qualification result"), the sweep-vs-predecessor type distinction,
and the fail-closed rejection surface.
"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import f13_current_source as current
import f13_sweep_anchor as sweep
from f13_sweep_anchor_test import SweepFixture, pin_fixture

# The bridge type and every predecessor record type (M2 A7 distinction).
FOREIGN_TYPES = ('PRESERVED-UNIT-BASE-BRIDGE-v1', 'NATIVE-P3-SOURCE-v1',
                 'NATIVE-P3-SOURCE-v2', 'NATIVE-P3-SOURCE-v3', 'NATIVE-P3-SOURCE-v5',
                 'NATIVE-P3-SOURCE-v6', 'F13-CURRENT-SOURCE-SUCCESSOR-v1',
                 'F13-PRODUCTION-SOURCE-v1', 'F13-PRODUCTION-SOURCE-v4')


class _Fixture:
    """Shared synthetic foundation + record-commit fixture wiring (not a test
    case itself, so unittest does not collect it)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.fx = SweepFixture(self.repo)
        pin_fixture(self, self.fx)

    def qualify(self, **kwargs):
        args = dict(event='schedule', ref=sweep.MASTER_REF, event_sha=self.fx.head)
        args.update(kwargs)
        return sweep.qualify(self.repo, args['event'], args['ref'], args['event_sha'])


class SweepIntegrationTest(_Fixture, unittest.TestCase):
    # -- A6/A7: frozen binding shape and type distinction ----------------------

    def test_schedule_binding_shape(self):
        binding = self.qualify(event='schedule')
        self.assertEqual(set(binding), {'type', 'record', 'record_sha256', 'foundation',
                                        'foundation_tree', 'event', 'false_flags'})
        self.assertEqual(binding['type'], sweep.VERSION)
        self.assertEqual(binding['type'], 'F13-SWEEP-ANCHOR-v1')
        self.assertNotIn(binding['type'], FOREIGN_TYPES)
        self.assertEqual(binding['record'], self.fx.record_commit)
        self.assertEqual(binding['record_sha256'], self.fx.record_sha256)
        self.assertEqual(binding['foundation'], self.fx.foundation)
        self.assertEqual(binding['foundation_tree'], self.fx.foundation_tree)
        self.assertEqual(binding['event'],
                         dict(name='schedule', ref=sweep.MASTER_REF, sha=self.fx.head))
        self.assertEqual(binding['false_flags'], {flag: False for flag in current.FALSE_FLAGS})

    def test_dispatch_binding_same_type_distinct_from_bridge(self):
        binding = self.qualify(event='workflow_dispatch')
        self.assertEqual(binding['type'], 'F13-SWEEP-ANCHOR-v1')
        self.assertNotEqual(binding['type'], 'PRESERVED-UNIT-BASE-BRIDGE-v1')
        self.assertEqual(binding['event']['name'], 'workflow_dispatch')

    def test_applicable_routes_only_pinned_record_ancestry(self):
        self.assertTrue(sweep.applicable(self.repo))
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', None), \
                mock.patch.object(sweep, 'SWEEP_RECORD_SHA256', None):
            self.assertFalse(sweep.applicable(self.repo))  # pre-M3 pins: never applicable
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', 'f' * 40):
            self.assertFalse(sweep.applicable(self.repo))  # absent record commit
        # The record commit is not an ancestor of its own parent (the foundation).
        self.assertFalse(sweep.applicable(self.repo, revision=self.fx.foundation))

    # -- fail-closed rejection surface ------------------------------------------

    def test_dispatch_on_non_master_ref_rejected(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(event='workflow_dispatch', ref='refs/heads/dev')

    def test_push_and_pull_request_events_rejected(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(event='push')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(event='pull_request', ref='refs/pull/1/merge')

    def test_wrong_event_sha_rejected(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_actual_head'):
            self.qualify(event_sha='0' * 40)

    def test_shallow_repository_rejected(self):
        clone_dir = tempfile.TemporaryDirectory()
        self.addCleanup(clone_dir.cleanup)
        clone = Path(clone_dir.name) / 'clone'
        result = subprocess.run(['git', 'clone', '--depth', '1', self.repo.resolve().as_uri(),
                                 str(clone)], capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        head = subprocess.check_output(['git', '-C', str(clone), 'rev-parse',
                                        'HEAD']).decode().strip()
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_shallow'):
            sweep.qualify(clone, 'schedule', sweep.MASTER_REF, head)

    def test_guarded_drift_without_catalog_admission_rejected(self):
        self.fx._write(self.fx.GUARDED[0], 'package voice\n// unreviewed drift\n')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'unreviewed guarded drift')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_drift'):
            self.qualify(event_sha=self.fx._head())

    def test_protected_drift_rejected(self):
        self.fx._write(self.fx.PROTECTED[0], b'{"fixture": "tampered"}\n')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'protected drift')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_protected_drift'):
            self.qualify(event_sha=self.fx._head())

    def test_not_pinned_until_m3(self):
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', None), \
                mock.patch.object(sweep, 'SWEEP_RECORD_SHA256', None):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_not_pinned'):
                self.qualify()


class SweepCliIntegrationTest(_Fixture, unittest.TestCase):
    """main(): repo-root gate, binding JSON at --output, rejection on stderr."""

    def _output(self):
        # Dedicated temp dir: the repo IS the per-test temp dir, so writing the
        # binding next to it (self.repo.parent) would leak into the system temp
        # and make the tests order/run dependent.
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        return Path(out.name) / 'binding.json'

    def _argv(self, repo, output):
        return ['f13_sweep_anchor.py', '--repo', str(repo), '--event', 'schedule',
                '--ref', sweep.MASTER_REF, '--event-sha', self.fx.head,
                '--output', str(output)]

    def test_cli_writes_binding_json_on_success(self):
        output = self._output()
        err = io.StringIO()
        with mock.patch.object(sweep, 'ROOT', self.repo), \
                mock.patch.object(sys, 'stderr', err), \
                mock.patch.object(sys, 'argv', self._argv(self.repo, output)):
            self.assertEqual(sweep.main(), 0)
        binding = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(binding['type'], 'F13-SWEEP-ANCHOR-v1')
        self.assertEqual(binding['record'], self.fx.record_commit)
        self.assertEqual(binding['false_flags'], {flag: False for flag in current.FALSE_FLAGS})
        self.assertEqual(err.getvalue(), '')

    def test_cli_rejects_foreign_repo_root(self):
        output = self._output()
        err = io.StringIO()
        foreign = self.repo.parent / 'foreign-repo'
        with mock.patch.object(sweep, 'ROOT', foreign), \
                mock.patch.object(sys, 'stderr', err), \
                mock.patch.object(sys, 'argv', self._argv(self.repo, output)):
            self.assertEqual(sweep.main(), 1)
        self.assertEqual(err.getvalue(),
                         'F13 sweep-anchor rejected: sweep_actual_root\n')
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
