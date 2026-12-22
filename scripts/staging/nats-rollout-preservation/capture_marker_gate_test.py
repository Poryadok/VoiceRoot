"""R1 D-3 capture-marker gate amendment for the M11 baseline-manifest route.

The runbook (``EXECPLAN_stg_baseline_m11_ceremony_20261218.md`` §4) anchors the
frozen media-abort marker (uid ``cbafb90c-6974-4642-86d6-09b2eef1c843``, rv
4817027, phase ``rollout-capturing``, knownRolloutOperation ``0e2be62a3326``) as
the expected pre-ceremony state. ``RolloutStage.capture`` (the Stage-B capture
entry) currently refuses ANY non-active marker or one carrying ``known*Operation``
keys via the coarse ``rollout_active_marker_required`` gate. The M11 baseline-
manifest ceremony must capture against that exact frozen marker shape without
mutating it — the analogue of the merged Path A installer amendment
(``installer._upgrade_idle_transition`` / ``baseline_marker_gate_test.py``).

Amend the coarse capture gate so that, for the ``idle-baseline-manifest-v1``
route ONLY and for exactly that frozen marker shape, the coarse refusal defers:
the marker gate passes and capture proceeds to its downstream identity/storage
checks (which still fail-closed on any real drift). Every other marker shape
(any field drift, any extra key, other operation, other uid), every other route,
and the normal active-marker path keep the existing behaviour.

The anchor is pinned as module constants (the custody point) mirroring the Path A
installer constants; the anchor test pins consistency with
``operator_retirement.MEDIA_ABORT_OPERATION`` and the installer's Path A anchor.

Harness pattern: ``baseline_marker_gate_test.py`` (independent anchor literals so
a constant edit is caught) + the ``actor_root_test.py`` capture fixture. The
"proceeds" cases stop at the downstream preflight with a sentinel so no later
capture stage needs faking.
"""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import runtime_stage
import operator_retirement
import installer

# Reviewed anchor literals (independent of the runtime_stage constants so a
# constant edit is caught), per runbook §4 + the Phase 0 read-only record.
FROZEN_MARKER_UID = 'cbafb90c-6974-4642-86d6-09b2eef1c843'
FROZEN_MARKER_DATA = {'dataPVC': 'voice-nats-jsdata-d20261014a83c5bdb',
                      'generation': 'r20260930a4',
                      'knownRolloutOperation': '0e2be62a3326',
                      'phase': 'rollout-capturing',
                      'previousGeneration': 'r20260930a3'}
ROUTE_VERSION = 'idle-baseline-manifest-v1'


def frozen_marker():
    return {'metadata': {'name': runtime_stage.MARKER, 'uid': FROZEN_MARKER_UID,
                         'resourceVersion': '4817027'},
            'data': dict(FROZEN_MARKER_DATA)}


def active_marker():
    return {'metadata': {'name': runtime_stage.MARKER, 'uid': 'marker',
                         'resourceVersion': '1'},
            'data': {'phase': 'active', 'generation': 'r20260930a4',
                     'dataPVC': 'selected'}}


class CaptureProceeds(Exception):
    """Sentinel: the marker gate passed and capture reached preflight."""


