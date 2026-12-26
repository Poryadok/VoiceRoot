"""Strict-route tests for the M11 baseline-manifest custody transition.

The route ``--upgrade-idle-baseline-manifest-v1`` (``installer.py:
upgrade_idle_baseline_manifest_v1``) adopts the COMPLETE current-repo runtime
tree (108 members) as the new ``installed/code``. Before the shared
``_upgrade_idle_transition`` runs it verifies, fail-closed, the member set
(``BASELINE_MANIFEST_MEMBERS``), the target projection
(``BASELINE_MANIFEST_TARGET_PROJECTION``), and the executing installer bytes.
The shared transition internals (predecessor, marker phase, retirement
closure, directory trust, future-history veto, journal) are owned and tested
by ``full23_cohort_upgrade_test.py`` / ``installed_cohort_upgrade_test.py``
and are NOT re-tested here; this file pins the M11-specific pre-checks and
the integrity of the reviewed successor fixture.

Model: ``full23_cohort_upgrade_test.py`` (load fixture, override the running
installer hash, patch ``code_binding`` + ``_upgrade_idle_transition``).
"""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import installer

FIXTURE_PATH = (Path(__file__).resolve().parent /
                'baseline_manifest_successor_fixture.json')
PREDECESSOR_PATH = (Path(__file__).resolve().parent /
                    'installed_cohort_predecessor_fixture.json')
INSTALLER_MEMBER = 'nats-rollout-preservation/installer.py'

# Reviewed pins (independent literals so a constant edit is caught).
SIZE_GATE_NAME_HASH = '6e438f3c86b6e89861632f97d47092265a3c7a7ea161e344192420885887b114'
TARGET_PROJECTION = 'cec3fd424b693403e1b945109e8b05477e6f783df070fd5996263041244d1c87'
MEMBER_COUNT = 108


def _name_hash(names):
    return hashlib.sha256(
        json.dumps(sorted(names), separators=(',', ':')).encode()).hexdigest()


def _projection_hash(binding):
    projection = {k: v for k, v in binding.items() if k != INSTALLER_MEMBER}
    return hashlib.sha256(
        json.dumps(projection, sort_keys=True,
                   separators=(',', ':')).encode()).hexdigest()


