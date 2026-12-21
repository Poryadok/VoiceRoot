"""Frozen-marker gate amendment for the M11 baseline-manifest route.

The runbook (``EXECPLAN_stg_baseline_m11_ceremony_20261218.md`` §4) anchors
the frozen media-abort marker (uid ``cbafb90c-6974-4642-86d6-09b2eef1c843``,
rv 4817027, phase ``rollout-capturing``, knownRolloutOperation
``0e2be62a3326``) as the expected pre-ceremony state: the October media-abort
HALT left the generation marker captured, and the re-baseline ceremony must
not mutate it — the candidate manifest owns exactly this frozen shape.

The coarse live-operation marker gate in ``_upgrade_idle_transition`` must,
for the ``idle-baseline-manifest-v1`` route ONLY and for exactly that frozen
marker shape, defer to the precise retirement-closure gate: every operation
directory must still verify terminal idle state (``idle_state`` /
``verify_terminal``), and a missing closure must still block. Every other
marker shape (any field drift, any other operation, any extra key), every
other route, and the normal active-marker path keep the existing behaviour.

Harness pattern: ``installed_cohort_upgrade_test.py`` (temp guard.ROOT,
patched lock/binding/checkpoints/retirement/Kube). The "proceeds" cases stop
at the closure gate with a sentinel so no later stage (recovery keys, code
swap) needs faking. Run as root on Linux (canonical docker); the euid gate at
installer.py:418 is part of the behaviour under test.
"""
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import installer
import operator_retirement

# Reviewed anchor literals (independent of the installer constants so a
# constant edit is caught), per runbook §4 + the Phase 0 read-only record.
FROZEN_MARKER_UID = 'cbafb90c-6974-4642-86d6-09b2eef1c843'
FROZEN_MARKER_DATA = {'dataPVC': 'voice-nats-jsdata-d20261014a83c5bdb',
                      'generation': 'r20260930a4',
                      'knownRolloutOperation': '0e2be62a3326',
                      'phase': 'rollout-capturing',
                      'previousGeneration': 'r20260930a3'}
ROUTE_VERSION = 'idle-baseline-manifest-v1'


def frozen_marker():
    return {'metadata': {'uid': FROZEN_MARKER_UID,
                         'resourceVersion': '4817027'},
            'data': dict(FROZEN_MARKER_DATA)}


class ClosureReached(Exception):
    """Sentinel: the marker gate passed and the closure gate is running."""