class FrozenCaptureMarkerTests(unittest.TestCase):

    def fixture(self, marker, claim_name='selected'):
        """Build a synthetic capture kube + the frozen cohort deployments.

        The jsdata volume claim on the hub is bound to ``claim_name`` so the
        marker dataPVC / claim interlock resolves for the active path; the frozen
        marker's dataPVC (``voice-nats-jsdata-d20261014a83c5bdb``) is supplied by
        the caller via ``claim_name`` when testing the frozen shape.
        """
        names = (runtime_stage.HUB, 'voice-gateway',
                 *('voice-' + s for s in runtime_stage.LEAVES))
        rows = {n: {'metadata': {'name': n, 'namespace': 'voice-staging',
                                 'uid': n + '-uid', 'resourceVersion': '1'},
                    'spec': {'template': {'spec': {'containers': [],
                                                   'volumes': []}}}}
                for n in names}
        rows[runtime_stage.HUB]['spec']['template']['spec']['volumes'] = [
            {'name': 'jsdata', 'persistentVolumeClaim': {'claimName': claim_name}}]
        claim = {'metadata': {'name': claim_name, 'uid': 'pvc'},
                 'spec': {'volumeName': 'pv'}}
        pv = {'metadata': {'uid': 'pv'}}

        class Kube:
            def get(self, kind, name):
                if kind == 'deployment':
                    return copy.deepcopy(rows[name])
                if kind == 'namespace':
                    return {'metadata': {'uid': 'namespace'}}
                if kind == 'configmap' and name == runtime_stage.MARKER:
                    return copy.deepcopy(marker)
                if kind == 'pvc':
                    return copy.deepcopy(claim)
                if kind == 'pv':
                    return copy.deepcopy(pv)
                if kind == 'service':
                    return {}
                raise AssertionError('unexpected get ' + kind + '/' + name)

            def run(self, args):
                return {'items': []}

        return Kube()

    def capture(self, marker, route=ROUTE_VERSION, operation='a' * 12,
                claim_name=None):
        """Run RolloutStage.capture; the preflight sentinel proves gate passage.

        Returns when the sentinel fires (marker gate passed) or propagates the
        Blocked from the marker gate. ``pv_storage_path`` is neutralised so the
        downstream storage check is not exercised here.
        """
        claim_name = claim_name or marker['data'].get('dataPVC', 'selected')
        kube = self.fixture(marker, claim_name)
        reached = []

        def sentinel(stage):
            reached.append(stage)
            raise CaptureProceeds('preflight')

        with patch.object(runtime_stage.Staging, 'preflight', sentinel), \
             patch.object(runtime_stage, 'pv_storage_path',
                          return_value='/captured/selected'):
            try:
                runtime_stage.RolloutStage.capture(
                    kube, operation, lambda event: None,
                    route=route)
            except CaptureProceeds:
                return reached
        return reached

    def test_frozen_marker_defers_to_capture_preflight(self):
        # The route under the exact frozen marker must pass the coarse marker
        # gate and reach preflight (sentinel), not rollout_active_marker_required.
        reached = self.capture(frozen_marker())
        self.assertEqual(len(reached), 1,
                         'capture must proceed exactly once past the marker gate')

    def test_frozen_marker_with_other_operation_blocks(self):
        marker = frozen_marker()
        marker['data']['knownRolloutOperation'] = 'a' * 12
        with self.assertRaisesRegex(runtime_stage.Blocked,
                                    'rollout_active_marker_required'):
            self.capture(marker)

    def test_frozen_marker_field_drift_blocks(self):
        for field in FROZEN_MARKER_DATA:
            with self.subTest(field=field):
                marker = frozen_marker()
                marker['data'][field] = 'drifted'
                with self.assertRaisesRegex(runtime_stage.Blocked,
                                            'rollout_active_marker_required'):
                    self.capture(marker)
        with self.subTest(field='uid'):
            marker = frozen_marker()
            marker['metadata']['uid'] = 'd' * 36
            with self.assertRaisesRegex(runtime_stage.Blocked,
                                        'rollout_active_marker_required'):
                self.capture(marker)

    def test_frozen_marker_extra_key_blocks(self):
        marker = frozen_marker()
        marker['data']['knownBaselineOperation'] = 'b' * 12
        with self.assertRaisesRegex(runtime_stage.Blocked,
                                    'rollout_active_marker_required'):
            self.capture(marker)

    def test_other_routes_keep_the_coarse_gate(self):
        for route in ('idle-installed-cohort-v1', 'idle-media-v1',
                      'idle-full23-installed-cohort-v1', 'idle', 'default'):
            with self.subTest(route=route):
                with self.assertRaisesRegex(runtime_stage.Blocked,
                                            'rollout_active_marker_required'):
                    self.capture(frozen_marker(), route=route)

    def test_active_marker_path_unchanged(self):
        # The normal active-marker path must still reach preflight (unchanged).
        reached = self.capture(active_marker())
        self.assertEqual(len(reached), 1)

    def test_non_frozen_capturing_marker_blocks(self):
        # A capturing marker that is NOT the exact frozen shape still blocks.
        marker = {'metadata': {'name': runtime_stage.MARKER, 'uid': 'other',
                               'resourceVersion': '2'},
                  'data': {'phase': 'rollout-capturing',
                           'knownRolloutOperation': 'c' * 12}}
        with self.assertRaisesRegex(runtime_stage.Blocked,
                                    'rollout_active_marker_required'):
            self.capture(marker)


class FrozenCaptureMarkerAnchorTests(unittest.TestCase):
    """The pinned anchor must match the runbook, the retirement module, and the
    Path A installer amendment (single frozen marker shape, one custody point)."""

    def test_pinned_anchor_literals(self):
        self.assertEqual(runtime_stage.FROZEN_CAPTURE_MARKER_UID, FROZEN_MARKER_UID)
        self.assertEqual(runtime_stage.FROZEN_CAPTURE_MARKER_DATA, FROZEN_MARKER_DATA)

    def test_anchor_operation_is_the_retirement_media_abort(self):
        self.assertEqual(
            runtime_stage.FROZEN_CAPTURE_MARKER_DATA['knownRolloutOperation'],
            operator_retirement.MEDIA_ABORT_OPERATION)

    def test_anchor_matches_path_a_installer_amendment(self):
        self.assertEqual(runtime_stage.FROZEN_CAPTURE_MARKER_UID,
                         installer.BASELINE_MANIFEST_FROZEN_MARKER_UID)
        self.assertEqual(runtime_stage.FROZEN_CAPTURE_MARKER_DATA,
                         installer.BASELINE_MANIFEST_FROZEN_MARKER_DATA)


if __name__ == '__main__':
    unittest.main()