class BaselineManifestRouteTests(unittest.TestCase):
    """Test --upgrade-idle-baseline-manifest-v1 strict pre-checks."""

    def target(self):
        """The reviewed fixture with the running installer hash substituted."""
        result = json.loads(FIXTURE_PATH.read_bytes())
        result[INSTALLER_MEMBER] = hashlib.sha256(
            Path(installer.__file__).read_bytes()).hexdigest()
        return result

    def test_happy_path_adopts_full_tree_with_expected_transition(self):
        target = self.target()
        with patch.object(installer.root_cli, 'code_binding',
                          return_value=target), \
             patch.object(installer, '_upgrade_idle_transition') as transition:
            installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
        transition.assert_called_once_with(
            Path('/capture'),
            installer.INSTALLED_COHORT_BINDING,
            'idle-baseline-manifest-v1',
            'installed-78f5532c-baseline-manifest',
            'NATS_ROLLOUT_BRIDGE=UPGRADED_IDLE_BASELINE_MANIFEST_V1'
            '_KEYS_POLICY_HISTORY_PRESERVED')

    def test_every_member_drift_missing_extra_and_installer_is_rejected(self):
        valid = self.target()
        for name in valid:
            for kind in ('changed', 'missing'):
                value = dict(valid)
                if kind == 'changed':
                    value[name] = '0' * 64
                else:
                    del value[name]
                with self.subTest(name=name, kind=kind), \
                     patch.object(installer.root_cli, 'code_binding',
                                  return_value=value), \
                     patch.object(installer, '_upgrade_idle_transition') as transition:
                    with self.assertRaises(installer.Blocked):
                        installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
                    transition.assert_not_called()
        with patch.object(installer.root_cli, 'code_binding',
                          return_value=dict(valid, foreign='f' * 64)), \
             patch.object(installer, '_upgrade_idle_transition') as transition:
            with self.assertRaises(installer.Blocked):
                installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
            transition.assert_not_called()

    def test_missing_member_is_members_invalid(self):
        value = self.target()
        del value['nats-rollout-preservation/bridge.py']
        with patch.object(installer.root_cli, 'code_binding', return_value=value), \
             patch.object(installer, '_upgrade_idle_transition') as transition:
            with self.assertRaisesRegex(
                    installer.Blocked,
                    'bridge_baseline_manifest_successor_members_invalid'):
                installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
            transition.assert_not_called()

    def test_non_installer_member_drift_is_successor_drift(self):
        value = self.target()
        value['nats-rollout-preservation/bridge.py'] = '0' * 64
        with patch.object(installer.root_cli, 'code_binding', return_value=value), \
             patch.object(installer, '_upgrade_idle_transition') as transition:
            with self.assertRaisesRegex(
                    installer.Blocked,
                    'bridge_baseline_manifest_successor_drift'):
                installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
            transition.assert_not_called()

    def test_installer_byte_drift_is_installer_drift(self):
        # A valid member set and projection, but the executing installer bytes
        # differ from the pinned one -> installer drift (checked last).
        value = self.target()
        value[INSTALLER_MEMBER] = '0' * 64
        self.assertEqual(_projection_hash(value), _projection_hash(self.target()),
                         'installer is excluded from the projection')
        with patch.object(installer.root_cli, 'code_binding', return_value=value), \
             patch.object(installer, '_upgrade_idle_transition') as transition:
            with self.assertRaisesRegex(
                    installer.Blocked,
                    'bridge_baseline_manifest_installer_drift'):
                installer.upgrade_idle_baseline_manifest_v1(Path('/capture'))
            transition.assert_not_called()


class SuccessorFixtureIntegrityTests(unittest.TestCase):
    """The reviewed fixture must match the installer constants and the repo."""

    def fixture(self):
        return json.loads(FIXTURE_PATH.read_bytes())

    def test_member_set_matches_installer_constant_and_count(self):
        binding = self.fixture()
        self.assertEqual(len(binding), MEMBER_COUNT)
        self.assertEqual(set(binding), installer.BASELINE_MANIFEST_MEMBERS)

    def test_size_gate_name_hash_pin(self):
        # The duplicated size gate (root_cli.code_binding + staging-deploy.yml)
        # admits exactly this 108-member name-hash.
        self.assertEqual(_name_hash(self.fixture()), SIZE_GATE_NAME_HASH)

    def test_target_projection_pin(self):
        binding = self.fixture()
        self.assertEqual(_projection_hash(binding), TARGET_PROJECTION)
        self.assertEqual(installer.BASELINE_MANIFEST_TARGET_PROJECTION,
                         TARGET_PROJECTION)

    def test_binary_pins_are_unchanged_from_predecessor(self):
        binding = self.fixture()
        old = json.loads(PREDECESSOR_PATH.read_bytes())
        for name in installer.TT_FENCING_BINARY_MEMBERS:
            self.assertEqual(binding[name], old[name],
                             f'node binary {name} drifted from the predecessor')

    def test_repo_tree_bytes_match_fixture(self):
        # Source-drift oracle: every repo-backed member must equal its pinned
        # sha in the working tree. The three node binaries are owner-supplied
        # (not repo files) and are skipped here; they are pinned against the
        # predecessor above.
        staging = Path(installer.__file__).resolve().parents[1]
        binding = self.fixture()
        for name, wanted in sorted(binding.items()):
            if name in installer.TT_FENCING_BINARY_MEMBERS:
                continue
            path = staging / name
            self.assertTrue(path.is_file(), f'missing repo member {name}')
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), wanted,
                f'repo member {name} drifted from the fixture')


if __name__ == '__main__':
    unittest.main()
