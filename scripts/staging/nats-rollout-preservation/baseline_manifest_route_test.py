"""TDD RED tests for the baseline-manifest custody route."""
import contextlib
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import installer
import operator_retirement as retirement
from controller import Blocked


class BaselineManifestRouteTests(unittest.TestCase):
    """Test --upgrade-idle-baseline-manifest-v1 route handler."""

    def fixture(self, root, include_rollout=True):
        """Create minimal installed directory fixture."""
        installed = root / 'installed'
        installed.mkdir()
        (installed / 'inbox').mkdir()
        (installed / 'inbox').chmod(0o1730)
        (installed / 'processing').mkdir(mode=0o700)
        (installed / 'journal').mkdir(mode=0o700)
        (installed / 'responses').mkdir(mode=0o700)
        (installed / 'recovery').mkdir(mode=0o700)
        (installed / 'code').mkdir()
        (installed / 'code' / 'binding').write_text('old')
        (installed / 'policy.json').write_text('{}')
        (installed / 'policy.json').chmod(0o600)
        # Recovery keys
        for name in ('recovery-key.pem', 'recovery-cert.pem'):
            path = installed / 'recovery' / name
            path.write_bytes(b'fixture key material')
            path.chmod(0o600)
        if include_rollout:
            # Rollout directory with terminal closure
            base = root / 'rollout-test123'
            base.mkdir()
            checkpoint = base / 'checkpoint.json'
            checkpoint.write_text(json.dumps({
                'status': 'PASS',
                'operator_retirement': {'closed': True}
            }))
            checkpoint.chmod(0o600)
            return root, installed, base
        return root, installed, None

    def test_baseline_manifest_route_uses_installed_cohort_predecessor(self):
        """Route accepts INSTALLED_COHORT_BINDING as predecessor."""
        with patch.object(installer, '_upgrade_idle_transition') as transition:
            installer.upgrade_idle_baseline_manifest_v1(Path('/candidate'))
        transition.assert_called_once_with(
            Path('/candidate'),
            installer.INSTALLED_COHORT_BINDING,
            'idle-baseline-manifest-v1',
            'installed-78f5532c-baseline-manifest',
            'NATS_ROLLOUT_BRIDGE=UPGRADED_IDLE_BASELINE_MANIFEST_V1_KEYS_POLICY_HISTORY_PRESERVED'
        )

    def test_baseline_manifest_route_rejects_wrong_predecessor(self):
        """Blocked: wrong predecessor binding."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            root, installed, base = self.fixture(root)
            
            with patch.object(retirement.guard, 'ROOT', root), \
                 patch.object(retirement, 'SNAPSHOT_SHA', hashlib.sha256(b'fixture').hexdigest()), \
                 patch.object(retirement.root_cli, 'code_binding', return_value={}), \
                 patch.object(installer, 'operation_lock', return_value=contextlib.nullcontext()), \
                 patch.object(installer, 'Kube', return_value=SimpleNamespace(
                     get=lambda kind, name: {'data': {'phase': 'active'}}
                 )), \
                 patch.object(installer.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=1000)), \
                 patch('story_witness.registry_snapshot', return_value={'fixed': 'witness'}), \
                 patch.object(installer, '_upgrade_code') as upgrade:
                
                # Simulate wrong predecessor by patching the binding check
                with patch.object(installer, 'INSTALLED_COHORT_BINDING', 'wrong' + '0' * 61):
                    with self.assertRaises(Blocked):
                        installer.upgrade_idle_baseline_manifest_v1(root / 'candidate')
                
                # Verify _upgrade_code was NOT called
                upgrade.assert_not_called()

    def test_baseline_manifest_route_rejects_marker_drift(self):
        """Blocked: marker phase != active or known*Operation present."""
        for drift_case in ('phase_not_active', 'known_rollout_operation', 'known_baseline_operation'):
            with self.subTest(drift_case=drift_case), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                root, installed, base = self.fixture(root)
                
                marker_data = {'phase': 'active'}
                if drift_case == 'phase_not_active':
                    marker_data['phase'] = 'inactive'
                elif drift_case == 'known_rollout_operation':
                    marker_data['knownRolloutOperation'] = 'some-op'
                elif drift_case == 'known_baseline_operation':
                    marker_data['knownBaselineOperation'] = 'some-op'
                
                with patch.object(retirement.guard, 'ROOT', root), \
                     patch.object(retirement, 'SNAPSHOT_SHA', hashlib.sha256(b'fixture').hexdigest()), \
                     patch.object(retirement.root_cli, 'code_binding', return_value={}), \
                     patch.object(installer, 'operation_lock', return_value=contextlib.nullcontext()), \
                     patch.object(installer, 'Kube', return_value=SimpleNamespace(
                         get=lambda kind, name: {'data': marker_data}
                     )), \
                     patch.object(installer, '_upgrade_code') as upgrade:
                    
                    with self.assertRaises(Blocked):
                        installer.upgrade_idle_baseline_manifest_v1(root / 'candidate')
                    
                    upgrade.assert_not_called()

    def test_baseline_manifest_route_rejects_retirement_not_closed(self):
        """Blocked: retirement closure missing."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            root, installed, base = self.fixture(root)
            
            # Remove retirement closure from checkpoint
            checkpoint_path = base / 'checkpoint.json'
            state = json.loads(checkpoint_path.read_text())
            del state['operator_retirement']
            checkpoint_path.write_text(json.dumps(state))
            
            with patch.object(retirement.guard, 'ROOT', root), \
                 patch.object(retirement, 'SNAPSHOT_SHA', hashlib.sha256(b'fixture').hexdigest()), \
                 patch.object(retirement.root_cli, 'code_binding', return_value={}), \
                 patch.object(installer, 'operation_lock', return_value=contextlib.nullcontext()), \
                 patch.object(installer, 'Kube', return_value=SimpleNamespace(
                     get=lambda kind, name: {'data': {'phase': 'active'}}
                 )), \
                 patch.object(installer, '_upgrade_code') as upgrade:
                
                with self.assertRaises(Blocked):
                    installer.upgrade_idle_baseline_manifest_v1(root / 'candidate')
                
                upgrade.assert_not_called()

    def test_baseline_manifest_route_rejects_directory_untrusted(self):
        """Blocked: directory trust violation (e.g., world-writable)."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            root, installed, base = self.fixture(root)
            
            # Make inbox world-writable (trust violation)
            (installed / 'inbox').chmod(0o1737)
            
            with patch.object(retirement.guard, 'ROOT', root), \
                 patch.object(retirement, 'SNAPSHOT_SHA', hashlib.sha256(b'fixture').hexdigest()), \
                 patch.object(retirement.root_cli, 'code_binding', return_value={}), \
                 patch.object(installer, 'operation_lock', return_value=contextlib.nullcontext()), \
                 patch.object(installer, 'Kube', return_value=SimpleNamespace(
                     get=lambda kind, name: {'data': {'phase': 'active'}}
                 )), \
                 patch.object(installer, '_upgrade_code') as upgrade:
                
                with self.assertRaises(Blocked):
                    installer.upgrade_idle_baseline_manifest_v1(root / 'candidate')
                
                upgrade.assert_not_called()


if __name__ == '__main__':
    unittest.main()