class FrozenMarkerGateTests(unittest.TestCase):

    def transition(self, marker, version=ROUTE_VERSION, state=None,
                   idle_side_effect=None, verify_side_effect=None):
        """Run the shared idle transition over a synthetic guard.ROOT.

        ``state`` is the checkpoint state of the single operation directory;
        the retirement hooks are patched so only the marker gate and the
        closure-gate dispatch are exercised.
        """
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            installed = root / 'installed'
            installed.mkdir(mode=0o750)
            installed.chmod(0o750)
            for name, mode in (('inbox', 0o1730), ('processing', 0o700),
                               ('journal', 0o700), ('responses', 0o750),
                               ('recovery', 0o700)):
                # Explicit chmod: mkdir(mode=...) is umask-masked on Linux
                # (sibling pattern installed_cohort_upgrade_test.py:76-78).
                path = installed / name
                path.mkdir(mode=mode)
                path.chmod(mode)
            base = root / 'rollout-0e2be62a3326'
            base.mkdir()
            (base / 'checkpoint.json').write_text(json.dumps(state or {}))
            verify = patch.object(operator_retirement, 'verify_terminal',
                                  side_effect=verify_side_effect)
            with patch.object(installer.guard, 'ROOT', root), \
                 patch.object(installer, 'operation_lock',
                              contextlib.nullcontext), \
                 patch.object(installer.root_cli, 'code_binding',
                              return_value={}), \
                 patch.object(installer.root_cli, 'rollout_directory_kind',
                              return_value='operation'), \
                 patch.object(installer, 'checkpoint_json',
                              return_value=state or {}), \
                 patch.object(operator_retirement, 'idle_state',
                              side_effect=idle_side_effect), \
                 verify as verify_mock, \
                 patch.object(operator_retirement, 'private_bytes',
                              return_value=b'fixture'), \
                 patch.object(installer, 'Kube') as kube, \
                 patch.object(installer, '_upgrade_code') as replace:
                kube.return_value.get.return_value = marker
                try:
                    installer._upgrade_idle_transition(
                        root / 'new', installer.INSTALLED_COHORT_BINDING,
                        version, 'installed-78f5532c-baseline-manifest',
                        'unused')
                finally:
                    self.assertEqual((installed / 'inbox').stat().st_mode
                                     & 0o7777, 0o1730,
                                     'inbox mode must be restored')
                return verify_mock, replace

    def test_frozen_baseline_marker_defers_to_closure_gate(self):
        # The route under the exact frozen marker must reach the closure
        # gate (sentinel), not the coarse live-operation refusal. The
        # sentinel fires inside verify_terminal, which precedes the code
        # swap, so a raised sentinel also proves _upgrade_code is unreached.
        state = {'operator_retirement': {'receipt_sha256': 'a' * 64}}
        reached = []

        def sentinel(*args):
            reached.append(args)
            raise ClosureReached('closure')

        with self.assertRaises(ClosureReached):
            self.transition(frozen_marker(), state=state,
                            verify_side_effect=sentinel)
        self.assertEqual(len(reached), 1,
                         'the closure gate must run exactly once')

    def test_frozen_marker_with_other_operation_blocks(self):
        marker = frozen_marker()
        marker['data']['knownRolloutOperation'] = 'a' * 12
        with self.assertRaisesRegex(
                installer.Blocked, 'bridge_upgrade_live_operation_present'):
            self.transition(marker)

    def test_frozen_marker_field_drift_blocks(self):
        for field in FROZEN_MARKER_DATA:
            with self.subTest(field=field):
                marker = frozen_marker()
                marker['data'][field] = 'drifted'
                with self.assertRaisesRegex(
                        installer.Blocked,
                        'bridge_upgrade_live_operation_present'):
                    self.transition(marker)
        for field in ('uid',):
            with self.subTest(field=field):
                marker = frozen_marker()
                marker['metadata'][field] = 'd' * 36
                with self.assertRaisesRegex(
                        installer.Blocked,
                        'bridge_upgrade_live_operation_present'):
                    self.transition(marker)

    def test_frozen_marker_extra_key_blocks(self):
        marker = frozen_marker()
        marker['data']['knownBaselineOperation'] = 'b' * 12
        with self.assertRaisesRegex(
                installer.Blocked, 'bridge_upgrade_live_operation_present'):
            self.transition(marker)

    def test_other_routes_keep_the_coarse_gate(self):
        for version in ('idle-installed-cohort-v1', 'idle-media-v1',
                        'idle-full23-installed-cohort-v1', 'idle'):
            with self.subTest(version=version):
                with self.assertRaisesRegex(
                        installer.Blocked,
                        'bridge_upgrade_live_operation_present'):
                    self.transition(frozen_marker(), version=version)

    def test_active_marker_path_unchanged(self):
        # The normal active-marker path must still reach the closure gate.
        marker = {'metadata': {'uid': FROZEN_MARKER_UID,
                               'resourceVersion': '99'},
                  'data': {'phase': 'active'}}
        with self.assertRaises(ClosureReached):
            self.transition(marker,
                            state={'operator_retirement': {}},
                            verify_side_effect=ClosureReached('closure'))

    def test_frozen_marker_without_closure_operation_blocks(self):
        # The exemption must not bypass the closure requirement: no
        # retirement-marked operation -> bridge_upgrade_retirement_required.
        with self.assertRaisesRegex(
                installer.Blocked, 'bridge_upgrade_retirement_required'):
            self.transition(frozen_marker(), state={})

    def test_frozen_marker_non_terminal_operation_blocks(self):
        # A non-terminal operation must still block through idle_state.
        with self.assertRaisesRegex(installer.Blocked,
                                    'operation_not_terminal'):
            self.transition(frozen_marker(),
                            state={'status': 'CAPTURING'},
                            idle_side_effect=installer.Blocked(
                                'bridge_operation_not_terminal'))


class FrozenMarkerAnchorTests(unittest.TestCase):
    """The pinned anchor must match the runbook and the retirement module."""

    def test_pinned_anchor_literals(self):
        self.assertEqual(installer.BASELINE_MANIFEST_FROZEN_MARKER_UID,
                         FROZEN_MARKER_UID)
        self.assertEqual(installer.BASELINE_MANIFEST_FROZEN_MARKER_DATA,
                         FROZEN_MARKER_DATA)

    def test_anchor_operation_is_the_retirement_media_abort(self):
        self.assertEqual(
            installer.BASELINE_MANIFEST_FROZEN_MARKER_DATA[
                'knownRolloutOperation'],
            operator_retirement.MEDIA_ABORT_OPERATION)


if __name__ == '__main__':
    unittest.main()
